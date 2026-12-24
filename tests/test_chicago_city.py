"""Chicago subpage: region config, Do312 leads, venue pins, source files and /chicago/ rendering."""

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import chicago_scrapers
import cities
import sf_scrapers
import template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ChicagoRegionTest(unittest.TestCase):
    def test_coordinates_pick_the_side_of_town(self):
        cases = {
            (41.8796, -87.6237): "downtown",     # Art Institute
            (41.8847, -87.6477): "downtown",     # West Loop
            (41.8663, -87.6170): "downtown",     # Field Museum
            (41.9497, -87.6588): "north_side",   # Metro / Wrigleyville
            (42.0106, -87.6696): "north_side",   # Rogers Park
            (41.9002, -87.6866): "west_side",    # Empty Bottle
            (41.9231, -87.7093): "west_side",    # Logan Square
            (41.8576, -87.6575): "south_side",   # Thalia Hall, Pilsen
            (41.7943, -87.5907): "south_side",   # Hyde Park
            (42.0451, -87.6877): "suburbs",      # Evanston
            (41.8850, -87.7840): "suburbs",      # Oak Park
            (41.7508, -88.1535): "suburbs",      # Naperville
            (43.0400, -87.9000): "other",        # Milwaukee
        }
        for (lat, lng), want in cases.items():
            with self.subTest(lat=lat, lng=lng):
                self.assertEqual(cities._chi_region_from_coords(lat, lng), want)

    def test_text_zip_and_names_without_coordinates(self):
        infer = cities.chi_infer_city
        self.assertEqual(infer("Some Bar", "", event={"address": "1354 W Wabansia Ave, Chicago, IL 60642"}), "west_side")
        self.assertEqual(infer("Some Bar", "", event={"address": "Evanston, IL 60201"}), "suburbs")
        self.assertEqual(infer("Schubas", "", event={}), "north_side")
        self.assertEqual(infer("The Fillmore", "", event={"address": "San Francisco, CA 94115"}), "other")
        self.assertEqual(infer("TBA", "", event={"name": "Mystery party"}), "citywide")

    def test_subareas(self):
        self.assertEqual(cities.chi_resolve_subarea("north_side", {"venue": "Green Mill", "address": "Uptown"})[1], "chi_uptown")
        self.assertEqual(cities.chi_resolve_subarea("west_side", {"venue": "The Whistler"})[1], "chi_logan_square")
        self.assertEqual(cities.chi_resolve_subarea("south_side", {"venue": "Nowhere"})[1], "chi_south_other")
        self.assertEqual(cities.chi_resolve_subarea("suburbs", {"venue": "x"}), (None, ""))

    def test_config_is_registered(self):
        self.assertIs(cities.get_city_config("chicago"), cities.CHI_CONFIG)
        self.assertEqual(cities.CHI_CONFIG.tz_name, "America/Chicago")
        # SF keeps its own wording through the new config fields
        self.assertEqual(cities.SF_CONFIG.region_heading, "Bay Area Region")
        self.assertEqual(cities.SF_CONFIG.place_phrase, "the San Francisco Bay Area")


class Do312LeadsTest(unittest.TestCase):
    def test_keeps_only_events_with_their_own_link(self):
        soon = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        listing = [
            {"name": "Temples", "date": soon, "url": "https://www.google.com/search?q=x", "venue": "Thalia Hall",
             "_donyc_path": "/events/a/temples-tickets"},
            {"name": "No Link Show", "date": soon, "url": "https://www.google.com/search?q=y", "venue": "Somewhere",
             "_donyc_path": "/events/a/no-link-show-tickets"},
            {"name": "Self Link", "date": soon, "url": "https://www.google.com/search?q=z", "venue": "Elsewhere",
             "_donyc_path": "/events/a/self-link-tickets"},
        ]
        details = {
            "/events/a/temples-tickets": {"url": "https://ticketweb.com/event/temples-thalia-hall/1", "info": "$40", "free": False, "sold_out": False},
            "/events/a/no-link-show-tickets": {"url": None, "info": None, "free": False, "sold_out": False},
            "/events/a/self-link-tickets": {"url": "https://do312.com/events/a/self-link", "info": None, "free": False, "sold_out": False},
        }
        with mock.patch.object(chicago_scrapers.nyc_scrapers, "scrape_donyc", side_effect=lambda u, ua: listing if "page=" not in u else []), \
                mock.patch.object(chicago_scrapers.nyc_scrapers, "_donyc_detail", side_effect=lambda p, ua, host: details[p]), \
                mock.patch.object(chicago_scrapers, "DO312_DETAILS_PATH", os.devnull + ".nonexistent"), \
                mock.patch.object(chicago_scrapers.time, "sleep"):
            evs = chicago_scrapers.scrape_do312_leads("", "ua", days=1, pages=1)
        self.assertEqual([e["name"] for e in evs], ["Temples"])
        self.assertEqual(evs[0]["url"], "https://ticketweb.com/event/temples-thalia-hall/1")
        self.assertEqual(evs[0]["price"], "$40")
        self.assertNotIn("_donyc_path", evs[0])


class VenuePinsTest(unittest.TestCase):
    def test_pin_fills_only_missing_coordinates(self):
        pins = {"Thalia Hall": [41.85772, -87.6573]}
        e = chicago_scrapers._pin({"venue": "Thalia Hall", "lat": None}, pins)
        self.assertEqual((e["lat"], e["lng"]), (41.85772, -87.6573))
        kept = chicago_scrapers._pin({"venue": "Thalia Hall", "lat": 1.0, "lng": 2.0}, pins)
        self.assertEqual((kept["lat"], kept["lng"]), (1.0, 2.0))

    def test_committed_pins_sit_in_chicagoland(self):
        with open(os.path.join(ROOT, "chi_venue_pins.json"), encoding="utf-8") as f:
            pins = json.load(f)["pins"]
        self.assertGreater(len(pins), 100)
        for venue, (lat, lng) in pins.items():
            self.assertFalse(cities.chi_outside_area(lat, lng), venue)


class SourceFilesTest(unittest.TestCase):
    def test_every_source_file_loads(self):
        self.assertGreater(len(chicago_scrapers.load_chi_discovered_sources()), 30)
        self.assertGreater(len(chicago_scrapers.load_chi_eventbrite_sources()), 20)
        self.assertGreater(len(chicago_scrapers.load_chi_meetup_group_sources()), 150)
        names = [v["name"] for v in chicago_scrapers.CHI_VENUES]
        self.assertEqual(len(names), len(set(names)), "source names must be unique (they key the cache)")

    def test_nothing_left_pending(self):
        for name in ("chi_discovered_sources.json", "chi_eventbrite_organizers.json"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                self.assertEqual(json.load(f).get("pending") or [], [], name)


class SfDefaultsUnchangedTest(unittest.TestCase):
    """The SF scrapers took city parameters for Chicago; their defaults must stay the Bay Area's."""

    def test_defaults(self):
        import inspect
        self.assertEqual(inspect.signature(sf_scrapers.scrape_ticketmaster_sf).parameters["center"].default, sf_scrapers.SF_CENTER)
        self.assertEqual(inspect.signature(sf_scrapers.scrape_resident_advisor_sf).parameters["area_id"].default, 218)
        self.assertEqual(inspect.signature(sf_scrapers.scrape_luma_sf).parameters["place_id"].default, "discplace-BDj7GNbGlsF7Cka")

    def test_ics_reads_floating_times_in_the_given_zone(self):
        body = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Show\nDTSTART:20991231T200000\nEND:VEVENT\nEND:VCALENDAR"
        resp = mock.Mock(text=body, raise_for_status=lambda: None)
        with mock.patch.object(sf_scrapers._SESSION, "get", return_value=resp):
            pac = sf_scrapers.scrape_ics_sf("https://x/cal.ics", "ua")[0]["date"]
            cen = sf_scrapers.scrape_ics_sf("https://x/cal.ics", "ua", tz=cities.CENTRAL)[0]["date"]
        self.assertTrue(pac.startswith("2100-01-01T04:00"))
        self.assertTrue(cen.startswith("2100-01-01T02:00"))


class ChicagoPageTest(unittest.TestCase):
    def test_render(self):
        soon = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
        payload = {
            "city": "chicago",
            "weather": {"temp": 30, "icon": "❄️", "label": "Snow"},
            "venues": [{"venue": "Test feed", "venue_url": "https://example.com", "error": None, "events": [
                {"name": "Pilsen Punk Night", "date": soon, "url": "https://example.com/a", "venue": "Thalia Hall",
                 "lat": 41.85772, "lng": -87.6573, "category": "music"},
                {"name": "Evanston Book Talk", "date": soon, "url": "https://example.com/b", "venue": "Bookends",
                 "address": "Evanston, IL 60201", "category": "books"},
            ]}],
        }
        ctx = {}
        html, _ = template.render_page(payload, split_deferred=True, context_out=ctx, city_config=cities.CHI_CONFIG)
        self.assertIn("Chicago Fun Events", html)
        self.assertIn("Pilsen Punk Night", html)
        self.assertIn("South Side", html)
        self.assertIn("Suburbs", html)
        self.assertIn("timeZone: 'America/Chicago'", html)
        self.assertIn("All Chicago", html)
        self.assertIn("Chicago Area", html)
        self.assertNotIn("Bay Area", html)
        self.assertNotIn('data-city="all">All Boroughs', html)
        self.assertEqual(template._tz(), template.EASTERN)  # reset after render

    def test_do312_tnew_links(self):
        import chicago_scrapers as cs
        self.assertEqual(cs._fix_do312_link("https://goodmantheatre.org/18055/18087"),
                         "https://my.goodmantheatre.org/18055/18087")
        self.assertIsNone(cs._fix_do312_link("https://athenaeumcenter.org/2557/2564"))
        self.assertEqual(cs._fix_do312_link("https://thaliahallchicago.com/shows/x"), "https://thaliahallchicago.com/shows/x")

    def test_api_day_files(self):
        import json
        import tempfile
        import server
        soon = datetime.now(timezone.utc) + timedelta(days=1)
        payload = {"city": "chicago", "weather": {}, "venues": [{"venue": "Feed", "venue_url": "https://example.com",
                   "error": None, "events": [{"name": "Pilsen Punk Night", "date": soon.isoformat(),
                   "url": "https://example.com/a", "venue": "Thalia Hall", "lat": 41.85772, "lng": -87.6573,
                   "category": "music"}]}]}
        ctx = {}
        template.render_page(payload, split_deferred=True, context_out=ctx, city_config=cities.CHI_CONFIG)
        with tempfile.TemporaryDirectory() as d:
            server._write_sf_api_files(d, ctx, cities.CHI_CONFIG, city="chicago")
            index = json.load(open(os.path.join(d, "api", "v1", "index.json")))
            self.assertEqual(index["city"], "chicago")
            evs = [e for day in index["days"] for e in json.load(open(os.path.join(
                d, "api", "v1", "days", day["date"] + ".json")))["events"]]
            ev = next(e for e in evs if e["title"] == "Pilsen Punk Night")
            self.assertEqual(ev["area"], "south_side")
            self.assertTrue(ev["start"].endswith(("-06:00", "-05:00")))
            self.assertIn("/chicago", index["days"][0]["url"])


class SeasonalDisplaysTest(unittest.TestCase):
    """Holiday light shows and markets listed once per open night, so they reach the day files."""

    def _run(self, **kw):
        import scrapers
        today = datetime.now(cities.CENTRAL).date()
        args = dict(name="ZooLights", venue="Lincoln Park Zoo", address="2001 N Clark St, Chicago, IL 60614",
                    start=(today - timedelta(days=3)).isoformat(), end=(today + timedelta(days=6)).isoformat(),
                    description="Lights.", open_time="16:30", close_time="21:00", tz="America/Chicago",
                    lat=41.9211, lng=-87.634)
        args.update(kw)
        return today, scrapers.scrape_seasonal_nights("https://www.lpzoo.org/event/zoolights/", "ua", **args)

    def test_one_listing_per_open_night_from_today(self):
        today, evs = self._run(closed=((datetime.now(cities.CENTRAL).date() + timedelta(days=2)).isoformat(),))
        days = [datetime.fromisoformat(e["date"]).astimezone(cities.CENTRAL) for e in evs]
        self.assertEqual(len(evs), 6)  # today..today+6 minus the closed night
        self.assertEqual(days[0].date(), today)
        self.assertNotIn(today + timedelta(days=2), [d.date() for d in days])
        self.assertTrue(all((d.hour, d.minute) == (16, 30) for d in days))
        end = datetime.fromisoformat(evs[0]["end"]).astimezone(cities.CENTRAL)
        self.assertEqual((end.date(), end.hour), (today, 21))
        self.assertEqual((evs[0]["lat"], evs[0]["lng"]), (41.9211, -87.634))

    def test_weekdays_untimed_and_finished_runs(self):
        today, evs = self._run(open_time=None, close_time=None, weekdays=(5, 6))
        self.assertTrue(evs and all(datetime.fromisoformat(e["date"]).astimezone(cities.CENTRAL).weekday() in (5, 6) for e in evs))
        self.assertTrue(all(e["_time_unknown"] for e in evs))
        _, gone = self._run(start=(today - timedelta(days=30)).isoformat(), end=(today - timedelta(days=1)).isoformat())
        self.assertEqual(gone, [])

    def test_registered_displays_are_valid(self):
        from datetime import date
        names = [v["name"] for v in chicago_scrapers.CHI_VENUES]
        for v in chicago_scrapers.CHI_SEASONAL_DISPLAYS:
            self.assertIn(v["name"], names)
            kw = v["kwargs"]
            self.assertTrue(v["url"].startswith("https://"))
            self.assertNotIn("christkindlmarket.com", v["url"])  # serves casino spam
            start, end = date.fromisoformat(kw["start"]), date.fromisoformat(kw["end"])
            self.assertLess(start, end)
            self.assertTrue(all(start <= date.fromisoformat(d) <= end for d in kw.get("closed", ())))
            self.assertEqual(kw["tz"], "America/Chicago")
            self.assertTrue(chicago_scrapers.near_chicago({"lat": kw["lat"], "lng": kw["lng"], "venue": kw["venue"]}))

    def test_nightly_listings_reach_the_api_day_files(self):
        import json
        import tempfile
        import server
        _, evs = self._run()
        payload = {"city": "chicago", "weather": {}, "venues": [
            {"venue": "Lincoln Park Zoo ZooLights", "venue_url": "https://www.lpzoo.org/event/zoolights/", "error": None, "events": evs}]}
        ctx = {}
        html, _ = template.render_page(payload, split_deferred=True, context_out=ctx, city_config=cities.CHI_CONFIG)
        self.assertIn("ZooLights", html)
        with tempfile.TemporaryDirectory() as d:
            server._write_sf_api_files(d, ctx, cities.CHI_CONFIG, city="chicago")
            index = json.load(open(os.path.join(d, "api", "v1", "index.json")))
            hits = [e for day in index["days"] for e in json.load(open(os.path.join(
                d, "api", "v1", "days", day["date"] + ".json")))["events"] if e["title"] == "ZooLights"]
        self.assertGreaterEqual(len(hits), 5)
        self.assertEqual(len({h["start"][:10] for h in hits}), len(hits))
        self.assertTrue(all(h["time_known"] and "T16:30:00" in h["start"] for h in hits))


if __name__ == "__main__":
    unittest.main()
