"""Bay Area farmers markets read from their operators' own pages (sf_farmers_markets)."""

import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sf_farmers_markets as F
import sf_scrapers

TODAY = date(2026, 12, 21)

AIM_DIRECTORY = """<h4>2026 Holiday Hours</h4><p>Thursday Marin Farmers Market: Open Wednesday, December 23 Closed Thursday,
December 24 Open Thursday, December 31 Grand Lake Farmers Market: Closed Saturday, December 26 Hayward Farmers Market: Closed
Saturday, December 26 The Rollin’ Root: Closed Thursday, December 24 Open Thursday, December 31 All other markets will operate
standard hours.</p><p>East Bay Farmers Markets</p><p>Grand Lake Farmers Market Every Saturday, 9am - 2pm Thursday Marin Farmers Market
Sunday Marin Farmers Market Every Sunday, 8am - 1pm Clement St. Farmers Market Every Sunday, 9am - 2pm</p>"""
AIM_PAGES = {
    "clement-st": "Hours: Every Sunday, 9am - 2pm, rain or shine Location: 244 Clement St., San Francisco",
    "grand-lake": "Grand Lake Farmers Market will be CLOSED December 26. Hours: Every Saturday, 9am - 2pm, rain or shine Location: Splash Pad Park, Oakland",
    "sunday-marin": "Hours: Every Sunday, 8am - 1pm, rain or shine Location: Marin County Civic Center",
    "thursday-marin": "No market on Thursday, December 24. Hours: Every Thursday, 8am - 1pm, rain or shine Location: Marin County Civic Center",
}
UVFM_UPDATES = """2026 MARKET CALENDAR OPEN: All Saturday + Sunday Markets are OPEN the weekend of 2026 Christmas and 2027 New Years.
Closed: Old Oakland Fri Dec 25, 2026 - Christmas Day Fri Jan 1, 2027 - New Year’s Day 2027 MARKET CALENDAR The California Ave, Palo Alto,
Temescal, and Montclair Markets have No closure dates scheduled for 2027. CLOSED / CERRADO Campbell closed: Sun May 16, 2027 : Campbell’s
Boogie Music Festival Sun Oct 17, 2027 : Campbell’s Oktoberfest Sunnyvale closed: Sat June 5, 2027 : Sunnyvale’s Art and Wine Faire
San Carlos closed: Sun Oct 10, 2027 : The San Carlos Art and Wine Faire Any date that is not listed - is OPEN."""
BERKELEY = """Downtown Berkeley Saturday: 10:00 AM - 2:30 PM Center St & Martin Luther King Jr. Way Current Vendors our markets will be
closed the following days in 2026: Thursday, November 26th. Thursday, December 24th. Saturday, December 26th. Tuesday, December 29th.
Thursday, December 31st. Saturday, January 2nd (2027). Can I apply to sell at the markets?"""


def when(events, name=None):
    return [datetime.fromisoformat(e["date"]).astimezone(F.PACIFIC).strftime("%m-%d %H:%M")
            for e in events if not name or name in e["name"]]


def card(title, kind, on):
    return f"<article><h2>{title}</h2><p><small>{kind}</small></p><p>{on}, 10:00 am - 2:00 pm</p></article>"


class MarketCase(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(F, "_today", return_value=TODAY)
        p.start()
        self.addCleanup(p.stop)

    def run_with(self, scrape, url, pages):
        """pages: {end of a page's address: its text}."""
        def get(u, ua):
            return f"<p>{next(t for k, t in pages.items() if u.rstrip('/').endswith(k))}</p>"
        with mock.patch.object(F, "_get", side_effect=get):
            return scrape(url, "ua")


class TestDates(unittest.TestCase):
    def test_years_and_weekdays(self):
        self.assertEqual(F.dates_in("Saturday, January 2nd (2027)", TODAY), {date(2027, 1, 2)})
        self.assertEqual(F.dates_in("December 26 and Jan 2", TODAY), {date(2026, 12, 26), date(2027, 1, 2)})
        self.assertEqual(F.dates_in("Friday, December 26", TODAY), set())   # last year's notice
        self.assertEqual(F.dates_in("Thursday, November 26, 2026", TODAY), set())   # past

    def test_closed_notices(self):
        self.assertEqual(F.closed_dates("will be CLOSED December 26. No market on Thursday, December 24. Open December 31", TODAY),
                         {date(2026, 12, 24), date(2026, 12, 26)})


class TestAim(MarketCase):
    def test_holiday_hours_close_and_move_markets(self):
        ev = self.run_with(F.scrape_aim_markets, F._AIM + "farmers-markets", {"farmers-markets": AIM_DIRECTORY, **AIM_PAGES})
        self.assertEqual(when(ev, "Thursday Marin"), ["12-23 08:00", "12-31 08:00", "01-07 08:00", "01-14 08:00"])
        self.assertEqual(when(ev, "Grand Lake"), ["01-02 09:00", "01-09 09:00", "01-16 09:00"])
        self.assertEqual(when(ev, "Clement"), ["12-27 09:00", "01-03 09:00", "01-10 09:00", "01-17 09:00"])
        self.assertEqual(when(ev, "Sunday Marin")[0], "12-27 08:00")
        self.assertEqual({e["address"] for e in ev if "Thursday" in e["name"]}, {"10 Avenue of the Flags, San Rafael, CA 94903"})

    def test_no_holiday_box_and_a_market_that_moved(self):
        self.assertEqual(F.parse_aim_holidays("East Bay Farmers Markets Every Sunday", TODAY), {})
        pages = {**AIM_PAGES, "clement-st": "Hours: Every Sunday, 9am - 2pm Location: 500 Geary Blvd"}
        ev = self.run_with(F.scrape_aim_markets, F._AIM + "farmers-markets", {"farmers-markets": AIM_DIRECTORY, **pages})
        self.assertEqual(when(ev, "Clement"), [])
        self.assertTrue(when(ev, "Grand Lake"))


class TestFortMason(MarketCase):
    PAGE = "Time Every Sunday, 9:30 am to 1:30 pm Location Fort Mason Center, Marina Blvd, San Francisco"

    def test_time_and_dated_closures(self):
        events = ("OPEN 12/27- Fort Mason Center Farmers' Market Sunday, December 27, 2026 View Event "
                  "CLOSED 1/3- Los Gatos Farmers' Market Sunday, January 3, 2027 View Event "
                  "CLOSED 1/10- Fort Mason Center Farmers’ Market Sunday, January 10, 2027 View Event")
        ev = self.run_with(F.scrape_fort_mason_market, F.FORT_MASON["page"], {"fort-mason-center-farmers-market": self.PAGE, "events": events})
        self.assertEqual(when(ev), ["12-27 09:30", "01-03 09:30", "01-17 09:30"])
        self.assertEqual(datetime.fromisoformat(ev[0]["end"]).astimezone(F.PACIFIC).strftime("%H:%M"), "13:30")

    def test_an_unreadable_calendar_is_an_error(self):
        with self.assertRaises(ValueError):
            self.run_with(F.scrape_fort_mason_market, F.FORT_MASON["page"],
                          {"fort-mason-center-farmers-market": self.PAGE, "events": "Page not found"})


class TestFoodwise(MarketCase):
    CALENDAR = (card("Ferry Plaza Farmers Market Closed", "Market Closure, Ferry Plaza", "Thursday, December 24, 2026")
                + card("Ferry Plaza Farmers Market Closed", "Market Closure, Ferry Plaza", "Thursday, December 31, 2026")
                + card("Pop-Ups on the Plaza", "Market Happening, Ferry Plaza", "Saturday, January 9, 2027"))
    WEEK = ("Market Updates Alemany Farmers Market: Saturday, 7am-2pm | January 2 CLOSED due to storms "
            "Ferry Plaza Farmers Market: Thursday, 10am-2pm | December 24 CLOSED FOR CHRISTMAS EVE. We’ll be back Saturday, December 26!")

    def test_closures_belong_to_the_market_they_name(self):
        week = F._text(self.WEEK)
        self.assertEqual(F.parse_foodwise_closures(self.CALENDAR, week, "Ferry Plaza", TODAY), {date(2026, 12, 24), date(2026, 12, 31)})
        self.assertEqual(F.parse_foodwise_closures(self.CALENDAR, week, "Alemany", TODAY), {date(2027, 1, 2)})

    def test_alemany_opens_at_seven(self):
        ev = self.run_with(F.scrape_alemany_market, F.ALEMANY["page"], {
            "alemany-farmers-market": "100 Alemany Boulevard, San Francisco Alemany Farmers Market: Saturday 7 am – 2 pm |",
            "events": self.CALENDAR, "this-weeks-picks": self.WEEK})
        self.assertEqual(when(ev), ["12-26 07:00", "01-09 07:00", "01-16 07:00"])

    def test_ferry_plaza_drops_its_closed_days(self):
        listed = [{"date": f"{d}T18:00:00+00:00"} for d in ("2026-12-22", "2026-12-24", "2026-12-26", "2026-12-31")]
        with mock.patch.object(F, "scrape_verified_venue_page", return_value=listed):
            ev = self.run_with(F.scrape_ferry_plaza_market, "u", {"events": self.CALENDAR, "this-weeks-picks": self.WEEK})
        self.assertEqual([e["date"][:10] for e in ev], ["2026-12-22", "2026-12-26"])


class TestUvfm(MarketCase):
    PAGES = {"updates": UVFM_UPDATES,
             "temescal-sunday": "SUNDAYS, 9AM - 1PM. Open weekly LOCATION: North Oakland DMV 5300 Claremont Ave, Oakland",
             "palo-alto-sundays": "SUNDAYS, 9AM - 1PM Open weekly Location: California Avenue, at El Camino in Palo Alto",
             "campbell-sundays": "Campbell Farmers Market 9am - 1pm every Sunday LOCATION: Along E. Campbell Ave., between Central Ave and 3rd street"}

    def test_calendar_closures_per_market(self):
        text = F._text(UVFM_UPDATES)
        self.assertEqual(F.parse_uvfm_closures(text, "Campbell", TODAY), {date(2027, 5, 16), date(2027, 10, 17)})
        self.assertEqual(F.parse_uvfm_closures(text, "Old Oakland", TODAY), {date(2026, 12, 25), date(2027, 1, 1)})
        self.assertEqual(F.parse_uvfm_closures(text, "Temescal", TODAY), set())
        both = "2027 MARKET CALENDAR Closed: Temescal and Montclair Sun Dec 26, 2027 - Holiday Campbell Sun Jan 2, 2028"
        self.assertEqual(F.parse_uvfm_closures(both, "Temescal", TODAY), {date(2027, 12, 26)})

    def test_open_through_the_holidays(self):
        ev = self.run_with(F.scrape_uvfm_markets, F._UVFM + "updates", self.PAGES)
        for name in ("Temescal", "California Ave", "Campbell"):
            self.assertEqual(when(ev, name), ["12-27 09:00", "01-03 09:00", "01-10 09:00", "01-17 09:00"])


class TestBerkeley(MarketCase):
    def test_holiday_closures(self):
        ev = self.run_with(F.scrape_berkeley_market, F.BERKELEY["page"], {"berkeley-farmers-markets": BERKELEY})
        self.assertEqual(when(ev), ["01-09 10:00", "01-16 10:00"])

    def test_missing_list_of_closures_is_an_error(self):
        with self.assertRaises(ValueError):
            self.run_with(F.scrape_berkeley_market, F.BERKELEY["page"], {"berkeley-farmers-markets": BERKELEY.split("our markets")[0]})


class TestTypedTableIsGone(unittest.TestCase):
    def test_sources(self):
        self.assertFalse(hasattr(sf_scrapers, "_BAY_AREA_FARMERS_MARKETS"))
        names = [v["name"] for v in sf_scrapers.SF_VENUES]
        self.assertNotIn("Bay Area Farmers Markets", names)
        for s in F.SF_FARMERS_MARKET_SOURCES:
            self.assertEqual(names.count(s["name"]), 1)


if __name__ == "__main__":
    unittest.main()
