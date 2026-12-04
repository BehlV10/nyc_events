"""Picks look like Boston's: no gold side bar on the main calendar."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HighlightBars(unittest.TestCase):
    def test_main_calendar_picks_have_no_side_bar(self):
        src = open(os.path.join(ROOT, "template.py"), encoding="utf-8").read()
        for m in re.finditer(r"\.event\.(?:highlighted|spotlight)[^{]*\{\{([^}]*)\}\}", src):
            self.assertNotIn("border-left", m.group(1), m.group(0)[:80])

    def test_light_theme_picks_are_plain_rows_too(self):
        import light_theme
        css = open(light_theme.__file__, encoding="utf-8").read()
        self.assertNotIn(".event.spotlight", css)


if __name__ == "__main__":
    unittest.main()
