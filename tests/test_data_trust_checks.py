"""Checks that keep made-up or stale details off the cards: unknown start times stay unknown,
concert directories can't double-book a venue, "free with admission" isn't free, and venue
pins the feeds contradict get reported."""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import template  # noqa: E402
import venues_geo  # noqa: E402
from scrapers import EASTERN  # noqa: E402


class UnknownStartTimeTest(unittest.TestCase):
    def test_clock_detection(self):
        self.assertTrue(scrapers._has_clock("Sat 7:30pm, doors 7"))
        self.assertTrue(scrapers._has_clock("9 PM"))
        self.assertFalse(scrapers._has_clock("Saturday, November 28"))
        self.assertFalse(scrapers._has_clock(""))

    def test_ticketmaster_date_only_start_is_unknown(self):
        self.assertTrue(scrapers._tm_time_unknown({"localDate": "2026-11-28"}))
        self.assertTrue(scrapers._tm_time_unknown({"localDate": "2026-11-28", "dateTime": "x", "timeTBA": True}))
        self.assertTrue(scrapers._tm_time_unknown({"localDate": "2026-11-28", "dateTime": "x", "noSpecificTime": True}))
        self.assertFalse(scrapers._tm_time_unknown({"localDate": "2026-11-28", "dateTime": "2026-11-29T00:00:00Z"}))

    def test_market_clock_parser_is_not_shadowed(self):
        # A second _parse_clock(text, default=(20, 0)) used to replace this one, so market
        # schedules with no hours got 8 PM instead of None.
        self.assertIsNone(scrapers._parse_clock("all day"))
        self.assertEqual(scrapers._parse_clock("10am"), (10, 0))
        self.assertEqual(scrapers._show_clock("no time listed"), (20, 0))
        self.assertEqual(scrapers._show_clock("6:00pm - $10"), (18, 0))


def _card(name, url, hour=20, venue="Terminal 5", source=None, **kw):
    c = {"name": name, "url": url, "venue": venue, "_time": datetime(2026, 11, 27, hour, 0, tzinfo=EASTERN),
         "source": source or url.split("/")[2]}
    c.update(kw)
    return c


class DirectoryDoubleBookingTest(unittest.TestCase):
    def test_songkick_only_card_drops_when_the_venue_sells_another_act(self):
        sk = _card("Joé Dwèt Filé", "https://www.songkick.com/concerts/42930434-joe-dwet-file-at-terminal-5")
        tm = _card("Song Dongye", "https://www.ticketmaster.com/song-dongye-new-york/event/3B00")
        out = template._drop_contradicted_directory_cards([sk, tm])
        self.assertEqual([c["name"] for c in out], ["Song Dongye"])

    def test_directory_card_stays_when_nothing_contradicts_it(self):
        sk = _card("DragonForce", "https://www.songkick.com/concerts/1-dragonforce-at-terminal-5")
        late = _card("Late Show", "https://www.ticketmaster.com/late/event/1", hour=23)
        self.assertEqual(len(template._drop_contradicted_directory_cards([sk, late])), 2)

    def test_different_venue_sharing_a_word_does_not_count(self):
        sk = _card("Norah Jones", "https://www.songkick.com/concerts/2-norah-jones", venue="The Plaza Hotel")
        tm = _card("Rock Show", "https://www.ticketmaster.com/rock/event/2", venue="Irving Plaza")
        self.assertEqual(len(template._drop_contradicted_directory_cards([sk, tm])), 2)

    def test_meetup_at_the_venue_does_not_count(self):
        sk = _card("DragonForce", "https://www.songkick.com/concerts/3-dragonforce-at-terminal-5")
        meetup = _card("Concert buddies meetup", "https://www.meetup.com/nyc-concerts/events/3/")
        self.assertEqual(len(template._drop_contradicted_directory_cards([sk, meetup])), 2)

    def test_same_act_is_left_to_the_merge(self):
        sk = _card("Joé Dwèt Filé", "https://www.songkick.com/concerts/4-joe-dwet-file")
        tm = _card("Joé Dwèt Filé: Live in New York", "https://www.ticketmaster.com/joe/event/4")
        self.assertEqual(len(template._drop_contradicted_directory_cards([sk, tm])), 2)


class FreeWithAdmissionTest(unittest.TestCase):
    def test_parks_description_saying_with_admission(self):
        self.assertEqual(scrapers._parks_price("<p>Cost: Free with admission to the grounds.</p>"), "Free with admission")
        self.assertEqual(scrapers._parks_price("Included with general admission."), "Free with admission")
        self.assertEqual(scrapers._parks_price("Join a ranger for a walk."), "Free")

    def test_parks_partner_sites_that_charge(self):
        self.assertEqual(scrapers._parks_price("Garden walk.", "Wave Hill Wave Hill Garden Highlights Walk"),
                         "Free with admission to the grounds")
        self.assertIsNone(scrapers._parks_price("For its 14th season...", "Merchant's House Museum A Christmas Carol"))
        self.assertEqual(scrapers._parks_price("Tickets $35. Select performances only.", "Merchant's House Museum"), "$35")
        self.assertEqual(scrapers._parks_price("Bird walk.", "Van Cortlandt Park"), "Free")

    def test_free_with_admission_is_not_free(self):
        self.assertIsNone(template._free_kind({"name": "Garden Walk", "price": "Free with admission to the grounds"}))
        self.assertIsNone(template._free_kind({"name": "Tour", "price": "Free with admission"}))
        self.assertIsNone(template._free_kind({"name": "Tour", "price": "Free",
                                               "description": "Cost: free with admission to the grounds."}))
        self.assertEqual(template._free_kind({"name": "Tour", "price": "Free", "description": "Meet at the gate."}), "free")

    def test_bare_free_loses_to_another_listings_ticket_price(self):
        e = {"name": "A Christmas Carol", "price": "Free",
             "_alt_sources": [{"source": "NYC Parks", "url": "https://www.nycgovparks.org/x", "price": "$35"}]}
        self.assertIsNone(template._free_kind(e))
        e["_alt_sources"][0]["price"] = "Free"
        self.assertEqual(template._free_kind(e), "free")


class VenuePinAuditTest(unittest.TestCase):
    def _results(self, **ucb):
        listing = {"name": "Asssscat", "venue": "Terminal 5", "lat": 40.7322, "lng": -73.9861}
        listing.update(ucb)
        return [
            {"venue": "DoNYC", "events": [dict(listing)]},
            {"venue": "Meetup: Comedy Fans", "events": [dict(listing, name="Improv jam")]},
            {"venue": "Ticketmaster NYC", "events": [dict(listing, name="Late show")]},
        ]

    def test_pin_far_from_the_feeds_is_reported(self):
        rows = venues_geo.audit_venue_pins(self._results())
        self.assertEqual([r["venue"] for r in rows], ["Terminal 5"])
        self.assertEqual(rows[0]["sources"], ["DoNYC", "Meetup", "Ticketmaster"])
        self.assertEqual(rows[0]["listings"], 3)
        self.assertIn("km away", rows[0]["examples"][0]["why"])

    def test_feeds_that_agree_are_not_reported(self):
        self.assertEqual(venues_geo.audit_venue_pins(self._results(lat=40.7697, lng=-73.9928)), [])

    def test_one_feed_alone_is_not_enough(self):
        self.assertEqual(venues_geo.audit_venue_pins(self._results()[:1]), [])
        meetups = [{"venue": "Meetup: A", "events": [{"name": "x", "venue": "Terminal 5", "lat": 40.7322, "lng": -73.9861}]},
                   {"venue": "Meetup group B", "events": [{"name": "y", "venue": "Terminal 5", "lat": 40.7322, "lng": -73.9861}]}]
        self.assertEqual(venues_geo.audit_venue_pins(meetups), [])

    def test_street_address_disagreement(self):
        rows = venues_geo.audit_venue_pins(self._results(lat=None, lng=None, address="242 E 14th St, New York, NY 10003"))
        self.assertEqual(len(rows), 1)
        self.assertIn("feed address", rows[0]["examples"][0]["why"])

    def test_address_spellings_that_agree(self):
        for addr in ("610 West 56th Street, New York, NY", "610 W. 56th St, New York, NY 10019", "600 W 56th St, New York, NY"):
            self.assertEqual(venues_geo.audit_venue_pins(self._results(lat=None, lng=None, address=addr)), [], addr)
        self.assertIsNotNone(venues_geo._addr_parts("31-83 34th St, Queens, NY"))
        self.assertTrue(venues_geo._same_address(venues_geo._addr_parts("31-83 34th St, Queens"),
                                                 venues_geo._addr_parts("3183 34th street, queens")))
        self.assertTrue(venues_geo._same_address(venues_geo._addr_parts("12 St Marks Pl, New York"),
                                                 venues_geo._addr_parts("12 saint marks place, new york")))
        self.assertTrue(venues_geo._same_address(venues_geo._addr_parts("87 3rd Ave, Brooklyn"),
                                                 venues_geo._addr_parts("87 third avenue, brooklyn")))

    def test_off_map_placeholder_coordinates_are_ignored(self):
        self.assertEqual(venues_geo.audit_venue_pins(self._results(lat=41.0, lng=-74.0)), [])

    def test_scrape_pass_prints_the_rows(self):
        from io import StringIO
        from unittest.mock import patch
        with patch("sys.stdout", new=StringIO()) as out:
            rows = scrapers._report_pin_disagreements(self._results())
        self.assertEqual(len(rows), 1)
        self.assertIn("Terminal 5", out.getvalue())


if __name__ == "__main__":
    unittest.main()
