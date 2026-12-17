"""The Kids & Family and Markets & Festivals pages."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import edm_hub  # noqa: E402
import kids_hub  # noqa: E402
import scrapers  # noqa: E402
import seo  # noqa: E402
import template as T  # noqa: E402
from scrapers import EASTERN, category_bucket, is_market_or_festival  # noqa: E402


def _day_at(days, hour, minute=0):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def _dated(sources):
    """{source name: [(title, when, extra fields)]} through the real render pipeline."""
    venues = []
    for name, rows in sources.items():
        events = [dict({"name": t, "date": w.astimezone(timezone.utc).isoformat(), "url": f"https://x.example/{name[:3]}{i}",
                        "venue": "Somewhere"}, **extra) for i, (t, w, extra) in enumerate(rows)]
        venues.append({"venue": name, "url": "https://x.example/", "error": None, "events": events})
    ctx = {}
    T.render_page({"generated_at": datetime.now(timezone.utc).isoformat(), "venues": venues}, split_deferred=True, context_out=ctx)
    return ctx["dated"]


class MarketClassification(unittest.TestCase):
    def test_markets_fairs_and_festivals(self):
        for name in ("Union Square Greenmarket", "Smorgasburg Williamsburg", "Brooklyn Flea @ DUMBO Archway", "Queens Night Market",
                     "9th Annual Wallabout Wonderland Holiday Market", "Grand Bazaar NYC: One of a Kind Bazaar",
                     "Hester Street Fair", "Craft Fair at the Armory", "NYC Halal Fest"):
            self.assertTrue(is_market_or_festival(name), name)

    def test_job_fairs_film_fests_and_calls_for_vendors_are_not(self):
        for name in ("Tech Job Fair", "College Fair at Baruch", "Brooklyn Film Festival Screening",
                     "Call for Vendors: Holiday Market", "Health Fair"):
            self.assertFalse(is_market_or_festival(name), name)

    def test_concert_feeds_dont_count(self):
        self.assertFalse(is_market_or_festival("All Ohio Balloon Festival 2026", "Songkick NYC Concerts"))
        self.assertFalse(is_market_or_festival("COLTRANE FESTIVAL I: Melissa Aldana", "Smoke Jazz Club"))
        self.assertTrue(is_market_or_festival("Hester Street Fair", "AllEvents NYC"))

    def test_is_a_default_on_bucket(self):
        self.assertEqual(category_bucket("markets"), "Markets & Festivals")
        self.assertNotIn("Markets & Festivals", T.DEFAULT_UNCHECKED_BUCKETS)
        self.assertIn("markets", scrapers.CATEGORY_STYLES)

    def test_classified_at_render_time_but_a_jazz_festival_stays_music(self):
        when = _day_at(3, 11)
        dated = _dated({"Some Feed": [("Union Square Greenmarket", when, {"category": "food"}),
                                      ("Jazz Festival at Birdland", when, {"category": "music"})]})
        cats = {e["name"]: e["category"] for _, evs in dated for e in evs}
        self.assertEqual(cats["Union Square Greenmarket"], "markets")
        self.assertEqual(cats["Jazz Festival at Birdland"], "music")


class MarketsHub(unittest.TestCase):
    def test_markets_hub_uses_shared_comedy_layout(self):
        daily_rows = [("Union Square Holiday Market", _day_at(d, 11), {"category": "markets", "venue": "Union Square Park"}) for d in range(1, 5)]
        weekly_rows = [("Union Square Greenmarket", _day_at(d, 8), {"category": "food", "venue": "Union Square"}) for d in (2, 9)]
        dated = _dated({"GrowNYC": daily_rows + weekly_rows})
        html = seo.render_hub_page("markets-festivals", dated)
        self.assertIn('<body class="comedy-hub ch-markets">', html)
        self.assertIn('class="ch-sidebar"', html)
        self.assertIn('id="ch-near"', html)
        self.assertIn("Union Square Holiday Market", html)
        self.assertIn("Union Square Greenmarket", html)

    def test_is_listed_with_the_other_hubs(self):
        self.assertIn("markets-festivals", seo.HUBS)
        self.assertNotIn("christmas-markets-nyc", seo.HUBS)  # folded into markets; redirects there
        self.assertIn("holiday", seo.HUBS)
        self.assertIn("kids-family", seo.HUBS)


class KidTags(unittest.TestCase):
    def test_ages_and_activity_from_the_title(self):
        self.assertEqual(kids_hub._kid_tags({"name": "Toddler Tales (ages 1.5-3)"}), (["toddler"], "story", "📚", "Ages 1.5–3"))
        self.assertEqual(kids_hub._kid_tags({"name": "Baby Laptime (prewalkers)"})[:2], (["baby"], "story"))
        self.assertEqual(kids_hub._kid_tags({"name": "Family Night Hike and Owl Prowl"})[:2], (["family"], "nature"))
        self.assertEqual(kids_hub._kid_tags({"name": "LEGO Club Grades 3-5"})[0], ["bigkid"])

    def test_from_the_description_when_the_title_says_nothing(self):
        self.assertEqual(kids_hub._kid_tags({"name": "Saturday Fun", "description": "For ages 3-5 and caregivers."})[0], ["preschool"])


class KidsHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        when = _day_at(2, 10, 30)
        family = {"category": "family"}
        cls.html = seo.render_hub_page("kids-family", _dated({"Brooklyn Children's Museum": [
            ("Toddler Tales (ages 1.5-3)", when, dict(family, venue="Brooklyn Children's Museum", address="145 Brooklyn Ave, Brooklyn, NY 11213")),
            ("Family Night Hike and Owl Prowl", when, dict(family, venue="Prospect Park Audubon Center", address="Prospect Park, Brooklyn, NY 11215", price="Free")),
            ("Puppet Show in Hoboken", when, dict(family, venue="Hoboken Library", address="500 Park Ave, Hoboken, NJ 07030")),
        ]}))

    def test_uses_the_shared_comedy_layout_with_filters(self):
        self.assertIn('<body class="comedy-hub ch-kids">', self.html)
        self.assertIn('class="ch-sidebar"', self.html)
        self.assertIn('id="ch-near"', self.html)
        self.assertIn('class="ch-card"', self.html)

    def test_style_filters_only_for_what_exists(self):
        self.assertIn('class="ch-style-chk" value="story"', self.html)
        self.assertIn('class="ch-style-chk" value="nature"', self.html)
        self.assertIn('class="ch-boro-chk" value="brooklyn"', self.html)
        self.assertNotIn('class="ch-boro-chk" value="manhattan"', self.html)

    def test_outside_nyc_is_left_out_so_the_counts_agree(self):
        self.assertNotIn("Puppet Show in Hoboken", self.html)
        self.assertIn("<strong>2</strong> events", self.html)

    def test_meetup_badge_and_sidebar_links_on_main_page(self):
        when = _day_at(2, 19)
        html = T.render_page({"generated_at": datetime.now(timezone.utc).isoformat(), "venues": [
            {"venue": "Meetup NYC", "url": "https://www.meetup.com/", "error": None, "events": [
                {"name": "NYC Board Games Social", "date": when.astimezone(timezone.utc).isoformat(),
                 "url": "https://www.meetup.com/nyc-board-games/events/123/", "venue": "Hex & Co"},
                {"name": "Indie Concert", "date": when.astimezone(timezone.utc).isoformat(),
                 "url": "https://boweryballroom.com/show/1", "venue": "Bowery Ballroom"},
            ]},
        ]})
        self.assertIn('<span class="badge-meetup" title="Meetup group event">Meetup</span>', html)
        self.assertEqual(html.count('class="badge-meetup"'), 1)
        for href in ('href="music/"', 'href="edm/"', 'href="theater/"', 'href="comedy/"',
                     'href="markets-festivals/"', 'href="kids-family/"', 'href="run-clubs/"', 'href="outdoors/"'):
            self.assertIn(href, html)


class SummerCampsHub(unittest.TestCase):
    def test_camps_validate_and_render_hub_page(self):
        import camps
        camp_data = camps.load_camps()
        self.assertGreaterEqual(len(camp_data["camps"]), 15)
        self.assertEqual(camps.validate(camp_data), [])
        html = seo.render_hub_page("summer-camps", [])
        self.assertIn('<body class="camps-hub">', html)
        self.assertIn('class="camps-filters"', html)
        self.assertIn("NYC Parks Summer Day Camp", html)
        self.assertIn("https://www.google.com/maps/search/?api=1&amp;query=", html)
        self.assertIn("Next sign-up &amp; lottery dates", html)


class DjHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        when = _day_at(2, 23)
        cls.html = seo.render_hub_page("edm", _dated({"Nowadays": [
            ("Hard Techno All Night", when, {"category": "clubbing", "venue": "Nowadays", "address": "56-06 Cooper Ave, Queens, NY 11385"}),
            ("Reggaeton Rooftop Fridays", when, {"category": "clubbing", "venue": "Elsewhere", "address": "599 Johnson Ave, Brooklyn, NY 11237"}),
            ("Comedy Open Mic", when, {"category": "comedy", "venue": "Elsewhere", "address": "599 Johnson Ave, Brooklyn, NY 11237"}),
        ]}))

    def test_uses_the_shared_listing_layout_with_filters(self):
        self.assertIn('<body class="comedy-hub ch-edm">', self.html)  # same layout as /comedy/ and /music/
        self.assertIn('id="ch-sidebar"', self.html)
        self.assertIn('id="ch-near"', self.html)
        self.assertIn('href="../venues/nowadays/">Venue info', self.html)  # pinned clubs link their venue page
        self.assertNotIn("BOSTON", self.html.upper().replace("BOSTON_EVENTS", ""))

    def test_vibes_include_nyc_club_styles(self):
        self.assertIn('class="ch-style-chk" value="techno"', self.html)
        self.assertIn('class="ch-style-chk" value="latin"', self.html)

    def test_comedy_stays_out(self):
        self.assertNotIn("Comedy Open Mic", self.html)

    def test_area_chips_only_for_boroughs_with_events(self):
        self.assertIn('class="ch-boro-chk" value="queens"', self.html)
        self.assertNotIn('class="ch-boro-chk" value="bronx"', self.html)

    def test_what_counts(self):
        self.assertTrue(edm_hub.is_edm_event({"name": "Some Party", "category": "clubbing"}))
        self.assertTrue(edm_hub.is_edm_event({"name": "Boiler Room", "category": "music", "genre": "electronic"}))
        self.assertFalse(edm_hub.is_edm_event({"name": "Blue Note Trio", "category": "music", "genre": "jazz_blues"}))
        self.assertFalse(edm_hub.is_edm_event({"name": "Karaoke Night", "category": "clubbing"}))


class GuidePages(unittest.TestCase):
    def _weekend(self):
        today = datetime.now(EASTERN).date()
        fri = sorted(seo._weekend_dates(today))
        return fri

    def test_weekend_slots_are_shared_across_the_days(self):
        """Friday alone filled all 120 slots, so Saturday and Sunday never appeared."""
        days = self._weekend()
        events = [{"_time": datetime(d.year, d.month, d.day, 12, tzinfo=EASTERN)} for d in days for _ in range(500)]
        shown = seo._share_across_days(events, 300)
        self.assertEqual(len(shown), 300)
        counts = {}
        for e in shown:
            counts[e["_time"].date()] = counts.get(e["_time"].date(), 0) + 1
        self.assertEqual(sorted(counts.values()), [100, 100, 100])

    def test_a_quiet_day_doesnt_shrink_the_others_below_their_share(self):
        d = self._weekend()
        events = [{"_time": datetime(x.year, x.month, x.day, 12, tzinfo=EASTERN)} for x in d[:2] for _ in range(500)]
        self.assertEqual(len(seo._share_across_days(events, 300)), 300)

    def _dated_boroughs(self):
        when = _day_at(2, 19)
        return _dated({"Feed": [
            ("Brooklyn Show", when, {"category": "music", "venue": "Elsewhere", "address": "599 Johnson Ave, Brooklyn, NY 11237", "price": "Free"}),
            ("Queens Show", when, {"category": "music", "venue": "Knockdown Center", "address": "52-19 Flushing Ave, Queens, NY 11378", "price": "Free"}),
        ]})

    def test_citywide_guides_get_borough_buttons_for_what_they_list(self):
        html = seo.render_hub_page("free", self._dated_boroughs())  # music has its own layout now
        self.assertIn('class="hub-city-chip" data-city="brooklyn"', html)
        self.assertIn('class="hub-city-chip" data-city="queens"', html)
        self.assertNotIn('class="hub-city-chip" data-city="bronx"', html)
        self.assertRegex(html, r'class="card" data-city="brooklyn" data-day="')
        self.assertLess(html.rindex('class="card"'), html.index("querySelectorAll('.hub-city-chip')"), "script runs after the cards")

    def test_a_single_borough_guide_doesnt(self):
        self.assertNotIn('class="hub-city-chip"', seo.render_hub_page("brooklyn", self._dated_boroughs()))


class HomePageGaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        when = _day_at(1, 20).astimezone(timezone.utc).isoformat()
        cls.html = T.render_page({"generated_at": when, "venues": [
            {"venue": "Rockwood", "url": "https://r.example/", "error": None,
             "events": [{"name": "Folk Night", "date": when, "venue": "Rockwood", "url": "https://r.example/1", "category": "music"}]}]})

    def test_browsers_dont_pop_up_an_install_banner(self):
        self.assertIn("window.addEventListener('beforeinstallprompt'", self.html)
        self.assertIn('id="pwa-install-wrap" hidden', self.html)

    def test_borough_sections_have_pill_headers(self):
        self.assertIn('class="city-pill"', self.html)


class MergedCategory(unittest.TestCase):
    def test_a_card_takes_the_category_of_the_title_it_shows(self):
        t = _day_at(4, 20)
        base = {"_time": t, "date": t.isoformat(), "venue": "Rockwood Music Hall"}
        out = T._merge_duplicates([
            dict(base, name="Some Show", _source_venue="DoNYC Citywide", url="https://donyc.com/e/1", category="theater"),
            dict(base, name="Some Show", _source_venue="Rockwood Music Hall", url="https://rockwood.example/1", category="music"),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["category"], "music")



class RedirectedFolders(unittest.TestCase):
    def test_old_city_named_addresses_redirect_and_leftovers_are_removed(self):
        import tempfile
        import seo as _seo
        rules = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_redirects")).read()
        self.assertIn("/live-music-nyc/* /music/:splat 301", rules)
        for slug in ("music", "theater", "free", "markets-festivals", "kids-family"):
            self.assertIn(slug, _seo.HUBS)
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "live-music-nyc"))
            os.makedirs(os.path.join(d, "music"))
            self.assertEqual(_seo.remove_redirected_folders(d), ["live-music-nyc"])
            self.assertTrue(os.path.isdir(os.path.join(d, "music")))


if __name__ == "__main__":
    unittest.main()


class HubRedirectTests(unittest.TestCase):
    def test_old_dj_url_forwards_to_edm(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, {}, 0, 0, site_url="https://example.com/")
            # a real 301 in _redirects now, so no stub page is written
            self.assertFalse(os.path.exists(os.path.join(d, "dj-techno-nights-nyc")))
            rules = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_redirects")).read()
            self.assertIn("/dj-techno-nights-nyc/* /edm/:splat 301", rules)
            self.assertTrue(os.path.exists(os.path.join(d, "edm", "index.html")))
            self.assertNotIn("dj-techno-nights-nyc", open(os.path.join(d, "sitemap.xml")).read())
