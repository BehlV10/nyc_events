"""Events pinned or labelled in the wrong place (audit of 2026-12-21): The Skint's cover show at The Gutter
(Williamsburg) was listed at "featuring green day (greener days)", Manhattan."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import nyc_geo  # noqa: E402
import scrapers  # noqa: E402
import template  # noqa: E402
import venues_geo  # noqa: E402


class SkintPlace(unittest.TestCase):
    def test_the_last_bracket_with_a_neighborhood_is_the_venue(self):
        for text, want in (
            ("our wicked lady presents a holiday cover band show, featuring green day (greener days), bad religion "
             "(american jesus), and nice brass, an nyc-based brass band. the gutter (williamsburg), $12 adv, $15 day of.",
             "The Gutter (Williamsburg)"),
            ("works by steve reich, and iannis xenakis. opera america’s national opera center (midtown west), suggested donation.",
             "Opera America’s National Opera Center (Midtown West)"),
            ("a talk. robert w. wilson mcc theater space (hell's kitchen), $20.", "Robert W. Wilson Mcc Theater Space (Hell's Kitchen)"),
            ("the film returns to ifc center (greenwich village), $17.", "Ifc Center (Greenwich Village)"),
            ("open studios, along with other exhibition spaces (chelsea), free.", "NYC (Chelsea)"),
            ("music and dance. 1886 broadway (between 62nd + 63rd streets), free.", "1886 Broadway (between 62nd + 63rd streets)"),
        ):
            self.assertEqual(scrapers._skint_place(text), want)

    def test_a_band_name_or_a_note_is_not_a_place(self):
        self.assertIsNone(scrapers._skint_place("featuring green day (greener days), film forum (season ends today), $12"))


class AddressReading(unittest.TestCase):
    def test_kings_county_is_brooklyn_even_after_a_unit(self):
        self.assertEqual(nyc_geo.extract_address("67 west street, Unit 304, Kings County, NY"), "67 west street, brooklyn")

    def test_avenue_south_is_kept(self):
        self.assertEqual(nyc_geo.extract_address("178 7th Ave S, New York, NY"), "178 7th ave s, new york")

    def test_zip_borough(self):
        self.assertEqual(nyc_geo.zip_borough("56 Bogart St, Brooklyn, NY 11206, USA"), "brooklyn")
        self.assertIsNone(nyc_geo.zip_borough("11201 Shore Rd"))
        for z, want in (("11385", "queens"), ("11561", None), ("11694", "queens"), ("11530", None)):
            self.assertEqual((nyc_geo.zip_borough(f"Town, NY {z}"), venues_geo._zip_borough(f"Town, NY {z}")), (want, want))

    def test_a_long_island_pin_is_kept(self):
        self.assertFalse(nyc_geo.pin_contradicts_address({"address": "160 W Park Ave, Long Beach, NY 11561", "lat": 40.588, "lng": -73.666}))

    def test_bare_address_as_a_venue(self):
        self.assertEqual(nyc_geo.bare_street_address("TBA - 511 W 41st St"), "511 w 41st st, any borough")
        self.assertIsNone(nyc_geo.bare_street_address("The Bush"))


def _answers(*rows):
    feats = [{"properties": {"housenumber": h, "street": s}, "geometry": {"coordinates": [lng, lat]}} for h, s, lat, lng in rows]
    resp = mock.Mock(json=lambda: {"features": feats})
    return mock.Mock(get=mock.Mock(return_value=resp))


SI, BK, INWOOD = (40.548852, -74.213571), (40.71081, -73.9363), (40.86121, -73.92003)


class Geocode(unittest.TestCase):
    def test_the_asked_borough_wins(self):
        s = _answers(("21", "MEADOW STREET", *SI), ("21", "MEADOW STREET", *BK))
        self.assertEqual(nyc_geo.geocode("21 meadow street, brooklyn", session=s)[2], "brooklyn")
        self.assertIsNone(nyc_geo.geocode("21 meadow street, brooklyn", session=_answers(("21", "MEADOW STREET", *SI))))

    def test_allevents_page_borough_does_not_lose_a_real_address(self):
        s = _answers(("420", "WEST 203 STREET", *INWOOD))
        self.assertEqual(nyc_geo.geocode("420 west 203rd street, bronx", session=s)[2], "manhattan")

    def test_any_borough_needs_a_single_answer(self):
        s = _answers(("21", "MEADOW STREET", *SI), ("21", "MEADOW STREET", *BK))
        self.assertIsNone(nyc_geo.geocode("21 meadow street, any borough", session=s))

    def test_avenue_and_avenue_south_are_different_streets(self):
        s = _answers(("178", "7 AVENUE", 40.74268, -73.997077), ("178", "7 AVENUE SOUTH", 40.736, -74.0017))
        self.assertEqual(nyc_geo.geocode("178 7th ave s, new york", session=s)[0], 40.736)

    def test_the_sides_of_a_park_are_different_streets(self):
        s = _answers(("111", "CENTRAL PARK NORTH", 40.7987, -73.9524), ("111", "CENTRAL PARK WEST", 40.7759, -73.9762))
        self.assertEqual(nyc_geo.geocode("111 central park west, new york", session=s)[0], 40.7759)
        self.assertEqual(nyc_geo.park_side("Central Pk W"), nyc_geo.park_side("CENTRAL PARK WEST"))

    def test_addresses_along_a_park_or_on_a_circle(self):
        for text in ("170 Central Park West, New York, NY", "15 Gramercy Pk S, New York", "10 Columbus Circle, New York, NY 10019",
                     "19 Union Square West, New York"):
            self.assertTrue(nyc_geo.extract_address(text), text)
        for text in ("Central Park West at 81st Street", "Columbus Circle, New York", "20 artists in Prospect Park"):
            self.assertIsNone(nyc_geo.extract_address(text), text)


class GeocodePass(unittest.TestCase):
    def _run(self, results, answers):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(nyc_geo, "geocode", side_effect=lambda a, session=None: answers.get(a)):
            scrapers._apply_geocodes(results, gap=0, cache_path=os.path.join(d, "c.json"))

    def test_resident_advisor_placeholder_and_rounded_pins(self):
        e = {"venue": "Corner Club", "address": "143 Troutman Street, Brooklyn, NY 11206", "lat": 41.0, "lng": -74.0}
        r = {"venue": "Grey Lady", "address": "77 Delancey St, New York, NY 10002", "lat": 40.72, "lng": -73.99}
        lost = {"venue": "Grey Dog", "address": "9 Nowhere St, New York, NY 10002", "lat": 40.72, "lng": -73.99}
        self._run([{"venue": "RA", "events": [e, r, lost]}],
                  {"143 troutman street, brooklyn": (40.7, -73.93, "brooklyn"), "77 delancey st, new york": (40.7188, -73.9905, "manhattan")})
        self.assertEqual((e["lat"], r["lat"], lost["lat"]), (40.7, 40.7188, 40.72))

    def test_a_library_branch_gets_its_own_address(self):
        e = {"venue": "Brooklyn Public Library - Sheepshead Bay Branch (Brooklyn, NY)", "address": "Avenue Z, Brooklyn, NY 11235"}
        other = {"venue": "Queens Public Library - Corona", "address": "Queens"}
        self._run([{"venue": "City calendar", "events": [e, other]}], {})
        self.assertEqual((e["address"], e["lat"]), ("2636 East 14th Street, Brooklyn, NY 11235", 40.58701))
        self.assertIsNone(other.get("lat"))

    def test_a_comma_after_the_house_number(self):
        e = {"venue": "Mehanata", "address": "113, Ludlow street"}
        self._run([{"venue": "Feed", "events": [e]}], {})
        self.assertEqual(e["address"], "113 Ludlow street")

    def test_an_answer_outside_the_zip_is_asked_again(self):
        e = {"venue": "Angel Orensanz Foundation", "address": "172 Norfolk Street, Manhattan// 10002, New York, NY"}
        self._run([{"venue": "AllEvents", "events": [e]}],
                  {"172 norfolk street, manhattan": (40.579101, -73.939205, "brooklyn"), "172 norfolk street, 10002": (40.7213, -73.9857, "manhattan")})
        self.assertEqual(e["lat"], 40.7213)

    def test_same_ticket_page_shares_its_place(self):
        url = "https://posh.vip/e/santas-speakeasy"
        posh = {"venue": "Barrio BX", "url": url}
        skint = {"venue": "New York City", "url": "https://www.eventbrite.com/e/wrap-it-up-tickets-2006436134490?aff=x"}
        search = {"venue": "Somewhere", "url": "https://www.google.com/search?q=a"}
        results = [{"venue": "Posh NYC", "events": [posh, search]}, {"venue": "The Skint NYC", "events": [skint]},
                   {"venue": "AllEvents", "events": [
                       {"venue": "Barrio BX", "url": url, "lat": 40.826, "lng": -73.821},
                       {"venue": "Big Reuse", "address": "1 12th St, Brooklyn, NY", "lat": 40.6715, "lng": -73.9975,
                        "url": "https://www.eventbrite.com/e/2006436134490"},
                       {"venue": "Elsewhere Hall", "url": "https://www.google.com/search?q=a", "lat": 40.7, "lng": -73.93}]}]
        self.assertEqual(scrapers._apply_same_page_pins(results), 2)
        self.assertEqual((posh["borough"], skint["venue"], skint["borough"]), ("bronx", "Big Reuse", "brooklyn"))
        self.assertNotIn("lat", search)


class Pins(unittest.TestCase):
    def _geo(self, venue, source="", **kw):
        return venues_geo.resolve_event_geo({"venue": venue, "_source_venue": source, **kw})

    def test_stone_pony_is_in_new_jersey(self):
        self.assertIsNone(self._geo("The Stone Pony"))
        self.assertEqual(template._event_city("The Stone Pony", "DoNYC Citywide", event={"name": "Emo Night Brooklyn"}), "other")

    def test_second_locations(self):
        self.assertEqual(self._geo("Flop House Comedy (East Village)")["neighborhood"], "East Village")
        self.assertEqual(self._geo("Flop House Comedy (Williamsburg)")["neighborhood"], "Williamsburg")

    def test_a_feed_of_many_places_does_not_lend_its_name(self):
        geo = self._geo("Brookville Park", "City Parks Foundation (SummerStage, Marionettes)")
        self.assertEqual(nyc_geo.borough_at(geo["lat"], geo["lng"]), "queens")

    def test_a_street_address_is_not_the_avenue(self):
        self.assertIsNone(self._geo("2465 Atlantic Ave"))

    def test_brooklyn_bridge_park_is_in_brooklyn(self):
        for v in ("Brooklyn Bridge Park", "Brooklyn Bridge Park - Pier 5 (304 Furman Street)", "Brooklyn Bridge Park - Pier 6 (Pier 6, Brooklyn, NY)"):
            geo = self._geo(v)
            self.assertEqual(nyc_geo.borough_at(geo["lat"], geo["lng"]), "brooklyn", v)

    def test_far_pin_beats_a_mistyped_zip_and_allevents_page_borough(self):
        geo = {"lat": 40.7657, "lng": -73.9836, "address": ""}
        self.assertEqual(template._event_city("Barcelona Bar", "NYC Trivia List", geo, {"address": "923 8th Ave, Manhattan, NY 11019"}), "manhattan")
        self.assertEqual(template._event_city("420 Bar", "AllEvents: Bronx (all)", {"lat": INWOOD[0], "lng": INWOOD[1], "address": ""},
                                              {"address": "420 W 203rd St, Bronx, NY"}), "manhattan")

    def test_title_town_does_not_move_a_known_address(self):
        geo = {"lat": 40.6924, "lng": -73.9298, "address": "1186 Broadway, Brooklyn, NY"}
        self.assertEqual(template._event_city("Wonderville", "", geo, {"name": "Arcade night (New Jersey Solidarity)"}), "brooklyn")

    def test_hand_kept_pins_are_in_the_borough_of_their_address(self):
        bad = []
        for key, p in list(venues_geo.VENUE_COORDINATES.items()) + list(venues_geo.VENUE_RULES):
            low = p[3].lower()
            said = next((b.replace(" ", "_") for b in ("brooklyn", "queens", "bronx", "staten island") if f", {b}, ny" in low), None)
            if said and not nyc_geo.near_borough(p[0], p[1], said, m=300):
                bad.append((key, p))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
