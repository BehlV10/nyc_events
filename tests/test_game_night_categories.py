"""Game nights whose titles name no common game word still belong under Games & trivia."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scrapers import guess_category  # noqa: E402


class GameNightCategories(unittest.TestCase):
    def test_clocktower_is_a_game_whatever_the_source_says(self):
        for default in ("community", "clubbing", "party", "other"):
            for title in ("Blood on the Clocktower", "Blood on the Clocktower Lying Party by Joust",
                          "The Interactive Heroes Present: Blood On The ClockTower", "Clocktower for All, Sundays at the Hugh!"):
                self.assertEqual(guess_category(title, default), "gaming", (title, default))

    def test_other_clocktowers_are_left_alone(self):
        self.assertEqual(guess_category("Clocktower Tour", "community"), "community")
        self.assertEqual(guess_category("Concert at the Clocktower", "community"), "music")

    def test_weekly_gaming_nights(self):
        for title in ("Sunday Night Gaming at Hex & Co. West", "Wednesday Night Gaming at PIER 57", "Board Gaming",
                      "Saturday Gaming at Ben's Deli", "Word games and cooperative games"):
            self.assertEqual(guess_category(title, "community"), "gaming", title)

    def test_gaming_beside_something_else_is_left_alone(self):
        self.assertEqual(guess_category("Grand Theft SK8 ft. Serio (gaming + skate all night)", "clubbing"), "clubbing")
        self.assertEqual(guess_category("Brotaku: Tekken 8 - Live Comedy & Gaming at OS NYC", "community"), "comedy")

    def test_game_groups_are_filed_as_games(self):
        with open(os.path.join(ROOT, "meetup_groups.json"), encoding="utf-8") as f:
            data = json.load(f)
        cats = {g["slug"]: g.get("category") for g in (data if isinstance(data, list) else data["groups"])}
        for slug in ("uptown-nyc-board-gamers", "pokernightoutnyc", "nyctrivia1", "nyc-friendly-people-games",
                     "williamsburg-poker-club-the-best-and-most-fun-poker-game", "williams-center-boardgame-night",
                     "board-gamers-of-greater-nutley"):
            self.assertEqual(cats[slug], "gaming", slug)


if __name__ == "__main__":
    unittest.main()
