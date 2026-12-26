"""The combined view of neighborhoods in a real browser: isolating an area, Side by side, colors, names and standouts."""

import http.server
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import neighborhood_pages as N  # noqa: E402
import follow_pages  # noqa: E402
from test_hub_filters_browser import _chrome, _free_port  # noqa: E402
from test_neighborhood_pages import SITE, _sample  # noqa: E402


class NeighborhoodViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            raise unittest.SkipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(N, "_listed", return_value=True):
                hoods = N.neighborhood_index(_sample())
                N.write_neighborhood_pages(d, hoods, SITE)
            os.makedirs(os.path.join(d, "feed"))
            with open(os.path.join(d, "feed", "follow.js"), "w", encoding="utf-8") as f:
                f.write(follow_pages.FOLLOW_JS)
            # "Webster Show 0" is on the border: in the Lower East Side's list too
            east, les = (os.path.join(d, "neighborhoods", s, "week.json") for s in ("east-village", "lower-east-side"))
            with open(east, encoding="utf-8") as f:
                shared = next(r for r in json.load(f) if r["n"] == "Webster Show 0")
            with open(les, encoding="utf-8") as f:
                rows = json.load(f)
            with open(les, "w", encoding="utf-8") as f:
                json.dump(rows + [shared], f)

            class Site(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=d, **k)

                def translate_path(self, path):   # the rule in _redirects
                    return super().translate_path(re.sub(r"^/neighborhoods/[^/]+\+[^/]+/", "/neighborhoods/mix/", path))

                def log_message(self, *a):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run(
                    [node, os.path.join(ROOT, "tests", "browser", "neighborhood_views.mjs"), chrome,
                     f"http://127.0.0.1:{httpd.server_address[1]}/", str(_free_port())],
                    capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        if proc.returncode:
            raise AssertionError(proc.stdout + proc.stderr)
        cls.res = json.loads(proc.stdout.strip().splitlines()[-1])

    def test_no_page_errors(self):
        self.assertEqual(self.res["pageErrors"], [])

    def test_shared_event_belongs_to_both_areas(self):
        res = self.res["focusShared"]
        self.assertEqual(sorted(res["titles"]), ["Bowery Show", "Webster Show 0"])
        self.assertIn("Lower East Side (2)", res["keys"])
        self.assertIn("On the border (1)", res["keys"])

    def test_removing_the_isolated_area_shows_the_rest(self):
        self.assertEqual(self.res["focused"]["titles"], ["Screening Talk"])
        res = self.res["removedFocused"]
        self.assertEqual(len(res["titles"]), 5)
        self.assertFalse(res["empty"])

    def test_side_by_side(self):
        res = self.res["split"]
        self.assertEqual(res["split"], "Side by side")
        east, les = res["columns"]
        self.assertEqual((east["days"], les["days"]), (3, 1), "a heading for each day")
        self.assertIn("Webster Show 0", east["titles"])
        self.assertIn("Webster Show 0", les["titles"])
        self.assertIn("2 events", les["head"])
        self.assertTrue(res["count"].startswith("5 events"), "a shared event counts once: " + res["count"])

    def test_nothing_left_brings_back_the_city_map(self):
        self.assertIn("Pick neighborhoods", self.res["none"]["map"])

    def test_pins_follow_the_search(self):
        screening, bowery = self.res["pins"]
        self.assertTrue(screening and bowery)
        self.assertNotEqual(screening, bowery)

    def test_selected_chips_are_readable(self):
        self.assertGreaterEqual(self.res["dark"], 4.5)
        self.assertGreaterEqual(self.res["light"], 4.5)

    def test_areas_can_be_told_apart(self):
        self.assertEqual(len(set(self.res["sameLine"]["swatches"])), 2)
        self.assertEqual([k.rsplit(" (", 1)[0] for k in self.res["sameName"]["keys"][1:3]],
                         ["Carnegie Hill", "Lenox Hill-Roosevelt Island"])

    def test_two_far_apart_pairs_are_not_one_piece(self):
        self.assertIn("Cross-city", self.res["twoPairs"]["map"])
        self.assertIn("Pick to add", self.res["sameLine"]["map"])

    def test_standouts_follow_the_filters(self):
        self.assertGreaterEqual(len(self.res["standouts"]["standouts"]), 2)
        res = self.res["standoutsFiltered"]
        self.assertTrue(set(res["standouts"]) <= set(res["titles"]))
        self.assertLess(len(res["standouts"]), len(self.res["standouts"]["standouts"]))

    def test_reddit_post_is_the_same_side_by_side(self):
        post = self.res["redditSplit"]
        self.assertEqual(post, self.res["redditUnified"])
        days = re.findall(r"(?m)^## (.+)$", post)
        self.assertEqual((len(days), len(set(days))), (3, 3))
        self.assertEqual(post.count("Webster Show 0"), 1)
        self.assertIn("/neighborhoods/east-village/", post)
        self.assertEqual(self.res["shared"], [False, False], "unticking a shared event unticks both copies")

    def test_directory_search(self):
        self.assertEqual(set(self.res["directory"]) & {"astoria/", "lower-east-side/"}, {"astoria/"})


    def test_map_shows_whats_around_and_a_click_adds_it(self):
        before, added, removed, mix = (self.res[k] for k in ("mapBefore", "mapAdded", "mapRemoved", "mapMix"))
        self.assertIn("lower-east-side", before["adds"])
        self.assertNotIn("east-village", before["adds"])
        self.assertTrue({"LOWER EAST SIDE", "LES"} & set(before["names"]), before["names"])
        self.assertEqual((before["on"], removed["on"]), ([], []))
        self.assertEqual(added["on"], ["lower-east-side"])
        self.assertTrue(added["at"].endswith("/east-village+lower-east-side/"), added["at"])
        self.assertNotIn("lower-east-side", added["adds"], "it is one of the page's own now")
        self.assertEqual(removed["adds"], before["adds"])
        self.assertEqual(sorted(mix["on"]), ["east-village", "lower-east-side"])

    def test_a_second_click_on_the_map_takes_an_area_off(self):
        self.assertEqual(self.res["mapMixOff"]["on"], ["east-village"])
        self.assertIn("add or remove", self.res["mapHint"])
        self.assertEqual(self.res["mapOff"]["on"], [])
        self.assertIn("lower-east-side", self.res["mapOff"]["adds"])
        self.assertTrue(self.res["mapOff"]["at"].endswith("/east-village/"), self.res["mapOff"]["at"])

    def test_follow_one_or_all(self):
        one, before, both, none, undo = (self.res[k] for k in ("folOne", "folBefore", "folBoth", "folNone", "folUndo"))
        two = ["a:east-village", "a:lower-east-side"]
        self.assertEqual((one["shown"], one["saved"]), (["♥ Following East Village"], two[:1]))
        self.assertEqual((before["shown"], before["saved"]), (["♡ Follow both"], two[:1]))
        self.assertEqual((both["shown"], both["saved"]), (["♥ Following both"], two))
        self.assertEqual((none["shown"], none["saved"]), (["♡ Follow both"], []))
        self.assertEqual(undo["saved"], two)
        self.assertEqual(self.res["folOff"], {"said": "Removed from this page. You still follow Lower East Side.", "saved": two})
        self.assertEqual(self.res["folOffThen"], two[:1])

    def test_standouts_for_combined_neighborhoods(self):
        cards = self.res["comboCards"]
        self.assertGreaterEqual(len(cards), 2)
        for area in ("East Village", "Lower East Side"):
            self.assertTrue(any(area in where for _name, where in cards), cards)
        self.assertEqual(len({name for name, _where in cards}), len(cards))
        self.assertEqual(self.res["comboCardsToday"], [], "nothing is on today, so nothing stands out")
        self.assertEqual([name for name, _where in self.res["aloneCards"]], self.res["standouts"]["standouts"])
        self.assertEqual(self.res["mixCards"], cards)

    def test_phone(self):
        for path, r in self.res["phone"].items():
            self.assertEqual(r["cut"], [], path)
        self.assertLess(self.res["phone"]["neighborhoods/east-village/"]["first"], 1100)


class Page(unittest.TestCase):
    def test_everything_the_first_design_had(self):
        with tempfile.TemporaryDirectory() as d:
            N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            page = {}
            for name in ("mix", "east-village"):
                with open(os.path.join(d, "neighborhoods", name, "index.html"), encoding="utf-8") as f:
                    page[name] = re.sub(r"<style>.*?</style>", "", f.read(), flags=re.S)
            files = {f for f in ("areas.json", "shapes.json", "standouts.json", "panel.js", "reddit.js", "east-village/week.json",
                                 "east-village/feed.xml", "east-village/events.ics") if os.path.exists(os.path.join(d, "neighborhoods", f))}
        self.assertEqual(len(files), 8, files)
        both = {"hood", "hood-find", "hood-hours", "hood-map-btn", "hood-map", "hood-map-note", "hood-count", "hood-empty", "hood-list"}
        for name, more in (("mix", {"mix-picks", "mix-q", "mix-dl", "mix-copy", "mix-note", "mix-start", "mix-areas"}),
                           ("east-village", {"hood-q", "hood-dl", "hood-more", "hood-rd-btn", "hood-reddit"})):
            self.assertEqual((both | more) - set(re.findall(r'\bid="([^"]+)"', page[name])), set(), name)
            self.assertNotIn("neighborhoods-v2", page[name])
            self.assertNotIn("Preview", page[name])
        hood = page["east-village"]
        self.assertLessEqual({"ItemList", "Event", "BreadcrumbList"}, set(re.findall(r'"@type": "(\w+)"', hood)))
        self.assertIn('<link rel="canonical" href="https://nycfunevents.com/neighborhoods/east-village/">', hood)
        self.assertIn('content="Things to do in the East Village, Manhattan this week: 4 events, including ', hood)
        for part in ("What counts as East Village", "Nearby and other neighborhoods", "Add any neighborhood", "feed.xml"):
            self.assertIn(part, hood)

    def test_preview_addresses_redirect(self):
        with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
            rules = f.read()
        self.assertIn("/neighborhoods-v2 /neighborhoods/ 301\n/neighborhoods-v2/* /neighborhoods/:splat 301\n", rules)
        import seo
        self.assertIn("neighborhoods-v2", seo.redirected_slugs(), "a leftover folder isn't published")


if __name__ == "__main__":
    unittest.main()
