"""Featured rows on the shared hub layout (EDM big shows, comedy headliners, theater, music): only
top-priority shows, one card per room/act, and the row looks past the listing's cutoff."""
import datetime as _dt
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as ch  # noqa: E402
from scrapers import EASTERN as _EST  # noqa: E402


def _row(title, venue, day, image="https://img/x.jpg", price=0, pick=False, kind="edm"):
    prof = ch._profile(kind)
    d = _dt.date(2026, 12, 3) + _dt.timedelta(days=day)
    return {"title": title, "url": "https://t/" + title.replace(" ", ""), "venue": venue, "image": image,
            "date": d.isoformat(), "date_short": d.strftime("%a, %b %-d"), "time_lbl": "9pm", "hour": 21,
            "price_num": price, "soldout": False, "style": "house" if kind == "edm" else "standup", "pick": pick,
            "major": ch._is_major_theater(venue, prof["big_rooms"])}


def _ev(name, venue, days, image="", price="$45", url=None, hour=20):
    t = _dt.datetime.now(_EST).replace(hour=hour, minute=0, second=0, microsecond=0) + _dt.timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "price": price, "image": image,
            "url": url or "https://t/" + name.replace(" ", "") + str(days)}


def _render(evs, kind, limit=ch.CARD_LIMIT, big_rooms=None):
    hero, _f, _b = ch.render_body(evs, lambda e: "manhattan", lambda e: False, "", "", "", {},
                                  kind=kind, big_rooms=big_rooms, limit=limit)
    return hero


def _titles(html):
    return re.findall(r'class="ch-feat-title">(?:<a[^>]*>)?([^<]*)', html)


def _venues(html):
    return re.findall(r'class="ch-feat-venue">([^<]*)', html)


class EdmBigShows(unittest.TestCase):
    def test_small_club_nights_stay_out_unless_ticketed_with_a_picture(self):
        rows = [
            _row("Local Night", "Nowadays", 0, image=""),
            _row("Cheap Night", "Elsewhere", 0, price=10),
            _row("Touring Act", "Elsewhere", 1, price=30),
            _row("Eric Prydz", "Brooklyn Mirage", 1),
        ]
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(sorted(_titles(html)), ["Eric Prydz", "Touring Act"])

    def test_nightclubs_on_the_big_list_need_a_picture_and_ticket(self):
        rows = [_row("LIU", "Nebula", 2, image=""), _row("CHRISTMAS WEEKEND", "Nebula", 3, price=40, image=""),
                _row("Kaskade", "Marquee New York", 4, price=60),
                _row("Pick Night", "Superior Ingredients (Williamsburg)", 5, image="", pick=True)]
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(_titles(html), ["Kaskade", "Pick Night"])

    def test_no_padding_to_fifty(self):
        rows = [_row(f"Club Night {i}", "Nowadays", i % 20, image="") for i in range(40)]
        rows.append(_row("NGHTMRE", "Brooklyn Steel", 2))
        _html, n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(n, 1)

    def test_room_name_variants_share_the_per_room_cap(self):
        names = ["Knockdown Center", "Knockdown Center (New York)", "Knockdown Center - Queens"]
        rows = [_row(f"Act {i}", names[i % 3], i) for i in range(15)]
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(len(_venues(html)), ch._FEAT_PER_ROOM)

    def test_near_duplicate_titles_same_room_and_night_merge(self):
        rows = [
            _row("Pateice Roberts", "Brooklyn Steel", 14, image=""),
            _row("Patrice Roberts - I Am Woman", "Brooklyn Steel", 14),
            _row("Costa", "Webster Hall", 16, image=""),
            _row("DJ Costa's XMAS Party", "Webster Hall (New York)", 16),
            _row("Costa", "Terminal 5", 23),
        ]
        html, n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(n, 3)
        self.assertEqual(html.count("<img"), 3)   # merged cards keep the picture

    def test_weekly_nights_are_not_big_shows(self):
        rows = [_row("Nebula Tuesdays", "Nebula", d) for d in (5, 12, 19)]
        rows += [_row("House Party", "Brooklyn Steel", d) for d in (2, 9, 16)]
        rows += [_row("SABOR SATURDAYS", "Racket", 2, price=35), _row("STEEL FRIDAY'S", "Brooklyn Steel", 1),
                 _row("Sneaker Card Show", "Brooklyn Steel", 16)]
        rows.append(_row("Timmy Trumpet", "Marquee New York", 9, price=80))
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(_titles(html), ["Timmy Trumpet"])

    def test_cards_run_in_date_order(self):
        rows = [_row("Later Big Show", "Brooklyn Steel", 9), _row("Sooner Pick", "Nowadays", 1, pick=True)]
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(_titles(html), ["Sooner Pick", "Later Big Show"])

    def test_hub_events_are_not_cut_before_the_page(self):
        # The listing takes the first `limit` nights itself; the featured row needs the rest.
        import seo
        hub = dict(seo.HUBS["dance-parties"], limit=5)
        now = _dt.datetime.now(_EST)
        evs = [{"name": f"Techno {i}", "venue": "Nowadays", "_time": now + _dt.timedelta(days=1, minutes=i),
                "category": "clubbing", "genre": "electronic", "url": f"https://x/{i}"}
               for i in range(30)]
        self.assertEqual(len(seo.hub_events(hub, [("d", evs)])), 30)

    def test_only_dj_nights_make_the_edm_row(self):
        evs = [dict(_ev("Art and Cocktail Evening at MoMA", "The Museum of Modern Art", 1, image="https://i/1.jpg"), category="clubbing"),
               dict(_ev("Genevieve Artadi", "Public Records", 2, image="https://i/2.jpg"), genre="rock_indie"),
               dict(_ev("In Conversation: Ira Glass", "The Sultan Room", 3, image="https://i/3.jpg")),
               dict(_ev("Glitterbox: Inner City (DJ)", "House of Yes", 4, image="https://i/4.jpg"), genre="electronic"),
               dict(_ev("Birthday Behavior ft. DJ Arson", "Xanadu", 5, image="https://i/5.jpg")),
               dict(_ev("Bonobo", "Brooklyn Paramount", 6))]
        for e in evs:
            e.setdefault("category", "clubbing")
        hero = _render(evs, "edm")
        self.assertEqual(_titles(hero), ["Glitterbox: Inner City (DJ)", "Birthday Behavior ft. DJ Arson", "Bonobo"])

    def test_featured_row_looks_past_the_listing_cutoff(self):
        evs = [_ev(f"Local Night {i}", "Nowadays", 1, hour=22) for i in range(5)]
        evs.append(_ev("Fred again..", "Brooklyn Mirage", 45, image="https://img/fred.jpg"))
        evs.append(_ev("Too Far Out", "Brooklyn Mirage", 90, image="https://img/far.jpg"))
        hero = _render(evs, "edm", limit=5)
        self.assertIn("Fred again..", hero)
        self.assertNotIn("Too Far Out", hero)


class OtherRows(unittest.TestCase):
    def test_comedy_row_looks_past_a_short_listing(self):
        evs = [_ev(f"Open Mic {i}", "The Creek and The Cave", 0, price="") for i in range(60)]
        evs.append(_ev("Jimmy O. Yang Has No Friends Tour", "Beacon Theatre", 100, image="https://img/j.jpg"))
        evs.append(_ev("Too Far Tour", "Beacon Theatre", 200, image="https://img/f.jpg"))
        hero = _render(evs, "comedy", limit=60)
        self.assertIn("Jimmy O. Yang", hero)
        self.assertNotIn("Too Far Tour", hero)

    def test_one_act_in_many_rooms_gets_two_cards(self):
        evs = [_ev(f"Antonio Brown Comedy Show - Jan {d}", v, d, image="https://img/a.jpg")
               for d, v in ((2, "Town Hall"), (9, "Beacon Theatre"), (16, "Kings Theatre"), (23, "Apollo Theater"))]
        hero = _render(evs, "comedy")
        self.assertEqual(len(re.findall(r'class="ch-feat-title"><a[^>]*>Antonio Brown', hero)), 2)

    def test_add_ons_and_non_shows_stay_out(self):
        evs = [_ev("Grits & Eggs Podcast VIP M&G Add-on", "Town Hall", 3),
               _ev("Brett Goldstein Personalized Signed Tour Poster", "Beacon Theatre", 3),
               _ev("Red Christmas Truck Paint Night (Sketched)", "City Winery", 4),
               _ev("Hunger Games Trivia Night", "Symphony Space", 5),
               _ev("Holiday Cookie Decorating for Adults", "Q.E.D. Astoria", 5),
               _ev("Godfrey", "Town Hall", 6)]
        hero = _render(evs, "comedy")
        for gone in ("VIP M&amp;G", "Signed Tour Poster", "Paint Night", "Trivia", "Cookie"):
            self.assertNotIn(gone, hero)
        self.assertIn("Godfrey", hero)

    def test_comedy_row_is_comedy_and_not_nightly_lineups(self):
        evs = [_ev("Jessica Kirson Live in New York", "Gotham Comedy Club", 2, image="https://i/1.jpg"),
               _ev("Marina Franklin, Dante Nero, Sam Morril, Mark Normand", "Comedy Cellar", 2, image="https://i/2.jpg"),
               _ev("New York Comedy Club Presents", "New York Comedy Club", 3, image="https://i/3.jpg"),
               _ev("Winter Gala Benefit", "Brooklyn Museum", 4, image="https://i/4.jpg"),
               _ev("John Oliver & Seth Meyers", "Beacon Theatre", 5, image="https://i/5.jpg"),
               _ev("The Moth StorySLAM", "Housing Works Bookstore", 6, image="https://i/6.jpg")]
        hero = _render(evs, "comedy")
        self.assertEqual(_titles(hero), ["Jessica Kirson Live in New York", "John Oliver &amp; Seth Meyers",
                                         "The Moth StorySLAM"])

    def test_theater_and_music_rows_use_the_same_rules(self):
        evs = [_ev("Hamilton Merch Bundle Add-on", "Richard Rodgers Theatre", 3),
               _ev("Hamilton", "Richard Rodgers Theatre", 3)]
        hero = _render(evs, "theater", big_rooms=("richard rodgers",))
        self.assertEqual(_titles(hero), ["Hamilton"])


if __name__ == "__main__":
    unittest.main()
