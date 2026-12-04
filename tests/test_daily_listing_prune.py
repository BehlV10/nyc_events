"""Daily re-listed attractions, promoter repeats and non-club "parties" (Dec 4 2026 pass):
Percy Jackson at the Empire State Building deck showed up every morning, first on the EDM page."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import edm_hub  # noqa: E402
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _iso(days=1, hour=20):
    when = (datetime.now(S.EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return when.astimezone(timezone.utc).isoformat()


def _cards(venues):
    buckets = dict(T.group_by_date(venues)[0])
    return [e for evs in buckets.values() for e in evs]


class DailyAttractions(unittest.TestCase):
    def test_day_tickets_tours_popup_bars_and_drives(self):
        for name in (
            "Olympus Awaits: Percy Jackson and the Olympians at the Empire State Building Observation Deck",
            "Radio City Music Hall Tour Experience",
            "Classic Tour at Yankee Stadium",
            "MetLife Stadium VIP Tours",
            "Lincoln Center Tours",
            "Tours of Carnegie Hall",
            "Barclays Center Tours - Brooklyn Nets v. Utah Jazz",
            "Frosty's Christmas Bar - NYC Times Square",
            "La Posada Christmas Bar - NYC",
            "New York Cares Coat Drive at Time Out Market Union Square",
            "Spread Love Brooklyn: Winter Clothing Drive at Time Out Market",
            "This Giving Tuesday, Give the Gift of Queens, NYC History!",
            "Christmas Toy Drive",
            "Mariah Carey's Holiday Bar",
            "Winter Coat Drive",
        ):
            self.assertTrue(S.is_daily_attraction(name), name)

    def test_real_events_stay(self):
        for name in (
            "NYC Holiday Bar Crawl",
            "Brooklyn Sigmas Annual Holiday Party & Toy Raiser 2026",
            "Holiday Toy Drive feat. NIKADEMIS",
            "Back to the NYHC Roots: Holiday Slamboree & Winter Coat Drive",
            "St. John's University Women's Basketball vs Providence - Jr. Johnnies Kids Club / Holiday Toy Drive",
            "Research Seminar | Towards the Development of a Public Climate Observatory",
            "Horizon's Edge NYC New Years Eve Party Cruise",
            "Kim Petras De-Tour",
            "Slipknot: (sic)est Stadium Tour",
            "Real Estate Networking Event & Toy Drive",
            "Holiday Hangout & Toy Drive",
            "Rave Jesus – Rave Revival Fall Tour",
            "Brooklyn Botanic Garden Tours",
            "Jim Henson Exhibition Guided Tours",
        ):
            self.assertFalse(S.is_daily_attraction(name), name)

    def test_goes_to_opt_in_experiences_and_off_edm(self):
        cards = _cards([{"venue": "AllEvents NYC (by topic)", "url": "https://allevents.in/new-york/clubbing", "events": [{
            "name": "Olympus Awaits: Percy Jackson and the Olympians at the Empire State Building Observation Deck",
            "venue": "20 West 34th Street, New York, NY 10118", "date": _iso(hour=10), "category": "clubbing",
            "url": "https://allevents.in/new-york/olympus-awaits/200031031575241"}]}])
        self.assertEqual([c["category"] for c in cards], ["experiences"])
        self.assertIn("Ticketed Experiences", T.DEFAULT_UNCHECKED_BUCKETS)
        self.assertFalse(edm_hub.is_edm_event(cards[0]))


class EdmClubNightsOnly(unittest.TestCase):
    def _edm(self, name, venue="Somewhere Bar", genre=None):
        return edm_hub.is_edm_event({"name": name, "venue": venue, "category": "clubbing", "genre": genre})

    def test_socials_and_food_evenings_leave(self):
        for name, venue in (
            ("NYC Speed Dating Event for Singles Ages 42–58", "Flairmaison"),
            ("Mix & Mingle Meetup", "Blind Barber"),
            ("NYC Ugly Sweater Bar Crawl 2026", "Coyote Ugly New York"),
            ("Melt & Mingle: Raclette Party & Cheese Tasting", "Murray's Cheese Shop"),
            ("Art and Cocktail Evening at MoMA", "The Museum of Modern Art"),
            ("Holiday Party @ Kings Plaza", "Kings Plaza Shopping Center"),
            ("Member PJ Party", "Brooklyn Children's Museum"),
            ("Holiday Lights Midtown Social Walk", "138 West 34th Street"),
        ):
            self.assertFalse(self._edm(name, venue), name)

    def test_club_nights_stay(self):
        for name in ("Techno & House Sessions (Free Before 11PM)", "Holiday Disco & Wine Party @ Cherry",
                     "Reggaeton Rooftop Fridays", "Batu All Night"):
            self.assertTrue(self._edm(name), name)
        self.assertTrue(self._edm("Museum of Techno: all night", "Nowadays", genre="electronic"))


class PromoterRepeats(unittest.TestCase):
    def _feed(self, src, url, rows):
        return {"venue": src, "url": url, "events": [
            {"name": n, "venue": v, "date": _iso(hour=h), "category": "clubbing", "url": f"https://www.eventbrite.com/e/{i}"}
            for i, (n, v, h) in enumerate(rows)]}

    def test_one_card_per_promoter_venue_night(self):
        feed = self._feed("Frankie Banks Parties (Queens & Brooklyn)", "https://www.eventbrite.com/api/v3/organizers/8892496774/events/", [
            ("Remix Fridays at Kimoto Rooftop Brooklyn", "Kimoto Rooftop Restaurant & Garden (Brooklyn, NY)", 18),
            ("Afrobeats, Reggae, Trap, Soca & Hip Hop Friday Nights @ Kimoto Rooftop", "Kimoto Rooftop Restaurant & Garden (Brooklyn, NY)", 22),
            ("#bestbirthdayspecials every Friday at Kimoto Rooftop", "Kimoto Rooftop Restaurant & Garden (Brooklyn, NY)", 23),
            ("Remix Fridays at Out of ordinary", "OUT OF ORDINARY (New York, NY)", 22),
        ])
        venues = sorted(c["venue"] for c in _cards([feed]))
        self.assertEqual(venues, ["Kimoto Rooftop Restaurant & Garden (Brooklyn, NY)", "OUT OF ORDINARY (New York, NY)"])

    def test_venue_own_organizer_keeps_its_rooms(self):
        feed = self._feed("The Delancey", "https://www.eventbrite.com/api/v3/organizers/50474141953/events/", [
            ("Fridays @ The Delancey", "The Delancey", 21),
            ("Reggaeton Fridays @ The Delancey", "The Delancey", 23),
        ])
        self.assertEqual(len(_cards([feed])), 2)

    def test_aggregators_untouched(self):
        feed = {"venue": "Resident Advisor NYC", "url": "https://ra.co/events/us/newyork", "events": [
            {"name": "Common Unity with DJ SWISHA", "venue": "Bossa Nova Civic Club", "date": _iso(hour=22), "category": "clubbing", "url": "https://ra.co/events/1"},
            {"name": "Sauci & Friends: LATIN EDM RAVE", "venue": "Bossa Nova Civic Club", "date": _iso(hour=19), "category": "clubbing", "url": "https://ra.co/events/2"},
        ]}
        self.assertEqual(len(_cards([feed])), 2)


class OutOfArea(unittest.TestCase):
    def test_title_names_a_town_outside(self):
        for name in ("Plus Ultra! A My Hero Academia Pottery Party! [Westfield, NJ] - 12/4",
                     "ONC'S Christmas/Holiday Party 2026 at Stagehouse Tavern, Mountainside, NJ",
                     "Long Island Speed Dating - Men 53-65, Women 50-63"):
            self.assertEqual(T._event_city("Some Meetup Group", "Meetup", event={"name": name}), "other", name)

    def test_long_island_city_and_liu_stay(self):
        self.assertNotEqual(T._event_city("Brooklyn Bridge Park", "", event={"name": "Long Island University Men's Basketball vs Princeton"}), "other")
        self.assertNotEqual(T._event_city("Dutch Kills Bar", "", event={"name": "Long Island City Bar Crawl"}), "other")

    def test_airport_travel_packages_drop(self):
        feed = {"venue": "Meetup group: 40sand50", "url": "https://www.meetup.com/40sand50/", "events": [
            {"name": "Vietnam & Cambodia with Angkor Wat ~ Ancient Kingdoms", "venue": "John F. Kennedy International Airport",
             "date": _iso(hour=19), "category": "community", "url": "https://www.meetup.com/40sand50/events/1/"}]}
        self.assertEqual(_cards([feed]), [])


if __name__ == "__main__":
    unittest.main()
