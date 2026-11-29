"""Direct-source scrapers added Nov 2026 (Studio Museum events, Second City NY, Bronx Little Italy)
and the dedupe fixes for aggregator listings with a generic venue and for shared market words."""
import base64
import json
import os
import sys
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


class FakeResp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def next_page(data):
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'


class StudioMuseumTest(unittest.TestCase):
    def test_reads_wall_clock_time_as_eastern_and_marks_studio_sunday_free(self):
        data = {"props": {"pageProps": {"events": {"items": [
            {"title": "Studio Sunday", "dateStart": "2099-11-29T11:00:00-08:00", "dateEnd": "2099-11-29T18:00:00-08:00",
             "slug": "studio-sunday-1129", "dateText": "November 29, 11:00 am–6:00 pm",
             "address": [{"addressTitle": "Studio Museum in Harlem", "addressAddress": "144 West 125th Street"}],
             "types": [{"title": "Kids and Family"}]},
            {"title": "Old Talk", "dateStart": "2000-01-01T18:00:00-08:00", "slug": "old"},
        ]}}}}
        with patch.object(S._SESSION, "get", return_value=FakeResp(next_page(data))):
            ev = S.scrape_studio_museum_events("https://www.studiomuseum.org/events", "ua")
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual(e["date"], "2099-11-29T16:00:00+00:00")  # 11 AM Eastern, not 11 AM Pacific
        self.assertEqual(e["price"], "Free")
        self.assertEqual(e["url"], "https://www.studiomuseum.org/events/studio-sunday-1129")
        self.assertEqual(e["address"], "144 W 125th St, New York, NY 10027")


class SecondCityTest(unittest.TestCase):
    def test_lists_every_performance_from_embedded_ticketing_data(self):
        tickets = {"name": "FYC: For Your Commiseration - NYC", "instances": [
            {"formattedDates": {"ISO8601": "2099-12-01T01:00:00.000Z"}, "soldOut": 0,
             "allocations": [{"levels": [{"price": 15}]}]},
            {"formattedDates": {"ISO8601": "2099-12-08T01:00:00.000Z"}, "soldOut": 1,
             "allocations": [{"levels": [{"price": 15}, {"price": 10}]}]},
            {"formattedDates": {"ISO8601": "2000-01-01T01:00:00.000Z"}},
        ]}
        b64 = base64.b64encode(json.dumps(tickets).encode()).decode()
        listing = next_page({"props": {"pageProps": {"x": [{"uri": "/shows/new-york/fyc-nyc/"}]}}})
        show = next_page({"props": {"pageProps": {"show": {"patronticketData": {"patronticketData": b64}}}}})
        pages = {"https://www.secondcity.com/shows/new-york": listing,
                 "https://www.secondcity.com/shows/new-york/fyc-nyc": show}
        with patch.object(S._SESSION, "get", side_effect=lambda u, **k: FakeResp(pages[u])):
            ev = S.scrape_second_city_ny("https://www.secondcity.com/shows/new-york", "ua")
        self.assertEqual([e["date"] for e in ev], ["2099-12-01T01:00:00+00:00", "2099-12-08T01:00:00+00:00"])
        self.assertEqual(ev[0]["name"], "FYC: For Your Commiseration")  # " - NYC" dropped
        self.assertEqual(ev[0]["venue"], "The Second City New York")
        self.assertEqual(ev[0]["price"], "$15")
        self.assertEqual(ev[1]["price"], "$10")
        self.assertTrue(ev[1]["sold_out"])
        self.assertNotIn("sold_out", ev[0])


class BronxLittleItalyTest(unittest.TestCase):
    LISTING = ('<a href="https://bronxlittleitaly.com/events/christmas-festivities-2099/" title="x">'
               '<div class="img-container"> <img src="https://bronxlittleitaly.com/wp-content/uploads/2099/10/a.jpg"></div></a>'
               '<a href="https://bronxlittleitaly.com/events/old-fair/" title="y">'
               '<div class="img-container"> <img src="https://bronxlittleitaly.com/wp-content/uploads/2018/05/b.jpg"></div></a>')
    PAGE = """<html><h1>Christmas Festivities 2099</h1>
      <p>The Jolly Holidays will be in the neighborhood on select dates and times. Look for them on:</p>
      <p>Saturdays 1:30-3:30pm and 6-8pm: December 5, 12</p>
      <p>Sundays 1:30pm-3:30pm: December 13 and 20</p>
      <p>Santa and his elf will be spreading holiday cheer from 12pm-2pm:</p>
      <p>December 11, 12 (Fri/Sat)</p>
      <p>Phone Number</p><p>718-294-8259</p></html>"""

    def test_time_and_date_parsing(self):
        self.assertEqual(S._bli_starts("Saturdays 1:30-3:30pm and 6-8pm"), [(13, 30), (18, 0)])
        self.assertEqual(S._bli_starts("Thursday 1:30pm-3:30pm"), [(13, 30)])
        self.assertEqual(S._bli_starts("from 12pm-2pm:"), [(12, 0)])
        got = S._bli_dates("November 28, December 5, 12, 19, and January 2", date(2026, 11, 20))
        self.assertEqual(got, [date(2026, 11, 28), date(2026, 12, 5), date(2026, 12, 12), date(2026, 12, 19), date(2027, 1, 2)])

    def test_builds_one_event_per_slot_named_after_its_sentence(self):
        pages = {"https://bronxlittleitaly.com/events/": self.LISTING,
                 "https://bronxlittleitaly.com/events/christmas-festivities-2099/": self.PAGE}
        fake_now = datetime(2099, 11, 1, 12, tzinfo=S.EASTERN)
        with patch.object(S._SESSION, "get", side_effect=lambda u, **k: FakeResp(pages[u])), \
             patch.object(S, "datetime", wraps=datetime) as dt:
            dt.now.side_effect = lambda tz=None: fake_now
            ev = S.scrape_bronx_little_italy("https://bronxlittleitaly.com/events/", "ua")
        names = sorted({e["name"] for e in ev})
        self.assertEqual(names, ["Santa and his elf on Arthur Avenue", "The Jolly Holidays on Arthur Avenue"])
        jolly = sorted(e["date"] for e in ev if e["name"].startswith("The Jolly"))
        self.assertEqual(len(jolly), 6)  # 2 Saturdays x 2 slots + 2 Sundays
        self.assertIn("2099-12-05T18:30:00+00:00", jolly)  # 1:30 PM Eastern
        self.assertEqual(len([e for e in ev if e["name"].startswith("Santa")]), 2)
        self.assertTrue(all(e["price"] == "Free" for e in ev))


class DedupeFixesTest(unittest.TestCase):
    def _ev(self, name, venue, src, when="2026-11-28T15:00:00+00:00", **kw):
        e = {"name": name, "venue": venue, "date": when, "_source_venue": src, "category": "community",
             "_time": datetime.fromisoformat(when), "url": kw.pop("url", f"https://example.com/{abs(hash(name))}")}
        e.update(kw)
        return e

    def test_generic_venue_takes_the_place_named_in_the_address(self):
        e = {"venue": "New York City", "address": "Dumbo Archway + Plaza, Brooklyn, 11201"}
        T._venue_from_address(e)
        self.assertEqual(e["venue"], "Dumbo Archway + Plaza")
        street = {"venue": "New York City", "address": "80 Pearl St, Brooklyn"}
        T._venue_from_address(street)
        self.assertEqual(street["venue"], "New York City")  # a street address is not a venue name

    def test_aggregator_copy_merges_but_other_markets_stay(self):
        events = [
            self._ev("Brooklyn flea holiday market", "New York City", "The Skint NYC",
                     address="Dumbo Archway + Plaza, Brooklyn, 11201"),
            self._ev("Brooklyn Flea Holiday Market at DUMBO Archway", "Brooklyn Flea (DUMBO Archway)",
                     "Brooklyn Flea Holiday Market at DUMBO Archway", address="80 Pearl St, Brooklyn, NY 11201"),
            self._ev("Artists & Fleas Williamsburg Holiday Market", "Artists & Fleas Williamsburg",
                     "Artists & Fleas Williamsburg Holiday Market", when="2026-11-28T16:00:00+00:00",
                     address="70 N 7th St, Brooklyn, NY 11249"),
        ]
        out = T._merge_duplicates(events)
        names = sorted(e["name"] for e in out)
        self.assertEqual(len(out), 2, names)
        self.assertIn("Artists & Fleas Williamsburg Holiday Market", names)


if __name__ == "__main__":
    unittest.main()
