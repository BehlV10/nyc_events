"""A listing with no location gets it from the event's own page (Posh, Eventbrite, a venue's site)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nyc_geo  # noqa: E402
import scrapers  # noqa: E402
import source_health  # noqa: E402
import template  # noqa: E402
import venues_geo  # noqa: E402

DAY = datetime.now(timezone.utc).replace(hour=17, minute=0, second=0, microsecond=0) + timedelta(days=3)


def posh(venue, address, lat, lng):
    data = json.dumps({"venueName": venue, "venueAddress": address, "location": {"lat": lat, "lng": lng}}, separators=(",", ":"))
    return "<script>self.__next_f.push([1," + json.dumps(data) + "])</script>"


def event_page(address, when=DAY, kind="Event"):
    return '<script type="application/ld+json">' + json.dumps({
        "@type": kind, "name": "Party", "startDate": when.isoformat(),
        "location": {"@type": "Place", "name": "Masquerade", "address": {"@type": "PostalAddress", "streetAddress": address}}}) + "</script>"


def run(event, page, source="Posh NYC"):
    results = [{"venue": source, "url": "https://posh.vip/", "events": [event]}]
    asked = []
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "places.json")
        for _ in range(2):  # the second run answers from the cache
            fresh = dict(event)
            results[0]["events"] = [fresh]
            scrapers._fill_missing_places(results, path=path, fetch=lambda u: asked.append(u) or page)
    geo = venues_geo.resolve_event_geo(dict(fresh, _source_venue=source))
    return fresh, geo, template._event_city(fresh.get("venue"), source, geo, fresh), asked


def ev(venue, url="https://posh.vip/e/some-party", **more):
    return dict({"name": "Some Party", "venue": venue, "url": url, "date": DAY.isoformat()}, **more)


class EventPlaces(unittest.TestCase):
    def test_posh_street_address(self):
        e, geo, city, asked = run(ev("Zzyx Room"), posh("Zzyx Room", "333 Troutman St Store 4, Brooklyn, NY 11237, USA", 40.7051051, -73.9245369))
        self.assertEqual(city, "brooklyn")
        self.assertAlmostEqual(geo["lat"], 40.7051, places=3)
        self.assertEqual(len(asked), 1)

    def test_posh_area_gives_borough_without_a_pin(self):
        e, geo, city, _ = run(ev("Addy drops day of event"), posh("Addy drops day of event", "Lower East Side, New York, NY, USA", 40.715033, -73.9842724))
        self.assertIsNone(geo)
        self.assertEqual((city, e["neighborhood"]), ("manhattan", "Lower East Side"))

    def test_posh_city_only_stays_unknown(self):
        e, geo, city, _ = run(ev("Secret spot"), posh("Secret spot", "New York, NY, USA", 40.7127753, -74.0059728))
        self.assertIsNone(geo)
        self.assertEqual(city, "citywide")
        e, geo, city, _ = run(ev("Secret spot"), posh("Secret spot", "Brooklyn, NY, USA", 40.6781784, -73.9441579))
        self.assertIsNone(geo)
        self.assertEqual(city, "brooklyn")

    def test_out_of_town(self):
        _, geo, city, _ = run(ev("Zzyx Lounge"), posh("Zzyx Lounge", "100 Washington St, Hoboken, NJ 07030, USA", 40.7373, -74.0308))
        self.assertIsNone(geo)
        self.assertEqual(city, "other")

    def test_schema_org_page_must_be_the_same_day(self):
        url = "https://www.eventbrite.com/e/party-tickets-2006906574589"
        page = event_page("351 Broadway, Brooklyn, NY 11211")
        self.assertEqual(scrapers.place_from_page(page, url, DAY.date())["address"][:12], "351 Broadway")
        self.assertIsNone(scrapers.place_from_page(page, url, DAY.date() + timedelta(days=9)))
        two = page + event_page("12 Main St, Queens, NY 11101")
        self.assertIsNone(scrapers.place_from_page(two, url, DAY.date()))

    def test_known_venues_and_meetup_are_not_asked(self):
        for e in (ev("Freddy's"), ev("Somewhere", url="https://www.meetup.com/a/events/1/"), ev("Zzyx (12 Main St, Brooklyn, NY)")):
            self.assertEqual(run(e, "")[3], [])

    def test_museum_site_and_secret_show_title(self):
        e, geo, _, _ = run(ev("The Skint NYC (Ongoing)", url="https://www.theshed.org/program/602-x"), "", "The Skint NYC (Ongoing)")
        self.assertEqual(e["venue"], "The Shed")
        self.assertIsNotNone(geo)
        show = {"name": "Sofar Sounds - Williamsburg"}
        self.assertEqual(template._event_city("Sofar Sounds - Secret Location", "DoNYC Citywide", None, show), "brooklyn")

    def test_suburb_and_bronx_addresses(self):
        for address, city in (("855 W Merrick Rd, Valley Stream, NY 11580, USA", "other"), ("53 Westchester Square, Bronx, NY 10461, USA", "bronx"),
                              ("149 Westchester Ave, Port Chester, NY 10573", "other"), ("607A Vanderbilt Avenue, Brooklyn, NY 11238", "brooklyn")):
            self.assertEqual(template._event_city("Some Room", "Posh NYC", None, {"name": "Party", "address": address}), city, address)
        self.assertEqual(nyc_geo.extract_address("607A Vanderbilt Avenue, Brooklyn, NY 11238"), "607 vanderbilt avenue, brooklyn")
        self.assertIsNotNone(nyc_geo.extract_address("53 Westchester Square, Bronx, NY 10461"))

    def test_suburban_towns(self):
        def city(name, address):
            return template._event_city("Some Group", "Meetup: Hiking", None, {"name": name, "address": address})
        self.assertEqual(city("Climbing", "60 Skyline Drive, Plainview, NY, Plainview, NY"), "other")
        self.assertEqual(city("Hike", "Saco Lake, Carroll, NH 03575, USA, Carroll, NH"), "other")
        self.assertEqual(city("Picnic", "The lawn, New York, NY"), "manhattan")

    def test_meetup_without_a_public_location_is_dropped(self):
        hidden = ev("Some Group", url="https://www.meetup.com/a/events/1/", venue_unknown=True)
        shown = ev("Harlem Tavern", url="https://www.meetup.com/a/events/2/", venue_unknown=False)
        results = [{"venue": "Meetup: Hiking", "events": [hidden, shown]}, {"venue": "Posh NYC", "events": [ev("Secret spot")]}]
        self.assertEqual(scrapers.drop_meetups_without_place(results), 1)
        self.assertEqual(results[0]["events"], [shown])
        self.assertEqual(len(results[1]["events"]), 1)
        only_hidden = [{"venue": "Meetup group: x", "url": "https://www.meetup.com/x/events/", "events": [dict(hidden)]}]
        scrapers.drop_meetups_without_place(only_hidden)
        row = source_health.source_status(only_hidden)[0]
        self.assertEqual((only_hidden[0]["events"], row["events"], row["status"]), ([], 1, "ok"))  # no "went blank" alert


if __name__ == "__main__":
    unittest.main()
