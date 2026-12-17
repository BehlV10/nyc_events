"""Events whose own address is in another state or country don't belong in the NYC listings."""
import contextlib
import io
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import nyc_geo  # noqa: E402
import scrapers  # noqa: E402


def ev(venue, address="", name="Show"):
    return {"name": name, "venue": venue, "address": address}


# The five listings seen live on 2026-12-13 (three series)
LOS_ANGELES = ev("The Normandie Club (3612 W 6th St, Los Angeles, CA 90020, USA)",
                 "3612 W 6th St, Los Angeles, CA 90020, USA, Los Angeles, CA",
                 "Asian Background Social: Lounge Asia Los Angeles (Easy English) @6pm")
SAN_FRANCISCO = ev("Iron Horse Cocktails (25 Maiden Ln, San Francisco, CA 94108, USA)",
                   "25 Maiden Ln, San Francisco, CA 94108, USA, San Francisco, CA",
                   "Asian Background Social: Lounge Asia San Francisco (Easy English) @6pm")
BEVERLY_HILLS = ev("Arc Beverly", "9800 Wilshire Blvd, Beverly Hills, CA 90212",
                   "Stand Up NY Presents: AIRWAY - True Stories from the Emergency Room")


class FarAwayPlaceTest(unittest.TestCase):
    def test_reported_california_listings(self):
        for e in (LOS_ANGELES, SAN_FRANCISCO, BEVERLY_HILLS):
            self.assertEqual(nyc_geo.far_away_place(e), "CA", e["venue"])

    def test_other_states_and_countries(self):
        for e, place in (
                (ev("Bar Moxy (1016 Republican St, Seattle, WA 98109, USA)"), "WA"),
                (ev("Miami Ironside", "7580 NE 4th Ct, Miami, FL 33138, USA, Miami, FL"), "FL"),
                (ev("Werkin Girls (Charleston, SC)", "541 King Street, Charleston, SC 29403"), "SC"),
                (ev("The Bunker (1367 Avenida F.D. Roosevelt, San Juan)", "1367 Avenida F.D. Roosevelt, San Juan, PR"), "PR"),
                (ev("Washington", "Washington, DC, United States, Washington, DC"), "DC"),
                (ev("UAA Library", "UAA Consortium Library, LIB 307, Anchorage, Alaska"), "Alaska"),
                (ev("Boutique Bar (553 Church St, Toronto, ON M4Y 2E2, Canada)"), "ON"),
                (ev("Atmósfera Rooftop (Jorge Chávez 184, Miraflores 15074, Peru)"), "Peru"),
                (ev("London (London, UK)", "London, UK, London"), "UK")):
            self.assertEqual(nyc_geo.far_away_place(e), place, e["venue"])

    def test_city_places_named_after_somewhere_else(self):
        for e in (
                ev("Beverly Hills Manor", "1700 Jerome Avenue, Bronx, NY, 10453"),
                ev("Beverly hills", "Beverly hills, Bronx, NY"),
                ev("Beverly Hills Manor"),
                ev("Georgia Room (New York, NY)", "23 Lexington Avenue #2nd floor, New York, NY 10010"),
                ev("California Street Block Party", "California Pl N, Staten Island"),
                ev("Los Angeles Lakers at Knicks", "4 Pennsylvania Plaza, 10001, NY", "Knicks vs. Los Angeles Lakers"),
                ev("Vermont St & Linden Blvd (Linden Park)", "Brooklyn"),
                ev("Forest Hill Road and Alaska Place (LaTourette Park & Golf Course)"),
                ev("New Hope Community Church", "77 Alaska St, Staten Island, NY 10310-1203, United States, Staten Island, NY"),
                ev("Old Stone House & Washington Park"),
                ev("Washington Irving Library", "360 Irving Avenue, Brooklyn, NY 11237"),
                ev("PUBKEY", "85 WASHINGTON PL, NEW YORK, NY 10011, USA"),
                ev("Will be in Bellerose (25114 hillside avenue, Bellerose, NY)"),
                ev("Skyport Marina - Correct ID: 26961, 2430 FDR Drive, New York, 10010, New York, US"),
                ev("Union Hall", "702 Union St, Brooklyn, CA 11215"),  # mistyped state, Brooklyn ZIP
                ev("Zoom / New York City / Alabama (in-person)", "New York City, NY / Alabama, AL / Online via Zoom, United States"),
                ev(None, None), {"name": "No place", "location": {"name": "x"}}):
            self.assertIsNone(nyc_geo.far_away_place(e), e)

    def test_new_york_new_jersey_connecticut_stay(self):
        for e in (
                ev("Westin Jersey City Newport", "479 Washington Blvd, Jersey City, NJ 07310, USA, Jersey City, NJ"),
                ev("Trenton Transit Center", "72 S Clinton Ave, Trenton, NJ 08609, USA"),
                ev("Klein Memorial", "910 Fairfield Ave, Bridgeport, CT 06605"),
                ev("Bear Mountain Inn", "3020 Seven Lakes Drive, Tomkins Cove, NY 10986, USA"),
                ev("Fishers Island Theater", "Fishers Island, NY 06390")):
            self.assertIsNone(nyc_geo.far_away_place(e), e)

    def test_local_groups_outings_stay(self):
        for e in (
                ev("Montreal (Montreal, QC, Canada)", "Montreal, QC, Canada, Montreal, QC", "Trip to Montreal!"),
                ev("Haley Farm Trailhead (1033 Hopper Rd, Williamstown, MA 01267, USA)", name="Mt. Greylock 12.75 Mile Loop"),
                ev("Saco Lake (Saco Lake, Carroll, NH 03575, USA)", name="Winter Presidential Traverse: 10 Peaks day hike"),
                ev("Washington Crossing Visitor Center", "1112 River Road, Washington Crossing, PA",
                   "Battle of Trenton 250th Anniversary March"),
                ev("Colombia", "Colombia, Colombia", "Colombia New Year's Adventure"),
                ev("Mexico City", "Mexico City, Mexico", "Group trip to Mexico City")):
            self.assertIsNone(nyc_geo.far_away_place(e), e)
        # the same groups' words don't excuse a far one, and a plain night out nearby is not an outing
        self.assertEqual(nyc_geo.far_away_place(ev("Griffith Park", "Los Angeles, CA 90027", "Sunset Hike")), "CA")
        self.assertEqual(nyc_geo.far_away_place(ev("Queen & Rook", "123 South St, Philadelphia, PA 19147", "Board game night")), "PA")


class DropFarAwayEventsTest(unittest.TestCase):
    def test_drops_only_the_far_rows(self):
        here = ev("The Folly (92 W Houston St, New York, NY 10012, USA, New York, NY)", name="Lounge Asia @ New York 6pm")
        results = [{"venue": "Meetup group: loungeasiaamericas", "events": [LOS_ANGELES, here, SAN_FRANCISCO]},
                   {"venue": "Stand Up NY", "events": [BEVERLY_HILLS]}, {"venue": "Broken", "events": None}]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(scrapers.drop_far_away_events(results), 3)
        self.assertEqual(results[0]["events"], [here])
        self.assertEqual(results[1]["events"], [])

    def test_venuepilot_feed_with_a_show_on_tour(self):
        day = (datetime.now(timezone.utc) + timedelta(days=5)).date().isoformat()
        row = {"name": "AIRWAY", "date": day, "startTime": "18:00:00", "status": "x", "ticketsUrl": "https://t.example/1"}
        rows = [{**row, "venue": {"name": "Arc Beverly", "street1": "9800 Wilshire Blvd", "city": "Beverly Hills",
                                  "state": "CA", "postal": 90212}},
                {**row, "venue": {"name": "Hotel Edison", "street1": "228 W 47th St", "city": "New York",
                                  "state": "NY", "postal": 10036}}]
        resp = MagicMock()
        resp.json.return_value = {"data": {"paginatedEvents": {"collection": rows}}}
        with patch("scrapers._SESSION.post", return_value=resp):
            events = scrapers.scrape_venuepilot("https://standupny.com/", "ua", account_id=2535)
        results = [{"venue": "Stand Up NY", "events": events}]
        with contextlib.redirect_stdout(io.StringIO()):
            scrapers.drop_far_away_events(results)
        self.assertEqual([e["venue"] for e in results[0]["events"]], ["Hotel Edison"])


if __name__ == "__main__":
    unittest.main()
