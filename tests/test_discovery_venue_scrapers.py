"""Venue calendars added from scripts/discover_venues.py's 2026-11-25 run (no network)."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)


def _redeye(name, start, zip_code="10036", venue="Red Eye NY", tags=(), **extra):
    return {"name": name, "slug": name.lower().replace(" ", "-"), "venue": venue, "status": "approved",
            "private_event": False, "first_performance_start_at": start, "tags": list(tags),
            "description": "<p>Join us <b>tonight</b></p>", "venue_address_line_1": "355 West 41st Street",
            "venue_city": "New York", "venue_state": "NY", "venue_postal_code": zip_code, **extra}


class RedEye(unittest.TestCase):
    def test_keeps_nyc_nights_and_drops_other_cities_adult_and_private(self):
        data = {"data": [
            _redeye("A Court of Kings", "2026-12-04T00:00:00Z", tags=["drag"]),
            _redeye("Laugh Out", "2026-12-03T00:00:00Z", zip_code="10012", venue="Greenwich Village Comedy Club",
                    tags=["comedy"]),
            _redeye("GOAT [SF]", "2026-11-28T05:00:00Z", zip_code="94103", venue="SF Eagle Bar"),
            _redeye("DWORLD Party", "2026-12-08T02:00:00Z", zip_code="11782", venue="The Ice Palace"),
            _redeye("NADA: Naked Bar Night", "2026-11-30T00:00:00Z"),
            _redeye("Secret Party", "2026-12-01T00:00:00Z", private_event=True),
            _redeye("Last Week", "2026-11-20T00:00:00Z"),
        ]}
        got = scrapers._parse_redeye_events(data, now=NOW)
        self.assertEqual([e["name"] for e in got], ["A Court of Kings", "Laugh Out"])
        kings, laugh = got
        self.assertEqual(kings["url"], "https://redeyetickets.com/events/a-court-of-kings")
        self.assertEqual(kings["category"], "theater")
        self.assertEqual(kings["description"], "Join us tonight")
        self.assertEqual(kings["address"], "355 West 41st Street, New York, NY 10036")
        self.assertEqual((laugh["venue"], laugh["category"]), ("Greenwich Village Comedy Club", "comedy"))


class Honeys(unittest.TestCase):
    def test_upcoming_public_events_link_where_they_sell(self):
        data = [
            {"name": "KOLO", "dateTime": "2026-12-13T02:00:00Z", "ticketUrl": "https://ra.co/events/2589951",
             "description": "Techno  all night", "visible": True, "visibility": "public", "hasEventPassed": False},
            {"name": "Market", "slug": "market", "dateTime": "2026-12-13T17:00:00Z", "ticketUrl": None,
             "visible": True, "visibility": "public", "hasEventPassed": False},
            {"name": "Old", "dateTime": "2026-10-01T02:00:00Z", "visible": True, "hasEventPassed": True},
            {"name": "Hidden", "dateTime": "2026-12-01T02:00:00Z", "visible": False, "hasEventPassed": False},
        ]
        got = scrapers._parse_honeys_events(data, "Honey's", "93 Scott Ave, Brooklyn, NY 11237", now=NOW)
        self.assertEqual([(e["name"], e["url"]) for e in got],
                         [("KOLO", "https://ra.co/events/2589951"), ("Market", "https://honeys.nyc/events/market")])
        self.assertEqual(got[0]["description"], "Techno all night")
        self.assertEqual(got[0]["venue"], "Honey's")


class Registered(unittest.TestCase):
    def test_new_sources_are_scraped(self):
        names = {v["name"] for v in scrapers.VENUES}
        for n in ("Iridium (TicketWeb)", "Berlin (TicketWeb)", "The People's Forum (own calendar)",
                  "New York City Center (own calendar)", "Stone Circle Theatre (own calendar)",
                  "Red Eye NY (own calendar)", "Honey's (own calendar)", "99 Scott", "Magic Hour Rooftop"):
            self.assertIn(n, names)


if __name__ == "__main__":
    unittest.main()
