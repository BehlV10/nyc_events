import re
import unittest

import comedy_hub
import guide_hubs
import hub_theme
import line_icons
import sf_hubs
import tech_hub
import visitor_guide


class LineIcons(unittest.TestCase):
    def test_every_icon_named_exists(self):
        names = [i for p in (comedy_hub._COMEDY_STYLES, comedy_hub._MUSIC_STYLES, comedy_hub._THEATER_STYLES, comedy_hub._HIGHLIGHTS_STYLES,
                             comedy_hub._markets_styles()) for _k, _l, i in p]
        names += list(guide_hubs._ICONS.values()) + list(visitor_guide._ICONS.values()) + [c[1] for c in sf_hubs._SF_MORE_GUIDES_CARDS]
        names += [c[2] for c in tech_hub.CHANNELS]
        self.assertEqual({n for n in names if n not in line_icons.ICONS}, set())

    def test_css_draws_them_and_keeps_the_pin_on_places(self):
        self.assertIn(line_icons.CSS, hub_theme.SITE_CSS)
        for k in line_icons.ICONS:
            self.assertRegex(line_icons.CSS, re.escape(f'.li-{k},[data-ph="{k}"]') + r"[^{]*\{--li:url\('data:image/svg\+xml,")
        for place in (".hub-venue-link::before", ".ch-near::before", ".mk-near-btn::before"):
            self.assertIn(place, line_icons.CSS)


if __name__ == "__main__":
    unittest.main()
