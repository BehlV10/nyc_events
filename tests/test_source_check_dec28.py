"""Sources repaired in the weekly check of Dec 28, 2026, on trimmed copies of the real pages."""
import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import calendar_readers  # noqa: E402
import scrapers  # noqa: E402
import sf_scrapers  # noqa: E402
import tiny_cupboard as tc  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "source_check")


def page(name):
    with open(os.path.join(FIXTURES, name + ".html"), encoding="utf-8") as f:
        return f.read()


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 28, 12, 0, tzinfo=ZoneInfo("America/New_York")).astimezone(tz)


def local(event, zone):
    return datetime.fromisoformat(event["date"]).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


class SocietyLibrary(unittest.TestCase):
    def read(self, *pages):
        soups = [BeautifulSoup(p, "html.parser") for p in pages]
        with mock.patch.object(scrapers, "fetch_soup", side_effect=soups), mock.patch.object(scrapers.time, "sleep"), \
                mock.patch.object(scrapers, "datetime", FrozenDatetime):
            return scrapers.scrape_society_library("https://www.nysoclib.org/events", "ua")

    def test_the_day_is_the_events_and_not_when_its_page_was_edited(self):
        got = {e["name"].split(",")[0]: e for e in self.read(page("society_library"), "<p></p>")}
        self.assertEqual(sorted(got), ["Humanizing Healthcare Through Narrative Medicine", "Nathaniel Philbrick",
                                       "The Girl Who Turned into a Reindeer & Other Frosty Winter Tales", "Tour the Building with a Docent"])
        self.assertEqual(local(got["Tour the Building with a Docent"], "America/New_York"), "2027-01-02 14:00")
        self.assertEqual(local(got["Nathaniel Philbrick"], "America/New_York"), "2027-01-07 18:00")

    def test_prices_are_what_a_visitor_pays(self):
        got = {e["name"].split(",")[0]: e["price"] for e in self.read(page("society_library"), "<p></p>")}
        self.assertEqual(got["Nathaniel Philbrick"], "$15")
        self.assertEqual(got["Humanizing Healthcare Through Narrative Medicine"], "$15")  # free only for members
        self.assertEqual(got["Tour the Building with a Docent"], "Free")

    def test_a_changed_layout_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self.read("<p>Events</p>")


class Midway(unittest.TestCase):
    def test_rows(self):
        got = {e["name"]: e for e in sf_scrapers.parse_midway(page("midway"), "https://themidwaysf.com/events/")}
        self.assertEqual(len(got), 5)
        madeon = got["RE:FRESH with Madeon (DJ Set)"]
        self.assertEqual((local(madeon, "America/Los_Angeles"), madeon["venue"], madeon["price"]),
                         ("2027-01-01 20:00", "The Midway", "$48.54"))
        self.assertTrue(madeon["url"].startswith("https://themidwaysf.com/events/re-fresh-with-madeon"))
        self.assertIsNone(got["Electrik Seoul: K-POP x EDM (360 STAGE)"]["price"])  # "Check resale"

    def test_shows_in_other_buildings_say_so(self):
        got = {e["name"]: (e["venue"], e["address"]) for e in sf_scrapers.parse_midway(page("midway"), "https://x/")}
        self.assertEqual(got["New Bohemia NYE 2027 at the Mint"][0], "The San Francisco Mint")
        self.assertEqual(got["Kali Uchis NYE"], ("Pier 80 Warehouse", "Pier 80, San Francisco, CA 94124"))

    def test_a_changed_layout_is_an_error(self):
        with self.assertRaises(RuntimeError):
            sf_scrapers.parse_midway("<p>Events</p>", "https://x/")


class NewMuseum(unittest.TestCase):
    def test_list_in_the_page(self):
        got = {e["name"]: e for e in calendar_readers.parse_new_museum(page("new_museum"), "https://www.newmuseum.org/events/")}
        self.assertEqual(len(got), 5)
        film = got["Special Screening: Downtown 81"]
        self.assertEqual((local(film, "America/New_York"), film["url"]), ("2027-01-06 16:00", "https://www.newmuseum.org/event/01-06-2027/"))
        self.assertIn("Diego Marcon and Jamian Juliano-Villani in Conversation", got)

    def test_a_changed_layout_is_an_error(self):
        with self.assertRaises(RuntimeError):
            calendar_readers.parse_new_museum("<p>Events</p>", "https://x/")


class TinyCupboardNewShape(unittest.TestCase):
    # Since late December the function takes the day as text, sits far above the page that shows it, and looks some
    # days up in a list kept outside it.
    BUNDLE = (r'''z=2;const B4=["2026-12-19","2027-01-16"],q=e=>B4.includes(e),xh={"2026-12-31":[{title:"🎶 NYE {Concert}",time:"5pm"}]},'''
              r'''P0=e=>{var S;if(!e)return[];const[t,r,s]=e.split("-").map(Number),a=new Date(t,r-1,s,12),i=le(a,"yyyy-MM-dd"),o=[];'''
              r'''if(xh[i]&&o.push(...xh[i]),i==="2026-12-31")return o;{const D=Eq(a.getDay());D&&o.push({title:`${D.emoji} x`,time:"3pm"})}'''
              r'''switch(a.getDay()){case 6:B4.includes(i)?o.push({title:"🐉 Dungeons and Drafts",time:"1:15pm"}):o.push({title:"🐉 Beginner D&D",time:"1:15pm"});break}'''
              r'''return o};const other=()=>{throw 1};n.jsx("title",{children:"Weekly Schedule | The Tiny Cupboard"})''')

    def names(self, day):
        rows = tc.run_schedule(self.BUNDLE, [date.fromisoformat(day)])
        return [(e["name"], local(e, "America/New_York")) for e in tc.to_events(rows)]

    def test_reads_the_day(self):
        self.assertEqual(self.names("2026-12-31"), [("NYE {Concert}", "2026-12-31 17:00")])
        self.assertEqual(self.names("2027-01-09"), [("Beginner D&D", "2027-01-09 13:15")])

    def test_uses_the_sites_own_list_of_days(self):
        self.assertEqual(self.names("2027-01-16"), [("Dungeons and Drafts", "2027-01-16 13:15")])

    def test_only_the_function_is_run(self):
        self.assertNotIn("throw", tc.schedule_source(self.BUNDLE)[0])


if __name__ == "__main__":
    unittest.main()
