"""Every NYC subpage carries the same header bar, in the same order (Music and EDM included)."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import exhibitions  # noqa: E402
import guide_hubs  # noqa: E402
import hub_theme  # noqa: E402
import policy_pages  # noqa: E402
import seo  # noqa: E402

BAR = ["../", "../feed/", "../things-to-do/", "../highlights/", "../music/", "../dance-parties/", "../comedy/", "../theater/",
       "../film/", "../exhibitions/", "../free-museum-days/", "../markets-festivals/"]
if guide_hubs._new_years_on():
    BAR.insert(2, "../new-years-eve/")   # in season only


def links(nav):
    return re.findall(r'href="([^"]+)"', nav)


class SharedHeader(unittest.TestCase):
    def test_same_bar_on_every_page(self):
        for slug in (None, "music", "dance-parties", "theater", "jazz", "tech", "kids-family"):
            self.assertEqual(links(seo._hub_nav(slug))[:len(BAR)], BAR, slug)

    def test_neighborhoods_menu_is_in_the_bar(self):
        import neighborhood_pages as N
        nav = seo._hub_nav("neighborhoods")
        bar, menus = nav.split("</div>", 1)
        self.assertIn('class="hood-menu-btn in-strip active" data-hood-menu', bar)
        self.assertEqual(menus.count('id="hood-menu"'), 1)
        for title, items in guide_hubs.HOOD_MENU:
            for slug, _label in items:
                self.assertIn(f'href="../neighborhoods/{slug}/"', menus)
                self.assertTrue(N.area_info(slug), slug)
                self.assertEqual(N._borough_label(slug), title, slug)

    def test_my_feed_stands_out_and_neighborhoods_does_not(self):
        """My Feed is second, Neighborhoods sits beside More, and only My Feed is outlined, in the bar and not in the More menu."""
        nav = seo._hub_nav("music")
        bar, menus = nav.split('class="hub-more-btn"', 1)
        self.assertRegex(bar, r'<a href="\.\./"[^>]*>All Events</a>\s*<a href="\.\./feed/" class="nav-hi">My Feed</a>')
        self.assertRegex(bar, r'</div><a href="\.\./neighborhoods/" class="hood-menu-btn" data-hood-menu[^>]*>Neighborhoods.*</a><button type="button" $')
        more, hoods = menus.split('id="hood-menu"', 1)
        self.assertIn('<ul><li><a href="../feed/">My Feed</a></li>', more)
        self.assertIn('<li><a href="../neighborhoods/" data-hood-menu>Neighborhoods&nbsp;▾</a></li>', more)
        self.assertNotIn("/feed/", hoods)
        self.assertIn('<a href="../feed/" class="nav-hi active" aria-current="page">My Feed</a>', seo._hub_nav("feed"))

    def test_kids_and_camps_are_under_more(self):
        bar, menus = seo._hub_nav("music").split("</div>", 1)
        for slug in ("kids-family", "summer-camps"):
            self.assertNotIn(f"../{slug}/", bar)
            self.assertIn(f'href="../{slug}/"', menus)
        self.assertIn('class="active" aria-current="page">Kids &amp; Family</a>', seo._hub_nav("kids-family"))

    def test_dance_parties_label(self):
        self.assertIn('href="../dance-parties/" class="active" aria-current="page">Dance Parties</a>', seo._hub_nav("dance-parties"))
        self.assertNotIn("DJ &amp; EDM", seo._hub_nav(None))

    def test_policy_pages_use_the_bar(self):
        html = policy_pages.render_policy_page("privacy", "https://example.com", seo._hub_nav("privacy"))
        self.assertIn('<nav class="hub-nav">', html)
        for href in BAR:
            self.assertIn(f'href="{href}"', html)
        self.assertIn('aria-current="page">Privacy</a>', html)
        self.assertIn("hub-theme-toggle", html)

    def test_more_sits_outside_the_scrolling_links(self):
        for slug in (None, "tech"):
            scroller, rest = seo._hub_nav(slug).split("</div>", 1)
            self.assertTrue(scroller.startswith('<div class="hub-nav-links">'))
            self.assertNotIn("hub-more-btn", scroller)
            self.assertIn("hub-more-btn", rest)
        css = hub_theme.SITE_CSS
        self.assertNotIn("position:sticky", re.search(r"\.hub-more-btn \{[^}]*\}", css).group(0))
        self.assertIn("overflow-x:auto", re.search(r"\.hub-nav-links \{[^}]*\}", css).group(0))
        self.assertIn("querySelector('.hub-nav-links')", hub_theme.SITE_JS)

    def test_bar_always_starts_at_the_left(self):
        for js in (hub_theme.SITE_JS, exhibitions.JS):
            self.assertNotIn("nav.scrollLeft", js)


if __name__ == "__main__":
    unittest.main()
