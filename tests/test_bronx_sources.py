"""The Bronx calendars added after the Dec 2026 Bronx sweep (discovered_sources.json)."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers  # noqa: E402
from nyc_geo import outside_area  # noqa: E402

KEPT = {
    "Riverdale Neighborhood House (own calendar)": (
        ["Journaling Your Joy", "Poetry Circle", "Bread Making with Arnie Adler", "Mahjong"],
        ["Produce Distribution", "Community Food Distribution", "Jiu Jitsu", "Strong Mom Core", "Early Childhood Open House"]),
    "Riverdale Y (own calendar)": (
        ["Babka Baking Workshop", "Sister Act The Musical"],
        ["Christmas Eve \u2013 Special Hours", "Here There Are Blueberries"]),
    "Boogie Down Grind (own calendar)": (
        ["boogie down comedy", "SOLBAO SOUNDS OPEN DECK: A SONIC CAFE", "Plumbum X BxWriters Writers Workshop"],
        ["CLOSED", "Private Event", "Creo PD at Boogie Down Grind", "CREO After Hours", "Plumbum Writers Workshop"]),
    "Lehman College (own calendar)": (
        ["Percussion/ Latin Jazz Winter Celebration", "Vocal Recital with Liz Lang"],
        ["Social Work, MSW Information Session", "Career Fair", "Spring Registration Opens"]),
    "Clubhouse Cafe (own calendar)": (
        ["Writers With Attitude Presents: Reimagining Love and Desire"], ["Live on TV: Copa del Rey, League Cup"]),
    "Mind-Builders Creative Arts Center (own calendar)": (
        ["Community Open Mic Night", "Holiday Jazz Night"], ["Winter Break, No Scheduled Classes (Day 1 of 15"]),
}


class BronxSources(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "discovered_sources.json"), encoding="utf-8") as f:
            self.rows = {r["name"]: r for r in json.load(f)["sources"]}

    def test_events_kept_and_notices_dropped(self):
        for name, (keep, drop) in KEPT.items():
            rx = re.compile(self.rows[name]["drop_re"])
            for title in keep:
                self.assertIsNone(rx.search(title), (name, title))
            for title in drop:
                self.assertIsNotNone(rx.search(title), (name, title))

    def test_riverdale_y_zero_price_option_reaches_the_reader(self):
        # Its calendar software says $0 for every event, the ticketed musicals too.
        src = next(s for s in scrapers.load_discovered_sources() if s["name"] == "Riverdale Y (own calendar)")
        self.assertTrue(src["kwargs"]["drop_zero_price"])
        self.assertIn("Bronx", src["kwargs"]["address_fallback"])

    def test_pelham_library_is_westchester_not_pelham_bay(self):
        self.assertEqual(outside_area("Pelham Public Library (530 Colonial Avenue)"), "westchester_hv")
        self.assertNotEqual(outside_area("Pelham Bay Park, Bronx, NY", 40.8659, -73.8087), "westchester_hv")


if __name__ == "__main__":
    unittest.main()
