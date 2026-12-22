"""Home-page categories (Dec 2026 split, Boston's layout): comedy sits with theater under Stage,
games and trivia get their own box, food and community no longer share a catch-all, and Arts &
culture has Art / Books / Talks / Film sub-filters. Old bucket names still work in links."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402

bucket = scrapers.category_bucket


class CategoryBuckets(unittest.TestCase):
    def test_stage_holds_theater_and_comedy(self):
        self.assertEqual(bucket("theater"), "Stage")
        self.assertEqual(bucket("comedy"), "Stage")

    def test_games_have_their_own_bucket(self):
        self.assertEqual(bucket("gaming"), "Games & trivia")
        self.assertEqual(bucket("games"), "Games & trivia")

    def test_old_catch_all_is_split(self):
        self.assertEqual(bucket("food"), "Food & drink")
        self.assertEqual(bucket("community"), "Community")
        self.assertEqual(bucket("other"), "Community")
        self.assertEqual(bucket(None), "Community")
        self.assertEqual(bucket("something-new"), "Community")

    def test_stray_scraper_values_land_in_their_real_bucket(self):
        # These used to fall through to the catch-all.
        for cat in ("party", "nightlife", "classical", "karaoke"):
            self.assertEqual(bucket(cat), "Music & nightlife", cat)
        self.assertEqual(bucket("fitness"), "Outdoors & active")
        self.assertEqual(bucket("stage"), "Stage")
        self.assertEqual(bucket("arts"), "Arts & culture")

    def test_arts_subcategories_cover_the_arts_bucket(self):
        subs = {k for k, _ in scrapers.ARTS_SUBCATEGORIES}
        arts = set(dict(scrapers.CATEGORY_BUCKETS)["Arts & culture"]) - {"arts"}
        self.assertEqual(subs, arts)
        self.assertNotIn("comedy", subs)

    def test_nyc_only_and_default_off_buckets_kept(self):
        names = [b for b, _ in scrapers.CATEGORY_BUCKETS]
        for b in ("Boat Parties & Cruises", "Deals & Specials", "Dance Classes", "Ticketed Experiences"):
            self.assertIn(b, names)
        self.assertNotIn("Social & community", names)
        self.assertNotIn("Theater", names)

    def test_every_category_maps_to_one_bucket(self):
        seen = {}
        for b, cats in scrapers.CATEGORY_BUCKETS:
            for c in cats:
                self.assertNotIn(c, seen, f"{c} in {seen.get(c)} and {b}")
                seen[c] = b

    def test_legacy_names_point_at_current_buckets(self):
        names = {b for b, _ in scrapers.CATEGORY_BUCKETS}
        for old, new in scrapers.LEGACY_BUCKETS.items():
            self.assertNotIn(old, names)
            self.assertTrue(set(new) <= names, old)
        self.assertEqual(set(scrapers.LEGACY_BUCKETS["Social & community"]),
                         {"Games & trivia", "Food & drink", "Community"})


class HubLinks(unittest.TestCase):
    def test_hub_links_name_current_buckets(self):
        import re
        from urllib.parse import unquote_plus
        import seo
        import sf_hubs
        names = {b for b, _ in scrapers.CATEGORY_BUCKETS}
        for m in (seo, sf_hubs):
            with open(m.__file__, encoding="utf-8") as f:
                src = f.read()
            for q in re.findall(r'"#cat=([^"&]+)', src):
                for name in unquote_plus(q).split(","):
                    self.assertIn(name, names, q)

    def test_theater_hub_does_not_pull_in_comedy(self):
        import seo
        hub = seo.HUBS["theater"]
        self.assertNotEqual(hub.get("bucket"), "Stage")
        self.assertEqual(hub.get("cats"), {"theater"})


if __name__ == "__main__":
    unittest.main()
