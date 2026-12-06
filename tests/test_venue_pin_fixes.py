"""Venue pins the pin audit flagged (Nov 26): second locations sharing a name, a needle matching
inside another word or venue, and addresses that had gone stale."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import venues_geo  # noqa: E402


def geo(venue, **kw):
    return venues_geo.resolve_event_geo(dict({"venue": venue}, **kw))


class NeedleMatchingTest(unittest.TestCase):
    def test_needles_match_whole_words_only(self):
        self.assertIsNone(geo("NOSTRAND VIBES"))  # not the Strand Book Store
        self.assertNotEqual((geo("The Standard Biergarten") or {}).get("venue"), "The Stand NYC")
        self.assertNotEqual((geo("Active Studios NYC") or {}).get("venue"), "OS NYC")
        self.assertEqual(geo("The Stand")["venue"], "The Stand NYC")

    def test_most_specific_needle_wins(self):
        self.assertEqual(geo("United Palace Theatre (New York, NY)")["venue"], "United Palace")
        self.assertEqual(geo("Palace Theatre - New York")["venue"], "Palace Theatre")
        self.assertEqual(geo("Nitehawk Cinema Prospect Park")["address"], "188 Prospect Park W, Brooklyn, NY")
        self.assertEqual(geo("Nitehawk Cinema-Prospect Park")["venue"], "Nitehawk Cinema Prospect Park")
        self.assertEqual(geo("Nitehawk Cinema Williamsburg")["venue"], "Nitehawk Cinema")

    def test_venue_name_beats_the_source_name(self):
        hit = geo("Connolly's Pub (Times Square)", _source_venue="This Week in Swing NYC")
        self.assertEqual(hit["venue"], "Connolly's Pub")

    def test_meetup_group_slug_is_not_a_venue(self):
        # The group's URL slug says what it's near, not where it meets (4th Ave & 9th St, Park Slope)
        slug = "Meetup group: brooklyn-bulldog-poker-club-near-barclays-center"
        self.assertIsNone(geo("Gowanus/Park Slope (4th and 9th R train stop, Brooklyn)", _source_venue=slug))
        self.assertIsNone(venues_geo._pin_of({"venue": "Gowanus/Park Slope", "_source_venue": slug}))
        self.assertEqual(geo("Barclays Center", _source_venue=slug)["venue"], "Barclays Center")
        # A Meetup feed named for its group still places the group's runs
        hit = geo("Skillman Avenue & 43rd Street (Queens)", _source_venue="Meetup: Woodside-Sunnyside Runners")
        self.assertIsNotNone(hit)

    def test_learned_pins_skip_the_meetup_group_slug(self):
        # The same games also come through the general "Meetup: Poker" feed, which used to copy the
        # group feed's Barclays pin onto them
        venue = "Gowanus/Park Slope (4th and 9th R train stop, Brooklyn)"
        res = [{"venue": "Meetup group: brooklyn-bulldog-poker-club-near-barclays-center",
                "events": [{"venue": venue, "name": f"Poker {i}"} for i in range(3)]},
               {"venue": "Meetup: Poker", "events": [{"venue": venue, "name": "Poker 0"}]}]
        scrapers._apply_learned_pins(res)
        self.assertTrue(all(e.get("lat") is None for r in res for e in r["events"]))

    def test_second_locations(self):
        self.assertEqual(geo("The Grisly Pear Midtown (New York, NY)")["address"], "243 W 54th St, New York, NY")
        self.assertEqual(geo("The Grisly Pear - Midtown (New York, NY)")["venue"], "The Grisly Pear Midtown")
        self.assertEqual(geo("The Grisly Pear")["address"], "107 MacDougal St, New York, NY")
        self.assertEqual(geo("City Vineyard")["address"], "233 West St, New York, NY")


class CorrectedAddressesTest(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(geo("Cucala Dance Company")["neighborhood"], "Long Island City")
        self.assertEqual(geo("Gabriela")["address"], "90 Wythe Ave, Brooklyn, NY")
        self.assertEqual(geo("The Tiny Cupboard")["address"], "10 Cooper St, Brooklyn, NY")
        self.assertEqual(geo("Kupferberg Center for the Arts")["address"], "65-30 Kissena Blvd, Queens, NY")

    def test_feeds_now_agree_with_these_pins(self):
        listings = [
            ("Cucala Dance Company", "47-10 32nd Place 2nd FL, Long Island City, NY, 11101", 40.7426, -73.9335),
            ("Gabriela", "90 Wythe Ave, Brooklyn, NY 11249", 40.7218, -73.9583),
            ("The Tiny Cupboard (Brooklyn, NY)", "10 Cooper Street, Brooklyn, NY 11207", 40.684, -73.911),
            ("The Grisly Pear Midtown (New York, NY)", "243 West 54th Street, New York, NY 10019", 40.7646, -73.9833),
        ]
        results = [{"venue": src, "events": [{"name": "x", "venue": v, "address": a, "lat": la, "lng": ln}
                                             for v, a, la, ln in listings]}
                   for src in ("AllEvents NYC", "Meetup: A", "Luma NYC")]
        self.assertEqual(venues_geo.audit_venue_pins(results), [])


class CityVineyardIcalTest(unittest.TestCase):
    def test_location_naming_a_known_venue_sets_the_venue(self):
        from datetime import datetime, timedelta, timezone
        start = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y%m%dT%H%M%SZ")
        ics = ("BEGIN:VCALENDAR\r\n" + "".join(
            f"BEGIN:VEVENT\r\nUID:{i}\r\nSUMMARY:Show {i}\r\nDTSTART:{start}\r\nLOCATION:{loc}\r\nEND:VEVENT\r\n"
            for i, loc in enumerate(["City Vineyard\\, 233 West Street\\, New York\\, 10013\\, US",
                                     "Main Stage\\, City Winery NYC\\, 25 11th Ave\\, New York\\, NY"]))
               + "END:VCALENDAR\r\n")

        class R:
            status_code = 200
            text = ics
            content = ics.encode()

            def raise_for_status(self):
                pass

        with patch("scrapers._SESSION.get", return_value=R()):
            events = scrapers.scrape_ical("https://example.com/events.ics", "UA")
        self.assertEqual(sorted(str(e.get("venue")) for e in events), ["City Vineyard", "None"])


if __name__ == "__main__":
    unittest.main()
