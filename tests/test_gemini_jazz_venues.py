"""Barbès and Close Up (Viewcy), Dizzy's Club (jazz.org JSON-LD), Fiction and Eris Evolution from
their own calendars, plus Winnie's ticketed shows from Turntable. Parsers come from Gemini's PR #152;
its duplicates of already-scraped venues were dropped."""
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




class ErisEvolution(unittest.TestCase):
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


class MidnightBlueScraper(unittest.TestCase):
    def test_discovers_carrd_and_parses_weekly_sets(self):
        today = datetime.now(scrapers.EASTERN).date()
        # Find next Wednesday so all Wed-Sat dates are in the future.
        days_to_wed = (2 - today.weekday()) % 7 or 7
        wed = today + timedelta(days=days_to_wed)
        sat = wed + timedelta(days=3)
        if wed.month == sat.month:
            range_str = f"{wed.strftime('%b')} {wed.day} - {sat.day}"
        else:
            range_str = f"{wed.strftime('%b')} {wed.day} - {sat.strftime('%b')} {sat.day}"

        home_html = '<html><body><a href="https://midnightblue-band-schedule.carrd.co/">Lineup</a></body></html>'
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
        self.assertEqual(by_name["Ryo Sasaki Quartet"]["url"], "https://midnightblue-band-schedule.carrd.co/")
        dt_ryo = datetime.fromisoformat(by_name["Ryo Sasaki Quartet"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_ryo.date(), dt_ryo.hour, dt_ryo.minute), (wed + timedelta(days=1), 21, 0))
        self.assertIn("9pm-9:45pm", by_name["Ryo Sasaki Quartet"]["description"])


class Registered(unittest.TestCase):
    def test_new_sources_registered_once(self):
        names = [v["name"] for v in scrapers.VENUES]
        expect = {"Barbès (own calendar)": scrapers.scrape_viewcy, "Close Up (own calendar)": scrapers.scrape_viewcy,
                  "Dizzy's Club (own calendar)": scrapers.scrape_jsonld,
                  "Fiction Bar/Cafe (own calendar)": scrapers.scrape_fiction_bk,
                  "Midnight Blue (own calendar)": scrapers.scrape_midnight_blue,
                  "Eris Evolution (own calendar)": scrapers.scrape_eris_evolution,
                  "Winnie's Jazz Club (Turntable tickets)": scrapers.scrape_turntable}
        by_name = {v["name"]: v for v in scrapers.VENUES}
        for name, fn in expect.items():
            self.assertEqual(names.count(name), 1, name)
            self.assertIs(by_name[name]["scraper"], fn, name)
        self.assertEqual(by_name["Barbès (own calendar)"]["kwargs"]["category"], "music")
        for venue, hood in (("Barbès", "Park Slope"), ("Close Up", "Lower East Side"), ("Dizzy's Club", "Columbus Circle"),
                            ("Fiction Bar/Cafe", "Williamsburg"), ("Midnight Blue", "Gramercy"),
                            ("Eris Evolution", "Williamsburg")):
            geo = venues_geo.resolve_event_geo({"venue": venue, "name": "Show"}) or {}
            self.assertIn(hood, str(geo), venue)
        self.assertEqual(scrapers.MUSIC_VENUE_ANCHORS.get("midnight blue"), "jazz_blues")

    def test_red_pavilion_stays_theater(self):
        import inspect
        self.assertEqual(inspect.signature(scrapers.scrape_viewcy).parameters["category"].default, "theater")


if __name__ == "__main__":
    unittest.main()
