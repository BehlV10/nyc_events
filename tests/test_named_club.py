"""DoNYC puts shows at other clubs under Old Man Hustle, which has closed: the title or ticket link names the real one."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import template as T  # noqa: E402

CLOSED = "Old Man Hustle BKLYN COMEDY Club"
TICKETS = "https://eventbrite.com/e/{}-tickets-2006076339333?&aff=donyc"


def at(name, url="https://www.google.com/search?q=x+Old+Man+Hustle", venue=CLOSED):
    return scrapers.put_at_named_club({"name": name, "url": url, "venue": venue, "borough": "brooklyn"})


class NamedClubTest(unittest.TestCase):
    def test_the_title_names_the_club(self):
        e = at("FUNNY PEOPLE | Late Night Friday Comedy at UES Comedy Club")
        self.assertEqual((e["venue"], e["borough"]), ("Upper East Side Comedy Club", "manhattan"))
        self.assertIn("206 E 67th St", e["address"])
        self.assertIn("353 Bedford Ave", at("FUNNY PEOPLE | Stand-Up Comedy at Bedford Ave Comedy Club")["address"])
        self.assertEqual(at("MIDNIGHT MADNESS at FUNNY PEOPLE | Secret-Lineup Late Night Show")["borough"], "manhattan")

    def test_the_ticket_link_names_the_club(self):
        self.assertEqual(at("Funny People", TICKETS.format("funny-people-thursday-stand-up-at-ues-comedy-club"))["borough"], "manhattan")
        self.assertIn("4004 5th Ave", at("Stand-Up Comedy Brooklyn", TICKETS.format("stand-up-comedy-brooklyn-sunset-park-comedy-club-at-lwren-thu-dec-31"))["address"])

    def test_others_stay(self):
        self.assertEqual(at("Open Mic")["venue"], CLOSED)
        self.assertEqual(at("Road show from UES Comedy Club", venue="The Bell House")["venue"], "The Bell House")

    def test_a_saved_listing_moves_and_joins_the_clubs_own(self):
        when = (datetime.now(T.EASTERN) + timedelta(days=3)).replace(hour=22, minute=0, second=0, microsecond=0).isoformat()
        own = {"name": "FUNNY PEOPLE | Late Night Saturday Comedy at UES Comedy Club", "date": when, "url": TICKETS.format("late-night"), "category": "comedy",
               "venue": "UES Comedy Club at Bedford Falls, NYC (New York, NY)", "address": "206 E 67th St, New York, NY 10065", "lat": 40.7661, "lng": -73.9624}
        guide = {"name": own["name"], "date": when, "url": "https://www.google.com/search?q=y", "venue": CLOSED, "category": "comedy", "borough": "brooklyn"}
        dated, _, _ = T.group_by_date([{"venue": "Funny People At", "events": [own]}, {"venue": "DoNYC Citywide", "events": [guide]}])
        cards = [e for _, evs in dated for e in evs]
        self.assertEqual(len(cards), 1, [c["venue"] for c in cards])
        self.assertNotIn("Hustle", cards[0]["venue"])

    def test_the_club_at_the_moxy_is_not_flop_house(self):
        # DoNYC gives the club no address, and both rooms are in Williamsburg with stand-up at 8
        when = (datetime.now(T.EASTERN) + timedelta(days=3)).replace(hour=20, minute=0, second=0, microsecond=0).isoformat()
        show = lambda name, venue, url: {"name": name, "date": when, "url": url, "venue": venue, "category": "comedy"}  # noqa: E731
        dated, _, _ = T.group_by_date([
            {"venue": "Flop House Comedy Club", "events": [show("The Prime Time Show at Flop House | Stand-Up Comedy in Williamsburg", "Flop House Comedy (Williamsburg)", "https://a.example/1")]},
            {"venue": "DoNYC Citywide", "events": [show("Funny People Live Presents: Bedford Ave Comedy Club | Williamsburg Stand-Up at Moxy Hotel",
                                                        "Bedford Ave Comedy Club at Moxy Williamsburg", "https://bedfordavecomedyclub.com/")]}])
        self.assertEqual(sum(len(evs) for _, evs in dated), 2)


if __name__ == "__main__":
    unittest.main()
