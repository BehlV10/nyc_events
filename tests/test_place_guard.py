"""An event stays at its own venue when copies of it are merged."""
import unittest
from datetime import datetime, timedelta, timezone

import nyc_geo
import scrapers as S
import template as T
import venues_geo as V

DAY = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")


def shown(*listings):
    results = [{"venue": src, "events": [dict({"date": DAY + "T23:00:00+00:00", "category": "comedy"}, **e)]} for src, e in listings]
    return [e for _, evs in T.group_by_date(results)[0] for e in evs]


def place(e):
    return (T.resolve_event_geo(e) or {}).get("address") or ""


class PlaceGuardTest(unittest.TestCase):
    def test_a_branch_keeps_its_own_address(self):
        cards = shown(
            ("SeatGeek NYC", {"name": "Yurie Collins", "venue": "New York Comedy Club", "url": "https://seatgeek.com/yurie/1",
                              "address": "241 East 24th Street, New York, NY 10010", "lat": 40.7389, "lng": -73.9809}),
            ("New York Comedy Club (all locations)", {"name": "Yurie Collins: PEOPLE DIFFERENT", "url": "https://newyorkcomedyclub.com/events/9",
                                                      "venue": "New York Comedy Club Upper West Side", "address": "236 W 78th Street, New York, NY 10024"}))
        for e in cards:
            if "Upper West" in e["venue"]:
                self.assertIn("78th", place(e))
        self.assertTrue(any("Upper West" in e["venue"] for e in cards))

    def test_a_venue_that_moved_keeps_its_new_address(self):
        cards = shown(
            ("Ticketmaster NYC", {"name": "SOSA - Ages 21+", "venue": "Pacha New York", "url": "https://www.ticketmaster.com/event/1",
                                  "address": "618 W. 46th Street, New York, NY 10036", "lat": 40.7636, "lng": -73.9967}),
            ("Resident Advisor NYC", {"name": "SOSA", "venue": "Brooklyn Pacha", "url": "https://ra.co/events/2557277",
                                      "address": "140 Stewart Ave, BROOKLYN, NY 11237, UNITED STATES"}))
        for e in cards:
            self.assertIn("140 Stewart", place(e), e)
            self.assertNotIn("46th", e.get("address") or "")

    def test_one_camp_in_two_boroughs_is_two_events(self):
        cards = shown(
            ("Speakitaly NYC", {"name": "Day Camp for Children - January 18th(Manhattan) 4-10yo", "venue": "Speakitaly NYC (New York, NY)", "url": "https://www.eventbrite.com/e/a-1",
                                "address": "49 West 28th Street, New York, NY 10001", "lat": 40.7459, "lng": -73.9891}),
            ("Speakitaly NYC", {"name": "Day Camp for Children - January 18th  (DUMBO) 4-10yo", "venue": "Speakitaly NYC Brooklyn (Brooklyn, NY)", "url": "https://www.eventbrite.com/e/b-2",
                                "address": "110 York Street, Brooklyn, NY 11201", "lat": 40.70137, "lng": -73.9869}))
        self.assertEqual({e["url"][-1]: place(e).split()[0] for e in cards}, {"1": "49", "2": "110"})

    def test_a_ticket_link_that_names_another_town(self):
        url = "https://www.ticketmaster.com/tracy-morgan-huntington-new-york-01-16-2027/event/0000656BA1A99E54"
        self.assertEqual(V.ticket_town(url), "Huntington, NY")
        self.assertEqual(V.ticket_town("https://www.ticketmaster.com/x-brooklyn-new-york-01-16-2027/event/1"), "")
        self.assertEqual(V.ticket_town("https://www.ticketmaster.com/x-new-york-new-york-01-16-2027/event/1"), "")
        for e in shown(("DoNYC Citywide", {"name": "Tracy Morgan", "venue": "The Paramount", "url": url})):
            self.assertEqual(T._event_city(e["venue"], e["_source_venue"], T.resolve_event_geo(e), e), "other")

    def test_short_names_need_the_whole_venue(self):
        self.assertIsNone(T.resolve_event_geo({"venue": "Groove Theory Fitness", "name": "Girls Gone Cardio"}))
        self.assertIn("MacDougal", place({"venue": "Groove", "name": "Live funk"}))

    def test_boroughs(self):
        for e, want in (({"venue": "Roof Terrace BK", "address": "359 Meserole St"}, "brooklyn"),
                        ({"venue": "Dunkin' (Co-op City)", "address": "Dunkin'"}, "bronx"),
                        ({"venue": "NYC Parks", "name": "Show Mill Pond Park Your Love!"}, "bronx")):
            e = dict({"name": "x", "_source_venue": "A feed"}, **e)
            self.assertEqual(T._event_city(e["venue"], e["_source_venue"], None, e), want, e)

    def test_events_in_other_cities(self):
        for venue, address in (("Miami, FL", "New York, NY"), ("Rae Loft", "Rae Loft, 97232, New York, NY"),
                               ("K11 Musea, Tsim Sha Tsui, Hong Kong, New York", "K11 Musea, Tsim Sha Tsui, Hong Kong")):
            self.assertTrue(nyc_geo.far_away_place({"name": "x", "venue": venue, "address": address}), venue)
        for venue, address in (("Bar 13", "New York, NY"), ("A gallery", "12 Main St, 10012, New York, NY"), ("New York, NY", "New York, NY")):
            self.assertIsNone(nyc_geo.far_away_place({"name": "x", "venue": venue, "address": address}), venue)

    def test_luma_events_on_another_clock(self):
        now = datetime.now(timezone.utc)
        ev = {"name": "Codex Meetup", "start_at": DAY + "T15:00:00.000Z", "url": "abc", "location_type": "offline",
              "geo_address_info": {"mode": "shown", "address": "Nairobi"}, "timezone": "Africa/Nairobi"}
        self.assertIsNone(S._luma_entry_to_event({"event": ev}, now))
        self.assertIsNotNone(S._luma_entry_to_event({"event": dict(ev, timezone="America/New_York")}, now))
        self.assertIsNotNone(S._luma_entry_to_event({"event": dict(ev, timezone="America/Los_Angeles")}, now, home_tz="America/Los_Angeles"))


if __name__ == "__main__":
    unittest.main()
