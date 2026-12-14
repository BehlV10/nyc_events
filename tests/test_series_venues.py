"""A guide that keeps a weekly Eventbrite show at its old venue takes the organizer's (2026-12-14: DoNYC had
Summary of the Internet LIVE at Parkside Lounge; its organizer had it at 1139 Jefferson Ave)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import template  # noqa: E402

SERIES = "1981857176164"
TITLE = "Summary of the Internet LIVE"
START = "2026-12-23T00:00:00+00:00"


def _own(**kw):
    return {"name": TITLE, "date": START, "venue": "1139 Jefferson Ave (Brooklyn, NY)", "category": "comedy",
            "address": "1139 Jefferson Avenue, Brooklyn, NY 11221", "lat": 40.6897157, "lng": -73.9151199,
            "url": "https://www.eventbrite.com/e/summary-of-the-internet-live-tickets-2005596896306",
            "_eb_series": SERIES, **kw}


def _guide(**kw):
    return {"name": TITLE, "date": START, "venue": "Parkside Lounge", "neighborhood": "Alphabet City",
            "borough": "manhattan", "lat": 40.72104, "lng": -73.98324, "category": "comedy",
            "url": f"https://eventbrite.com/e/summary-of-the-internet-live-tickets-{SERIES}?&aff=donyc", **kw}


def _run(guide, own=None):
    results = [{"venue": "DoNYC Citywide", "events": [guide]},
               {"venue": "Supreme Robot Pictures", "events": [own or _own()]}]
    return scrapers._apply_series_venues(results)


class SeriesVenueTests(unittest.TestCase):
    def test_old_venue_is_replaced(self):
        g = _guide()
        self.assertEqual(_run(g), 1)
        self.assertEqual((g["venue"], g["lat"], g["address"]),
                         ("1139 Jefferson Ave (Brooklyn, NY)", 40.6897157, "1139 Jefferson Avenue, Brooklyn, NY 11221"))
        self.assertNotIn("neighborhood", g)
        self.assertNotIn("borough", g)

    def test_the_two_listings_then_merge(self):
        def cards(fix):
            g, o = _guide(_source_venue="DoNYC Citywide"), _own(_source_venue="Supreme Robot Pictures")
            if fix:
                _run(g, o)
            return len(template._merge_duplicates([g, o]))
        self.assertEqual((cards(False), cards(True)), (2, 1))

    def test_left_alone(self):
        for name, g in {
            "same place under another name": _guide(venue="The Jefferson", lat=40.6899, lng=-73.9150),
            "a date the organizer does not list": _guide(date="2026-12-30T00:00:00+00:00"),
            "another time that day": _guide(date="2026-12-23T03:00:00+00:00"),
            "another event": _guide(url="https://www.eventbrite.com/e/other-tickets-1981857176165"),
            "not on Eventbrite": _guide(url="https://donyc.com/events/1"),
            "no pin": _guide(lat=None, lng=None),
        }.items():
            with self.subTest(name):
                before = dict(g)
                self.assertEqual(_run(g), 0)
                self.assertEqual(g, before)

    def test_organizer_feed_keeps_the_series_id(self):
        start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0)
        ev = {"name": {"text": TITLE}, "start": {"utc": start.isoformat()}, "url": "https://www.eventbrite.com/e/1",
              "venue": {"name": "1139 Jefferson Ave", "latitude": "40.6897157", "longitude": "-73.9151199"}}
        resp = mock.Mock()
        resp.json.return_value = {"events": [{**ev, "series_id": SERIES},
                                             {**ev, "name": {"text": "A one-off"}, "series_id": None}]}
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            out = scrapers.scrape_eventbrite_organizer("https://www.eventbrite.com/api/v3/organizers/68044227603/events/", "ua")
        self.assertEqual([e.get("_eb_series") for e in out], [SERIES, None])

    def test_supreme_robot_is_followed(self):
        self.assertIn("68044227603", {i for _k, i, _n, _c in scrapers._load_eventbrite_organizers()})


if __name__ == "__main__":
    unittest.main()
