"""Tests for the 7-neighborhood expansion: fixed geo pins, new scrapers, and PWAT parser."""
import json
import os
import re
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import nyc_geo  # noqa: E402
import scrapers  # noqa: E402
import venue_night_readers  # noqa: E402
import venues_geo  # noqa: E402


PWAT_SAMPLE_HTML = """
<div class="event-article">
  <div>
    <h2>
      <time class="event-datetime" datetime="2026-12-26T02:00">Sat, Dec 26, 2:00 pm</time>
      <time class="event-time">2:00 PM - 4:00 PM</time>
    </h2>
    <strong class="event-price">$44-$49</strong>
  </div>
  <div class="event-title">
    <a href="/studio/queens-forest-hills/event/4402403/">Vintage Polo Bears (Choose Your Favorite)</a>
  </div>
</div>
<div class="event-article">
  <div>
    <h2>
      <time class="event-datetime" datetime="2026-12-20T07:00">Sun, Dec 20, 7:00 pm</time>
    </h2>
    <strong class="event-price">$45</strong>
  </div>
  <div class="event-title">
    <a href="/studio/queens-forest-hills/event/4400001/">Past Event Should Be Skipped</a>
  </div>
</div>
"""


class SevenNeighborhoodSourcesTest(unittest.TestCase):
    def test_multi_location_pins_no_longer_collide(self):
        # Hex & Company East Side must land in UES, not Morningside Heights
        east_pin = venues_geo.known_pin("Hex & Company East Side")
        self.assertIsNotNone(east_pin)
        self.assertEqual(nyc_geo.neighborhood_at(*east_pin), "Upper East Side-Lenox Hill-Roosevelt Island")

        usq_pin = venues_geo.known_pin("Hex & Company Union Square")
        self.assertIsNotNone(usq_pin)
        self.assertEqual(nyc_geo.neighborhood_at(*usq_pin), "Greenwich Village")

        # Alamo Drafthouse Lower Manhattan & Staten Island must not map to Downtown Brooklyn
        lm_pin = venues_geo.known_pin("Alamo Drafthouse (Lower Manhattan)")
        self.assertIsNotNone(lm_pin)
        self.assertEqual(nyc_geo.neighborhood_at(*lm_pin), "Financial District-Battery Park City")

        si_pin = venues_geo.known_pin("Alamo Drafthouse (Staten Island)")
        self.assertIsNotNone(si_pin)
        self.assertNotEqual(nyc_geo.neighborhood_at(*si_pin), "Downtown Brooklyn-DUMBO-Boerum Hill")

        bk_pin = venues_geo.known_pin("Alamo Drafthouse (Downtown Brooklyn)")
        self.assertIsNotNone(bk_pin)
        self.assertEqual(nyc_geo.neighborhood_at(*bk_pin), "Downtown Brooklyn-DUMBO-Boerum Hill")

    def test_previously_unpinned_and_new_venues_map_to_expected_ntas(self):
        expected = {
            "Cinemart Cinemas (Forest Hills)": "Forest Hills",
            "Painting with a Twist (Forest Hills)": "Forest Hills",
            "Forest Hills Station House": "Forest Hills",
            "Word Up Community Bookshop": "Washington Heights",
            "NoMAA Uptown Arts Calendar": "Washington Heights",
            "Inwood Art Works": "Inwood",
            "59E59 Theaters": "Upper East Side-Carnegie Hill",
            "The Jewish Museum": "Upper East Side-Carnegie Hill",
            "Albertine Books": "Upper East Side-Carnegie Hill",
            "Rodney's Comedy Club": "Upper East Side-Lenox Hill-Roosevelt Island",
            "Theatre for a New Audience": "Fort Greene",
            "Polonsky Shakespeare Center": "Fort Greene",
            "651 ARTS": "Fort Greene",
            "Irondale": "Fort Greene",
            "Issue Project Room": "Brooklyn Heights",
            "e-flux Screening Room": "Clinton Hill",
            "Other Half Brewing": "Carroll Gardens-Cobble Hill-Gowanus-Red Hook",
            "Powerhouse Arts": "Carroll Gardens-Cobble Hill-Gowanus-Red Hook",
            "Thalia Spanish Theatre": "Sunnyside",
            "Claret Wine Bar": "Sunnyside",
            "Sean Og's Irish Pub": "Woodside",
        }
        for venue, nta in expected.items():
            pin = venues_geo.known_pin(venue)
            self.assertIsNotNone(pin, f"Missing pin for {venue}")
            self.assertEqual(nyc_geo.neighborhood_at(*pin), nta, f"Wrong NTA for {venue}")

    def test_parse_painting_with_a_twist(self):
        events = venue_night_readers.parse_painting_with_a_twist(
            PWAT_SAMPLE_HTML,
            "https://www.paintingwithatwist.com/studio/queens-forest-hills/calendar/",
            venue="Painting with a Twist (Forest Hills)",
            address="97-14 Metropolitan Ave, Forest Hills, NY 11375",
            today=date(2026, 12, 24),
        )
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(ev["name"], "Vintage Polo Bears (Choose Your Favorite)")
        # 2:00 PM EST on Dec 26 -> 19:00 UTC (not 02:00!)
        self.assertEqual(ev["date"], "2026-12-26T19:00:00+00:00")
        self.assertEqual(ev["price"], "$44-$49")
        self.assertEqual(ev["url"], "https://www.paintingwithatwist.com/studio/queens-forest-hills/event/4402403/")
        self.assertEqual(ev["venue"], "Painting with a Twist (Forest Hills)")

    def test_drop_re_filters(self):
        with open(os.path.join(ROOT, "discovered_sources.json"), encoding="utf-8") as f:
            rows = {r["name"]: r for r in json.load(f)["sources"]}

        cb6_rx = re.compile(rows["Brooklyn Community Board 6 (own calendar)"]["drop_re"])
        self.assertIsNone(cb6_rx.search("Holiday Market at Strong Rope Brewery"))
        self.assertIsNone(cb6_rx.search("Grown-Up Bike Bus"))
        self.assertIsNotNone(cb6_rx.search("Alternate Side Parking Suspended"))
        self.assertIsNotNone(cb6_rx.search("ASP Suspended — Christmas Day"))
        self.assertIsNotNone(cb6_rx.search("Land Use Committee Meeting"))

        chr_rx = re.compile(rows["Church of the Heavenly Rest (own calendar)"]["drop_re"])
        self.assertIsNone(chr_rx.search("Candlelight String Quartet Concert"))
        self.assertIsNotNone(chr_rx.search("Online, lay-led Compline"))
        self.assertIsNotNone(chr_rx.search("Sunday Holy Eucharist"))

    def test_new_scrapers_registered(self):
        names = {v["name"] for v in scrapers.VENUES}
        for required in (
            "Painting with a Twist - Forest Hills (own calendar)",
            "The Stumble Inn Friday DJ (own page)",
            "The Stumble Inn Saturday DJ (own page)",
            "Claret Wine Bar Friday live music (own page)",
            "Sean Og's Irish Pub Friday live music (own page)",
            "Bohemian National Hall (own calendar)",
            "Church of the Heavenly Rest (own calendar)",
            "651 ARTS (own calendar)",
            "Powerhouse Arts (own calendar)",
            "Brooklyn Community Board 6 (own calendar)",
            "Inwood Art Works (own calendar)",
            "Hispanic Society Museum & Library (own calendar)",
            "Dyckman Farmhouse Museum (own calendar)",
            "Forest Hills Station House Trivia (Let's Go Trivia)",
            "Bronx Alehouse Trivia (Let's Go Trivia)",
            "The Bronx Brewery Trivia (Let's Go Trivia)",
            "Dakota's Bronx Trivia (Let's Go Trivia)",
        ):
            self.assertIn(required, names)


if __name__ == "__main__":
    unittest.main()
