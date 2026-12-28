"""Merge acceptance tests: the same event twice is one card; different events stay two.

Ported from boston_events' acceptance tests, plus the NYC cases found comparing a full rebuild.
Each uses titles, venues and sources as they appear on the site.
"""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import template as T  # noqa: E402
from template import EASTERN  # noqa: E402

_counter = [0]


def _day_at(days, hour, minute=0):
    base = datetime.now(EASTERN).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return base + timedelta(days=days)


def _ev(name, source, venue, when, url=None, category="music", **extra):
    _counter[0] += 1
    return {"name": name, "_source_venue": source, "venue": venue, "_time": when, "date": when.isoformat(),
            "url": url or f"https://x.example/{_counter[0]}", "category": category, **extra}


def _merge(events):
    return T._merge_duplicates(events, T.title_word_freq(events))


class AnotherVenuesListing(unittest.TestCase):
    """A Bay Ridge bar's party was posted as a Yorkville one: it had taken a comedy club's pin and price."""
    COMIC_STRIP = dict(venue="The Comic Strip (Comic Strip Live) (New York)", price="$28.33", lat=40.774819, lng=-73.953569,
                       address="1568 2nd Avenue, New York City, New York 10028, United States")

    def _both_orders(self, a, b):
        for pair in ((a, b), (b, a)):
            yield {c["name"]: c for c in _merge([dict(x) for x in pair])}

    def test_a_weekday_is_not_a_title(self):
        comic = dict(self.COMIC_STRIP)
        show = _ev("Thank Comedy It's Friday @ Comic Strip Live", "Dice.fm NYC", comic.pop("venue"), _day_at(4, 22), category="comedy", **comic)
        # A bar nobody has pinned, so only the names can tell the two places apart
        party = _ev("Friday Night Fever", "Posh NYC", "Molly Example's", _day_at(4, 21), category="party", price=None)
        for cards in self._both_orders(party, show):
            self.assertEqual(len(cards), 2)
            self.assertIsNone(cards["Friday Night Fever"].get("lat"))
            self.assertIsNone(cards["Friday Night Fever"].get("price"))

    def _count(self, a, b, n, **same):
        for cards in ([a, b], [b, a]):
            got = _merge([dict(_ev(name, source, venue, _day_at(4, 20)), **more) for name, source, venue, more in cards])
            self.assertEqual(len(got), n, [c["name"] for c in got])

    def test_two_places_are_two_events(self):
        west, east = dict(lat=40.7850, lng=-73.9790), dict(lat=40.7350, lng=-73.9880)
        self._count(("New Year's Eve at The Stand West", "The Stand West", "The Stand West", west),
                    ("New Year's Eve at The Stand!", "The Stand NYC", "The Stand", east), 2)
        self._count(("Foodies + New Friends: Brooklyn | After Office", "Example Feed", "Restaurant of the Week", dict(lat=40.70, lng=-73.99)),
                    ("Foodies + New Friends: Queens | 50s Edition", "Other Feed", "Restaurant of the Week", dict(lat=40.75, lng=-73.93)), 2)
        self._count(("NYC Trivia Night @ Example Tiki", "NYC Trivia League", "Example Tiki", dict(lat=40.70, lng=-73.90)),
                    ("NYC Trivia Night @ Sample Public", "NYC Trivia League", "Sample Public", dict(lat=40.75, lng=-73.92)), 2)

    def test_neighbors_on_one_block(self):
        self._count(("MJ - The Musical - New York", "SeatGeek NYC", "Neil Simon Theatre (New York, NY)",
                     dict(address="250 West 52nd Street, New York, NY 10019", lat=40.76302, lng=-73.98453, category="theater")),
                    ("The Great Gatsby - The Musical - New York", "SeatGeek NYC", "Broadway Theatre - New York",
                     dict(address="1681 Broadway, New York, NY 10019", lat=40.7633, lng=-73.98344, category="theater")), 2)

    def test_one_event_two_addresses_is_still_one_card(self):
        self._count(("Saint Example Hawks at Sample Rams", "Ticketmaster NYC", "Rose Hill Gym", dict(lat=40.8620, lng=-73.8850)),
                    ("Saint Example Hawks at Sample Rams", "SeatGeek NYC", "Sample University (Rose Hill Gym)", dict(lat=40.8590, lng=-73.8880)), 1)
        self._count(("Ada Example: A Novel w/ Bo Sample", "Example Books", "Example Books", dict(lat=40.6840, lng=-73.9920)),
                    ("In-Store: Ada Example: A Novel w/ Bo Sample", "AllEvents NYC (All)", "Example Books Montague", dict(lat=40.6940, lng=-73.9930)), 1)

    def test_date_heads(self):
        for head in ("friday", "wednesday night", "saturdays", "january 1st", "december 31"):
            self.assertTrue(T._is_generic_head(head), head)
        for head in ("1776", "friday night fever", "thursday club", "hamilton"):
            self.assertFalse(T._is_generic_head(head), head)

    def test_the_start_of_a_title_at_two_named_venues(self):
        a = _ev("Mulchfest", "Van Cortlandt Park Alliance", "Van Cortlandt Park", _day_at(3, 10), category="outdoors")
        b = _ev("Mulchfest 2027 \u2013 Day 1", "DoNYC Citywide", "McGolrick Park", _day_at(3, 10), category="outdoors")
        for cards in self._both_orders(a, b):
            self.assertEqual(len(cards), 2)

    def test_the_start_of_a_title_still_merges_when_one_side_names_no_venue(self):
        a = _ev("Zarna Garg at Beacon Theatre", "Beacon Theatre", "Beacon Theatre", _day_at(3, 19), category="comedy")
        b = _ev("Zarna Garg Tickets", "AllEvents NYC (by topic)", "New York, N.Y.", _day_at(3, 19), category="comedy")
        for cards in self._both_orders(a, b):
            self.assertEqual(len(cards), 1)

    def test_one_title_at_two_named_venues_lends_no_pin_or_price(self):
        a = _ev("Zebra Quartz Social", "Posh NYC", "Molly Example's", _day_at(3, 21), category="party", price=None)
        b = _ev("Zebra Quartz Social", "Dice.fm NYC", "Quibble Annex", _day_at(3, 21), category="party", price="$28", lat=40.7748, lng=-73.9536)
        for card in _merge([dict(a), dict(b)]):
            if card["venue"] == "Molly Example's":
                self.assertIsNone(card.get("lat"))
                self.assertIsNone(card.get("price"))

    def test_a_generic_title_at_two_named_venues(self):
        a = _ev("New Years Eve Party", "The Ditty (own calendar)", "The Ditty", _day_at(3, 21), category="party", price=None)
        b = _ev("NEW YEARS EVE PARTY", "Posh NYC", "Warehouse", _day_at(3, 21), category="party", price="$20+")
        for order in ((a, b), (b, a)):
            cards = {c["venue"]: c for c in _merge([dict(x) for x in order])}
            self.assertEqual(set(cards), {"The Ditty", "Warehouse"})
            self.assertIsNone(cards["The Ditty"].get("price"))

    def test_kitty_kiernans_is_in_bay_ridge(self):
        geo = T.resolve_event_geo({"venue": "Kitty Kiernans", "_source_venue": "Posh NYC"})
        self.assertEqual(geo["neighborhood"], "Bay Ridge")


class SameEventMerges(unittest.TestCase):
    def test_the_label_shows_the_time_the_card_is_sorted_by(self):
        """Le Poisson Rouge says 7:30; SeatGeek and Songkick say 6:30 (doors). The card sorted at
        7:30 used to read "6:30 PM" because only _time, not date, took the venue's time."""
        out = _merge([
            _ev("Daniel Lanois", "SeatGeek NYC", "Le Poisson Rouge", _day_at(3, 18, 30),
                url="https://seatgeek.com/daniel-lanois-tickets/1"),
            _ev("Daniel Lanois", "Songkick NYC Concerts", "Le Poisson Rouge", _day_at(3, 18, 30),
                url="https://www.songkick.com/concerts/1-daniel-lanois"),
            _ev("Daniel Lanois Trio In The Round", "Le Poisson Rouge", "Le Poisson Rouge", _day_at(3, 19, 30),
                url="https://kyd.to/KjMophJk"),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["_time"].strftime("%H:%M"), "19:30")
        self.assertEqual(T.format_when(out[0]), "7:30 PM")

    def test_venue_and_bookstore_listings_merge_and_the_venues_title_leads(self):
        t = _day_at(8, 19, 30)
        out = _merge([
            _ev("SOLD OUT! Ada Limon: The Hurting Kind", "Greenlight Bookstore", "Kaufmann Concert Hall", t, category="books"),
            _ev("A Conversation with Ada Limon", "Kaufmann Concert Hall", "Kaufmann Concert Hall", t, category="books"),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "A Conversation with Ada Limon")

    def test_ticketmaster_double_listing_merges(self):
        t = _day_at(2, 22)
        out = _merge([
            _ev("CamelPhat", "Ticketmaster NYC", "Brooklyn Mirage", t, url="https://www.ticketmaster.com/event/A1"),
            _ev("CamelPhat (21 and Over)", "Ticketmaster NYC", "Brooklyn Mirage", t, url="https://www.ticketmaster.com/event/B2"),
            _ev("CamelPhat  (21+)", "Brooklyn Mirage", "Brooklyn Mirage", t, url="https://link.dice.fm/X9a354cd3dfe"),
        ])
        self.assertEqual(len(out), 1)

    def test_reseller_time_doesnt_split_a_feeds_double_listing(self):
        out = _merge([
            _ev("Phoebe Robinson - Feral & Fired Up! Tour", "DoNYC Citywide", "Beacon Theatre", _day_at(9, 18, 30),
                url="https://eventschaser.com/tickets/Phoebe-Robinson/7826233/"),
            _ev("Phoebe Robinson: Feral & Fired Up!", "DoNYC Citywide", "Beacon Theatre", _day_at(9, 19, 30),
                url="https://beacontheatre.com/event/phoebe-robinson/"),
        ])
        self.assertEqual(len(out), 1)

    def test_door_ages_are_not_different_shows(self):
        t = _day_at(9, 20)
        self.assertEqual(len(_merge([
            _ev("Hunxho - Ages 18+", "Ticketmaster NYC", "Webster Hall", t),
            _ev("Hunxho (16+)", "SeatGeek NYC", "Webster Hall", t),
        ])), 1)

    def test_a_date_in_the_title_is_not_a_show_number(self):
        t = _day_at(9, 23)
        self.assertEqual(len(_merge([
            _ev("LOVE 2 LOVE - A DONNA SUMMER DISCO PARTY", "GBH Parties", "TV Eye", t, category="clubbing"),
            _ev("Love to Love: A Donna Summer Disco Party Friday, December 11th", "Partiful NYC", "TV Eye", t, category="clubbing"),
        ])), 1)

    def test_a_citywide_feed_posting_one_show_twice_merges(self):
        t = _day_at(5, 19)
        self.assertEqual(len(_merge([
            _ev("Wicked", "AllEvents: Performances", "Gershwin Theatre", t, category="theater",
                url="https://allevents.in/new-york/wicked/21000281"),
            _ev("Wicked New York Tickets", "AllEvents: Performances", "Gershwin Theatre", t, category="theater",
                url="https://allevents.in/new-york/wicked-new-york"),
        ])), 1)

    def test_numbers_in_a_name_dont_block_merging(self):
        t = _day_at(7, 20)
        self.assertEqual(len(_merge([
            _ev("Brutalismus 3000", "Knockdown Center", "Knockdown Center", t, url="https://knockdown.center/e/1"),
            _ev("Brutalismus 3000 (18+)", "SeatGeek NYC", "Knockdown Center", t, url="https://seatgeek.com/b3k"),
        ])), 1)

    def test_en_dash_and_leading_zero_numbers_still_merge(self):
        """Real Dec 2026 pairs that showed twice: PlentyofParties typed "(25-49)" where Posh had
        "(25–49)" (en dash, which folding dropped: "2549"), and Posh's "Lyra Rooftop Party 01.01.27"
        is the venue's own "Lyra Rooftop Party - 1.01" ("01" read as another number than "1")."""
        t = _day_at(5, 19)
        self.assertEqual(len(_merge([
            _ev("Christmas Eve Jewish Speed Wine Tasting & Cheese Social (25-49) @ Some Good Wine",
                "PlentyofParties (own calendar)", "Some Good Wine", t, category="food"),
            _ev("Christmas Eve Jewish Speed Wine Tasting & Cheese Social @ Some Good Wine (25\u201349)",
                "Posh NYC", "Some Good Wine", t, category="food"),
        ])), 1)
        t = _day_at(5, 22)
        self.assertEqual(len(_merge([
            _ev("Lyra Rooftop Party - 1.01", "Magic Hour Rooftop", "Magic Hour Rooftop (New York)", t, category="clubbing"),
            _ev("Lyra Rooftop Party 01.01.27", "Posh NYC", "Magic Hour Rooftop Bar & Lounge", t, category="clubbing"),
        ])), 1)


class DifferentEventsStaySeparate(unittest.TestCase):
    def test_same_title_at_two_bars_stays_separate(self):
        t = _day_at(4, 19, 30)
        out = _merge([
            _ev("NYC Trivia Night", "NYC Trivia League", "Conor's Goat", t, category="gaming", lat=40.7450, lng=-73.9900),
            _ev("NYC Trivia Night", "NYC Trivia League", "Clara's Gramercy", t, category="gaming", lat=40.7350, lng=-73.9800,
                url="https://x.example/gramercy"),
        ])
        self.assertEqual(len(out), 2)

    def test_same_title_at_one_place_still_merges(self):
        t = _day_at(4, 19, 30)
        out = _merge([
            _ev("NYC Trivia Night", "NYC Trivia League", "Conor's Goat", t, category="gaming", lat=40.7450, lng=-73.9900),
            _ev("NYC Trivia Night", "AllEvents NYC", "Conors Goat", t, category="gaming", lat=40.7451, lng=-73.9901),
        ])
        self.assertEqual(len(out), 1)

    def test_one_venues_separate_programs_stay_separate(self):
        t = _day_at(4, 10)
        out = _merge([
            _ev("Family Art Day: Prints", "Museum of Arts and Design", "Museum of Arts and Design", t, category="family",
                url="https://madmuseum.org/events/family-art-day-prints"),
            _ev("Family Art Day: Collage", "Museum of Arts and Design", "Museum of Arts and Design", t, category="family",
                url="https://madmuseum.org/events/family-art-day-collage"),
        ])
        self.assertEqual(len(out), 2)

    def test_classes_on_a_schedule_stay_separate(self):
        t = _day_at(4, 18, 30)
        out = _merge([
            _ev("Pop Fusion Classes for Beginners on Mondays", "Dance Classes NYC", "Pearl Studios NYC", t, category="dance",
                url="https://www.eventbrite.com/e/pop-fusion-classes-1"),
            _ev("Samba Classes for Beginners on Mondays", "Dance Classes NYC", "Pearl Studios NYC", t, category="dance",
                url="https://www.eventbrite.com/e/samba-classes-2"),
        ])
        self.assertEqual(len(out), 2)

    def test_numbered_rounds_and_age_groups_stay_separate(self):
        t = _day_at(8, 19)
        self.assertEqual(len(_merge([
            _ev("COMEDY CONTEST PRELIMINARY ROUND 3", "DoNYC Citywide", "City Winery", t, category="comedy"),
            _ev("NY Comedy Contest Preliminary Round 5", "City Winery NYC", "The Loft at City Winery", t, category="comedy"),
        ])), 2)
        for ages in (("Ages 27-37", "Ages 36-48"), ("(Ages 27-37)", "(Ages 36-48)"), ("Ages 27\u201337", "Ages 36-48")):
            self.assertEqual(len(_merge([
                _ev(f"Speed Dating {ages[0]}", "Meetup: Speed Dating", "Tavern 29", t, category="community"),
                _ev(f"Speed Dating {ages[1]}", "Meetup: Speed Dating", "Tavern 29", t, category="community"),
            ])), 2, ages)

    def test_programs_at_different_libraries_stay_separate(self):
        t = _day_at(8, 15)
        out = _merge([
            _ev("Crafternoon: Tornado in a Jar", "Brooklyn Public Library", "Brooklyn Public Library (Flatbush)", t, category="family"),
            _ev("Tween Crafternoon", "Queens Public Library", "Queens Public Library (Central Branch)", t, category="family"),
        ])
        self.assertEqual(len(out), 2)

    def test_brunches_at_different_bars_stay_separate(self):
        t = _day_at(4, 11, 30)
        out = _merge([
            _ev("Sunday Drag Brunch", "Rudy's Bar", "Rudy's", t, category="community"),
            _ev("Sunday Jazz Brunch", "DoNYC Citywide", "Lou's", t, category="community"),
        ])
        self.assertEqual(len(out), 2)

    def test_shows_on_one_ticket_page_with_event_ids_stay_separate(self):
        t = _day_at(10, 19)
        out = _merge([
            _ev("Truancy", "Venue A", "The Back Room", t, url="https://tickets.example.com/perf.asp?evt=1601"),
            _ev("Chick Singer Night", "Venue B", "Another Room", t, url="https://tickets.example.com/perf.asp?evt=1557"),
        ])
        self.assertEqual(len(out), 2)


class TitleHelpers(unittest.TestCase):
    def test_title_numbers(self):
        self.assertEqual(T._title_numbers("Round 3"), {"3"})
        self.assertEqual(T._title_numbers("Ages 27-37"), {"27", "37"})
        self.assertEqual(T._title_numbers("Show 2026"), frozenset())
        self.assertEqual(T._title_numbers("Ages 25\u201349"), {"25", "49"})   # en dash
        self.assertEqual(T._title_numbers("Party 01.01.27"), {"1", "27"})
        for t in ("Hunxho (16+)", "CamelPhat 21 and over", "11/06 Rooftop", "Friday, December 11th", "Doors 7:30", "Show at 8pm"):
            self.assertFalse(T._title_numbers(t), t)

    def test_titles_unrelated(self):
        self.assertTrue(T._titles_unrelated("Yoga in the Park", "Salsa Social"))
        self.assertFalse(T._titles_unrelated("Yoga in the Park", "Sunset Yoga"))
        self.assertFalse(T._titles_unrelated("half•alive", "halfalive"))
        self.assertFalse(T._titles_unrelated("Anything", None))

    def test_clean_url_keeps_event_ids_only(self):
        self.assertEqual(T._clean_event_url("https://x.com/p.asp?evt=12&utm_source=a"), "https://x.com/p.asp?evt=12")
        self.assertEqual(T._clean_event_url("https://x.com/shows/?utm_source=a"), "https://x.com/shows")


class AlsoListedOnCards(unittest.TestCase):
    def test_card_shows_an_absorbed_listings_title_when_unrelated(self):
        # Direct: the alt carries its title and the renderer labels it.
        t = _day_at(3, 20)
        out = _merge([
            _ev("A Conversation with Ada Limon", "Kaufmann Concert Hall", "Kaufmann Concert Hall", t, category="books",
                url="https://92ny.example/ada"),
            _ev("Ada Limon: The Hurting Kind", "Greenlight Bookstore", "Kaufmann Concert Hall", t, category="books",
                url="https://greenlight.example/ada"),
        ])
        self.assertEqual(out[0]["_alt_sources"][0].get("name"), "Ada Limon: The Hurting Kind")


if __name__ == "__main__":
    unittest.main()


class OneTimePerCard(unittest.TestCase):
    """A card's label, sort time, epoch, calendar date and "also" note never disagree."""

    def setUp(self):
        self.out = _merge([
            _ev("Daniel Lanois", "SeatGeek NYC", "Le Poisson Rouge", _day_at(3, 18, 30),
                url="https://seatgeek.com/daniel-lanois-tickets/1"),
            _ev("Daniel Lanois Trio In The Round", "Le Poisson Rouge", "Le Poisson Rouge", _day_at(3, 19, 30),
                url="https://kyd.to/KjMophJk"),
        ])

    def test_date_follows_the_winning_time(self):
        e = self.out[0]
        self.assertEqual(datetime.fromisoformat(e["date"]), e["_time"])
        self.assertEqual(T.format_when(e), "7:30 PM")

    def test_other_calendars_time_is_shown_not_hidden(self):
        e = self.out[0]
        self.assertEqual([t.strftime("%H:%M") for t in e["_other_times"]], ["18:30"])
        self.assertIn("also 6:30 PM", T._other_times_html(e))

    def test_label_is_the_sort_time_even_if_date_is_stale(self):
        e = dict(self.out[0], date=_day_at(3, 18, 30).isoformat())
        self.assertEqual(T.format_when(e), "7:30 PM")

    def test_rendered_cards_match_their_sort_time(self):
        import re
        html = T.render_page({"generated_at": datetime.now(EASTERN).isoformat(), "venues": [
            {"venue": "SeatGeek NYC", "url": "https://seatgeek.com/", "events": [
                {"name": "Daniel Lanois", "date": _day_at(1, 18, 30).isoformat(), "venue": "Le Poisson Rouge",
                 "url": "https://seatgeek.com/daniel-lanois-tickets/1", "category": "music"}]},
            {"venue": "Le Poisson Rouge", "url": "https://lpr.com/", "events": [
                {"name": "Daniel Lanois Trio In The Round", "date": _day_at(1, 19, 30).isoformat(),
                 "venue": "Le Poisson Rouge", "url": "https://kyd.to/KjMophJk", "category": "music"}]},
        ]})
        cards = re.findall(r'data-time-mins="(\d+)"[^>]*><div class="when">(\d+):(\d\d)(?:<i>)? ([AP]M)', html)
        self.assertTrue(cards)
        for mins, h, m, ap in cards:
            self.assertEqual(int(mins), (int(h) % 12 + (12 if ap == "PM" else 0)) * 60 + int(m))


class GenrePriorityOnMerge(unittest.TestCase):
    """Performer/ticketing genres (Ticketmaster, SeatGeek) beat DoNYC's aggregator tags during dedup."""

    def test_seatgeek_genre_overrides_donyc(self):
        t = _day_at(2, 20, 0)
        out = _merge([
            _ev("Lucy Dacus All Request Set", "DoNYC Citywide", "Webster Hall", t,
                url="https://axs.com/?c=axs&e=21269401647829563", genre="electronic"),
            _ev("Lucy Dacus", "SeatGeek NYC", "Webster Hall (New York, NY)", t,
                url="https://seatgeek.com/lucy-dacus-tickets/18658863", genre="rock_indie"),
            _ev("Lucy Dacus All Request Set with Infinity Song", "The Bowery Presents", "Webster Hall", t,
                url="https://www.axs.com/events/1612163/lucy-dacus-all-request-set-tickets"),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["genre"], "rock_indie")
        self.assertIn("axs.com", out[0]["url"])

    def test_ticketmaster_genre_overrides_seatgeek_and_donyc(self):
        t = _day_at(3, 20, 0)
        out = _merge([
            _ev("Artist Live", "DoNYC Citywide", "Webster Hall", t,
                url="https://donyc.com/events/2026/12/3/artist", genre="electronic"),
            _ev("Artist Live", "SeatGeek NYC", "Webster Hall (New York, NY)", t,
                url="https://seatgeek.com/artist-tickets/1", genre="pop"),
            _ev("Artist Live", "Ticketmaster NYC", "Webster Hall", t,
                url="https://www.ticketmaster.com/event/123", genre="folk_trad"),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["genre"], "folk_trad")
