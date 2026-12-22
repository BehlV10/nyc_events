"""Unit tests for live-verified direct SF venue-page scrapers."""

import re
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import sf_direct_enrichment as sde
import sf_direct_venue_pages as sdvp
import sf_farmers_markets as sfm
import sf_scrapers

PACIFIC = ZoneInfo("America/Los_Angeles")


def _mock_response(status_code=200, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    return resp


class TestSFDirectVenuePages(unittest.TestCase):
    def test_http_200_matching_text_emits_upcoming_occurrences(self):
        html = "<html><body><h1>Taco, Tequila &amp; Trivia Tuesdays</h1><p>Every Tuesday at 7pm!</p></body></html>"
        with patch.object(sdvp._SESSION, "get", return_value=_mock_response(200, html)) as mock_get:
            events = sdvp.scrape_verified_venue_page(
                url="https://boardroomsf.com/taco-tequila-trivia-tuesdays/",
                ua="TestUA",
                event_name="Trivia - The Boardroom",
                venue="The Boardroom",
                address="1609 Powell St, San Francisco, CA 94133",
                lat=37.7997,
                lng=-122.4106,
                weekdays=[1],  # Tuesday
                hour=19,
                minute=0,
                match_pattern=r"trivia",
                price="Free",
                category="games",
            )
        mock_get.assert_called_once()
        self.assertGreaterEqual(len(events), 3)
        self.assertLessEqual(len(events), 4)
        for ev in events:
            self.assertEqual(ev["name"], "Trivia - The Boardroom")
            self.assertEqual(ev["venue"], "The Boardroom")
            self.assertEqual(ev["address"], "1609 Powell St, San Francisco, CA 94133")
            self.assertAlmostEqual(ev["lat"], 37.7997)
            self.assertAlmostEqual(ev["lng"], -122.4106)
            self.assertEqual(ev["url"], "https://boardroomsf.com/taco-tequila-trivia-tuesdays/")
            self.assertEqual(ev["price"], "Free")
            self.assertEqual(ev["category"], "games")
            dt_pt = datetime.fromisoformat(ev["date"]).astimezone(PACIFIC)
            self.assertEqual(dt_pt.weekday(), 1)
            self.assertEqual((dt_pt.hour, dt_pt.minute), (19, 0))

    def test_http_404_returns_empty(self):
        with patch.object(sdvp._SESSION, "get", return_value=_mock_response(404, "Not Found")):
            events = sdvp.scrape_verified_venue_page(
                url="https://example.com/missing",
                ua="TestUA",
                event_name="Missing Event",
                venue="Example Venue",
                address="123 Market St, San Francisco, CA",
                lat=37.7749,
                lng=-122.4194,
                weekdays=[2],
                hour=20,
                minute=0,
                match_pattern=r"trivia",
            )
        self.assertEqual(events, [])

    def test_http_200_without_matching_text_returns_empty(self):
        html = "<html><body><h1>Welcome to Our Bar</h1><p>Come grab a drink anytime.</p></body></html>"
        with patch.object(sdvp._SESSION, "get", return_value=_mock_response(200, html)):
            events = sdvp.scrape_verified_venue_page(
                url="https://example.com/bar",
                ua="TestUA",
                event_name="Bar Trivia",
                venue="Example Bar",
                address="123 Market St, San Francisco, CA",
                lat=37.7749,
                lng=-122.4194,
                weekdays=[2],
                hour=20,
                minute=0,
                match_pattern=r"trivia",
            )
        self.assertEqual(events, [])

    def test_cancelled_or_permanently_closed_returns_empty(self):
        for body in (
            "<html><body><p>Weekly trivia is cancelled until further notice.</p></body></html>",
            "<html><body><p>We are permanently closed. Thank you for the trivia memories!</p></body></html>",
        ):
            with patch.object(sdvp._SESSION, "get", return_value=_mock_response(200, body)):
                events = sdvp.scrape_verified_venue_page(
                    url="https://example.com/closed",
                    ua="TestUA",
                    event_name="Bar Trivia",
                    venue="Example Bar",
                    address="123 Market St, San Francisco, CA",
                    lat=37.7749,
                    lng=-122.4194,
                    weekdays=[2],
                    hour=20,
                    minute=0,
                    match_pattern=r"trivia",
                )
            self.assertEqual(events, [])

    def _scrape(self, body, weekdays, match_pattern=r"trivia", **extra):
        with patch.object(sdvp._SESSION, "get", return_value=_mock_response(200, body)):
            return sdvp.scrape_verified_venue_page(
                url="https://example.com/calendar",
                ua="TestUA",
                event_name="Bar Trivia",
                venue="Example Bar",
                address="123 Market St, San Francisco, CA",
                lat=37.7749,
                lng=-122.4194,
                weekdays=weekdays,
                hour=20,
                minute=0,
                match_pattern=match_pattern,
                **extra,
            )

    def test_unrelated_cancellation_on_calendar_page_keeps_series(self):
        filler = " ".join(["Happy hour 4-6pm daily with rotating taps and small plates."] * 6)
        body = (
            "<html><body><p>Tuesdays: Trivia Night at 8pm, every week!</p>"
            f"<p>{filler}</p>"
            "<p>Saturday's DJ set with Jane Doe has been cancelled. Sorry!</p></body></html>"
        )
        self.assertGreaterEqual(len(self._scrape(body, weekdays=[1])), 3)

    def test_dated_cancellation_skips_only_that_date(self):
        today = datetime.now(PACIFIC).date()
        target = today + timedelta(days=8)  # always inside the 28-day horizon, never today
        notice = f"Trivia on {target.strftime('%b')} {target.day} is cancelled for the holiday."
        body = f"<html><body><p>Weekly trivia every week at 8pm.</p><p>{notice}</p></body></html>"
        events = self._scrape(body, weekdays=[target.weekday()])
        dates = {datetime.fromisoformat(e["date"]).astimezone(PACIFIC).date() for e in events}
        self.assertNotIn(target, dates)
        self.assertGreaterEqual(len(dates), 2)

    def test_numeric_dated_cancellation_skips_only_that_date(self):
        target = datetime.now(PACIFIC).date() + timedelta(days=15)
        body = f"<html><body><p>Trivia every week! No trivia {target.month}/{target.day} - event cancelled.</p></body></html>"
        events = self._scrape(body, weekdays=[target.weekday()])
        dates = {datetime.fromisoformat(e["date"]).astimezone(PACIFIC).date() for e in events}
        self.assertNotIn(target, dates)
        self.assertGreaterEqual(len(dates), 2)

    def test_ended_series_page_returns_empty(self):
        body = "<html><body><h1>Trivia Tuesdays At Example Bar</h1><p>Sales ended</p></body></html>"
        self.assertEqual(self._scrape(body, weekdays=[1], match_pattern=r"Trivia Tuesdays"), [])

    def test_hours_by_weekday_overrides_start_time(self):
        body = "<html><body><p>Farmers market Saturday 8am, Tuesday &amp; Thursday 10am.</p></body></html>"
        events = self._scrape(body, weekdays=[1, 3, 5], match_pattern=r"farmers market", hours_by_weekday={5: (8, 0)})
        for ev in events:
            dt = datetime.fromisoformat(ev["date"]).astimezone(PACIFIC)
            self.assertEqual((dt.hour, dt.minute), (8, 0) if dt.weekday() == 5 else (20, 0))
        self.assertIn(5, {datetime.fromisoformat(e["date"]).astimezone(PACIFIC).weekday() for e in events})

    def test_direct_sources_dont_duplicate_farmers_markets(self):
        generic = {"temescal", "brewing", "company", "street", "market", "farmers", "lounge", "tavern"}

        def words(v):
            return set(re.findall(r"[a-z]{4,}", v.lower())) - generic

        direct_venues = {s["kwargs"]["venue"] for s in sdvp.SF_DIRECT_VENUE_PAGE_SOURCES}
        markets = [*sfm.AIM_MARKETS, sfm.FORT_MASON, sfm.ALEMANY, *sfm.UVFM_MARKETS, sfm.BERKELEY]
        self.assertEqual(len(markets), 10)
        for venue in (m["venue"] for m in markets):
            for dv in direct_venues:
                a, b = words(venue), words(dv)
                self.assertFalse(a and b and (a <= b or b <= a),
                                 f"{venue!r} is listed both as a farmers market and a direct source ({dv!r})")

    def test_unique_source_names_and_no_blocked_urls(self):
        self.assertGreater(len(sdvp.SF_DIRECT_VENUE_PAGE_SOURCES), 0)
        direct_names = [s["name"] for s in sdvp.SF_DIRECT_VENUE_PAGE_SOURCES]
        self.assertEqual(len(direct_names), len(set(direct_names)), "Duplicate names in SF_DIRECT_VENUE_PAGE_SOURCES")

        all_sf_names = [v["name"] for v in sf_scrapers.SF_VENUES]
        self.assertEqual(len(all_sf_names), len(set(all_sf_names)), "Duplicate names in SF_VENUES")
        for name in direct_names:
            self.assertIn(name, all_sf_names)

        for v in sf_scrapers.SF_VENUES:
            self.assertNotIn("orangewalrus.com", (v.get("url") or "").lower())

        for s in sdvp.SF_DIRECT_VENUE_PAGE_SOURCES:
            self.assertFalse(
                sde.is_blocked_aggregator_url(s["url"]),
                f"Blocked aggregator URL in SF_DIRECT_VENUE_PAGE_SOURCES: {s['url']}",
            )


if __name__ == "__main__":
    unittest.main()
