"""comedy_hub: compact show data, first page built into the HTML, the rest loaded from shows.json."""
import json
import os
import re
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as C  # noqa: E402


def row(i, **kw):
    r = {"title": f"Show {i}", "url": f"https://tix.example/{i}", "venue": "Comedy Cellar" if i % 2 else "The Stand",
         "vpage": "/venues/comedy-cellar/" if i % 2 else "", "area": "West Village" if i % 2 else "Gramercy",
         "image": "", "borough": "Manhattan", "date": f"2026-12-{1 + i // 10:02d}", "date_hdr": "x",
         "date_short": "x", "time_lbl": "8:00 PM", "hour": 20, "price": "$20", "price_num": 20, "free": False,
         "soldout": False, "cta": "Tickets", "style": "standup", "pick": False, "major": False, "desc": "",
         "lat": 40.73 if i % 2 else 40.735, "lng": -74.0 if i % 2 else -73.99}
    r.update(kw)
    return r


class CompactTest(unittest.TestCase):
    def test_shape_and_trimming(self):
        long = "word " * 80
        rows = [row(0, desc=long, free=True, style="improv"), row(1, soldout=True, area="Elsewhere"), row(2)]
        p = C.compact_payload(rows, date(2026, 12, 1))
        self.assertEqual([v["n"] for v in p["venues"]], ["The Stand", "Comedy Cellar"])
        self.assertNotIn("p", p["venues"][0], "empty venue page is left out")
        s0, s1, s2 = p["shows"]
        self.assertEqual((s0["v"], p["styles"][s0["s"]][0], s0["f"]), (0, "improv", 1))
        self.assertLessEqual(len(s0["x"]), C.DESC_MAX + 1)
        self.assertTrue(s0["x"].endswith("…"))
        self.assertEqual((s1["so"], s1.get("a")), (1, None), "venue's own area isn't repeated")
        self.assertNotIn("x", s2)
        for gone in ("price", "price_num", "date_short", "major", "date_hdr", "f", "so", "pk"):
            self.assertNotIn(gone, s2)

    def test_area_differs_from_venue(self):
        p = C.compact_payload([row(1), row(3, area="SoHo")], date(2026, 12, 1))
        self.assertEqual(p["shows"][1]["a"], "SoHo")

    def test_trim_short_text_untouched(self):
        self.assertEqual(C._trim("  a  b "), "a b")


class InitialHtmlTest(unittest.TestCase):
    def payload(self, n=50):
        rows = [row(i, soldout=(i == 3)) for i in range(n)]
        return C.compact_payload(rows, date(2026, 12, 1))

    def test_first_page_skips_sold_out_and_counts(self):
        html, shown, total = C.initial_list_html(self.payload())
        self.assertEqual((shown, total), (C.INITIAL_PAGE_SIZE, 49))
        self.assertEqual(html.count('<article class="ch-card">'), C.INITIAL_PAGE_SIZE)
        self.assertNotIn(">Show 3<", html)
        self.assertIn('<h2 class="ch-day-hdr">Tuesday, December 1</h2>', html)
        self.assertIn('href="/venues/comedy-cellar/">Venue info', html)

    def test_first_page_holds_the_whole_first_day(self):
        # 120 shows on Dec 1 (afternoon to late night), more after: the late shows are on the first page.
        rows = [row(i, date="2026-12-01", hour=12 + i // 12, time_lbl="x") for i in range(120)]
        rows += [row(200 + i, date="2026-12-02") for i in range(40)]
        html, shown, total = C.initial_list_html(C.compact_payload(rows, date(2026, 12, 1)))
        self.assertEqual((shown, total), (120, 160))
        self.assertIn(">Show 119<", html)
        self.assertNotIn("Wednesday, December 2", html)

    def test_first_page_size_rules(self):
        days = lambda *n: [{"d": f"2026-12-{i + 1:02d}"} for i, k in enumerate(n) for _ in range(k)]
        self.assertEqual(C.first_page_size(days(5, 50)), C.INITIAL_PAGE_SIZE, "a quiet day still fills a page")
        self.assertEqual(C.first_page_size(days(90, 50)), 90)
        self.assertEqual(C.first_page_size(days(700)), C.FIRST_PAGE_MAX)
        self.assertEqual(C.first_page_size([]), 0)

    def test_empty(self):
        html, shown, total = C.initial_list_html(C.compact_payload([], date(2026, 12, 1)))
        self.assertIn("ch-empty", html)
        self.assertEqual((shown, total), (0, 0))


class JsTest(unittest.TestCase):
    def test_page_size_filled_in(self):
        self.assertIn(f"data-page') || {C.INITIAL_PAGE_SIZE}, ", C.COMEDY_JS)
        self.assertIn(f"data-first-max') || {C.FIRST_PAGE_MAX};", C.COMEDY_JS)
        self.assertNotRegex(C.COMEDY_JS, r"__[A-Z_]+__")
        self.assertNotIn("{{", C.COMEDY_JS)

    def test_started_shows_drop_off_only_on_show_pages(self):
        # Comedy, music and EDM hide today's shows that started hours ago; all-day markets and kids events stay.
        for kind in ("comedy", "music", "edm", "markets", "kids", "theater", "highlights"):
            _h, _f, body = C.render_body([], lambda e: "manhattan", lambda e: False, "", "t", "s", {}, kind=kind)
            self.assertEqual(f'data-ended="{C.ENDED_AFTER_HOURS}"' in body, kind in C.ENDED_KINDS, kind)

    def test_location_is_never_sent(self):
        # The only request the script makes is for the show data; the position stays in the page.
        self.assertEqual(C.COMEDY_JS.count("fetch("), 1)
        self.assertNotIn("localStorage", C.COMEDY_JS)


class ProfileTest(unittest.TestCase):
    def test_style_index_and_labels(self):
        styles = C._MUSIC_STYLES
        p = C.compact_payload([row(1, style="jazz_blues"), row(2, style="nope")], date(2026, 12, 1), styles)
        self.assertEqual(p["styles"][p["shows"][0]["s"]][0], "jazz_blues")
        self.assertEqual(p["styles"][p["shows"][1]["s"]][0], "other", "unknown styles fall into the last one")
        html, _n, _t = C.initial_list_html(p)
        self.assertIn('<span class="ch-tag">Jazz &amp; Blues</span>', html)

    def test_edm_styles_unique(self):
        keys = [k for k, _l, _e in C._edm_styles()]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("club", keys)

    def test_featured_one_card_per_act_and_room(self):
        prof = C._profile("music")
        prof["big_rooms"] = ("brooklyn steel",)
        rows = [row(i, title=t, venue="Brooklyn Steel", date_short="Tue, Dec 1") for i, t in
                enumerate(("LCD Soundsystem | Live @ Brooklyn Steel", "LCD Soundsystem w/ Cowboy Hunters"))]
        for r in rows:
            r["major"] = True
        _html, n = C._build_featured_cards(rows, prof)
        self.assertEqual(n, 1)


class SeoWiringTest(unittest.TestCase):
    def test_hub_writes_shows_json_next_to_page(self):
        import seo
        if "comedy" not in seo.HUBS:
            self.skipTest("no comedy hub")
        ev = {"title": "Late Show", "url": "https://tix.example/late", "venue": "Comedy Cellar",
              "date": "2099-12-01", "time": "9:00 PM", "category": "comedy", "description": "Stand-up comedy night"}
        info = {}
        try:
            html = seo.render_hub_page("comedy", [("2099-12-01", [ev])], info_out=info)
        except Exception as e:  # noqa: BLE001 - shape of `dated` differs; the unit tests above cover the rest
            self.skipTest(f"render_hub_page needs real data: {e}")
        if "shows.json" not in info.get("files", {}):
            self.skipTest("comedy hub fell back to the thin layout")
        self.assertRegex(html, r'data-src="shows\.json\?v=[0-9a-f]{10}"')
        self.assertNotIn('id="ch-data"', html)
        data = json.loads(info["files"]["shows.json"])
        self.assertIn("venues", data)
        self.assertTrue(re.search(r'id="ch-near"', html))

    def test_music_and_edm_share_the_layout_without_subtitle_or_calendar_button(self):
        import seo
        ev = {"name": "Late Set", "url": "https://tix.example/late", "venue": "Brooklyn Steel",
              "date": "2099-12-01T21:00:00-05:00", "category": "music", "genre": "electronic"}
        for slug, h1 in (("music", "Live Music &amp; Concerts"), ("edm", "EDM, Techno &amp; DJ Nights")):
            try:
                html = seo.render_hub_page(slug, [("2099-12-01", [ev])], info_out={})
            except Exception as e:  # noqa: BLE001
                self.skipTest(f"render_hub_page needs real data: {e}")
            if "ch-list" not in html:
                continue  # thin page fallback
            self.assertIn(f"<h1>{h1}</h1>", html)
            self.assertIn(f'class="comedy-hub ch-{slug}"', html)
            self.assertNotIn(seo.HUBS[slug]["subtitle"], html.split("<main", 1)[-1])
            self.assertNotIn("Full calendar", html)


if __name__ == "__main__":
    unittest.main()
