"""The sidebar's Featured Guides come first (above the lotteries) and every link points at a real hub."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import seo  # noqa: E402
import template as T  # noqa: E402


class FeaturedGuidesTests(unittest.TestCase):
    def test_featured_guides_lead_the_sidebar(self):
        html = T.render_page({"generated_at": datetime.now(timezone.utc).isoformat(), "venues": []})
        aside = html[html.index('<aside class="useful">'):]
        featured = aside.index("Featured Guides")
        self.assertLess(featured, aside.index("Useful links"))
        if "Deals &amp; lotteries" in aside:
            self.assertLess(featured, aside.index("Deals &amp; lotteries"))

    def test_every_featured_link_is_a_built_page(self):
        pages = set(seo.HUBS) | {seo.GUIDE_SLUG, "free-museum-days"}
        from datetime import date
        for _icon, _label, _color, links in T._featured_guides(date(2026, 12, 1)):
            for href, _text in links:
                self.assertIn(href.split("#")[0].rstrip("/"), pages, href)

    def test_curated_picks_are_highlights_things_to_do_and_free_museum_days(self):
        # Matches Boston: the weekend/weekday guides redirect to /highlights/ and left the sidebar.
        self.assertEqual([h for h, _ in T.FEATURED_GUIDES[0][3]], ["highlights/", "things-to-do/", "free-museum-days/"])

    def test_only_curated_pages_are_featured(self):
        import comedy_hub
        carousel_hubs = {slug for slug, h in seo.HUBS.items() if h.get("style") in comedy_hub.PROFILES}
        curated = carousel_hubs | {"film", "highlights", "dance-parties", "edm", seo.GUIDE_SLUG, "summer-camps", "holiday", "free-museum-days"}
        from datetime import date
        hrefs = [h.split("/")[0] for g in T._featured_guides(date(2026, 12, 1)) for h, _ in g[3]]
        self.assertEqual([h for h in hrefs if h not in curated], [])
        for plain in ("free", "jazz", "art", "talks", "food-drink", "trivia", "board-games", "run-clubs", "outdoors", "tech"):
            self.assertNotIn(plain, hrefs)
            self.assertIn(plain, seo.HUBS)   # the pages stay up

    def test_holiday_guide_not_featured_unless_switched_on(self):
        from datetime import date
        from unittest import mock
        hrefs = lambda d: [h for g in T._featured_guides(d) for h, _ in g[3]]  # noqa: E731
        self.assertNotIn("holiday/", hrefs(date(2026, 12, 20)))
        with mock.patch.object(T, "FEATURE_HOLIDAY_GUIDE", True):
            self.test_holiday_guide_only_in_season()

    def test_holiday_guide_only_in_season(self):
        from datetime import date
        if not T.FEATURE_HOLIDAY_GUIDE:
            return  # run by the test above with the switch on
        hrefs = lambda d: [h for g in T._featured_guides(d) for h, _ in g[3]]  # noqa: E731
        self.assertIn("holiday/", hrefs(date(2026, 11, 29)))
        self.assertIn("holiday/", hrefs(date(2027, 1, 3)))
        self.assertNotIn("holiday/", hrefs(date(2027, 1, 6)))
        self.assertNotIn("holiday/", hrefs(date(2027, 8, 1)))


class HeaderBar(unittest.TestCase):
    def test_art_pages_are_in_the_bar(self):
        nav = seo._hub_nav("music")
        self.assertIn('href="../exhibitions/">Exhibitions</a>', nav)
        self.assertIn('href="../free-museum-days/">Free Museum Days</a>', nav)
        self.assertIn('class="active"', seo._hub_nav("exhibitions"))

    def test_comedy_and_film_are_in_the_bar(self):
        for slug, label in (("comedy", "Comedy"), ("film", "Film")):
            nav = seo._hub_nav(slug)
            self.assertIn(f'<a href="../{slug}/" class="active" aria-current="page">{label}</a>', nav)
            self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('href="../film/"', seo._hub_nav("dance-parties"))

    def test_a_page_outside_the_bar_is_added_highlighted(self):
        nav = seo._hub_nav("tech")
        self.assertIn('href="../tech/" class="active" aria-current="page"', nav)


if __name__ == "__main__":
    unittest.main()
