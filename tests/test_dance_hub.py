"""The /dance-parties/ page: what counts, times past morning, phone rules, duplicates and the page itself."""
import functools
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
import dance_hub as D  # noqa: E402
import scrapers  # noqa: E402
import seo  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from tests.browser_run import run_page  # noqa: E402


def at(days, hour, minute=0):
    d = datetime.now(EASTERN).date() + timedelta(days=days)
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)


def party(name, venue="Nowadays", start=None, category="clubbing", **k):
    return {"name": name, "venue": venue, "category": category, "_time": start or at(2, 22), "url": f"https://x.test/{abs(hash(name))}", **k}


def feed():
    ev = lambda name, venue, address, t, **k: {"name": name, "venue": venue, "address": address, "date": t.isoformat(),  # noqa: E731
                                               "category": "clubbing", "url": "https://x.test/" + re.sub(r"\W+", "-", name.lower()), **k}
    return [{"venue": "Test feed", "url": "https://x.test/", "events": [
        ev("Infra Techno Night", "Nowadays", "56-06 Cooper Ave, Ridgewood, NY 11385", at(3, 22), end=at(4, 9).isoformat(), price="$30", genre="electronic"),
        ev("Reggaeton Rooftop Party 21+", "Skybar", "17 W 32nd St, New York, NY 10001", at(3, 23), price="Free"),
        ev("Soca Day Party", "Elsewhere", "599 Johnson Ave, Brooklyn, NY 11237", at(5, 14), price="$15"),
        ev("Karaoke Night", "Elsewhere", "599 Johnson Ave, Brooklyn, NY 11237", at(5, 20)),
    ]}]


def busy_night():
    """40 parties tonight and two tomorrow, all until 5 AM, which is when the page's night ends too."""
    night = (datetime.now(EASTERN) - timedelta(hours=5)).date()
    words = ("Amber", "Bronze", "Cobalt", "Denim", "Ebony", "Fuchsia", "Garnet", "Hazel", "Indigo", "Jade")
    names = [f"{a} {b} Dance Party" for a in words for b in ("Tiger", "Falcon", "Orchid", "Comet")]
    start = lambda n: datetime(night.year, night.month, night.day, 23, tzinfo=EASTERN) + timedelta(days=n)  # noqa: E731
    return [{"venue": "Test feed", "url": "https://x.test/", "events": [
        {"name": name, "venue": f"Club {name[:-12]}", "address": f"{100 + 10 * i} Johnson Ave, Brooklyn, NY 11237", "date": start(day).isoformat(), "end": (start(day) + timedelta(hours=6)).isoformat(), "category": "clubbing",
         "url": "https://x.test/" + name.lower().replace(" ", "-") + f"-{day}"} for day, some in ((0, names), (1, names[:2])) for i, name in enumerate(some)]}]


class WhatCounts(unittest.TestCase):
    def test_every_kind_of_dance_party(self):
        for name, venue, cat in (
                ("Mike Servito ALL NIGHT", "Bossa Nova Civic Club", "clubbing"), ("Emo Night Brooklyn", "Brooklyn Bowl", "music"),
                ("K-Pop Club Night", "Racket", "music"), ("Dancehall Forever", "Littlefield", "comedy"), ("Sunday Tea Dance", "The Eagle", "lgbtq"),
                ("Soca in the City", "The Bell House", "music"), ("Latin Boat Party NYC", "Skyport Marina", "cruises"), ("LINE DANCING IN QUEENS", "Greats of Craft", "community"),
                ("FUTCH", "House of Yes", "community"), ("PIT//STOP Paragon TAKEOVER", "Paragon", "clubbing")):
            self.assertTrue(D.is_dance_party(party(name, venue, category=cat)), name)

    def test_what_stays_out(self):
        for name, venue, cat in (
                ("Karaoke Night", "Elsewhere", "clubbing"), ("Beginner Salsa Class", "Cucala", "dance"), ("Holiday Cocoa Cruise", "Pier 36", "cruises"),
                ("Statue of Liberty Skyline Cruise", "Pier 83", "cruises"), ("Cafe Wha? House Band", "Cafe Wha?", "music"), ("Kids Dance Party", "Brooklyn Bowl", "family"),
                ("Storytime Disco", "Brooklyn Public Library", "community"), ("Ugly Sweater Jazz", "Dizzy's Club", "music"), ("The Vermeer Quartet", "Carnegie Hall", "music"),
                ("Brooklyn Nets v. Utah Jazz (Noche Latina)", "Barclays Center", "clubbing")):
            self.assertFalse(D.is_dance_party(party(name, venue, category=cat)), name)

    def test_family_afternoon_and_fitness_stay_out(self):
        self.assertFalse(D.is_dance_party(party("Jackson Heights Party For All", "The Queensboro", at(2, 17), "party",
                                                description="We'll be showing kids movies at 5pm while a DJ plays upstairs")))
        self.assertFalse(D.is_dance_party(party("Masala Bhangra", "Riverdale Neighborhood House", at(2, 18), "dance")))

    def test_early_music_show_in_a_club_room_is_a_concert(self):
        self.assertFalse(D.is_dance_party(party("Indie Quartet", "Elsewhere", at(2, 19), "music")))

    def test_genres(self):
        self.assertIn("techno", D.genres_of(party("Hard Techno All Night")))
        self.assertIn("latin", D.genres_of(party("Perreo x Reggaeton")))
        self.assertNotIn("house", D.genres_of(party("Cafe Wha? House Band", "Cafe Wha?")))


class NewYearsAndNights(unittest.TestCase):
    NYE = datetime(2026, 12, 31, 21, 0, tzinfo=EASTERN)

    def test_new_years_eve_parties(self):
        for name, cat in (("New Year's Eve 2027 at Bar Lola", "community"), ("Arlo Soho New Year's Eve 2027", "party"), ("NYE 2027: Midnight In the Park", "party"),
                          ("Yalla! NYE Bash", "music"), ("New Years Eve 2027 Celebration at Haven Rooftop", "experiences"), ("The Last Toast", "party")):
            self.assertTrue(D.is_dance_party(party(name, "Bar Lola", self.NYE, cat)), name)

    def test_new_years_eve_things_that_are_not_parties(self):
        for name, cat, venue in (("New Year's Eve Comedy Spectacular", "comedy", "The Stand"), ("New Year's Eve Prix Fixe Dinner", "food", "Bistro"),
                                 ("NYE Midnight Run", "party", "Central Park"), ("New Year's Eve Concert for Peace", "music", "Cathedral"), ("NEW YEAR'S EVE w/ Summer Fling", "music", "Arlene's Grocery"),
                                 ("New Year's Eve All Ages Fireworks Cruise", "community", "Avalon Yacht"), ("New Year's Eve Jazz Trio", "music", "Bar")):
            self.assertFalse(D.is_dance_party(party(name, venue, self.NYE, cat)), name)
        self.assertFalse(D.is_dance_party(party("New Year's Eve at Bar Lola", "Bar Lola", self.NYE.replace(hour=11), "community")))

    def test_late_nights_at_bars(self):
        late, eight = datetime(2026, 12, 26, 22, 0, tzinfo=EASTERN), datetime(2026, 12, 25, 20, 0, tzinfo=EASTERN)
        self.assertTrue(D.is_dance_party(party("CASA NOVA", "Arlo Williamsburg", late, "party")))
        self.assertTrue(D.is_dance_party(party("Christmas Day Night Party", "230 Fifth", eight, "clubbing")))
        self.assertTrue(D.is_dance_party(party("Salsa Na'Ma", "A Bar", late, "dance", description="DJ Lola on the dance floor, dancing till late")))
        self.assertFalse(D.is_dance_party(party("Album Release Party", "Nook", eight, "clubbing")))
        self.assertFalse(D.is_dance_party(party("Queer Pong", "Phoenix Bar", late, "gaming")))


class Times(unittest.TestCase):
    def test_after_midnight_belongs_to_the_night_before(self):
        self.assertEqual(D.night_of(at(3, 2)), at(2, 0).date())
        self.assertEqual(D.night_of(at(3, 5)), at(3, 0).date())

    def test_mornings_a_party_is_still_on(self):
        self.assertEqual(D.mornings(at(2, 22), at(3, 9)), [at(3, 0).date()])
        self.assertEqual(D.mornings(at(2, 22), at(4, 8)), [at(3, 0).date(), at(4, 0).date()])
        self.assertEqual(D.mornings(at(2, 22), at(3, 4)), [])
        self.assertEqual(D.mornings(at(2, 22), None), [])

    def test_end_from_the_source_only_when_it_makes_sense(self):
        self.assertEqual(D.end_of(party("A", ends_at=at(3, 14).isoformat())), at(3, 14))
        self.assertIsNone(D.end_of(party("A", end=at(9, 4).isoformat())))
        self.assertIsNone(D.end_of(party("A")))
        self.assertIsNone(D.end_of(party("Bollywood Night", start=at(2, 17), ends_at=at(3, 22).isoformat())))
        self.assertEqual(D.end_of(party("New Years Nonstop", ends_at=at(4, 4).isoformat())), at(4, 4))
        self.assertIsNone(D.end_of(party("All day", start=at(2, 0), ends_at=at(2, 23, 59).isoformat())))


    def test_a_club_does_not_close_at_midnight_after_two_hours(self):
        self.assertIsNone(D.end_of(party("A", start=at(2, 23), end=at(3, 0).isoformat())))
        self.assertEqual(D.end_of(party("A", start=at(2, 19), end=at(3, 0).isoformat())), at(3, 0))


class DayOnlyEnds(unittest.TestCase):
    """AllEvents' data gives days, not hours: "ends 2026-12-27" isn't midnight."""
    def _read(self, start, end):
        entry = scrapers._jsonld_event_to_entry({"@type": "Event", "name": "Night", "startDate": start.isoformat(), "endDate": end, "url": "https://x.test/"})
        scrapers._drop_day_only_end(entry, end)
        return entry.get("end")

    def test_next_day_is_dropped_and_a_festival_kept(self):
        start = at(3, 22)
        self.assertIsNone(self._read(start, at(4, 0).date().isoformat()))
        self.assertIsNotNone(self._read(start, at(6, 0).date().isoformat()))
        self.assertIsNotNone(self._read(start, at(4, 3).isoformat()))
        self.assertIsNotNone(self._read(start, at(4, 0).isoformat()))   # a real midnight, with its hour


class Genres(unittest.TestCase):
    def test_bollywood_kpop_and_arabic_are_apart(self):
        for title, want in (("Desi Saturdays: Bollywood Circus", ["bollywood"]), ("00:00 - KPOP!", ["kpop"]), ("Yalla Habibi: Arabic New Year's Party", ["arabic"])):
            self.assertEqual(D.genres_of(party(title)), want)

    def test_a_known_dj(self):
        self.assertEqual(D.genres_of(party("Gareth Emery")), ["edm"])
        self.assertIn("house", D.genres_of(party("Refuge Friday: Doc Martin & Mark Farina")))

    def test_the_dj_list_uses_real_genres(self):
        self.assertTrue(D._DJS)
        self.assertLessEqual({k for _rx, k in D._DJS}, set(D.GENRE_KEYS))

    def test_electronic_only_when_no_closer_style(self):
        self.assertEqual(D.genres_of(party("Someone New", genre="electronic")), ["electronic"])
        self.assertEqual(D.genres_of(party("Someone New", genres=["Techno", "Electro"])), ["techno"])


class Scenes(unittest.TestCase):
    def test_edm_page_has_only_electronic_parties(self):
        info = {}
        html = seo.render_hub_page("edm", template.group_by_date(feed())[0], info_out=info)
        self.assertEqual([p["t"] for p in json.loads(info["files"]["parties.json"])["parties"]], ["Infra Techno Night"])
        self.assertIn("<h1>NYC EDM, House &amp; Techno Parties</h1>", html)
        self.assertIn('href="../dance-parties/">All dance parties</a>', html)

    def test_a_small_scene_starts_with_every_date(self):
        self.assertIn('data-def="all"', seo.render_hub_page("bollywood", template.group_by_date(feed())[0]))
        self.assertIn('data-def="week"', seo.render_hub_page("dance-parties", template.group_by_date(feed())[0]))

    def test_every_scene_is_a_page(self):
        for slug in D.SCENES:
            self.assertEqual(seo.HUBS[slug]["scene"], slug)


class Names(unittest.TestCase):
    def test_place_without_its_address(self):
        for raw, want in (("Signal (New York)", "Signal"), ("Elsewhere (Brooklyn, NY)", "Elsewhere"), ("Freda - Basement", "Freda - Basement"),
                          ("Espresso 77, 35-57 77th St, Jackson Heights, NY 11372, USA", "Espresso 77"), ("99 Scott", "99 Scott"), ("CODE Astoria (Astoria, NY)", "CODE Astoria"),
                          ("54 W 21st St, New York, NY", "54 W 21st St, New York, NY"), ("Pier 36 NYC", "Pier 36 NYC")):
            self.assertEqual(D._place_name(raw), want)


class PhoneRules(unittest.TestCase):
    def test_only_the_venue_itself(self):
        self.assertIsNotNone(D.phone_rule("Nowadays"))
        self.assertIsNotNone(D.phone_rule("BASEMENT"))
        for other in ("Freda - Basement", "Signal Theatre Company", "Elsewhere", ""):
            self.assertIsNone(D.phone_rule(other), other)

    def test_each_rule_links_the_venue_site(self):
        for r in D.PHONE_RULES:
            self.assertRegex(r[3], r"^https://")


class Duplicates(unittest.TestCase):
    def test_same_night_same_room_same_title(self):
        a = party("Doc Martin & Mark Farina", "Refuge", end=at(3, 9).isoformat())
        b = party("Refuge Friday: Doc Martin & Mark Farina", "Refuge (New York)", price="$30")
        out = D.one_per_party([a, b])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].get("price") and out[0].get("end"))

    def test_different_parties_stay(self):
        self.assertEqual(len(D.one_per_party([party("Soul Summit"), party("Horse Meat Disco", start=at(2, 15))])), 2)

    def test_one_bollywood_night_sold_twice(self):
        a = party("Manhattan's Hottest Bollywood NYE Party @HK Hall", "HK Hall (New York, NY)", url="https://www.eventbrite.com/e/1")
        b = party("New York Bollywood NYE 2027 ft. Vish, Jenzee", "HK Hall", url="https://posh.vip/e/2")
        self.assertEqual(len(D.one_per_party([dict(a), dict(b)])), 1)
        self.assertEqual(len(D.one_per_party([dict(a), dict(b, _time=at(2, 17))])), 2)   # a day party and a night one
        self.assertEqual(len(D.one_per_party([dict(a), dict(b, url="https://www.eventbrite.com/e/2")])), 2)   # one seller, two listings: two parties

    def test_stand_in_goes_when_the_real_night_is_listed(self):
        ours = party("Techno & House Sessions", "Bossa Nova Civic Club"); ours["url"] = "https://www.bossanovacivicclub.com/"
        self.assertTrue(D._placeholder({"url": "https://www.instagram.com/bossanovacivicclub/"}))
        self.assertFalse(D._placeholder({"url": "https://ra.co/events/2599615"}))
        self.assertEqual(D.one_per_party([ours, party("Mike Servito", "Bossa Nova Civic Club")])[0]["name"], "Mike Servito")
        self.assertEqual(len(D.one_per_party([ours])), 1)


class ResidentAdvisor(unittest.TestCase):
    def _post(self, *answers):
        out = []
        for status, body in answers:
            r = MagicMock(status_code=status)
            r.json.return_value = body
            out.append(r)
        return patch.object(scrapers._SESSION, "post", side_effect=out)

    def test_details(self):
        start = at(3, 22)
        got = scrapers._ra_details({"endTime": at(4, 6).strftime("%Y-%m-%dT%H:%M:00.000"), "minimumAge": "21+",
                                    "genres": [{"name": "Techno"}, {"name": "Techno"}], "promoters": [{"name": " Dada Strain "}, {}]}, start)
        self.assertEqual(got, {"end": at(4, 6).astimezone(timezone.utc).isoformat(), "min_age": 21, "genres": ["Techno"], "promoters": ["Dada Strain"]})
        self.assertEqual(scrapers._ra_details({"minimumAge": 0, "genres": None}, start), {})

    def test_asks_again_without_the_extras_when_refused(self):
        good = {"data": {"venue": {"name": "Le Bain"}}}
        for refusal in ((400, {}), (200, {"errors": [{"message": "Cannot query field"}], "data": None})):
            with self._post(refusal, (200, good)) as post, patch.object(scrapers, "_RA_EXTRA", "minimumAge"):
                self.assertEqual(scrapers._ra_post("{ a #extra }", {}, {}).json(), good)
            asked = [c.kwargs["json"]["query"] for c in post.call_args_list]
            self.assertIn("minimumAge", asked[0])
            self.assertNotIn("minimumAge", asked[1])

    def test_a_partial_answer_is_kept(self):
        with self._post((200, {"errors": [{}], "data": {"venue": {"name": "Le Bain"}}})) as post:
            scrapers._ra_post("{ a #extra }", {}, {})
        self.assertEqual(post.call_count, 1)

    def test_the_page_shows_them(self):
        f = feed()
        f[0]["events"][0].update(genres=["Trance"], promoters=["Dada Strain"], min_age=21)
        html = seo.render_hub_page("dance-parties", template.group_by_date(f)[0])
        self.assertIn("Presented by Dada Strain", html)
        self.assertIn("<li>EDM &amp; trance</li>", html)
        self.assertIn("<li>21+</li>", html)


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dated = template.group_by_date(feed())[0]
        cls.info = {}
        cls.html = seo.render_hub_page("dance-parties", cls.dated, info_out=cls.info)
        cls.data = json.loads(cls.info["files"]["parties.json"])

    def test_the_list_holds_the_parties(self):
        self.assertEqual([p["t"] for p in self.data["parties"]], ["Infra Techno Night", "Reggaeton Rooftop Party 21+", "Soca Day Party"])
        self.assertIn('<body class="comedy-hub ch-dance-parties look">', self.html)
        self.assertIn("<h1>NYC Dance Parties</h1>", self.html)
        self.assertIn("Infra Techno Night</a></h4>", self.html)
        self.assertNotIn("Karaoke Night", self.html)

    def test_details(self):
        techno, latin, soca = self.data["parties"]
        self.assertEqual((techno["tm"], techno["te"], techno["p"]), ("10 PM", "9 AM", "$30"))
        self.assertEqual(techno["m"], [at(4, 0).date().isoformat()])
        self.assertEqual((latin["a"], latin["f"]), (21, 1))
        self.assertNotIn("te", soca)
        venue = self.data["venues"][techno["v"]]
        self.assertEqual(self.data["rules"][venue["r"]][2], "https://nowadays.nyc/safer-space/")
        self.assertTrue(venue["la"] and venue["lo"])
        self.assertIn('<li class="dp-late">Open until 9 AM</li>', self.html)
        self.assertNotIn("Still going in the morning", self.html)
        self.assertIn('href="https://nowadays.nyc/safer-space/"', self.html)

    def test_map_month_and_filters_are_there(self):
        for bit in ('id="dp-map"', 'id="dp-month"', 'id="dp-near"', 'id="dp-drop"', 'data-view="map"', 'data-view="month"', 'data-when="weekend"',
                    'data-flag="free"', 'data-flag="late"', 'id="dp-boro"', 'data-src="parties.json?v='):
            self.assertIn(bit, self.html)
        self.assertRegex(self.html, r'data-genre="\d+"[^>]*><span>Techno')

    def test_edm_menu_lists_only_electronic_styles(self):
        html = seo.render_hub_page("edm", template.group_by_date(feed())[0])
        keys = [D.GENRE_KEYS[int(i)] for i in re.findall(r'class="dp-opt" data-genre="(\d+)"', html)]
        self.assertTrue(keys)
        self.assertLessEqual(set(keys), set(D.ELECTRONIC))

    def test_phones_hide_the_long_tail_of_a_night(self):
        html = seo.render_hub_page("dance-parties", template.group_by_date(busy_night())[0])
        self.assertEqual(tuple(len(re.findall(rf'<article class="{c}" data-i="\d', html)) for c in ("dp-row", "dp-row dp-over")), (32, 10))

    def test_empty_page_still_renders(self):
        self.assertIn("No dance parties listed right now", seo.render_hub_page("dance-parties", []))

    def test_escapes(self):
        f = feed()
        f[0]["events"][0]["name"] = 'Techno <img src=x onerror=alert(1)> "Night"'
        html = seo.render_hub_page("dance-parties", template.group_by_date(f)[0])
        self.assertNotIn("<img src=x", re.sub(r"<script.*?</script>", "", html, flags=re.S))
        f[0]["events"][0]["name"] = "Techno </script><b>"
        self.assertNotIn("Techno </script>", seo.render_hub_page("dance-parties", template.group_by_date(f)[0]))


class PictureRow(unittest.TestCase):
    """The big names on /edm/: each card has a picture, two at most per club, and no other dance page has the row."""

    def shows(self, pictures=True, venues=("Marquee New York", "Terminal 5", "Brooklyn Steel")):
        t = datetime.now(EASTERN).replace(hour=22, minute=0, second=0, microsecond=0)
        names = ("Steve Aoki", "Oliver Heldens", "Gareth Emery", "Don Diablo", "Ian Asher", "William Black", "Korolova", "Zomboy", "Rinzen")
        return [{"name": n, "venue": venues[i % len(venues)], "category": "clubbing", "genre": "electronic", "price": "$40",
                 "url": f"https://example.com/{i}", "image": f"https://example.com/{i}.jpg" if pictures else "",
                 "_time": t + timedelta(days=1 + i)} for i, n in enumerate(names)]

    def test_two_per_club_each_with_a_picture(self):
        html = D.picture_row(self.shows())
        self.assertEqual(html.count('<article class="ch-feat">'), 6)
        self.assertEqual(html.count("<img "), 6)

    def test_no_row_without_pictures(self):
        self.assertEqual(D.picture_row(self.shows(pictures=False)), "")

    def test_only_the_next_three_weeks(self):
        late = [dict(e, _time=e["_time"] + timedelta(days=30)) for e in self.shows()]
        self.assertEqual(D.picture_row(late), "")

    def test_only_on_edm(self):
        for slug in ("dance-parties", "bollywood", "afrobeats"):
            self.assertNotIn('id="ch-carousel"', seo.render_hub_page(slug, template.group_by_date(feed())[0]))


class OnMusicToo(unittest.TestCase):
    """/music/ lists concerts; a DJ party is on /dance-parties/ only."""

    def party(self, name, venue, hour=23, category="music", genre=""):
        return D.only_a_dj_party({"name": name, "venue": venue, "category": category, "genre": genre,
                                          "_time": datetime(2026, 12, 26, hour, tzinfo=EASTERN)})

    def test_dj_parties_leave(self):
        for name, venue, genre in (("Y2K Dance Party", "Mehanata Bar", ""), ("R3HAB", "Marquee New York", "electronic"),
                                   ("Kancheli b2b 98dots All Night Long", "Signal", ""), ("Scott Grooves, A lana", "Public Records", "electronic")):
            self.assertTrue(self.party(name, venue, genre=genre), name)
        self.assertTrue(self.party("Slate Fridays", "Somewhere", category="clubbing"))

    def test_concerts_stay(self):
        for name, venue, genre in (("Ian Asher", "Terminal 5", "electronic"), ("Polo & Pan", "Knockdown Center", "electronic"),
                                   ("The Warped Tour Band", "Brooklyn Bowl", "electronic"), ("Plum in the Pit Tour", "Baby's All Right", "")):
            self.assertFalse(self.party(name, venue, 22, genre=genre), name)
        self.assertFalse(self.party("Live Salsa Orchestra & Latin Dance Party", "S.O.B.'s", category="clubbing"))
        self.assertFalse(self.party("Reservoir, Slow Loris", "Freda - Basement", 19))

    def test_headliners_are_on_both(self):
        show = lambda name, venue="Marquee New York", price="$75", genre="electronic", day=2: party(  # noqa: E731
            name, venue, at(day, 23), "music", price=price, genre=genre)
        aoki, small, theme = show("Steve Aoki"), show("Nicole Moudaber", "Pacha New York", "$42.44"), show("Y2K Party: New Year's Eve", "S.O.B.'s", "$35")
        cheap, unnamed = show("Some Local DJ", "Le Bain", "$10"), show("New Year's Eve at Good Company", "Good Company", "$249")
        weekly = [show("Marquee Fridays Resident", day=2 + 7 * i) for i in range(3)]
        test = D.headliner_test([aoki, small, theme, cheap, unnamed, *weekly])
        self.assertTrue(test(aoki) and test(small))
        for e in (theme, cheap, unnamed, weekly[0]):
            self.assertFalse(test(e), e["name"])

    def test_a_headliner_on_every_page_it_belongs_to(self):
        f = feed()
        for name, venue in (("Steve Aoki", "Marquee New York"), ("Ian Asher", "Terminal 5")):
            f[0]["events"].append({"name": name, "venue": venue, "address": "New York, NY 10001", "date": at(4, 23).isoformat(),
                                   "category": "music", "genre": "electronic", "price": "$75", "url": "https://x.test/" + name[:3]})
        dated = template.group_by_date(f)[0]
        for slug in ("music", "dance-parties", "edm"):
            names = {e["name"] for e in seo.hub_events(seo.HUBS[slug], dated)}
            self.assertLessEqual({"Steve Aoki", "Ian Asher"}, names, slug)

    def test_the_music_page(self):
        dated = template.group_by_date(feed())[0]
        on_music = {e["name"] for e in seo.hub_events(seo.HUBS["music"], dated)}
        self.assertNotIn("Infra Techno Night", on_music)


class PageInBrowser(unittest.TestCase):
    """Drives the page in headless Chrome (tests/browser/dance_page.mjs). Skipped without node or Chrome."""

    def test_filters_month_map_and_panel(self):
        from test_hub_filters_browser import ROOT, _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            for folder, events in (("dance-parties", feed()), ("busy", busy_night())):
                info = {}
                html = seo.render_hub_page("dance-parties", template.group_by_date(events)[0], info_out=info)
                os.makedirs(os.path.join(d, folder))
                for name, content in {"index.html": html, **info["files"]}.items():
                    with open(os.path.join(d, folder, name), "w", encoding="utf-8") as f:
                        f.write(content)
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = run_page([node, os.path.join(ROOT, "tests", "browser", "dance_page.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/dance-parties/", str(_free_port())],
                                      capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        wide, phone = res["wide"], res["phone"]
        techno, latin, soca = "Infra Techno Night", "Reggaeton Rooftop Party 21+", "Soca Day Party"
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual(wide["initial"], [techno, latin, soca], res)
        self.assertIn("3 parties", wide["count"], res)
        self.assertEqual(wide["late6"], ["Open until 9 AM"], res)
        # Near me (Bushwick): closest first inside each night, a distance on each row, nothing in the address
        self.assertEqual(sorted(wide["near"]), sorted([techno, latin, soca]), res)
        first_night = [float(m.split()[0]) for m in wide["miles"][:2]]
        self.assertEqual(first_night, sorted(first_night), res)
        self.assertGreaterEqual(len(wide["miles"]), 2, res)
        self.assertEqual((wide["nearHash"], wide["nearOff"]), ("", 0), res)
        self.assertEqual((wide["search"], wide["hash"]), ([techno], "#when=all&q=nowadays"), res)
        self.assertEqual(wide["reset"], [techno, latin, soca], res)
        self.assertEqual((wide["techno"], wide["free"], wide["late"], wide["venue"]), ([techno], [latin], [techno], [techno]), res)
        self.assertEqual(wide["tags"], ["Techno", "Free"], res)
        self.assertEqual((wide["untagged"], wide["noTags"]), ([techno], True), res)
        self.assertEqual(wide["dates"], ["Next 7 days"], res)
        self.assertEqual((wide["oneMenu"], wide["escaped"]), (1, 0), res)
        self.assertEqual((wide["monthDays"], wide["day"], wide["view"]), (2, [techno, latin], "list"), res)
        self.assertIn(techno, wide["panel"], res)
        self.assertLessEqual(wide["overflow"], 0, res)
        self.assertEqual((phone["view"], phone["map"], phone["list"], phone["wide"]), ("map", True, False, []), res)
        self.assertLessEqual(phone["overflow"], 0, res)
        if phone["mapUp"]:   # no map without a way to load its script
            self.assertGreaterEqual(phone["pins"], 1, res)   # two venues close together can share one
        self.assertEqual(res["sheet"], {"zoomSafe": True, "open": True, "menus": 2, "show": "Show 1 party", "stays": True, "shut": True,
                                        "free": [latin], "button": "Filters (1)", "hash": "#free=1", "panel": True}, res)
        busy = res["busy"]
        self.assertRegex(busy["mapNote"], r"^\w+, \w+ \d+: \d+ venues? on the map", res)   # one night, not "to" the next
        busy.pop("mapNote", None)
        self.assertEqual(busy, {"when": "Tonight", "rows": 30, "hash": "", "firstOnScreen": True, "barStays": True, "all": 40,
                                "more": "See tomorrow's parties", "next": "Tomorrow", "nextRows": 2, "backUp": True,
                                "onMap": True, "stays": "map", "filters": "Filters", "inHead": True, "sort": "Near me", "back": "Time"}, res)


class QuietMap(unittest.TestCase):
    """The quiet map (base_map.py) is on trial on /dance-parties/ alone; the pages for one scene keep the map they had."""

    def page(self, slug):
        info = {}
        return seo.render_hub_page(slug, template.group_by_date(feed())[0], info_out=info), info["files"]

    def test_only_the_main_page_has_it(self):
        html, files = self.page("dance-parties")
        self.assertIn(" data-quiet-map", html.split('id="dp"', 1)[1][:300])
        self.assertNotIn("leaflet.js", html.split("</head>")[0])   # the backup loads when it's needed
        self.assertIn("tiles.openfreemap.org", files["map.js"])
        self.assertNotRegex(files["map.js"], r"__[A-Z]+__")
        edm, _ = self.page("edm")
        self.assertNotIn(" data-quiet-map", edm.split('id="dp"', 1)[1][:300])
        self.assertIn("leaflet.js", edm.split("</head>")[0])

    def test_map_and_backup_in_a_browser(self):
        from test_hub_filters_browser import ROOT, _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        html, files = self.page("dance-parties")
        with tempfile.TemporaryDirectory() as d:
            for name, content in {"index.html": html, **files}.items():
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(content)
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                for mode in ("ok", "nostyle", "notiles"):
                    with self.subTest(mode):
                        proc = run_page([node, os.path.join(ROOT, "tests", "browser", "quiet_map.mjs"), chrome, f"http://127.0.0.1:{httpd.server_address[1]}/",
                                         str(_free_port()), mode], capture_output=True, text=True, timeout=90)
                        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                        res = json.loads(proc.stdout.strip().splitlines()[-1])
                        if not res["engine"]:
                            self.skipTest("the map scripts could not be reached from here")
                        self.assertTrue(res["up"], res)
                        self.assertEqual((res["engine"], res["maps"]), ("gl" if mode == "ok" and res["webgl"] else "leaflet", 1), res)
                        self.assertGreaterEqual(res["pins"], 1, res)
                        # Pointing at a party names its venue on the map; an arrow follows the name when it's out of view
                        self.assertEqual(res["named"].rstrip("➜"), res["venue"], res)
                        self.assertEqual((res["after"], res["pageErrors"]), (["", 0], []), res)
                        self.assertTrue(res.get("popup", True), res)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
