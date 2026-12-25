"""End-to-end check of a unified hub's filters in headless Chrome (port of boston_events#228).

Renders /music/ from three sample shows with seo.render_hub_page, serves it with its shows.json over
HTTP, and drives search, borough, style, free, date and reset (tests/browser/hub_filters.mjs).
Skipped when node or Chrome isn't installed."""
import datetime as _dt
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import http.server
import unittest

import seo
import template
from scrapers import EASTERN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _chrome():
    for c in (os.environ.get("CHROME"), shutil.which("google-chrome"), shutil.which("chromium"),
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if c and os.path.exists(c):
            return c
    return None


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _sample_feeds():
    # Today's show at 11 PM: hub pages drop today's shows two hours after they start.
    now = _dt.datetime.now(EASTERN).replace(hour=23, minute=0, second=0, microsecond=0)
    later = now.replace(hour=21) + _dt.timedelta(days=3)
    ev = lambda name, venue, address, t, desc, price, url, genre="electronic": {  # noqa: E731
        "name": name, "venue": venue, "address": address, "date": t.isoformat(), "category": "music",
        "genre": genre, "description": desc, "price": price, "url": url}
    return [{"venue": "Test feed", "url": "https://example.com/", "events": [
        ev("ALLEYCVT with Lucky", "Brooklyn Steel", "319 Frost St, Brooklyn, NY 11222", later,
           "Heavy bass-filled drops and dubstep night.", "$45", "https://example.com/alleycvt"),
        ev("Infra Quartet", "Trans-Pecos", "915 Wyckoff Ave, Ridgewood, NY 11385", now,
           "Underground synth music.", "Free", "https://example.com/infra"),
        ev("Sunday Songs", "Mercury Lounge", "217 E Houston St, New York, NY 10002", later,
           "Pop songs with a full band.", "$25", "https://example.com/house", "pop"),
    ]}]


class HubFiltersBrowser(unittest.TestCase):
    def test_music_filters_work_in_browser(self):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        dated, _tba, _ongoing = template.group_by_date(_sample_feeds())
        info = {}
        html = seo.render_hub_page("music", dated, info_out=info)
        files = info.get("files") or {}
        self.assertIn("shows.json", files)

        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "music"))
            with open(os.path.join(d, "music", "index.html"), "w", encoding="utf-8") as f:
                f.write(html)
            for name, content in files.items():
                with open(os.path.join(d, "music", name), "w", encoding="utf-8") as f:
                    f.write(content)

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=d, **k)

                def log_message(self, *a):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run(
                    [node, os.path.join(ROOT, "tests", "browser", "hub_filters.mjs"), chrome,
                     f"http://127.0.0.1:{httpd.server_address[1]}/music/", str(_free_port()), "alleycvt"],
                    capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()

        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(res["showsStatus"], 200, res)
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual(len(res["initial"]), 3, res)
        self.assertEqual(res["afterSearch"], ["ALLEYCVT with Lucky"], res)
        self.assertEqual(len(res["afterReset1"]), 3, res)
        self.assertIsNotNone(res["afterBoro"], "no borough checkbox on the page")
        self.assertLess(len(res["afterBoro"]), 3, res)
        self.assertIsNotNone(res["afterStyle"], "no style checkbox on the page")
        self.assertLess(len(res["afterStyle"]), 3, res)
        self.assertEqual(res["afterFree"], ["Infra Quartet"], res)
        self.assertEqual(res["afterToday"], ["Infra Quartet"], res)
        self.assertEqual(len(res["finalTitles"]), 3, res)
        infra, alley, sunday = "Infra Quartet", "ALLEYCVT with Lucky", "Sunday Songs"   # tonight; then the same later night, near and far
        self.assertEqual(res["near"], {"titles": [infra, alley, sunday], "oneMile": [infra], "off": 3, "miles": 0, "barHidden": True, "sidebar": True}, res)
        self.assertEqual(res["phone"], {
            "first": 3, "inBar": True, "zoomSafe": True, "open": True, "show": "Show 1 result", "shut": True, "free": [infra],
            "tag": "Mercury Lounge ×", "button": "Filters (1)", "untagged": 3, "map": True, "nearOnMap": True, "nearInList": True, "panel": True, "distanceInSheet": True, "overflow": 0}, res)


if __name__ == "__main__":
    unittest.main()
