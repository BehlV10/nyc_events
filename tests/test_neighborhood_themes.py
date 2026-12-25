"""Tests for neighborhood_themes.py and the upgraded neighborhood pages."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import neighborhood_pages as N  # noqa: E402
import neighborhood_themes as T  # noqa: E402
from test_neighborhood_pages import SITE, _sample  # noqa: E402


class NeighborhoodThemesTest(unittest.TestCase):
    def test_subway_lines_auto_matched(self):
        self.assertIn("L", T.subway_lines("east-village"))
        self.assertIn("N", T.subway_lines("astoria"))
        self.assertIn("2", T.subway_lines("prospect-heights"))

    def test_archetypes_and_palettes(self):
        ev = T.theme_for("east-village", N.area_info("east-village"), ())
        ph = T.theme_for("prospect-heights", N.area_info("prospect-heights"), ())
        ast = T.theme_for("astoria", N.area_info("astoria"), ())
        bw = T.theme_for("bushwick", N.area_info("bushwick"), ())
        self.assertEqual(ev["arch"], "stage")
        self.assertEqual(ph["arch"], "broadsheet")
        self.assertEqual(ast["arch"], "waterfront")
        self.assertEqual(bw["arch"], "zine")
        self.assertNotEqual(ev["accent"], ph["accent"])

    def test_hero_svg_and_shapes_json_written(self):
        with tempfile.TemporaryDirectory() as d:
            N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            ev_html = open(os.path.join(d, "neighborhoods", "east-village", "index.html"), encoding="utf-8").read()
            self.assertIn('data-arch="stage"', ev_html)
            self.assertIn('class="hood-svg"', ev_html)
            self.assertIn('class="mta-row"', ev_html)
            self.assertIn('id="hood-pulse"', ev_html)
            self.assertIn('id="hood-combo-rule"', ev_html)
            self.assertIn('placeholder="Find a neighborhood"', ev_html)

            shapes_path = os.path.join(d, "neighborhoods", "shapes.json")
            self.assertTrue(os.path.exists(shapes_path))
            shapes = json.load(open(shapes_path, encoding="utf-8"))
            self.assertIn("east-village", shapes["hoods"])
            self.assertIn("manhattan", shapes["boroughs"])
            self.assertTrue(shapes["hoods"]["east-village"]["p"])

    def test_hood_js_syntax_valid(self):
        js = re.sub(r"^<script>|</script>$", "", N._HOOD_JS.strip())
        proc = subprocess.run(["node", "--check"], input=js, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
