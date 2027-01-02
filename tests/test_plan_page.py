"""/plan/ (plan_page.py): what's on near a restaurant, and a plan made of it."""
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import michelin as R  # noqa: E402
import plan_page as P  # noqa: E402
from tests.browser_run import run_page  # noqa: E402
from scrapers import EASTERN  # noqa: E402

SITE = "https://nycfunevents.com"
# Noon tomorrow, so the evening's events are always ahead
NOON = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)


def _bungalow():
    return next(r for r in R.every_place(R.load()) if r["name"] == "Bungalow")


def _pages(now=NOON):
    lat, lng = _bungalow()["ll"]
    def page(slug, name, when, far=0.0, **more):
        return slug, {"slug": slug, "events": [{"name": name, "venue": slug.title(), "lat": lat + far, "lng": lng, "_time": when, "_rank": 60, "category": "music", **more}]}
    return dict([page("late", "Late set", now.replace(hour=21)), page("early", "Early set", now.replace(hour=18)), page("next", "Next week", now + timedelta(days=5, hours=8)),
                 page("far", "Far away", now.replace(hour=20), 0.1), page("kids", "Story time", now.replace(hour=17), category="family"),
                 page("later", "Too late to matter", now + timedelta(days=9))])


class PlanPage(unittest.TestCase):
    def test_files(self):
        out = P.files(_pages(), NOON)
        mine = out[R.code(_bungalow())]
        self.assertEqual(mine["p"][:3], ["Bungalow", "24 First Avenue", "michelin/#eat-bungalow"])
        self.assertIn('id="eat-bungalow"', R.render(SITE))
        self.assertEqual([e[0] for e in mine["e"]], ["early", "late", "next"])   # a walk away, within a week, in order
        self.assertEqual(len(out), len(R.every_place(R.load())))   # every button opens something

    def test_write_clears_places_that_left(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "plan"))
            open(os.path.join(d, "plan", "gone.json"), "w").close()
            P.write(d, SITE, _pages(), NOON)
            names = os.listdir(os.path.join(d, "plan"))
        self.assertNotIn("gone.json", names)
        self.assertIn("index.html", names)
        self.assertIn(R.code(_bungalow()) + ".json", names)

    def test_page(self):
        html = P.render(SITE)
        self.assertIn('content="noindex, follow"', html)
        self.assertNotIn("innerHTML", P.JS)   # a shared link is somebody else's text

    def test_making_and_sharing_a_plan(self):
        from test_hub_filters_browser import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            P.write(d, SITE, _pages(), NOON)
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = run_page([node, os.path.join(ROOT, "tests", "browser", "plan.mjs"), chrome, f"http://127.0.0.1:{httpd.server_address[1]}/",
                                 str(_free_port()), R.code(_bungalow())], capture_output=True, text=True, timeout=60)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(r["errors"], [], r)
        self.assertTrue(r["empty"][0], r)
        self.assertEqual(r["near"][:2], ["Near Bungalow", ["Bungalow", "Early set", "Late set"]], r)
        self.assertIn("7 PM", r["near"][2])   # New York time, wherever the visitor is
        self.assertIn("6 PM", r["near"][2])
        self.assertEqual(r["added"], [["Early set", "Bungalow"], ["Added", "Added", "Add"]], r)
        self.assertEqual(r["plan"], ["Bungalow", "Early set", "<i>Drinks"], r)   # dinner moved ahead of the show
        self.assertEqual([datetime.fromtimestamp(s["t"], EASTERN).strftime("%H:%M") for s in r["saved"]], ["17:30", "18:00", "23:30"], r)
        self.assertEqual(r["friend"], ["You’re invited to a plan", r["plan"], True, True, 0], r)
        self.assertEqual([r["kept"], r["dropped"]], [3, 2], r)
        self.assertEqual(r["bad"], [2, ["www.google.com"] * 2, False, 0], r)
        self.assertIn("cut off", r["cut"], r)
        self.assertEqual([r["overflow"], r["small"]], [0, 0], r)


if __name__ == "__main__":
    unittest.main()
