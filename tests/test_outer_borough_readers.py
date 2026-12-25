"""Unit tests for outer-borough readers added 2026-12-24."""
import inspect
import json
import unittest
from datetime import date, datetime
from unittest import mock
from zoneinfo import ZoneInfo

import calendar_readers
import scrapers

ET = ZoneInfo("America/New_York")


class TestOtherHalfEvents(unittest.TestCase):
    SAMPLE = """
    <div>
      <a href="/event/clone-centre-street-trivia-2026-12-31/"
         class="excerpt-box event_type-nyc event_type-trivia">
        <span class="excerpt-box-date">Dec 31 / <span class="excerpt-box-location">Centre Street</span></span>
        <h2 class="excerpt-box-title">Centre Street Trivia</h2>
      </a>
      <a href="/event/philly-taproom-closure-2027-01-01/"
         class="excerpt-box event_type-phl event_type-taproom-closure">
        <span class="excerpt-box-date">Jan 1 / <span class="excerpt-box-location">Philadelphia</span></span>
        <h2 class="excerpt-box-title">Philly Closure</h2>
      </a>
      <a href="/event/clone-domino-park-trivia-2026-12-20/"
         class="excerpt-box event_type-nyc event_type-trivia">
        <span class="excerpt-box-date">Dec 20 / <span class="excerpt-box-location">Domino Park</span></span>
        <h2 class="excerpt-box-title">Past Domino Trivia</h2>
      </a>
    </div>
    """

    def test_filters_non_nyc_and_past(self):
        evs = calendar_readers.parse_other_half_events(
            self.SAMPLE, now=datetime(2026, 12, 24, tzinfo=ET)
        )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Centre Street Trivia")
        self.assertEqual(evs[0]["venue"], "Other Half Brewing Centre Street")
        self.assertEqual(evs[0]["date"][:10], "2026-12-31")
        self.assertEqual(evs[0]["category"], "gaming")
        self.assertTrue(evs[0]["time_unknown"])  # the card has no hour


class TestLightIndustryCalendar(unittest.TestCase):
    SAMPLE = """
    <div id="content"><div class="container">
      <p><strong>2026</strong></p>
      <p>
        <strong>January 20</strong>: <a href="/patoneill">Early Films by Pat O'Neill</a><br />
        <strong>December 29</strong>: <a href="/testfilm">Test <em>Film</em> Night</a><br />
        <strong>December 30</strong>: <a href="/x">An Evening with Light Industry at Ibraaz</a>
      </p>
    </div></div>
    """

    def test_parses_future_screenings(self):
        evs = calendar_readers.parse_light_industry_calendar(
            self.SAMPLE, now=datetime(2026, 12, 24, tzinfo=ET)
        )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Test Film Night")
        self.assertTrue(evs[0]["time_unknown"])
        self.assertEqual(evs[0]["venue"], "Light Industry")
        self.assertEqual(evs[0]["date"][:10], "2026-12-29")
        self.assertEqual(evs[0]["category"], "film")


class TestPickleballIndexNYC(unittest.TestCase):
    SAMPLE = """
    <ul>
      <li><a href="/events/level-2-ladder-league">Level 2 Ladder League</a> — Sat, Sep 19, 2026 · Long Island City, NY</li>
      <li><a href="/events/wayne-nj">Open Play</a> — Sat, Nov 14, 2026 · Wayne, NJ</li>
      <li><a href="/events/past-bk">Past Game</a> — Mon, Aug 1, 2026 · Brooklyn, NY</li>
    </ul>
    """

    def test_keeps_only_future_nyc_events(self):
        links = calendar_readers.parse_pickleball_index_links(
            self.SAMPLE, now=datetime(2026, 9, 1, tzinfo=ET)
        )
        self.assertEqual(links, ["https://pickleballindex.com/events/level-2-ladder-league"])

    def test_place_comes_from_the_event_page(self):
        def entry(venue):
            return [{"name": "League", "date": "2099-09-19T04:00:00+00:00", "venue": venue, "time_unknown": True}]
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, "")), \
                mock.patch.object(calendar_readers, "parse_pickleball_index_links", return_value=["a", "b"]), \
                mock.patch.object(scrapers, "scrape_jsonld", side_effect=lambda u, ua: entry("Gotham Pickleball" if u == "a" else None)):
            evs = scrapers.scrape_pickleball_index("https://pickleballindex.com/nyc/events", "ua")
        self.assertEqual([(e["venue"], e["category"]) for e in evs], [("Gotham Pickleball", "sports")])


class TestDiscoveredSourcesValid(unittest.TestCase):
    def test_discovered_sources_json_loads(self):
        with open("discovered_sources.json", encoding="utf-8") as f:
            data = json.load(f)
        self.assertIsInstance(data["sources"], list)
        names = {s["name"] for s in data["sources"]}
        for expected in (
            "MAHJ MAHJ (NYC Mahjong Events)",
            "SingleCut Beersmiths QNS (own calendar)",
            "The Gutter / Spare Room (own calendar)",
            "Focal Point Beer Co (own calendar)",
            "Brewstoria (own calendar)",
            "The Bronx is Reading (own calendar)",
            "Other Half Brewing (NYC taprooms)",
            "Light Industry (own calendar)",
            "The Pickleball Index (NYC events)",
        ):
            self.assertIn(expected, names)

    def test_engines_take_their_options(self):
        """An option an engine doesn't take crashes that source on every scrape."""
        with open("discovered_sources.json", encoding="utf-8") as f:
            rows = json.load(f)["sources"]
        for r in rows:
            with self.subTest(r["name"]):
                self.assertIn(r["scraper"], scrapers.GENERIC_SCRAPERS)
                kwargs = r.get("kwargs") or {}
                self.assertLessEqual(set(kwargs), scrapers._DISCOVERED_KWARGS)
                inspect.signature(scrapers.GENERIC_SCRAPERS[r["scraper"]]).bind("url", "ua", **kwargs)


class TestScrapersRun(unittest.TestCase):
    def test_venue_from_address(self):
        rows = [{"name": "Trivia", "address": "Bungalow Bar, 377 Beach 92nd St"}, {"name": "Talk", "address": "434 Westchester Ave."},
                {"name": "Nowhere"}, {"name": "Owls", "address": "Section 2, Orchard Beach, Bronx, NY"}]
        run = scrapers._discovered_scraper(lambda url, ua: rows, require_place=True, venue_from_address=True)
        self.assertEqual([(e["name"], e.get("venue")) for e in run("u", "ua")], [("Trivia", "Bungalow Bar"), ("Talk", None), ("Owls", "Section 2 Orchard Beach")])

    def test_one_page_calendars(self):
        for key in ("other_half", "light_industry", "rooftop_films", "socrates_sculpture_park", "jazz_nyc",
                    "club_room_nyc", "queens_historical_society"):
            with self.subTest(key), mock.patch.object(scrapers, "fetch_text", return_value=(200, "<html></html>")):
                self.assertEqual(scrapers.GENERIC_SCRAPERS[key]("https://example.org/", "ua"), [])

    def test_bridge_and_tunnel_reads_the_embedded_calendar(self):
        pages = {"https://b.example/events": '<iframe src="https://x.example/bt-events/?v=1"></iframe>',
                 "https://x.example/bt-events/?v=1": TestBridgeAndTunnelBrewery.SAMPLE.replace("2026", "2099")}
        with mock.patch.object(scrapers, "fetch_text", side_effect=lambda u, **k: (200, pages[u])):
            evs = scrapers.scrape_bridge_and_tunnel_brewery("https://b.example/events", "ua")
        self.assertEqual(len(evs), 2)
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, "<p>moved</p>")), self.assertRaises(RuntimeError):
            scrapers.scrape_bridge_and_tunnel_brewery("https://b.example/events", "ua")


class TestRooftopFilms(unittest.TestCase):
    SAMPLE = """
    <div id="jennifers-body" class="card">
      <div class="card-date-wrap"><span class="event-month">Oct</span><span class="event-date">13</span><span class="event-time">6:00 PM</span></div>
      <div class="card-body"><h4 class="card-title">Jennifer&#8217;s Body</h4><p class="card-location">Green-Wood Cemetery, Brooklyn</p></div>
      <div class="card-footer"><a href="/event/jennifers-body/" class="card-detail">Details</a></div>
    </div>
    """

    def test_parses_card(self):
        evs = calendar_readers.parse_rooftop_films(self.SAMPLE, now=datetime(2026, 9, 1, tzinfo=ET))
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["date"][:16], "2026-10-13T18:00")
        self.assertEqual(evs[0]["venue"], "Green-Wood Cemetery")
        self.assertEqual(evs[0]["category"], "film")


class TestSocratesSculpturePark(unittest.TestCase):
    SAMPLE = """
    <a href="/program/halloween">
      <div><h3>2026 Halloween Harvest Festival</h3><p>October 31, 2026 | 12 - 5pm</p></div>
    </a>
    """

    def test_parses_program(self):
        evs = calendar_readers.parse_socrates_sculpture_park(self.SAMPLE, now=datetime(2026, 9, 1, tzinfo=ET))
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "2026 Halloween Harvest Festival")
        self.assertEqual(evs[0]["date"][:16], "2026-10-31T12:00")  # not 5pm, when it ends

    def test_start_of_a_time_range(self):
        for text, start in (("3 – 5pm", "15:00"), ("11am – 1pm", "11:00"), ("11 - 1pm", "11:00"), ("1pm", "13:00")):
            with self.subTest(text):
                evs = calendar_readers.parse_socrates_sculpture_park(
                    f"<h3>Show</h3><p>October 31, 2026 | {text}</p>", now=datetime(2026, 9, 1, tzinfo=ET))
                self.assertEqual((evs[0]["date"][11:16], evs[0]["time_unknown"]), (start, False))
        evs = calendar_readers.parse_socrates_sculpture_park(
            "<h3>Show</h3><p>October 31, 2026</p>", now=datetime(2026, 9, 1, tzinfo=ET))
        self.assertTrue(evs[0]["time_unknown"])

    def test_venue(self):
        evs = calendar_readers.parse_socrates_sculpture_park(self.SAMPLE, now=datetime(2026, 9, 1, tzinfo=ET))
        self.assertEqual(evs[0]["venue"], "Socrates Sculpture Park")


class TestJazzNyc(unittest.TestCase):
    def test_filters_non_nyc_and_closed(self):
        sample = """
        <table>
          <tr><th>Date</th><th>Time</th><th>Area</th><th>Venue</th><th>Performer</th></tr>
          <tr><td>12/25/26</td><td>7:00PM &amp; 9:00PM</td><td>MT</td><td>Bill's Place</td><td>Harlem All-Stars</td></tr>
          <tr><td>12/25/26</td><td></td><td>BK</td><td>Bar Lunatico</td><td>Closed Merry Christmas</td></tr>
          <tr><td>12/26/26</td><td>8:30PM</td><td>QS</td><td>Terraza 7</td><td>Latin Jazz Trio</td></tr>
          <tr><td>12/26/26</td><td>7:00PM</td><td>NJ</td><td>ShanghaiJazz</td><td>NJ Quartet</td></tr>
          <tr><td>12/20/26</td><td>7:00PM</td><td>MT</td><td>Smalls</td><td>Past Show</td></tr>
        </table>
        """
        now = datetime(2026, 12, 24, 12, 0, tzinfo=calendar_readers.EASTERN)
        got = calendar_readers.parse_jazz_nyc(sample, now=now)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["venue"], "Bill's Place")
        self.assertEqual((got[0]["name"], got[0]["borough"]), ("Harlem All-Stars", "manhattan"))
        self.assertEqual(got[1]["venue"], "Terraza 7")
        self.assertEqual(got[1]["borough"], "queens")


class TestClubRoomNyc(unittest.TestCase):
    SAMPLE = """
    <div class="event__overlay--container">
      <h3>Christmas Eve with D'Nasya</h3>
      <a href="/calendar/event?action=TEMPLATE&dates=20261224T193000/20261224T203000&ctz=America/New_York">Add</a>
    </div>
    <div class="event__overlay--container">
      <h3>Closed For Christmas</h3>
      <a href="/calendar/event?action=TEMPLATE&dates=20261225T180000/20261225T235900&ctz=America/New_York">Add</a>
    </div>
    <div class="event__overlay--container">
      <h3>Past Performer</h3>
      <a href="/calendar/event?action=TEMPLATE&dates=20261220T193000/20261220T203000&ctz=America/New_York">Add</a>
    </div>
    """

    def test_parses_live_shows_and_filters_closed(self):
        evs = calendar_readers.parse_club_room_nyc(
            self.SAMPLE, now=datetime(2026, 12, 24, 12, 0, tzinfo=ET)
        )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Christmas Eve with D'Nasya")
        self.assertEqual(evs[0]["venue"], "Club Room NYC (Soho Grand)")
        self.assertEqual(evs[0]["date"][:16], "2026-12-24T19:30")


class TestQueensHistoricalSociety(unittest.TestCase):
    SAMPLE = """
    <div class="card event-card">
      <p class="content-headline">39th Annual Holiday Tour!</p>
      <p class="content-des">Join us at Kingsland on December 13th for a Holiday Tour!</p>
      <p class="date">December 13th, 2026</p>
      <p class="time">12:00 pm</p>
      <a href="https://queenshistoricalsociety.org/events/39th-annual-holiday-tour/"><div class="btn btn-sm">Learn More</div></a>
    </div>
    <div class="card event-card">
      <p class="content-headline">Growing Up Rego Park</p>
      <p class="content-des">Book talk.</p>
      <p class="date">November 14th, 2026</p>
      <p class="time">3:00 pm</p>
      <a href="https://queenshistoricalsociety.org/events/growing-up-rego-park-book-release-lecture/"><div class="btn btn-sm">Learn More</div></a>
    </div>
    """

    def test_parses_upcoming_cards_and_strips_ordinals(self):
        evs = calendar_readers.parse_queens_historical_society(
            self.SAMPLE, now=datetime(2026, 12, 1, 12, 0, tzinfo=ET)
        )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "39th Annual Holiday Tour!")
        self.assertEqual(evs[0]["venue"], "Queens Historical Society (Kingsland Homestead)")
        self.assertEqual(evs[0]["date"][:16], "2026-12-13T12:00")
        self.assertEqual(
            evs[0]["url"],
            "https://queenshistoricalsociety.org/events/39th-annual-holiday-tour/",
        )


class TestBridgeAndTunnelBrewery(unittest.TestCase):
    SAMPLE = """
    <div class="venue-section" id="ridgewood">
      <div class="event-card">
        <div class="event-date">Wednesday, December 16, 2026</div>
        <div class="event-description">Trivia Night with our local brain surgeon, Andrew L. Bridge and Tunnel Brewery, Ridgewood. Wednesday, December 16, 2026. Kickoff 8 PM. Admission at door.</div>
      </div>
      <div class="event-card">
        <div class="event-date">Friday, December 18, 2026</div>
        <div class="event-description">My Cousin's Girlfriend's House / Career Day. Bridge and Tunnel Brewery, 1535 Decatur Street, Ridgewood, Queens, NY. Friday, December 18, 2026. Doors 6:30 PM. Show 7:30 PM. $15 tickets. 21+.</div>
      </div>
    </div>
    <div class="venue-section" id="liberty">
      <div class="event-card">
        <div class="event-date">Saturday, December 19, 2026</div>
        <div class="event-description">Catskills Show. Bridge and Tunnel Brewery, Liberty, NY. 8 PM.</div>
      </div>
    </div>
    """

    def test_parses_only_ridgewood_events(self):
        evs = calendar_readers.parse_bridge_and_tunnel_brewery(
            self.SAMPLE, now=datetime(2026, 12, 16, 9, 0, tzinfo=ET)
        )
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["category"], "gaming")
        self.assertEqual(evs[0]["date"][:16], "2026-12-16T20:00")
        self.assertEqual(evs[1]["name"], "My Cousin's Girlfriend's House / Career Day")
        self.assertEqual(evs[1]["date"][:16], "2026-12-18T19:30")
        self.assertEqual(evs[1]["price"], "$15")


class TestLpac(unittest.TestCase):
    URL = "https://www.lpac.nyc/upcoming-events"

    def show(self, line, subtitle="", today=date(2026, 12, 24)):
        page = f'<meta property="og:title" content="A Show"><h1>A Show</h1><p>{subtitle}</p><p>{line}</p>'
        return calendar_readers.parse_lpac_show(page, self.URL + "/a-show", today=today)

    def starts(self, line, **kw):
        return [datetime.fromisoformat(e["date"]).astimezone(ET).strftime("%Y-%m-%d %H:%M") for e in self.show(line, **kw)]

    def test_links(self):
        page = ('<a href="https://www.lpac.nyc/upcoming-events/a-show">A</a><a href="/upcoming-events/a-show">DETAILS</a>'
                '<a href="/upcoming-events">All</a><a href="/about">About</a>')
        self.assertEqual(calendar_readers.parse_lpac_links(page, self.URL), [self.URL + "/a-show"])

    def test_dates_and_times(self):
        end = " Location: Little Theater Tickets: $20 General Admission"
        for line, want in (
                ("Event Date: Friday, January 22nd from 7:00PM (Runtime: 90 mins)", ["2027-01-22 19:00"]),
                ("Event Date: Wednesday, March 3rd at 2:30pm &amp; 6pm", ["2027-03-03 14:30", "2027-03-03 18:00"]),
                ("Event Date: Saturday, March 6th, 7pm - 9pm", ["2027-03-06 19:00"]),
                ("Event Dates: Friday, January 22nd &amp; 23rd at 7pm", ["2027-01-22 19:00", "2027-01-23 19:00"]),
                ("Event Date: Friday, January 22, 2027 at 7pm", ["2027-01-22 19:00"])):
            with self.subTest(line):
                self.assertEqual(self.starts(line + end), want)

    def test_last_seasons_show_stays_in_the_past(self):
        self.assertEqual(self.starts("Event Date: Friday, October 23rd at 7pm Location: X Hall Tickets: $5"), ["2026-10-23 19:00"])

    def test_price_and_unknown_time(self):
        e = self.show("Event Date: Sunday, March 7th Location: Mainstage Theater Ticket Price: $30 General Admission")[0]
        self.assertEqual((e["price"], e["time_unknown"]), ("$30", True))
        e = self.show("Event Date: Sunday, March 7th at 3pm Location: Mainstage Theater Tickets: Free with registration")[0]
        self.assertEqual((e["price"], e["time_unknown"]), ("Free", False))

    def test_leaves_out_industry_showcases_and_undated_pages(self):
        self.assertEqual(self.show("Event Date: Sunday, January 17th at 9AM Location: LPAC Ticket Price: FREE",
                                   subtitle="An LPAC Industry Showcase"), [])
        self.assertEqual(self.show("Coming soon"), [])


if __name__ == "__main__":
    unittest.main()
