"""/rock/ and /folk/ (genre_hubs.py): which shows belong, and that the Music page's genre filter agrees with them."""
import unittest

import comedy_hub
import genre_hubs as G
import guide_hubs
import scrapers
import seo


def ev(name, venue, genre=None, description="", category="music"):
    return {"name": name, "venue": venue, "genre": genre, "description": description, "category": category}


class Belongs(unittest.TestCase):
    def test_folk(self):
        for e, want in (
            (ev("Mona's Bluegrass Session", "Mona's"), True),
            (ev("Mona's Hot Five & Trad Jazz Jam", "Mona's"), False),
            (ev("Sunday Night Traditional Irish Seisiún", "The 11th St Bar"), True),
            (ev("GOATROPER", "Skinny Dennis"), True),
            (ev("Hammer County", "Jalopy Theatre"), True),
            (ev("Beginning Banjo with Kyle Tigges - An Eight-Week Class", "Jalopy Theatre"), False),
            (ev("New Exhibitions at the American Folk Art Museum", "American Folk Art Museum"), False),
            (ev("Grown Folk Fridays", "The INKwell Harbor-Club Rooftop"), False),
        ):
            self.assertEqual(seo.matches_niche("folk", e), want, e["name"])

    def test_rock_is_never_a_guess(self):
        for e, want in (
            (ev("Kiwi Jr.", "Baby's All Right"), True),   # by the room
            (ev("Bright Eyes", "Brooklyn Paramount", "rock_indie"), True),
            (ev("Let's Taste Some Sake!", "Kato Sake Works"), False),
            (ev("Free Karaoke", "The Tiny Cupboard"), False),
            (ev("Emo Karaoke", "Gold Sounds", "rock_indie"), False),
            (ev("The World Famous Harlem Gospel Choir - Christmas Show", "Sony Hall", "rock_indie"), False),   # the ticket site's word
            (ev("MULANEY TAKES MANHATTAN", "Bowery Ballroom", "rock_indie"), False),
            (ev("Open for Bowling!", "Brooklyn Bowl", "rock_indie"), False),
            (ev("Loose Buttons, Break Right, Bowling Shoes", "Trans-Pecos", "rock_indie"), True),
            (ev("Phish", "Madison Square Garden", "rock_indie"), True),
        ):
            self.assertEqual(seo.matches_niche("rock", e), want, e["name"])
        self.assertIsNone(scrapers.infer_music_genre("Magic of Lights", "Northwell Health at Jones Beach"))

    def test_the_music_page_agrees(self):
        self.assertEqual([comedy_hub._music_style(e) for e in (ev("Let's Taste Some Sake!", "Kato Sake Works"), ev("Hammer County", "Jalopy Theatre"), ev("Kiwi Jr.", "Warsaw"))],
                         ["other", "folk_trad", "rock_indie"])

    def test_in_the_menus(self):
        for slug in ("rock", "folk"):
            self.assertIn(slug, seo.HUBS)
            self.assertIn(slug, guide_hubs.LABELS)
            self.assertIn(slug, guide_hubs.RELATED)
        self.assertEqual(len(G.styles("folk")), 5)


if __name__ == "__main__":
    unittest.main()
