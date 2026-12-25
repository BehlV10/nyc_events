"""Tests for neighborhood_themes.py and the /neighborhoods-v2/ preview pages."""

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
import neighborhood_v2 as V2  # noqa: E402
from test_neighborhood_pages import SITE, _sample  # noqa: E402


class NeighborhoodV2Test(unittest.TestCase):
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

    def test_v2_pages_written_noindex_with_shapes_json(self):
        with tempfile.TemporaryDirectory() as d:
            hoods = N.neighborhood_index(_sample())
            N.write_neighborhood_pages(d, hoods, SITE)
            V2.write_v2_neighborhood_pages(d, hoods, SITE)
            with open(os.path.join(d, "neighborhoods-v2", "east-village", "index.html"), encoding="utf-8") as f:
                ev_html = f.read()
            self.assertIn('content="noindex, follow"', ev_html)
            self.assertIn('data-arch="stage"', ev_html)
            self.assertIn('class="hood-svg"', ev_html)
            self.assertIn('class="mta-row"', ev_html)
            self.assertIn('id="hood-pulse"', ev_html)
            self.assertIn('id="hood-combo-rule"', ev_html)
            self.assertIn('placeholder="Find a neighborhood"', ev_html)

            with open(os.path.join(d, "neighborhoods-v2", "mix", "index.html"), encoding="utf-8") as f:
                mix_html = f.read()
            self.assertIn('content="noindex, follow"', mix_html)
            self.assertIn('class="hood-svg"', mix_html)  # NYC outline present on first paint

            with open(os.path.join(d, "neighborhoods-v2", "shapes.json"), encoding="utf-8") as f:
                shapes = json.load(f)
            self.assertIn("east-village", shapes["hoods"])
            self.assertIn("manhattan", shapes["boroughs"])
            self.assertTrue(shapes["hoods"]["east-village"]["p"])

    def test_v2_js_syntax_valid(self):
        js = re.sub(r"^<script>|</script>$", "", V2._V2_JS.strip())
        proc = subprocess.run(["node", "--check"], input=js, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
