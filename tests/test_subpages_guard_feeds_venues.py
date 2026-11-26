"""Thin-page guard, per-page RSS/iCal feeds, and venue pages."""
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import export_feeds  # noqa: E402
import seo  # noqa: E402
import venue_pages  # noqa: E402
from test_hubs import _dated, _day_at  # noqa: E402

SITE = "https://nycfunevents.com/"


def _sample():
    return _dated({
        "Bowery Feed": [
            ("Show A", _day_at(1, 20), {"venue": "Bowery Ballroom", "category": "music"}),
            ("Show B", _day_at(2, 20), {"venue": "Bowery Ballroom", "category": "music"}),
            ("Show C", _day_at(3, 20), {"venue": "Bowery Ballroom", "category": "music"}),
        ],
        "Mercury Feed": [("Late Set", _day_at(1, 22), {"venue": "Mercury Lounge", "category": "music"})],
        "Jersey Feed": [(f"Jersey Show {i}", _day_at(i + 1, 20), {"venue": "Starland Ballroom", "category": "music"})
                        for i in range(4)],
    })


class ThinGuard(unittest.TestCase):
    def test_rule(self):
        one = {"venue": "A"}
        self.assertTrue(seo.is_thin([]))
        self.assertTrue(seo.is_thin([one, one]))
        self.assertTrue(seo.is_thin([one, one, one]), "three listings from one venue is still thin")
        self.assertFalse(seo.is_thin([one, one, {"venue": "B"}]))
        self.assertTrue(seo.is_thin([one, {"venue": " a "}, {"venue": "A"}]), "venue names compare case/space-insensitively")

    def test_meta_robots(self):
        self.assertIn('content="noindex, follow"', seo.build_seo_meta_tags(path="x/", site_url=SITE, noindex=True))
        self.assertIn('content="index, follow', seo.build_seo_meta_tags(path="x/", site_url=SITE))

    def test_thin_hub_is_noindex_and_out_of_sitemap_and_llms(self):
        info = {}
        html = seo.render_hub_page("goth", _sample(), SITE, info_out=info)
        self.assertTrue(info["thin"])
        self.assertIn('content="noindex, follow"', html)
        sm = seo.build_sitemap(SITE, exclude={"goth"})
        self.assertNotIn("/goth/", sm)
        self.assertIn("/jazz/", sm)
        self.assertNotIn("/goth/", seo.build_llms_txt(1, 1, SITE, exclude={"goth"}))

    def test_full_hub_is_indexed(self):
        info = {}
        html = seo.render_hub_page("live-music-nyc", _sample(), SITE, info_out=info)
        self.assertFalse(info["thin"])
        self.assertNotIn("noindex", html)


class PageFeeds(unittest.TestCase):
    def test_hub_gets_its_own_feeds_and_links_them(self):
        with tempfile.TemporaryDirectory() as d:
            seo.write_seo_files(d, _sample(), 4, 3, SITE)
            rss = ET.parse(os.path.join(d, "live-music-nyc", "feed.xml")).getroot()
            titles = [i.findtext("title") for i in rss.iter("item")]
            self.assertTrue(any("Show A" in t for t in titles))
            self.assertIn("Live Music", rss.find("channel").findtext("title"))
            self.assertEqual(rss.find("channel").findtext("link"), "https://nycfunevents.com/live-music-nyc/")
            ics = open(os.path.join(d, "live-music-nyc", "events.ics"), newline="").read()
            self.assertIn("X-WR-CALNAME:Live Music", ics)
            self.assertIn("SUMMARY:Show A", ics)
            self.assertTrue(all(line.endswith("\r") or not line for line in ics.split("\n")))
            html = open(os.path.join(d, "live-music-nyc", "index.html")).read()
            self.assertIn("webcal://nycfunevents.com/live-music-nyc/events.ics", html)
            self.assertIn("calendar.google.com/calendar/render?cid=webcal%3A%2F%2Fnycfunevents.com%2Flive-music-nyc", html)
            self.assertIn('href="https://nycfunevents.com/live-music-nyc/feed.xml"', html)
            self.assertFalse(os.path.exists(os.path.join(d, "summer-camps", "events.ics")), "camps aren't dated events")

    def test_sitewide_feeds_unchanged(self):
        rss = export_feeds.build_rss([], SITE)
        self.assertIn("<title>NYC Fun Events · upcoming events</title>", rss)
        self.assertIn('href="https://nycfunevents.com/feed.xml" rel="self"', rss)
        self.assertIn("X-WR-CALNAME:NYC Fun Events events", export_feeds.build_ics([], SITE))


class VenuePages(unittest.TestCase):
    def test_index_groups_by_canonical_venue_and_skips_outside_nyc(self):
        venues = venue_pages.venue_index(_sample())
        self.assertEqual(len(venues["bowery-ballroom"]["events"]), 3)
        self.assertEqual(venues["bowery-ballroom"]["city"], "manhattan")
        self.assertIn("mercury-lounge", venues)
        self.assertNotIn("starland-ballroom", venues)

    def test_slug(self):
        self.assertEqual(venue_pages.venue_slug("Pete's Candy Store"), "petes-candy-store")
        self.assertEqual(venue_pages.venue_slug("Q.E.D. Astoria"), "q-e-d-astoria")
        self.assertEqual(venue_pages.venue_slug("Rockwood Music Hall & Bar"), "rockwood-music-hall-and-bar")

    def test_written_pages_sitemap_and_links(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "venues", "closed-venue")
            os.makedirs(stale)
            seo.write_seo_files(d, _sample(), 4, 3, SITE)
            self.assertFalse(os.path.exists(stale), "leftover venue folders are cleaned up")
            page = open(os.path.join(d, "venues", "bowery-ballroom", "index.html")).read()
            self.assertIn("<h1>Bowery Ballroom</h1>", page)
            self.assertIn("6 Delancey St", page)
            self.assertIn('"@type": "Place"', page)
            self.assertNotIn("noindex", page)
            self.assertIn("webcal://nycfunevents.com/venues/bowery-ballroom/events.ics", page)
            self.assertIn("SUMMARY:Show B", open(os.path.join(d, "venues", "bowery-ballroom", "events.ics")).read())
            thin = open(os.path.join(d, "venues", "mercury-lounge", "index.html")).read()
            self.assertIn('content="noindex, follow"', thin)
            sm = open(os.path.join(d, "sitemap.xml")).read()
            self.assertIn("https://nycfunevents.com/venues/", sm)
            self.assertIn("https://nycfunevents.com/venues/bowery-ballroom/", sm)
            self.assertNotIn("mercury-lounge", sm)
            directory = open(os.path.join(d, "venues", "index.html")).read()
            self.assertIn('href="bowery-ballroom/"', directory)
            self.assertNotIn("mercury-lounge", directory)
            hub = open(os.path.join(d, "live-music-nyc", "index.html")).read()
            self.assertIn('href="../venues/bowery-ballroom/"', hub)
            self.assertIn('href="../venues/mercury-lounge/"', hub, "thin venue pages exist, so link them")

    def test_venue_pages_are_gitignored(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".gitignore")) as f:
            self.assertIn("/venues/", f.read())


class VenueLinksEverywhere(unittest.TestCase):
    def test_main_calendar_links_venue_pages_and_keeps_maps_otherwise(self):
        import template as T
        from datetime import timezone
        when = _day_at(2, 20)
        venues = [{"venue": "Some Feed", "url": "https://x.example/", "error": None, "events": [
            {"name": "Pinned Show", "date": when.astimezone(timezone.utc).isoformat(), "url": "https://x.example/a",
             "venue": "Bowery Ballroom", "category": "music"},
            {"name": "Unpinned Show", "date": when.astimezone(timezone.utc).isoformat(), "url": "https://x.example/b",
             "venue": "Some Basement Nobody Pinned", "category": "music"}]}]
        ctx = {}
        html, deferred = T.render_page({"generated_at": "", "venues": venues}, split_deferred=True, context_out=ctx)
        html += "".join(body for _n, body in deferred)
        self.assertIn('class="venue-link" href="venues/bowery-ballroom/"', html)
        import re
        self.assertRegex(html, r'class="venue-link" href="https://www\.google\.com/maps[^"]*"[^>]*>Some Basement Nobody Pinned</a>')
        self.assertIn("bowery-ballroom", ctx["venue_index"])

    def test_styled_hubs_link_venue_pages(self):
        dated = _sample()
        venue_pages.venue_index(dated)  # what write_seo_files / render_page do first
        e = next(e for _d, evs in dated for e in evs if e["name"] == "Show A")
        self.assertEqual(venue_pages.venue_href(e), "../venues/bowery-ballroom/")
        import edm_hub, kids_hub, markets_hub, comedy_hub
        for mod in (kids_hub, edm_hub, markets_hub):
            src = open(mod.__file__).read()
            self.assertIn('href="../venues/{e["_venue_slug"]}/"', src, mod.__name__)
        self.assertIn('"vpage"', open(comedy_hub.__file__).read())


class LayoutAndScripts(unittest.TestCase):
    def test_cards_are_single_column_rows(self):
        import edm_hub, film_hub, kids_hub
        for name, css in (("hubs", seo._HUB_CSS), ("kids", kids_hub._KIDS_CSS), ("edm", edm_hub._EDM_CSS),
                          ("film", film_hub.FILM_CSS), ("venues", venue_pages._VENUE_CSS)):
            self.assertNotIn("repeat(2", css, name)
        self.assertNotIn("auto-fill, minmax(320px", film_hub.FILM_CSS)
        self.assertIn("grid-template-columns:78px minmax(0,1fr)", seo._HUB_CSS)

    def test_edm_is_plain_text_rows(self):
        import edm_hub
        self.assertEqual(edm_hub._EDM_FONTS, "")
        for font in ("Orbitron", "Syne", "Space Grotesk", "fonts.googleapis"):
            self.assertNotIn(font, open(edm_hub.__file__).read(), font)
        self.assertIn("grid-template-columns: 78px minmax(0, 1fr)", edm_hub._EDM_CSS)
        html = seo.render_hub_page("edm", _dated({"Club Feed": [
            ("Hard Techno All Night", _day_at(1, 23), {"category": "clubbing", "venue": "Nowadays", "description": "Long blurb"})]}), SITE)
        card = html[html.index('<article class="hub-card edm-card'):]
        card = card[:card.index("</article>")]
        self.assertIn('class="edm-row-when"', card)
        self.assertIn("Hard Techno All Night", card)
        self.assertNotIn("Long blurb", card)
        self.assertNotIn("edm-ticket-btn", card)

    def test_maps_use_keyless_tiles(self):
        import comedy_hub, tech_hub
        for mod in (comedy_hub, tech_hub):
            self.assertNotIn("cartocdn", open(mod.__file__).read(), mod.__name__)
            self.assertIn("tile.openstreetmap.org/{z}/{x}/{y}.png", getattr(mod, "COMEDY_JS", None) or mod.TECH_JS)

    def test_no_hub_prints_its_javascript(self):
        import re
        dated = _sample()
        for slug in seo.HUBS:
            html = seo.render_hub_page(slug, dated, SITE)
            visible = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", html)
            self.assertNotIn("(function ()", visible, slug)
            self.assertNotIn("document.getElementById", visible, slug)


if __name__ == "__main__":
    unittest.main()
