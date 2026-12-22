import json
import os
import re
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

import carousel_images
import free_museum_days
import exhibitions
import neighborhood_pages
import seo
import visitor_guide as vg
import visitor_guide_data as data
from scrapers import EASTERN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def event(name, when, lat=40.758, lng=-73.985, **more):
    return dict({"name": name, "url": f"https://example.com/{name.replace(' ', '-').lower()}", "venue": f"{name} Hall", "category": "music",
                 "_time": when, "_rank": 80, "latitude": lat, "longitude": lng, "image": "https://example.com/a.jpg"}, **more)


class VisitorGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = seo.render_visitor_guide_page("https://example.com/")

    def test_contents_link_every_section(self):
        self.assertIn('class="vg-toc"', self.html)
        for sid, _title in vg.SECTIONS:
            self.assertIn(f'href="#{sid}"', self.html)
            self.assertEqual(self.html.count(f'id="{sid}"'), 1, sid)

    def test_addresses_used_elsewhere_still_work(self):
        for sid in ("deals", "this-week", "museums", "neighborhoods", "getting-around"):  # free_museum_days.py links to #deals
            self.assertIn(f'id="{sid}"', self.html)

    def test_deals_and_nav(self):
        for needle in ("tdf.org/tkts", "luckyseat.com", "culturepass.nyc", "Katz"):
            self.assertIn(needle, self.html)
        self.assertIn('href="../things-to-do/" class="active"', self.html)

    def test_old_address_redirects(self):
        self.assertEqual(seo.HUB_REDIRECTS["things-to-do-nyc"], "things-to-do")
        self.assertIn("<h1>Things to Do</h1>", self.html)

    def test_in_sitemap_and_footer(self):
        self.assertIn("things-to-do/", seo.guide_paths())
        self.assertIn("things-to-do/", seo.site_footer_links("../"))

    def test_no_duplicate_ids(self):
        ids = re.findall(r'\sid="([^"]+)"', self.html)
        self.assertEqual(sorted(ids), sorted(set(ids)))

    def test_attraction_list_is_valid_json(self):
        block = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', vg.json_ld("https://example.com/")).group(1))
        self.assertEqual(len(block["itemListElement"]), len(data.PLACES))


class GuideDataTests(unittest.TestCase):
    def test_places(self):
        tags = {t for t, _ in data.TAGS}
        for pid, p in data.PLACES.items():
            self.assertTrue(40.49 < p[1] < 40.92 and -74.27 < p[2] < -73.69, pid)
            self.assertLessEqual(set(p[7].split()), tags, pid)

    def test_plans_use_known_places(self):
        for plan in data.PLANS:
            for _when, pid, _text in plan["stops"]:
                self.assertIn(pid, data.PLACES)

    def test_every_photo_exists_and_can_be_credited(self):
        used = [p[4] for p in data.PLACES.values()] + [p["photo"] for p in data.PLANS] + [h[1] for h in data.HOODS] + [m[1] for m in data.MUSEUMS]
        used += [s[1] for s in data.SHOWS if s[1]] + [s[2] for s in data.SEASONS] + [t[1] for t in data.TRIPS] + [vg.HERO]
        credits = vg.credits_html()
        for key in used:
            p = vg.PHOTOS[key]
            self.assertTrue(p["by"] and p["license"], key)
            self.assertTrue(p["src"].startswith("https://") and "/500px-" in p["src"], key)
            self.assertIn(p["page"].replace("&", "&amp;").replace("'", "&#x27;"), credits)

    def test_neighborhood_pages_exist(self):
        for title, _p, _l, slugs, *_ in data.HOODS:
            for s in slugs:
                self.assertTrue(neighborhood_pages.area_info(s), f"{title}: {s}")

    def test_museum_names_match_the_lists_they_read(self):
        free = {m["name"] for m in free_museum_days.load()["museums"]}
        shows = {v["name"] for v in exhibitions.load_venues()["venues"]}
        for name, _p, _u, _l, free_name, show_name in data.MUSEUMS:
            self.assertTrue(not free_name or free_name in free, name)
            self.assertTrue(not show_name or show_name in shows, name)

    def test_seasons_cover_the_year(self):
        self.assertEqual(sorted(m for s in data.SEASONS for m in s[1]), list(range(1, 13)))
        for month, first in ((12, "Winter"), (4, "Spring"), (8, "Summer"), (11, "Fall")):
            html = vg.seasons_html(date(2027, month, 5))
            self.assertLess(html.index(first), html.index("Now"))
            self.assertEqual(html.count(">Now<"), 1)


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 3, 3, 14, 0, tzinfo=EASTERN)  # a Wednesday

    def dated(self, *events):
        days = {}
        for e in events:
            days.setdefault(e["_time"].date(), []).append(e)
        return sorted(days.items())

    def test_tonight_and_nearby(self):
        show = event("Big Show", self.now.replace(hour=20))
        far = event("Far Show", self.now.replace(hour=20), lat=40.60, lng=-74.10)
        with mock.patch("event_pages._pin", lambda e: (e["latitude"], e["longitude"])), mock.patch("picks._eligible", lambda e: True):
            live = vg.live_data(self.dated(show, far), None, self.now)
        self.assertEqual({e["name"] for e in live["tonight"]}, {"Big Show", "Far Show"})
        self.assertEqual([e["name"] for e in live["near"]["midtown"]], ["Big Show"])   # ends in Times Square
        self.assertIn("On tonight near the last stop", vg.plans_html(live))

    def test_nearby_stays_on_this_side_of_the_river(self):
        pier = event("Pier Show", self.now.replace(hour=20), lat=40.7052, lng=-74.0027)      # Manhattan, 0.7 miles from the Promenade
        street = event("Montague Show", self.now.replace(hour=20), lat=40.6945, lng=-73.9935)
        with mock.patch("event_pages._pin", lambda e: (e["latitude"], e["longitude"])), mock.patch("picks._eligible", lambda e: True):
            near = vg._near_plans(self.dated(pier, street), self.now)
        self.assertEqual([e["name"] for e in near["downtown"]], ["Montague Show"])

    def test_event_text_is_escaped(self):
        html = vg._event_cards([event("<b>Loud</b>", self.now.replace(hour=20))], True)
        self.assertNotIn("<b>Loud", html)

    def test_one_failure_leaves_the_rest(self):
        with mock.patch.object(vg, "_on_view", side_effect=ValueError("bad file")):
            live = vg.live_data(None, None, self.now)
        self.assertEqual(live["on_view"], {})
        self.assertTrue(live["free"])
        self.assertIn('id="museums"', vg.body_html(live))

    def test_free_hours_already_over_today_are_skipped(self):
        e = {"date": self.now.date(), "time": "4–5:30 PM"}
        self.assertFalse(vg._over(e, self.now))
        self.assertTrue(vg._over(e, self.now.replace(hour=17, minute=30)))
        self.assertFalse(vg._over(dict(e, date=self.now.date() + timedelta(days=1)), self.now.replace(hour=22)))

    def test_card_pictures_get_local_copies(self):
        found = [m.group(2) for m in carousel_images._IMG_RE.finditer(vg.body_html(vg.live_data(None, None, self.now)))]
        self.assertGreater(len(found), 60)


if __name__ == "__main__":
    unittest.main()
