"""Featured-row pictures: prefer cards with one, borrow one from another listing of the same show,
hand-entered pictures for blocked sites, and no og:image fetch outside a real build."""
import datetime as _dt
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as ch  # noqa: E402
import market_images  # noqa: E402
from scrapers import EASTERN as _EST  # noqa: E402


def _ev(name, venue, days, image="", price="$45", hour=20):
    t = _dt.datetime.now(_EST).replace(hour=hour, minute=0, second=0, microsecond=0) + _dt.timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "price": price, "image": image,
            "url": "https://t/" + re.sub(r"\W", "", name) + str(days)}


def _render(evs, kind="comedy"):
    hero, _f, _b = ch.render_body(evs, lambda e: "manhattan", lambda e: False, "", "", "", {}, kind=kind)
    return hero


def _cards(hero):
    return re.findall(r'<article class="ch-feat">(.*?)</article>', hero, re.S)


class FeaturedPictures(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(market_images, "_fetch_og_image", side_effect=AssertionError("fetched in a test"))
        p.start()
        self.addCleanup(p.stop)
        c = mock.patch.object(market_images, "_cache", {})
        c.start()
        self.addCleanup(c.stop)
        s = mock.patch.object(market_images, "_save_cache")
        s.start()
        self.addCleanup(s.stop)

    def test_tests_and_previews_never_fetch(self):
        self.assertFalse(ch.FETCH_FEATURED_IMAGES)
        hero = _render([_ev("Nate Bargatze Comedy Tour", "Beacon Theatre", 3)])
        self.assertIn("Nate Bargatze", hero)   # _fetch_og_image would have raised

    def test_borrows_a_picture_from_another_listing_of_the_show(self):
        evs = [_ev("Nate Bargatze: Big Dumb Eyes", "Beacon Theatre", 3),
               _ev("Nate Bargatze", "Comedy Cellar", 1, price="", image="https://img/nate.jpg")]
        hero = _render(evs)
        card = next(c for c in _cards(hero) if "Beacon" in c)
        self.assertIn("https://img/nate.jpg", card)

    def test_short_act_names_do_not_borrow(self):
        evs = [_ev("Costa Comedy", "Beacon Theatre", 3), _ev("Costa", "Comedy Cellar", 1, image="https://img/c.jpg")]
        hero = _render(evs)
        card = next(c for c in _cards(hero) if "Beacon" in c)
        self.assertNotIn("<img", card)

    def test_hand_entered_pictures_full_title_then_act(self):
        hand = {"jim gaffigan: the skinny tour": "https://img/full.jpg", "jim gaffigan": "https://img/act.jpg"}
        with mock.patch.object(ch, "_HAND_IMAGES", hand):
            self.assertEqual(ch._hand_image("Jim Gaffigan: The Skinny Tour"), "https://img/full.jpg")
            self.assertEqual(ch._hand_image("Jim Gaffigan - Late Show"), "https://img/act.jpg")
            hero = _render([_ev("Jim Gaffigan: The Skinny Tour", "Beacon Theatre", 3)])
        self.assertIn("https://img/full.jpg", hero)

    def test_cards_with_a_picture_come_first_when_the_row_is_full(self):
        names = [a + b for a in ("Zed", "Moxie", "Quill", "Brava", "Tusk", "Jinx", "Pallo", "Wren", "Corvo", "Haiku",
                                  "Ferro", "Gully") for b in (" Kowalski", " Abernathy", " Lindqvist", " Okonkwo", " Valdez",
                                                           " Thibodeaux", " Nakamura", " Pemberton", " Rasmussen", " Ilunga")]
        evs = [_ev(names[i] + " Comedy", "Beacon Theatre" if i % 2 else "Town Hall", 1 + i % 30,
                   image="" if i < 60 else f"https://img/{i}.jpg") for i in range(120)]
        with mock.patch.object(ch, "_FEAT_PER_ROOM", 100), mock.patch.object(ch, "_FEAT_PER_ACT", 100):
            hero = _render(evs)
        cards = _cards(hero)
        self.assertEqual(len(cards), ch._FEAT_MAX)
        self.assertTrue(all("<img" in c for c in cards))

    def test_cached_picture_is_used_without_fetching(self):
        ev = _ev("Taylor Tomlinson Live", "Beacon Theatre", 3)
        market_images._cache[ev["url"]] = {"image": "https://img/cached.jpg", "checked": "2026-12-01"}
        self.assertIn("https://img/cached.jpg", _render([ev]))


class LogoFilter(unittest.TestCase):
    def test_site_logos_are_not_card_pictures(self):
        html = '<meta property="og:image" content="https://u.com/files/Urbanspace_Logo_2025-Red.jpg">'
        self.assertEqual(market_images.extract_meta_image(html), "")
        html = '<meta property="og:image" content="https://u.com/catalogo-show.jpg">'
        self.assertEqual(market_images.extract_meta_image(html), "https://u.com/catalogo-show.jpg")


class HandImagesFile(unittest.TestCase):
    def test_file_parses_and_has_only_picture_urls(self):
        import json
        path = os.path.join(os.path.dirname(ch.__file__), "featured_images.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for k, v in data.items():
            if k.startswith("_"):
                continue
            self.assertEqual(k, " ".join(k.lower().split()), k)
            self.assertTrue(v.startswith("https://"), k)


if __name__ == "__main__":
    unittest.main()
