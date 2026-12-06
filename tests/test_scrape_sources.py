"""scripts/scrape_sources.py: pick a few sources and swap their events into events.json."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrape_sources as S  # noqa: E402


class ScrapeSources(unittest.TestCase):
    def test_pick_by_name_and_pattern(self):
        venues = [{"name": "Bar Bayeux"}, {"name": "NYC Trivia List"}, {"name": "Other"}]
        self.assertEqual([v["name"] for v in S.pick(venues, {"Bar Bayeux"}, ["trivia list"])],
                         ["Bar Bayeux", "NYC Trivia List"])

    def test_sources_in_areas_skips_citywide_feeds(self):
        ch = {"venue": "Somewhere", "lat": 40.6781, "lng": -73.9573}      # Crown Heights
        far = {"venue": "Elsewhere", "lat": 40.7580, "lng": -73.9855}     # Times Square
        data = {"venues": [{"venue": "Local", "events": [dict(ch, name="a"), dict(ch, name="b")]},
                           {"venue": "Citywide", "events": [dict(ch, name="c"), dict(ch, name="d")]
                            + [dict(far, name=str(i)) for i in range(20)]},
                           {"venue": "One-off", "events": [dict(ch, name="e")]}]}
        self.assertEqual(S.sources_in_areas(data, ["crown-heights"]), {"Local"})

    def test_merge_replaces_adds_and_keeps_failed(self):
        data = {"generated_at": "old", "venues": [{"venue": "A", "events": [1]}, {"venue": "B", "events": [2]}]}
        kept = S.merge(data, [{"venue": "A", "events": [3]}, {"venue": "B", "events": [], "error": "403"},
                              {"venue": "C", "events": [4]}])
        self.assertEqual([(r["venue"], r["events"]) for r in data["venues"]], [("A", [3]), ("B", [2]), ("C", [4])])
        self.assertEqual(kept, ["B"])
        self.assertNotEqual(data["generated_at"], "old")


if __name__ == "__main__":
    unittest.main()
