"""Sources that went blank without an error: moved calendars, stale years, and the report that finds them."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [BASE, os.path.join(BASE, "scripts")]

import blank_sources  # noqa: E402
import scrapers  # noqa: E402
import source_health  # noqa: E402
from scripts import failure_log  # noqa: E402

UA = scrapers.UA_CHROME


def soup(html):
    return mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser"))


def local(e):
    return datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)


def soon(days, hour=19, minute=0):
    d = datetime.now(scrapers.EASTERN) + timedelta(days=days)
    return d.replace(hour=hour, minute=minute, second=0, microsecond=0)


class CardYear(unittest.TestCase):
    def test_date_badge_takes_the_year_of_the_full_date(self):
        today = date(2026, 12, 21)
        self.assertEqual(scrapers._card_date("Feb 3 Decongest Fest Monday, February 3, 2025 6:30 PM", today), date(2025, 2, 3))
        self.assertEqual(scrapers._card_date("Jan 9 Gala Saturday, January 9, 2027", today), date(2027, 1, 9))

    def test_no_year_and_ranges_still_infer(self):
        today = date(2026, 12, 21)
        self.assertEqual(scrapers._card_date("Jan 9 Gala", today), date(2027, 1, 9))
        self.assertEqual(scrapers._card_date("Dec 28 - Jan 3, 2027", today), date(2026, 12, 28))

    def test_last_years_card_is_not_listed(self):
        old = soon(10) - timedelta(days=365)
        card = (f'<article><h3><a href="/events/a">Old Gala</a></h3><p>{old:%b} {old.day}</p>'
                f'<p>{old:%A, %B} {old.day}, {old.year} 6:30 PM</p></article>')
        with soup(card):
            self.assertEqual(scrapers.scrape_html_cards("https://x.example/events", UA, link_re="^/events/"), [])


class MonthPages(unittest.TestCase):
    def test_reads_every_month_up_to_the_horizon(self):
        asked = []

        def fetch(url, ua, **kw):
            asked.append(url)
            d = soon(33)
            return scrapers.BeautifulSoup(f'<div><h2><a href="/performances/x">Recital</a></h2><time>{d:%b} {d.day}, {d.year} 7:30 pm</time></div>'
                                          if d.strftime("%b-%Y") in url else "", "html.parser")
        with mock.patch.object(scrapers, "fetch_soup", side_effect=fetch), mock.patch.object(scrapers.time, "sleep"):
            events = scrapers.scrape_html_cards("https://m.example/performances/", UA, link_re="^/performances/", month_query="date=%b-%Y")
        self.assertIn(soon(0).strftime("date=%b-%Y"), asked[0])
        self.assertIn(soon(35).strftime("date=%b-%Y"), asked[-1])
        self.assertEqual([(e["name"], local(e)) for e in events], [("Recital", soon(33, 19, 30))])


class NewReaders(unittest.TestCase):
    def test_roxy_screenings(self):
        d = soon(2, 21, 45)
        with soup(f'<div class="screening__card" data-datetime="{d:%Y-%m-%d %H:%M:%S %z}"><h3 class="screening__title">'
                  '<a href="/screenings/club-kid/">Club Kid\n</a></h3></div>'
                  '<div class="screening__card"><h3 class="screening__title"><a href="/screenings/cat/">Coming soon</a></h3></div>'):
            events = scrapers.scrape_roxy_cinema("https://www.roxycinemanewyork.com/", UA)
        self.assertEqual([(e["name"], local(e), e["category"]) for e in events], [("Club Kid", d, "film")])

    def test_crowdwork_shows(self):
        a, b = soon(3), soon(10)
        show = {"name": "The Good Time", "status": "active", "url": "https://www.crowdwork.com/e/good-time",
                "dates": [a.isoformat(), b.isoformat(), soon(-3).isoformat()],
                "venue": "Pig Pen Theater (144 Boerum St, Brooklyn, NY 11206)", "cost_tiers": [{"cost": 1000}, {"cost": 1550}]}
        data = {"data": [show, {"name": "Holiday Break", "dates": [a.isoformat()], "location": "137 Montrose Ave, Brooklyn"},
                         {**show, "name": "Free Jam", "dates": [a.isoformat()], "cost_tiers": [{"cost": 0}]}]}
        resp = mock.Mock(json=lambda: data)
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            events = scrapers.scrape_crowdwork("https://crowdwork.com/api/v2/x/shows", UA, venue="BCC", address="1 Main St")
        self.assertEqual(sorted((e["name"], local(e), e["price"]) for e in events),
                         [("Free Jam", a, "Free"), ("The Good Time", a, "$10–$15.50"), ("The Good Time", b, "$10–$15.50")])
        self.assertEqual({(e["venue"], e["address"]) for e in events},
                         {("BCC (Pig Pen Theater)", "144 Boerum St, Brooklyn, NY 11206")})

    def test_crowdwork_without_a_show_list_is_an_error(self):
        with mock.patch.object(scrapers._SESSION, "get", return_value=mock.Mock(json=lambda: {"message": "Theatre not found"})):
            with self.assertRaises(ValueError):
                scrapers.scrape_crowdwork("https://crowdwork.com/api/v2/x/shows", UA)

    def test_salsavida_cards(self):
        d = soon(1, 17)
        card = ('<article itemscope itemtype="https://schema.org/Event"><a itemprop="url" href="https://www.salsavida.com/event/{slug}/">'
                '<div class="event-list-details"><h4 class="event-title" itemprop="name">{name}</h4><span class="sv-card-time-value">{clock}</span>{free}'
                '<meta itemprop="startDate" content="{start}"><span itemprop="location"><meta itemprop="name" content="5th &amp; Mad">'
                '<meta itemprop="streetAddress" content="7 E 36th St"><meta itemprop="addressLocality" content="New York City">'
                '<meta itemprop="latitude" content="40.74"><meta itemprop="longitude" content="-73.98"></span></div></a></article>')
        with soup(card.format(slug="a", name="Latin Mondays", clock="5:00 PM - 1:00 AM", free="", start=d.isoformat())
                  + card.format(slug="b", name="Classes", clock="Times vary", free="<b>Free</b>", start=d.date().isoformat())):
            events = {e["name"]: e for e in scrapers.scrape_salsavida_list("https://www.salsavida.com/guides/", UA)}
        self.assertEqual(local(events["Latin Mondays"]), d)
        self.assertEqual((events["Latin Mondays"]["venue"], events["Latin Mondays"]["address"], events["Latin Mondays"]["lat"]),
                         ("5th & Mad", "7 E 36th St, New York City, NY", 40.74))
        self.assertNotIn("time_unknown", events["Latin Mondays"])
        self.assertTrue(events["Classes"]["time_unknown"])
        self.assertEqual(events["Classes"]["price"], "Free")

    def test_voelker_orth_headings(self):
        d = soon(6, 13, 30)
        wrong = d + timedelta(days=1)
        with soup(f'<div class="sqs-html-content"><h4><strong>Cookie Decorating &nbsp;</strong> {d:%A, %B} {d.day}, 1:30-3:00pm</h4>'
                  '<p>Admission $5/$4 for members</p></div>'
                  f'<div class="sqs-html-content"><h4>Left From Last Year {d:%A}, {wrong:%B} {wrong.day}, 2pm</h4></div>'
                  '<div class="sqs-html-content"><h4>Plan your visit</h4></div>'):
            events = scrapers.scrape_voelker_orth("https://www.vomuseum.org/events", UA)
        self.assertEqual([(e["name"], local(e), e["price"]) for e in events], [("Cookie Decorating", d, "$5")])


class BlankOrBetweenSeasons(unittest.TestCase):
    def scrape(self, days):
        v = {"name": "Blank Test Hall", "url": "https://blank-test.example/", "ua": UA, "default_category": "music",
             "scraper": lambda url, ua: [{"name": "Concert", "date": (datetime.now(timezone.utc) + timedelta(days=d)).isoformat(),
                                          "url": url} for d in days]}
        with mock.patch.object(scrapers, "_load_venue_cache", return_value=None), mock.patch.object(scrapers, "_save_venue_cache"), \
                mock.patch.object(scrapers, "_last_known_good", {}):
            return scrapers._scrape_one(v, force=True)

    def test_next_date_past_the_window_is_noted(self):
        res = self.scrape([90, 60])
        self.assertEqual(res["events"], [])
        self.assertEqual(res["next_later"], (datetime.now(timezone.utc) + timedelta(days=60)).astimezone(scrapers.EASTERN).date().isoformat())
        row = source_health.source_status([res])[0]
        self.assertEqual((row["status"], row["next_event"]), ("empty", res["next_later"]))
        self.assertFalse(failure_log.is_failure(row))

    def test_not_noted_when_there_are_events_or_none_at_all(self):
        self.assertNotIn("next_later", self.scrape([3, 60]))
        res = self.scrape([])
        self.assertNotIn("next_later", res)
        self.assertTrue(failure_log.is_failure(source_health.source_status([res])[0]))


class LongBlankAlert(unittest.TestCase):
    def test_reported_once_after_three_weeks_and_again_after_recovery(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)

        def crawl(day, n, **extra):
            now = start + timedelta(days=day)
            events = [{"date": (now + timedelta(days=1)).isoformat()}] * n
            rows = source_health.source_status([{"venue": "Hall", "url": "https://h.example/", "events": events, **extra}], now=now)
            return [r.get("blank_since") for r in source_health.track_history(rows, path, now=now)]

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "h.json")
            self.assertEqual(crawl(0, 4), [])
            self.assertEqual(crawl(20, 0), [])
            self.assertEqual(crawl(21, 0, error="HTTP 404"), ["2026-12-01"])
            self.assertEqual(crawl(22, 0), [])          # told once
            self.assertEqual(crawl(23, 2), [])
            self.assertEqual(crawl(40, 0, next_later="2027-02-20"), [])   # works, between seasons
            self.assertEqual(crawl(61, 0), ["2027-01-10"])

    def test_alert_file_has_the_blank_table(self):
        with tempfile.TemporaryDirectory() as d:
            kw = {k: os.path.join(d, k) for k in ("path", "history_path", "alerts_path")}
            with open(kw["history_path"], "w") as f:
                json.dump({"Hall": {"counts": [3, 0], "flagged": False, "last_events": "2026-01-01", "most_events": 9}}, f)
            with mock.patch("builtins.print"), mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}):
                source_health.write_report([{"venue": "Hall", "url": "https://h.example/", "events": []}], **kw)
            with open(kw["alerts_path"]) as f:
                text = f.read()
        self.assertIn("| [Hall](https://h.example/) | 2026-01-01 | 9 |", text)
        self.assertNotIn("half or less", text)


class BlankReport(unittest.TestCase):
    @staticmethod
    def data(day, **found):
        urls = {"Group": "https://www.meetup.com/g/events/"}
        return {"generated_at": f"{day}T12:00:00+00:00", "venues": [
            {"venue": n, "url": urls.get(n, f"https://{n.lower()}.example/"), "events": [{}] * c, "error": None} for n, c in found.items()]}

    def test_lists_only_sources_blank_long_enough(self):
        latest = self.data("2026-12-21", Moved=0, Recent=0, Never=0, Fine=5, Group=0, Cached=0)
        older = [self.data("2026-12-10", Moved=0, Recent=2, Never=0, Fine=5, Group=0, Cached=0),
                 self.data("2026-11-20", Moved=12, Recent=2, Never=0, Fine=5, Group=1, Cached=3)]
        history = {"Cached": {"counts": [1], "last_events": "2026-12-15", "most_events": 3}}
        rows = blank_sources.blank_sources(latest, older, history)
        self.assertEqual([(r["source"], r["days"], r["most_events"], r["kind"]) for r in rows],
                         [("Moved", 31, 12, "venue"), ("Group", 31, 1, "meetup")])


if __name__ == "__main__":
    unittest.main()
