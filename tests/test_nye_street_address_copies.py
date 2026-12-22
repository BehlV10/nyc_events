"""One New Year's Eve party listed by the bar's name and again by its street address (template._fold_nye_street_address_copies)."""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402

DAY = datetime(2026, 12, 31, tzinfo=S.EASTERN)


def feed(source, name, venue, address, hour=21, spot=None, **extra):
    feed.n = getattr(feed, "n", 0) + 1
    e = dict({"name": name, "venue": venue, "address": address, "category": "clubbing", "url": f"https://tickets.example/{feed.n}",
              "_source_venue": source, "_time": DAY.replace(hour=hour)}, **extra)
    if spot:
        e.update(lat=spot[0], lng=spot[1])
    return e


def cards(*events):
    return T._fold_nye_street_address_copies(list(events), T.title_word_freq(events))


def venues(*feeds):
    return sorted(e["venue"] for e in cards(*feeds))


class SameParty(unittest.TestCase):
    def test_same_title_words_at_one_spot(self):
        spot = (40.6696, -73.99551)
        got = cards(
            feed("Posh NYC", "One Night Only: Brooklyn New Year’s Eve at ONE77", "ONE77", None, 20, spot, price="$23.99+"),
            feed("JSM Hospitality Group", "One Night Only: New Year’s Eve 2027", "177 2nd Ave (Brooklyn, NY)",
                 "177 2nd Avenue, Brooklyn, NY 11215", 20, spot))
        self.assertEqual([e["venue"] for e in got], ["ONE77"])
        self.assertTrue(any(a["event_venue"].startswith("177 2nd Ave") for a in got[0]["_alt_sources"]), got[0])

    def test_title_that_only_names_the_night(self):
        spot = (40.7026, -73.9296)
        got = venues(
            feed("Gold Sounds", "NYE show FREE!  Doolittle // Nowhere // Little Slicer", "Gold Sounds (New York)",
                 "44 Wilson Ave, Brooklyn, NY 11237, USA", 20, spot, category="music"),
            feed("Partiful NYC", "New Years Eve in Brooklyn", "44 Wilson Ave", "44 Wilson Ave, Brooklyn, NY 11237", 19, spot))
        self.assertEqual(got, ["Gold Sounds (New York)"])

    def test_corner_building_with_two_addresses(self):
        got = venues(
            feed("Boletos Express", "Perreo Parrty New Years Eve | Latin & Reggaeton Dance Parrty (18+)", "Lottus Event Center",
                 "63-01 Fresh Pond Road, Queens, NY 11385", 22, (40.71196, -73.8997)),
            feed("Posh NYC", "Perreo Parrty New Years Eve | Latin Dance Parrty Event", "91 Fleming Ave", None, 21, (40.71183, -73.89944)))
        self.assertEqual(got, ["Lottus Event Center"])


class DifferentParties(unittest.TestCase):
    SPOT = (40.7686, -73.983)

    def both_stay(self, *feeds):
        self.assertEqual(len(cards(*feeds)), len(feeds))

    def test_two_places_in_one_building(self):
        self.both_stay(
            feed("Fever NYC", "Ascent New Year's Eve 2027", "10 Columbus Cir", "10 Columbus Circle, New York, NY 10019", 21, self.SPOT),
            feed("Dizzy's Club", "Dizzy's New Year's Eve with Carlos Henriquez Nonet", "Dizzy's Club",
                 "10 Columbus Circle, New York, NY 10019", 21, self.SPOT))

    def test_plain_title_that_could_be_either_bar_in_the_building(self):
        self.both_stay(
            feed("Partiful NYC", "New Year's Eve Party", "10 Columbus Cir", "10 Columbus Circle, New York, NY 10019", 21, self.SPOT),
            feed("Dizzy's Club", "New Year's Eve with Carlos Henriquez", "Dizzy's Club", "10 Columbus Circle, New York, NY 10019", 21, self.SPOT),
            feed("Posh NYC", "Skyline Masquerade NYE", "Bar Masa", "10 Columbus Circle, New York, NY 10019", 21, self.SPOT))

    def test_next_door(self):
        self.both_stay(
            feed("Posh NYC", "NYE @ 205", "205 Chrystie St", "205 Chrystie St, New York, NY", 21, (40.72205, -73.99228)),
            feed("Dice.fm NYC", "New Year’s Eve 2027 at Outer Heaven", "Outer Heaven", "191 Chrystie Street, New York, NY 10002", 21,
                 (40.722, -73.9923)))

    def test_early_dinner_and_the_party_after_it(self):
        self.both_stay(
            feed("Partiful NYC", "New Years Eve Party", "60 East 41st Street", "60 E 41st St, New York, NY 10017", 22, (40.7516, -73.9788)),
            feed("NY Singles", "New Year's Eve Speed Dating", "Stout by Grand Central", "60 East 41st Street, New York, NY", 18,
                 (40.7516, -73.9788)))

    def test_other_nights_are_left_alone(self):
        self.both_stay(
            feed("Partiful NYC", "Golden Hour Dance Party", "13-05 43rd Ave", "13-05 43rd Ave, Queens, NY", 21, (40.751, -73.946)),
            feed("Posh NYC", "The Last Dance: Golden Hour", "Five Star Loft", "13-05 43rd Ave, Long Island City, NY", 21, (40.751, -73.946)))

    def test_street_number(self):
        n = T._street_number
        self.assertEqual(n("177 2nd Avenue, Brooklyn, NY 11215"), n("177 2nd Ave (Brooklyn, NY)"))
        self.assertEqual(n("33-02 Queens Blvd, Long Island City, NY"), n("3302 QUEENS BLVD, LONG ISLAND CITY, NY"))
        self.assertNotEqual(n("60 E 41st St"), n("60 W 41st St"))
        self.assertNotEqual(n("177 2nd Ave"), n("177 2nd St"))
        self.assertIsNone(n("230 Fifth"))


if __name__ == "__main__":
    unittest.main()
