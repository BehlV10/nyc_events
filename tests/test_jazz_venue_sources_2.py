"""Second round of jazz rooms read from their own calendars (Winnie's, Five Spot, Cellar Dog), and
the guide's copies of their shows folding into the club's card."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import venues_geo as G  # noqa: E402
from test_jazz_venue_sources import _cards, _day, _resp, _utc  # noqa: E402


def _source(name):
    return next(v for v in S.VENUES if v["name"] == name)


# --- Winnie's Jazz Club: The Events Calendar API (trimmed) ------------------------------------

def _winnies_api(d):
    return {"events": [
        {"title": "Charlie Roman &#038; The Glad Rags", "start_date": f"{d.isoformat()} 19:30:00",
         "end_date": f"{d.isoformat()} 22:30:00", "url": "https://winniesjazzclub.com/event/charlie-roman-the-glad-rags/",
         "cost": "", "venue": [], "description": "<p>Doors open: 4PM<br />\nLive Music: 7:30PM</p>"},
    ], "total": 1, "total_pages": 1}


class WinniesJazzClub(unittest.TestCase):
    def test_club_name_and_address_filled_in(self):
        d = _day()
        v = _source("Winnie's Jazz Club (own calendar)")
        with mock.patch.object(S._SESSION, "get", return_value=_resp(data=_winnies_api(d))):
            evs = v["scraper"](v["url"], v["ua"], **v["kwargs"])
        self.assertEqual(len(evs), 1)
        e = evs[0]
        self.assertEqual(e["name"], "Charlie Roman & The Glad Rags")
        self.assertEqual(e["date"], _utc(d, 19, 30))
        self.assertEqual(e["venue"], "Winnie's Jazz Club")
        self.assertEqual(e["address"], "63 W 38th St, New York, NY 10018")
        self.assertEqual(e["category"], "music")
        self.assertEqual(e["url"], "https://winniesjazzclub.com/event/charlie-roman-the-glad-rags/")


# --- Five Spot Jazz: Squarespace text blocks (trimmed from /upcomingshows) --------------------

def _five_spot_page(monday, tue, wed):
    """monday: a coming Monday; tue/wed: later dates with dated shows."""
    nxt = monday + timedelta(days=7)
    fmt = lambda d: f"{d.strftime('%b').upper()} {d.day:02d} ({d.strftime('%a').upper()}.)"
    resy = "https://resy.com/cities/new-york-ny/venues/five-spot-jazz?date={}&amp;seats=2"
    return f"""<html><body><main>
<h1>UPCOMING SHOWS</h1>
<p><strong>EVERY MONDAY [JIHEE HEO] </strong>w/ Jam Session</p>
<p><strong>{monday.strftime('%b')} {monday.day}: 8:00 PM – 10:30 PM | Starting {nxt.strftime('%b')} {nxt.day}: 7:00 PM – 10:00 PM</strong></p>
<p><strong>Jihee Heo </strong>🔗 <a href="https://www.jiheeheomusic.com/">WEBSITE</a></p>
<h4>Monday Special: No Music Charge!</h4>
<a href="{resy.format('2025-10-12')}">RESV.</a>
<p>{fmt(tue)} [MARCELLO CARDILLO QUINTET]</p>
<p>Marcello Cardillo - Drums 🔗 <a href="https://example.com/">Web</a></p>
<p>8PM-10PM  (Doors Open: 5:30PM)</p>
<a href="{resy.format(tue.isoformat())}">RESV.</a>
<p>{fmt(wed)} [JUAN CHIAVASSA 'Three on Three' Album Release Show]</p>
<p>Juan Chiavassa - Drums</p>
<p>8:30PM-10PM  (Doors Open: 5:30PM)</p>
<a href="{resy.format(wed.isoformat())}">RESV.</a>
</main></body></html>"""


class FiveSpotJazz(unittest.TestCase):
    def _run(self):
        today = datetime.now(S.EASTERN).date()
        monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
        tue, wed = monday + timedelta(days=8), monday + timedelta(days=9)
        soup = BeautifulSoup(_five_spot_page(monday, tue, wed), "html.parser")
        with mock.patch.object(S, "fetch_soup", return_value=soup):
            evs = S.scrape_five_spot("https://www.fivespotjazz.com/upcomingshows", S.UA_CHROME, venue="Five Spot Jazz", address="231 E 9th St, New York, NY 10003")
        return monday, tue, wed, evs

    def test_dated_shows(self):
        monday, tue, wed, evs = self._run()
        by_name = {e["name"]: e for e in evs}
        e = by_name["Marcello Cardillo Quintet"]
        self.assertEqual(e["date"], _utc(tue, 20))
        self.assertEqual(e["url"], f"https://resy.com/cities/new-york-ny/venues/five-spot-jazz?date={tue.isoformat()}&seats=2")
        self.assertEqual(e["venue"], "Five Spot Jazz")
        self.assertEqual(e["address"], "231 E 9th St, New York, NY 10003")
        e = by_name["Juan Chiavassa 'Three on Three' Album Release Show"]
        self.assertEqual(e["date"], _utc(wed, 20, 30))

    def test_weekly_residency_follows_its_times(self):
        monday, tue, wed, evs = self._run()
        jam = sorted(e["date"] for e in evs if e["name"] == "Jihee Heo w/ Jam Session")
        # the first Monday at 8 PM, the next one ("Starting …") at 7 PM; none after the last dated show
        self.assertEqual(jam, [_utc(monday, 20), _utc(monday + timedelta(days=7), 19)])

    def test_year_rolls_over(self):
        today = datetime(2026, 12, 20).date()
        self.assertEqual(S._five_spot_date("JAN", "05", today).isoformat(), "2027-01-05")
        self.assertEqual(S._five_spot_date("Dec", "28", today).isoformat(), "2026-12-28")


# --- Cellar Dog: the Squarespace jazz calendar ------------------------------------------------

class CellarDog(unittest.TestCase):
    def test_squarespace_calendar(self):
        d = _day()
        start = datetime(d.year, d.month, d.day, 19, tzinfo=S.EASTERN)
        page = f'''<article class="eventlist-event eventlist-event--upcoming">
            <a class="eventlist-title-link" href="/calendar-link/tardo-hammer-trio-5">Tardo Hammer Trio</a>
            <time class="event-date" datetime="{d}">{d}</time><time class="event-time-localized-start">7:00 PM</time>
            <div class="eventlist-description"></div></article>'''
        v = _source("Cellar Dog (jazz calendar)")
        with mock.patch.object(S._SESSION, "get", return_value=_resp(text=page)):
            evs = v["scraper"](v["url"], v["ua"], **v["kwargs"])
        self.assertEqual([(e["name"], e["date"], e["url"], e["venue"]) for e in evs],
                         [("Tardo Hammer Trio", start.astimezone(timezone.utc).isoformat(),
                           "https://www.cellardog.net/calendar-link/tardo-hammer-trio-5", "Cellar Dog")])


class Registration(unittest.TestCase):
    def test_sources_registered(self):
        for name, fn in (("Winnie's Jazz Club (own calendar)", S.scrape_winnies_jazz),
                         ("Cellar Dog (jazz calendar)", S.scrape_squarespace_listing)):
            self.assertIs(_source(name)["scraper"], fn)
        # Dec 31, 2026: taken off, its calendar moved to one that refuses scripts (source_health.py)
        self.assertFalse([v["name"] for v in S.VENUES if v["name"].startswith("Five Spot")])

    def test_pins(self):
        for name in ("winnie's jazz bar", "winnie's jazz club"):
            self.assertEqual(G.VENUE_COORDINATES[name][4], "Winnie's Jazz Club")
        # Five Spot moved from Williamsburg to the East Village
        self.assertEqual(G.VENUE_COORDINATES["five spot jazz"][2], "East Village")

    def test_set_clock_reads_bare_hours(self):
        self.assertEqual(S._set_clock("8PM-10PM (Doors Open: 5:30PM)"), (20, 0))
        self.assertEqual(S._set_clock("7:30 PM & 9:00 PM"), (19, 30))


# --- Hot House copies fold into the club's card ------------------------------------------------

class GuideCopiesFold(unittest.TestCase):
    def _cards(self, guide_name, guide_venue, own_source, own_venue, own_name, own_url, hour=19, minute=30):
        d = _day(3)
        guide = {"venue": "Hot House Jazz Guide", "url": "https://www.hothousejazz.com/calendar", "events": [
            {"name": guide_name, "venue": guide_venue, "date": _utc(d, hour, minute), "category": "music",
             "url": "https://www.hothousejazz.com/event_detail/183860"}]}
        own = {"venue": own_source, "url": own_url, "events": [
            {"name": own_name, "venue": own_venue, "date": _utc(d, hour, minute), "category": "music", "url": own_url}]}
        return [_cards([guide, own]), _cards([own, guide])]

    def _check_one(self, results, host):
        for cards in results:
            self.assertEqual(len(cards), 1, [c["name"] for c in cards])
            self.assertIn(host, cards[0]["url"])

    def test_winnies_live_music_placeholder(self):
        self._check_one(self._cards("Live Music", "Winnie's Jazz Bar", "Winnie's Jazz Club (own calendar)", "Winnie's Jazz Club",
                                    "Pete Caldera", "https://winniesjazzclub.com/event/pete-caldera-3/"), "winniesjazzclub.com")

    def test_five_spot(self):
        self._check_one(self._cards("Marcello Cardillo Quintet", "Five Spot Jazz", "Five Spot Jazz (own calendar)", "Five Spot Jazz",
                                    "Marcello Cardillo Quintet",
                                    "https://resy.com/cities/new-york-ny/venues/five-spot-jazz?date=2026-11-24&seats=2", hour=20, minute=0),
                        "resy.com")

    def test_cellar_dog(self):
        self._check_one(self._cards("Tardo Hammer Trio", "Cellar Dog NY", "Cellar Dog (jazz calendar)", "Cellar Dog",
                                    "Tardo Hammer Trio", "https://www.cellardog.net/calendar-link/tardo-hammer-trio-5", hour=19, minute=0),
                        "cellardog.net")

    def test_placeholder_stays_apart_from_another_hour(self):
        d = _day(3)
        guide = {"venue": "Hot House Jazz Guide", "url": "https://www.hothousejazz.com/calendar", "events": [
            {"name": "Live Music", "venue": "Winnie's Jazz Bar", "date": _utc(d, 19, 30), "category": "music",
             "url": "https://www.hothousejazz.com/event_detail/1"}]}
        own = {"venue": "Winnie's Jazz Club (own calendar)", "url": "https://winniesjazzclub.com/", "events": [
            {"name": "Pete Caldera", "venue": "Winnie's Jazz Club", "date": _utc(d, 23), "category": "music",
             "url": "https://winniesjazzclub.com/event/pete-caldera-3/"}]}
        self.assertEqual(len(_cards([guide, own])), 2)

    def test_placeholder_does_not_fold_into_another_jazz_club(self):
        d = _day(3)
        guide = {"venue": "Hot House Jazz Guide", "url": "https://www.hothousejazz.com/calendar", "events": [
            {"name": "Live Music", "venue": "Winnie's Jazz Bar", "date": _utc(d, 19, 30), "category": "music",
             "url": "https://www.hothousejazz.com/event_detail/1"}]}
        other = {"venue": "The Pocket Jazz Club (own calendar)", "url": "https://thepocketnyc.com/", "events": [
            {"name": "Some Trio", "venue": "The Pocket Jazz Club", "date": _utc(d, 19, 30), "category": "music",
             "url": "https://thepocketnyc.com/event/some-trio/"}]}
        self.assertEqual(len(_cards([guide, other])), 2)


if __name__ == "__main__":
    unittest.main()
