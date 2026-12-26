"""/widget/ and the lists phone widgets read (phone_widget.py)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import phone_widget as W
from test_picks import NOW, dated_of, ev

SITE = "https://example.com"
# Just enough of Scriptable to run the script and list what it draws
STUB = r"""
const fs = require('fs'), [,, scriptPath, dataPath, family, param, now] = process.argv;
if (now) Date.now = () => +now * 1000;
const drawn = [], links = [];
class Stack { addText(s) { if (typeof s !== 'string') throw new Error('text'); drawn.push(s); return {}; } addSpacer() {} setPadding() {} layoutVertically() {}
  addStack() { return new Stack(); } set url(u) { links.push(u); } }
class Color { constructor(h) { this.h = h; } static dynamic(a) { return a; } }
const Font = new Proxy({}, { get: () => n => n });
class Request { async loadJSON() { if (!dataPath) throw new Error('offline'); return JSON.parse(fs.readFileSync(dataPath, 'utf8')); } }
const FileManager = { local: () => ({ joinPath: (a, b) => a + b, cacheDirectory: () => '', writeString() {}, fileExists: () => false }) };
const config = { runsInWidget: true, widgetFamily: family }, args = { widgetParameter: param || null };
let set = 0; const Script = { setWidget() { set++; }, complete() {} };
const AsyncFunction = (async () => {}).constructor;
new AsyncFunction('ListWidget', 'Color', 'Font', 'Request', 'FileManager', 'config', 'args', 'Script', fs.readFileSync(scriptPath, 'utf8'))(
  Stack, Color, Font, Request, FileManager, config, args, Script).then(() => console.log(JSON.stringify({ drawn, links, set })));
"""


def sample():
    return dated_of([ev("Big <Show> & Friends", "Bowery Ballroom", 20, rank=95, price="Free", image="https://img.example/a.jpg"),
                     ev("Late DJ", "Elsewhere", 23, rank=90, cat="clubbing", _page_slug="late-dj-abc"),
                     ev("Saturday Folk", "Jalopy Theatre", 19, rank=85, day=4)])


class PhoneWidget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir)
        W.write(cls.dir, sample(), SITE, NOW)

    def read(self, *path):
        with open(os.path.join(self.dir, *path), encoding="utf-8") as f:
            return f.read()

    def test_feed_reads_in_order_with_the_time_in_the_title(self):
        items = ET.fromstring(self.read("picks", "feed.xml")).findall("channel/item")
        self.assertEqual([i.findtext("title") for i in items],
                         ["Tue 8 PM: Big <Show> & Friends", "Tue 11 PM: Late DJ", "Sat 7 PM: Saturday Folk"])
        dates = [parsedate_to_datetime(i.findtext("pubDate")) for i in items]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertLessEqual(max(dates), NOW)
        self.assertEqual(items[1].findtext("link"), f"{SITE}/e/late-dj-abc/")

    def test_an_event_in_both_lists_is_in_the_feed_once(self):
        t, _w = W.choose(sample(), NOW)
        self.assertEqual(W.build_feed(t, t, SITE, NOW).count("<item>"), 2)

    def test_page(self):
        page = self.read("widget", "index.html")
        for want in (W.SCRIPTABLE_URL, W.ANDROID_URL, f'data-text="{SITE}/picks/feed.xml"', 'data-src="nyc-picks.js"', "Big &lt;Show&gt; &amp; Friends"):
            self.assertIn(want, page)
        self.assertNotIn("__", self.read("widget", "nyc-picks.js"))

    def run_script(self, family, param="", at=None, offline=False):
        node = shutil.which("node")
        if not node:
            self.skipTest("needs node")
        stub = os.path.join(self.dir, "stub.js")
        with open(stub, "w", encoding="utf-8") as f:
            f.write(STUB)
        data = "" if offline else os.path.join(self.dir, "picks", "widget.json")
        p = subprocess.run([node, stub, os.path.join(self.dir, "widget", "nyc-picks.js"), data, family, param, str(int((at or NOW).timestamp()))],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_iphone_script(self):
        got = self.run_script("large")
        self.assertEqual(got["set"], 1)
        self.assertEqual(got["drawn"][:4], ["Tonight in NYC", "Big <Show> & Friends", "8 PM", "  Bowery Ballroom · Free"])
        self.assertIn("Sat 7 PM", got["drawn"])
        self.assertIn(f"{SITE}/e/late-dj-abc/", got["links"])
        self.assertEqual(self.run_script("small")["links"], [f"{SITE}/picks/"])

    def test_iphone_script_moves_on_by_itself(self):
        late = self.run_script("large", at=NOW.replace(hour=23, minute=30))["drawn"]
        self.assertNotIn("Big <Show> & Friends", late)
        self.assertIn("On now", late)
        self.assertEqual(self.run_script("large", "Weekend")["drawn"][:2], ["This weekend in NYC", "Saturday Folk"])
        self.assertIn("Can't reach", self.run_script("large", offline=True)["drawn"][1])


if __name__ == "__main__":
    unittest.main()
