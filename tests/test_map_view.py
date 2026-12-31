"""The homepage map: MapLibre (vector, Carto styles) with Leaflet kept as the fallback.

tests/browser/map_view.mjs drives the real page in headless Chrome three ways: the vector map, the
Leaflet map forced with ?mapengine=leaflet, and the vector map's script blocked so the page must fall
back on its own. Each run checks that filters take venues off the map and back, the names toggle,
clicking a venue opens a popup whose event names link out (new tab), dropping a pin sorts the list
from the pin, Near Me replaces the pin, recentering, and hiding the map.
"""
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import template as T  # noqa: E402
from tests.browser_run import run_page  # noqa: E402

EASTERN = ZoneInfo("America/New_York")
HERE = (40.7290, -73.9965)   # Near Me spot: Washington Square
CENTER = (40.7300, -73.9900)
VENUES = [  # (venue, title, category); every one but the last has a known location
    ("Comedy Cellar", "Stand-up Showcase", "comedy"),
    ("Webster Hall", "Indie Rock Double Bill", "music"),
    ("Bowery Ballroom", "Synthpop Album Release", "music"),
    ("Joe's Pub", "Cabaret Late Show", "theater"),
    ("The Bell House", "Folk Songwriter Night", "music"),
    ("Somewhere Unmappable", "Basement Jazz Jam", "music"),
]
TARGET = ("Comedy Cellar", "Stand-up Showcase", "https://venue0.example.org/e/0")


def _chrome():
    for c in (os.environ.get("CHROME_PATH"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              shutil.which("google-chrome"), shutil.which("google-chrome-stable"),
              shutil.which("chromium"), shutil.which("chromium-browser")):
        if c and os.path.exists(c):
            return c
    return None


def _render():
    now = datetime.now(EASTERN)
    # An hour from now, but never past 11:58 PM: later than that is tomorrow, outside the default view.
    when = min((now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0),
               now.replace(hour=23, minute=58, second=0, microsecond=0))
    return T.render_page({"generated_at": now.isoformat(), "venues": [
        {"venue": name, "url": f"https://venue{i}.example.org/", "error": None,
         "events": [{"name": title, "date": when.isoformat(), "venue": name,
                     "url": f"https://venue{i}.example.org/e/{i}", "price": "$10", "category": cat}]}
        for i, (name, title, cat) in enumerate(VENUES)]})


def _run(html, mode):
    chrome, node = _chrome(), shutil.which("node")
    if not (chrome and node):
        raise unittest.SkipTest("needs node and Chrome")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory() as d:
        page = os.path.join(d, "index.html")
        with open(page, "w") as f:
            f.write(html)
        proc = run_page([node, os.path.join(ROOT, "tests", "browser", "map_view.mjs"), chrome, page,
                               str(port), mode, TARGET[0], f"{HERE[0]},{HERE[1]}"],
                              capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


class MapViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _render()
        cls.located = None

    def _common(self, r):
        # Ticking one venue leaves only its events in the list (others in the same category used to stay).
        self.assertEqual(r["oneVenue"], ["Indie Rock Double Bill"], r)
        self.assertEqual(r["allVenues"], len(VENUES), r)
        self.assertTrue(r["opened"], r)
        located = r["venuesOnMap"]
        self.assertGreaterEqual(located, 3, r)            # most test venues have a known spot
        self.assertLess(located, len(VENUES), r)          # the unmappable one stays off the map
        self.assertEqual(r["badge"], located, r)
        # Pins take plain category colors: MapLibre draws black for anything it can't read, like color-mix() results.
        self.assertTrue(all(re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in r["colors"]), r["colors"])
        # Unchecking a category takes its venues off the map; checking it brings them back.
        self.assertIsNotNone(r["filterCategory"], r)
        self.assertLess(r["venuesWithFilterOff"], located, r)
        self.assertEqual(r["venuesFilterRestored"], located, r)
        # A venue click opens its popup and the side panel; event names link out in a new tab.
        self.assertTrue(r["targetFound"], r)
        self.assertEqual(r["panelVenue"], TARGET[0], r)
        self.assertEqual(r["popupLinks"], [{"text": TARGET[1], "href": TARGET[2], "target": "_blank"}], r)
        self.assertTrue(r["linkClickOpens"], r)
        # Drop a pin: the hint shows, a tap places the pin, the list sorts from it, no venue popup opens.
        self.assertTrue(r["placingHint"], r)
        self.assertIsNotNone(r["pin"], r)
        self.assertTrue(r["pinMarkerShown"], r)
        self.assertTrue(r["nearActiveAfterPin"], r)
        self.assertIn("your pin", r["bannerAfterPin"])
        self.assertEqual(r["popupAfterPinTap"], 0, r)
        # Near Me measures from you and removes the pin.
        self.assertTrue(r["nearMe"]["active"], r)
        self.assertIsNone(r["nearMe"]["pin"], r)
        self.assertFalse(r["pinMarkerAfterNearMe"], r)
        self.assertIn("your location", r["bannerNearMe"])
        lat, lng = r["centerAfterRecenter"]
        self.assertAlmostEqual(lat, CENTER[0], places=3)
        self.assertAlmostEqual(lng, CENTER[1], places=3)
        self.assertTrue(r["hiddenAfterToggle"], r)

    def test_vector_map(self):
        r = _run(self.html, "gl")
        if r.get("engine") != "gl":
            self.skipTest(f"MapLibre unavailable here (no WebGL or no network): fell back to {r.get('engine')}")
        self._common(r)
        # Names start off (dots with counts); the toggle shows them as pills.
        self.assertEqual(r["labelsBefore"], "none")
        self.assertEqual(r["labelsAfterToggle"], "visible")
        self.assertEqual(r["toggleTextBefore"], "Numbers Only")
        self.assertGreater(len(set(r["colors"])), 1, r["colors"])   # dots take their category's color

    def test_leaflet_when_asked(self):
        r = _run(self.html, "leaflet")
        self.assertEqual(r["engine"], "leaflet")
        self._common(r)

    def test_leaflet_when_maplibre_fails_to_load(self):
        r = _run(self.html, "blocked")
        self.assertEqual(r["engine"], "leaflet")
        self._common(r)


class MapSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _render()

    def test_falls_back_to_leaflet(self):
        self.assertIn("script.onerror = () => finish('leaflet');", self.html)
        self.assertIn("if (!wantGlMap()) { mapEngine = 'leaflet'; loadLeaflet(callback); return; }", self.html)
        self.assertIn("glMap.on('error', () => { if (!styled) fallBackToLeaflet(); });", self.html)

    def test_opens_on_new_york(self):
        self.assertIn("center: [-73.9900, 40.7300], zoom: 11,", self.html)
        self.assertIn("mapSetView(40.7300, -73.9900, 12);", self.html)

    def test_light_theme_popup_is_readable(self):
        """The vector map's popup is dark by default; on the light theme its text turns dark too,
        so the card has to turn white with it."""
        self.assertIn('[data-theme="light"] .gl-venue-popup .maplibregl-popup-content {\n    background: #ffffff;\n    color: var(--fg);',
                      self.html)

    def test_carto_styles_follow_the_theme(self):
        self.assertIn("basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json", self.html)
        self.assertIn("basemaps.cartocdn.com/gl/positron-gl-style/style.json", self.html)
        self.assertIn("if (glMap && wasLight !== (theme === 'light')) glMap.setStyle(glStyleUrl(), { diff: false });",
                      self.html)

    def test_names_are_pills_busier_venues_first(self):
        self.assertIn("'symbol-sort-key': ['-', 0, ['get', 'count']]", self.html)
        self.assertIn("'icon-image': 'venue-pill', 'icon-text-fit': 'both'", self.html)
        self.assertIn("mapEl.classList.add('hide-pin-names');  // names start off", self.html)


if __name__ == "__main__":
    unittest.main()
