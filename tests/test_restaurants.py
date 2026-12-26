"""/restaurants/ (restaurants.py): the hand-kept list stays well formed, and the page works in a browser."""
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guide_hubs  # noqa: E402
import nyc_geo  # noqa: E402
import restaurants as R  # noqa: E402
import seo  # noqa: E402

SITE = "https://nycfunevents.com"


class Data(unittest.TestCase):
    def setUp(self):
        self.data = R.load()

    def test_every_place_is_whole_and_in_its_borough(self):
        for r in self.data["michelin"] + self.data["famous"]:
            self.assertTrue(r["name"] and r["food"] and r["area"] and r["addr"], r)
            self.assertEqual(nyc_geo.borough_at(*r["ll"]), r["boro"], r)
            self.assertNotRegex(json.dumps(r), r"[<{\[]{2}|\|", r)

    def test_stars_and_readers(self):
        self.assertTrue(all(r["stars"] in (1, 2, 3) for r in self.data["michelin"]))
        self.assertTrue(all(r["readers"] >= self.data["min_readers"] for r in self.data["famous"]))

    def test_no_place_twice(self):
        names = [(r["name"], r["addr"]) for r in self.data["michelin"] + self.data["famous"]]
        self.assertEqual(len(names), len(set(names)))


class Page(unittest.TestCase):
    def test_page(self):
        html = R.render(SITE)
        data = R.load()
        self.assertEqual(html.count('data-kind="michelin"'), len(data["michelin"]))
        self.assertEqual(html.count('data-kind="famous"'), len(data["famous"]))
        self.assertIn("List_of_Michelin-starred_restaurants_in_New_York_City", html)
        self.assertIn("We aren't connected with Michelin", html)

    def test_names_are_escaped(self):
        data = dict(R.load(), famous=[])
        data["michelin"] = [dict(data["michelin"][0], name="<b>x</b> & Co")]
        html = R.render(SITE, data)
        self.assertIn("<h3>&lt;b&gt;x&lt;/b&gt; &amp; Co</h3>", html)
        self.assertNotIn("Famous spots", html)

    def test_linked_from_the_site(self):
        self.assertIn("restaurants/", seo.guide_paths())
        self.assertIn('href="../restaurants/"', guide_hubs.more_menu_html("../"))
        self.assertIn("/restaurants/", seo.build_llms_txt(100, 10, SITE))


class InBrowser(unittest.TestCase):
    """tests/browser/restaurants.mjs. Skipped without node or Chrome."""

    def test_filters_and_near_me(self):
        from test_hub_filters_browser import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "restaurants"))
            with open(os.path.join(d, "restaurants", "index.html"), "w", encoding="utf-8") as f:
                f.write(R.render(SITE))
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "restaurants.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/restaurants/", str(_free_port())],
                                      capture_output=True, text=True, timeout=60)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        data = R.load()
        total = len(data["michelin"]) + len(data["famous"])
        self.assertEqual(r["errors"], [], r)
        self.assertEqual(r["start"], total, r)
        self.assertEqual(r["michelin"], len(data["michelin"]), r)
        self.assertEqual(r["three"], sum(x["stars"] == 3 for x in data["michelin"]), r)
        self.assertEqual(r["found"], ["Le Bernardin"], r)
        self.assertEqual(r["near"]["n"], total, r)
        self.assertEqual(r["near"]["miles"], sorted(r["near"]["miles"]), r)
        self.assertIn(r["near"]["first"], ("Per Se", "Masa", "Bad Roman"), r)
        self.assertEqual(r["off"], [total, ""], r)
        self.assertLessEqual(r["overflow"], 0, r)


if __name__ == "__main__":
    unittest.main()
