"""San Jose Improv calendar scraper: real dates/titles from saved improv.com HTML."""

import os
import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import sf_scrapers

PACIFIC = ZoneInfo("America/Los_Angeles")
FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
CAL_URL = "https://improv.com/sanjose/calendar/"
ZOLTAN_URL = "https://improv.com/sanjose/event/zoltan+kaszas%3a+worldwide%28ish%29+tour/14884623/"
TODAY = date(2026, 12, 8)


def _read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return fh.read()


def _resp(text, status=200):
    r = MagicMock()
    r.status_code = status
    r.text = text
    r.raise_for_status = MagicMock()
    return r


def _pt(ev):
    return datetime.fromisoformat(ev["date"]).astimezone(PACIFIC)


class TestSJImprovCalendarParse(unittest.TestCase):
    def setUp(self):
        self.cards = {(c["title"], c["dates"][0]): c for c in
                      sf_scrapers.parse_sj_improv_calendar(_read("sj_improv_calendar.html"), today=TODAY)}

    def test_titles_are_just_the_show_name(self):
        for title, _ in self.cards:
            self.assertNotRegex(title, r"(?i)buy now|wait list|\d:\d\d|\bshows\b|^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b")
        self.assertIn(("Nataly Aukar", date(2026, 12, 10)), self.cards)

    def test_single_date_with_times(self):
        c = self.cards[("*Special Taping* Nasser Al-Rayess", date(2026, 12, 13))]
        self.assertEqual(c["dates"], [date(2026, 12, 13)])
        self.assertEqual(c["times"], [(15, 0), (19, 0)])

    def test_runs_expand_to_every_date_including_year_and_month_rollover(self):
        self.assertEqual(self.cards[("ZOLTAN KASZAS: WORLDWIDE(ish) TOUR", date(2026, 12, 11))]["dates"],
                         [date(2026, 12, 11), date(2026, 12, 12)])
        self.assertEqual(self.cards[("Trevor Wallace", date(2027, 1, 1))]["dates"],
                         [date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)])
        self.assertEqual(self.cards[("Arynne Wexler", date(2027, 4, 30))]["dates"],
                         [date(2027, 4, 30), date(2027, 5, 1)])
        self.assertEqual(self.cards[("Trevor Wallace", date(2027, 1, 1))]["times"], [])

    def test_sold_out_only_from_soldout_badge(self):
        self.assertTrue(self.cards[("Demetri Martin: Standup Comedy for Christmas", date(2026, 12, 8))]["sold_out"])
        self.assertFalse(self.cards[("Nataly Aukar", date(2026, 12, 10))]["sold_out"])
        self.assertFalse(self.cards[("Arynne Wexler", date(2027, 4, 30))]["sold_out"])  # "soldout-almost"


class TestSJImprovScrape(unittest.TestCase):
    def _scrape(self):
        cal, run = _read("sj_improv_calendar.html"), _read("sj_improv_event_run.html")

        def fake_get(url, **kw):
            if url == CAL_URL:
                return _resp(cal)
            if url == ZOLTAN_URL:
                return _resp(run)
            return _resp("", status=404)

        frozen = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        with patch.object(sf_scrapers._SESSION, "get", side_effect=fake_get), \
                patch.object(sf_scrapers, "datetime", wraps=datetime) as dt_mock:
            dt_mock.now.side_effect = lambda tz=None: frozen.astimezone(tz) if tz else frozen.replace(tzinfo=None)
            return sf_scrapers.scrape_sj_improv(CAL_URL, "TestUA", today=TODAY)

    def test_events_have_real_dates_titles_and_status(self):
        events = self._scrape()
        by = {(e["name"], _pt(e).date()): e for e in events}

        demetri = by[("Demetri Martin: Standup Comedy for Christmas", date(2026, 12, 8))]
        self.assertEqual((_pt(demetri).hour, _pt(demetri).minute), (20, 0))
        self.assertEqual(demetri["price"], "Sold Out")

        nataly = by[("Nataly Aukar", date(2026, 12, 10))]
        self.assertEqual((_pt(nataly).hour, _pt(nataly).minute), (19, 30))
        self.assertIsNone(nataly["price"])
        self.assertEqual(nataly["venue"], "San Jose Improv")

        nasser = by[("*Special Taping* Nasser Al-Rayess", date(2026, 12, 13))]
        self.assertEqual(_pt(nasser).hour, 15)  # earliest of 3:00pm / 7:00pm

        nye = by[("Trevor Wallace", date(2026, 12, 31))]
        self.assertEqual(_pt(nye).hour, 19)

    def test_runs_use_show_page_times_one_event_per_night(self):
        events = self._scrape()
        zoltan = sorted(_pt(e) for e in events if e["name"].startswith("ZOLTAN"))
        self.assertEqual([(d.date(), d.hour, d.minute) for d in zoltan],
                         [(date(2026, 12, 11), 19, 15), (date(2026, 12, 12), 19, 0)])

    def test_runs_without_listed_times_are_dropped(self):
        names = {e["name"] for e in self._scrape()}
        self.assertNotIn("Arynne Wexler", names)
        self.assertNotIn("Danny Gonzalez & Friends", names)
        # Trevor Wallace's Jan 1-3 run has no times (comic page 404 here); only NYE remains.
        self.assertEqual(sum(1 for e in self._scrape() if e["name"] == "Trevor Wallace"), 1)

    def test_no_garbage_titles_or_blanket_sold_out(self):
        events = self._scrape()
        self.assertTrue(events)
        for e in events:
            self.assertNotIn("Buy Now", e["name"])
        self.assertEqual(sum(1 for e in events if e["price"] == "Sold Out"), 1)
        self.assertEqual(len({e["date"] for e in events}), len(events))


if __name__ == "__main__":
    unittest.main()
