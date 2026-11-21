"""Tests for the 12 niche subpages and strict title/category/genre matching (ported from boston #150/#151/#152)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import seo  # noqa: E402


def _ev(name, venue="Bowery Ballroom", category="music", days=2, hour=20, **kw):
    t = (datetime.now(scrapers.EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    e = {
        "name": name,
        "venue": venue,
        "_source_venue": kw.pop("source", venue),
        "category": category,
        "_time": t,
        "date": t.astimezone(timezone.utc).isoformat(),
        "url": kw.pop("url", f"https://example.com/{abs(hash((name, venue)))}"),
    }
    e.update(kw)
    return e


def _dated(events):
    by = {}
    for e in events:
        by.setdefault(e["_time"].date(), []).append(e)
    return sorted(by.items())


class TestNicheHubs(unittest.TestCase):
    def test_every_hub_cat_query_uses_a_real_bucket_name(self):
        valid_buckets = {b for b, _ in scrapers.CATEGORY_BUCKETS}
        for slug, hub in seo.HUBS.items():
            q = (hub.get("query") or "").lstrip("#")
            if not q:
                continue
            params = parse_qs(q)
            for cat in params.get("cat", []):
                self.assertIn(cat, valid_buckets, f"Hub /{slug}/ has unknown #cat={cat!r}")

    def test_goth_strict_matching_and_exclusions(self):
        self.assertTrue(seo.matches_niche("goth", _ev("Synthicide: Coldwave Night", venue="TV Eye", category="clubbing")))
        self.assertTrue(seo.matches_niche("goth", _ev("Darkwave & EBM Showcase", venue="Brooklyn Monarch", category="music")))
        self.assertFalse(seo.matches_niche("goth", _ev("Industrial Design Woodworking Workshop", venue="MakerSpace", category="community")))
        self.assertFalse(seo.matches_niche("goth", _ev("The Cure Tribute Night (Britpop)", venue="Bowery Ballroom", category="music")))

    def test_jazz_film_books_dance_classical_metal_exclusions(self):
        # Jazz: dedicated NYC jazz club matches; Candlelight & kids excluded
        self.assertTrue(seo.matches_niche("jazz", _ev("Late Set Quartet", venue="Village Vanguard", category="music")))
        self.assertFalse(seo.matches_niche("jazz", _ev("Candlelight: Best of Jazz", venue="Church", category="music")))
        self.assertFalse(seo.matches_niche("jazz", _ev("Kids Jazz Sing-Along", venue="Library", category="family")))

        # Film: rep cinema matches; non-film venue doesn't
        self.assertTrue(seo.matches_niche("film", _ev("Mulholland Drive (35mm)", venue="IFC Center", category="film")))
        self.assertFalse(seo.matches_niche("film", _ev("Kids Movie Morning", venue="IFC Center", category="family")))

        # Dance: social dance matches; Nutcracker & random ballroom venue concert don't
        self.assertTrue(seo.matches_niche("dance", _ev("Friday Salsa & Bachata Social", venue="Solas", category="dance")))
        self.assertFalse(seo.matches_niche("dance", _ev("The Nutcracker", venue="Lincoln Center", category="dance")))
        self.assertFalse(seo.matches_niche("dance", _ev("Indie Rock Band", venue="Bowery Ballroom", category="music")))

        # Books: dedicated bookstore talk matches; trivia night at bookstore excluded
        self.assertTrue(seo.matches_niche("book", _ev("Author Talk with Ocean Vuong", venue="Strand Book Store", category="talks")))
        self.assertFalse(seo.matches_niche("book", _ev("Bookstore Trivia Night", venue="Strand Book Store", category="community")))

        # Classical: symphony matches; Broadway & jazz excluded
        self.assertTrue(seo.matches_niche("classical", _ev("New York Philharmonic: Mahler 5", venue="Lincoln Center", category="music")))
        self.assertFalse(seo.matches_niche("classical", _ev("Phantom of the Opera", venue="Majestic Theatre", category="theater")))

        # Metal: hardcore show matches; metalworking & drag excluded
        self.assertTrue(seo.matches_niche("metal", _ev("Doom Metal & Hardcore Matinee", venue="Saint Vitus", category="music")))
        self.assertFalse(seo.matches_niche("metal", _ev("Intro to Metalworking & Welding", venue="Shop", category="music")))
        self.assertFalse(seo.matches_niche("metal", _ev("Heavy Metal Drag Brunch", venue="Club", category="clubbing")))

    def test_crafts_karaoke_fitness_latin_lgbtq_and_render(self):
        events = [
            _ev("Beginner Pottery & Wheel Throwing", venue="Brooklyn Clay", category="services"),
            _ev("Live Band Karaoke Night", venue="Arlene's Grocery", category="music"),
            _ev("Central Park 5K Run Club", venue="Central Park", category="outdoors"),
            _ev("Perreo & Reggaeton Night", venue="Elsewhere", category="clubbing"),
            _ev("Queer Drag Cabaret", venue="Club Cumming", category="clubbing"),
        ]
        dated = _dated(events)
        for slug, expected in (
            ("crafts", "Beginner Pottery & Wheel Throwing"),
            ("karaoke", "Live Band Karaoke Night"),
            ("fitness", "Central Park 5K Run Club"),
            ("latin", "Perreo & Reggaeton Night"),
            ("lgbtq", "Queer Drag Cabaret"),
        ):
            got = [e["name"] for e in seo.hub_events(seo.HUBS[slug], dated)]
            self.assertEqual(got, [expected], slug)
            html = seo.render_hub_page(slug, dated, "https://nycfunevents.com")
            self.assertIn(expected, html)
        sitemap = seo.build_sitemap("https://nycfunevents.com")
        for slug in ("goth", "lgbtq", "jazz", "film", "dance", "books", "classical", "metal", "crafts", "karaoke", "fitness", "latin"):
            self.assertIn(f"https://nycfunevents.com/{slug}/", sitemap)


if __name__ == "__main__":
    unittest.main()
