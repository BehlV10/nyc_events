"""One event left on two cards after merging (template._fold_second_copies)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402

WHEN = (datetime.now(S.EASTERN) + timedelta(days=2)).replace(hour=19, minute=0, second=0, microsecond=0)
SEARCH = "https://www.google.com/search?q=x"


def feed(source, *events, url="https://example.com/calendar"):
    return {"venue": source, "url": url, "events": [
        dict({"category": "music", "date": WHEN.astimezone(timezone.utc).isoformat()}, **e) for e in events]}


def cards(*feeds):
    dated, _, _ = T.group_by_date(list(feeds))
    return [(e["name"], e["venue"]) for _, evs in dated for e in evs]


class SecondCopiesTest(unittest.TestCase):
    def test_guide_names_the_wrong_room_of_a_club(self):
        got = cards(
            feed("DoNYC Citywide",
                 {"name": "Happy Hour with Vanisha Gould Trio", "venue": "Smalls Jazz Club",
                  "url": "https://smallslive.com/events/34786-happy-hour-with-vanisha-gould-trio"},
                 {"name": "In the Cafe with Vanisha Gould", "venue": "Smalls Jazz Club", "url": SEARCH}),
            feed("Smalls Jazz Club",
                 {"name": "In the Cafe with Vanisha Gould", "venue": "Jazzcultural",
                  "url": "https://www.smallslive.com/events/34786-in-the-cafe-with-vanisha-gould"}))
        self.assertEqual(got, [("In the Cafe with Vanisha Gould", "Jazzcultural")])

    def test_other_shows_at_the_club_stay(self):
        got = cards(
            feed("DoNYC Citywide", {"name": "Late Set with Joe Farnsworth", "venue": "Smalls Jazz Club",
                                    "url": "https://smallslive.com/events/34790-late-set"}),
            feed("Smalls Jazz Club", {"name": "In the Cafe with Vanisha Gould", "venue": "Jazzcultural",
                                      "url": "https://www.smallslive.com/events/34786-in-the-cafe-with-vanisha-gould"}))
        self.assertEqual(len(got), 2)

    def test_copies_that_each_merged_with_a_third_listing(self):
        early = (WHEN - timedelta(minutes=45)).astimezone(timezone.utc).isoformat()
        got = cards(
            feed("DoNYC Citywide",
                 {"name": "Please Stay Seated", "venue": "West Side Comedy Club NYC", "category": "comedy", "date": early,
                  "url": "https://westsidecomedyclub.com/shows/16342"},
                 {"name": "Please Stay Seated", "venue": "West Side Comedy Club NYC", "category": "comedy", "url": SEARCH}),
            feed("West Side Comedy Club",
                 {"name": "Please Stay Seated", "venue": "West Side Comedy Club", "category": "comedy",
                  "url": "https://westsidecomedyclub.com/shows/please-stay-seated-16342"}))
        self.assertEqual(got, [("Please Stay Seated", "West Side Comedy Club")])

    def test_organizer_beats_a_guide_without_a_page(self):
        got = cards(
            feed("DoNYC Citywide", {"name": "Summary of the Internet LIVE", "venue": "Parkside Lounge", "url": SEARCH}),
            feed("Supreme Robot Pictures", {"name": "Summary of the Internet LIVE", "venue": "1139 Jefferson Ave (Brooklyn, NY)",
                                            "address": "1139 Jefferson Avenue, Brooklyn, NY 11221",
                                            "url": "https://www.eventbrite.com/e/summary-of-the-internet-live-tickets-2005596899315"}))
        self.assertEqual(got, [("Summary of the Internet LIVE", "1139 Jefferson Ave (Brooklyn, NY)")])

    def fold(self, *cards, freq=None):
        return [c["venue"] for c in T._fold_second_copies([dict({"_time": WHEN}, **c) for c in cards], freq or {})]

    def test_two_links_to_one_ticket_page(self):
        a = {"name": "Upcoming Event", "venue": "Comic Strip Live NYC", "_source_venue": "DoNYC Citywide",
             "url": "https://eventbrite.com/e/upcoming-event-tickets-2002831542057?aff=donyc"}
        b = {"name": "Ruperto Vanderpool, Carla Oakerson & more!", "venue": "Comic Strip Live (New York, NY)",
             "_source_venue": "The Comic Strip Comedy Club",
             "url": "https://www.eventbrite.com/e/ruperto-vanderpool-carla-oakerson-more-tickets-2002831542057"}
        self.assertEqual(self.fold(a, b), ["Comic Strip Live (New York, NY)"])
        self.assertEqual(self.fold(b, a), ["Comic Strip Live (New York, NY)"])

    def test_a_wrongly_merged_link_does_not_spread(self):
        games = {"name": "Focal Point - LIC", "venue": "Focal Point Beer Co", "_source_venue": "Meetup group: lic-board-games",
                 "lat": 40.7490, "lng": -73.9480, "url": "https://www.meetup.com/lic-board-games/events/317091173/"}
        run = {"name": "Thursday Evening 6ish Mile Run", "venue": "Skillman Avenue & 43rd Street", "_source_venue": "Meetup: Woodside-Sunnyside Runners",
               "lat": 40.7490, "lng": -73.9480, "url": "https://www.meetup.com/woodside-sunnyside-runners/events/qtkwztykccbsb/",
               "_alt_sources": [{"url": games["url"]}]}
        self.assertEqual(len(self.fold(run, games)), 2)

    def test_page_id_is_not_a_date_or_a_start_time(self):
        same = T._page_id("https://smallslive.com/events/34786-happy-hour/")
        self.assertEqual(same, T._page_id("https://www.smallslive.com/events/34786-in-the-cafe/"))
        for url in ("https://harvardsquare.com/event/jazz/2026-12-22/", "https://x.org/events/2027/",
                    "https://tockify.com/midway/detail/619/1798419600000", "https://x.org/events/2026/12/23/festivus", None):
            self.assertIsNone(T._page_id(url), url)
        self.assertEqual(T._page_id("https://www.ticketmaster.com/event/010065662DC7DA1C"),
                         T._page_id("https://www.ticketmaster.com/costa-boston-12-31-2026/event/010065662DC7DA1C"))

    def test_offsite_event_is_not_at_the_shop(self):
        got = self.fold(
            {"name": "Offsite Storytime w/ Bess Kalb", "venue": "Books Are Magic", "_source_venue": "Books Are Magic (own calendar)",
             "lat": 40.684, "lng": -73.992, "url": "https://booksaremagic.net/events/6861820270109"},
            {"name": "Offsite: Storytime w/Bess Kalb", "venue": "Brooklyn Heights Library", "_source_venue": "Books Are Magic",
             "lat": 40.6955, "lng": -73.9911, "url": "https://www.eventbrite.com/e/offsite-storytime-tickets-200559"})
        self.assertEqual(got, ["Brooklyn Heights Library"])

    def test_same_title_at_two_places_stays_two_events(self):
        for name in ("UFC Fight Night: Brady vs. Bonfim", "Trivia Night", "New Years Eve 2027"):
            got = cards(
                feed("The Rabbit Hole Astoria (own calendar)", {"name": name, "venue": "The Rabbit Hole Astoria", "address": "36-15 Ditmars Blvd, Astoria, NY 11105",
                                                               "lat": 40.7756, "lng": -73.9100, "url": "https://rabbithole.example/e/1"}),
                feed("Dive Bar BK (own calendar)", {"name": name, "venue": "Dive Bar BK", "address": "513 Grand St, Brooklyn, NY 11211",
                                                    "lat": 40.7110, "lng": -73.9500, "url": "https://divebar.example/e/2"}))
            self.assertEqual(len(got), 2, name)

    def test_common_title_from_a_guide_stays(self):
        pair = ({"name": "Trivia Night", "venue": "Dive Bar BK", "_source_venue": "DoNYC Citywide", "lat": 40.711, "lng": -73.95, "url": SEARCH},
                {"name": "Trivia Night", "venue": "The Rabbit Hole Astoria", "_source_venue": "The Rabbit Hole Astoria (own calendar)",
                 "lat": 40.7756, "lng": -73.91, "url": "https://rabbithole.example/e/1"})
        self.assertEqual(len(self.fold(*pair, freq={"trivia": 40})), 2)

    def test_different_start_times_stay(self):
        a = {"name": "In the Cafe with Vanisha Gould", "venue": "Smalls Jazz Club", "_source_venue": "DoNYC Citywide", "url": SEARCH}
        b = {"name": "In the Cafe with Vanisha Gould", "venue": "Jazzcultural", "_source_venue": "Smalls Jazz Club",
             "url": "https://www.smallslive.com/events/34786-in-the-cafe", "_time": WHEN + timedelta(hours=3)}
        self.assertEqual(len(self.fold(a, b)), 2)

    def test_two_comedy_clubs_are_two_shows(self):
        got = cards(
            feed("Broadway Comedy Club", {"name": "Friday Night Stand Up Comedy", "venue": "Broadway Comedy Club",
                                          "category": "comedy", "url": "https://broadwaycomedyclub.com/a"}),
            feed("Greenwich Village Comedy Club", {"name": "Friday Night Stand Up Comedy Show",
                                                   "venue": "Greenwich Village Comedy Club", "category": "comedy",
                                                   "url": "https://greenwichvillagecomedyclub.com/b"}))
        self.assertEqual(len(got), 2)

    def test_new_years_parties_next_door_to_each_other(self):
        got = cards(
            feed("DoNYC Citywide",
                 {"name": "New Year's Eve 2027 at Yard House Times Square", "venue": "Yard House - NYC", "url": "https://x.com/1"},
                 {"name": "New Year's Eve 2027 at Haven Rooftop", "venue": "Haven Rooftop NYC", "url": "https://x.com/2"}),
            feed("AllEvents NYC (All)",
                 {"name": "NEW YEAR'S EVE at CANTINA AFTER DARK", "venue": "Cantina Rooftop", "url": "https://x.com/3"},
                 {"name": "BallDrop.com Presents: Yard House Times Square New Years Eve", "venue": "Yard House",
                  "url": "https://x.com/4"}),
            feed("Partiful NYC", {"name": "New Year's Eve at Hotel Chantelle", "venue": "Hotel Chantelle", "url": "https://x.com/5"}),
            feed("Dice.fm NYC", {"name": "&ME (Open-to-Close) - New Year's Eve",
                                 "venue": "Duggal Greenhouse (Brooklyn Navy Yard) (New York)", "url": "https://x.com/6"}))
        self.assertEqual(len(got), 5, got)  # only Yard House is listed twice

    def test_nye_27_titles_and_plain_titles_at_different_bars(self):
        got = cards(
            feed("Le Bain (RA)", {"name": "Le Bain NYE '27 feat. AQUTIE, Zillion & Ultra Violet", "venue": "Le Bain",
                                  "category": "clubbing", "url": "https://ra.co/events/1"}),
            feed("Resident Advisor NYC",
                 {"name": "Room Service NYE 27", "venue": "Room Service Lounge", "category": "clubbing", "url": "https://ra.co/events/2"},
                 {"name": "Common Ground NYE 27 NYC", "venue": "Common Ground Bar", "category": "clubbing", "url": "https://ra.co/events/3"}),
            feed("JOONBUG NYC", {"name": "Common Ground NYE 27 NYC", "venue": "Common Ground Bar (New York, NY)",
                                 "category": "clubbing", "url": "https://joonbug.example/4"}),
            feed("AllEvents: Queens (all)", {"name": "SUITE 36 NEW YEARS EVE PARTY", "venue": "Suite 36 Astoria",
                                             "url": "https://x.com/5"}),
            feed("The Comedy Bureau (NYC indie)", {"name": "QED New Years Eve", "venue": "Q.E.D. Astoria", "url": "https://x.com/6"}))
        self.assertEqual(len(got), 5, got)  # only Common Ground is listed twice

    def test_trivia_nights_at_two_bars(self):
        got = cards(
            feed("NYC Trivia List", {"name": "Trivia Night at Pig Beach", "venue": "Pig Beach", "url": "https://x.com/1"}),
            feed("NYC Trivia League", {"name": "NYC Trivia Night @ Hei Tiki", "venue": "Hei Tiki (Queens)", "url": "https://x.com/2"}))
        self.assertEqual(len(got), 2, got)

    def test_one_bars_new_years_party_under_two_titles(self):
        got = cards(
            feed("DoNYC Citywide", {"name": "New Year's Eve 2027 at The Mean Fiddler", "venue": "The Mean Fiddler", "url": "https://x.com/1"}),
            feed("AllEvents NYC (All)", {"name": "BallDrop.com Presents The Mean Fiddler's Times Square NYE Party",
                                         "venue": "The Mean Fiddler", "url": "https://x.com/2"}))
        self.assertEqual(len(got), 1, got)

    def test_weak_venue_words(self):
        words = T._plain_venue_words
        self.assertEqual(words("Hotel Chantelle"), {"chantelle"})
        self.assertEqual(words("High Bar New York"), {"high"})
        self.assertFalse(words("High Bar Rooftop") & words("The High Note"))
        self.assertFalse(words("Yard House") & words("Brooklyn Navy Yard"))
        self.assertTrue(words("High Bar") & words("High Bar New York"))


if __name__ == "__main__":
    unittest.main()
