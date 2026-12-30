"""The RSS feeds: newest listings first, dated by the scrape that first listed them, the same on every rebuild."""
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import export_feeds  # noqa: E402
import feed_first_seen as F  # noqa: E402
import neighborhood_pages  # noqa: E402
import seo  # noqa: E402
import venue_pages  # noqa: E402
from scrapers import EASTERN  # noqa: E402

SITE = "https://nycfunevents.com/"
NOON = datetime(2027, 3, 10, 12, 0, tzinfo=EASTERN)   # a Wednesday


def _ev(name, t, **x):
    return {"name": name, "venue": "Bowery Ballroom", "category": "music", "_time": t, "date": t.isoformat(), "url": "https://x.example/", **x}


def _at(now):
    """Every clock the feeds read, set to `now`."""
    class Any(type):
        def __instancecheck__(cls, x):   # the events' own times are plain datetimes
            return isinstance(x, datetime)

    class Clock(datetime, metaclass=Any):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)
    mods = (export_feeds, F, seo, venue_pages, neighborhood_pages)
    ps = [mock.patch.object(m, "datetime", Clock) for m in mods]
    stack = mock.MagicMock()
    stack.__enter__ = lambda _s: [p.start() for p in ps]
    stack.__exit__ = lambda _s, *a: [p.stop() for p in ps] and None
    return stack


def _items(xml):
    return [(i.findtext("title").split(" — ")[0], i.findtext("guid"), parsedate_to_datetime(i.findtext("pubDate")))
            for i in ET.fromstring(xml).iter("item")]


class Rss(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, F.FILE)
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(F.begin)

    def scrape(self, now, events):
        with _at(now):
            F.begin(now.isoformat(), self.path)
            F.record(events, self.path)

    def feed(self, now, events, scraped=None):
        with _at(now):
            F.begin((scraped or now).isoformat(), self.path)
            return export_feeds.build_rss(export_feeds.rss_events(events), SITE, limit=export_feeds.RSS_LIMIT)

    def test_new_events_come_first_and_dates_stay(self):
        old = [_ev("Soon", NOON + timedelta(hours=3)), _ev("Later", NOON + timedelta(days=9))]
        self.scrape(NOON, old)
        day2 = NOON + timedelta(hours=2)
        events = old + [_ev("Announced", NOON + timedelta(days=120))]
        self.scrape(day2, events)
        items = _items(self.feed(day2, events))
        self.assertEqual(items[0][0], "Announced")
        self.assertEqual(items[0][2], day2)
        self.assertEqual({i[2] for i in items[1:]}, {NOON})
        self.assertTrue(all(i[2] <= day2 for i in items))

    def test_rebuild_later_that_day_is_identical(self):
        events = [_ev("Over by then", NOON + timedelta(hours=1)), _ev("Tomorrow", NOON + timedelta(days=1))]
        self.scrape(NOON, events)
        first = self.feed(NOON, events)
        self.assertEqual(first, self.feed(NOON + timedelta(hours=9), events, scraped=NOON))
        self.assertIn("Over by then", first)

    def test_a_series_is_one_item_when_it_adds_or_moves_a_date(self):
        week = [_ev("Trivia Night", NOON + timedelta(days=7 * i)) for i in range(1, 4)]
        self.scrape(NOON, week)
        (before,) = _items(self.feed(NOON, week))
        later = NOON + timedelta(days=8)
        moved = [_ev("Trivia night!", NOON + timedelta(days=7 * i, minutes=30)) for i in range(2, 6)]
        self.scrape(later, moved)
        (after,) = _items(self.feed(later, moved))
        self.assertEqual(before[1:], after[1:])

    def test_a_source_that_fails_once_keeps_its_dates(self):
        a, b = _ev("A", NOON + timedelta(days=20)), _ev("B", NOON + timedelta(days=20))
        self.scrape(NOON, [a, b])
        self.scrape(NOON + timedelta(days=1), [a])
        self.scrape(NOON + timedelta(days=2), [a, b])
        self.assertEqual({i[2] for i in _items(self.feed(NOON + timedelta(days=2), [a, b]))}, {NOON})

    def test_dates_go_long_after_the_event(self):
        self.scrape(NOON, [_ev("A", NOON)])
        self.scrape(NOON + timedelta(days=F.KEEP_DAYS), [])
        self.assertEqual(len(json.load(open(self.path))), 1)
        self.scrape(NOON + timedelta(days=F.KEEP_DAYS + 1), [])
        self.assertEqual(len(json.load(open(self.path))), 0)

    def test_an_event_added_by_a_push_waits_for_the_scrape(self):
        a = _ev("A", NOON + timedelta(days=2))
        self.scrape(NOON, [a])
        self.assertEqual([i[0] for i in _items(self.feed(NOON, [a, _ev("B", NOON + timedelta(days=2))]))], ["A"])

    def test_without_the_file_everything_is_listed(self):
        for text in (None, "", "{broken"):
            if text is not None:
                open(self.path, "w").write(text)
            (item,) = _items(self.feed(NOON, [_ev("A", NOON + timedelta(days=2))]))
            self.assertEqual(item[2], NOON)

    def test_last_build_is_the_scrape_for_the_site_and_the_newest_item_for_a_page(self):
        a = _ev("A", NOON + timedelta(days=9))
        self.scrape(NOON, [a])
        later = NOON + timedelta(hours=30)
        built = lambda xml: parsedate_to_datetime(ET.fromstring(xml).findtext("channel/lastBuildDate"))
        self.assertEqual(built(self.feed(later, [a])), later)
        with _at(later):
            self.assertEqual(built(export_feeds.build_rss([a], SITE, path="music/")), NOON)
            self.assertEqual(built(export_feeds.build_rss([], SITE, path="music/")), later)

    def test_film_showtimes_do_not_churn(self):
        times = [NOON + timedelta(hours=h) for h in (1, 4, 7)]
        film = _ev("Big Film", times[0], film_only=True, showtimes=[t.isoformat() for t in times], category="film")
        self.scrape(NOON, [film])
        with _at(NOON):
            F.begin(NOON.isoformat(), self.path)
            morning = _items(export_feeds.build_rss(seo._upcoming([film], start=NOON), SITE, path="film/"))
        evening = NOON + timedelta(hours=6)
        with _at(evening):
            shifted = seo._upcoming([film], start=evening)
            self.assertNotEqual(shifted[0]["_time"], film["_time"])
            self.assertEqual(_items(export_feeds.build_rss(shifted, SITE, path="film/")), morning)

    def test_today_and_weekend_pages_date_items_by_when_their_days_came_up(self):
        nightly = [_ev("Nightly", NOON + timedelta(days=i, hours=8)) for i in range(4)]
        self.scrape(NOON - timedelta(days=30), nightly)
        seen = []
        for i in range(2):
            now = NOON + timedelta(days=i)
            with _at(now):
                F.begin(now.isoformat(), self.path)
                window = seo._window_opened({"time": "today"})
                seen += _items(export_feeds.build_rss(nightly[i:i + 1], SITE, path="nyc-events-today/", window=window))
        self.assertNotEqual(seen[0][1], seen[1][1])
        self.assertEqual([s[2].astimezone(EASTERN).day for s in seen], [10, 11])
        for day in range(14):
            with _at(NOON + timedelta(days=day)):
                for rule in ("today", "weekend", "weekdays"):
                    self.assertLessEqual(seo._window_opened({"time": rule}), (NOON + timedelta(days=day)).date())
        self.assertIsNone(seo._window_opened({}))

    def test_calendars_are_not_touched(self):
        events = [_ev("A", NOON + timedelta(days=1)), _ev("A", NOON + timedelta(days=2)), _ev("Far", NOON + timedelta(days=90))]
        stamp = lambda s: re.sub(r"DTSTAMP:\w+", "", s)
        with _at(NOON):
            export_feeds.write_page_feeds(self.dir.name, events, "music/", "Live Music", "Shows", SITE, rss=events[2:], rss_description="New")
            ics = open(os.path.join(self.dir.name, "events.ics"), newline="").read()
            self.assertEqual(stamp(ics), stamp(export_feeds.build_ics(events[:2], SITE, "Live Music", "Shows")))
        self.assertIn(f"UID:{export_feeds._event_uid(events[0])}@", ics)
        self.assertEqual([i[0] for i in _items(open(os.path.join(self.dir.name, "feed.xml")).read())], ["Far"])

    def test_neighborhood_feeds_reach_past_the_week(self):
        now = datetime.now(EASTERN)
        far = _ev("Far", now + timedelta(days=40), lat=40.7204, lng=-73.9933)
        dated = [(far["_time"].date(), [far])]
        slugs = neighborhood_pages.rss_index(dated)
        self.assertTrue(slugs)
        for slug in slugs:
            self.assertEqual(neighborhood_pages.neighborhood_index(dated).get(slug, {"events": []})["events"], [])


class Workflow(unittest.TestCase):
    def read(self, *p):
        return open(os.path.join(ROOT, *p), encoding="utf-8").read()

    def test_the_file_is_kept_between_runs_and_off_the_site(self):
        text = self.read(".github", "workflows", "scrape.yml")
        self.assertIn(f"git show FETCH_HEAD:{F.FILE}", text)
        self.assertIn(f'cp {F.FILE} "$RUNNER_TEMP/data/"', text)
        self.assertIn("RECORD_FIRST_SEEN: ${{ steps.restore.outputs.scrape == 'true'", text)
        self.assertIn(f'"{F.FILE}"', self.read("scripts", "prepare_deploy.py"))


if __name__ == "__main__":
    unittest.main()
