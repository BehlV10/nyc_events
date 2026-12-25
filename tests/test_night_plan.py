"""PROTOTYPE "Make a night of it": what counts as a stop, how long it lasts, and the chains night_plan.js builds."""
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
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
import night_plan as N  # noqa: E402
from scrapers import EASTERN  # noqa: E402


def ev(name, category="music", hour=20, **k):
    t = datetime(2026, 12, 26, hour, 0, tzinfo=EASTERN)
    return {"name": name, "category": category, "_time": t, "date": t.isoformat(), "venue": "Smalls Jazz Club", "url": "https://x.test/shows/1", **k}


def row(name, start, end, kind="music", at=(40.7300, -74.0000), guess=False, rank=55, venue=None, hood="West Village"):
    return {"name": name, "venue": venue or name + " Room", "pin": at, "start": start, "end": end, "guess": guess, "kind": kind, "price": "$20", "rank": rank,
            "slug": name.lower().replace(" ", "-"), "url": "https://x.test/" + name.replace(" ", "-"), "hood": hood}


def node(rows, script):
    """What `script` returns, with `n` the night and P the planner."""
    data = json.dumps(N.payload(rows, datetime(2026, 12, 26).date()))
    code = f"const {{ NightPlan: P }} = require({json.dumps(os.path.join(ROOT, 'night_plan.js'))}); const n = P.read({data}); const by = s => n.events.find(e => e.name === s);" \
           f"console.log(JSON.stringify((() => {{ {script} }})()))"
    done = subprocess.run([shutil.which("node"), "-e", code], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


class Stops(unittest.TestCase):
    def test_errands_and_courses_are_not_stops(self):
        for name, cat in (("Beginner Salsa Class", "dance"), ("Kids Karaoke", "music"), ("AA Meeting", "community"), ("Speed Dating 25-39", "community"),
                          ("Resume Workshop", "community"), ("Holiday Cocoa Cruise", "music"), ("Knicks vs Nets", "sports"), ("Museum Family Day", "family")):
            self.assertFalse(N.is_stop(ev(name, cat)), name)
        for name, cat in (("Trivia Night", "gaming"), ("Late Set: Joe Farnsworth", "music"), ("Drag Show", "lgbtq"), ("Improv Jam", "comedy")):
            self.assertTrue(N.is_stop(ev(name, cat)), name)

    def test_a_secret_address_has_no_walk(self):
        self.assertFalse(N.is_stop(ev("Loft Party", "party", venue="Midtown Manhattan (RSVP for address)")))

    def test_kinds(self):
        for name, cat, kind in (("Karaoke Tuesdays", "clubbing", "karaoke"), ("Pub Quiz", "community", "trivia"), ("Late Night Jazz Jam", "music", "jam"),
                                ("The Lineup", "comedy", "comedy"), ("DJ Spun All Night", "clubbing", "dj")):
            self.assertEqual(N.kind_of(ev(name, cat, venue="Nowadays")), kind, name)

    def test_end_is_the_listing_s_or_a_guess(self):
        e = ev("Hot Set", end=(datetime(2026, 12, 26, 21, 45, tzinfo=EASTERN)).isoformat())
        self.assertEqual(N.end_of(e, "music"), (105, False))
        self.assertEqual(N.end_of(ev("Hot Set"), "comedy"), (90, True))
        filled_in = ev("Big Show", end=(datetime(2026, 12, 26, 21, 0, tzinfo=EASTERN)).isoformat())
        self.assertEqual(N.end_of(filled_in, "theater"), (120, True))   # one hour exactly: the calendar's own default

    def test_after_midnight_counts_on(self):
        night = datetime(2026, 12, 26).date()
        self.assertEqual(N.minutes(datetime(2026, 12, 27, 1, 30, tzinfo=EASTERN), night), 1530)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Chains(unittest.TestCase):
    NEAR, FAR, ACROSS = (40.7320, -74.0010), (40.7600, -73.9800), (40.7290, -73.9580)

    def night(self):
        return [row("Early Laughs", 1140, 1230, "comedy", guess=True), row("Second Set", 1290, 1380, "jazz", self.NEAR, True),
                row("Too Soon", 1230, 1320, "comedy", self.NEAR), row("Too Far", 1290, 1380, "jazz", self.FAR), row("Over The River", 1290, 1380, "jazz", self.ACROSS),
                row("Big Dance", 1200, 1620, "dj", (40.7310, -74.0020)), row("Nearly Over", 1110, 1290, "dj", (40.7311, -74.0030))]

    def test_after_leaves_time_to_get_there(self):
        got = node(self.night(), "return P.after(n, by('Early Laughs'), 1140, {}).map(x => [x.event.name, x.hop.leave, x.hop.walk, x.hop.at, x.hop.wait])")
        names = [g[0] for g in got]
        self.assertEqual(sorted(names), ["Big Dance", "Second Set"])   # not the one that starts as it ends, too far, or over a river
        jazz = got[names.index("Second Set")]
        self.assertEqual(jazz[1], 1230)
        self.assertEqual(jazz[1] + 5 + jazz[2] + jazz[4], jazz[3])
        self.assertEqual(jazz[3], 1290)

    def test_walk_in_late_only_where_you_can(self):
        got = node(self.night(), "const h = P.hop(by('Early Laughs'), 1140, by('Big Dance'), 10); return [h.joined, h.at > 1230, P.hop(by('Early Laughs'), 1140, by('Nearly Over'), 10)]")
        self.assertEqual(got, [True, True, None])

    def test_a_guessed_end_close_to_the_next_start_is_flagged(self):
        rows = [row("Laughs", 1140, 1230, "comedy", guess=True), row("Sure Laughs", 1140, 1230, "comedy"), row("Next", 1245, 1335, "jazz", self.NEAR)]
        self.assertEqual(node(rows, "return ['Laughs', 'Sure Laughs'].map(a => P.hop(by(a), 1140, by('Next'), 10).tight)"), [True, False])

    def test_plan_from_a_neighborhood(self):
        rows = self.night() + [row("Midnight Songs", 1410, 1500, "music", (40.7330, -74.0000))]
        got = node(rows, "const p = P.plan(n, { hood: 'West Village', start: 1080 }); return p.stops.map(s => [s.event.name, s.at])")
        self.assertEqual(len(got), 3)
        self.assertEqual([g[1] for g in got], sorted(g[1] for g in got))
        self.assertIsNone(node(rows, "return P.plan(n, { hood: 'Riverdale', start: 1080 })"))

    def test_swaps_keep_the_stops_on_either_side(self):
        rows = [row("A", 1080, 1170, "comedy"), row("B", 1200, 1290, "jazz", self.NEAR), row("C", 1320, 1410, "music", (40.7310, -74.0020)),
                row("Fits", 1205, 1290, "books", (40.7315, -74.0005)), row("Runs Over", 1200, 1330, "film", (40.7316, -74.0006))]
        self.assertEqual(node(rows, "return P.swaps(n, ['A', 'B', 'C'].map(by), 1, {}).map(x => x.event.name)"), ["Fits"])

    def test_quiet_night_says_so(self):
        got = node([row("Only One", 1140, 1230, "comedy")], "const p = P.plan(n, { hood: 'West Village', start: 1080 }); return [p.events.length, p.short]")
        self.assertEqual(got, [1, True])


class InBrowser(unittest.TestCase):
    """The demo page end to end, on three made-up evenings. NIGHT_PLAN_SHOTS=folder also saves screenshots."""

    def test_both_ways_in(self):
        from test_hub_filters_browser import _chrome, _free_port
        chrome, node_bin = _chrome(), shutil.which("node")
        if not (chrome and node_bin):
            self.skipTest("needs Chrome and node")
        night = datetime(2026, 12, 26).date()
        rows = Chains.night(Chains()) + [row("Midnight Songs", 1410, 1500, "music", (40.7330, -74.0000)), row("Other Laughs", 1145, 1235, "comedy", (40.7305, -74.0008))]
        for r in rows:
            r["hood"] = "Greenwich Village"
        nights = [N.payload(rows, night + timedelta(days=i)) for i in range(3)]
        with tempfile.TemporaryDirectory() as tmp:
            saved = os.environ.get("NIGHT_PLAN_DEMO")
            if saved:
                shutil.copy(saved, os.path.join(tmp, "index.html"))
            else:
                with open(os.path.join(tmp, "index.html"), "w", encoding="utf-8") as f:
                    f.write(N.demo_page(nights))
            quiet = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=tmp))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                args = [node_bin, os.path.join(ROOT, "tests", "browser", "night_plan.mjs"), chrome, f"http://127.0.0.1:{server.server_port}/index.html", str(_free_port())]
                shots = os.environ.get("NIGHT_PLAN_SHOTS")
                done = subprocess.run(args + ([shots] if shots else []), capture_output=True, text=True, timeout=90)
            finally:
                server.shutdown()
        out = json.loads(done.stdout.strip().splitlines()[-1])
        print(json.dumps(out, indent=1))
        self.assertNotIn("error", out, out)
        self.assertEqual(out["pageErrors"], [])
        self.assertEqual(out["event"]["button"], "Make a night of it")
        self.assertGreater(out["event"]["after"], 0)
        self.assertEqual([out["event"][k] for k in ("two", "removed", "undone")], [2, 0, 2])   # one stop left is the event itself, already named at the top
        self.assertIn("travelmode=walking", out["event"]["maps"])
        self.assertEqual(len(out["hood"]["stops"]), 3)
        self.assertEqual(out["hood"]["legs"], 2)
        self.assertEqual([out["event"]["wide"], out["hood"]["wide"], out["phone"]["wide"], out["phone"]["panelWide"], out["phone"]["small"]], [0, 0, 0, 0, 0])


if __name__ == "__main__":
    unittest.main()
