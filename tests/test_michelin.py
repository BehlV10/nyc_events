"""/michelin/ (michelin.py): the hand-kept list stays well formed, and the page works in a browser."""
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guide_hubs  # noqa: E402
import nyc_geo  # noqa: E402
import michelin as R  # noqa: E402
from scripts import enrich_michelin as E  # noqa: E402
import seo  # noqa: E402

SITE = "https://nycfunevents.com"


class Data(unittest.TestCase):
    def setUp(self):
        self.data = R.load()
        self.all = R.with_branches(self.data["bib"]) + self.data["past"] + self.data["starred"] + self.data["past_starred"] + self.data["famous"]

    def test_every_place_is_whole_and_in_its_borough(self):
        for r in self.all:
            self.assertTrue(r["name"] and r["food"] and r["area"] and r["addr"], r)
            self.assertEqual(nyc_geo.borough_at(*r["ll"]), r["boro"], r)
            self.assertNotRegex(json.dumps(r), r"<|\|", r)

    def test_kinds(self):
        self.assertTrue(all(2020 < r["year"] <= self.data["guide"] for r in self.data["bib"]))
        for r in self.data["past"] + self.data["past_starred"]:
            self.assertEqual(r["years"], sorted(set(r["years"])), r)
            self.assertTrue(2020 < r["years"][0] and r["year"] == r["years"][-1] < self.data["guide"], r)
        self.assertTrue(all(r["stars"] in (1, 2, 3) for r in self.data["past_starred"]))
        self.assertTrue(all(r["stars"] in (1, 2, 3) for r in self.data["starred"]))
        self.assertTrue(all(r["readers"] >= self.data["min_readers"] for r in self.data["famous"]))

    def test_a_past_award_isnt_a_current_one(self):
        for past, now in (("past", "bib"), ("past_starred", "starred")):
            self.assertFalse({r["name"] for r in self.data[past]} & {r["name"] for r in self.data[now]})

    def test_no_place_twice(self):
        places = [(r["name"], r["addr"]) for r in self.all]
        self.assertEqual(len(places), len(set(places)))

    def test_enriched_fields_are_clean(self):
        for r in self.all:
            if "grade" in r:
                self.assertIn(r["grade"], ("A", "B", "C"), r)
            if "website" in r:
                self.assertRegex(r["website"], r"^https?://", r)
            self.assertNotIn("hours", r, r)
            self.assertNotIn("tags", r, r)


    def test_booking_pages(self):
        book = [r["book"] for r in self.all if "book" in r]
        self.assertEqual(len(book), len(set(book)))   # one address, one page: a branch never gets the main one's
        for u in book:
            self.assertRegex(u, r"^https://[^\s?]+(\?(rid=\d+&restref=\d+|spot_id=\d+))?$")   # no dates or tracking
            if "resy.com" in u:
                self.assertRegex(u, r"^https://resy\.com/cities/new-york-ny/venues/[a-z0-9-]+$")
        self.assertEqual([r["name"] for r in self.data["starred"] + self.data["past_starred"] if "book" not in r], [])


class Inspections(unittest.TestCase):
    """scripts/enrich_michelin.py: a health grade and phone number belong to the restaurant, not to one with the same building number."""

    def same(self, name, addr, dba, street):
        return E._same_place(name, addr, {"dba": dba, "street": street})

    def test_another_street_is_another_place(self):
        for name, addr, dba, street in (
                ("Eleven Madison Park", "11 Madison Avenue", "GRAND ELEVEN", "AVENUE OF THE AMERICAS"),
                ("Daniel", "60 East 65th Street", "DANIEL CORPUZ CHOCOLATIER", "MULBERRY STREET"),
                ("Jōji", "1 Vanderbilt Avenue", "ANITTA JUICE BAR", "AUDUBON AVENUE"),
                ("Jōji", "1 Vanderbilt Avenue", "LE PAVILLON", "VANDERBILT AVENUE"),
                ("bōm", "17 West 19th Street", "OIJIMI", "WEST   19 STREET"),
                ("C as in Charlie", "5 Bleecker Street", "CHARLIE BIRD", "KING STREET"),
                ("Little Myanmar", "150 East 2nd Street", "THE LITTLE ONE", "EAST BROADWAY"),
                ("Taqueria El Chato", "620 Manhattan Avenue", "NENE TAQUERIA / BROOKLYN CORNER STORE", "ATLANTIC AVENUE")):
            self.assertFalse(self.same(name, addr, dba, street), name)

    def test_the_same_place_spelled_the_citys_way(self):
        for name, addr, dba, street in (
                ("Jōji", "1 Vanderbilt Avenue", "JOJI", "VANDERBILT AVENUE"),
                ("CheLi", "19 St. Marks Place", "CHELI", "ST MARKS PLACE"),
                ("Gordo's Cantina", "140 St. Nicholas Avenue", "GORDOS CANTINA", "SAINT NICHOLAS AVENUE"),
                ("Haenyeo", "239 Fifth Avenue", "HAENYEO", "5 AVENUE"),
                ("Ruffian", "125 East 7th Street", "RUFFIAN WINE BAR", "EAST    7 STREET"),
                ("Yamada", "16 Elizabeth Street", "YAMADA", "ELIZABETH ST"),
                ("Oiji Mi", "17 West 19th Street", "OIJIMI", "WEST   19 STREET")):
            self.assertTrue(self.same(name, addr, dba, street), name)


class Page(unittest.TestCase):
    def test_page(self):
        html = R.render(SITE)
        data = R.load()
        self.assertEqual(html.count('data-kind="bib"'), len(R.with_branches(data["bib"])))
        self.assertEqual(html.count('data-kind="past"'), len(data["past"]))
        self.assertEqual(html.count('data-kind="starred"'), len(data["starred"]))
        self.assertEqual(html.count('data-kind="paststar"'), len(data["past_starred"]))
        self.assertEqual(html.count('data-kind="famous"'), len(data["famous"]))
        self.assertIn("List_of_Michelin-starred_restaurants_in_New_York_City", html)
        self.assertIn("We aren't connected with Michelin", html)

    def test_other_locations_say_where_the_award_is(self):
        html = R.render(SITE)
        self.assertRegex(html, r"Another location</span>.{0,220}</div><h3>Jiang Nan</h3><p>Chinese · Chinatown · 103 Bowery</p>"
                               r"<p>The Bib Gourmand is for the one at 133-42 39th Avenue, Flushing.</p>")

    def test_past_awards_say_which_guides(self):
        self.assertEqual(R._years([2021, 2022, 2024]), "2021–2022, 2024")
        html = R.render(SITE)
        self.assertRegex(html, r"<span>Had 1 star, 2021–2025</span>.{0,200}<h3>Le Coucou</h3>")
        self.assertRegex(html, r"<span>Had a Bib Gourmand, 2021–2022</span>.{0,200}<h3>Rubirosa</h3>")

    def test_names_are_escaped(self):
        data = R.load()
        data["bib"] = [dict(data["bib"][0], name="<b>x</b> & Co")]
        self.assertNotIn("<b>x</b>", R.render(SITE, data))

    def test_linked_and_indexed(self):
        html = R.render(SITE)
        self.assertNotIn('content="noindex', html)
        self.assertIn("michelin/", seo.guide_paths())
        self.assertIn("/michelin/", guide_hubs.more_menu_html("../"))
        self.assertIn('id="r-areas-data"', html)
        self.assertIn("r-mta", html)
        self.assertIn("Google Maps &amp; Reviews", html)
        self.assertIn('id="r-line"', html)
        self.assertIn('class="r-top-areas"', html)
        self.assertIn('class="r-split"', html)
        self.assertIn("Reserve on Resy ↗", html)
        self.assertIn("Booking info ↗", html)
        self.assertEqual(R._reserve_label({"book": "https://www.askanyc.com/reserve"}), "Reserve ↗")
        self.assertIsNone(R.reserve_url({"name": "Gray's Papaya", "food": "Hot dogs", "area": "Upper West Side"}))
        self.assertIsNotNone(R.reserve_url({"name": "Bungalow", "food": "Indian", "area": "East Village"}))


class InBrowser(unittest.TestCase):
    """tests/browser/michelin.mjs. Skipped without node or Chrome."""

    def test_filters_and_near_me(self):
        from test_hub_filters_browser import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "michelin"))
            with open(os.path.join(d, "michelin", "index.html"), "w", encoding="utf-8") as f:
                f.write(R.render(SITE))
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "michelin.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/michelin/", str(_free_port())],
                                      capture_output=True, text=True, timeout=60)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        data = R.load()
        bibs = len(R.with_branches(data["bib"])) + len(data["past"])   # both are on when it opens
        self.assertEqual(r["errors"], [], r)
        self.assertEqual(r["start"], bibs, r)
        self.assertEqual(r["all"], bibs + len(data["starred"]) + len(data["past_starred"]) + len(data["famous"]), r)
        self.assertEqual(r["past"], len(data["past"]), r)
        self.assertEqual(r["starred"], len(data["starred"]), r)
        self.assertEqual(r["paststar"], len(data["past_starred"]), r)
        self.assertEqual(r["famous"], len(data["famous"]) + sum("readers" in x for x in data["past"] + data["past_starred"]), r)
        self.assertEqual(r["three"], sum(x["stars"] == 3 for x in data["starred"]), r)
        self.assertEqual(r["found"], ["103 Bowery", "133-42 39th Avenue", "Thomson Avenue"], r)
        self.assertEqual(r["near"]["n"], bibs, r)
        self.assertEqual(r["near"]["miles"], sorted(r["near"]["miles"]), r)
        self.assertIn(r["near"]["first"], ("CheLi", "Jiang Nan", "Alley 41"), r)
        self.assertEqual(r["off"], [bibs, ""], r)
        self.assertLessEqual(r["overflow"], 0, r)
        self.assertGreaterEqual(r["minInputFont"], 16, r)


if __name__ == "__main__":
    unittest.main()
