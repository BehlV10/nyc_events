"""Tests for neighborhood discovery, outer-borough Luma matching, and studio sweep signals."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "scripts"))

import scrapers as S  # noqa: E402
import discover_reddit as R  # noqa: E402
import sweep_neighbourhood as SW  # noqa: E402


class NeighborhoodDiscoveryTests(unittest.TestCase):
    def test_luma_near_nyc_accepts_outer_borough_hidden_addresses(self):
        for loc in (
            "Astoria (RSVP for address)",
            "Ridgewood (RSVP for address)",
            "Park Slope (RSVP for address)",
            "Harlem (RSVP for address)",
            "Long Island City (RSVP for address)",
            "Bed-Stuy (RSVP for address)",
            "Forest Hills (RSVP for address)",
            "Mott Haven (RSVP for address)",
            "Ditmas Park (RSVP for address)",
            "Bayside (RSVP for address)",
        ):
            self.assertTrue(
                S._near_nyc({"name": "Pottery Workshop", "venue": loc}),
                f"Expected _near_nyc to accept {loc}",
            )
        for loc in (
            "Astoria (Online)",
            "Austin, TX",
            "Glendale, CA",
            "Chelsea, London",
            "Green Room (RSVP for address)",
            "Silver Lake (RSVP for address)",
            "South Beach (RSVP for address)",
            "Charleston (RSVP for address)",
            "Union Square, San Francisco",
        ):
            self.assertFalse(
                S._near_nyc({"name": "Pottery", "venue": loc}),
                f"Expected _near_nyc to reject {loc}",
            )
        self.assertFalse(S._near_nyc({"name": "Zoom Pottery", "venue": "Astoria (RSVP for address)"}))

    def test_near_nyc_keeps_new_york_addresses_that_name_other_places(self):
        for loc in ("Austin Street, Forest Hills", "Boston Road, Bronx", "India Street, Greenpoint, Brooklyn",
                    "Paris Theater, Manhattan", "Berlin, East Village, New York", "London Terrace, Chelsea",
                    "Canada House, Midtown", "Bar, in Brooklyn", "Studio, or Bushwick", "Brooklyn, me and you",
                    "The Paris, London, Brooklyn, NY 11201", "Jamaica, Queens", "Kensington, Brooklyn",
                    "263 W 86th St, New York, SC 10024", "Far Rockaway", "Rockaway Beach",
                    "Hell\u2019s Kitchen"):
            self.assertTrue(S._near_nyc({"name": "Pottery", "venue": loc}), loc)
        self.assertTrue(S._near_nyc({"name": "Pottery", "venue": "Paris", "neighborhood": "Chelsea"}))

    def test_near_nyc_rejects_towns_elsewhere(self):
        for loc in ("Rockaway, NJ", "Richmond Hill, Ontario", "Kensington (RSVP for address)", "Kensington, MD",
                    "Brooklyn, OH", "Chelsea, MA 02150, USA", "Brooklyn Bowl, Philadelphia", "Sunset Park, Tampa"):
            self.assertFalse(S._near_nyc({"name": "Pottery", "venue": loc}), loc)
        self.assertFalse(S._near_nyc({"name": "Pottery", "venue": "Soho House", "neighborhood": "London"}))

    def test_neighborhoods_still_match_without_the_data_file(self):
        with mock.patch("builtins.open", side_effect=FileNotFoundError):
            rx = S._build_nyc_hidden_loc_re()
        for name in ("Astoria", "Harlem", "Mott Haven", "Bed-Stuy"):
            self.assertTrue(rx.search(name), name)

    def test_astoria_luma_calendars_seeded(self):
        for cal_id in ("cal-U7KGMwCAA2v4w5g", "cal-6BTpkiNCZaLsB3T", "cal-TBQVZki7Wd086Ah"):
            self.assertIn(cal_id, S.LUMA_CALENDAR_SEEDS)

    def test_discover_reddit_includes_neighborhood_subs_and_partiful_events(self):
        for sub in ("astoria", "ridgewood", "Bushwick", "parkslope", "Harlem"):
            self.assertIn(sub, R.SUBREDDITS)
        self.assertEqual(
            R.lead_for("https://partiful.com/e/7XXZdLt487AVbf1XkGto")[:2],
            ("partiful_event", "7XXZdLt487AVbf1XkGto"),
        )

    def test_every_lead_kind_can_be_reported(self):
        for kind, _, _ in R._PATHS:
            self.assertIn(kind, R._HOW)
            self.assertIn(kind, R._KIND_LABEL)
        leads = R.rank([("https://partiful.com/e/7XXZdLt487AVbf1XkGto", "astoria", "p1", "/r/x", 0)], {})
        self.assertIn("Partiful Event", R.report(leads, 1, 1))

    def test_sweep_neighbourhood_covers_all_nyc_and_maker_studios(self):
        self.assertGreaterEqual(len(SW.AREAS), 240)
        for slug, rings in SW.AREAS.items():
            for ring in rings:
                self.assertLessEqual(len(ring), SW.MAX_POINTS, f"{slug} outline has {len(ring)} points")
        for slug, ring in SW._HAND_DRAWN.items():
            self.assertIn(ring, SW.AREAS[slug], f"{slug} lost its hand-drawn outline")
        for boro in ("manhattan", "brooklyn", "queens", "bronx", "staten-island"):
            self.assertIn(boro, SW.GROUPS)
            self.assertGreater(len(SW.GROUPS[boro]), 10)
        q = SW.overpass_query(SW.AREAS["ridgewood"])
        self.assertIn('["craft"~"', q)
        self.assertIn('["office"~"', q)
        self.assertIn("coworking_space", q)
        self.assertIn("pottery", q)
        sigs = SW.signals(['<a href="/collections/workshops">Pottery Classes</a>'])
        self.assertIn("workshops/classes", sigs)

    def test_sweep_outlines_cover_whole_neighborhoods(self):
        """Neighborhoods come in several shapes (Bushwick, Harlem, Inwood): all of the sizeable ones count."""
        with open(os.path.join(ROOT, "nyc_neighborhoods.json"), encoding="utf-8") as f:
            data = json.load(f)["neighborhoods"]
        for name, slug in (("Bushwick", "bushwick"), ("Harlem", "harlem"), ("Inwood", "inwood"),
                           ("Washington Heights", "washington-heights"), ("Crown Heights", "crown-heights")):
            real = sum(SW._size(p[0]) for p in data[name]["polygons"])
            shapes = [r for r in SW.AREAS[slug] if r not in SW._HAND_DRAWN.values()]
            self.assertGreater(sum(map(SW._size, shapes)) / real, 0.95, name)

    def _sweep(self, out, answers):
        """One run over prospect-heights+park; answers: {area: places or None}. Returns the areas asked for."""
        asked = []

        def places(area):
            asked.append(area)
            return answers[area]
        with mock.patch.object(SW, "places", places), \
                mock.patch.object(SW, "known_coverage", return_value=(set(), set())), \
                mock.patch.object(SW, "probe", side_effect=lambda p: {**p, "status": "no calendar"}) as probe, \
                mock.patch.object(sys, "argv", ["sweep", "prospect-heights+park", "--out", out]):
            try:
                SW.main()
                finished = True
            except SystemExit:
                finished = False
        return asked, probe.call_count, finished

    def test_sweep_saves_and_resumes_when_overpass_refuses(self):
        def place(area, name):
            return {"area": area, "name": name, "website": f"https://{name}.com", "lat": 40.67, "lng": -73.97}
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.json")
            first = {"prospect-heights": [place("prospect-heights", "one")], "prospect-park": None}
            self.assertEqual(self._sweep(out, first), (["prospect-heights", "prospect-park"], 1, False))
            with open(out) as f:
                self.assertEqual([r["name"] for r in json.load(f)], ["one"])
            second = {"prospect-park": [place("prospect-park", "two")]}
            self.assertEqual(self._sweep(out, second), (["prospect-park"], 1, True))
            with open(out) as f:
                self.assertEqual([r["name"] for r in json.load(f)], ["one", "two"])
            self.assertEqual(os.listdir(d), ["o.json"])

    def test_refused_area_stops_the_sweep_and_goes_last_next_time(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.json")
            refused = {"prospect-heights": None, "prospect-park": []}
            self.assertEqual(self._sweep(out, refused)[0], ["prospect-heights"])
            self.assertEqual(self._sweep(out, refused)[0], ["prospect-park", "prospect-heights"])


if __name__ == "__main__":
    unittest.main()
