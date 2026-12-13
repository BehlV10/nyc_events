"""Regression tests for systemic date, time, and location bugs found in the NYC live-URL audit."""
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import scrapers

ET = ZoneInfo("America/New_York")


class TestIndustryCityTimezoneFix(unittest.TestCase):
    def test_assume_local_tz_converts_misconfigured_utc_to_eastern(self):
        # WordPress Tribe Events misconfigured to UTC emits 19:30+00:00 for a 7:30 PM ET show.
        dt = scrapers._local_iso_to_utc("2026-12-18T19:30:00+00:00", assume_local_tz=True)
        local = dt.astimezone(ET)
        self.assertEqual((local.year, local.month, local.day, local.hour, local.minute), (2026, 12, 18, 19, 30))

    def test_assume_local_tz_preserves_explicit_non_utc_offset(self):
        # If the site ever fixes its WordPress timezone to -05:00, it must still parse as 7:30 PM ET.
        dt = scrapers._local_iso_to_utc("2026-12-18T19:30:00-05:00", assume_local_tz=True)
        local = dt.astimezone(ET)
        self.assertEqual((local.year, local.month, local.day, local.hour, local.minute), (2026, 12, 18, 19, 30))

    def test_industry_city_venue_entry_enables_assume_local_tz(self):
        ic = [v for v in scrapers.VENUES if v.get("name") == "Industry City"]
        self.assertEqual(len(ic), 1)
        self.assertTrue(ic[0].get("kwargs", {}).get("assume_local_tz"))


class TestLePoissonRougeOffsiteFilter(unittest.TestCase):
    def test_skips_offsite_lpr_presents_venues(self):
        html = """
        <div class="event">
            <div class="black_visible">Labiahead (all women Radiohead)</div>
            <div class="date">Sat December 12th, 2026</div>
            <div class="time">8:30PM</div>
            <div class="lpr_cell spaceTitle">Pappy &amp; Harriet's</div>
            <div class="buy_now_link"><a href="https://wl.eventim.us/event/labiahead/705232?afflky=pappyandharriets">Buy</a></div>
        </div>
        <div class="event">
            <div class="black_visible">Bettye LaVette</div>
            <div class="date">Sun December 13th, 2026</div>
            <div class="time">6:30PM</div>
            <div class="lpr_cell spaceTitle">Main Space</div>
            <div class="buy_now_link"><a href="https://kyd.to/h6c1m2TB">Buy</a></div>
        </div>
        <div class="event">
            <div class="black_visible">Late Night Jazz</div>
            <div class="date">Tue December 15th, 2026</div>
            <div class="time">9:00PM</div>
            <div class="lpr_cell spaceTitle">The Gallery at LPR</div>
            <div class="buy_now_link"><a href="https://kyd.to/gallery1">Buy</a></div>
        </div>
        """
        resp_ok = MagicMock(status_code=200, text=html)
        resp_empty = MagicMock(status_code=200, text="<html></html>")
        with patch.object(scrapers._SESSION, "get", side_effect=[resp_ok, resp_empty]):
            with patch.object(scrapers, "datetime") as mock_dt:
                mock_dt.now.return_value = datetime(2026, 12, 12, 12, 0, tzinfo=ET)
                mock_dt.strptime = datetime.strptime
                mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
                evs = scrapers.scrape_le_poisson_rouge("https://lpr.com/", scrapers.UA_CHROME)
        names = [e["name"] for e in evs]
        self.assertEqual(names, ["Bettye LaVette", "Late Night Jazz"])
        self.assertTrue(all(e["venue"] == "Le Poisson Rouge" for e in evs))


class TestCityParksFoundationBoroughVenue(unittest.TestCase):
    def test_extracts_park_name_when_jsonld_location_is_borough_only(self):
        ev = {
            "@type": "Event",
            "name": "It&#8217;s My Park at Grover Cleveland Playground",
            "startDate": "2026-12-13T10:00:00-05:00",
            "url": "https://cityparksfoundation.org/events/its-my-park-at-grover-cleveland-playground/",
            "location": {"@type": "Place", "name": "Queens"},
        }
        entry = scrapers._jsonld_event_to_entry(ev, "https://cityparksfoundation.org/calendar/")
        self.assertEqual(entry["venue"], "Grover Cleveland Playground")
        self.assertEqual(entry["borough"], "queens")

    def test_preserves_specific_venue_name(self):
        ev = {
            "@type": "Event",
            "name": "Concert at Central Park",
            "startDate": "2026-12-13T10:00:00-05:00",
            "location": {"@type": "Place", "name": "SummerStage"},
        }
        entry = scrapers._jsonld_event_to_entry(ev, "https://cityparksfoundation.org/calendar/")
        self.assertEqual(entry["venue"], "SummerStage")


class TestPartifulVenueFallback(unittest.TestCase):
    def test_uses_street_address_and_neighborhood_instead_of_new_york(self):
        ev = {
            "id": "niiQIo4ZvXDSERITiVwg",
            "title": "The Oddities Flea Market Holiday Market",
            "startDate": "2026-12-12T18:00:00Z",
            "locationInfo": {
                "type": "structured",
                "mapsInfo": {
                    "addressLines": ["125 W 18th St", "New York, NY 10011"],
                    "approximateLocation": "New York, NY",
                },
                "neighborhood": "Chelsea",
            },
        }
        entry = scrapers._partiful_entry(ev, "https://partiful.com/explore/l/nyc/events")
        self.assertEqual(entry["venue"], "125 W 18th St")
        self.assertEqual(entry["address"], "125 W 18th St, New York, NY 10011")
        self.assertEqual(entry["neighborhood"], "Chelsea")


class TestLincolnSquareBidOngoingTime(unittest.TestCase):
    def test_ongoing_event_keeps_parsed_time_or_noon_not_scraper_now(self):
        html = """
        <div class="event-item">
          <div class="event-item-content">
            <h3><a href="https://www.lincolnsquarebid.org/event/storytimes/">Family Holiday Storytimes</a></h3>
            <p>12/05/2026 - 12/19/2026 10:00 am</p>
            <p>The Shops at Columbus Circle</p>
          </div>
        </div>
        <div class="event-item">
          <div class="event-item-content">
            <h3><a href="https://www.lincolnsquarebid.org/event/martha-graham/">Martha Graham Exhibit</a></h3>
            <p>11/01/2026 - 12/31/2026</p>
            <p>The New York Public Library for the Performing Arts</p>
          </div>
        </div>
        """
        resp = MagicMock(status_code=200, text=html)
        fixed_now = datetime(2026, 12, 12, 23, 0, tzinfo=timezone.utc)  # 6:00 PM ET
        with patch.object(scrapers._SESSION, "get", return_value=resp):
            with patch.object(scrapers, "datetime") as mock_dt:
                mock_dt.now.return_value = fixed_now
                mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
                evs = scrapers.scrape_lincoln_square_bid("https://www.lincolnsquarebid.org/events", scrapers.UA_CHROME, max_pages=1)
        by_name = {e["name"]: e for e in evs}
        st_dt = datetime.fromisoformat(by_name["Family Holiday Storytimes"]["date"]).astimezone(ET)
        self.assertEqual((st_dt.hour, st_dt.minute), (10, 0))
        self.assertFalse(by_name["Family Holiday Storytimes"]["time_unknown"])

        mg_dt = datetime.fromisoformat(by_name["Martha Graham Exhibit"]["date"]).astimezone(ET)
        self.assertEqual((mg_dt.hour, mg_dt.minute), (12, 0))
        self.assertTrue(by_name["Martha Graham Exhibit"]["time_unknown"])


class TestTvEyeTimeUnknown(unittest.TestCase):
    def test_tv_eye_marks_time_unknown(self):
        html = """
        <div class="search-event">
          <p class="hover-name">Impure, Spirit Possession</p>
          <p class="hover-date">Saturday, December 12</p>
          <a href="/event/impure/695802?afflky=TVEye">GET TICKETS</a>
        </div>
        """
        resp = MagicMock(status_code=200, text=html)
        with patch.object(scrapers._SESSION, "get", return_value=resp):
            with patch.object(scrapers, "datetime") as mock_dt:
                mock_dt.now.return_value = datetime(2026, 12, 12, 12, 0, tzinfo=ET)
                mock_dt.strptime = datetime.strptime
                mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
                evs = scrapers.scrape_tv_eye("https://wl.seetickets.us/TVEye", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertTrue(evs[0]["time_unknown"])


class TestLateNightMidnightRollover(unittest.TestCase):
    def test_silvana_midnight_set_advances_to_next_day(self):
        html = """
        <div class="wixui-repeater__item">
          <a href="https://www.silvana-nyc.com/event/dj-awesome">DJ Awesome</a>
          <span>Dec 12, 2026</span><span>12:00am - 2:00am</span>
        </div>
        """
        resp = MagicMock(status_code=200, text=html)
        fixed_now = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
        with patch.object(scrapers._SESSION, "get", return_value=resp):
            with patch.object(scrapers, "datetime") as mock_dt:
                mock_dt.now.side_effect = lambda tz=None: fixed_now.astimezone(tz) if tz else fixed_now
                mock_dt.strptime = datetime.strptime
                mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
                evs = scrapers.scrape_silvana("https://www.silvana-nyc.com/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        dt = datetime.fromisoformat(evs[0]["date"]).astimezone(ET)
        self.assertEqual((dt.year, dt.month, dt.day, dt.hour, dt.minute), (2026, 12, 13, 0, 0))

    def test_shrine_harlem_midnight_set_stays_on_evening_not_morning(self):
        html = """
        <table><tr><td>December 12<br>12am: DJ Dakar - Reggae Night</td></tr></table>
        """
        resp = MagicMock(status_code=200, text=html)
        fixed_now = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
        with patch.object(scrapers._SESSION, "get", return_value=resp):
            with patch.object(scrapers, "datetime") as mock_dt:
                mock_dt.now.side_effect = lambda tz=None: fixed_now.astimezone(tz) if tz else fixed_now
                mock_dt.strptime = datetime.strptime
                mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
                evs = scrapers.scrape_shrine_harlem("https://www.shrinenyc.com/calendar_main.php", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        dt = datetime.fromisoformat(evs[0]["date"]).astimezone(ET)
        self.assertEqual((dt.year, dt.month, dt.day, dt.hour, dt.minute), (2026, 12, 12, 23, 59))


class TestJsonLdMidnightAndBoletosDefaults(unittest.TestCase):
    def test_scrape_jsonld_marks_unresolved_midnight_as_time_unknown(self):
        ld = json.dumps({
            "@context": "https://schema.org",
            "@type": "Event",
            "name": "Red Connect New York City",
            "startDate": "2026-12-15",
            "url": "https://allevents.in/new-york/red-connect/800012345678",
            "location": {"@type": "Place", "name": "Some Lounge"},
        })
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(f'<script type="application/ld+json">{ld}</script>', "html.parser")
        fixed_now = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
        with patch.object(scrapers, "fetch_soup", return_value=soup):
            with patch.object(scrapers, "datetime") as mock_dt:
                mock_dt.now.return_value = fixed_now
                mock_dt.fromisoformat = datetime.fromisoformat
                evs = scrapers.scrape_jsonld("https://allevents.in/new-york/all", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertTrue(evs[0].get("time_unknown"))

    def test_boletosexpress_sets_time_unknown_and_avoids_platform_as_venue(self):
        html = """
        <div class="eventsCards">
          <div class="card">
            <div class="card-title"><a href="/santa-tour/91420/">Santa Tour NYC</a></div>
            <div class="card-text">
              <p>Saturday, December 19, 2026</p>
              <p>, New York, NY</p>
            </div>
          </div>
        </div>
        """
        fixed_now = datetime(2026, 12, 12, 12, 0, tzinfo=ET)
        with patch.object(scrapers, "_BOLETOS_CITIES", ("New York",)):
            with patch.object(scrapers, "fetch_text", return_value=(200, html)):
                with patch.object(scrapers, "datetime") as mock_dt:
                    mock_dt.now.return_value = fixed_now
                    mock_dt.strptime = datetime.strptime
                    mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
                    evs = scrapers.scrape_boletosexpress("https://www.boletosexpress.com/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertTrue(evs[0].get("time_unknown"))
        self.assertNotEqual(evs[0]["venue"], "Boletos Express")
        self.assertEqual(evs[0]["venue"], "New York")


if __name__ == "__main__":
    unittest.main()
