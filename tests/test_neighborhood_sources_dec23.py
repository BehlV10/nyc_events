"""Tests for the Dec 2026 NYC neighborhood sweep sources and venue pins."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import neighborhood_pages  # noqa: E402
import scrapers  # noqa: E402
import venues_geo  # noqa: E402

KEPT = {
    "Next Move Cafe (own calendar)": (
        ["Casual Board Game meetup", "MTG Commander Night", "Riftbound Legacy Prerelease"],
        ["Closed for Holiday", "Private Event - Birthday"],
    ),
    "Marshall Chess Club (own calendar)": (
        ["WEEKLY U2200 / U1600 (Rd 6)", "$700 FIDE BLITZ", "Adult Class"],
        ["CLUB CLOSED - Christmas Eve", "CLUB CLOSED - Merry Christmas!", "Club Closed for Maintenance"],
    ),
    "Sunny's Bar (own calendar)": (
        ["Smokey's Roundup", "Tone's Bluegrass Jam", "New Years Eve Party with the Charlie Burnham Band"],
        ["Closed for Christmas", "Private Party"],
    ),
    "Parklife (own calendar)": (
        ["Trivia @ Parklife", "RuPaul's Drag Race Season 19 Premiere Watch Party"],
        ["Closed for New Year's Day", "Private Event"],
    ),
}

EXPECTED_PINS = {
    "The Merry Meeple": "fort-greene",
    "Next Move Cafe": "bensonhurst",
    "Marshall Chess Club": "greenwich-village",
    "The Corner Bookstore": "upper-east-side-carnegie-hill",
    "P.I.T. Records and Books": "williamsburg",
    "Sunny's Bar": "carroll-gardens-cobble-hill-gowanus-red-hook",
    "Parklife": "carroll-gardens-cobble-hill-gowanus-red-hook",
    "Kissa Kissa": "crown-heights",
    "Camp Friendship": "park-slope",
    "Tryon Public House": "inwood",
    "Bat Haus": "williamsburg",
    "Buunni Coffee - Haven Plaza": "washington-heights",
    "Lithos Mediterranean Cuisine": "financial-district-battery-park-city",
}


class NeighborhoodSweepDec23Tests(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "discovered_sources.json"), encoding="utf-8") as f:
            self.rows = {r["name"]: r for r in json.load(f)["sources"]}

    def test_drop_re_keeps_events_and_drops_closures(self):
        for name, (keep, drop) in KEPT.items():
            rx = re.compile(self.rows[name]["drop_re"])
            for title in keep:
                self.assertIsNone(rx.search(title), (name, title))
            for title in drop:
                self.assertIsNotNone(rx.search(title), (name, title))

    def test_ical_sources_define_readable_fallback_links(self):
        for name in (
            "Next Move Cafe (own calendar)",
            "Marshall Chess Club (own calendar)",
            "Sunny's Bar (own calendar)",
        ):
            row = self.rows[name]
            self.assertEqual(row["scraper"], "ical")
            self.assertTrue(row.get("links", {}).get("").startswith("https://"), name)
            self.assertFalse(row["links"][""].endswith(".ics"), name)

    def test_discovered_sources_load_cleanly(self):
        loaded = {s["name"]: s for s in scrapers.load_discovered_sources()}
        for name in (
            "The Merry Meeple (own calendar)",
            "Next Move Cafe (own calendar)",
            "Marshall Chess Club (own calendar)",
            "The Corner Bookstore (own calendar)",
            "P.I.T. Records and Books (own calendar)",
            "HeightSites (Washington Heights & Inwood)",
            "Sunny's Bar (own calendar)",
            "Parklife (own calendar)",
            "Kissa Kissa (own calendar)",
            "New York Live Arts (own calendar)",
        ):
            self.assertIn(name, loaded)
        self.assertEqual(loaded["New York Live Arts (own calendar)"]["kwargs"]["link_re"], "/event/")
        self.assertTrue(any(v["name"] == "Brooklyn Contra" for v in scrapers.VENUES))

    def test_new_venue_pins_resolve_to_expected_neighborhoods(self):
        for venue, expected_area in EXPECTED_PINS.items():
            ev = {"venue": venue, "address": "", "name": "Test Event"}
            geo = venues_geo.resolve_event_geo(ev)
            self.assertIsNotNone(geo, venue)
            self.assertIsNotNone(geo.get("lat"), venue)
            self.assertIsNotNone(geo.get("lng"), venue)
            areas = neighborhood_pages.areas_of(geo)
            self.assertIn(expected_area, areas, (venue, areas))


if __name__ == "__main__":
    unittest.main()
