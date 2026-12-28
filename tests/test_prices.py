"""Prices: never show a ticketed event as Free, and prefer the venue's own price."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
from scrapers import EASTERN, _meetup_price, _partiful_price, admission_price, mentions_free  # noqa: E402
from template import _effective_price, _free_kind, _is_event_free, _is_event_guestlist, _merge_duplicates  # noqa: E402


class PriceTextTest(unittest.TestCase):
    def test_admission_price(self):
        cases = {
            "21+, $10 CASH ONLY cover": "$10",
            "🎟️: $10 CASH OR VENMO (RSVP NOW)": "$10",
            "Jackbox, Social Board Games & more? $5 Tickets.": "$5",
            "Tickets: $5 + fee": "$5",
            "Tickets: $17.50 / $12 senior and students / $10 youth / free for MoMI members. "
            "There is a $1.50 transaction fee per ticket for all online purchases.": "$17.50",
            "$20 + $3 service fee": "$20",
            "Tickets: $25 / $18 MoMI members": "$25",
            "Tickets: $15 advance, $20 door": "$15–$20",
            "Tickets $15, plus a $2 surcharge per ticket": "$15",
            "$20 music fee": "$20",
            "Tickets $15 adv / $20 door": "$15–$20",
            "$40 & $30 + fee": "$30–$40",
            "Admission: $12.50": "$12.50",
            "$10 to enter": "$10",
            r"\*Paid Event\* ($125 per guest) To book + learn more": "$125",
            "Ticket is $29 (value night)": "$29",
            "The cost to participate is $10, which supports our leader.": "$10",
            "🎟️$8 via ZELLE": "$8",
        }
        for text, want in cases.items():
            self.assertEqual(admission_price(text), want, text)

    def test_amounts_that_are_not_admission(self):
        for text in ("Bring $3 for bag check", "Win $100 in prizes, free to play", "We raised $5,000",
                     "$1 Oysters", "$10 Pizza Night", "Free admission",
                     "Prizes for Top 4: 1st Place — $40 Store Credit",
                     "Suggested donation of $5",
                     "There is a $1.50 transaction fee per ticket for all online purchases.",
                     "there is a $15 minimum food/drink order per person."):
            self.assertIsNone(admission_price(text), text)

    def test_mentions_free_needs_the_word(self):
        for text in ("FREE Early Movie Screening", "No Cover Karaoke", "Free Night of Comedy", "Free Thursday Nights"):
            self.assertTrue(mentions_free(text), text)
        for text in ("Alice Howe & Freebo", "Hot Slander & Dogs Run Free", "Verveine: Gluten Free Cafe",
                     "feel free to bring a friend"):
            self.assertFalse(mentions_free(text), text)


class PartifulTest(unittest.TestCase):
    def test_cover_in_description(self):
        self.assertEqual(_partiful_price({"title": "Uplifting Tinashe", "description": "21+, $10 CASH ONLY cover ★ RSVP"}), "$10")
        self.assertEqual(_partiful_price({"title": "3rd birthday", "description": "$15 cash cover, $10 for first 100 RSVPs"}), "$10–$15")

    def test_only_free_when_the_host_says_so(self):
        self.assertEqual(_partiful_price({"title": "Craft Meetup", "description": "Free, bring a project!"}), "Free")
        self.assertIsNone(_partiful_price({"title": "Craft Meetup", "isPublic": True, "description": "Bring a project!"}))
        self.assertIsNone(_partiful_price({"title": "Warehouse Party", "description": "Tickets at the link"}))
        self.assertIsNone(_partiful_price({"title": "Warehouse Party", "description": "THIS IS NOT A FREE EVENT*"}))
        self.assertEqual(_partiful_price({"title": "Party", "description": "Not free. $10 cover"}), "$10")


class TicketmasterZeroTest(unittest.TestCase):
    def test_a_zero_range_is_no_price(self):
        self.assertIsNone(scrapers._format_price_range(0 or None, 0 or None))
        self.assertEqual(scrapers._format_price_range(0 or None, 45.5), "$45.50")


class IsEventFreeTest(unittest.TestCase):
    def ev(self, name, **kw):
        e = {"name": name, "venue": kw.pop("venue", "Somewhere"), "_source_venue": kw.pop("source", "Somewhere"),
             "url": kw.pop("url", "https://example.com/event")}
        e.update(kw)
        return e

    def test_activity_words_still_suggest_free(self):
        self.assertTrue(_is_event_free(self.ev("Board Games @ Pete's Candy Store")))
        self.assertTrue(_is_event_free(self.ev("Poetry Open Mic", venue="Word Bookstore")))
        self.assertTrue(_is_event_free(self.ev("YA Book Club", source="Brooklyn Public Library")))

    def test_but_not_when_the_listing_says_otherwise(self):
        night = "Queer Board Game Night"
        self.assertFalse(_is_event_free(self.ev(night, description="Hosted by NYC Gaymers. $5 Tickets.")))
        self.assertFalse(_is_event_free(self.ev(night, _alt_sources=[{"venue": "DoNYC", "price": "$5 + fee"}])))
        self.assertFalse(_is_event_free(self.ev(night, price="$5")))
        self.assertFalse(_is_event_free(self.ev("Open Mic with Live Band", url="https://www.ticketweb.com/event/open-mic")))
        self.assertFalse(_is_event_free(self.ev("The Magic Lab: Open Mic Magic Show",
                                                url="https://www.eventbrite.com/e/the-magic-lab-tickets-1")))
        self.assertFalse(_is_event_free(self.ev("Wonder and Learn: Storytime!", venue="Brooklyn Children's Museum")))

    def test_free_in_a_name_is_not_always_admission(self):
        self.assertFalse(_is_event_free(self.ev("Iliza Shlesinger: Free Nights & Weekends",
                                                url="https://www.ticketmaster.com/iliza-shlesinger-free-nights")))
        self.assertFalse(_is_event_free(self.ev("Hot Slander & Dogs Run Free")))
        self.assertFalse(_is_event_free(self.ev("Verveine: Gluten Free Cafe & Bakery")))
        self.assertFalse(_is_event_free(self.ev("Alice Howe & Freebo")))
        self.assertTrue(_is_event_free(self.ev("Free Friday Nights", venue="Brooklyn Museum")))

    def test_explicit_free_price_still_wins(self):
        self.assertTrue(_is_event_free(self.ev("Drag Bingo", price="Free", url="https://www.ticketweb.com/x")))


class MergePriceTest(unittest.TestCase):
    def test_venue_price_beats_listing_site_free(self):
        t = (datetime.now(EASTERN) + timedelta(days=5)).replace(hour=19, minute=0, second=0, microsecond=0)
        events = [
            {"name": "Queer Board Game Night", "venue": "Rash Bar", "date": t.isoformat(),
             "url": "https://donyc.com/events/queer-board-game-night", "price": "Free",
             "category": "community", "_source_venue": "DoNYC Citywide", "_time": t},
            {"name": "Queer Board Game Night", "venue": "Rash Bar (Back Room)", "date": t.isoformat(),
             "url": "https://rashbar.example/events/queer-board-game-night", "price": "$5",
             "category": "community", "_source_venue": "Rash Bar", "_time": t},
        ]
        merged = _merge_duplicates(events)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["_source_venue"], "Rash Bar")
        self.assertEqual(merged[0]["price"], "$5")
        self.assertFalse(_is_event_free(merged[0]))


class NotFreeNamesTest(unittest.TestCase):
    def test_a_price_after_a_sport_or_a_birthday_package_ad_is_not_free(self):
        import template
        free = lambda name: template._is_event_free({"name": name, "price": "Free", "venue": "Somewhere", "url": "https://www.meetup.com/x/"})
        for name in ("8:00 AM Sunday Soccer 11v11 - $5 Brooklyn Pier 5 (NO CLEATS)", "Pickup Volleyball ($12)",
                     "The BEST Birthday Specials & Bottle Packages @ Brooklyn's BEST party"):
            self.assertFalse(free(name), name)
        for name in ("Pickup Soccer in the Park", "Basketball Shootout - $50 prize", "Small Works: $100 & Under", "$1 Wings & Karaoke Wednesdays"):
            self.assertTrue(free(name), name)


if __name__ == "__main__":
    unittest.main()


class FreeKindTest(unittest.TestCase):
    """Free vs no cover vs free-with-a-catch vs not free at all."""

    def ev(self, name, **kw):
        e = {"name": name, "venue": kw.pop("venue", "Somewhere"), "_source_venue": kw.pop("source", "Somewhere"),
             "url": kw.pop("url", "https://example.com/event")}
        e.update(kw)
        return e

    def test_plain_free(self):
        self.assertEqual(_free_kind(self.ev("Concert in the Park", price="Free")), "free")
        self.assertEqual(_free_kind(self.ev("Party", price="Free RSVP")), "free")
        self.assertEqual(_free_kind(self.ev("Comedy", price="Free",
                                            description="No cover and no drink or food minimum!")), "free")

    def test_no_cover_is_free_entry_but_labelled(self):
        e = self.ev("Monday Night Live Jazz & Swing Dancing", venue="The Back Room", price="No Cover")
        self.assertEqual(_free_kind(e), "no_cover")
        self.assertTrue(_is_event_free(e))

    def test_free_with_a_catch(self):
        for e in (
            self.ev("Open Mic", price="Free / 1-drink min"),
            self.ev("Comedy Mob Open Mic", description="FREE show (w/ one item minimum)."),
            self.ev("Techno", price="Free before 11PM"),
        ):
            self.assertEqual(_free_kind(e), "catch", e)
            self.assertTrue(_is_event_free(e), e)

    def test_free_tier_among_paid_tickets_is_not_free(self):
        for e in (
            self.ev("Friday Party", price="Free - $28.52"),
            self.ev("Club Night", price="No cover / $10"),
        ):
            self.assertEqual(_free_kind(e), "tier", e)
            self.assertFalse(_is_event_free(e), e)

    def test_not_free(self):
        for e in (
            self.ev("Gallery Talk", price="Included with admission: $17-$30; free for ages 16 and younger"),
            self.ev("Family Art Project", price="Free with admission to the grounds."),
            self.ev("Elew Trio", description="Tickets: $40 at the door. Bar open 5 PM - no cover charge for cocktails."),
        ):
            self.assertIsNone(_free_kind(e), e)

    def test_club_venue_alone_is_not_a_free_guestlist(self):
        paid = self.ev("Dubdogz", venue="Nebula", source="Nebula NYC", price="$22.05")
        self.assertFalse(_is_event_guestlist(paid))
        self.assertFalse(_is_event_free(paid))
        self.assertFalse(_is_event_guestlist(self.ev("Carlo Lio", venue="Superior Ingredients",
                                                     source="Superior Ingredients")))
        self.assertTrue(_is_event_guestlist(self.ev("Friday Nights", venue="The DL", price="Free RSVP")))

    def test_stale_free_overridden_when_description_is_paid(self):
        mixology = self.ev(
            "Botanical Mixology",
            url="https://www.meetup.com/nyc-foodies/events/317347954/",
            price="Free",
            description=r"\*Paid Event\* ($125 per guest) \*Take 10% off your 1st booking",
        )
        self.assertEqual(_effective_price(mixology), "$125")
        self.assertIsNone(_free_kind(mixology))
        self.assertFalse(_is_event_free(mixology))

        off_platform = self.ev(
            "Skip the Small Talk",
            url="https://www.meetup.com/ccccc-nyc/events/316810023/",
            price="Free",
            description="Even if you RSVP on Meetup, you will need to grab a ticket here https://example.com/tickets",
        )
        self.assertEqual(_effective_price(off_platform), "")
        self.assertIsNone(_free_kind(off_platform))
        self.assertFalse(_is_event_free(off_platform))

        min_spend = self.ev(
            "Tuesday Night Game Night",
            url="https://www.meetup.com/boardgames/events/123/",
            price="Free",
            description="To support the venue, there is a $15 minimum food/drink order per person.",
        )
        self.assertEqual(_effective_price(min_spend), "Free")
        self.assertEqual(_free_kind(min_spend), "catch")

        prize = self.ev(
            "Trivia Night",
            price="Free",
            description="Win $100 in prizes, free to play!",
        )
        self.assertEqual(_effective_price(prize), "Free")
        self.assertEqual(_free_kind(prize), "free")


class MeetupPriceTest(unittest.TestCase):
    def test_meetup_price_extracts_paid_amount_or_clears_free(self):
        self.assertEqual(
            _meetup_price("Free", "Botanical Mixology", r"\*Paid Event\* ($125 per guest) To book click leisurelyapp.co"),
            "$125",
        )
        self.assertIsNone(
            _meetup_price("Free", "Skip the Small Talk", "Even if you RSVP on Meetup, you will need to grab a ticket here"),
        )
        self.assertEqual(_meetup_price("Free", "Central Park Walk", "Meet at the fountain, all welcome!"), "Free")
        self.assertEqual(_meetup_price("$25", "Paid Workshop", "Fun class"), "$25")
