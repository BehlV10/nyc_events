"""Looks of the sub pages: the holiday guide's dark mode, and prices."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import event_prices  # noqa: E402
import hub_theme  # noqa: E402
import markets_hub  # noqa: E402
import seo  # noqa: E402


class Theme(unittest.TestCase):
    def test_every_markets_look_has_its_dark_colors(self):
        """/holiday/ had a style name of its own and no colors for it, so dark mode was dark on dark."""
        self.assertEqual(seo.HUBS["holiday"]["style"], "holiday")
        self.assertIn('[data-theme="dark"]', hub_theme.STYLE_CSS["holiday"])

    def test_empty_distance_pill_stays_hidden(self):
        with open(markets_hub.__file__, encoding="utf-8") as f:
            self.assertIn(".mk-dist-badge[hidden] { display: none; }", f.read())


class Prices(unittest.TestCase):
    def test_markup_becomes_a_price(self):
        """NYU's ticket table came through as HTML and was printed on the card."""
        rows = [{"events": [{"price": "<p><strong>$24*- NYU Students</strong></p><p>$109 - General</p>"},
                            {"price": "<p>See site</p>"}, {"price": "$20"}]}]
        event_prices.drop_non_prices(rows)
        got = [e["price"] for e in rows[0]["events"]]
        self.assertRegex(got[0], r"^\$24\D+109$")
        self.assertEqual(got[1:], [None, "$20"])


if __name__ == "__main__":
    unittest.main()
