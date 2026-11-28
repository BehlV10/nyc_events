"""The sidebar's Featured Guides come first (above the lotteries) and every link points at a real hub."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import roundup_guide  # noqa: E402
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
        pages = set(seo.HUBS) | {p.rstrip("/") for p in roundup_guide.roundup_guide_paths()} | {"nyc-event-highlights"}
        for _icon, _label, _color, links in T.FEATURED_GUIDES:
            for href, _text in links:
                self.assertIn(href.split("#")[0].rstrip("/"), pages, href)

    def test_curated_picks_is_just_highlights(self):
        # Matches Boston: the weekend/weekday guides redirect to /highlights/ and left the sidebar.
        self.assertEqual([h for h, _ in T.FEATURED_GUIDES[0][3]], ["highlights/"])


class HeaderBar(unittest.TestCase):
    def test_comedy_and_film_are_in_the_bar(self):
        for slug, label in (("comedy", "Comedy"), ("film", "Film")):
            nav = seo._hub_nav(slug)
            self.assertIn(f'<a href="../{slug}/" class="active" aria-current="page">{label}</a>', nav)
            self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('href="../film/"', seo._hub_nav("edm"))

    def test_a_page_outside_the_bar_is_added_highlighted(self):
        nav = seo._hub_nav("tech")
        self.assertIn('href="../tech/" class="active" aria-current="page"', nav)


if __name__ == "__main__":
    unittest.main()
