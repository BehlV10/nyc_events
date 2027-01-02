"""Ads, museum shows repeated as daily events, and one night posted under many titles (listing_quality.py)."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import exhibitions  # noqa: E402
import scrapers  # noqa: E402
import template  # noqa: E402

DAY = datetime.now(scrapers.EASTERN).date() + timedelta(days=3)
ORG = "https://www.eventbrite.com/api/v3/organizers/1/events/"


def at(hour, minute=0, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=scrapers.EASTERN).isoformat()


def ev(name, when, **more):
    return {"name": name, "date": when, "url": f"https://example.com/{abs(hash((name, when)))}", **more}


def feed(source, *events, url="https://example.com/calendar", category="community"):
    return {"venue": source, "url": url, "default_category": category, "events": list(events)}


def listed(*feeds):
    dated, _, ongoing = template.group_by_date(list(feeds))
    return [e for _, evs in dated for e in evs], ongoing


def names(*feeds):
    return sorted(e["name"] for e in listed(*feeds)[0])


class LeftOut(unittest.TestCase):
    def test_paint_bar(self):
        self.assertEqual(names(feed("DoNYC Citywide", ev("Starry Nightfall", at(19), venue="Muse Paintbar - Tribeca"),
                                    ev("Kelli Baker", at(20), venue="The Bitter End", category="music"))), ["Kelli Baker"])

    def test_museum_shows_from_the_lincoln_square_calendar(self):
        bid = "Lincoln Square BID (Columbus Circle)"
        got = names(feed(bid,
                         ev("Nike: Form Follows Motion", at(8), venue="Museum of Arts and Design"),
                         ev("John Quidor: New York Stories", at(11), venue="The New York Historical"),
                         ev("Martha Graham: The Mother of Psychological Dance", at(11), venue="The New York Public Library for the Performing Arts",
                            about="This centennial exhibition traces the arc of her career"),
                         ev("Curator's Tour of Nike", at(14), venue="Museum of Arts and Design"),
                         ev("Dan Nimmer Trio", at(19), venue="Dizzy's Club", category="music")))
        self.assertEqual(got, ["Curator's Tour of Nike", "Dan Nimmer Trio"])

    def test_press_release_strip_club_and_ticket_bundle(self):
        got = names(feed("Dance/NYC Community Calendar", ev("Amanda Selwyn Dance Theatre Announces Fall 2026 Youth Programming", at(10), venue="Studio")),
                    feed("BuffBoyzz", ev("BuffBoyzz Gay Friendly Male Strip Clubs & Male Strippers New York City, NY", at(20), venue="BuffBoyzz")),
                    feed("Ticketmaster NYC", ev("Phish 4-Day Ticket (12/30-1/2) VALID ALL 4 DAYS, CANNOT SPLIT BY DAY", at(19), venue="Madison Square Garden"),
                         ev("Phish", at(19, 30), venue="Madison Square Garden", category="music")))
        self.assertEqual(got, ["Phish"])

    def test_nyu_keeps_what_is_open_to_the_public(self):
        rows = [("Women's Basketball", "NYU Athletics", ["Athletics", " Open to the Public"]), ("E-Board Meeting", "NYU Engage", None),
                ("Drop/Add Deadline", "Academic Calendar", [" Open to the Public"]), ("RA Session", "Residential Life", ["Students"])]
        when = f"{DAY.isoformat()} 22:00:00"
        data = {"data": [{"title": t, "group_title": g, "event_types": k, "date_utc": when, "url": "https://events.nyu.edu/1"} for t, g, k in rows]}
        page = SimpleNamespace(json=lambda: data, raise_for_status=lambda: None)
        with mock.patch.object(scrapers._SESSION, "get", return_value=page):
            self.assertEqual([e["name"] for e in scrapers.scrape_livewhale_json("https://events.nyu.edu/", "ua")], ["Women's Basketball"])


class Categories(unittest.TestCase):
    def _category(self, source, name, **more):
        return listed(feed(source, ev(name, at(14), **more)))[0][0]["category"]

    def test_an_age_note_does_not_make_a_kids_show(self):
        for name in ("The Book of Mormon (children under 5 will not be admitted)", "Imitation of Life (Appropriate for ages 12 and up)",
                     "Paranormal Activity (NY) - recommended for ages 15 and up; children under 5 are not permitted"):
            self.assertEqual(self._category("Ticketmaster NYC", name, venue="August Wilson Theatre-NY", category="family"), "theater", name)
        for name in ("Puppet Show (recommended for ages 3 and up)", "Story Time for children under 5"):
            self.assertEqual(self._category("Ticketmaster NYC", name, venue="The Theater Center", category="family"), "family", name)

    def test_clinics_by_age_are_for_kids(self):
        self.assertEqual(self._category("NYC Parks", "Jr. Knicks Basketball Clinic at Chelsea Recreation Center (Ages: 8-10)", venue="Gymnasium"), "family")

    def test_paid_classes(self):
        self.assertEqual(self._category("CourseHorse NYC Classes", "Craft Cocktail Making", venue="Speakeasy"), "services")
        self.assertEqual(self._category("AllEvents NYC", "Hands-On: Lasagna alla Bolognese", venue="Eataly NYC Downtown"), "services")
        self.assertNotEqual(self._category("AllEvents NYC", "Chef's Dinner: Florence", venue="Eataly NYC Flatiron"), "services")


class OneNight(unittest.TestCase):
    def test_one_mixer_per_start_time(self):
        room = {"venue": "VERSA (New York, NY)", "address": "218 West 35th Street, New York, NY 10001"}
        promoter = feed("EastWest Collective", ev("Entrepreneur Networking Event", at(19), **room), ev("AI x Wellness x Tech Mixer", at(19), **room),
                        ev("Singles Mixer: Stories", at(20), **room), ev("NYC Elite Social", at(20), **room), url=ORG)
        meetup = feed("Meetup group: x", ev("Exclusive Founders Mixer", at(19), venue="Versa Rooftop", address="218 W. 35th St, 5th Floor"))
        got = listed(promoter, meetup)[0]
        self.assertEqual(sorted(e["_time"].hour for e in got), [19, 20])

    def test_two_groups_at_one_bar_both_stay(self):
        bar = {"venue": "Stout NYC", "address": "60 East 41st Street, New York, NY"}
        self.assertEqual(len(names(feed("Meetup group: a", ev("Tech Networking Night", at(19), **bar)),
                                   feed("Meetup group: b", ev("Singles Mixer Over 40", at(19), **bar)))), 2)

    def test_translated_show_keeps_the_english_listing(self):
        room = {"venue": "62 William St, New York, NY", "address": "62 William St, New York, NY"}
        got = names(feed("HotSour Comedy", ev("Comedy Court | Night of Murder", at(19, 30), **room), ev("Drama Night: Death of a Tycoon | Live Courtroom Show", at(19, 30), **room),
                         ev("【Спектакль】 Комедийный суд", at(19, 30), **room), ev("¡Gran espectáculo en el tribunal!", at(19), **room), url=ORG))
        self.assertEqual(got, ["Comedy Court | Night of Murder"])

    def test_a_promoter_with_no_english_title_keeps_its_shows(self):
        room = {"venue": "62 William St", "address": "62 William St, New York, NY"}
        self.assertEqual(len(names(feed("Laugh", ev("中文脱口秀", at(19), **room), ev("开放麦之夜", at(20), **room), url=ORG))), 2)

    def test_grisly_pear_shows_share_a_card(self):
        mid = {"venue": "The Grisly Pear Midtown", "category": "comedy"}
        own = feed("The Grisly Pear Comedy Club", ev("7:30PM Comedy Show at The Grisly Pear Midtown", at(19, 30), price="$20", **mid),
                   ev("9:30PM Comedy Show at The Grisly Pear Midtown", at(21, 30), price="$20", **mid),
                   ev("11:00 PM Comedy Show at Grisly Pear Midtown", at(23), price="$20", **mid),
                   ev("Luck of The Draw: Casual Dart Tournament", at(12), price="$10", **mid), category="comedy")
        promo = feed("The Grisly Pear - Midtown", ev("FREE STAND UP COMEDY IN TIMES SQUARE", at(19, 30), price="$7.18", **mid), url=ORG, category="comedy")
        got = {e["name"]: e for e in listed(own, promo)[0]}
        self.assertEqual(len(got), 2, list(got))
        card = next(e for n, e in got.items() if "Dart" not in n)
        self.assertEqual([t.hour for t in card["_set_times"]], [21, 23])
        self.assertIn("also 9:30 PM, 11:00 PM", template._other_times_html(card))
        self.assertEqual(template.over_at(card).date(), DAY + timedelta(days=1))   # listed until the 11 PM show is over

    def test_merged_card_is_not_named_for_a_later_show(self):
        club = {"venue": "Grisly Pear", "category": "comedy"}
        got = names(feed("The Grisly Pear Comedy Club", ev("8PM Comedy Show at The Grisly Pear Greenwich Village", at(20), **club),
                         ev("Midnight Comedy Show at Grisly Pear Classic", at(23, 59), **club), category="comedy"))
        self.assertEqual(got, ["Comedy Show at The Grisly Pear Greenwich Village"])

    def test_free_ticket_promo_joins_the_show_it_sells(self):
        club = {"venue": "Broadway Comedy Club", "category": "comedy"}
        own = feed("Broadway Comedy Club (own)", ev("Stand Up In The Heart Of NYC", at(19), **club), category="comedy")
        promo = feed("Broadway Comedy Club", ev("Free Comedy Show Tickets! Saturday Night", at(19), **club), ev("Free Comedy Show Tickets! Late", at(22), **club),
                     url=ORG, category="comedy")
        self.assertEqual(names(own, promo), ["Free Comedy Show Tickets! Late", "Stand Up In The Heart Of NYC"])


class AfterMidnight(unittest.TestCase):
    def test_last_night_is_not_on_view_now(self):
        today = datetime.now(scrapers.EASTERN).date()
        past = today - timedelta(days=2)
        _, ongoing = listed(feed("NYC for FREE", ev("Polar Bear Plunge", at(11, day=past), venue="Coney Island"),
                                 ev("First Snow", at(11, day=past), venue="Genesis House", ends=(today + timedelta(days=40)).isoformat()),
                                 ev("Closed Show", at(11, day=past), venue="Shed", ends=(today - timedelta(days=1)).isoformat())))
        self.assertEqual([e["name"] for e in ongoing], ["First Snow"])
        self.assertTrue(template.format_when(ongoing[0]).startswith("thru "))

    def test_nyc_for_free_keeps_the_last_day(self):
        first, last = DAY, DAY + timedelta(days=30)
        says = "".join(f"<div>{d.strftime('%B')} {d.day}, {d.year}</div>" for d in (first, last))
        page = SimpleNamespace(text=f'<div class="w-dyn-item"><a href="/events/a"><h3>First Snow</h3>{says}<div>11:00 AM</div></a></div>',
                               raise_for_status=lambda: None)
        with mock.patch.object(scrapers._SESSION, "get", return_value=page):
            self.assertEqual(scrapers.scrape_nyc_for_free("https://www.nycforfree.co/events", "ua")[0]["ends"], last.isoformat())


class ExhibitionTitle(unittest.TestCase):
    def test_new_york_new_york(self):
        self.assertEqual(exhibitions._clean_title("New York, New York: The Hirschfeld Collection"), "New York, New York: The Hirschfeld Collection")
        self.assertEqual(exhibitions._clean_title("New York: Chelsea: Blue Paintings"), "Blue Paintings")


if __name__ == "__main__":
    unittest.main()
