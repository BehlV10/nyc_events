import copy
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nyc_geo  # noqa: E402
import template as T  # noqa: E402


def ev(name, venue, source, time="18:00", cat="community", **kw):
    when = datetime.fromisoformat(f"2027-01-08T{time}").replace(tzinfo=T.EASTERN)
    slug = "".join(c for c in f"{name}{source}".lower() if c.isalnum())
    return {"name": name, "venue": venue, "_source_venue": source, "category": cat, "_time": when, "date": when.isoformat(),
            "url": f"https://example.com/{slug}", **kw}


def cards(*events):
    events = copy.deepcopy(list(events))
    return [c["name"] for c in T._merge_duplicates(events, T.title_word_freq(events))]


class TwoEvents(unittest.TestCase):
    def assertSeparate(self, *events):
        self.assertEqual(len(cards(*events)), len(events), cards(*events))

    def assertOne(self, *events):
        self.assertEqual(len(cards(*events)), 1, cards(*events))

    def test_parts_of_one_series(self):
        park = dict(address="Conference House Park, Staten Island, NY", cat="art", time="11:00")
        self.assertSeparate(ev("Ongoing Museum Exhibit: Legacy of Sculptor George Brewster", "H.H. Biddle House", "NYC Parks Hikes, Rangers & Outdoor Programs", **park),
                            ev("Ongoing Museum Exhibit: New York's Brick & Terra Cotta Industries", "H.H. Biddle House", "NYC Parks Hikes, Rangers & Outdoor Programs", **park))
        self.assertSeparate(ev("Hands-On: Pizza Napoletana with Rossopomodoro", "Eataly NYC Downtown", "AllEvents NYC (by topic)"),
                            ev("Hands-On:  Tagliatelle al Burro e Tartufo", "Eataly NYC Downtown", "AllEvents NYC (by topic)"),
                            ev("Eataly Pane: Hands-On Baking Class", "Eataly NYC Downtown", "AllEvents NYC (by topic)"))

    def test_opposite_teams_and_boats(self):
        self.assertSeparate(ev("New York University Men's Swimming & Diving vs Gettysburg", "NYU (Palladium)", "NYU Violets Home Games", cat="sports"),
                            ev("New York University Women's Swimming & Diving vs Gettysburg", "NYU (Palladium)", "NYU Violets Home Games", cat="sports"))
        self.assertSeparate(ev("BallDrop.com Presents Cornucopia Majesty New Year's Eve Party Cruise", "Pier 81", "BallDrop.com", cat="cruises"),
                            ev("BallDrop.com Presents Cornucopia Princess Yacht New Year's Eve", "Pier 81", "BallDrop.com", cat="cruises"))

    def test_two_boats_at_one_pier(self):
        nye = dict(cat="cruises", time="20:00", lat=40.7647, lng=-74.0014)
        self.assertSeparate(ev("NewYears.com Presents Sundancer Yacht New Years Eve Party Cruise", "Pier 81", "AllEvents NYC (All)", **nye),
                            ev("BallDrop.com Presents Cornucopia Majesty NYC New Year's Eve Party Cruise", "Pier 81", "BallDrop.com", **nye),
                            ev("NewYears.com Presents Harmony Yacht NYC New Years Eve Party Cruise", "The Harmony", "AllEvents NYC (All)", **nye))
        self.assertOne(ev("NewYears.com Presents Horizon's Edge Yacht NYE Party Cruise", "Horizon's Edge Yacht", "a", **nye),
                       ev("Horizon's Edge NYC New Years Eve Party Cruise", "The Horizons Edge", "b", **nye))

    def test_two_rooms_of_one_club(self):
        self.assertTrue(T._two_events(ev("The Stand Presents: Shane Torres & More", "The Stand NYC", "a", cat="comedy"),
                                      ev("The Stand West Presents: Maddy Smith & More", "The Stand West", "b", cat="comedy")))

    def test_in_the_city_and_out_of_it(self):
        self.assertSeparate(ev("MON Meditation Class", "Kadampa Center", "Meetup: Meditation", lat=40.7419, lng=-73.9967),
                            ev("Bayonne Silent Meditation Community", "Bayonne, NJ 07002", "Meetup: Meditation", address="Bayonne, NJ 07002"))

    def test_a_city_zip_beats_long_island(self):
        nye = dict(cat="clubbing", time="22:00")
        self.assertFalse(T._two_events(ev("Cabros Chicos - New Years Eve 2026 - #1 Multi-Level NYE Party NYC | 18+", "38-77 11th St (Queens, NY)", "a",
                                          address="38-77 11th Street, Queens, NY 11101", lat=40.7566137, lng=-73.9430375, **nye),
                                       ev("Cabros Chicos - New Years Eve 2026", "TBA - 38-77 11th St Long Island, NY 11101", "Resident Advisor NYC", **nye)))
        self.assertTrue(T._two_events(ev("Yoga", "Studio", "a", lat=40.7566137, lng=-73.9430375), ev("Yoga Flow", "1 Main St, Great Neck, NY 11021", "b")))

    def test_a_guide_naming_the_wrong_club(self):
        # DoNYC lists the Upper East Side show at a Brooklyn club, with the show's own ticket link
        page = "https://www.eventbrite.com/e/funny-people-saturday-stand-up-at-ues-comedy-club-tickets-2006076718467"
        club = dict(cat="comedy", time="20:00", address="206 E 67th St, New York, NY 10065")
        ues = (ev("Funny People Live Presents: Stand-Up Comedy NYC | Top Comedians on the Upper East Side", "Upper East Side Comedy Club",
                  "Upper East Side Comedy Club (own calendar)", **club),
               ev("Funny People Live Presents: Caroline Hanes, Soo Ra & More at Upper East Side Comedy Club",
                  "Upper East Side Comedy Club at Bedford Falls NYC", "DoNYC Citywide", **club),
               {**ev("FUNNY PEOPLE | Saturday Stand-Up at UES Comedy Club", "UES Comedy Club at Bedford Falls, NYC (New York, NY)", "Funny People At", **club), "url": page})
        wrong = {**ev("Funny People", "Old Man Hustle BKLYN COMEDY Club", "DoNYC Citywide", "20:00", "comedy"), "url": page + "?aff=donyc"}
        self.assertNotIn("Funny People", cards(*ues, wrong))
        self.assertIn("Funny People", cards(wrong))

    def test_one_event_still_merges(self):
        self.assertOne(ev("Machine Thirst: FUMI", "SILO Brooklyn", "Dice.fm NYC", "22:00", "clubbing"),
                       ev("Machine Thirst: OKULT", "SILO Brooklyn", "Resident Advisor NYC", "22:00", "clubbing"))
        self.assertOne(ev("New Year's Eve 2027 at Egypt Astoria - December 31", "Egypt Astoria", "Egypt Astoria", "21:00", "party"),
                       ev("New Year's Eve 2027 at Egypt Astoria - Dec 31 | NYC Events Guide", "Egypt Astoria", "NYC Events Guide", "21:00", "party"))
        kiss = dict(cat="clubbing", time="20:00", address="13035 91st Avenue, Queens, NY")   # a house number, not a ZIP
        self.assertFalse(T._two_events(ev("Big Room Saturdays at Kiss Lounge", "Kiss Lounge", "a", lat=40.69872, lng=-73.8194, **kiss),
                                       ev("BIG ROOM SATURDAYS (REGGAE AND SOCA)", "Kiss Lounge", "b", lat=40.69872, lng=-73.8194, **{**kiss, "address": None})))

    def test_a_neighborhood_after_the_dash_is_no_title(self):
        self.assertNotIn("williamsburg", T._title_variants("NYC Trivia Night @ Talea Beer Co. \u2014 Williamsburg"))
        self.assertIn("syd", T._title_variants("Brooklyn Steel presents: Syd"))


class OutOfTown(unittest.TestCase):
    def test_a_far_address_the_feed_calls_new_york(self):
        far = lambda **e: nyc_geo.far_away_place(e)  # noqa: E731
        self.assertEqual(far(name="Reiki Class", address="1338 NW 23rd Ave, Portland, OR, 97210, New York, NY"), "OR")
        self.assertEqual(far(name="Art Date Night", venue="Westside Arts District, Atlanta, New York", address="Westside Arts District, Atlanta"), "Atlanta")
        self.assertIsNone(far(name="Game", address="New York City, NY / Alabama, AL"))
        self.assertIsNone(far(name="Poetry", address="Boston Road, Bronx, NY 10467"))
        self.assertIsNone(far(name="Bus trip to Boston", address="Boston"))

    def test_a_title_that_opens_with_the_town(self):
        self.assertEqual(T._event_city("BOOTS & BONES", "Posh NYC", None, {"name": "Jersey City New Years Eve Bar Crawl 2027"}), "other")
        self.assertNotEqual(T._event_city("Bar 13", "Posh NYC", None, {"name": "Newark Avenue Band live"}), "other")

    def test_music_and_comedy_pages_leave_out_the_suburbs(self):
        import seo
        with open(seo.__file__, encoding="utf-8") as f:
            self.assertRegex(f.read(), r'in \("music", "comedy", "kids"[^\n]+\n\s+events = \[e for e in events if city_of\(e\) != "other"\]')


if __name__ == "__main__":
    unittest.main()
