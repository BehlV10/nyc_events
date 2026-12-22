"""/venues/, /neighborhoods/ and /tech/ use the guides' layout: header, picture row, cards."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import carousel_images
import directory_pages as D
import guide_hubs
import not_found
import seo
from scrapers import EASTERN


def _event(i, days=1, image=True, name="Show"):
    t = (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=20, minute=0, second=0, microsecond=0)
    return {"_time": t, "name": f"{name} {i}", "url": "https://x.test/", "category": "music",
            "image": f"https://img.test/{i}.jpg" if image else ""}


def _place(i, city="manhattan", **kw):
    p = {"slug": f"place-{i}", "name": f"Place <{i}>", "line": "Jazz club · Harlem", "city": city, "ll": (40.7, -73.9),
         "events": [_event(i)], "count": i + 1, "count_word": "upcoming", "icon": "music", "hue": 265, "group": str(i), "alt": "Manhattan"}
    return {**p, **kw}


def _render(places, **kw):
    return D.render("venues", "NYC Venues", "Sub", places, [(len(places), "venues")], "venue", "Busy", "Find", **kw)


class DirectoryLayout(unittest.TestCase):
    def test_header_row_and_cards(self):
        html = _render([_place(i) for i in range(15)])
        for part in ('class="ch-hero"', 'id="dp-row"', 'id="dp-near"', 'id="dp-map-btn"', "Keep exploring", "Show all 15 in Manhattan"):
            self.assertIn(part, html)
        self.assertEqual(html.count('class="dp-card"'), 15)
        self.assertNotIn("Place <", html)
        self.assertLess(html.index('href="place-14/"', html.index('id="dp-list"')), html.index('href="place-0/"', html.index('id="dp-list"')), "busiest first")

    def test_pictures_get_the_small_copies(self):
        html = _render([_place(i) for i in range(6)])
        self.assertEqual(len(carousel_images._IMG_RE.findall(html)), 12)   # six in the row, six cards

    def test_no_row_without_enough_pictures(self):
        self.assertNotIn('id="dp-row"', _render([_place(i, events=[_event(i, image=False)]) for i in range(6)]))

    def test_row_holds_a_few_of_each_group(self):
        html = _render([_place(i, group="same") for i in range(8)] + [_place(i, group=str(i)) for i in range(8, 12)])
        self.assertEqual(html.count('class="ch-feat"'), D.PER_GROUP + 4)

    def test_picture_is_from_soon_and_not_shared(self):
        plain, later, far = _event(1, 1, image=False), _event(2, 3), _event(3, 60)
        self.assertEqual(D.pick([plain, later])[1], later["image"])
        self.assertEqual(D.pick([plain, later], used={later["image"]})[1], "")
        self.assertEqual(D.pick([plain, far])[1], "", "nothing months away")
        self.assertEqual(D.pick([]), ([], ""))

    def test_picture_matches_the_event_when_one_starts_about_then(self):
        plain, same = _event(1, 1, image=False), _event(2, 1)
        self.assertEqual(D.pick([plain, same])[0][0], same)
        same["_time"] += timedelta(hours=3)
        self.assertEqual(D.pick([plain, same])[0][0], plain, "three hours later is not what's next")

    def test_card_says_what_is_really_next(self):
        """A picture from Thursday doesn't hide tonight's show."""
        card = D._card(_place(1, events=[_event(1, 1, image=False), _event(2, 3)]), set(), datetime.now(EASTERN).date())
        self.assertIn("img.test/2.jpg", card)
        self.assertLess(card.index("Show 1"), card.index("Show 2"))
        self.assertEqual(re.findall(r"data-end=\"[^\"]+\"( hidden)?>", card), ["", " hidden"])

    def test_next_up_moves_on_through_the_day(self):
        now = datetime(2026, 12, 21, 17, 0, tzinfo=EASTERN)
        at = lambda d, h: {"_time": datetime(2026, 12, d, h, 0, tzinfo=EASTERN), "name": f"{d}/{h}"}
        evs = [at(21, 12), at(21, 18), at(21, 19), at(21, 22), at(22, 20), at(23, 20)]
        self.assertEqual([e["name"] for e in D.next_up(evs, now)], ["21/18", "21/22", "22/20"])
        self.assertEqual(D.next_up(evs[:1], now), [])

    def test_event_over_page_still_finds_the_venue(self):
        self.assertIn("a.dp-card[href]", not_found.render("Site", ["comedy"], [("/comedy/", "Comedy")]))
        self.assertRegex(_render([_place(1)]), r'<a class="dp-card" href="place-1/">.*?<b>Place')


class MoreMenuPages(unittest.TestCase):
    OWN_DESIGN = {"exhibitions", "free-museum-days", "film", "summer-camps", "venues", "neighborhoods", "dance-parties", "edm", "bollywood", "afrobeats"}

    def test_every_page_in_the_more_menu_has_a_full_layout(self):
        import comedy_hub

        for slug in guide_hubs.LABELS:
            if slug in self.OWN_DESIGN or slug not in seo.HUBS or slug == "holiday":
                continue
            self.assertIn(seo.HUBS[slug].get("style"), comedy_hub.PROFILES, f"/{slug}/ would fall back to the plain list")

    def test_tech_topics(self):
        style = guide_hubs.SPECS["tech"]["style_of"]
        for name, want in (("Agentic AI Night", "ai"), ("Friday Hackathon", "hack"), ("Founders Breakfast", "founders"),
                           ("Python Office Hours", "dev"), ("CryptoMondays NYC", "web3"), ("Holiday Mixer", "other")):
            self.assertEqual(style({"name": name}), want, name)


if __name__ == "__main__":
    unittest.main()
