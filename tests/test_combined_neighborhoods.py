"""Any neighborhoods together: /neighborhoods/soho+fidi/ (neighborhood_pages.render_mix_page and _redirects)."""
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import neighborhood_pages as N  # noqa: E402
from test_hub_filters_browser import _chrome, _free_port  # noqa: E402
from test_neighborhood_pages import SITE, _sample  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Names(unittest.TestCase):
    def test_what_people_type(self):
        aliases = N.area_aliases()
        for typed, slug in (("bed-stuy", "bedford-stuyvesant"), ("gowanus", "carroll-gardens-cobble-hill-gowanus-red-hook"),
                            ("alphabet-city", "east-village"), ("soho", "soho-little-italy-hudson-square"),
                            ("long-island-city", "long-island-city-hunters-point"),
                            ("fidi", "financial-district-battery-park-city"),
                            ("battery-park-city", "financial-district-battery-park-city"),
                            ("murray-hill", "murray-hill-kips-bay")):
            self.assertEqual(aliases[typed], [slug], typed)
        for slug in ("fort-greene", "west-village", "prospect-heights", "williamsburg", "bushwick", "park-slope", "greenpoint"):
            self.assertTrue(N.area_info(slug), slug)

    def test_shared_names_are_every_area(self):
        self.assertEqual(len(N.area_aliases()["upper-east-side"]), 3)
        self.assertEqual(N.area_aliases()["ues"], N.area_aliases()["upper-east-side"])
        self.assertEqual(len(N.area_aliases()["uws"]), 3)

    def test_aliases_name_real_areas_and_never_hide_a_page(self):
        for alias, slugs in N.area_aliases().items():
            self.assertTrue(slugs, alias)
            self.assertIsNone(N.area_info(alias), alias)
            self.assertRegex(alias, r"^[a-z0-9]+(-[a-z0-9]+)*$")
            for s in slugs:
                self.assertTrue(N.area_info(s), f"{alias}: {s}")

    def test_every_short_name_leads_back_to_its_area(self):
        for slug in [*N.NEIGHBORHOODS, *N.city_areas()]:
            token = N.area_token(slug)
            self.assertEqual([token] if N.area_info(token) else N.area_aliases()[token], [slug], token)


class Page(unittest.TestCase):
    def test_written_and_out_of_search(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):   # a second build clears leftover folders, not this one
                _written, sitemap = N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            with open(os.path.join(d, "neighborhoods", "mix", "index.html"), encoding="utf-8") as f:
                page = f.read()
            with open(os.path.join(d, "neighborhoods", "east-village", "index.html"), encoding="utf-8") as f:
                hood = f.read()
            with open(os.path.join(d, "neighborhoods", "index.html"), encoding="utf-8") as f:
                self.assertIn('href="mix/"', f.read())
        self.assertIn('content="noindex, follow"', page)
        self.assertNotIn("mix", " ".join(row[0] for row in sitemap))
        data = json.loads(re.search(r'id="mix-areas">(.*?)</script>', page, re.S).group(1))
        self.assertEqual(data["areas"]["east-village"], ["East Village", "east-village", 4])
        self.assertEqual(data["areas"]["bedford-stuyvesant"][1:], ["bed-stuy", 0], "a quiet area still has a name")
        self.assertEqual(data["alias"]["fidi"], ["financial-district-battery-park-city"])
        self.assertIn('href="../mix/?with=east-village"', hood)


class Addresses(unittest.TestCase):
    def test_redirect_rules(self):
        with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
            rules = [line.split() for line in f if line.startswith("/")]
        self.assertIn(["/neighborhoods/:a+:b/", "/neighborhoods/mix/", "200"], rules)
        self.assertIn(["/neighborhoods/:a+:b", "/neighborhoods/:a+:b/", "301"], rules)
        first = next(i for i, r in enumerate(rules) if "*" in r[0] or ":" in r[0])
        self.assertLessEqual(len(rules) - first, 100, "Cloudflare's limit on rules from the first * or :name on")


class InBrowser(unittest.TestCase):
    def test_typed_address_adding_and_removing(self):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(N, "_listed", return_value=True):   # one show is enough for a "nearby" chip here
                N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)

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
                    [node, os.path.join(ROOT, "tests", "browser", "combined_neighborhoods.mjs"), chrome,
                     f"http://127.0.0.1:{httpd.server_address[1]}/", str(_free_port())],
                    capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(res["pageErrors"], [])
        village = ["Tompkins Market", "Webster Show 0", "Webster Show 1", "Webster Show 2"]
        typed = res["typed"]
        self.assertEqual(typed["chips"], ["east-village", "astoria"], "two names for one area are one area")
        self.assertEqual(typed["titles"], sorted(village + ["Screening Talk"]))
        self.assertEqual(typed["path"], "/neighborhoods/alphabet-city+Astoria+east-village+nowhere/", "left as typed")
        self.assertIn("nowhere", typed["note"])
        self.assertIn("Bowery Show", res["added"]["titles"])
        self.assertEqual(res["added"]["path"], "/neighborhoods/alphabet-city+astoria+les/")
        self.assertEqual(res["removed"]["path"], "/neighborhoods/astoria+les/")
        self.assertNotIn("Webster Show 1", res["removed"]["titles"])
        self.assertEqual(res["withQuery"]["name"], "Astoria and Gowanus")
        self.assertRegex(res["nearby"]["path"], r"^/neighborhoods/east-village\+[a-z-]+/$")


if __name__ == "__main__":
    unittest.main()
