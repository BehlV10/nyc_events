"""Tests for neighborhood discovery, outer-borough Luma matching, and studio sweep signals."""
import os
import sys
import unittest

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
        for slug, ring in SW.AREAS.items():
            self.assertLessEqual(len(ring), 40, f"{slug} ring has {len(ring)} vertices")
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


if __name__ == "__main__":
    unittest.main()
