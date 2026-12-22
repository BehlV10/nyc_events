"""The home page's "On view now" box in headless Chrome: its count follows the filters, and the box goes when they
leave nothing in it. Skipped when Chrome isn't installed."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from html import unescape

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import template as T  # noqa: E402
from tests.test_map_view import _chrome  # noqa: E402

DRIVER = """<script>addEventListener('load', () => {
  const box = document.querySelector('.ongoing'), out = [];
  const only = names => {
    document.querySelectorAll('.cat-chk').forEach(b => { b.checked = names.includes(b.value); });
    document.querySelector('.cat-chk').dispatchEvent(new Event('change', { bubbles: true }));
    out.push([getComputedStyle(box).display !== 'none', box.querySelector('h2 .count').textContent]);
  };
  only(['Stage', 'Markets & Festivals']); only(['Stage']); only(['Games & trivia']); only(['Stage', 'Markets & Festivals']);
  const pre = document.createElement('pre'); pre.id = 'result'; pre.textContent = JSON.stringify(out); document.body.append(pre);
});</script></body>"""


class OnViewCount(unittest.TestCase):
    def test_count_follows_the_filters_and_an_empty_box_goes(self):
        chrome = _chrome()
        if not chrome:
            self.skipTest("needs Chrome")
        now = datetime.now(timezone.utc)
        run = lambda name, category: {"name": name, "date": None, "venue": "Rockwood Music Hall", "category": category,  # noqa: E731
                                      "url": f"https://rockwood.example/{category}", "price": "$20", "_exhibition": True,
                                      "ends": (now + timedelta(days=20)).date().isoformat()}
        html = T.render_page({"generated_at": now.isoformat(), "venues": [
            {"venue": "Rockwood Music Hall", "url": "https://rockwood.example/", "error": None, "events": [
                run("The Long Play", "theater"), run("Another Long Play", "theater"), run("Winter Makers Market", "markets"),
                {"name": "Folk Night", "date": (now + timedelta(hours=1)).isoformat(), "venue": "Rockwood Music Hall",
                 "url": "https://rockwood.example/e/1", "price": "$20", "category": "music"}]}]})
        self.assertIn('<section class="ongoing">', html)
        with tempfile.TemporaryDirectory() as d:
            page = os.path.join(d, "index.html")
            with open(page, "w", encoding="utf-8") as f:
                f.write(html.replace("</body>", DRIVER, 1))
            dom = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", f"--user-data-dir={d}/profile",
                                  "--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=5000", "--dump-dom", f"file://{page}"],
                                 capture_output=True, text=True, timeout=90).stdout
        m = re.search(r'<pre id="result">(.*?)</pre>', dom)
        self.assertTrue(m, dom[-500:])
        self.assertEqual(json.loads(unescape(m.group(1))), [[True, "3"], [True, "2"], [False, "0"], [True, "3"]])


if __name__ == "__main__":
    unittest.main()
