"""Unit tests for Wave 11 direct individual SF Bay Area venue scrapers."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sf_scrapers
from sf_direct_enrichment import is_blocked_aggregator_url


def _mock_resp(text="", json_data=None, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.raise_for_status = MagicMock()
    if json_data is not None:
        resp.json = MagicMock(return_value=json_data)
    return resp


class TestWave11SFVenueScrapers(unittest.TestCase):
    def test_wave11_sources_registered_and_direct(self):
        names = {v["name"] for v in sf_scrapers.SF_VENUES}
        expected = {
            "Make-Out Room",
            "El Rio",
            "Public Works",
            "The Midway",
            "Fox Theater Oakland",
            "The UC Theatre (Berkeley)",
            "SF Public Library",
            "Great Star Theater",
            "Verdi Club",
            "Mr. Tipple's Jazz Club",
            "Keys Jazz Bistro",
            "Bird & Beckett Books & Records",
            "Ace Makerspace (Oakland)",
            "Hotel Utah Saloon",
            "The Stud",
            "Church of Clown",
            "All Out Comedy Theater (Oakland)",
            "Endgames Improv",
            "BATS Improv",
            "The Function SF & HellaFunny",
            "Manny's SF",
            "Montalvo Arts Center (Saratoga)",
            "KALW Live",
        }
        missing = expected - names
        self.assertEqual(missing, set(), f"Missing Wave 11 SF sources: {missing}")
        for v in sf_scrapers.SF_VENUES:
            if v["name"] in expected:
                self.assertFalse(
                    is_blocked_aggregator_url(v["url"]),
                    f"Direct venue {v['name']} must not point to an aggregator: {v['url']}",
                )

    def test_scrape_tockify_sf(self):
        future_ms = int((datetime.now(timezone.utc) + timedelta(days=3)).timestamp() * 1000)
        payload = {
            "events": [
                {
                    "when": {"start": {"millis": future_ms}},
                    "content": {
                        "summary": {"text": "Salsa Sundays &amp; Patio Party"},
                        "description": {"text": "No cover before 5pm"},
                        "customButtonLink": "https://www.elriosf.com/tickets",
                    },
                }
            ]
        }
        with patch.object(sf_scrapers._SESSION, "get", return_value=_mock_resp(json_data=payload)):
            evs = sf_scrapers.scrape_tockify_sf(
                "https://www.elriosf.com/",
                sf_scrapers.UA_CHROME,
                calname="elriosf2",
                venue="El Rio",
                address="3158 Mission St, San Francisco, CA 94110",
                lat=37.7467,
                lng=-122.4193,
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Salsa Sundays & Patio Party")
        self.assertEqual(evs[0]["price"], "Free")
        self.assertEqual(evs[0]["url"], "https://www.elriosf.com/tickets")

    def test_scrape_ics_sf(self):
        future_dt = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y%m%dT030000Z")
        ics = (
            "BEGIN:VCALENDAR\r\n"
            "BEGIN:VEVENT\r\n"
            "SUMMARY:Christian Eck Trio\r\n"
            f"DTSTART:{future_dt}\r\n"
            "DESCRIPTION:Live jazz $25\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        with patch.object(sf_scrapers._SESSION, "get", return_value=_mock_resp(text=ics)):
            evs = sf_scrapers.scrape_ics_sf(
                "https://keysjazzbistro.com/calendar/",
                sf_scrapers.UA_CHROME,
                venue="Keys Jazz Bistro",
                address="498 Broadway, San Francisco, CA 94133",
                lat=37.7980,
                lng=-122.4054,
                event_url="https://keysjazzbistro.com/",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Christian Eck Trio")
        self.assertEqual(evs[0]["price"], "$25")
        self.assertEqual(evs[0]["url"], "https://keysjazzbistro.com/")

    def test_scrape_eventbrite_organizer_sf(self):
        future_iso = (datetime.now(timezone.utc) + timedelta(days=4)).strftime("%Y-%m-%dT03:00:00Z")
        payload = {
            "events": [
                {
                    "name": {"text": "Friday Night Improv"},
                    "start": {"utc": future_iso},
                    "url": "https://www.eventbrite.com/e/friday-night-improv-123",
                    "online_event": False,
                    "is_free": False,
                    "venue": {
                        "name": "Endgames Improv",
                        "latitude": "37.7497",
                        "longitude": "-122.4184",
                        "address": {"localized_address_display": "2965 Mission St, San Francisco, CA"},
                    },
                    "ticket_availability": {"minimum_ticket_price": {"major_value": "15.00"}},
                },
                {
                    "name": {"text": "Online Workshop"},
                    "start": {"utc": future_iso},
                    "url": "https://www.eventbrite.com/e/online-456",
                    "online_event": True,
                },
            ],
            "pagination": {"has_more_items": False},
        }
        with patch.object(sf_scrapers._SESSION, "get", return_value=_mock_resp(json_data=payload)):
            evs = sf_scrapers.scrape_eventbrite_organizer_sf(
                "https://www.eventbrite.com/o/endgames-improv-1465732808",
                sf_scrapers.UA_CHROME,
                category="comedy",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Friday Night Improv")
        self.assertEqual(evs[0]["price"], "$15")
        self.assertEqual(evs[0]["venue"], "Endgames Improv")

    def test_scrape_uc_theatre_uses_name_listing(self):
        future = datetime.now(timezone.utc) + timedelta(days=5)
        mon = future.strftime("%b")
        dy = str(future.day)
        html_doc = f"""
        <div class="w-layout-grid shows-grid">
          <h1 class="heading-2">{mon}</h1>
          <h1 class="heading-3">{dy}</h1>
          <h1 class="heading-9 name-listing">Victor Wooten and The Wooten Brothers</h1>
          <a href="/shows/victor-wooten">BUY TICKETS $35.00 + Fees</a>
          <div>Show: 8:00 pm</div>
        </div>
        """
        with patch.object(sf_scrapers._SESSION, "get", return_value=_mock_resp(text=html_doc)):
            evs = sf_scrapers.scrape_uc_theatre("https://theuctheatre.org/events", sf_scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Victor Wooten and The Wooten Brothers")
        self.assertEqual(evs[0]["price"], "$35.00")
        self.assertEqual(evs[0]["url"], "https://theuctheatre.org/shows/victor-wooten")


if __name__ == "__main__":
    unittest.main()
