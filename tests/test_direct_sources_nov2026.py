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


class Batch1JsonSourcesTest(unittest.TestCase):
    """Caveat, PlentyofParties, Refuge, The Delancey and eventscalendar.co (Sugar/Sour Mouse)."""

    def _get(self, payload):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        resp = FakeResp(text)
        resp.json = lambda: json.loads(text)
        return patch.object(S._SESSION, "get", return_value=resp)

    def test_caveat(self):
        data = {"records": [{"fields": {"Event": "Celebrity Debate Club", "Event start date and time": "2099-11-29T02:30:00.000Z",
                                        "Tickets advance": 15.0, "Tickets door": 20.0, "Ticket URL": "https://caveat.nyc/events/x",
                                        "Short description": "Drag debate"}},
                            {"fields": {"Event": "Old", "Event start date and time": "2000-01-01T00:00:00.000Z"}}]}
        with self._get(data):
            ev = S.scrape_caveat("https://caveat.nyc/api/events/listings", "ua")
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["price"], ev[0]["venue"], ev[0]["url"]), ("$15–20", "Caveat", "https://caveat.nyc/events/x"))

    def test_plentyofparties_local_time_and_venue(self):
        data = [{"event_name_long": "Sapphic Speed Dating", "event_date": "2099-12-02T19:00:00", "event_cost": 20.0, "event_city": "NYC",
                 "custom_url": "https://www.eventbrite.com/e/1", "event_age_range": "Over 21",
                 "venue": {"venue_name": "Good Judy", "venue_address": "563 5th Ave", "venue_city": "Brooklyn", "venue_zip_code": "11215 "}},
                {"event_name_long": "Private", "event_date": "2099-12-02T19:00:00", "isPrivate": True, "venue": {}}]
        with self._get(data):
            ev = S.scrape_plentyofparties("https://api.plentyofparties.com/api/POP/events", "ua")
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual(e["date"], "2099-12-03T00:00:00+00:00")  # 7 PM Eastern
        self.assertEqual(e["name"], "Sapphic Speed Dating @ Good Judy")
        self.assertEqual(e["address"], "563 5th Ave, Brooklyn, NY, 11215")
        self.assertEqual(e["price"], "$20")

    def test_refuge_price_range(self):
        data = {"events": [{"name": "Refuge Friday: Skream", "start": "2099-12-05T03:00:00Z", "end": "2099-12-05T14:00:00Z", "minPrice": "$25", "maxPrice": "$65",
                            "venue": {"name": "Refuge", "address": "366 Ten Eyck, Brooklyn, NY"}, "url": "https://x/e/1", "isSoldOut": "True"}]}
        with self._get(data):
            ev = S.scrape_refuge("https://refuge.nyc/api/events", "ua")
        self.assertEqual(ev[0]["price"], "$25–$65")
        self.assertTrue(ev[0]["sold_out"])
        self.assertEqual(ev[0]["end"], "2099-12-05T14:00:00+00:00")

    def test_delancey_events_js(self):
        js = '''/* comment */
window.DELANCEY_EVENTS = [
  { date: "2099-12-05", time: "10 PM", title: "Saturdays @ The Delancey", sub: "DJ A", room: "Rooftop", type: "Nightlife", link: "https://posh.vip/e/sat" },
  { date: "2099-12-05", time: "1 AM", title: "Late Set", type: "Live Bands", link: "https://posh.vip/e/late" },
  { date: "2000-01-01", time: "10 PM", title: "Old", link: "x" }
];
window.DELANCEY_GIGS = [
  { name: "Rock Without Borders", start: "2099-11-15T19:00:00", url: "https://fb/1", cta: "$20 at the door" }
];'''
        with self._get(js):
            ev = S.scrape_delancey("https://thedelancey.com/events.js", "ua")
        got = {e["name"]: e for e in ev}
        self.assertEqual(set(got), {"Saturdays @ The Delancey", "Late Set", "Rock Without Borders"})
        self.assertEqual(got["Saturdays @ The Delancey"]["date"], "2099-12-06T03:00:00+00:00")
        self.assertEqual(got["Late Set"]["date"], "2099-12-06T06:00:00+00:00")  # 1 AM after the 5th
        self.assertEqual(got["Late Set"]["category"], "music")
        self.assertEqual(got["Rock Without Borders"]["price"], "$20")

    def test_eventscalendar_co_skips_private_and_far_future(self):
        data = {"events": [
            {"title": "LIVE MUSIC: Scaries Cover Band", "start_time": "2099-11-28T22:00:00-05:00", "allday": False, "location": "Sugar Mouse, 47 3rd Ave"},
            {"title": "Private Event", "start_time": "2099-11-29T22:00:00-05:00", "allday": False},
            {"title": "Closed for Thanksgiving", "start_time": "2099-11-26T10:00:00-05:00", "allday": True},
        ]}
        with self._get(data), patch.object(S, "datetime", wraps=datetime) as dt:
            dt.now.side_effect = lambda tz=None: datetime(2099, 11, 20, tzinfo=timezone.utc)
            ev = S.scrape_eventscalendar_co("https://broker.eventscalendar.co/api/google/next?user=u", "ua",
                                            venue="Sugar Mouse", address="47 3rd Ave, New York, NY 10003", link="https://www.sugarmousenyc.com/events")
        self.assertEqual([e["name"] for e in ev], ["LIVE MUSIC: Scaries Cover Band"])
        self.assertEqual(ev[0]["url"], "https://www.sugarmousenyc.com/events")
        self.assertEqual(ev[0]["date"], "2099-11-29T03:00:00+00:00")
