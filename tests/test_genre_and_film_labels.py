"""Wrong labels seen on the site in Dec 2026: jazz shows under "Rock & Indie", and cinema
screenings filed as theater or music.

1. A feed's Rock/Pop genre beat the venue and the title: Ticketmaster's "Ms. Lisa Fischer featuring
   Orrin Evans Trio" at Birdland and Dice's "Gotham Jazz" showed as Rock & Indie. Jazz rooms not in
   the venue lists (Jazzcultural, Five Spot Jazz, Winnie's...) fell back to Rock & Indie too, and
   "Jazzfest" / "Jazzy Sundays" didn't count as jazz words.
2. Museum of the Moving Image's Minnelli series ("The Pirate": "this high-energy musical comedy")
   was filed as theater from its synopsis, and Film Noir Cinema's Squarespace calendar called every
   film "music".
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _genre(name, venue, genre=None, category="music"):
    return T.event_genre({"name": name, "venue": venue, "genre": genre, "category": category})


class JazzIsNotRock(unittest.TestCase):
    def test_feed_rock_genre_loses_to_a_jazz_club_or_a_jazz_title(self):
        self.assertEqual(_genre("Ms. Lisa Fischer featuring Orrin Evans Trio", "Birdland", "rock_indie"), "jazz_blues")
        self.assertEqual(_genre("Gotham Jazz", "Somewhere Nowhere NYC (New York)", "rock_indie"), "jazz_blues")
        self.assertEqual(_genre("Jamile Quartet feat. Steve Wilson", "Jazz Gallery", "rock_indie"), "jazz_blues")

    def test_feed_rock_genre_stays_where_nothing_says_otherwise(self):
        # Club anchors book rock bands too: Ticketmaster's Rock for Anna von Hausswolff stands
        self.assertEqual(_genre("Anna Von Hausswolff", "Knockdown Center (New York)", "rock_indie"), "rock_indie")
        self.assertEqual(_genre("2000 + What? With Last Nite! A Live Band Experience", "S.O.B.'s", "rock_indie"), "rock_indie")
        self.assertEqual(_genre("BOOGIE ROCK with Jason Ewald Trio", "The Flatiron Room NoMad", "rock_indie"), "rock_indie")
        # Other stored genres are left alone
        self.assertEqual(_genre("Some Band", "Birdland", "hiphop_rnb"), "hiphop_rnb")

    def test_jazz_rooms_default_to_jazz_but_their_dj_nights_dont(self):
        self.assertEqual(_genre("In the Cafe with Steve Nelson", "Jazzcultural"), "jazz_blues")
        self.assertEqual(_genre("Benjamin Sutin Quartet", "Five Spot Jazz"), "jazz_blues")
        self.assertEqual(_genre("Bryan Eng - Solo", "The Jazz Club at Aman New York"), "jazz_blues")
        self.assertEqual(_genre("DJ Eva Vos dj set", "The Jazz Club at Aman New York"), "electronic")

    def test_jazzfest_and_jazzy_are_jazz_words(self):
        self.assertEqual(S.infer_music_genre("NYC Winter Jazzfest 2027", "Ballroom, Arlo Williamsburg"), "jazz_blues")
        self.assertEqual(S.infer_music_genre("Jazzy Sundays with Nate Lucas All Stars", "Red Rooster Harlem"), "jazz_blues")


class CinemaScreeningsStayFilm(unittest.TestCase):
    def test_a_film_sources_synopsis_or_hardcoded_label_gives_way_to_film(self):
        self.assertEqual(S.film_source_category("theater", "film"), "film")   # MoMI "The Pirate"
        self.assertEqual(S.film_source_category("music", "film"), "film")     # Film Noir Cinema
        self.assertEqual(S.film_source_category("community", "film"), "film")
        self.assertEqual(S.guess_category("The Pirate", S.film_source_category("theater", "film")), "film")

    def test_other_labels_and_other_sources_are_untouched(self):
        self.assertEqual(S.film_source_category("family", "film"), "family")   # MoMI's Access Mornings
        self.assertEqual(S.film_source_category("theater", "music"), "theater")
        self.assertEqual(S.film_source_category(None, "film"), None)

    def test_the_title_can_still_move_a_cinema_listing(self):
        cat = S.film_source_category("comedy", "film")
        self.assertEqual(S.guess_category("Live Stand-Up Comedy Every Night @ The Tiny Cupboard Brooklyn", cat), "comedy")


if __name__ == "__main__":
    unittest.main()
