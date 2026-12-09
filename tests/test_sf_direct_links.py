"""Unit tests for SF Bay Area direct inner-link resolution and aggregator blocking."""

import unittest

import sf_direct_enrichment as sde
import sf_scrapers


class TestSFDirectLinks(unittest.TestCase):
    def test_blocked_aggregator_domains(self):
        for bad in (
            "https://sf.funcheap.com/some-event/",
            "https://www.sfstation.com/event-e123",
            "https://www.orangewalrus.com/",
            "https://dothebay.com/events/2026/12/08/show",
            "https://www.songkick.com/concerts/12345",
            "https://seatgeek.com/events/12345",
            "https://www.google.com/search?q=sf+event",
            "https://allevents.in/san-francisco/12345",
            "https://19hz.info/eventlisting_BayArea.php",
            "",
        ):
            self.assertTrue(sde.is_blocked_aggregator_url(bad), f"Expected blocked: {bad}")

        for good in (
            "https://www.theindependentsf.com/tm-event/show/",
            "https://www.eventbrite.com/e/sf-comedy-12345",
            "https://lu.ma/sf-ai-meetup",
            "https://ra.co/events/2596199",
            "https://dice.fm/event/abc123",
            "https://www.ticketmaster.com/event/12345",
            "https://wl.seetickets.us/event/marty-oreilly/713193",
            "https://www.sfmoma.org/event/opening/",
        ):
            self.assertFalse(sde.is_blocked_aggregator_url(good), f"Expected allowed: {good}")

    def test_parse_destination_jsonld_valid_and_cancelled(self):
        html_ok = '''<html><head><script type="application/ld+json">{
          "@context": "https://schema.org",
          "@type": "MusicEvent",
          "name": "SF Indie Show",
          "startDate": "2026-12-20T20:00:00-08:00",
          "eventStatus": "https://schema.org/EventScheduled",
          "location": {
            "@type": "Place",
            "name": "The Chapel",
            "address": {"streetAddress": "777 Valencia St", "addressLocality": "San Francisco", "addressRegion": "CA"},
            "geo": {"latitude": 37.7605, "longitude": -122.4214}
          },
          "offers": {"price": "25"}
        }</script></head></html>'''
        meta = sde.parse_destination_jsonld(html_ok)
        self.assertIsNotNone(meta)
        self.assertFalse(meta["cancelled"])
        self.assertEqual(meta["venue"], "The Chapel")
        self.assertEqual(meta["price"], "$25")
        self.assertAlmostEqual(meta["lat"], 37.7605)
        self.assertIn("2026-12-21T04:00:00", meta["date"])

        html_cancelled = '''<html><head><script type="application/ld+json">{
          "@type": "Event",
          "name": "Cancelled Show",
          "eventStatus": "https://schema.org/EventCancelled"
        }</script></head></html>'''
        meta_c = sde.parse_destination_jsonld(html_cancelled)
        self.assertTrue(meta_c["cancelled"])

    def test_no_resale_or_aggregator_only_sources_registered(self):
        names = [v["name"].lower() for v in sf_scrapers.SF_VENUES]
        self.assertFalse(any("seatgeek" in n for n in names))
        self.assertFalse(any("songkick" in n for n in names))
        self.assertFalse(any("sf station" in n for n in names))


if __name__ == "__main__":
    unittest.main()
