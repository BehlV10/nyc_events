"""Venue discovery: ranking aggregator-only venues, finding their sites, checking what a probe found."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import discover_venues as dv  # noqa: E402
import scrapers  # noqa: E402

NOW = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)


def _ev(name, venue, days, **kw):
    return {"name": name, "venue": venue, "date": (NOW + timedelta(days=days)).isoformat(), "url": "https://x.test/e", **kw}


def _aggregator(name, events, filler=20):
    """A source that lists many venues (so it counts as an aggregator)."""
    return {"venue": name, "events": events + [_ev(f"Filler {i}", f"Filler Venue {i}", 3) for i in range(filler)]}


class Names(unittest.TestCase):
    def test_norm_matches_variants(self):
        self.assertEqual(dv.norm("SOB's"), dv.norm("SOBs"))
        self.assertEqual(dv.norm("The Bell House (Brooklyn, NY)"), "bell house")
        self.assertEqual(dv.norm("Ambassador Theatre-NY (New York, NY)"), "ambassador theatre")
        self.assertEqual(dv.norm("Union Pool - Brooklyn"), "union pool")
        self.assertEqual(dv.norm("Barbès NY"), "barbes")

    def test_placeholders_are_not_venues(self):
        for raw in ("TBA", "Chelsea (RSVP for address)", "Online", "Brooklyn"):
            self.assertTrue(dv._GENERIC_VENUE.match(raw) or dv._GENERIC_VENUE.match(dv.norm(raw)), raw)

    def test_guesses_spell_the_name(self):
        g = dv._guesses({"key": dv.norm("Saint Vitus Bar")})
        self.assertIn("https://saintvitusbar.com/", g)
        self.assertIn("https://saintvitus.com/", g)
        self.assertEqual(dv._guesses({"key": "abc"}), [])


class Location(unittest.TestCase):
    def test_hudson_separates_new_jersey(self):
        self.assertTrue(dv._in_region((40.7209, -74.0007)))    # SoHo
        self.assertTrue(dv._in_region((40.8676, -73.9212)))    # Inwood
        self.assertTrue(dv._in_region((40.5795, -74.1502)))    # Staten Island
        self.assertFalse(dv._in_region((40.7178, -74.0431)))   # Jersey City
        self.assertFalse(dv._in_region((40.7357, -74.1724)))   # Newark
        self.assertFalse(dv._in_region((40.8500, -73.9700)))   # Fort Lee

    def test_addresses(self):
        self.assertTrue(dv._address_outside_region("1 Center St, Newark, NJ 07102"))
        self.assertTrue(dv._address_outside_region("2400 Hempstead Tpke, Elmont, NY 11003"))
        self.assertTrue(dv._address_outside_region("13 Main St, Tarrytown, NY 10591"))
        self.assertFalse(dv._address_outside_region("149 7th St, Brooklyn, NY 11215"))
        self.assertFalse(dv._address_outside_region("31-01 Vernon Blvd, Astoria, NY 11106"))
        self.assertIsNone(dv._address_outside_region("Brooklyn"))
        self.assertTrue(dv.page_outside_region("910 Fairfield Ave, Bridgeport, CT 06605"))
        self.assertFalse(dv.page_outside_region("555 E 4th St, New York, NY 10009"))


class Rank(unittest.TestCase):
    def test_ranks_by_distinct_shows_and_skips_covered_and_outside(self):
        club = [_ev(f"Night {i}", "Club Uno", i % 30 + 1, url=f"https://clubuno.test/e{i}") for i in range(20)]
        broadway = [_ev("Same Musical", "Big Theatre (New York, NY)", d) for d in range(1, 40)]
        covered = [_ev("Jazz", "Covered Room", 2)]
        jersey = [_ev(f"Show {i}", "Jersey Hall", 3, lat=40.7357, lng=-74.1724) for i in range(30)]
        past = [_ev("Old", "Past Venue", -3)]
        sources = [_aggregator("DoNYC Citywide", club + broadway + covered + jersey + past),
                   {"venue": "Covered Room (own calendar)", "events": [_ev("Jazz", "Covered Room", 2)]}]
        ranked = dv.rank(sources, now=NOW)
        names = [c["name"] for c in ranked]
        self.assertEqual(names[0], "Club Uno")
        self.assertNotIn("Covered Room", names)
        self.assertNotIn("Jersey Hall", names)
        self.assertNotIn("Past Venue", names)
        top = ranked[0]
        self.assertEqual((top["shows"], top["events"]), (20, 20))
        self.assertEqual(top["domains"].most_common(1)[0][0], "clubuno.test")
        big = next(c for c in ranked if c["key"] == "big theatre")
        self.assertEqual(big["shows"], 1)
        self.assertGreater(big["events"], 30)

    def test_events_from_a_scraped_system_count_as_covered(self):
        parks = [_ev("Tree Lighting", "Some Park", 4, url="https://www.nycgovparks.org/events/x")]
        ranked = dv.rank([_aggregator("AllEvents NYC", parks)], now=NOW, known_domains={"nycgovparks.org"})
        self.assertNotIn("some park", [c["key"] for c in ranked])

    def test_ticketing_domains_are_not_websites(self):
        evs = [_ev("A", "Room", 2, url="https://www.ticketweb.com/event/a"),
               _ev("B", "Room", 3, url="https://tickettailor.com/b")]
        cand = dv.rank([_aggregator("DoNYC Citywide", evs)], now=NOW)[0]
        self.assertFalse(cand["domains"])


class Website(unittest.TestCase):
    def test_osm_match_needs_to_be_nearby(self):
        osm = {"club uno": [("https://far.test", (40.60, -73.80)), ("https://clubuno.nyc", (40.7210, -74.0005))]}
        cand = {"key": "club uno", "domains": {}, "coords": (40.7209, -74.0007)}
        self.assertEqual(dv.find_website({**cand, "domains": dv.collections.Counter()}, osm),
                         ("https://clubuno.nyc", "OpenStreetMap"))
        cand_far = {"key": "club uno", "domains": dv.collections.Counter(), "coords": (40.85, -73.88)}
        self.assertEqual(dv.find_website(cand_far, osm), (None, None))

    def test_listing_links_win(self):
        cand = {"key": "x", "domains": dv.collections.Counter({"xclub.test": 3}), "coords": None}
        self.assertEqual(dv.find_website(cand, {}), ("https://xclub.test/", "linked from its listings"))


class Probe(unittest.TestCase):
    def test_same_show(self):
        self.assertTrue(dv.same_show("Harold Night: Rewind!", "Harold Night - Rewind"))
        self.assertTrue(dv.same_show("LUCY (Cooper B. Handy), F.G.S.", "LUCY Cooper B Handy"))
        self.assertFalse(dv.same_show("Jazz Brunch", "Comedy Night"))
        self.assertFalse(dv.same_show("", "Anything"))

    def test_verify_counts_matches_and_additions(self):
        cand = {"sample": [{"name": "Harold Night: Rewind!", "date": "2026-11-24T00:00:00+00:00"}]}
        found = [{"name": "Harold Night - Rewind", "date": "2026-11-24T00:00:00+00:00", "description": "Improv"},
                 {"name": "New Show", "date": "2026-11-25T00:00:00+00:00", "price": "$5"}]
        self.assertEqual(dv.verify(found, cand),
                         {"matched": 1, "own_events": 2, "extra": 1, "with_description": 1, "with_price": 1})

    def test_platforms_found_in_page(self):
        html = ('<a href="https://dice.fm/venue/good-room-abc1">x</a>'
                '<a href="https://www.eventbrite.com/o/some-org-12345678901">y</a>'
                '<div class="elfsight-app-37a80710-aeb6-4589-8153-83f70b603bb0"></div>'
                '<script>window.venuepilotSettings={accountIds: [123]}</script>')
        got = dv.platforms(SimpleNamespace(text=html, url="https://club.test/calendar"))
        kinds = {k for k, _, _ in got}
        self.assertEqual(kinds, {"dice_venue", "eventbrite_org", "elfsight", "venuepilot"})
        self.assertIn(("eventbrite_org", "https://www.eventbrite.com/api/v3/organizers/12345678901/events/", {}), got)
        self.assertTrue(set(kinds) <= set(scrapers.GENERIC_SCRAPERS))

    def test_ticketweb_venue_link_on_a_site(self):
        html = '<a href="https://www.ticketweb.com/venue/night-club-101-new-york-ny/686683">Tickets</a>'
        got = dv.platforms(SimpleNamespace(text=html, url="https://nightclub101.com/"))
        self.assertEqual(got, [("ticketweb_venue", "https://www.ticketweb.com/venue/night-club-101-new-york-ny/686683", {})])

    def test_ticketweb_venue_reads_the_paged_schedule(self):
        calls = []
        real = scrapers.scrape_jsonld
        scrapers.scrape_jsonld = lambda url, ua: calls.append(url) or (
            [{"name": f"Show {len(calls)}", "date": f"2026-12-0{len(calls)}T22:00", "url": f"https://tw.test/{len(calls)}"}]
            if len(calls) < 3 else [])
        try:
            got = scrapers.scrape_ticketweb_venue("https://www.ticketweb.com/venue/x/1", "ua")
        finally:
            scrapers.scrape_jsonld = real
        self.assertEqual([e["name"] for e in got], ["Show 1", "Show 2"])
        self.assertEqual(calls[1], "https://www.ticketweb.com/venue/x/1?page=2")

    def test_rank_keeps_ticketweb_event_links(self):
        evs = [_ev("A", "Room", 2, url="https://www.ticketweb.com/event/a-room-tickets/123?ref=x")]
        cand = next(c for c in dv.rank([_aggregator("DoNYC Citywide", evs)], now=NOW) if c["key"] == "room")
        self.assertEqual(cand["ticketweb_events"], ["https://www.ticketweb.com/event/a-room-tickets/123"])

    def test_outbound_names_the_ticket_platform(self):
        pages = ['<a href="https://www.ticketweb.com/venue/night-club-101/1">t</a>',
                 '<script src="https://widgets.dice.fm/dice-event-list-widget.js"></script>']
        self.assertEqual(set(dv.outbound(pages)), {"TicketWeb venue page", "DICE widget"})


class DiscoveredFile(unittest.TestCase):
    def test_only_sources_are_scraped_with_overrides(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "discovered_sources.json")
            with open(path, "w") as f:
                json.dump({"sources": [
                    {"name": "Room (own calendar)", "url": "https://room.test/events", "scraper": "squarespace",
                     "kwargs": {"venue": "Room", "evil": 1}, "default_category": "music"},
                    {"name": "Bad engine", "url": "https://x.test", "scraper": "nope"},
                    {"name": "Not http", "url": "ftp://x.test", "scraper": "ical"}],
                    "pending": [{"name": "Pending (own calendar)", "url": "https://p.test", "scraper": "ical"}]}, f)
            rows = scrapers.load_discovered_sources(path)
        self.assertEqual([r["name"] for r in rows], ["Room (own calendar)"])
        self.assertEqual(rows[0]["kwargs"], {"venue": "Room"})
        self.assertIs(rows[0]["scraper"], scrapers.scrape_squarespace_listing)

    def test_override_names_venue_and_drops_notices(self):
        fake = lambda url, ua: [{"name": "Thanksgiving", "venue": "X // 1 St"}, {"name": "Party", "venue": "X // 1 St"}]
        run = scrapers._discovered_scraper(fake, "Market Hotel", r"(?i)^thanksgiving$")
        self.assertEqual(run("u", "ua"), [{"name": "Party", "venue": "Market Hotel"}])
        self.assertIs(scrapers._discovered_scraper(fake), fake)

    def test_links_replace_the_feed_url(self):
        feed = "https://calendar.google.com/calendar/ical/x/public/basic.ics"
        fake = lambda url, ua: [{"name": "BS Classes in Prospect Heights", "url": feed},
                                {"name": "Social", "url": feed},
                                {"name": "Gala", "url": "https://venue.example/gala"}]
        run = scrapers._discovered_scraper(fake, links={"Prospect Heights": "https://a.example/ph", "": "https://a.example/cal"})
        self.assertEqual([e["url"] for e in run(feed, "ua")],
                         ["https://a.example/ph", "https://a.example/cal", "https://venue.example/gala"])

    def test_add_pending_skips_known(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "discovered_sources.json")
            with open(path, "w") as f:
                json.dump({"sources": [], "pending": [],
                           "excluded": [{"url": "https://old.test/events", "from_website": "https://old.test/"}]}, f)
            hit = {"found": True, "url": "https://new.test/events", "scraper": "squarespace", "kwargs": {"venue": "New"},
                   "matched": 3, "own_events": 5, "extra": 2, "with_description": 1, "with_price": 0}
            results = [{"name": "New", "website": "https://new.test/", "website_how": "OpenStreetMap", "probe": hit},
                       {"name": "Old", "website": "https://old.test/", "website_how": "OpenStreetMap",
                        "probe": {**hit, "url": "https://old.test/events"}},
                       {"name": "Far", "website": "https://far.test/", "website_how": "OpenStreetMap",
                        "probe": {**hit, "url": "https://far.test/e", "outside": True}},
                       {"name": "Nowhere", "probe": {"found": False, "tried": []}}]  # no website: no url
            self.assertEqual(dv.add_pending(results, path), 1)
            with open(path) as f:
                pending = json.load(f)["pending"]
        self.assertEqual([p["venue"] for p in pending], ["New"])
        self.assertEqual(pending[0]["kwargs"], {"venue": "New"})
        self.assertNotIn("venue_name", pending[0])  # the reader is told the venue itself

    def test_add_pending_names_the_venue_for_readers_that_cant_be_told(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "discovered_sources.json")
            hit = {"found": True, "url": "https://new.test/cal.ics", "scraper": "ical", "kwargs": {},
                   "matched": 3, "own_events": 5, "extra": 2, "with_description": 1, "with_price": 0}
            dv.add_pending([{"name": "New", "website": "https://new.test/", "website_how": "OpenStreetMap",
                             "probe": hit}], path)
            with open(path) as f:
                self.assertEqual(json.load(f)["pending"][0]["venue_name"], "New")


class RepoFile(unittest.TestCase):
    def test_committed_file_loads(self):
        with open(scrapers.DISCOVERED_SOURCES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(len(scrapers.load_discovered_sources()), len(data["sources"]))
        names = [v["name"] for v in scrapers.VENUES if v.get("_discovered")]
        self.assertEqual(len(names), len(set(names)))


class Render(unittest.TestCase):
    """What a page reveals once its JavaScript has run (no browser needed for these checks)."""

    def test_requests_that_point_at_readable_feeds(self):
        reqs = ["https://club.test/wp-json/tribe/events/v1/events?page=2&per_page=10",
                "https://calendar.google.com/calendar/ical/abc%40group.calendar.google.com/public/basic.ics",
                "https://core.service.elfsight.com/p/boot/?page=https%3A%2F%2Fclub.test&w=37a80710-aeb6-4589-8153-83f70b603bb0",
                "https://www.eventbrite.com/api/v3/organizers/12345678901/events/?status=live",
                "https://www.google-analytics.com/g/collect?v=2"]
        f = dv.render_findings("https://club.test/calendar", "<html></html>", reqs)
        got = {(k, u) for k, u, _ in f["candidates"]}
        self.assertIn(("tribe", "https://club.test/wp-json/tribe/events/v1/events"), got)
        self.assertIn(("ical", reqs[1]), got)
        self.assertIn(("elfsight", "https://club.test/calendar"), got)
        self.assertIn(("eventbrite_org", "https://www.eventbrite.com/api/v3/organizers/12345678901/events/"), got)
        self.assertEqual(len(f["candidates"]), 4)

    def test_rendered_html_links_and_structured_data(self):
        html = ('<a href="https://www.ticketweb.com/event/band-room-tickets/14284444">t</a>'
                '<script type="application/ld+json">{"@type" : "MusicEvent", "name": "Band"}</script>')
        f = dv.render_findings("https://club.test/", html, [])
        self.assertEqual(f["ticketweb_events"], ["https://www.ticketweb.com/event/band-room-tickets/14284444"])
        self.assertEqual(f["jsonld_events"], 1)
        self.assertIn("TicketWeb", f["links_to"])

    def test_spots_a_sites_own_event_feed(self):
        page = "https://honeys.nyc/"
        self.assertTrue(dv._looks_like_event_api("https://backend.honeys.nyc/api/events/?preset=marketing", "application/json", page))
        self.assertTrue(dv._looks_like_event_api("https://club.test/api/calendar-events?calId=x", "application/json", "https://club.test/"))
        self.assertFalse(dv._looks_like_event_api("https://backend.honeys.nyc/api/wines/", "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://backend.honeys.nyc/api/events/", "text/html", page))
        self.assertFalse(dv._looks_like_event_api("https://mpc2-prod-28.a.run.app/events?cee=no", "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://honeys.nyc/_serverless/analytics-reporter/facebook/event",
                                                  "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://spothero.com/v1/events/?destination_id=1", "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://capig.acehotel.com/events/abc", "application/json",
                                                  "https://acehotel.com/"))

    def test_eventbrite_organizer_url_is_what_this_repos_reader_takes(self):
        self.assertIn("{id}", dv.EVENTBRITE_ORG_URL)
        f = dv.render_findings("https://club.test/", "<html></html>",
                               ["https://www.eventbrite.com/api/v3/organizers/12345678901/events/?status=live"])
        self.assertEqual([u for k, u, _ in f["candidates"] if k == "eventbrite_org"],
                         [dv.EVENTBRITE_ORG_URL.format(id="12345678901")])

    def test_report_says_what_a_person_should_do(self):
        self.assertEqual(dv._tickets_via({"links_to": ["DICE"], "event_api": ["https://x.test/api/events/"],
                                          "needs_browser": 12}),
                         "DICE, its own JSON feed https://x.test/api/events/, needs a browser (12 events once rendered)")
        self.assertEqual(dv._tickets_via({}), "-")



class Covered(unittest.TestCase):
    def test_name_variants_of_scraped_venues_count_as_covered(self):
        c = dv._Covered()
        c.update(dv.norm(n) for n in ["S.O.B.'s (Sounds of Brazil)", "Fiction Bar/Cafe", "Dizzy's Club", "Berlin Under A"])
        for n in ["SOB's", "Fiction", "Dizzy's Club At Jazz At Lincoln Center", "Berlin"]:
            self.assertIn(dv.norm(n), c, n)
        for n in ["Good Room", "The Bell House", "Club"]:
            self.assertNotIn(dv.norm(n), c, n)

if __name__ == "__main__":
    unittest.main()


class OsmKindsSkipsKnownFeeds(unittest.TestCase):
    def test_hit_on_a_feed_we_already_read_is_not_reported(self):
        from unittest import mock
        place = {"name": "Book Shop", "website": "https://bookshop.example/", "coords": None}
        feed = "https://www.eventbrite.com/api/v3/organizers/1/events/"
        hit = {"found": True, "scraper": "eventbrite_org", "url": feed, "kwargs": {}, "own_events": 4,
               "matched": 0, "extra": 4, "with_description": 0, "with_price": 0, "sample": [], "tried": []}
        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(osm_kinds="bookstores", top=10, workers=1, dry_run=True, recheck=True,
                                   report=os.path.join(tmp, "r.md"), json_out=os.path.join(tmp, "r.json"))
            with mock.patch.object(dv, "osm_kind_places", return_value=[place]), \
                    mock.patch.object(dv, "_city_sources", return_value=[{"name": "Book Shop", "url": feed}]), \
                    mock.patch.object(dv, "load_discovered", return_value={}), \
                    mock.patch.object(dv, "probe_place", return_value=dict(hit)):
                self.assertEqual(dv.main_osm_kinds(args), 0)
            with open(args.json_out) as f:
                out = json.load(f)
        self.assertFalse(out[0]["probe"]["found"])
        self.assertIn("already read", out[0]["probe"]["tried"][-1])
