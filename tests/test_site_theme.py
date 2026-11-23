"""Light/dark toggle on the sub pages (plain guides and /newsletter/)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import newsletter  # noqa: E402
import seo  # noqa: E402
import site_theme  # noqa: E402


class SubpageThemeToggle(unittest.TestCase):
    def _check_themed(self, html):
        self.assertIn('id="site-theme-toggle"', html)
        # Mode is set in <head>, before the body paints.
        self.assertLess(html.index(site_theme.THEME_HEAD_JS), html.index("</head>"))
        # Light variables come after the page's own :root defaults so they win.
        self.assertLess(html.index(seo._HUB_CSS), html.index(site_theme.THEME_CSS))
        self.assertIn(site_theme.THEME_TOGGLE_JS, html)

    def test_newsletter_page_has_toggle(self):
        self._check_themed(seo.render_newsletter_page())

    def test_plain_guide_has_toggle(self):
        self._check_themed(seo.render_hub_page("comedy-nyc", []))

    def test_styled_guides_keep_their_own_palette(self):
        for slug in ("summer-camps", "edm"):
            html = seo.render_hub_page(slug, [])
            self.assertNotIn("site-theme-toggle", html, slug)
            self.assertNotIn(site_theme.THEME_HEAD_JS, html, slug)

    def test_shares_the_main_pickers_storage(self):
        self.assertIn("'nyc_events_theme'", site_theme.THEME_HEAD_JS)
        self.assertIn("prefers-color-scheme: light", site_theme.THEME_HEAD_JS)
        self.assertIn("'nyc_events_theme_manual'", site_theme.THEME_TOGGLE_JS)

    def test_newsletter_card_is_not_white(self):
        card = next(l for l in newsletter.PAGE_CSS.splitlines() if l.strip().startswith(".nl-card {"))
        self.assertNotIn("background:#fff", card)


if __name__ == "__main__":
    unittest.main()
