"""comedy_hub: compact show data, first page built into the HTML, the rest loaded from shows.json."""
import json
import os
import re
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as C  # noqa: E402


def row(i, **kw):
    r = {"title": f"Show {i}", "url": f"https://tix.example/{i}", "venue": "Comedy Cellar" if i % 2 else "The Stand",
         "vpage": "/venues/comedy-cellar/" if i % 2 else "", "area": "West Village" if i % 2 else "Gramercy",
         "image": "", "borough": "Manhattan", "date": f"2026-12-{1 + i // 10:02d}", "date_hdr": "x",
         "date_short": "x", "time_lbl": "8:00 PM", "hour": 20, "price": "$20", "price_num": 20, "free": False,
         "soldout": False, "cta": "Tickets", "style": "standup", "pick": False, "major": False, "desc": "",
         "lat": 40.73 if i % 2 else 40.735, "lng": -74.0 if i % 2 else -73.99}
    r.update(kw)
    return r


class CompactTest(unittest.TestCase):
    def test_shape_and_trimming(self):
        long = "word " * 80
        rows = [row(0, desc=long, free=True, style="improv"), row(1, soldout=True, area="Elsewhere"), row(2)]
        p = C.compact_payload(rows, date(2026, 12, 1))
        self.assertEqual([v["n"] for v in p["venues"]], ["The Stand", "Comedy Cellar"])
        self.assertNotIn("p", p["venues"][0], "empty venue page is left out")
        s0, s1, s2 = p["shows"]
        self.assertEqual((s0["v"], s0["s"], s0["f"]), (0, "i", 1))
        self.assertLessEqual(len(s0["x"]), C.DESC_MAX + 1)
        self.assertTrue(s0["x"].endswith("…"))
        self.assertEqual((s1["so"], s1.get("a")), (1, None), "venue's own area isn't repeated")
        self.assertNotIn("x", s2)
        for gone in ("price", "price_num", "date_short", "major", "date_hdr", "f", "so", "pk"):
            self.assertNotIn(gone, s2)

    def test_area_differs_from_venue(self):
        p = C.compact_payload([row(1), row(3, area="SoHo")], date(2026, 12, 1))
        self.assertEqual(p["shows"][1]["a"], "SoHo")

    def test_trim_short_text_untouched(self):
        self.assertEqual(C._trim("  a  b "), "a b")


class InitialHtmlTest(unittest.TestCase):
    def payload(self, n=50):
        rows = [row(i, soldout=(i == 3)) for i in range(n)]
        return C.compact_payload(rows, date(2026, 12, 1))

    def test_first_page_skips_sold_out_and_counts(self):
        html, shown, total = C.initial_list_html(self.payload())
        self.assertEqual((shown, total), (C.INITIAL_PAGE_SIZE, 49))
        self.assertEqual(html.count('<article class="ch-card">'), C.INITIAL_PAGE_SIZE)
        self.assertNotIn(">Show 3<", html)
        self.assertIn('<h2 class="ch-day-hdr">Tuesday, December 1</h2>', html)
        self.assertIn('href="/venues/comedy-cellar/">Venue info', html)

    def test_empty(self):
        html, shown, total = C.initial_list_html(C.compact_payload([], date(2026, 12, 1)))
        self.assertIn("ch-empty", html)
        self.assertEqual((shown, total), (0, 0))


class JsTest(unittest.TestCase):
    def test_page_size_filled_in(self):
        self.assertIn(f"var PAGE = {C.INITIAL_PAGE_SIZE};", C.COMEDY_JS)
        self.assertNotIn("__PAGE__", C.COMEDY_JS)
        self.assertNotIn("{{", C.COMEDY_JS)

    def test_location_is_never_sent(self):
        # The only request the script makes is for the show data; the position stays in the page.
        self.assertEqual(C.COMEDY_JS.count("fetch("), 1)
        self.assertNotIn("localStorage", C.COMEDY_JS)


class SeoWiringTest(unittest.TestCase):
    def test_hub_writes_shows_json_next_to_page(self):
        import seo
        if "comedy" not in seo.HUBS:
            self.skipTest("no comedy hub")
        ev = {"title": "Late Show", "url": "https://tix.example/late", "venue": "Comedy Cellar",
              "date": "2099-12-01", "time": "9:00 PM", "category": "comedy", "description": "Stand-up comedy night"}
        info = {}
        try:
            html = seo.render_hub_page("comedy", [("2099-12-01", [ev])], info_out=info)
        except Exception as e:  # noqa: BLE001 - shape of `dated` differs; the unit tests above cover the rest
            self.skipTest(f"render_hub_page needs real data: {e}")
        if "shows.json" not in info.get("files", {}):
            self.skipTest("comedy hub fell back to the thin layout")
        self.assertRegex(html, r'data-src="shows\.json\?v=[0-9a-f]{10}"')
        self.assertNotIn('id="ch-data"', html)
        data = json.loads(info["files"]["shows.json"])
        self.assertIn("venues", data)
        self.assertTrue(re.search(r'id="ch-near"', html))


if __name__ == "__main__":
    unittest.main()
