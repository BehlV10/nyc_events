"""Data fixes found while checking the Thanksgiving weekend picks against their own listings:
Improv date-run cards, the rain-delayed parade, DoNYC's borough labels and links, and a venue pin."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import template  # noqa: E402
import venues_geo  # noqa: E402
from scrapers import EASTERN, UA_CHROME  # noqa: E402


def _resp(text):
    r = MagicMock()
    r.status_code = 200
    r.text = text
    r.raise_for_status = MagicMock()
    return r


def _local(iso):
    return datetime.fromisoformat(iso).astimezone(EASTERN)


class ImprovDateRunCardTest(unittest.TestCase):
    def test_card_without_clock_times_reads_the_show_page(self):
        d1 = (datetime.now(EASTERN) + timedelta(days=3)).date()
        d2 = d1 + timedelta(days=1)
        card = (f'<a class="item" href="/brooklyn/event/rudolph/1/"><div class="maindate"><dl><dt>{d1:%b}</dt>'
                f'<dd>{d1.day}-{d2.day}<i> Sat-Sun</i></dd></dl></div><div class="info"><h3>Rudolph Runs Wild</h3>'
                '<div class="times"><span>2 shows</span></div><div class="city"> @ The Main Room</div></div></a>')
        show = "".join(f'<script type="application/ld+json">{{"startDate":"{d:%Y-%m-%d}T15:00:00-05:00"}}</script>'
                       for d in (d1, d2))

        def fake_get(url, **kw):
            return _resp(show if "/event/" in url else card)

        with patch("scrapers._SESSION.get", side_effect=fake_get):
            events = scrapers.scrape_improv_calendar("https://improv.com/brooklyn/calendar/", UA_CHROME, months=1)
        self.assertEqual(sorted((_local(e["date"]).date(), _local(e["date"]).hour) for e in events),
                         [(d1, 15), (d2, 15)])
        self.assertEqual(events[0]["venue"], "Brooklyn Improv (The Main Room)")


class MovedEventsTest(unittest.TestCase):
    def _results(self):
        thu = datetime(2026, 11, 26, 8, 30, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
        return [{"venue": "Feed", "events": [
            {"name": "The 100th Macy’s Thanksgiving Day Parade", "date": thu, "end": thu},
            {"name": "Macy's Thanksgiving Day Parade 2026", "date": thu},
            {"name": "100th Macy’s Parade Watch Party: Front-Row Seats", "date": thu},
            {"name": "Thanksgiving Day Parade Viewing Brunch", "date": thu},
        ]}]

    def test_parade_listings_move_to_saturday_but_watch_parties_stay(self):
        results = self._results()
        self.assertEqual(scrapers._apply_moved_events(results), 2)
        evs = results[0]["events"]
        for e in evs[:2]:
            self.assertEqual(_local(e["date"]), datetime(2026, 11, 28, 8, 30, tzinfo=EASTERN))
            self.assertIn("Saturday Nov 28", e["description"])
        self.assertNotIn("end", evs[0])
        for e in evs[2:]:
            self.assertEqual(_local(e["date"]).date(), date(2026, 11, 26))

    def test_hard_coded_parade_is_on_saturday(self):
        parade = next(a for a in scrapers.ANNUAL_LANDMARK_EVENTS if "Thanksgiving Day Parade" in a["name"])
        self.assertTrue(parade["date"].startswith("2026-11-28T08:30"))


class DonycBoroughTest(unittest.TestCase):
    def test_pin_corrects_a_wrong_borough(self):
        self.assertEqual(scrapers._donyc_pin_borough("Elsewhere", "queens"), "brooklyn")
        self.assertEqual(scrapers._donyc_pin_borough("UBS Arena", "queens"), "other")

    def test_right_or_missing_labels_are_left_alone(self):
        self.assertEqual(scrapers._donyc_pin_borough("Brooklyn Bowl", "brooklyn"), "brooklyn")
        self.assertEqual(scrapers._donyc_pin_borough("Grace Church", "other"), "other")
        self.assertIsNone(scrapers._donyc_pin_borough("Elsewhere", None))
        self.assertEqual(scrapers._donyc_pin_borough("Some Unknown Bar", "queens"), "queens")


class DonycLinkRankTest(unittest.TestCase):
    def test_any_other_listing_beats_a_donyc_link(self):
        donyc = template._url_priority("https://smallslive.com/", "DoNYC Citywide")
        self.assertLess(donyc, template._url_priority("https://www.ticketmaster.com/event/1", "Ticketmaster NYC"))
        self.assertLess(donyc, template._url_priority("https://www.eventbrite.com/e/1", "Eventbrite"))
        self.assertGreater(donyc, template._url_priority("https://www.google.com/search?q=x", "DoNYC Citywide"))


class VenuePinTest(unittest.TestCase):
    def test_manhattan_ethical_culture_society(self):
        geo = venues_geo.resolve_event_geo({"venue": "New York Society for Ethical Culture"})
        self.assertEqual(geo["venue"], "New York Society for Ethical Culture")
        self.assertIn("64th St", geo["address"])
        geo = venues_geo.resolve_event_geo({"venue": "Brooklyn Society for Ethical Culture"})
        self.assertEqual(geo["venue"], "Brooklyn Society for Ethical Culture")

    def test_ucb_is_on_14th_street(self):
        # The Hell's Kitchen theater closed; UCB New York reopened at 242 E 14th St in 2024.
        for name in ("Upright Citizens Brigade (UCB)", "UCB Theatre"):
            geo = venues_geo.resolve_event_geo({"venue": name})
            self.assertEqual(geo["address"], "242 E 14th St, New York, NY")
            self.assertEqual(geo["neighborhood"], "East Village")


class HolidayMarketTest(unittest.TestCase):
    def test_market_sources_use_current_pages(self):
        urls = {v["name"]: v["url"] for v in scrapers.VENUES}
        self.assertEqual(urls["Union Square Holiday Market (Urbanspace)"], "https://urbanspacemarkets.com/pages/union-square")
        self.assertEqual(urls["Grand Central Holiday Fair"], "https://grandcentralterminal.com/holiday-fair/")

    def test_grand_central_christmas_week_hours(self):
        with patch("scrapers.fetch_soup", side_effect=Exception("offline")):
            events = scrapers.scrape_grand_central_holiday_fair("https://grandcentralterminal.com/holiday-fair/", UA_CHROME)
        by_day = {_local(e["date"]).date(): e for e in events}
        sun = by_day.get(date(2026, 12, 20))
        if sun is None:
            self.skipTest("Dec 20 is already past")
        self.assertEqual(_local(sun["date"]).hour, 10)
        self.assertEqual(_local(sun["end"]).hour, 20)


if __name__ == "__main__":
    unittest.main()
