"""The 30-second song in a music event's details: event_panel.py on the page, music-preview/worker.js behind it."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import event_panel
import neighborhood_pages
import policy_pages
import ux_home

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CARDS = [("The World Is a Beautiful Place & I Am No Longer Afraid to Die", "music"), ("Stand-Up Hour", "comedy"),
         ("Damn the Torpedoes - Tom Petty Tribute", "music"), ("Yaya Bey", "music")]
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">
<style>:root { --bg:#0c0e14; --card:#161a24; --fg:#eee; --muted:#99a; --border:#333; --accent:#6cf; } body { font-family:sans-serif; } %s</style></head><body>%s
<script src="panel.js"></script><script>
eventPanel({ card: '.card', root: () => location.href, link: li => li.querySelector('a'), opens: () => true, ready: () => true, key: li => li.id, sameDay: () => [], at: () => ({}),
  info: li => ({ title: li.textContent, url: 'https://x.example/', iso: '2026-12-30', when: '8 PM', whereHTML: 'Somewhere', about: 'About it', cat: li.dataset.cat }), dayWord: () => '', saved: () => false, save: () => {} });
</script></body></html>"""


class SongPreviewTest(unittest.TestCase):
    def test_pages_say_which_events_are_music(self):
        self.assertIn("cat: li.dataset.cat || ''", ux_home.HOME_JS)
        self.assertIn("cat:li.getAttribute('data-cat')||''", neighborhood_pages.INFO_JS)

    def test_the_page_never_asks_apple_itself(self):
        """An iPhone's request to Apple's search is sent to the Music app."""
        self.assertNotIn("itunes.apple.com", event_panel.JS)
        self.assertIn("/api/preview?title=", event_panel.JS)
        self.assertNotIn("__APPLE__", event_panel.JS)

    def test_privacy_page_names_apple(self):
        self.assertIn("<strong>Apple</strong>", policy_pages._privacy_main())

    def test_worker(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("needs node")
        p = subprocess.run([node, "--test"], cwd=os.path.join(ROOT, "music-preview"), capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_in_a_browser(self):
        """tests/browser/song_preview.mjs: fits a phone, plays, and a failed try isn't kept. Skipped without Chrome."""
        from test_hub_filters_browser import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            cards = "".join(f'<p class="card" id="c{i}" data-cat="{cat}"><a href="https://x.example/">{title.replace("&", "&amp;")}</a></p>' for i, (title, cat) in enumerate(CARDS))
            for name, text in (("index.html", PAGE % (event_panel.CSS, cards)), ("panel.js", event_panel.script())):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            p = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "song_preview.mjs"), chrome, d, str(_free_port()), str(_free_port()),
                                *filter(None, [os.environ.get("SHOTS")])], capture_output=True, text=True, timeout=70)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(r["pageErrors"], [], r)
        for width, got in r["widths"].items():
            self.assertEqual(got, {"shown": True, "link": True, "credit": True, "button": True, "name": True, "over": 0, "markup": False}, f"{width} wide")
        self.assertEqual(r["button"], ["▶ Play", "❚❚ Pause", "▶ Play"], "it follows the player, whoever stops it")
        self.assertEqual(r["playing"], [1, 0], "closing the details stops it")
        self.assertEqual((r["other"], r["tribute"], r["failed"], r["again"]), ("none", True, True, False), r)


if __name__ == "__main__":
    unittest.main()
