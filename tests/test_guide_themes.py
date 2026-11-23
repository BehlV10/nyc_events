"""Light/dark mode on every guide page, including the styled ones."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hub_theme  # noqa: E402
import seo  # noqa: E402


class GuideThemes(unittest.TestCase):
    def test_every_guide_has_the_toggle_and_sets_the_mode_before_paint(self):
        for slug in seo.HUBS:
            html = seo.render_hub_page(slug, [])
            self.assertIn('id="hub-theme-toggle"', html, slug)
            self.assertLess(html.index(hub_theme.THEME_HEAD_JS), html.index("<style>"), slug)
            self.assertIn(hub_theme.THEME_TOGGLE_JS, html, slug)

    def test_styled_guides_get_their_other_mode(self):
        for style, mode in (("kids", "dark"), ("camps", "dark"), ("markets", "dark"), ("edm", "light"), ("film", "light")):
            slug = next(s for s, h in seo.HUBS.items() if h.get("style") == style)
            html = seo.render_hub_page(slug, [])
            self.assertIn(hub_theme.STYLE_CSS[style], html, slug)
            self.assertIn(f'[data-theme="{mode}"]', hub_theme.STYLE_CSS[style], style)
            # Overrides come right after the shared CSS and the page's own CSS, so they win ties.
            self.assertIn(hub_theme.BASE_CSS, html.split(hub_theme.STYLE_CSS[style])[0], slug)

    def test_plain_guides_get_no_styled_overrides(self):
        html = seo.render_hub_page("comedy-nyc", [])
        for css in hub_theme.STYLE_CSS.values():
            self.assertNotIn(css, html)


if __name__ == "__main__":
    unittest.main()
