"""/redesign/ (redesign.py): one page for both trial layouts, its links pointing at the site root, out of search engines."""
import contextlib
import datetime as dt
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import redesign
import server
import template
from scrapers import EASTERN
from tests.test_hub_filters_browser import _chrome, _free_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RESULTS = {"venues": [{"venue": "Birdland", "events": [
    {"name": "Late Set", "venue": "Birdland", "date": f"2099-05-{d:02}T21:30:00-04:00", "url": "https://example.com/late", "category": "jazz"} for d in range(1, 12)]}]}


class Redesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(template, "fetch_nyc_weather", return_value=None), mock.patch.object(template, "fetch_luckyseat_nyc", return_value=[]):
            cls.files = dict(redesign.build(RESULTS))   # the page from before
            cls.home, cls.home_files = template.render_page(RESULTS, split_deferred=True)
        cls.page = redesign.layouts_page(cls.home)
        cls.today = cls.files["index.html"]

    def test_links_and_pictures_start_at_the_site_root(self):
        for name, text in [*self.files.items(), ("layouts.html", self.page)]:
            if name.endswith(".html"):
                self.assertEqual(re.findall(r'(?:href|src)="(?![a-z]+:|[/#$])[^"]+"', text), [], name)
        self.assertIn('href="/privacy/"', self.page)
        self.assertRegex(self.page, r"url\('/banner")
        self.assertNotIn("URL(/", self.page)
        self.assertIn('data-index=\'search_index.txt?v=', self.today)   # its own days and search index sit beside it

    def test_both_layouts_and_not_for_search_engines(self):
        self.assertIn('data-layout="ledger"', self.page)
        self.assertIn('href="/redesign/?v=b"', self.page)
        self.assertIn('content="noindex', self.page)
        self.assertNotIn("canonical", self.page)

    def test_the_old_page_keeps_the_switch(self):
        for page in (self.page, self.today):
            self.assertIn('href="/redesign/today/" data-v="now"', page)
            self.assertIn('class="banner', page)
        self.assertNotIn("rd-bar", self.home)
        self.assertIn('data-layout="ledger"', self.home)   # the home page is A
        self.assertNotIn("cl-bar", self.today)
        self.assertNotIn('data-layout="', self.today.split("<body>")[0])
        self.assertIn('content="noindex', self.today)
        self.assertNotIn("canonical", self.today)
        # The home page's own later days, not copies: every file it asks for is one the home page has
        asked = re.findall(r"&quot;src&quot;: &quot;(/?deferred_days_\d+\.html)", self.page)
        self.assertTrue(asked)
        self.assertLessEqual({a for a in asked}, {f"/{n}" for n, _ in self.home_files})
        self.assertIn("data-index='/search_index.txt?v=", self.page)

    def test_the_layouts_are_added_when_the_old_page_is_ready(self):
        ready = mock.Mock(**{"wait.return_value": 0})
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(redesign.finish(ready, tmp, self.home))
            with open(os.path.join(tmp, "redesign", "index.html"), encoding="utf-8") as f:
                self.assertEqual(f.read(), self.page)
            self.assertFalse(redesign.finish(ready, tmp, "<html>changed</html>"))   # never a switch with a dead button
            self.assertFalse(os.path.exists(os.path.join(tmp, "redesign")))

    def test_the_home_page_is_left_alone(self):
        self.assertNotIn("CLEAN_LAYOUT", os.environ)

    def test_a_failed_build_only_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(redesign.finish(redesign.start(tmp, os.path.join(tmp, "missing.json")), tmp, self.home))

    def test_a_build_that_cannot_start_never_stops_the_home_page(self):
        home = "<html>the home page</html>"
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "events.json"), "w", encoding="utf-8") as f:
                json.dump({"venues": [], "weather": {"temp": 1}, "luckyseat": [1]}, f)
            os.makedirs(os.path.join(tmp, "redesign"))
            out, was = io.StringIO(), os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.object(server, "render_page", return_value=(home, [])), contextlib.redirect_stdout(out), \
                        mock.patch.object(redesign.subprocess, "Popen", side_effect=OSError("no memory")):
                    server.export_html("index.html", "events.json")
            finally:
                os.chdir(was)
            with open(os.path.join(tmp, "index.html"), encoding="utf-8") as f:
                self.assertEqual(f.read(), home)
            self.assertIn("/redesign/ was not started", out.getvalue())
            self.assertFalse(os.path.exists(os.path.join(tmp, "redesign")))   # nor does an old copy stay up

    def test_in_a_browser(self):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        tonight = dt.datetime.now(EASTERN).replace(hour=23, minute=30, second=0, microsecond=0).isoformat()
        events = [{"name": n, "venue": v, "address": a, "date": tonight, "url": f"https://example.com/{i}", "category": "jazz"} for i, (n, v, a) in enumerate((
            ("Late Set", "Birdland", "315 W 44th St, New York, NY 10036"), ("Early Trio", "Smalls", "183 W 10th St, New York, NY 10014"), ("Free Jam", "Bar Bayeux", "1066 Nostrand Ave, Brooklyn, NY 11225")))]
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "redesign"))
            with mock.patch.object(template, "fetch_nyc_weather", return_value=None), mock.patch.object(template, "fetch_luckyseat_nyc", return_value=[]):
                home, files = template.render_page({"venues": [{"venue": "Test feed", "events": events}]}, split_deferred=True)
            for name, text in [("redesign/index.html", redesign.layouts_page(home)), *files]:
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(text)

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=tmp, **k)

                def log_message(self, *a):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "redesign.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/redesign/", str(_free_port())], capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        got = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(got["errors"], [])
        self.assertTrue(got["phoneThemes"], "on a phone the theme buttons belong in the More menu, not behind it")
        self.assertTrue(got["wideThemes"])
        self.assertEqual(got["hours"], 3)
        self.assertEqual(got["category"], ["?v=b", "#order=category", 0])
        self.assertEqual(got["categoryAfterReload"], 0)   # B sorted by category stays that way
        self.assertEqual(got["near"], [0, 3])             # by distance: no leftover hours on top
        self.assertEqual(got["backToHours"], [True, 0])
        self.assertEqual(got["aByHour"], [3, "Sort: by hour"])   # one time view, the same in A and B
        self.assertEqual(got["nearKinds"], 3)             # by distance, each row says what kind of event it is
        self.assertEqual(got["nearOff"], [False, 0, 3])   # a second press turns Near Me off again
        areas = got["areas"]
        self.assertEqual(areas["one"], ["A", 1])          # the area, and "all of it" among its neighborhoods
        self.assertEqual(areas["two"], ["A+B", 2])
        self.assertEqual(areas["hood"], ["A+B", True, True, False, True])   # one neighborhood of A, all of B
        self.assertEqual(areas["link"], [2, True])
        self.assertEqual(areas["hoodOff"], ["A+B", False])
        self.assertEqual(areas["all"], ["all", 0])        # "All" turns the picks off
        self.assertEqual(areas["lastOff"], "all")         # and the last pick turned off brings it back
        self.assertEqual(areas["every"], "all")
        self.assertEqual(got["hourOrder"], ["one1 one2 one3 week run1 one4", "one1 one2 one3 week run1 run2 run3 run4 one4"])


if __name__ == "__main__":
    unittest.main()
