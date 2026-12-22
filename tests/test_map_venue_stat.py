"""The live map's header said "· 0 venues" from the moment the map opened until the map script had
loaded and counted the pins (and for good if the script never loaded), because the stat was shown
with a hard-coded 0. Text readers of the page also got "0 venues" and "No events match this
selection." from the hidden markup. The stat now stays hidden until there is a real count, says
"venue" for one, and the empty-list message is written by the script when it is needed."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import template as T  # noqa: E402


class MapVenueStat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        when = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
        cls.html = T.render_page({"generated_at": when, "venues": [
            {"venue": "Rockwood", "url": "https://r.example/", "error": None,
             "events": [{"name": "Folk Night", "date": when, "venue": "Rockwood", "url": "https://r.example/1",
                         "category": "music", "lat": 40.7223, "lng": -73.9887}]}]})

    def test_stat_starts_hidden_with_no_number(self):
        m = re.search(r'<span id="map-venue-stat"[^>]*>.*?</span></span>', self.html)
        self.assertIsNotNone(m)
        self.assertIn(" hidden", m.group(0))
        self.assertIn('<strong id="map-venue-count"></strong>', m.group(0))
        self.assertNotIn(">0</strong>", m.group(0))

    def test_opening_the_map_no_longer_shows_the_stat_before_the_pins_are_counted(self):
        self.assertNotIn("mapStat.style.display = (mode === 'map') ? 'inline-block'", self.html)
        self.assertIn("venueStat.hidden = !venueMap.size || currentView !== 'map';", self.html)
        self.assertIn("venueNoun.textContent = venueMap.size === 1 ? 'venue' : 'venues';", self.html)

    def test_empty_list_message_is_written_by_the_script(self):
        self.assertIn('<p id="no-events-text"></p>', self.html)
        self.assertIn("'No events match this selection.'", self.html)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_page_scripts_parse(self):
        scripts = re.findall(r"<script>(.*?)</script>", self.html, re.S)
        self.assertTrue(scripts)
        with tempfile.TemporaryDirectory() as tmp:
            for i, js in enumerate(scripts):
                path = os.path.join(tmp, f"s{i}.js")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(js)
                proc = subprocess.run([shutil.which("node"), "--check", path], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr[:500])


if __name__ == "__main__":
    unittest.main()
