"""SF event pictures: the SF scrapers and the lead-page check keep each event's image, as NYC's do."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import comedy_hub
import sf_direct_enrichment as enrich
import sf_hubs
import sf_scrapers
from scrapers import _luma_entry_to_event


class TestSFImages(unittest.TestCase):
    def test_ticketmaster_prefers_a_wide_picture(self):
        imgs = [{"url": "https://s1.ticketm.net/small.jpg", "ratio": "16_9", "width": 205},
                {"url": "https://s1.ticketm.net/square.jpg", "ratio": "1_1", "width": 1000},
                {"url": "https://s1.ticketm.net/wide.jpg", "ratio": "16_9", "width": 1024}]
        self.assertEqual(sf_scrapers._tm_best_image(imgs), "https://s1.ticketm.net/wide.jpg")
        self.assertEqual(sf_scrapers._tm_best_image(imgs[:2]), "https://s1.ticketm.net/small.jpg")
        self.assertIsNone(sf_scrapers._tm_best_image([]))

    def test_resident_advisor_uses_the_front_flyer(self):
        imgs = [{"filename": "https://images.ra.co/back.jpg", "type": "FLYERBACK"},
                {"filename": "https://images.ra.co/front.jpg", "type": "FLYERFRONT"}]
        self.assertEqual(sf_scrapers._ra_flyer(imgs), "https://images.ra.co/front.jpg")
        self.assertEqual(sf_scrapers._ra_flyer(imgs[:1]), "https://images.ra.co/back.jpg")
        self.assertIsNone(sf_scrapers._ra_flyer(None))

    def test_luma_events_keep_their_cover(self):
        start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        entry = {"event": {"name": "AI Builders Night", "start_at": start, "url": "ai-night",
                           "cover_url": "https://images.lumacdn.com/uploads/x/cover.jpg"}}
        ev = _luma_entry_to_event(entry, datetime.now(timezone.utc))
        self.assertEqual(ev["image"], "https://images.lumacdn.com/uploads/x/cover.jpg")
        del entry["event"]["cover_url"]
        self.assertNotIn("image", _luma_entry_to_event(entry, datetime.now(timezone.utc)))

    def test_destination_page_picture_from_jsonld_or_og_image(self):
        ld = ('<script type="application/ld+json">{"@type":"MusicEvent","name":"Night","startDate":"2099-01-01T20:00:00-08:00",'
              '"image":["https://cdn.example.com/flyer.jpg"]}</script>')
        self.assertEqual(enrich.parse_destination_jsonld(ld)["image"], "https://cdn.example.com/flyer.jpg")
        og = '<meta property="og:image" content="https://cdn.example.com/share.jpg?w=1200&amp;h=630">'
        self.assertEqual(enrich.og_image(og), "https://cdn.example.com/share.jpg?w=1200&h=630")
        self.assertEqual(enrich.og_image('<meta content="https://cdn.example.com/a.png" name="twitter:image">'),
                         "https://cdn.example.com/a.png")
        self.assertIsNone(enrich.og_image('<meta property="og:image" content="https://cdn.example.com/site-logo.png">'))
        self.assertIsNone(enrich.og_image('<meta property="og:image" content="/relative.jpg">'))

    def test_verified_lead_events_adopt_the_page_picture(self):
        page = mock.Mock(status_code=200, url="https://venue.example.com/e/1",
                         text='<html><meta property="og:image" content="https://venue.example.com/poster.jpg"></html>')
        with mock.patch.object(enrich._SESSION, "get", return_value=page), \
                mock.patch.object(enrich, "_load_cache", return_value={}), mock.patch.object(enrich, "_save_cache"):
            out = enrich.resolve_lead_events([{"name": "Show", "url": "https://venue.example.com/e/1"}])
        self.assertEqual(out[0]["image"], "https://venue.example.com/poster.jpg")
        # A picture the source already gave is kept
        with mock.patch.object(enrich._SESSION, "get", return_value=page), \
                mock.patch.object(enrich, "_load_cache", return_value={}), mock.patch.object(enrich, "_save_cache"):
            out = enrich.resolve_lead_events([{"name": "Show", "url": "https://venue.example.com/e/1",
                                               "image": "https://cdn.example.com/own.jpg"}])
        self.assertEqual(out[0]["image"], "https://cdn.example.com/own.jpg")

    def test_film_posters_are_looked_up_only_in_real_builds(self):
        soon = datetime.now(sf_scrapers.PACIFIC) + timedelta(days=1)
        ev = {"name": "Vertigo", "venue": "Roxie Theater", "address": "3117 16th St, San Francisco, CA 94103",
              "category": "film", "film_only": True, "url": "https://example.com/v", "_time": soon}
        with mock.patch("film_posters.refresh") as refresh:
            sf_hubs.render_sf_hub_page("film", [ev])
            refresh.assert_not_called()
            with mock.patch.object(comedy_hub, "FETCH_FEATURED_IMAGES", True):
                sf_hubs.render_sf_hub_page("film", [ev])
            refresh.assert_called_once()


if __name__ == "__main__":
    unittest.main()
