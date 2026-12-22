"""The neighbourhood page layout: tidy venue names, the "add nearby" chips (which areas touch), and the rows and
week.json the page script merges."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import neighborhood_pages as N  # noqa: E402
import nyc_geo  # noqa: E402
import seo  # noqa: E402
import venue_pages as V  # noqa: E402
from test_area_lists import SITE, _sample  # noqa: E402


class VenueNames(unittest.TestCase):
    def test_display_venue(self):
        cases = {
            "1561 Bedford Ave Brooklyn, NY 11225 United States": "1561 Bedford Ave",
            "Bar Bayeux (Brooklyn, NY)": "Bar Bayeux",
            "Acoustik Garden Lounge (1515 Atlantic Ave., Brooklyn)": "Acoustik Garden Lounge",
            "Whoopsie Daisy (225 Rogers Avenue, Kings County)": "Whoopsie Daisy",
            "Salon on Kingston, Kingston Avenue, Brooklyn, NY, USA": "Salon on Kingston",
            "Juna, Brooklyn": "Juna",
            "THE BLUE ROOM BAR (Brooklyn, NY)": "The Blue Room Bar",
            # parentheses that say something stay, and names that only start or end with a borough
            "Gymnasium (in St. John's Park)": "Gymnasium (in St. John's Park)",
            "Clinton Hill (RSVP for address)": "Clinton Hill (RSVP for address)",
            "Brooklyn Bowl": "Brooklyn Bowl",
            "BAM": "BAM",
            "Union Hall, Park Slope": "Union Hall, Park Slope",
        }
        for raw, want in cases.items():
            self.assertEqual(V.display_venue(raw), want, raw)

    def test_street_line(self):
        self.assertEqual(V.street_line({"venue": "Bar Bayeux", "address": "1066 Nostrand Avenue, Brooklyn, NY 11225"}),
                         "1066 Nostrand Ave")
        self.assertEqual(V.street_line({"venue": "X", "address": "Pride Center, 1561 Bedford Ave, Brooklyn"}), "1561 Bedford Ave")
        self.assertEqual(V.street_line({"venue": "X", "address": "1084 RUTLAND ROAD, Brooklyn"}), "1084 Rutland Rd")
        self.assertEqual(V.street_line({"venue": "X", "address": "St. John's Park, Brooklyn, NY"}), "")
        # the name already is the address
        self.assertEqual(V.street_line({"venue": "1100 Fulton St, Brooklyn", "address": "1100 Fulton St, Brooklyn"}), "")


class Adjacent(unittest.TestCase):
    def test_touching_areas(self):
        a = nyc_geo.adjacent_areas()
        self.assertIn("Prospect Heights", a["Crown Heights"])
        self.assertIn("Bedford-Stuyvesant", a["Crown Heights"])
        self.assertIn("Bushwick", a["Ridgewood"])          # Brooklyn and Queens meet on land
        self.assertNotIn("Williamsburg", a["East Village"])  # but not across the East River
        self.assertNotIn("Mott Haven-Port Morris", a["Harlem"])


class DayCap(unittest.TestCase):
    def test_busy_day_keeps_its_evening(self):
        from datetime import datetime, timedelta
        from scrapers import EASTERN

        day = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        events = [{"name": f"Show {i}", "venue": f"Room {i}", "_time": day + timedelta(minutes=6 * i)}
                  for i in range(N.PER_DAY + 40)]
        shown = N.page_events({"events": events})
        self.assertEqual(len(shown), N.PER_DAY)
        self.assertEqual(shown[0]["name"], "Show 0")
        self.assertGreater(shown[-1]["_time"], events[N.PER_DAY]["_time"])  # not just the earliest PER_DAY
        self.assertEqual([e["_time"] for e in shown], sorted(e["_time"] for e in shown))


class Page(unittest.TestCase):
    def test_rows_chips_and_week_json(self):
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, _sample(), 8, 1, SITE)
            root = os.path.join(d, "neighborhoods")
            ch = open(os.path.join(root, "crown-heights", "index.html")).read()
            # Bed-Stuy borders Crown Heights and has events: a chip that is a plain link without the script
            self.assertIn('class="chip near" href="../bedford-stuyvesant/" data-slug="bedford-stuyvesant"', ch)
            self.assertIn('<li class="ev"', ch)
            self.assertIn('<use href="#i-music"/>', ch)
            self.assertIn('id="i-music"', ch)
            week = json.load(open(os.path.join(root, "bedford-stuyvesant", "week.json")))
            self.assertEqual(len(week), 8)
            self.assertTrue(all({"id", "d", "t", "n", "v", "k", "h"} <= set(r) for r in week))
            # the border event has one id on both pages, so merging them shows it once
            ph = {r["n"]: r["id"] for r in json.load(open(os.path.join(root, "prospect-heights", "week.json")))}
            chw = {r["n"]: r["id"] for r in json.load(open(os.path.join(root, "crown-heights", "week.json")))}
            self.assertEqual(ph["Border Gig"], chw["Border Gig"])
            areas = json.load(open(os.path.join(root, "areas.json")))
            self.assertEqual(areas["Bedford-Stuyvesant"], "bedford-stuyvesant")

    def test_chip_left_out_when_its_name_is_in_another(self):
        hoods = {s: {"slug": s, "events": [], "near": {}} for s in ("crown-heights", "prospect-heights", "prospect-park")}
        orig = N._listed
        try:
            N._listed = lambda s, h: True
            self.assertNotIn("prospect-park", N.neighbors_of("crown-heights", hoods))
            self.assertIn("prospect-heights", N.neighbors_of("crown-heights", hoods))
        finally:
            N._listed = orig

    def test_combined_page_covers_its_parts(self):
        slugs = ("prospect-heights", "prospect-park", "park-slope", "crown-heights", "harlem", "east-harlem")
        hoods = {s: {"slug": s, "events": [], "near": {}} for s in slugs}
        hoods["prospect-heights"]["near"] = {"prospect-park": 9, "park-slope": 2}
        with mock.patch.object(N, "_listed", lambda s, h: True):
            for slug in ("prospect-heights", "crown-heights", "park-slope"):
                self.assertNotIn("prospect-park", N.neighbors_of(slug, hoods))
                self.assertNotIn('href="../prospect-park/"', N._others_html(slug, hoods))
            self.assertIn("park-slope", N.neighbors_of("prospect-heights", hoods))
            # a name inside another name isn't a part of it
            self.assertIn("harlem", N.neighbors_of("east-harlem", hoods))

    def test_nearby_list_is_styled_and_spaced(self):
        hoods = {s: {"slug": s, "events": [], "near": {}} for s in ("prospect-heights", "park-slope")}
        with mock.patch.object(N, "_listed", lambda s, h: True):
            html = N._others_html("prospect-heights", hoods)
        self.assertIn('<ul class="hub-hoods">', html)
        self.assertIn("Park Slope <span>Brooklyn · 0 this week</span>", html)

    def test_more_dates_wording(self):
        from datetime import datetime, timedelta
        import holiday_hub

        first = datetime(2030, 1, 1, 20)
        for extra, want in ((4, "and 1 more date."), (5, "and 2 more dates.")):
            run = [{"name": "Tour", "venue": "Hall", "_time": first + timedelta(days=i)} for i in range(extra + 1)]
            self.assertTrue(seo._collapse_series(run)[0]["_also"].endswith(want))
            self.assertTrue(holiday_hub.collapse_runs(run, seo._series_key)[0]["_also"].endswith(want))

    def test_row_matches_record(self):
        r = {"id": "abc", "d": "2030-01-02", "t": "2030-01-02T20:00:00-05:00", "w": "8:00", "m": "PM", "n": "A <Show>",
             "u": "https://x.example/", "v": "Bar", "vh": "venues/bar/", "s": "1 Main St", "c": "music", "k": "music",
             "h": 265, "f": 1, "a": "Also Fri."}
        html = N._row(r, area="Bed-Stuy")
        self.assertIn("A &lt;Show&gt;", html)
        self.assertIn('<a href="../../venues/bar/">Bar</a> · 1 Main St', html)
        self.assertIn('<span class="tag free">Free</span><span class="tag area">Bed-Stuy</span>', html)
        self.assertIn("data-free", html)

    def test_reddit_post_panel(self):
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, _sample(), 8, 1, SITE)
            root = os.path.join(d, "neighborhoods")
            js = open(os.path.join(root, "reddit.js"), encoding="utf-8").read()
            # the connector's layout, as a plain script
            self.assertIn("function redditPost(", js)
            self.assertNotRegex(js, r"(?m)^(?:export|import) ")
            page = open(os.path.join(root, "crown-heights", "index.html"), encoding="utf-8").read()
            self.assertRegex(page, r'id="hood-rd-btn" data-src="\.\./reddit\.js\?v=[0-9a-f]{8}"')
            self.assertIn('<div class="rd-open js-only" hidden>', page)  # only a #reddit link shows it
            self.assertIn('/neighborhoods/crown-heights/"', page)
            self.assertIn('data-place="the East Village"',
                          open(os.path.join(root, "east-village", "index.html"), encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
