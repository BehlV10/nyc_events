"""One page per event (/e/<slug>/) for Google's event results."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import event_pages  # noqa: E402
import seo  # noqa: E402
from test_hubs import _dated, _day_at  # noqa: E402

SITE = "https://nycfunevents.com"
ISO = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d[+-]\d\d:\d\d)?")


def _sample():
    return _dated({
        "Bowery Feed": [
            ("Late Show", _day_at(1, 20), {"venue": "Bowery Ballroom", "category": "music", "price": "$25"}),
            ("Late Show", _day_at(2, 20), {"venue": "Bowery Ballroom", "category": "music", "price": "$25"}),
            ("Far Off Show", _day_at(45, 20), {"venue": "Bowery Ballroom", "category": "music"}),
        ],
        "Mercury Feed": [("Jazz Night", _day_at(1, 22), {"venue": "Mercury Lounge", "category": "music",
                                                          "description": "A night of jazz."})],
        "Jersey Feed": [("Jersey Show", _day_at(1, 20), {"venue": "Starland Ballroom", "category": "music",
                                                         "address": "570 Jernee Mill Rd, Sayreville, NJ"})],
    })


def _ld(html):
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


class EventPagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dated = _sample()
        cls.pages = event_pages.event_page_index(cls.dated)

    def _page(self, name):
        return next(p for p in self.pages.values() if p["events"][0]["name"] == name)

    def test_one_page_per_series_within_the_window(self):
        names = sorted(p["events"][0]["name"] for p in self.pages.values())
        self.assertIn("Late Show", names)
        self.assertIn("Jazz Night", names)
        self.assertNotIn("Far Off Show", names)  # beyond WINDOW_DAYS
        self.assertEqual(len(self._page("Late Show")["events"]), 2)

    def test_slug_is_stable_and_readable(self):
        e = self._page("Late Show")["events"][0]
        slug = event_pages.event_slug(e)
        self.assertTrue(slug.startswith("late-show-"))
        self.assertEqual(slug, event_pages.event_slug(dict(e, date="2030-01-01")))  # dates don't change the URL

    def test_page_markup_and_source_button(self):
        page = self._page("Late Show")
        html = event_pages.render_event_page(page, SITE)
        events = [b for b in _ld(html) if b.get("@type") == "Event"]
        self.assertEqual(len(events), 2)
        for ev in events:
            self.assertRegex(ev["startDate"], ISO)
            self.assertEqual(ev["url"], f"{SITE}/e/{page['slug']}/")
            self.assertTrue(ev["offers"]["url"].startswith("https://x.example/"))
        self.assertIn('class="go" href="https://x.example/', html)
        self.assertIn("check there before you go", html)
        self.assertIn(f'<link rel="canonical" href="{SITE}/e/{page["slug"]}/">', html)
        self.assertNotIn("?v=", html)  # no hourly cache-buster: unchanged pages aren't re-uploaded

    def test_unknown_price_is_left_out_of_the_offer(self):
        page = {"slug": "x", "events": [dict(self._page("Late Show")["events"][0], price=p) for p in (None, "$1,250")]}
        unknown, known = (i["offers"] for i in event_pages._ld_events(page, SITE, "e/x/"))
        self.assertNotIn("price", unknown)
        self.assertNotIn("priceCurrency", unknown)
        self.assertEqual((known["price"], known["priceCurrency"]), ("1250", "USD"))

    def test_write_pages_sitemap_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "e", "old-event-abc123")
            os.makedirs(stale)
            written, sitemap = event_pages.write_event_pages(d, self.dated, SITE)
            self.assertFalse(os.path.exists(stale))
            self.assertEqual(len(sitemap), len(self.pages))
            for path, _cf, _pr in sitemap:
                self.assertTrue(os.path.isfile(os.path.join(d, path, "index.html")))
            day = _day_at(1, 20).date().isoformat()
            with open(os.path.join(d, "e", day, "index.html"), encoding="utf-8") as f:
                day_html = f.read()
            self.assertIn("noindex", day_html)
            self.assertIn("Late Show", day_html)

    def test_a_bad_character_stops_no_page(self):
        for _day, evs in self.dated:
            for e in evs:
                e["about"] = e["description"] = "The social where music is the prior\ud835"
        with tempfile.TemporaryDirectory() as d:
            _written, sitemap = event_pages.write_event_pages(d, self.dated, SITE)
            self.assertEqual(len(sitemap), len(self.pages))
            for path, _cf, _pr in sitemap:
                self.assertTrue(os.path.isfile(os.path.join(d, path, "index.html")))

    def test_cap(self):
        pages = event_pages.event_page_index(self.dated, max_pages=1)
        self.assertEqual(len(pages), 1)

    def test_past_dates_drop_off(self):
        later = _day_at(1, 23) + timedelta(hours=3)
        pages = event_pages.event_page_index(self.dated, now=later)
        late = [p for p in pages.values() if p["events"][0]["name"] == "Late Show"]
        self.assertEqual(len(late[0]["events"]), 1)


class PageContentTest(unittest.TestCase):
    """What a page tells a visitor beyond the listing: address, end time, transit, and what's around it."""

    @classmethod
    def setUpClass(cls):
        # Terra Blues, and The Bitter End a block away
        terra = {"venue": "Terra Blues", "category": "music", "lat": 40.7284, "lng": -73.99928}
        near = {"venue": "The Bitter End", "category": "music", "lat": 40.72836, "lng": -73.99912}
        far = {"venue": "Far Room Test Hall", "category": "music", "lat": 40.8501, "lng": -73.8662}
        cls.start = _day_at(1, 20)
        dated = _dated({
            "Terra Feed": [
                ("Blues Band", cls.start, dict(terra, address="149 Bleecker St, New York, NY 10012", url="https://terra.example/events/one",
                                               about="A nightly blues machine with rotating band leaders.", ends_at=(cls.start + timedelta(hours=2)).isoformat(),
                                               page_image="https://img.example/band.jpg")),
                ("Blues Band", _day_at(3, 20), dict(terra, url="https://terra.example/events/two")),
                ("Acoustic Set", _day_at(2, 19), dict(terra, url="https://terra.example/events/three")),
            ],
            "Bitter Feed": [
                ("Early Songs", _day_at(1, 18), dict(near, url="https://bitter.example/events/a1")),
                ("Late Jam", _day_at(1, 23), dict(near, url="https://bitter.example/events/a2")),
                ("Same Time Trio", _day_at(1, 20), dict(near, url="https://bitter.example/calendar/")),
            ],
            "Far Feed": [("Bronx Late Set", _day_at(1, 23), dict(far, url="https://far.example/events/z")),
                         ("Jr Testman Quintet", _day_at(4, 20), dict(far, url="https://far.example/events/jr"))],
            "Room Feed": [("Jr Testman Quintet | Late Set", _day_at(5, 22), dict(terra, url="https://terra.example/events/jr")),
                          ("Open Mic Night", _day_at(5, 18), dict(terra, url="https://terra.example/events/om"))],
        })
        cls.pages = event_pages.event_page_index(dated)
        cls.around = event_pages.Around(cls.pages)
        cls.page = cls._named("Blues Band")
        cls.html = event_pages.render_event_page(cls.page, SITE, cls.around)

    @classmethod
    def _named(cls, name):
        return next(p for p in cls.pages.values() if p["events"][0]["name"] == name)

    def _section(self, start, end="<h2>"):
        return self.html.split(start, 1)[1].split(end, 1)[0]

    def test_facts(self):
        self.assertIn("149 Bleecker St", self.html)
        self.assertIn("8 PM – 10 PM", self.html)
        self.assertIn("A nightly blues machine", self.html)
        self.assertIn('class="ev-hero" src="https://img.example/band.jpg"', self.html)
        self.assertIn('property="og:image" content="https://img.example/band.jpg"', self.html)
        event = next(b for b in _ld(self.html) if b.get("@type") == "Event")
        self.assertIn("T22:00:00", event["endDate"])

    def test_an_end_just_before_midnight_is_not_shown(self):
        start = _day_at(1, 22)
        ends = lambda t: event_pages._end_time({"_time": start, "ends_at": t.isoformat()})
        self.assertIsNone(ends(start.replace(hour=23, minute=55)))
        self.assertEqual(ends(start.replace(hour=23, minute=30)).minute, 30)

    def test_subway(self):
        self.assertIn("<dt>Subway</dt>", self.html)
        name, routes, mins = event_pages.subway_near((40.7300, -74.0010))[0]
        self.assertEqual((name, routes), ("W 4 St-Wash Sq", list("ABCDEFM")))
        self.assertTrue(2 <= mins <= 6)
        self.assertEqual(event_pages.subway_near(None), [])

    def test_map_is_centered_on_the_place(self):
        tiles = re.findall(r"tile\.openstreetmap\.org/16/(\d+)/(\d+)\.png.*?50% \+ (-?\d+)px\);top:(-?\d+)px", self.html)
        self.assertTrue(any(int(left) <= 0 < int(left) + 256 and int(top) <= 120 < int(top) + 256 for _x, _y, left, top in tiles))
        self.assertIn(("19296", "24636"), {(x, y) for x, y, _l, _t in tiles})  # Bleecker St
        self.assertIn("openstreetmap.org/copyright", self.html)

    def test_each_date_links_to_its_own_listing(self):
        dates = self._section('class="dates"', "</ul>")
        self.assertIn("https://terra.example/events/one", dates)
        self.assertIn("https://terra.example/events/two", dates)

    def test_what_is_around(self):
        night = self._section("<h2>Make a night of it</h2>")
        before, after = night.split("After, close by")
        self.assertIn("Early Songs", before)
        self.assertIn("Late Jam", after)
        self.assertNotIn("Bronx Late Set", night)
        self.assertIn("Acoustic Set", self._section("Also at Terra Blues"))
        self.assertIn("Same Time Trio", self._section("Similar that night", "</ul>"))

    def test_eat_nearby(self):
        self.assertIn("<h2>Eat nearby</h2>", self.html)
        self.assertIn('href="../../michelin/#eat-', self.html)

    def test_share_sends_the_organizers_link(self):
        self.assertIn('data-share="https://terra.example/events/one"', self.html)
        trio = event_pages.render_event_page(self._named("Same Time Trio"), SITE, self.around)
        self.assertIn('data-share=""', trio)  # its link is the venue's calendar: our page says more

    def test_guides_know_which_page_to_share(self):
        events = [dict(p["events"][0]) for p in self.pages.values()]
        event_pages.tag_pages(events, self.pages)
        share = {e["name"]: e["_share_page"] for e in events}
        self.assertTrue(share["Same Time Trio"])
        self.assertFalse(share["Blues Band"])

    def test_own_link(self):
        for url in ("https://www.terrablues.com/events/4ljxj53ala7xa8p", "https://dice.fm/event/6aac70d1", "https://sonyhall.com/shows/?eid=TWL1484845",
                    "https://www.anthologyfilmarchives.org/film_screenings/calendar?view=list&month=01&year=2027#showing-62532"):
            self.assertTrue(event_pages.own_link(url), url)
        for url in ("", None, "https://cafeornithology.com/", "https://www.petescandystore.com/calendar/", "https://x.example/shows?month=2027-01",
                    "https://www.google.com/search?q=Late+Show+NYC"):
            self.assertFalse(event_pages.own_link(url), url)
        self.assertFalse(event_pages.own_link("https://x.example/lineup", {"https://x.example/lineup": 2}))

    def _html(self, name):
        return event_pages.render_event_page(self._named(name), SITE, self.around)

    def test_a_page_without_photo_or_text_opens_with_the_map_and_the_venue(self):
        html = self._html("Acoustic Set")
        self.assertIn('class="ev-map top"', html)
        self.assertEqual(html.count('class="ev-map'), 1)
        self.assertNotIn("Getting there", html)
        self.assertLess(html.index("About Terra Blues"), html.index('<dl class="facts">'))
        self.assertIn("Venue website", html)
        self.assertGreater(self.html.index("About Terra Blues"), self.html.index('<dl class="facts">'))

    def test_chips_link_to_the_guide_and_the_neighborhood(self):
        chips = self._section('class="chips"', "</ul>")
        self.assertIn('href="../../jazz/"', chips)
        self.assertIn('href="../../neighborhoods/greenwich-village/"', chips)

    def test_a_neighborhood_without_a_page_is_named_not_linked(self):
        html = event_pages.render_event_page(self.page, SITE, self.around, hoods={"astoria"})
        chips = html.split('class="chips"')[1].split("</ul>")[0]
        self.assertNotIn("neighborhoods/greenwich-village/", chips)
        self.assertIn("Greenwich Village", chips)

    def test_the_acts_other_rooms(self):
        self.assertIn("Far Room Test Hall", self._html("Jr Testman Quintet | Late Set").split("More dates for Jr Testman Quintet", 1)[1])
        self.assertNotIn("More dates for", self._html("Open Mic Night"))

    def test_act_name(self):
        act = lambda n, c="music": event_pages.act_name({"name": n, "category": c})
        self.assertEqual(act("Jr Mack Band | Late Set"), "Jr Mack Band")
        self.assertEqual(act("Masters of Techno: Stan Christ"), "Masters of Techno")
        for title in ("Open Mic Night", "Monday Night Jazz Jam", "Trivia", "NYC Comedy Show"):
            self.assertEqual(act(title), "", title)
        self.assertEqual(act("Curator Tour with Ana Ruiz", "art"), "")

    def test_unchanged_pages_are_identical(self):
        self.assertEqual(self.html, event_pages.render_event_page(self.page, SITE, event_pages.Around(self.pages)))


class IndexNowNewEventsTest(unittest.TestCase):
    def test_new_event_urls_join_the_ping(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import ping_indexnow

        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".cache"))
            with open(os.path.join(d, ".cache", "indexnow_new_urls.txt"), "w") as f:
                f.write(f"{SITE}/e/new-show-abc123/\nhttps://elsewhere.example/x/\n")
            old_root, ping_indexnow.ROOT = ping_indexnow.ROOT, d
            try:
                payload = ping_indexnow.build_payload(SITE, "k" * 32)
            finally:
                ping_indexnow.ROOT = old_root
        self.assertIn(f"{SITE}/e/new-show-abc123/", payload["urlList"])
        self.assertNotIn("https://elsewhere.example/x/", payload["urlList"])


if __name__ == "__main__":
    unittest.main()
