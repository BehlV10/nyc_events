"""SF coverage round (2026-12-09): campus calendars, SFPL paging, Luma calendars, VenuePilot time zone."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import sf_campus_calendars as campus  # noqa: E402
import sf_scrapers  # noqa: E402

PACIFIC = ZoneInfo("America/Los_Angeles")


class FakeResp:
    def __init__(self, data=None, text="", status=200):
        self._data, self.text, self.status_code = data, text, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def _soon(days=2, hour=19):
    d = datetime.now(PACIFIC).date() + timedelta(days=days)
    return datetime(d.year, d.month, d.day, hour, 30, tzinfo=PACIFIC)


def _localist_event(title, types=(), audience=(), experience="inperson", instances=1, **extra):
    start = _soon()
    ev = {"title": title, "experience": experience, "status": "live", "private": False,
          "filters": {"event_types": [{"name": t} for t in types],
                      "event_audience": [{"name": a} for a in audience]},
          "location_name": "Bing Concert Hall", "address": "327 Lasuen St", "geo": {"latitude": "37.43", "longitude": "-122.16"},
          "localist_url": "https://events.stanford.edu/event/x", "free": True,
          "event_instances": [{"event_instance": {"start": (start + timedelta(days=i)).isoformat(), "all_day": False}}
                              for i in range(instances)]}
    ev.update(extra)
    return {"event": ev}


class LocalistTest(unittest.TestCase):
    def run_feed(self, events):
        data = {"events": events, "page": {"next_page": None}}
        with mock.patch.object(campus._SESSION, "get", return_value=FakeResp(data)):
            return campus.scrape_localist("https://events.stanford.edu/api/2/events", "ua", school="Stanford",
                                          default_venue="Stanford University", city="Stanford, CA")

    def test_keeps_public_in_person_programs(self):
        out = self.run_feed([_localist_event("Holiday Organ Concert", ["Performance"], ["Everyone"])])
        self.assertEqual(len(out), 1)
        e = out[0]
        self.assertEqual(e["venue"], "Bing Concert Hall (Stanford)")
        self.assertEqual(e["address"], "327 Lasuen St, Stanford, CA")
        self.assertEqual((e["lat"], e["price"], e["category"]), (37.43, "Free", "music"))

    def test_drops_internal_virtual_daily_and_cancelled(self):
        out = self.run_feed([
            _localist_event("Faculty Senate", ["Meeting"], ["Faculty"]),
            _localist_event("Grand Rounds: Cardiology", ["Lecture/Presentation/Talk"], ["Everyone"]),
            _localist_event("Staff yoga", ["Fitness & Wellbeing"], ["Staff"]),
            _localist_event("Webcast talk", ["Lecture/Presentation/Talk"], ["Everyone"], experience="virtual"),
            _localist_event("Prints Exhibition", ["Exhibitions, Performances, Installations"], ["General Public"], instances=20),
            _localist_event("CANCELLED: Chamber Music", ["Performance"], ["Everyone"]),
        ])
        self.assertEqual(out, [])

    def test_url_ticket_cost_is_not_a_price(self):
        out = self.run_feed([_localist_event("Sound Bath", ["Fun & Recreation"], ["Local Community"],
                                             free=False, ticket_cost="https://gggp.org/venue/x")])
        self.assertIsNone(out[0]["price"])


class LiveWhaleTest(unittest.TestCase):
    def test_public_types_only(self):
        start = _soon().isoformat()
        rows = [
            {"title": "Film Screening: The First Swallow", "date_iso": start, "event_types": ["Films"],
             "group_title": "Berkeley Art Museum &amp; Pacific Film Archive", "location": "BAMPFA", "cost": 0,
             "url": "https://events.berkeley.edu/x"},
            {"title": "Exhibit | Prints", "date_iso": start, "event_types": ["Exhibits"], "group_title": "Library"},
            {"title": "Reading Week", "date_iso": start, "event_types": ["Academic"], "group_title": "Cal Parents"},
            {"title": "Spin class", "date_iso": start, "event_types": ["Sports"], "group_title": "Recreational Sports"},
            {"title": "MTX seminar", "date_iso": start, "event_types": ["Lectures"], "group_title": "Chemistry"},
        ]
        with mock.patch.object(campus._SESSION, "get", return_value=FakeResp({"data": rows})):
            out = campus.scrape_livewhale("https://events.berkeley.edu/live/json/events", "ua", school="UC Berkeley")
        self.assertEqual([e["name"] for e in out], ["Film Screening: The First Swallow"])
        self.assertEqual((out[0]["venue"], out[0]["category"]), ("BAMPFA (UC Berkeley)", "film"))


class SfplTest(unittest.TestCase):
    def _card(self, title, when, branch):
        return (f'<div class="event__details"><a href="/events/2026/x-{abs(hash(title))}">{title}</a>'
                f'<span>{when:%m/%d/%Y}, {when:%I}:{when:%M}</span><span>{branch}</span></div>')

    def test_pages_skips_and_branch_addresses(self):
        d1, far = _soon(2, 14), _soon(60, 14)
        page0 = "".join([self._card("Book Club: Mystery Readers", d1, "Glen Park"),
                         self._card("Services: Tax Help", d1, "Main"),
                         self._card("FULL Social: Dungeons and Dragons", d1, "Main"),
                         self._card("Canceled: Performance: Choir", d1, "Main"),
                         self._card("Workshop: Zines", d1, "SFPL Virtual Library")])
        page1 = self._card("Performance: Holiday Concert", far, "Main")
        pages = {"https://sfpl.org/events": page0, "https://sfpl.org/events?page=1": page1}
        with mock.patch.object(sf_scrapers._SESSION, "get",
                               side_effect=lambda u, **k: FakeResp(text=pages.get(u, ""))) as get:
            out = sf_scrapers.scrape_sfpl_events("https://sfpl.org/events", "ua")
        names = [e["name"] for e in out]
        self.assertEqual(names, ["Book Club: Mystery Readers", "Social: Dungeons and Dragons"])
        self.assertEqual(out[0]["category"], "books")
        self.assertEqual(out[0]["address"], "Glen Park Branch Library, San Francisco, CA")
        self.assertNotIn("lat", out[0])
        self.assertTrue(out[1]["sold_out"])
        self.assertEqual(out[1]["address"], "100 Larkin St, San Francisco, CA 94102")
        self.assertEqual(get.call_count, 2)  # stopped after the page that passed the horizon


class SfLumaCalendarsTest(unittest.TestCase):
    def test_follows_seen_calendars_and_keeps_pinned_bay_area_events(self):
        start = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

        def entry(name, lat, lng):
            return {"event": {"name": name, "start_at": start, "url": name.lower().replace(" ", "-"),
                              "coordinate": {"latitude": lat, "longitude": lng},
                              "geo_address_info": {"full_address": "SF", "city": "San Francisco"}},
                    "calendar": {"api_id": "cal-x", "name": "X"}}
        feeds = {"cal-new": [entry("Zine Night", 37.76, -122.42), entry("NYC Mixer", 40.73, -73.99)]}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(sf_scrapers, "SF_LUMA_CALENDARS_CACHE_PATH", os.path.join(tmp, "c.json")), \
                mock.patch.object(sf_scrapers, "SF_LUMA_CALENDAR_SEEDS", {}), \
                mock.patch.dict(sf_scrapers._SF_LUMA_SEEN, {"cal-new": "New Cal"}, clear=True), \
                mock.patch.object(sf_scrapers._SESSION, "get",
                                  side_effect=lambda u, params=None, **k: FakeResp({"entries": feeds.get(params["calendar_api_id"], [])})):
            out = sf_scrapers.scrape_luma_calendars_sf("https://lu.ma/sf", "ua")
            cached = json.load(open(os.path.join(tmp, "c.json")))
        self.assertEqual([e["name"] for e in out], ["Zine Night"])
        self.assertIn("cal-new", cached["calendars"])


class VenuePilotTzTest(unittest.TestCase):
    def test_pacific_wall_clock(self):
        day = (datetime.now(PACIFIC) + timedelta(days=3)).date().isoformat()
        rows = [{"name": "Matt Lazarus & Friends", "date": day, "startTime": "20:00:00", "status": "on_sale",
                 "ticketsUrl": "https://tickets.venuepilot.com/e/x", "venue": {"name": "Ashkenaz"}}]
        resp = FakeResp({"data": {"paginatedEvents": {"collection": rows}}})
        with mock.patch.object(scrapers._SESSION, "post", return_value=resp):
            out = scrapers.scrape_venuepilot("https://www.ashkenaz.com/", "ua", account_id=1, tz=PACIFIC)
        when = datetime.fromisoformat(out[0]["date"]).astimezone(PACIFIC)
        self.assertEqual((when.hour, when.minute), (20, 0))

    def test_sf_sources_registered(self):
        names = {v["name"] for v in sf_scrapers.SF_VENUES}
        for n in ("Stanford Events", "San Jose State Events", "UC Berkeley Events", "Luma calendars (SF Bay Area)",
                  "Ivy Room (own calendar)", "Ashkenaz (own calendar)"):
            self.assertIn(n, names)


if __name__ == "__main__":
    unittest.main()
