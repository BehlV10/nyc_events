"""Tests for the 8 direct jazz club scrapers: Barbès, Close Up, Cellar Dog, Winnie's Jazz Bar,
Dizzy's Club, Five Spot Jazz, Fiction Bar/Cafe, and Midnight Blue."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import venues_geo  # noqa: E402


class ViewcyJazzClubs(unittest.TestCase):
    def test_scrape_viewcy_honors_category_and_strips_names(self):
        starts = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        payload = {
            "data": [{
                "name": "SLAVIC SOUL PARTY ",
                "url": "https://www.viewcy.com/event/slavic_soul_party",
                "tickets": [{"price": "22.90"}],
                "events": [{"starts_at": starts, "book_url": "https://www.viewcy.com/event/slavic_soul_party"}],
            }],
            "has_more": False,
        }
        resp = mock.Mock(ok=True, json=mock.Mock(return_value=payload))
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            evs = scrapers.scrape_viewcy(
                "https://www.viewcy.com/api/v1/schools/barbes/courses",
                scrapers.UA_CHROME,
                venue="Barbès",
                address="376 9th St, Brooklyn, NY 11215",
                category="music",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "SLAVIC SOUL PARTY")
        self.assertEqual(evs[0]["venue"], "Barbès")
        self.assertEqual(evs[0]["category"], "music")
        self.assertEqual(evs[0]["price"], "$22.90")


class FiveSpotScraper(unittest.TestCase):
    def test_parses_dated_and_weekly_monday_shows(self):
        today = datetime.now(scrapers.EASTERN).date()
        d1 = today + timedelta(days=2)
        d2 = today + timedelta(days=4)
        html = f"""
        <main>
          <h1>UPCOMING SHOWS</h1>
          <p>EVERY MONDAY [JIHEE HEO] w/ Jam Session</p>
          <p>8:00 PM – 10:30 PM</p>
          <h4>Monday Special: No Music Charge!</h4>
          <p>{d1.strftime('%b %d').upper()} ({d1.strftime('%a').upper()}.) [MARCELLO CARDILLO QUINTET]</p>
          <p>Marcello Cardillo - Drums</p>
          <p>8PM-10PM (Doors Open: 5:30PM)</p>
          <p>{d2.strftime('%b %d').upper()} ({d2.strftime('%a').upper()}.) [AKIKO AOKI QUINTET] ALBUM RELEASE</p>
          <p>7:30PM-9:30PM (Doors Open: 5:30PM)</p>
          <p>*Filming &amp; Photography Notice</p>
        </main>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_five_spot("https://www.fivespotjazz.com/upcomingshows", scrapers.UA_CHROME)
        names = [e["name"] for e in evs]
        self.assertIn("MARCELLO CARDILLO QUINTET", names)
        self.assertIn("AKIKO AOKI QUINTET ALBUM RELEASE", names)
        self.assertIn("JIHEE HEO w/ Jam Session", names)

        marcello = next(e for e in evs if e["name"] == "MARCELLO CARDILLO QUINTET")
        dt_m = datetime.fromisoformat(marcello["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_m.date(), dt_m.hour, dt_m.minute), (d1, 20, 0))
        self.assertEqual(marcello["venue"], "Five Spot Jazz")

        akiko = next(e for e in evs if e["name"] == "AKIKO AOKI QUINTET ALBUM RELEASE")
        dt_a = datetime.fromisoformat(akiko["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_a.date(), dt_a.hour, dt_a.minute), (d2, 19, 30))

        mondays = [e for e in evs if e["name"] == "JIHEE HEO w/ Jam Session"]
        self.assertGreaterEqual(len(mondays), 4)
        self.assertTrue(all(e["price"] == "Free" for e in mondays))
        self.assertTrue(all(datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).weekday() == 0 for e in mondays))


class FictionBkScraper(unittest.TestCase):
    def test_parses_canva_grid_and_skips_holidays(self):
        today = datetime.now(scrapers.EASTERN).date()
        # Pick two upcoming dates in the same month (next month if near month-end).
        if today.day <= 24:
            target_month_date = today
            d1, d2 = today.day + 1, today.day + 2
        else:
            first_next = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
            target_month_date = first_next
            d1, d2 = 2, 3

        page_html = (
            '<html><body><p>Sets at 9pm / Open Jam at 10:15pm | FREE admission / 2 drink minimum</p>'
            '<iframe src="https://www.canva.com/design/TEST123/abc/view?embed"></iframe></body></html>'
        )
        boot = {
            "nodes": [
                {"A": 50, "B": 100, "D": 300, "C": 40, "a": {"C": {"A": [f"{target_month_date.strftime('%B')}\n"]}}},
                {"A": 50, "B": 500, "D": 150, "C": 40, "a": {"C": {"A": [f"{target_month_date.year}\n"]}}},
                {"A": 120, "B": 100, "D": 200, "C": 30, "a": {"C": {"A": ["Monday\n"]}}},
                # Day d1 cell + band
                {"A": 200, "B": 100, "D": 220, "C": 35, "a": {"C": {"A": [f"{d1}\n"]}}},
                {"A": 280, "B": 105, "D": 220, "C": 35, "a": {"C": {"A": ["Mike Pfeifer Qrt\n"]}}},
                # Day d2 cell + holiday (should be skipped)
                {"A": 200, "B": 360, "D": 220, "C": 35, "a": {"C": {"A": [f"{d2}\n"]}}},
                {"A": 280, "B": 365, "D": 220, "C": 35, "a": {"C": {"A": ["HAPPY THANKSGIVING\n"]}}},
            ]
        }
        js_lit = json.dumps(boot).replace("\\", "\\\\").replace("'", "\\'")
        canva_html = f"<html><script>window['bootstrap'] = JSON.parse('{js_lit}');</script></html>"

        def fake_fetch(u, **_kw):
            return (200, canva_html) if "canva.com" in u else (200, page_html)

        with mock.patch.object(scrapers, "fetch_text", side_effect=fake_fetch):
            evs = scrapers.scrape_fiction_bk("https://fictionbk.com/jazz-calendar", scrapers.UA_CHROME)

        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Mike Pfeifer Qrt")
        self.assertEqual(evs[0]["price"], "Free")
        self.assertEqual(evs[0]["venue"], "Fiction Bar/Cafe")
        dt = datetime.fromisoformat(evs[0]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt.year, dt.month, dt.day, dt.hour, dt.minute),
                         (target_month_date.year, target_month_date.month, d1, 21, 0))


class MidnightBlueScraper(unittest.TestCase):
    def test_discovers_carrd_and_parses_weekly_sets(self):
        today = datetime.now(scrapers.EASTERN).date()
        # Find next Wednesday so all Wed-Sat dates are in the future
        days_to_wed = (2 - today.weekday()) % 7 or 7
        wed = today + timedelta(days=days_to_wed)
        sat = wed + timedelta(days=3)
        if wed.month == sat.month:
            range_str = f"{wed.strftime('%b')} {wed.day} - {sat.day}"
        else:
            range_str = f"{wed.strftime('%b')} {wed.day} - {sat.strftime('%b')} {sat.day}"

        home_html = '<html><body><a href="https://midnightblue-band-schedule.carrd.co/">VIEW THE LINE UP</a></body></html>'
        carrd_html = f"""
        <html><body>
          <section id="home-section">
            <p>{range_str}</p>
            <p>WEDNESDAY 6PM - 11PM Music fee $10</p>
            <p>THURSDAY to SATURDAY 6PM - 12:30AM Music fee $20</p>
          </section>
          <section id="mon-tue-section">
            <p>Monday / Tuesday</p><p>Regular Bar Service</p>
          </section>
          <section id="wed-section">
            <h2>Wednesday</h2>
            <p>7pm-7:45pm</p><p>8pm-8:45pm</p>
            <p>Mike Ledonne Groover Trio</p>
            <p>Tip on Venmo</p>
          </section>
          <section id="thu-section">
            <h2>Thursday</h2>
            <p>7pm-7:45pm</p><p>8pm-8:30pm</p>
            <p>Bill Wurtzel Trio</p>
            <p>9pm-9:45pm</p><p>10:15pm-11pm</p><p>11:15pm-Midnight</p>
            <p>Ryo Sasaki Quartet</p>
          </section>
        </body></html>
        """

        def fake_soup(u, **_kw):
            return scrapers.BeautifulSoup(carrd_html if "carrd.co" in u else home_html, "html.parser")

        with mock.patch.object(scrapers, "fetch_soup", side_effect=fake_soup):
            evs = scrapers.scrape_midnight_blue("https://www.midnightbluegramercy.com/", scrapers.UA_CHROME)

        self.assertEqual(len(evs), 3)
        by_name = {e["name"]: e for e in evs}
        self.assertEqual(set(by_name), {"Mike Ledonne Groover Trio", "Bill Wurtzel Trio", "Ryo Sasaki Quartet"})
        self.assertEqual(by_name["Mike Ledonne Groover Trio"]["price"], "$10")
        self.assertEqual(by_name["Bill Wurtzel Trio"]["price"], "$20")
        self.assertEqual(by_name["Ryo Sasaki Quartet"]["price"], "$20")
        dt_ryo = datetime.fromisoformat(by_name["Ryo Sasaki Quartet"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_ryo.date(), dt_ryo.hour, dt_ryo.minute), (wed + timedelta(days=1), 21, 0))
        self.assertIn("9pm-9:45pm", by_name["Ryo Sasaki Quartet"]["description"])


class AllEightJazzClubsRegistered(unittest.TestCase):
    def test_registered_with_geo_and_genre(self):
        expected = [
            ("Barbès (own calendar)", "Barbès", "Park Slope", "latin_global"),
            ("Close Up (own calendar)", "Close Up", "Lower East Side", "jazz_blues"),
            ("Cellar Dog (own calendar)", "Cellar Dog", "West Village", "jazz_blues"),
            ("Winnie's Jazz Bar (own calendar)", "Winnie's Jazz Bar", "Midtown", "jazz_blues"),
            ("Dizzy's Club (own calendar)", "Dizzy's Club", "Columbus Circle", "jazz_blues"),
            ("Five Spot Jazz (own calendar)", "Five Spot Jazz", "East Village", "jazz_blues"),
            ("Fiction Bar/Cafe (own calendar)", "Fiction Bar/Cafe", "Williamsburg", "jazz_blues"),
            ("Midnight Blue (own calendar)", "Midnight Blue", "Gramercy", "jazz_blues"),
        ]
        by_name = {v["name"]: v for v in scrapers.DIRECT_CALENDARS}
        for src_name, venue, neigh, genre in expected:
            self.assertIn(src_name, by_name)
            geo = venues_geo.resolve_event_geo({"venue": venue, "address": by_name[src_name]["kwargs"]["address"]})
            self.assertIsNotNone(geo, venue)
            self.assertEqual(geo["neighborhood"], neigh, venue)
            self.assertEqual(scrapers.MUSIC_VENUE_ANCHORS.get(venue.lower()), genre, venue)

        # Ensure Center for Fiction still resolves to Fort Greene, not Fiction Bar/Cafe in Williamsburg
        cff = venues_geo.resolve_event_geo({"venue": "The Center for Fiction"})
        self.assertEqual(cff["neighborhood"], "Fort Greene")


class DirectAggregatorReplacements(unittest.TestCase):
    def test_spothopper_events_parses_leading_zero_times(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=2)
        html = f"""
        <div class="events-holder">
          <section id="1">
            <h2>"Yakei" Album Release Show</h2>
            <p class="event-main-text event-day">{d1.strftime('%A %B')} {d1.day}th</p>
            <div class="event-info-text"><p>Erika Toda (g)</p><p>Kevin Du (p)</p></div>
            <p class="event-main-text event-time">06:30 PM - 08:30 PM</p>
          </section>
          <section id="2">
            <h2>Eden Ladin Quartet</h2>
            <p class="event-main-text event-day">{d1.strftime('%A %B')} {d1.day}th</p>
            <p class="event-main-text event-time">09:00 PM - 12:00 AM</p>
          </section>
        </div>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_spothopper_events(
                "https://ornithologyjazzclub.com/events", scrapers.UA_CHROME,
                venue="Ornithology Jazz Club", address="6 Suydam St, Brooklyn, NY 11221",
            )
        self.assertEqual(len(evs), 2)
        dt0 = datetime.fromisoformat(evs[0]["date"]).astimezone(scrapers.EASTERN)
        dt1 = datetime.fromisoformat(evs[1]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt0.date(), dt0.hour, dt0.minute), (d1, 18, 30))
        self.assertEqual((dt1.date(), dt1.hour, dt1.minute), (d1, 21, 0))
        self.assertIn("Erika Toda", evs[0]["description"])

    def test_bentobox_events(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=2)
        html = f"""
        <ul>
          <li class="card">
            <a class="card__btn" href="/event/sneak-thievery/">
              <h2 class="card__heading">{d1.strftime('%b')} {d1.day} | Sneak Thievery Orchestra</h2>
            </a>
          </li>
        </ul>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_bentobox_events(
                "https://www.therumhousenyc.com/events/", scrapers.UA_CHROME,
                venue="The Rum House", address="228 W 47th St, New York, NY 10036",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Sneak Thievery Orchestra")
        self.assertEqual(evs[0]["url"], "https://www.therumhousenyc.com/event/sneak-thievery/")
        dt = datetime.fromisoformat(evs[0]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt.date(), dt.hour, dt.minute), (d1, 20, 30))

    def test_eris_evolution_parses_comedy_music_and_skips_breaks(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=2)
        html = f"""
        <table><tr>
          <td class="event">
            <a href="/tickets/?event=home-teams">img</a>
            <b>{d1.strftime('%B')} {d1.day}th, {d1.year}</b>, 7:00 pm <font>[Comedy]</font><br/>
            <i>Home Teams</i>
          </td>
          <td class="event">
            <a href="/tickets/?event=flat-music">img</a>
            <b>{d1.strftime('%B')} {d1.day}th, {d1.year}</b>, 10:00 pm <font>[Music]</font><br/>
            <i>Flat: Back to 2017</i>
          </td>
          <td class="event">
            <a href="/tickets/?event=break">img</a>
            <b>{d1.strftime('%B')} {d1.day}th, {d1.year}</b>, 7:00 pm <font>[Comedy]</font><br/>
            <i>THANKSGIVING BREAK</i>
          </td>
        </tr></table>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_eris_evolution("https://www.erisevolution.com/events/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 2)
        by_name = {e["name"]: e for e in evs}
        self.assertEqual(by_name["Home Teams"]["category"], "comedy")
        self.assertEqual(by_name["Flat: Back to 2017"]["category"], "music")
        self.assertEqual(by_name["Home Teams"]["url"], "https://www.erisevolution.com/tickets/?event=home-teams")

    def test_nine_direct_replacements_registered_with_geo(self):
        expected = [
            ("Roxy Bar (own calendar)", "Roxy Bar", "Tribeca"),
            ("Arthur's Tavern (own calendar)", "Arthur's Tavern", "West Village"),
            ("Bar Bayeux (own calendar)", "Bar Bayeux", "Prospect Lefferts Gardens"),
            ("The Jazz Gallery (own calendar)", "The Jazz Gallery", "NoMad"),
            ("The Pocket Jazz Club (own calendar)", "The Pocket Jazz Club", "Midtown"),
            ("Ornithology Jazz Club (own calendar)", "Ornithology Jazz Club", "Bushwick"),
            ("Cafe Ornithology (own calendar)", "Cafe Ornithology", "Bushwick"),
            ("The Rum House (own calendar)", "The Rum House", "Theater District"),
            ("Eris Evolution (own calendar)", "Eris Evolution", "Williamsburg"),
        ]
        by_name = {v["name"]: v for v in scrapers.DIRECT_CALENDARS}
        for src_name, venue, neigh in expected:
            self.assertIn(src_name, by_name)
            geo = venues_geo.resolve_event_geo({"venue": venue, "address": by_name[src_name]["kwargs"]["address"]})
            self.assertIsNotNone(geo, venue)
            self.assertEqual(geo["neighborhood"], neigh, venue)


if __name__ == "__main__":
    unittest.main()
