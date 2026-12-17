"""SF Bay Area bookstores, public city/park calendars and Meetup group sources."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sf_scrapers
from sf_direct_enrichment import is_blocked_aggregator_url


def _resp(text=""):
    r = MagicMock()
    r.status_code = 200
    r.text = text
    r.raise_for_status = MagicMock()
    return r


def _ics(*events):
    body = "".join(
        "BEGIN:VEVENT\r\n" + "".join(f"{k}:{v}\r\n" for k, v in ev.items()) + "END:VEVENT\r\n"
        for ev in events
    )
    return "BEGIN:VCALENDAR\r\n" + body + "END:VCALENDAR\r\n"


def _future(days=3, hour=18):
    d = datetime.now(sf_scrapers.PACIFIC).date() + timedelta(days=days)
    return datetime(d.year, d.month, d.day, hour, 0)


class SourcesRegisteredTest(unittest.TestCase):
    def test_new_sources_registered_and_direct(self):
        names = {v["name"] for v in sf_scrapers.SF_VENUES}
        expected = {
            "City Lights Booksellers", "Commonwealth Club World Affairs", "Green Apple Books",
            "Kepler's Books (Menlo Park)", "Mrs. Dalloway's (Berkeley)", "Mechanics' Institute",
            "Litquake", "Salesforce Park", "SF Rec & Park: Mobile Rec",
            "SF Rec & Park: Volunteer Days", "Gardens of Golden Gate Park", "BAMPFA (Berkeley)",
            "City of Berkeley Events", "Contra Costa County Library", "Alameda County Library",
            "Palo Alto City Library",
        }
        self.assertEqual(expected - names, set())
        for v in sf_scrapers.SF_VENUES:
            if v["name"] in expected:
                self.assertFalse(is_blocked_aggregator_url(v["url"]), v["url"])

    def test_source_names_unique(self):
        names = [v["name"] for v in sf_scrapers.SF_VENUES]
        self.assertEqual(len(names), len(set(names)))


class IcsTest(unittest.TestCase):
    def test_drops_cancelled_and_skipped_titles(self):
        start = _future().strftime("%Y%m%dT%H%M%S")
        feed = _ics(
            {"SUMMARY": "Bluegrass Breeze", "DTSTART": start},
            {"SUMMARY": "Vinyasa Yoga / CANCELLED", "DTSTART": start},
            {"SUMMARY": "Reading Room + Recess Cart", "DTSTART": start},
        )
        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(feed)
            evs = sf_scrapers.scrape_ics_sf("https://x/ical", "ua", venue="Salesforce Park", skip_pattern=r"recess cart")
        self.assertEqual([e["name"] for e in evs], ["Bluegrass Breeze"])
        self.assertEqual(evs[0]["venue"], "Salesforce Park")

    def test_use_location_names_each_venue(self):
        start = _future().strftime("%Y%m%dT%H%M%S")
        feed = _ics(
            {"SUMMARY": "Mobile Rec at Palega", "DTSTART": start,
             "LOCATION": "Palega Recreation Center - 500 Felton Street  San Francisco CA 94134"},
            {"SUMMARY": "EcoCenter Volunteer Workparty", "DTSTART": start, "LOCATION": " -      "},
        )
        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(feed)
            evs = sf_scrapers.scrape_ics_sf("https://x/ical", "ua", venue="SF Rec & Park", use_location=True)
        by = {e["name"]: e for e in evs}
        self.assertEqual(by["Mobile Rec at Palega"]["venue"], "Palega Recreation Center")
        self.assertEqual(by["Mobile Rec at Palega"]["address"], "500 Felton Street San Francisco CA 94134")
        self.assertEqual(by["EcoCenter Volunteer Workparty"]["venue"], "SF Rec & Park")

    def test_date_only_entry_marked_time_unknown(self):
        feed = _ics({"SUMMARY": "Plant Sale", "DTSTART": _future().strftime("%Y%m%d")})
        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(feed)
            evs = sf_scrapers.scrape_ics_sf("https://x/ical", "ua", venue="Garden")
        self.assertTrue(evs[0].get("_time_unknown"))


class GenericCardsSkipTest(unittest.TestCase):
    def test_skip_pattern_drops_virtual_cards(self):
        day = _future(days=4, hour=19)
        when = f"{day:%A, %B} {day.day}, {day.year}, 7:00 pm PST"
        page = (
            f'<div class="list-item-block"><p>{when}</p><h3><a href="/events/a/">In-store reading</a></h3>'
            '<span>Instore Event</span></div>'
            f'<div class="list-item-block"><p>{when}</p><h3><a href="/events/b/">Online launch</a></h3>'
            '<span>Virtual Event</span></div>'
        )
        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(page)
            evs = sf_scrapers.scrape_generic_cards_sf(
                "https://citylights.com/events/", "ua", selector=".list-item-block",
                venue="City Lights Booksellers", category="books", skip_pattern=r"\bvirtual\b",
            )
        self.assertEqual([e["name"] for e in evs], ["In-store reading"])
        self.assertEqual(evs[0]["url"], "https://citylights.com/events/a/")


class CommonwealthClubTest(unittest.TestCase):
    def test_reads_utc_times_and_venue_and_drops_postponed(self):
        d1 = datetime.now(sf_scrapers.PACIFIC).date() + timedelta(days=3)
        d2 = d1 + timedelta(days=1)
        listing = (
            f'<a href="/events/{d1}/longevity-trap">The Longevity Trap</a>'
            f'<a href="/events/{d1}/longevity-trap">Info &amp; Tickets</a>'
            f'<a href="/events/{d2}/quantum-threat">The Quantum Threat</a>'
            f'<a href="/events/{d2}/quantum-threat">Postponed</a>'
            '<a href="/events/climate-one">Climate One</a>'
        )
        start_utc = datetime(d1.year, d1.month, d1.day, 17, 30) + timedelta(hours=8)
        detail = (
            '<script type="application/ld+json">' + json.dumps({
                "@type": "Event", "name": "The Longevity Trap",
                "startDate": start_utc.strftime("%Y-%m-%dT%H:%M:%S"),
                "location": {"@type": "Place", "name": "Lafayette Public Library",
                             "address": {"streetAddress": "3491 Mt Diablo Blvd", "addressLocality": "Lafayette", "addressRegion": "CA"}},
            }) + "</script>"
        )
        calls = []

        def fake_get(url, **_kw):
            calls.append(url)
            return _resp(listing if url.endswith("/events") else detail)

        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.get.side_effect = fake_get
            evs = sf_scrapers.scrape_commonwealth_club("https://www.commonwealthclub.org/events", "ua")
        self.assertEqual(len(evs), 1)
        ev = evs[0]
        self.assertEqual(ev["venue"], "Lafayette Public Library")
        self.assertIn("Lafayette", ev["address"])
        local = datetime.fromisoformat(ev["date"]).astimezone(sf_scrapers.PACIFIC)
        self.assertEqual((local.hour, local.minute), (17, 30))
        self.assertFalse(any("quantum" in u for u in calls), "postponed events are not fetched")


class MeetupGroupsTest(unittest.TestCase):
    def test_loader_builds_group_sources(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"groups": [
                {"slug": "sf-fun-run", "category": "sports"},
                {"slug": "SF-Fun-Run"},
                {"slug": "bad slug/../x"},
                {"slug": "baysocials"},
            ]}, f)
        try:
            srcs = sf_scrapers._load_sf_meetup_group_sources(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual([s["url"] for s in srcs], [
            "https://www.meetup.com/sf-fun-run/events/",
            "https://www.meetup.com/baysocials/events/",
        ])
        self.assertEqual(srcs[0]["default_category"], "sports")
        self.assertEqual(srcs[1]["default_category"], "community")

    def test_missing_file_gives_no_sources(self):
        self.assertEqual(sf_scrapers._load_sf_meetup_group_sources("/nonexistent/x.json"), [])

    def test_groups_file_is_registered(self):
        with open(sf_scrapers.SF_MEETUP_GROUPS_FILE, encoding="utf-8") as f:
            slugs = [g["slug"] for g in json.load(f)["groups"]]
        names = {v["name"] for v in sf_scrapers.SF_VENUES}
        for slug in slugs:
            self.assertIn(f"Meetup group: {slug}", names)

    def test_default_category_fills_generic_events(self):
        ev_time = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        src = {"name": "Meetup group: test-default-cat", "url": "https://www.meetup.com/x/events/", "ua": "ua",
               "default_category": "outdoors",
               "scraper": lambda *_a, **_k: [
                   {"name": "Hike", "date": ev_time, "url": "https://www.meetup.com/x/events/1/", "venue": "Mt Tam",
                    "lat": 37.92, "lng": -122.58, "category": "community"},
                   {"name": "Trivia", "date": ev_time, "url": "https://www.meetup.com/x/events/2/", "venue": "Bar",
                    "lat": 37.77, "lng": -122.42, "category": "trivia"},
               ]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(sf_scrapers, "SF_CACHE_DIR", tmp):
            res = sf_scrapers._scrape_sf_one(src, force=True)
        cats = {e["name"]: e["category"] for e in res["events"]}
        self.assertEqual(cats, {"Hike": "outdoors", "Trivia": "trivia"})


if __name__ == "__main__":
    unittest.main()


class PacificEnginesTest(unittest.TestCase):
    def test_ical_floating_times_use_given_zone(self):
        import scrapers
        day = _future(days=5, hour=19)
        feed = _ics({"SUMMARY": "Trivia Night", "DTSTART": day.strftime("%Y%m%dT%H%M%S")})
        with patch.object(scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(feed)
            evs = sf_scrapers.SF_GENERIC_SCRAPERS["ical"]("https://x/cal.ics", "ua")
        local = datetime.fromisoformat(evs[0]["date"]).astimezone(sf_scrapers.PACIFIC)
        self.assertEqual(local.hour, 19)

    def test_ical_default_is_still_eastern(self):
        import scrapers
        dt = scrapers._ical_parse_dt("DTSTART", "20270105T190000")
        self.assertEqual(dt.utcoffset(), timedelta(hours=-5))

    def test_discovered_loader_uses_pacific_engines(self):
        rows = {"sources": [
            {"name": "Ale Hall (own calendar)", "url": "https://alehall.example/cal.ics", "scraper": "ical",
             "venue_name": "Ale Hall", "default_category": "food"},
            {"name": "Unknown engine", "url": "https://x.example/", "scraper": "no_such_engine"},
        ], "pending": [{"name": "Not yet", "url": "https://p.example/", "scraper": "ical"}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(rows, f)
        try:
            srcs = sf_scrapers.load_sf_discovered_sources(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual([s["name"] for s in srcs], ["Ale Hall (own calendar)"])
        self.assertEqual(srcs[0]["default_category"], "food")

    def test_eventbrite_organizer_loader(self):
        rows = {"sources": [
            {"id": "123456789", "kind": "organizer", "name": "Oakland Brew Crawls", "category": "food"},
            {"id": "notanid", "kind": "organizer", "name": "Bad"},
        ], "pending": [{"id": "987654321", "kind": "organizer", "name": "Held vendor"}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(rows, f)
        try:
            srcs = sf_scrapers.load_sf_eventbrite_sources(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(len(srcs), 1)
        self.assertEqual(srcs[0]["url"], "https://www.eventbrite.com/api/v3/organizers/123456789/events/")
        self.assertIs(srcs[0]["scraper"], sf_scrapers.scrape_eventbrite_organizer_sf)
        self.assertEqual(srcs[0]["kwargs"], {"category": "food"})


class DiscoverySfModeTest(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import importlib
        import discover_venues
        self.dv = importlib.reload(discover_venues)
        self.dv.configure_city("sf")

    def tearDown(self):
        import importlib
        importlib.reload(self.dv)  # back to the NYC defaults for other tests

    def test_sf_settings(self):
        dv = self.dv
        self.assertTrue(dv.DISCOVERED_FILE.endswith("sf_discovered_sources.json"))
        self.assertTrue(dv._in_region((37.77, -122.42)))
        self.assertFalse(dv._in_region((40.71, -74.0)))
        self.assertFalse(dv._address_outside_region("2100 Mission St, San Francisco, CA 94110"))
        self.assertTrue(dv._address_outside_region("1 Main St, Brooklyn, NY 11201"))
        self.assertIs(dv._engines(), sf_scrapers.SF_GENERIC_SCRAPERS)
        self.assertTrue(dv._GENERIC_VENUE.match("San Francisco"))

    def test_probe_place_needs_two_structured_events(self):
        dv = self.dv
        soon = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
        cands = [("html_cards", "https://brew.example/events", {}),
                 ("ical", "https://brew.example/a.ics", {}),
                 ("tribe", "https://brew.example/wp-json/tribe/events/v1/events", {})]
        engines = {
            "html_cards": lambda *a, **k: [{"name": "x", "date": soon}] * 5,
            "ical": lambda *a, **k: [{"name": "Only one", "date": soon}],
            "tribe": lambda *a, **k: [{"name": "Trivia", "date": soon}, {"name": "Live Music", "date": soon}],
        }
        with patch.object(dv, "candidates", return_value=cands), patch.object(dv, "_engines", return_value=engines):
            r = dv.probe_place({"name": "Brew Co", "website": "https://brew.example/"}, "ua")
        self.assertTrue(r["found"])
        self.assertEqual(r["scraper"], "tribe")
        self.assertEqual(r["own_events"], 2)
