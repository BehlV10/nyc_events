"""Sources that list one month at a time, and South House's feed (all three failed on the Dec 31, 2026 run)."""
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


class _NewYearsEve(datetime):
    @classmethod
    def now(cls, tz=None):
        t = datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)
        return t.astimezone(tz) if tz else t.replace(tzinfo=None)


class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return json.loads(self.text)


def _source(name):
    return next(v for v in scrapers.VENUES if v["name"] == name)


def _read(name, pages):
    """What a source gives on Dec 31, from {address: page}; an address that isn't there is a 404."""
    src, asked = _source(name), []

    def get(url, **_kw):
        asked.append(url)
        return _Resp(pages.get(url, ""), 200 if url in pages else 404)
    with patch.object(scrapers, "datetime", _NewYearsEve), patch.object(scrapers._SESSION, "get", side_effect=get), \
            patch.object(scrapers, "fetch_soup", lambda u, ua=None, timeout=15: BeautifulSoup(pages[u], "html.parser")):
        return src["scraper"](src["url"], src["ua"], **src["kwargs"] if src.get("kwargs") else {}), asked


class TinyCupboardComedy(unittest.TestCase):
    NAME, URL = "The Tiny Cupboard (Bushwick Rooftop Comedy)", "https://www.thetinycupboard.com/calendar"

    @staticmethod
    def _page(*days):
        return '<script type="application/ld+json">%s</script>' % json.dumps(
            [{"@type": "ComedyEvent", "name": "Best of Brooklyn", "startDate": f"{d}T20:00:00-05:00", "url": "https://x/e"} for d in days])

    def test_next_month_is_read_when_this_one_is_over(self):
        events, asked = _read(self.NAME, {self.URL: self._page("2026-12-01", "2026-12-30"), self.URL + "/2027-01": self._page("2027-01-02"),
                                          self.URL + "/2027-02": self._page("2027-02-03")})
        self.assertEqual([e["date"][:10] for e in events], ["2027-01-03", "2027-02-04"], "8 PM is the next day in UTC")
        self.assertEqual(len(asked), 3)

    def test_a_page_that_fails_raises_so_the_last_list_is_kept(self):
        with self.assertRaises(requests.RequestException):
            _read(self.NAME, {})

    def test_a_later_month_that_fails_keeps_what_was_read(self):
        events, _ = _read(self.NAME, {self.URL: self._page("2026-12-31")})
        self.assertEqual(len(events), 1)


class MerkinHall(unittest.TestCase):
    def test_the_month_grids(self):
        day = '<div class="day entries"><div class="date">%s</div>%s</div>'
        entry = '<a href="https://www.kaufmanmusiccenter.org/mch/event/%s" class="entry"><strong> 7:30 pm </strong><span> %s </span></a>'
        base = "https://www.kaufmanmusiccenter.org/mch/calendar/"
        events, _ = _read("Kaufman Music Center (own calendar)", {
            base + "2026/12/": day % (4, entry % ("parlando", "Parlando")) + day % (5, ""),
            base + "2027/01/": day % ("", "") + day % (12, entry % ("julian-rhee-violin", "Julian Rhee, violin")),
            base + "2027/02/": day % (9, entry % ("trio-azura", "Trio Azura"))})
        self.assertEqual([(e["name"], e["date"]) for e in events],
                         [("Julian Rhee, violin", "2027-01-13T00:30:00+00:00"), ("Trio Azura", "2027-02-10T00:30:00+00:00")])
        self.assertEqual(events[0]["url"], "https://www.kaufmanmusiccenter.org/mch/event/julian-rhee-violin")


class SouthHouse(unittest.TestCase):
    def test_reads_and_leaves_out_the_bar_deals(self):
        rows = [{"title": t, "start_date": "2027-01-05 20:00:00", "timezone": "America/New_York", "url": f"https://southhousejc.com/{n}"}
                for n, t in enumerate(("All Day Happy Hour", "Taco Tuesday", "Trivia"))]
        src = _source("South House (Jersey City)")
        with patch.object(scrapers, "datetime", _NewYearsEve), \
                patch.object(scrapers._SESSION, "get", return_value=_Resp(json.dumps({"events": rows}))):
            events = src["scraper"](src["url"], src["ua"], **src["kwargs"])
        self.assertEqual([(e["name"], e["venue"]) for e in events], [("Trivia", "South House")])


class EverySource(unittest.TestCase):
    def test_a_sources_settings_fit_its_reader(self):
        """A setting the reader doesn't take only showed up as an error in the live run (South House, Dec 31, 2026)."""
        import inspect
        for v in scrapers.VENUES:
            if callable(v.get("scraper")) and v.get("kwargs"):
                with self.subTest(v["name"]):
                    inspect.signature(v["scraper"]).bind(v["url"], v.get("ua"), **v["kwargs"])


if __name__ == "__main__":
    unittest.main()
