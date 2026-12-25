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

    def test_overrides_are_real_areas(self):
        self.assertEqual([s for s in T.OVERRIDES if not N.area_info(s)], [])
        self.assertTrue(T.theme_for("harlem", N.area_info("harlem"))["deck"].startswith("Historic jazz"))

    def test_every_subway_line_is_listed(self):
        self.assertLessEqual(set("1237ACENQRW"), set(T.subway_lines("midtown-times-square")))
        self.assertLessEqual(set("ACEBDFM"), set(T.subway_lines("greenwich-village")))

    def test_standouts_have_a_bar(self):
        def row(i, category, rank):
            return {"id": str(i), "d": "2030-01-02", "t": f"2030-01-02T{10 + i}:00:00-05:00", "w": "8:00", "m": "PM",
                    "n": f"Event {i}", "u": "https://x.example/", "v": f"Venue {i}", "s": "", "c": category, "q": rank}

        weak = [row(0, "dance class", 80), row(1, "cruises", 70), row(2, "music", 20), row(3, "tech", 90)]
        self.assertNotIn("st-card", V2._standouts_html(weak))
        html = V2._standouts_html(weak + [row(4, "music", 60), row(5, "comedy", 55), row(6, "theater", 75)], eligible={"4", "5"})
        self.assertEqual(re.findall(r">(Event \d)<", html), ["Event 4", "Event 5"])

    def test_v2_js_syntax_valid(self):
        js = re.sub(r"^<script>|</script>$", "", V2._V2_JS.strip())
        proc = subprocess.run(["node", "--check"], input=js, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


class Nicknames(unittest.TestCase):
    def test_only_real_areas_and_shorter_than_the_name(self):
        every = {**N.NEIGHBORHOODS, **N.city_areas()}
        self.assertEqual(set(T.NICKNAMES) - set(every), set())
        nick = {s: T.nickname(s, i["name"]) for s, i in every.items()}
        self.assertEqual([nick[s] for s in ("lower-east-side", "long-island-city-hunters-point", "green-wood-cemetery", "bedford-stuyvesant", "bushwick")],
                         ["LES", "LIC", "Green-Wood", "", ""])
        for s, k in nick.items():
            self.assertTrue(not k or len(k) < len(T.short_label(s, every[s]["name"])), s)


if __name__ == "__main__":
    unittest.main()
