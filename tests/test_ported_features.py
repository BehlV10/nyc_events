"""Tests for features ported from Boston events and the new high-yield NYC feeds.

Run via:
  python -m unittest discover tests
"""

import json
from html import unescape as html_unescape
import os
import re
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import scrapers  # noqa: E402
import venues_geo  # noqa: E402
from scrapers import (  # noqa: E402
    EASTERN,
    UA_CHROME,
    _clean_scraped_events,
    fix_doubled_url,
    guess_category,
    is_kid_family_event,
    is_placeholder_or_closed_event,
    is_standing_exhibit,
    is_utility_event,
    sanitize_event_url,
)
from template import _merge_duplicates, group_by_date, render_page  # noqa: E402


def _future_local(days, hour, minute=0):
    d = (datetime.now(EASTERN) + timedelta(days=days)).date()
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)


def _resp(text=None, payload=None, status=200):
    r = MagicMock()
    r.status_code = status
    r.text = text if text is not None else json.dumps(payload)
    r.content = r.text.encode()
    r.json = MagicMock(return_value=payload)
    r.raise_for_status = MagicMock()
    return r


def _local(iso):
    return datetime.fromisoformat(iso).astimezone(EASTERN)


class TestFiltersAndCleanup(unittest.TestCase):
    def test_moved_to_and_everyday_placeholders(self):
        self.assertTrue(is_placeholder_or_closed_event("[moved to Brooklyn Steel!] Some Band"))
        self.assertTrue(is_placeholder_or_closed_event("Volunteer Opportunities Everyday"))
        self.assertFalse(is_placeholder_or_closed_event("Moved by the Spirit: Gospel Night"))

    def test_fix_doubled_and_sanitize_urls(self):
        self.assertEqual(fix_doubled_url("https://venue.comhttps://venue.com/e/1"), "https://venue.com/e/1")
        share = "https://x.com/share?u=https://venue.com/e/1"
        self.assertEqual(fix_doubled_url(share), share)
        self.assertEqual(sanitize_event_url("/events/1", fallback="https://v.com"), "https://v.com")
        self.assertEqual(sanitize_event_url("https://v.com/cdn-cgi/l/email-protection#x", fallback="F"), "F")
        self.assertEqual(sanitize_event_url("https://v.com/e/1"), "https://v.com/e/1")

    def test_standing_exhibit_from_donyc_start_date(self):
        occ = _future_local(2, 10)
        start = occ - timedelta(days=60)
        url = f"https://donyc.com/events/{start.year}/{start.month}/{start.day}/photo-show"
        e = {"name": "Photo Show", "url": url, "venue": "Museum of the City of New York",
             "date": occ.astimezone(timezone.utc).isoformat()}
        self.assertTrue(is_standing_exhibit(e))
        e["venue"] = "Brooklyn Bowl"  # not a museum-type venue
        self.assertFalse(is_standing_exhibit(e))
        self.assertTrue(is_standing_exhibit({"name": "Winter Coat Drive!"}))

    def test_utility_and_family_categories(self):
        self.assertTrue(is_utility_event("ESOL Conversation Group"))
        self.assertFalse(is_utility_event("Sunday Sessions with DJ Spinna"))
        self.assertTrue(is_kid_family_event("Toddler Storytime"))
        self.assertFalse(is_kid_family_event("Childish Gambino Tribute Night"))
        self.assertEqual(guess_category("Resume Help Workshop", "community"), "services")
        self.assertEqual(guess_category("Baby Rave at the Library", "music"), "family")
        self.assertEqual(guess_category("Techno Night", "community"), "clubbing")

    def test_clean_scraped_events(self):
        when = _future_local(3, 20).astimezone(timezone.utc).isoformat()
        out = _clean_scraped_events([
            {"name": "Rock &amp; Roll Night", "date": when, "url": "https://a.comhttps://a.com/e/1"},
            {"name": "Rock & Roll Night", "date": when, "url": "https://a.com/e/1"},  # exact repeat
            {"name": "Virtual: Book Talk", "date": when},
            {"name": "Coding Hangout", "date": when, "venue": "Online"},
            {"name": "CANCELLED - Jazz Brunch", "date": when},
        ])
        self.assertEqual([e["name"] for e in out], ["Rock & Roll Night"])
        self.assertEqual(out[0]["url"], "https://a.com/e/1")

    def test_online_titles_dropped_but_hybrid_and_lookalikes_kept(self):
        when = _future_local(3, 20).astimezone(timezone.utc).isoformat()
        names = ["NYC Online Speed Dating (56+)", "Book Club on Zoom", "ONLINE LIVE- Word Game Party",
                 "Writing Workshop (In-Person & Online)", "Zoom Out: Photography Walk", "Virtual Reality Arcade Night"]
        out = _clean_scraped_events([{"name": n, "date": when} for n in names])
        self.assertEqual([e["name"] for e in out],
                         ["Writing Workshop (In-Person & Online)", "Zoom Out: Photography Walk", "Virtual Reality Arcade Night"])


class TestFeedScrapers(unittest.TestCase):
    def test_resident_advisor_local_time_and_pagination(self):
        start = _future_local(2, 22).strftime("%Y-%m-%dT%H:%M:%S.000")
        page1 = {"data": {"eventListings": {"totalResults": 101, "data": [
            {"event": {"title": "Techno Tuesday", "startTime": start, "cost": "15",
                       "contentUrl": "/events/1", "venue": {"name": "Nowadays", "address": "56-06 Cooper Ave; Ridgewood"}}}]}}}
        page2 = {"data": {"eventListings": {"totalResults": 101, "data": [
            {"event": {"title": "House Wednesday", "startTime": start, "cost": "",
                       "contentUrl": "/events/2", "venue": {"name": "Elsewhere", "address": ""}}}]}}}
        with patch("scrapers._SESSION.post", side_effect=[_resp(payload=page1), _resp(payload=page2)]) as post:
            events = scrapers.scrape_resident_advisor("https://ra.co/events/us/newyorkcity", UA_CHROME)
        self.assertEqual(post.call_count, 2)
        body = post.call_args_list[1][1]["json"]
        self.assertIn("$page: Int", body["query"])
        self.assertEqual(body["variables"]["page"], 2)
        self.assertEqual(len(events), 2)
        self.assertEqual(_local(events[0]["date"]).hour, 22)  # was shifted to 5pm when treated as UTC
        self.assertEqual(events[0]["price"], "$15")
        self.assertIn("Ridgewood", events[0]["address"])

    def test_resident_advisor_venue_metadata_and_coordinates(self):
        start = _future_local(2, 22).strftime("%Y-%m-%dT22:00:00.000")
        page1 = {"data": {"eventListings": {"totalResults": 1, "data": [
            {"event": {"title": "Bossa Tech", "startTime": start, "cost": "Free",
                       "contentUrl": "/events/123",
                       "venue": {"name": "Bossa Nova Civic Club", "address": "1271 Myrtle Ave, Brooklyn, NY",
                                 "website": "http://bossanovacivicclub.com", "contentUrl": "/clubs/71292",
                                 "location": {"latitude": 40.6980, "longitude": -73.9280}}}}]}}}
        with patch("scrapers._SESSION.post", return_value=_resp(payload=page1)):
            events = scrapers.scrape_resident_advisor("https://ra.co/events/us/newyorkcity", UA_CHROME)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["venue"], "Bossa Nova Civic Club")
        self.assertEqual(events[0]["lat"], 40.6980)
        self.assertEqual(events[0]["lng"], -73.9280)
        self.assertEqual(events[0]["venue_url"], "http://bossanovacivicclub.com")
        self.assertEqual(events[0]["price"], "Free")
        # Ensure venues_geo recognizes it
        geo = venues_geo.resolve_event_geo({"venue": "Bossa Nova Civic Club"})
        self.assertIsNotNone(geo)
        self.assertIn("Bushwick", geo["neighborhood"])

    def test_eventbrite_exact_time_from_server_data(self):
        day = _future_local(5, 0).date()
        page = f"""<html><script>window.__SERVER_DATA__ = {{"search_data": {{"events": {{"results": [
            {{"eventbrite_event_id": "1234567890", "name": "Sunrise Run", "start_date": "{day}",
              "start_time": "07:30", "timezone": "America/New_York"}}]}}}}}};
            window.other = 1;</script>
          <script type="application/ld+json">{{"@type": "ItemList", "itemListElement": [
            {{"item": {{"@type": "Event", "name": "Sunrise Run", "startDate": "{day}",
              "url": "https://www.eventbrite.com/e/sunrise-run-tickets-1234567890"}}}},
            {{"item": {{"@type": "Event", "name": "Night Market", "startDate": "{day}",
              "url": "https://www.eventbrite.com/e/night-market-tickets-9999999999"}}}}]}}</script></html>"""
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_eventbrite_jsonld("https://www.eventbrite.com/d/ny--new-york/running/", UA_CHROME)
        by_name = {e["name"]: _local(e["date"]) for e in events}
        self.assertEqual((by_name["Sunrise Run"].date(), by_name["Sunrise Run"].hour, by_name["Sunrise Run"].minute), (day, 7, 30))
        # No server time: date-only must stay on its own date (not the previous evening)
        self.assertEqual((by_name["Night Market"].date(), by_name["Night Market"].hour), (day, 19))

    def test_dice_event_url_price_and_address(self):
        start = _future_local(4, 21).isoformat()
        nd = {"props": {"pageProps": {"events": [{
            "id": "abc123", "name": "DJ Night", "dates": {"event_start_date": start},
            "venues": [{"name": "Public Records", "address": "233 Butler St, Brooklyn, NY 11217", "city": {"name": "Brooklyn"}}],
            "price": {"amount": 2266}}]}}}
        page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>'
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)), patch("scrapers.time.sleep"):
            events = scrapers.scrape_dice_nyc("", UA_CHROME)
        self.assertEqual(len(events), 1)  # same event on every filter page is collapsed
        e = events[0]
        self.assertEqual(e["url"], "https://dice.fm/event/abc123")
        self.assertEqual(e["price"], "$22.66")
        self.assertIn("11217", e["address"])

    def test_songkick_strips_venue_and_stops_at_horizon(self):
        soon = _future_local(3, 20).strftime("%Y-%m-%dT%H:%M:%S")
        late = _future_local(scrapers.HORIZON_DAYS + 5, 20).strftime("%Y-%m-%dT%H:%M:%S")
        ld = [{"@type": "MusicEvent", "name": "YEBBA @ Brooklyn Paramount", "startDate": soon,
               "url": "https://www.songkick.com/concerts/1-yebba?utm_source=x",
               "location": {"@type": "Place", "name": "Brooklyn Paramount",
                            "address": {"streetAddress": "385 Flatbush Ave Ext", "addressLocality": "Brooklyn", "addressRegion": "NY", "postalCode": "11201"},
                            "geo": {"latitude": 40.69, "longitude": -73.98}}},
              {"@type": "MusicEvent", "name": "Far Future @ MSG", "startDate": late, "location": {"name": "MSG"}}]
        page = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)) as get, patch("scrapers.time.sleep"):
            events = scrapers.scrape_songkick_metro("https://www.songkick.com/metro-areas/7644-us-new-york-nyc", UA_CHROME)
        self.assertEqual(get.call_count, 1)  # past the horizon on page 1 -> no page 2
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual(e["name"], "YEBBA")
        self.assertEqual(_local(e["date"]).hour, 20)
        self.assertEqual(e["url"], "https://www.songkick.com/concerts/1-yebba")
        self.assertIn("11201", e["address"])

    def test_nyc_parks_category_microdata(self):
        start = _future_local(2, 11).isoformat()
        page = f"""<div itemscope itemtype="http://schema.org/Event" class="row event">
          <h3 itemprop="name"><a href="/events/2026/11/05/greenbelt-hike">Greenbelt Adult Hike</a></h3>
          <h4 class="location" itemprop="location" itemscope itemtype="http://schema.org/Place">at <span itemprop="name">High Rock Gate</span> (in High Rock Park)
            <span itemprop="address" itemscope><meta itemprop="streetAddress" content="Nevada Ave" />, <span itemprop="addressLocality">Staten Island</span></span></h4>
          <meta itemprop="startDate" content="{start}"><p><span itemprop="description">Crisp fall hike.</span><strong>Free!</strong></p></div>"""
        empty = "<html></html>"

        def fake_get(url, **_kw):
            return _resp(text=page if url.endswith("/hiking") else empty)

        with patch("scrapers._SESSION.get", side_effect=fake_get), patch("scrapers.time.sleep"):
            events = scrapers.scrape_nyc_parks_categories("", UA_CHROME)
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual(e["venue"], "High Rock Gate (High Rock Park)")
        self.assertEqual(e["price"], "Free")
        self.assertEqual(e["category"], "outdoors")
        self.assertEqual(e["neighborhood"], "Todt Hill-Emerson Hill-Lighthouse Hill-Manor Heights")  # the park's own neighbourhood, not the borough
        self.assertTrue(e["url"].startswith("https://www.nycgovparks.org/events/"))

    def test_partiful_public_is_not_free(self):
        start = _future_local(3, 19).astimezone(timezone.utc).isoformat()
        nd = {"props": {"pageProps": {"items": [{"item": {"event": {
            "id": "abc", "title": "Rooftop Mixer", "startDate": start, "isPublic": True,
            "locationInfo": {"displayName": "Le Bain", "mapsInfo": {"addressLines": ["848 Washington St", "New York, NY 10014"]}}}}}]}}}
        page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>'
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)), \
                patch("scrapers._get_partiful_targets", return_value=["https://partiful.com/explore/l/nyc/events"]):
            events = scrapers.scrape_partiful("https://partiful.com/explore/l/nyc/events", UA_CHROME)
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]["price"])
        self.assertEqual(events[0]["url"], "https://partiful.com/e/abc")
        self.assertIn("10014", events[0]["address"])

    def test_partiful_host_profile_enriches_location_and_caches(self):
        start = _future_local(3, 18).astimezone(timezone.utc).isoformat()
        far_start = _future_local(14, 18).astimezone(timezone.utc).isoformat()
        host_nd = {"props": {"pageProps": {"initialPublishedEvents": [
            {"id": "silk1", "title": "Weekend Gallery", "startDate": start},
            {"id": "far1", "title": "Future Gallery", "startDate": far_start},
        ]}}}
        detail_nd = {"props": {"pageProps": {"event": {
            "id": "silk1", "title": "Weekend Gallery", "startDate": start,
            "description": "Free open house in Brooklyn!",
            "locationInfo": {"displayName": "Private Residence", "mapsInfo": {"addressLines": ["Crown Heights, NY"]}},
        }}}}
        host_page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(host_nd)}</script>'
        detail_page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(detail_nd)}</script>'
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if "/e/silk1" in url:
                return _resp(text=detail_page)
            return _resp(text=host_page)

        with tempfile.TemporaryDirectory() as tmp:
            cache_file = os.path.join(tmp, "_partiful_events.json")
            with patch("scrapers._SESSION.get", side_effect=fake_get), \
                    patch("scrapers._get_partiful_targets", return_value=["https://partiful.com/u/host1"]):
                events1 = scrapers.scrape_partiful("https://partiful.com/u/host1", UA_CHROME, cache_path=cache_file)
                events2 = scrapers.scrape_partiful("https://partiful.com/u/host1", UA_CHROME, cache_path=cache_file)
        self.assertEqual(len(events1), 2)
        self.assertEqual(events1[0]["venue"], "Private Residence")
        self.assertEqual(events1[0]["address"], "Crown Heights, NY")
        self.assertEqual(events1[0]["price"], "Free")
        self.assertEqual(events1[1]["venue"], "New York")
        self.assertEqual(events2[0]["venue"], "Private Residence")
        # Detail URL fetched only once across both runs, and never for the >7-day event
        self.assertEqual(calls.count("https://partiful.com/e/silk1"), 1)
        self.assertEqual(calls.count("https://partiful.com/e/far1"), 0)

    def test_ical_rrule_with_exdate(self):
        first = _future_local(1, 19)
        skip = first + timedelta(days=7)
        ics = "\r\n".join([
            "BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:run-1", "SUMMARY:Free Social Run",
            f"DTSTART;TZID=America/New_York:{first.strftime('%Y%m%dT%H%M%S')}",
            "RRULE:FREQ=WEEKLY;COUNT=3",
            f"EXDATE;TZID=America/New_York:{skip.strftime('%Y%m%dT%H%M%S')}",
            "LOCATION:Pier 45\\, Hudson River Park", "END:VEVENT", "END:VCALENDAR"])
        with patch("scrapers._SESSION.get", return_value=_resp(text=ics)):
            events = scrapers.scrape_ical("https://example.com/cal.ics", UA_CHROME)
        days = [_local(e["date"]).date() for e in events]
        self.assertEqual(days, [first.date(), (first + timedelta(days=14)).date()])
        self.assertEqual(events[0]["price"], "Free")
        self.assertEqual(events[0]["address"], "Pier 45, Hudson River Park")
        self.assertNotIn("time_unknown", events[0])

    def test_ical_all_day_event_has_no_time(self):
        day = _future_local(3, 0)
        ics = "\r\n".join([
            "BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:trivia-1", "SUMMARY:Drag Trivia",
            f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}", "END:VEVENT", "END:VCALENDAR"])
        with patch("scrapers._SESSION.get", return_value=_resp(text=ics)):
            events = scrapers.scrape_ical("https://example.com/cal.ics", UA_CHROME)
        self.assertEqual([_local(e["date"]).date() for e in events], [day.date()])
        self.assertTrue(events[0]["time_unknown"])

    def test_discovered_drop_re_skips_private_entries(self):
        run = scrapers._discovered_scraper(
            lambda url, ua: [{"name": "Sarah Bday"}, {"name": "Holigay Brooklyn Piano Lounge"}, {"name": "BookClub"}],
            "Branded Saloon", r"(?i)\b(?:b-?day|birthday|private|closed|staff|book ?club)\b|^\s*$")
        self.assertEqual([(e["name"], e["venue"]) for e in run("u", "ua")], [("Holigay Brooklyn Piano Lounge", "Branded Saloon")])


class TestDedup(unittest.TestCase):
    def _ev(self, name, venue, local_dt, source, url=None, category="music"):
        return {"name": name, "venue": venue, "_source_venue": source, "category": category,
                "date": local_dt.astimezone(timezone.utc).isoformat(), "_time": local_dt,
                "url": url or f"https://example.com/{abs(hash((name, source, local_dt)))}"}

    def test_possessive_title_merges(self):
        t = _future_local(4, 19, 30)
        out = _merge_duplicates([
            self._ev("Harper Lee's To Kill a Mockingbird", "Shubert Theatre", t, "Ticketmaster NYC", category="theater"),
            self._ev("To Kill a Mockingbird", "Shubert Theatre", t, "SeatGeek NYC", category="theater"),
        ])
        self.assertEqual(len(out), 1)

    def test_noon_placeholder_merges_and_upgrades_time(self):
        noon, evening = _future_local(6, 12), _future_local(6, 20)
        out = _merge_duplicates([
            self._ev("Japanese Breakfast", "Brooklyn Steel", noon, "SeatGeek NYC"),
            self._ev("Japanese Breakfast", "Brooklyn Steel", evening, "Brooklyn Steel"),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["_time"].hour, 20)

    def test_distinct_run_clubs_from_generic_feeds_stay_separate(self):
        t = _future_local(2, 19)
        out = _merge_duplicates([
            self._ev("Brooklyn Run Club Social 5K", "McCarren Park", t, "Meetup: Run Clubs", category="sports"),
            self._ev("Brooklyn Run Club Tempo Night", "Prospect Park", t, "Eventbrite: Run Clubs", category="sports"),
        ])
        self.assertEqual(len(out), 2)

    def test_concurrent_comedy_rooms_stay_separate(self):
        t = _future_local(3, 21, 30)
        out = _merge_duplicates([
            self._ev("Comedy Cellar MacDougal Street Show", "Comedy Cellar", t, "Comedy Cellar", category="comedy"),
            self._ev("Comedy Cellar Village Underground Show", "Comedy Cellar", t, "Comedy Cellar", category="comedy"),
        ])
        self.assertEqual(len(out), 2)

    def test_formatting_variants_merge_at_same_venue(self):
        t = _future_local(5, 20)
        out = _merge_duplicates([
            self._ev("half•alive", "Terminal 5", t, "Ticketmaster NYC"),
            self._ev("halfalive", "Terminal 5 (Hell's Kitchen)", t + timedelta(minutes=30), "Songkick NYC Concerts"),
        ])
        self.assertEqual(len(out), 1)

    def test_hourly_tours_consolidate(self):
        evs = [self._ev("Brooklyn Brewery Tour", "Brooklyn Brewery", _future_local(3, h), "Brooklyn Brewery",
                        category="food") for h in (13, 14, 15, 16)]
        out = _merge_duplicates(evs)
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0]["_tour_times"]), 4)
        self.assertIn("1:00 PM", out[0]["description"])

    def test_group_by_date_categorizes_and_filters(self):
        t = _future_local(2, 10).astimezone(timezone.utc).isoformat()
        results = [{"venue": "NYPL", "url": "https://www.nypl.org/events", "events": [
            {"name": "ESL Conversation Group", "date": t, "category": "theater"},
            {"name": "Toddler Storytime", "date": t},
            {"name": "Winter Coat Drive", "date": t},
            {"name": "Author Talk", "date": t, "url": "/relative/path"},
        ]}]
        dated, _tba, _ongoing = group_by_date(results)
        events = {e["name"]: e for _d, es in dated for e in es}
        self.assertEqual(events["ESL Conversation Group"]["category"], "services")
        self.assertEqual(events["Toddler Storytime"]["category"], "family")
        self.assertNotIn("Winter Coat Drive", events)
        self.assertEqual(events["Author Talk"]["url"], "https://www.nypl.org/events")


class TestRenderSplit(unittest.TestCase):
    def test_split_deferred_and_default_unchecked_buckets(self):
        events = [{"name": f"Show {i}", "venue": "Brooklyn Bowl", "category": "music",
                   "date": _future_local(i, 20).astimezone(timezone.utc).isoformat(), "url": f"https://x.com/{i}"}
                  for i in range(0, 6)]
        events.append({"name": "Toddler Storytime", "venue": "Brooklyn Public Library",
                       "date": _future_local(1, 10).astimezone(timezone.utc).isoformat(), "url": "https://x.com/s"})
        payload = {"venues": [{"venue": "Brooklyn Bowl", "url": "https://x.com", "events": events}]}
        page, files = render_page(payload, split_deferred=True)
        self.assertRegex(page, r"data-chunks='\[\{&quot;src&quot;: &quot;deferred_days_0\.html\?v=")
        self.assertEqual([n for n, _ in files if n != "search_index.txt"], [f"deferred_days_{n}.html" for n in range(6)])  # a file per day
        # Visible markup only: JSON-LD for search engines intentionally lists the coming week.
        visible = re.sub(r'<script type="application/ld\+json">.*?</script>', "", page, flags=re.S)
        self.assertIn("Show 0", files[0][1])  # today's Brooklyn shows: loaded when Brooklyn is picked
        self.assertNotIn("Show 1", visible)
        self.assertIn("Show 1", files[1][1])
        self.assertIn("Show 5", files[5][1])
        self.assertRegex(page, r'class="cat-chk" value="Kids &amp; Family">')
        self.assertRegex(page, r'class="cat-chk" value="Music &amp; nightlife" checked>')
        inline = render_page(payload)
        self.assertIsInstance(inline, str)
        self.assertIn("Show 5", inline)


class TestRenderDetails(unittest.TestCase):
    def test_topic_feeds_are_not_presenters_and_alts_collapse(self):
        when = _future_local(2, 19).astimezone(timezone.utc).isoformat()
        url = "https://www.eventbrite.com/e/pizza-crawl-tickets-2001116388988"
        results = [
            {"venue": f"Eventbrite: {topic}", "url": f"https://www.eventbrite.com/d/ny--new-york/{slug}/",
             "events": [{"name": "Haunted Pizza Crawl", "date": when, "venue": "Washington Square Park",
                         "url": f"{url}?aff={slug}", "category": "food"}]}
            for topic, slug in (("Run Clubs", "run-club"), ("Hikes", "hike"), ("Outdoor Adventures", "outdoor-adventure"))
        ]
        page = render_page({"venues": results})
        self.assertNotIn("presented by Eventbrite:", page)
        self.assertEqual(page.count("Haunted Pizza Crawl</a>"), 1)
        self.assertNotIn("also on", page.split("Haunted Pizza Crawl</a>")[1].split("</li>")[0])


class TestTopicSources(unittest.TestCase):
    def test_topic_sources_registered_without_duplicates(self):
        names = [v["name"] for v in scrapers.VENUES]
        urls = [v["url"] for v in scrapers.VENUES]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(urls), len(set(urls)))
        self.assertIn("Meetup: Run Clubs", names)
        self.assertNotIn("Eventbrite: DJ Sets", names)  # search pages: discovery input only
        self.assertIn("https://www.eventbrite.com/d/ny--new-york/dj/", scrapers.EVENTBRITE_DISCOVERY_SEARCHES)
        self.assertFalse(any("eventbrite.com/d/" in u for u in urls))
        for v in scrapers.VENUES:
            if v["name"].startswith(("Meetup: ", "Eventbrite: ")) and v["scraper"] in (scrapers.scrape_meetup, scrapers.scrape_eventbrite_pages):
                self.assertTrue(v["url"].startswith("https://www."), v["name"])


class TestComedyClubScrapers(unittest.TestCase):
    def test_venuepilot_reads_account_id_and_local_time(self):
        day = _future_local(3, 0).date().isoformat()
        home = "<script>window.venuepilotSettings = { general: { accountIds: [2535], server: 'x' } }</script>"
        payload = {"data": {"paginatedEvents": {"collection": [
            {"id": 1, "name": "Saturday House Show", "date": day, "startTime": "21:30:00", "status": "Tickets",
             "ticketsUrl": "https://square.link/u/abc", "description": "<p>Lineup: <b>Wali Collins</b></p>",
             "venue": {"name": "Stand Up NY at Bond 45", "street1": "221 W 46th St", "city": "New York", "state": "NY", "postal": 10036}},
            {"id": 2, "name": "Cancelled Show", "date": day, "startTime": "19:00:00", "status": "Cancelled", "venue": {}},
        ]}}}
        with patch("scrapers._SESSION.get", return_value=_resp(text=home)), \
                patch("scrapers._SESSION.post", return_value=_resp(payload=payload)) as post:
            events = scrapers.scrape_venuepilot("https://standupny.com/", UA_CHROME)
        self.assertEqual(post.call_args[1]["json"]["variables"]["ids"], [2535])
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual((_local(e["date"]).hour, _local(e["date"]).minute), (21, 30))
        self.assertEqual(e["url"], "https://square.link/u/abc")
        self.assertIn("221 W 46th St", e["address"])
        self.assertIn("Wali Collins", e["description"])

    def test_st_marks_calendar_cards(self):
        d = _future_local(2, 20, 30)
        card = (
            '<div class="event-item w-dyn-item"><a href="https://www.tixr.com/groups/stmarkscomedyclub/events/x-1">'
            '<div class="text-block-35">Joe Levy Headlines</div><div class="event-card grid"><div class="date-info grid">'
            f'<div class="month grid date">{d:%a}</div><div class="month grid">{d:%b}</div>'
            f'<div class="month grid custom-filter">{d:%B}</div><div class="month day grid">{d.day}</div>'
            '<div class="month day time">8:30 pm</div></div></div></a></div>'
        )
        with patch("scrapers._SESSION.get", return_value=_resp(text=card * 2)):
            events = scrapers.scrape_st_marks_comedy("https://www.stmarkscomedyclub.com/calendar", UA_CHROME)
        self.assertEqual(len(events), 1)
        self.assertEqual(_local(events[0]["date"]), d)
        self.assertEqual(events[0]["venue"], "St. Marks Comedy Club")
        self.assertTrue(events[0]["url"].startswith("https://www.tixr.com/"))

    def test_jsonld_crawl_follows_show_links(self):
        start = _future_local(4, 19, 30).isoformat()
        listing = '<a href="/shows/clean-up-your-act-1">A</a><a href="/shows/clean-up-your-act-1">dup</a><a href="/about">x</a>'
        show = ('<script type="application/ld+json">' + json.dumps({
            "@type": "ComedyEvent", "name": "Clean Up Your Act", "startDate": start,
            "location": {"@type": "ComedyClub", "name": "West Side Comedy Club"}}) + "</script>")
        def fake_get(url, **kw):
            return _resp(text=show if "/shows/" in url else listing)
        with patch("scrapers._SESSION.get", side_effect=fake_get) as get:
            events = scrapers.scrape_jsonld_crawl("https://westsidecomedyclub.com/shows", UA_CHROME)
        self.assertEqual(get.call_count, 2)
        self.assertEqual([e["name"] for e in events], ["Clean Up Your Act"])
        self.assertEqual(events[0]["venue"], "West Side Comedy Club")


class TestComedyRoundFour(unittest.TestCase):
    def test_stand_skips_west_cards_and_walks_days(self):
        d = _future_local(1, 21)
        slug = d.strftime("%Y-%m-%d-%H%M00")
        page = (
            f'<div class="row show_row"><h2 class="showtitle"><a href="https://thestandnyc.com//shows/show/1/{slug}-a">Union Sq Show</a></h2></div>'
            f'<div class="row show_row"><h6>This event will be held at The Stand West</h6>'
            f'<h2 class="showtitle"><a href="https://thestandnyc.com//shows/show/2/{slug}-b">West Show</a></h2></div>'
        )
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)) as get:
            events = scrapers.scrape_the_stand_nyc("https://thestandnyc.com/shows", UA_CHROME, days=3)
        self.assertEqual(get.call_count, 3)
        self.assertEqual([e["name"] for e in events], ["Union Sq Show"])
        self.assertEqual(_local(events[0]["date"]), d)
        self.assertNotIn("//shows", events[0]["url"].replace("https://", ""))

    def test_magnet_month_grid(self):
        d = _future_local(2, 19, 30)
        page = (f'<table><tr><td><strong class="date">{d.day}</strong>'
                '<div class="an-event tab1"><abr class="time dtstart">7:30pm - $10</abr>'
                '<a href="https://magnettheater.com/show/1"><p class="summary"><strong>Megawatt</strong></p></a></div></td></tr></table>')
        empty = "<table></table>"
        def fake_get(url, **kw):
            return _resp(text=page if f"date={d.year}-{d.month:02d}-01" in url else empty)
        with patch("scrapers._SESSION.get", side_effect=fake_get):
            events = scrapers.scrape_magnet_theater("https://magnettheater.com/calendar/month/", UA_CHROME, months=3)
        self.assertEqual(len(events), 1)
        self.assertEqual(_local(events[0]["date"]), d)
        self.assertEqual(events[0]["price"], "$10")

    def test_pit_day_timestamps_and_rooms(self):
        d = _future_local(2, 0)
        page = (f"<div id='day-{int(d.timestamp())}' class='date day'><ul class='events'><li class='event'>"
                '<a href="https://thepit-nyc.com/events/x/"><p class="event__title">Improv Jam</p></a><ul class="performances">'
                '<li class="performance"><section class="action__time">7:00pm</section><div class="venue"><p class="venue__title">The PIT LAB</p></div></li>'
                '<li class="performance"><section class="action__time">9:30pm</section><div class="venue"><p class="venue__title">The Fishbowl</p></div></li>'
                '</ul></li></ul></div>')
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_pit_calendar("https://thepit-nyc.com/calendar/", UA_CHROME, months=1)
        self.assertEqual([(_local(e["date"]).hour, e["venue"]) for e in events], [(19, "The PIT LAB"), (21, "The PIT (The Fishbowl)")])

    def test_improv_calendar_cards(self):
        d = _future_local(3, 19)
        card = (f'<a class="item" href="/brooklyn/event/x/"><div class="maindate"><dl><dt>{d:%b}</dt><dd>{d.day}<i> {d:%a}</i></dd></dl></div>'
                '<div class="info"><h3>Usual Suspects</h3><div class="times"><span>7:00pm</span><span>9:30pm</span></div>'
                '<div class="city"> @ The Lab</div></div></a>')
        with patch("scrapers._SESSION.get", return_value=_resp(text=card)):
            events = scrapers.scrape_improv_calendar("https://improv.com/brooklyn/calendar/", UA_CHROME, months=1)
        self.assertEqual([_local(e["date"]).hour for e in events], [19, 21])
        self.assertEqual(events[0]["venue"], "Brooklyn Improv (The Lab)")
        self.assertTrue(events[0]["url"].startswith("https://improv.com/brooklyn/event/"))

    def test_punchup_flight_data(self):
        dt = _future_local(2, 20).strftime("%Y-%m-%dT%H:%M:%S")
        obj = json.dumps({"id": "f17603a6-3c3f-49e7-a928-d2f57b80b8f0", "venue": "Greenpoint Comedy Club & Bar",
                          "ticket_link": "https://event.tixologi.com/event/1/tickets", "datetime": dt, "title": "Friday Showcase"})
        chunk = json.dumps('x:{"state":{"data":[' + obj + ']}}')[1:-1]
        page = f'<script>self.__next_f.push([1,"{chunk}"])</script>'
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_punchup_venue("https://punchup.live/venue/greenpointcomedyclub", UA_CHROME)
        self.assertEqual(len(events), 1)
        self.assertEqual(_local(events[0]["date"]).hour, 20)
        self.assertEqual(events[0]["url"], "https://event.tixologi.com/event/1/tickets")

    def test_wix_events_warmup(self):
        start = (_future_local(2, 20).astimezone(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        data = {"events": {"events": [{"title": "Thursday Showcase", "slug": "thu-1",
                "scheduling": {"config": {"startDate": start, "scheduleTbd": False}},
                "location": {"name": "Bushwick Comedy Club", "address": "259 Melrose St, Brooklyn, NY 11206, USA",
                             "coordinates": {"lat": 40.702, "lng": -73.93}}}], "hasMore": False}}
        page = "<script>var w=" + json.dumps(data) + ";</script>"
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_wix_events("https://www.bushwickcomedy.com/shows", UA_CHROME)
        self.assertEqual(events[0]["url"], "https://www.bushwickcomedy.com/event-details/thu-1")
        self.assertEqual(_local(events[0]["date"]).hour, 20)
        self.assertEqual(events[0]["address"], "259 Melrose St, Brooklyn, NY 11206")

    def test_tribe_follows_next_rest_url(self):
        d = _future_local(2, 19).strftime("%Y-%m-%d %H:%M:%S")
        p1 = {"events": [{"title": "Show A", "start_date": d, "url": "https://comedyvillage.com/a"}], "next_rest_url": "https://comedyvillage.com/p2"}
        p2 = {"events": [{"title": "Show B", "start_date": d, "url": "https://comedyvillage.com/b"}]}
        with patch("scrapers._SESSION.get", side_effect=[_resp(payload=p1), _resp(payload=p2)]):
            events = scrapers.scrape_tribe_events_api("https://comedyvillage.com/wp-json/tribe/events/v1/events?per_page=50", UA_CHROME)
        self.assertEqual([e["name"] for e in events], ["Show A", "Show B"])
        self.assertEqual(events[0]["venue"], "Comedy Village")

    def test_nycc_zero_price_tier_is_not_free(self):
        start = _future_local(2, 19, 30).isoformat()
        page = ('<script type="application/ld+json">' + json.dumps({"@type": "Event", "name": "Headliners", "startDate": start,
                "location": {"name": "New York Comedy Club"}, "offers": {"@type": "Offer", "price": "0.00"}}) + "</script>")
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_jsonld_months("https://newyorkcomedyclub.com/calendar", UA_CHROME, months=2)
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]["price"])


class TestCacheFingerprint(unittest.TestCase):
    def test_changed_source_does_not_reuse_old_cache(self):
        name = "Test Fingerprint Venue"
        path = scrapers._venue_cache_path(name)
        future = _future_local(3, 20).astimezone(timezone.utc).isoformat()
        old_ev = [{"name": "Old Eventbrite Result", "date": future, "url": "https://www.eventbrite.com/e/1"}]
        new_ev = [{"name": "Venue Calendar Show", "date": future, "url": "https://example.com/show"}]
        old_v = {"name": name, "url": "https://www.eventbrite.com/d/x/", "scraper": scrapers.scrape_eventbrite_jsonld}
        new_v = {"name": name, "url": "https://example.com/calendar", "scraper": lambda u, ua: [], "default_category": "comedy"}
        try:
            scrapers._save_venue_cache(name, old_ev, src=scrapers._source_fingerprint(old_v))
            self.assertIsNotNone(scrapers._load_venue_cache(name, src=scrapers._source_fingerprint(old_v)))
            self.assertIsNone(scrapers._load_venue_cache(name, src=scrapers._source_fingerprint(new_v)))
            # New scraper returns nothing: must not fall back to the old source's events.
            with patch("scrapers._run_scraper", return_value=[]):
                res = scrapers._scrape_one(new_v, force=True)
            self.assertEqual(res["events"], [])
            # Legacy entries (no fingerprint) are still accepted, so a deploy doesn't flush every cache.
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"ts": scrapers.time.time(), "venue": name, "events": new_ev}, f)
            self.assertIsNotNone(scrapers._load_venue_cache(name, src=scrapers._source_fingerprint(new_v)))
        finally:
            if os.path.exists(path):
                os.remove(path)
            scrapers._last_known_good.pop(name, None)


class TestGenericVenueParsers(unittest.TestCase):
    def test_html_cards_dates_times_and_skips(self):
        d = _future_local(3, 18, 30)
        page = ("<ul>"
                f'<li><h3>Gallery Late Night</h3><p>{d:%A, %B} {d.day}, {d.year} 6:30 pm</p><a href="/events/late-night">Learn more</a></li>'
                f'<li><h3>Museum Closed for Holiday</h3><p>{d:%B} {d.day}</p><a href="/events/closed">x</a></li>'
                f'<li><a href="/events/family-day">Family Day</a><span>{d:%b} {d.day}</span></li>'
                f'<li><a href="/about">About</a><span>{d:%b} {d.day}</span></li>'
                "</ul>")
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_html_cards("https://example.org/calendar", UA_CHROME, link_re=r"^/events/", venue="Example Museum")
        names = {e["name"]: e for e in events}
        self.assertEqual(set(names), {"Gallery Late Night", "Family Day"})
        self.assertEqual(_local(names["Gallery Late Night"]["date"]), d)
        self.assertEqual(_local(names["Family Day"]["date"]).hour, 12)  # untimed -> noon placeholder
        self.assertEqual(names["Family Day"]["url"], "https://example.org/events/family-day")
        self.assertEqual(names["Family Day"]["venue"], "Example Museum")

    def test_tribe_unknown_domain_uses_event_venue(self):
        d = _future_local(2, 19).strftime("%Y-%m-%d %H:%M:%S")
        payload = {"events": [{"title": "Story Time", "start_date": d, "url": "https://kids.example.org/e/1",
                   "venue": {"venue": "Main Branch", "address": "1 Main St", "city": "Brooklyn", "zip": "11201",
                             "geo_lat": "40.69", "geo_lng": "-73.99"}}]}
        with patch("scrapers._SESSION.get", return_value=_resp(payload=payload)):
            events = scrapers.scrape_tribe_events_api("https://kids.example.org/wp-json/tribe/events/v1/events", UA_CHROME)
        self.assertEqual(events[0]["venue"], "Main Branch")
        self.assertEqual(events[0]["address"], "1 Main St, Brooklyn, NY 11201")
        self.assertNotIn("Queens", json.dumps(events[0]))
        self.assertAlmostEqual(events[0]["lat"], 40.69)

    def test_source_kwargs_are_passed(self):
        seen = {}
        def fake(url, ua, **kw):
            seen.update(kw)
            return []
        scrapers._run_scraper({"url": "https://x.example.org/", "ua": "UA", "scraper": fake, "kwargs": {"link_re": "^/e/"}})
        self.assertEqual(seen, {"link_re": "^/e/"})


class TestFever(unittest.TestCase):
    """Fever city-page cards carry no venue; each plan's own page supplies it (or the card is dropped)."""

    def _plan_page(self, mid, name, lat="40.7836791", lng="-73.958182", venue="Church of the Heavenly Rest", days=()):
        start = _future_local(3, 18, 30)
        state = {
            f"immersive-plan-detail:{mid}:x": {
                "id": mid, "name": name, "citySlug": "new-york", "description": "<p>Strings by candlelight.</p>",
                "defaultPlace": {"name": venue, "address": "1085 5th Avenue, New York, 10128", "latitude": lat, "longitude": lng}},
            f"PlanService.getPlanSessionsForPlaceAndDate.{mid}.1.x..": {"level": {"items": [{"value": {"starts_at_iso": start.isoformat()}}]}},
            f"PlanService.getPlanAvailabilityForPlace.{mid}.1.x": {"dates": {d: {"minTicketPrice": 35.5} for d in days}},
        }
        return f'<script id="serverapp-state" type="application/json">{json.dumps(state)}</script>'

    def _run(self, city_page, plan_pages, per_run=None, cache=None):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "fever.json")
        if cache is not None:
            with open(path, "w") as f:
                json.dump(cache, f)
        asked = []

        def fake(url, headers=None, **kw):
            asked.append(url)
            if "/m/" in url:
                return 200, plan_pages.get(url.rsplit("/", 1)[1], "<html></html>")
            return 200, city_page

        with patch.object(scrapers, "fetch_text", side_effect=fake):
            events = scrapers.scrape_fever("https://feverup.com/en/new-york", UA_CHROME, plans_path=path, per_run=per_run)
        return events, asked, path

    def test_cards_take_the_plan_venue_and_the_card_time(self):
        when = _future_local(3, 18, 30)
        stamp = when.strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"
        later = [(when + timedelta(days=n)).strftime("%Y-%m-%d") for n in (0, 2, 5)]
        page = (f'<a data-plan-id="1" data-plan-name="Candlelight: Vivaldi" data-plan-date="{stamp}" data-plan-price="35.5" href="/m/1">x</a>'
                f'<a data-plan-id="1" data-plan-name="Candlelight: Vivaldi" data-plan-date="{stamp}" href="/m/1">dup</a>'
                f'<a data-plan-id="2" data-plan-name="SUMMIT One Vanderbilt: Entry Ticket" data-plan-date="{stamp}" href="/m/2">x</a>'
                f'<a data-plan-id="3" data-plan-name="Westchester Winter Wonderland" data-plan-date="{stamp}" href="/m/3">x</a>'
                f'<a data-plan-id="4" data-plan-name="Immersive Mini Golf" data-plan-date="{stamp}" href="/m/4">x</a>')
        page += f'<a data-plan-id="5" data-plan-name="Black Friday Party" data-plan-date="{stamp}" href="/m/5">x</a>'
        page += f'<a data-plan-id="6" data-plan-name="From NYC: Ski Day Trip to Mountain Creek" data-plan-date="{stamp}" href="/m/6">x</a>'
        plans = {"1": self._plan_page(1, "Candlelight: Vivaldi", days=later), "4": "<html>no app state</html>",
                 "5": self._plan_page(5, "Black Friday Party", venue="Secret Location New York")}
        events, asked, _ = self._run(page, plans)
        self.assertEqual([e["name"] for e in events], ["Candlelight: Vivaldi"])  # 4 has no place: not pinned on Fever's office
        e = events[0]
        self.assertEqual((_local(e["date"]).hour, _local(e["date"]).minute), (18, 30))
        self.assertEqual(e["url"], "https://feverup.com/m/1")
        self.assertEqual(e["price"], "From $36")
        self.assertEqual(e["venue"], "Church of the Heavenly Rest")
        self.assertAlmostEqual(e["lat"], 40.7836791)
        self.assertEqual(e["more_dates"], later[1:])
        self.assertNotIn("https://feverup.com/m/2", asked)  # attractions are never fetched
        self.assertNotIn("https://feverup.com/m/6", asked)

    def test_plan_pages_are_cached_and_capped_per_run(self):
        stamp = _future_local(3, 19).strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"
        page = "".join(f'<a data-plan-id="{i}" data-plan-name="Candlelight: Set {i}" data-plan-date="{stamp}" href="/m/{i}">x</a>' for i in range(1, 4))
        plans = {str(i): self._plan_page(i, f"Candlelight: Set {i}") for i in range(1, 4)}
        events, asked, path = self._run(page, plans, per_run=2)
        self.assertEqual(len(events), 2)
        self.assertEqual(sum("/m/" in u for u in asked), 2)
        with open(path) as f:
            cache = json.load(f)
        events, asked, _ = self._run(page, plans, per_run=2, cache=cache)
        self.assertEqual(len(events), 3)
        self.assertEqual(sum("/m/" in u for u in asked), 1)  # only the one not fetched yet

    def test_stale_holiday_plans_and_categories(self):
        nov = datetime(2026, 11, 21, 23, tzinfo=timezone.utc)
        self.assertTrue(scrapers._fever_stale_holiday("Halloween Hip Hop vs Reggae Yacht Party!", nov))
        self.assertFalse(scrapers._fever_stale_holiday("Halloween Hip Hop Party", datetime(2026, 10, 31, 23, tzinfo=timezone.utc)))
        self.assertFalse(scrapers._fever_stale_holiday("Candlelight: Christmas Carols on Strings", nov))
        self.assertIsNone(scrapers.fever_category("Candlelight: Tribute to Adele"))
        self.assertIsNone(scrapers.fever_category("Broadway Sings Taylor Swift"))
        self.assertEqual(scrapers.fever_category("Dancing Under The Stars on The Hudson River! Yacht party"), "cruises")
        self.assertEqual(scrapers.fever_category("Immersive Mini Golf at Puttery NYC!"), "experiences")
        self.assertEqual(scrapers.fever_category("Brunch With Monet- An Immersive Art Experience"), "experiences")

    def test_experiences_bucket_is_opt_in_and_more_dates_render(self):
        import template
        self.assertIn("Ticketed Experiences", template.DEFAULT_UNCHECKED_BUCKETS)
        self.assertIn(("Ticketed Experiences", ["experiences"]), scrapers.CATEGORY_BUCKETS)
        html_out = template._more_dates_html({"more_dates": ["2026-11-21", "2026-11-22", "2026-11-25", "2026-11-28"]})
        self.assertIn("more dates Sat 11/21, Sun 11/22, Wed 11/25 +1", html_out)
        self.assertEqual(template._more_dates_html({}), "")

    def test_fever_listings_get_their_category_in_the_page(self):
        when = _future_local(2, 20).astimezone(timezone.utc).isoformat()
        results = [{"venue": "Fever NYC (Candlelight, Immersive & Experiences)", "url": "https://feverup.com/en/new-york", "events": [
            {"name": "Sculpture Without Sight Experience", "date": when, "venue": "Studio X", "url": "https://feverup.com/m/9"},
            {"name": "Candlelight: The Best of Hans Zimmer", "date": when, "venue": "Church of the Heavenly Rest", "url": "https://feverup.com/m/8"}]}]
        dated, _tba, _ongoing = group_by_date(results)
        cats = {e["name"]: e["category"] for _k, evs in dated for e in evs}
        self.assertEqual(cats.get("Sculpture Without Sight Experience"), "experiences")
        self.assertNotEqual(cats.get("Candlelight: The Best of Hans Zimmer"), "experiences")


class TestTicketmasterWindows(unittest.TestCase):
    def test_per_day_windows_keep_api_key_and_filter(self):
        start = _future_local(1, 20).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        def ev(name, venue, state="NY"):
            return {"name": name, "url": "https://tm/e", "dates": {"start": {"dateTime": start}, "status": {"code": "onsale"}},
                    "_embedded": {"venues": [{"name": venue, "city": {"name": "New York"}, "state": {"stateCode": state}}]}}
        payload = {"_embedded": {"events": [ev("Hamilton", "Richard Rodgers Theatre"), ev("Parking Pass", "MSG"),
                                            ev("Jersey Show", "Prudential Center", "NJ"), ev("Banksy Museum - Flexiticket", "Banksy Museum")]}}
        calls = []
        def fake_get(url, params=None, **kw):
            calls.append(dict(params or {}))
            return _resp(payload=payload)
        with patch("scrapers._SESSION.get", side_effect=fake_get), patch("scrapers.time.sleep"):
            events = scrapers.scrape_ticketmaster_nyc("", "")
        self.assertEqual(len(calls), scrapers.HORIZON_DAYS)
        self.assertEqual(len({c["apikey"] for c in calls}), 1)  # the dedupe key used to clobber the API key
        self.assertTrue(all(c.get("endDateTime") for c in calls))
        self.assertEqual([e["name"] for e in events], ["Hamilton"])

    def test_busy_days_read_every_page(self):
        start = _future_local(1, 20).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        calls = []
        def fake_get(url, params=None, **kw):
            calls.append(dict(params or {}))
            n = len(calls)
            ev = {"name": f"Show {n}", "url": f"https://tm/e{n}", "dates": {"start": {"dateTime": start}, "status": {"code": "onsale"}},
                  "_embedded": {"venues": [{"name": f"Venue {n}", "city": {"name": "New York"}, "state": {"stateCode": "NY"}}]}}
            return _resp(payload={"_embedded": {"events": [ev]}, "page": {"totalElements": 341 if n <= 2 else 5}})
        with patch("scrapers._SESSION.get", side_effect=fake_get), patch("scrapers.time.sleep"):
            events = scrapers.scrape_ticketmaster_nyc("", "")
        self.assertEqual([c.get("page") for c in calls[:3]], [0, 1, 0])  # 341 events on day one: two pages
        self.assertEqual(len(calls), scrapers.HORIZON_DAYS + 1)
        self.assertIn("Show 2", [e["name"] for e in events])

    def test_events_outside_the_five_boroughs_are_dropped(self):
        start = _future_local(1, 20).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        def ev(name, lat, lng):
            return {"name": name, "url": "https://tm/e", "dates": {"start": {"dateTime": start}, "status": {"code": "onsale"}},
                    "_embedded": {"venues": [{"name": name + " Hall", "city": {"name": "X"}, "state": {"stateCode": "NY"},
                                              "location": {"latitude": str(lat), "longitude": str(lng)}}]}}
        payload = {"_embedded": {"events": [ev("Do Portugal Circus", 40.5823, -74.1680), ev("Yonkers Show", 40.9312, -73.8988)]}}
        with patch("scrapers._SESSION.get", return_value=_resp(payload=payload)), patch("scrapers.time.sleep"):
            events = scrapers.scrape_ticketmaster_nyc("", "")
        self.assertEqual({e["name"] for e in events}, {"Do Portugal Circus"})


class TestFamilyClassifier(unittest.TestCase):
    def test_family_phrases_and_adult_exclusions(self):
        for t in ("Weekend Family Workshop", "Stroller Walk in Prospect Park", "Parents' Night Out", "Ages 3-6 Music Class", "Bluey Live", "Puppet Show"):
            self.assertTrue(is_kid_family_event(t), t)
        for t in ("Family Guy Trivia", "Teenage Fanclub", "Puppet Slam 21+", "Family-style dinner club", "Crime Family Comedy",
                  "Speed Dating NYC: Men ages 48-65", "NYC Ages 21-40s Board Game Event", "Teen Jesus and The Jean Teasers"):
            self.assertFalse(is_kid_family_event(t), t)


class TestVillageVanguard(unittest.TestCase):
    def test_residencies_expand_to_nightly_listings(self):
        d = _future_local(10, 20).date()
        e = d + timedelta(days=5)
        page = (f"<h2>Tyshawn Sorey</h2><p>{d:%B} {d.day} - {e:%B} {e.day}</p><p>with Aaron Diehl</p>"
                f"<h2>COMING SOON!</h2><p>{d:%B} {d.day}-{e.day}</p><h3>Vanguard Jazz Orchestra</h3><p>Every Monday Night</p>")
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_village_vanguard("https://villagevanguard.com/", UA_CHROME)
        sorey = [x for x in events if x["name"] == "Tyshawn Sorey"]
        self.assertEqual(len(sorey), 6)
        self.assertEqual(_local(sorey[0]["date"]).hour, 20)
        self.assertFalse(any("COMING" in x["name"] for x in events))
        self.assertTrue(any(x["name"] == "Vanguard Jazz Orchestra" for x in events))


class TestTurntable(unittest.TestCase):
    def test_turntable_performances(self):
        when = _future_local(2, 20).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = {"count": 2, "results": [
            {"datetime": when, "show_id": 7, "show": {"id": 7, "name": "Charles McPherson Quintet"}, "sold": False, "availability_state": "selling_fast"},
            {"datetime": when, "show_id": 8, "show": {"id": 8, "name": "Gone Show"}, "sold": False, "availability_state": "cancelled"}]}
        with patch("scrapers._SESSION.get", return_value=_resp(payload=payload)) as get:
            events = scrapers.scrape_turntable("https://tickets.smokejazz.com/", UA_CHROME, venue="Smoke Jazz Club")
        self.assertEqual(get.call_args[1]["params"]["page_size"], 200)
        self.assertEqual([e["name"] for e in events], ["Charles McPherson Quintet"])
        self.assertEqual(_local(events[0]["date"]).hour, 20)
        self.assertNotIn("sold_out", events[0])
        self.assertTrue(events[0]["url"].startswith("https://tickets.smokejazz.com/shows/7/"))


class TestParksOpenData(unittest.TestCase):
    def test_parks_opendata_rows(self):
        start = _future_local(2, 10).strftime("%Y-%m-%dT%H:%M:%S.000")
        rows = [{"title": "Line Dance Fitness", "starttime": start, "parknames": "St. John's Park", "parkids": "B245",
                 "location": "Dance Room (in St. John's Park)", "categories": "Dance | Fitness | Shape Up NYC",
                 "coordinates": "40.6735, -73.9347", "link": {"url": "http://www.nycgovparks.org/events/x"}}]
        with patch("scrapers._SESSION.get", return_value=_resp(payload=rows)):
            events = scrapers.scrape_nyc_parks_opendata("https://data.cityofnewyork.us/resource/w3wp-dpdi.json", UA_CHROME)
        e = events[0]
        self.assertEqual(e["category"], "dance")
        self.assertEqual(e["address"], "St. John's Park, Brooklyn, NY")
        self.assertEqual(_local(e["date"]).hour, 10)
        self.assertTrue(e["url"].startswith("https://"))
        self.assertAlmostEqual(e["lat"], 40.6735)


class TestHostRotation(unittest.TestCase):
    def test_meetup_rotation_limits_live_refreshes(self):
        import tempfile
        old = scrapers.CACHE_DIR
        scrapers.CACHE_DIR = tempfile.mkdtemp()
        try:
            venues = [{"name": f"Meetup: T{i}", "url": f"https://www.meetup.com/find/?keywords=t{i}"} for i in range(10)]
            venues.append({"name": "Other", "url": "https://example.org/"})
            scrapers._save_venue_cache("Meetup: T0", [{"name": "x", "date": "2030-01-01T00:00:00+00:00"}])  # fresh
            picked = scrapers._pick_rotation_refreshes(venues, "meetup.com", limit=4, ttl=3600, now=time.time())
            self.assertEqual(len(picked), 4)
            self.assertNotIn("Meetup: T0", picked)  # fresh cache is not due
            self.assertNotIn("Other", picked)
            again = scrapers._pick_rotation_refreshes(venues, "meetup.com", limit=4, ttl=3600, now=time.time() + 1)
            self.assertFalse(picked & again)  # attempted sources go to the back of the line
        finally:
            scrapers.CACHE_DIR = old


class TestSidearmHomeGames(unittest.TestCase):
    def test_home_games_only(self):
        rows = [{"name": "[W] Fordham University Men's Soccer vs  Saint Louis", "date": _future_local(2, 19).isoformat(), "url": "https://x/a?b=1&amp;c=2", "address": "Bronx, N.Y., Moglia Stadium"},
                {"name": "Fordham University Volleyball at Rhode Island", "date": _future_local(3, 19).isoformat(), "url": "u", "address": "Kingston, R.I."},
                {"name": "Fordham University Squash vs Field", "date": _future_local(4, 19).isoformat(), "url": "u", "address": "Bala Cynwyd, Pa."}]
        with patch("scrapers.scrape_ical", return_value=rows):
            out = scrapers.scrape_sidearm_home_games("https://fordhamsports.com/calendar.ashx/calendar.ics", UA_CHROME,
                                                     home_re="Bronx", school="Fordham University", borough="Bronx")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "Fordham University Men's Soccer vs Saint Louis")
        self.assertEqual(out[0]["venue"], "Fordham University (Moglia Stadium)")
        self.assertEqual(out[0]["address"], "Moglia Stadium, Bronx, NY")
        self.assertEqual(out[0]["url"], "https://x/a?b=1&c=2")


class TestDatedShowLinks(unittest.TestCase):
    def test_date_and_time_from_slug(self):
        d = _future_local(3, 21).date()
        href = f"/shows/{d:%Y-%m-%d}-mac-ohara-and-friends-900-pm/"
        page = (f'<a href="{href}">Mac O\u2019hara And Friends {d:%B} {d.day}th 9PM</a><a href="{href}">Buy Tickets</a>'
                f'<a href="/shows/{d:%Y-%m-%d}-late-show-1130-pm/"></a>')
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_dated_show_links("https://www.greenwichvillagecomedyclub.com/", UA_CHROME, venue="GVCC")
        by = {e["name"]: e for e in events}
        self.assertIn("Mac O\u2019hara And Friends", by)
        self.assertEqual(_local(by["Mac O\u2019hara And Friends"]["date"]).hour, 21)
        self.assertEqual((_local(by["Late Show"]["date"]).hour, _local(by["Late Show"]["date"]).minute), (23, 30))


class TestEncodingDefault(unittest.TestCase):
    def test_missing_charset_decodes_as_utf8(self):
        import requests as _rq
        r = _rq.models.Response()
        r.headers["content-type"] = "text/html"
        r._content = "Dvo\u0159\u00e1k \u00ae".encode("utf-8")
        r.encoding = "ISO-8859-1"
        scrapers._default_utf8(r)
        self.assertEqual(r.text, "Dvo\u0159\u00e1k \u00ae")
        r2 = _rq.models.Response()
        r2.headers["content-type"] = "text/html; charset=windows-1252"
        r2.encoding = "windows-1252"
        scrapers._default_utf8(r2)
        self.assertEqual(r2.encoding, "windows-1252")  # declared charsets are respected


if __name__ == "__main__":
    unittest.main()


class TestEventbriteOrganizerApi(unittest.TestCase):
    def _ev(self, name, days, online=False, lat="40.676", lng="-73.98", free=False, sold_out=False, lo="25.00", hi="25.00"):
        start = _future_local(days, 20).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"name": {"text": name}, "start": {"utc": start}, "url": f"https://www.eventbrite.com/e/{name.lower().replace(' ', '-')}-tickets-1",
                "online_event": online, "is_free": free, "summary": "",
                "ticket_availability": {"is_sold_out": sold_out, "minimum_ticket_price": {"major_value": lo}, "maximum_ticket_price": {"major_value": hi}},
                "venue": {"name": "Union Hall", "latitude": lat, "longitude": lng,
                          "address": {"city": "Brooklyn", "region": "NY", "localized_address_display": "702 Union St., Brooklyn, NY 11215",
                                      "localized_area_display": "Brooklyn, NY"}}}

    def test_window_params_pagination_and_filters(self):
        pages = [
            {"events": [self._ev("Late Show", 9, lo="15.00", hi="30.00"), self._ev("Stream Only", 3, online=True),
                        self._ev("Jersey Gig", 4, lat="40.73", lng="-74.40")],
             "pagination": {"has_more_items": True, "continuation": "abc"}},
            {"events": [self._ev("Early Show", 2, free=True), self._ev("Packed Show", 5, sold_out=True)],
             "pagination": {"has_more_items": False}},
        ]
        urls = []
        def fake_get(url, **kw):
            urls.append(url)
            return _resp(payload=pages[len(urls) - 1])
        with patch("scrapers._SESSION.get", side_effect=fake_get), patch("scrapers.time.sleep") as slept:
            events = scrapers.scrape_eventbrite_organizer("https://www.eventbrite.com/api/v3/organizers/17899496497/events/?order_by=start_asc", UA_CHROME)
        self.assertEqual(len(urls), 2)
        self.assertIn("/organizers/17899496497/events/", urls[0])
        self.assertIn("status=live", urls[0])
        self.assertRegex(urls[0], r"start_date\.range_start=\d{4}-\d\d-\d\dT00:00:00&start_date\.range_end=\d{4}-\d\d-\d\dT00:00:00")
        self.assertIn("continuation=abc", urls[1])
        slept.assert_called_with(scrapers.EVENTBRITE_API_GAP)
        by_name = {e["name"]: e for e in events}
        self.assertEqual(set(by_name), {"Late Show", "Early Show", "Packed Show"})
        self.assertEqual(by_name["Late Show"]["price"], "$15 - $30")
        self.assertEqual(by_name["Early Show"]["price"], "Free")
        self.assertTrue(by_name["Packed Show"]["sold_out"])
        self.assertEqual(scrapers._eb_price({"ticket_availability": {"minimum_ticket_price": {"major_value": "0.00"}, "maximum_ticket_price": {"major_value": "0.00"}}}), "Free")
        self.assertEqual(scrapers._eb_price({"ticket_availability": {"minimum_ticket_price": {"major_value": "0.00"}, "maximum_ticket_price": {"major_value": "20.50"}}}), "Free - $20.50")
        self.assertEqual(by_name["Late Show"]["address"], "702 Union St., Brooklyn, NY 11215")
        self.assertEqual(by_name["Late Show"]["venue"], "Union Hall (Brooklyn, NY)")

    def test_venue_feed_url(self):
        with patch("scrapers._SESSION.get", return_value=_resp(payload={"events": [], "pagination": {}})) as get:
            scrapers.scrape_eventbrite_organizer("https://www.eventbrite.com/api/v3/venues/35619335/events/", UA_CHROME)
        self.assertIn("/venues/35619335/events/", get.call_args[0][0])

    def test_api_has_its_own_host_rotation_and_breaker(self):
        api = "https://www.eventbrite.com/api/v3/organizers/1234567890/events/"
        self.assertEqual(scrapers._host_key(api), scrapers.EVENTBRITE_API_HOST)
        self.assertEqual(scrapers._host_key("https://www.eventbrite.com/d/ny--new-york/salsa/"), "eventbrite.")
        self.assertIn(scrapers.EVENTBRITE_API_HOST, scrapers._ROTATED_HOSTS)
        scrapers._reset_host_breakers()
        boom = MagicMock(side_effect=RuntimeError("405"))
        v = {"name": "X", "url": api, "ua": "", "scraper": boom}
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                scrapers._run_scraper(v)
        with self.assertRaisesRegex(RuntimeError, "skipped"):
            scrapers._run_scraper(v)
        self.assertEqual(boom.call_count, 2)
        # A tripped API breaker must not block the search pages, and vice versa.
        ok = {"name": "Y", "url": "https://www.eventbrite.com/d/ny--new-york/x/", "ua": "", "scraper": MagicMock(return_value=[])}
        self.assertEqual(scrapers._run_scraper(ok), [])
        scrapers._reset_host_breakers()

    def test_serial_lane_runs_one_at_a_time_and_keeps_order(self):
        api = lambda i: {"name": f"api{i}", "url": f"https://www.eventbrite.com/api/v3/organizers/10000000{i}/events/"}
        venues = [api(1), {"name": "other", "url": "https://example.com"}, api(2), api(3)]
        live = {scrapers.EVENTBRITE_API_HOST: {"api1", "api2"}}  # api3 not due: served from cache in the pool
        active, peak, lane_names = [0], [0], []
        import threading
        lock = threading.Lock()
        def worker(v):
            with lock:
                if v["name"] in ("api1", "api2"):
                    lane_names.append(v["name"])
                    active[0] += 1
                    peak[0] = max(peak[0], active[0])
            time.sleep(0.01)
            with lock:
                if v["name"] in ("api1", "api2"):
                    active[0] -= 1
            return v["name"]
        with patch.object(scrapers, "EVENTBRITE_API_GAP", 0):
            out = scrapers._run_with_lanes(venues, worker, live, workers=4)
        self.assertEqual(out, ["api1", "other", "api2", "api3"])
        self.assertEqual(peak[0], 1)
        self.assertEqual(lane_names, ["api1", "api2"])


class TestLanes(unittest.TestCase):
    def test_meetup_lane_caps_concurrency_and_all_due_refresh(self):
        import threading
        venues = [{"name": f"m{i}", "url": f"https://www.meetup.com/find/?keywords={i}"} for i in range(9)]
        live = {"meetup.com": {v["name"] for v in venues}}
        active, peak = [0], [0]
        lock = threading.Lock()
        def worker(v):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            return v["name"]
        with patch.object(scrapers, "MEETUP_GAP", 0):
            out = scrapers._run_with_lanes(venues, worker, live, workers=8)
        self.assertEqual(out, [v["name"] for v in venues])
        self.assertLessEqual(peak[0], scrapers.MEETUP_LANE_THREADS)
        self.assertGreater(peak[0], 1)

    def test_uncapped_rotation_picks_every_due_source(self):
        venues = [{"name": f"EB API {i}", "url": f"https://www.eventbrite.com/api/v3/organizers/10000000{i}/events/"} for i in range(30)]
        with patch("scrapers._load_venue_cache", return_value=None), patch("scrapers.open", create=True, side_effect=OSError):
            picked = scrapers._pick_rotation_refreshes(venues, scrapers.EVENTBRITE_API_HOST, None, scrapers.EVENTBRITE_TTL, now=1000)
        self.assertEqual(len(picked), 30)


class TestEventbriteOrganizerFile(unittest.TestCase):
    def test_organizer_file_loads_into_api_sources(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"sources": [{"id": "123456789", "kind": "venue", "name": "Some Venue", "category": "music"},
                                   {"id": "bad", "kind": "organizer", "name": "Bad"},
                                   {"id": "987654321", "kind": "organizer", "name": "Promoter"}],
                       "excluded": [{"id": "555555555", "name": "Skip"}]}, f)
        try:
            rows = scrapers._load_eventbrite_organizers(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(rows, [("venue", "123456789", "Some Venue", "music"), ("organizer", "987654321", "Promoter", "community")])
        self.assertEqual(scrapers._load_eventbrite_organizers("/nonexistent.json"), [])

    def test_repo_organizer_file_is_valid(self):
        with open(scrapers.EVENTBRITE_ORGANIZERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        ids = [s["id"] for s in data["sources"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(ids) & {x["id"] for x in data.get("excluded", [])})
        api_urls = [v["url"] for v in scrapers.VENUES if "/api/v3/" in v["url"]]
        self.assertGreaterEqual(len(api_urls), len(ids))


class TestDiscoverEventbrite(unittest.TestCase):
    def test_tally_keeps_in_person_nyc_and_counts_venue_organizers(self):
        sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))
        import discover_eventbrite as de
        rows = [
            {"eid": "1", "org": "10", "venue_id": "v1", "venue": "Hall", "lat": "40.70", "lng": "-73.95", "online": False, "tags": ["Comedy"]},
            {"eid": "2", "org": "10", "venue_id": "v1", "venue": "Hall", "lat": "40.70", "lng": "-73.95", "online": False, "tags": ["Comedy"]},
            {"eid": "3", "org": "11", "venue_id": "v1", "venue": "Hall", "lat": "40.70", "lng": "-73.95", "online": False, "tags": ["Music"]},
            {"eid": "4", "org": "12", "venue_id": "v2", "venue": "Hoboken Bar", "lat": "40.74", "lng": "-74.03", "online": False, "tags": []},
            {"eid": "5", "org": "13", "venue_id": None, "venue": None, "lat": None, "lng": None, "online": True, "tags": []},
        ]
        orgs, venues = de.tally(rows)
        self.assertEqual(set(orgs), {"10", "11"})
        self.assertEqual(len(orgs["10"]["eids"]), 2)
        self.assertEqual(venues["v1"]["orgs"], {"10", "11"})
        self.assertNotIn("v2", venues)  # Hoboken is outside the five boroughs
        self.assertEqual(de.category_for(["Comedy", "Standupcomedy"]), "comedy")
        self.assertEqual(de.category_for(["Nightlife", "Party"]), "clubbing")
        self.assertEqual(de.category_for([]), "community")


class TestNycGeo(unittest.TestCase):
    def test_borough_polygons(self):
        import nyc_geo
        self.assertEqual(nyc_geo.borough_at(40.6760, -73.9801), "brooklyn")
        self.assertEqual(nyc_geo.borough_at(40.7580, -73.9855), "manhattan")
        self.assertEqual(nyc_geo.borough_at(40.8296, -73.9262), "bronx")
        self.assertEqual(nyc_geo.borough_at(40.7580, -73.8303), "queens")
        self.assertEqual(nyc_geo.borough_at(40.6437, -74.0736), "staten_island")
        self.assertEqual(nyc_geo.borough_at(40.7335, -74.0119), "manhattan")  # Pier 45, in the river
        for lat, lng in ((40.7440, -74.0324), (40.7178, -74.0431), (40.9312, -73.8988)):  # Hoboken, Jersey City, Yonkers
            self.assertIsNone(nyc_geo.borough_at(lat, lng))
        self.assertFalse(scrapers._eb_venue_in_nyc({"latitude": "40.7440", "longitude": "-74.0324", "address": {"city": "Hoboken"}}))


class TestLocationPins(unittest.TestCase):
    def test_extract_address_only_for_nyc(self):
        import nyc_geo
        self.assertEqual(nyc_geo.extract_address("Producers Club Theaters (358 W 44th St, New York, NY)"), "358 w 44th st, new york")
        self.assertEqual(nyc_geo.extract_address("Cassette (68-38 forest avenue, ridgewood, new york 11385"), "68-38 forest avenue, ridgewood")
        self.assertEqual(nyc_geo.extract_address("Venue (1412 Broadway, New York, NY)"), "1412 broadway, new york")
        for t in ("Just One Dance Studio (500 Stuyvesant Avenue, Lyndhurst, NJ)", "Lancer's (459 Ferry St, Newark, NJ)",
                  "123 Main St, Stamford 06901", "Smoke Jazz Club", "Room 224, 19 St, New York"):
            self.assertIsNone(nyc_geo.extract_address(t), t)

    def test_geocode_rejects_closest_match_guesses(self):
        import nyc_geo
        def fake(label_house, street, lat=40.759485, lng=-73.991458):
            return _resp(payload={"features": [{"geometry": {"coordinates": [lng, lat]},
                                                "properties": {"housenumber": label_house, "street": street}}]})
        s = MagicMock()
        s.get.return_value = fake("358", "WEST 44 STREET")
        self.assertEqual(nyc_geo.geocode("358 w 44th st, new york", session=s), (40.759485, -73.991458, "manhattan"))
        s.get.return_value = fake("1412", "B'WAY")
        self.assertIsNotNone(nyc_geo.geocode("1412 broadway, new york", session=s))
        s.get.return_value = fake("999", "HEMLOCK STREET")  # "999 Nowhere St" -> nearest real street
        self.assertIsNone(nyc_geo.geocode("999 nowhere st, brooklyn", session=s))
        s.get.return_value = fake("120", "FURMAN STREET")  # wrong house number
        self.assertIsNone(nyc_geo.geocode("304 furman street, brooklyn", session=s))

    def test_apply_geocodes_pins_and_drops_placeholders(self):
        import tempfile
        cache = {"358 w 44th st, new york": [40.7595, -73.9915, "manhattan"]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(cache, f)
        results = [{"events": [
            {"name": "A", "venue": "Producers Club (358 W 44th St, New York, NY)"},
            {"name": "B", "venue": "Madison Square Garden", "lat": 40.7128, "lng": -74.0060},
            {"name": "C", "venue": "Misse Tango Company", "address": "Misse Tango Company, New York City, United States", "lat": 40.87, "lng": -73.88},
            {"name": "D", "venue": "Real Spot", "address": "520 8th Ave, New York, NY", "lat": 40.7537, "lng": -73.9921},
        ]}]
        try:
            with patch("nyc_geo.geocode", side_effect=AssertionError("cached; must not call")):
                scrapers._apply_geocodes(results, limit=10, gap=0, cache_path=f.name)
        finally:
            os.unlink(f.name)
        a, b, c, d = results[0]["events"]
        self.assertEqual((a["lat"], a["borough"]), (40.7595, "manhattan"))
        self.assertIsNone(b["lat"])  # City Hall placeholder
        self.assertIsNone(c["lat"])  # city-level address: the feed's pin was a guess
        self.assertEqual(d["lat"], 40.7537)

    def test_resolve_priority_and_needle_guards(self):
        import venues_geo
        # curated pin beats a feed's district centroid
        geo = venues_geo.resolve_event_geo({"venue": "Bowery Ballroom", "lat": 40.7593, "lng": -73.9902})
        self.assertEqual((geo["lat"], geo["lng"]), (40.7204, -73.9934))
        # an address in the parentheses must not trigger the "atlantic ave" needle
        self.assertIsNone(venues_geo.resolve_event_geo({"venue": "Corner Bakery Pop-Up (572 Atlantic Ave, Brooklyn, NY)"}))
        # out-of-city text never takes a needle pin
        self.assertIsNone(venues_geo.resolve_event_geo({"venue": "Ethical Culture Society of Bergen County (687 Larch Ave, Teaneck, NJ)"}))
        self.assertIsNone(venues_geo.resolve_event_geo({"venue": "Online (On-Demand Platform)", "lat": 40.7, "lng": -73.95}))

    def test_borough_from_pin_zip_and_label(self):
        import template
        self.assertEqual(template._event_city("Some Studio", "DanceUS", {"lat": 40.7706, "lng": -73.9561}, {}), "manhattan")
        self.assertEqual(template._event_city("Hoboken Bar", "X", {"lat": 40.7440, "lng": -74.0324}, {}), "other")
        # pin a few meters into Brooklyn on Wyckoff Ave, but the ZIP / label says Queens
        border = {"lat": 40.7055, "lng": -73.9234}
        self.assertEqual(template._event_city("Trans-Pecos (9-15 Wyckoff Ave, Queens, NY 11385)", "RA", border, {}), "queens")
        self.assertEqual(template._event_city("Knockdown Center (Queens, NY)", "TM", border, {}), "queens")


class TestMorePins(unittest.TestCase):
    def test_parks_learned_pins_and_parser_gaps(self):
        import nyc_geo, venues_geo
        self.assertEqual(nyc_geo.park_pin("Juniper Valley Park Tennis Courts")[2], "queens")
        self.assertIsNone(nyc_geo.park_pin("Park Slope Area Social"))  # neighborhood, not the Queens strip named "Park Slope"
        self.assertEqual(nyc_geo._street_key("court street"), ["ct", "st"])
        self.assertEqual(nyc_geo.extract_address("Alphabet City Beer Co. (96 Avenue C, New York, NY)"), "96 avenue c, new york")
        self.assertEqual(nyc_geo.extract_address("Cup Of Joe (8823 3rd Ave, Kings County, NY)"), "8823 3rd ave, kings county")
        self.assertIsNone(nyc_geo.extract_address("Cornerstone Bar (288 Jericho Turnpike, Mineola, NY)"))
        self.assertEqual(venues_geo.resolve_event_geo({"venue": "DROM (New York)"})["venue"], "Drom NYC")
        self.assertTrue(nyc_geo.pin_contradicts_address({"venue": "The Overlook (Forest Park)", "address": "Myrtle Ave, Park Lane S, Queens",
                                                         "lat": 40.7517, "lng": -73.9723}))
        results = [{"venue": "TM", "events": [{"name": "a", "venue": "Chelsea Garden Hall", "lat": 40.7466, "lng": -74.0090}]},
                   {"venue": "DoNYC", "events": [{"name": "b", "venue": "Chelsea Garden Hall"},
                                                 {"name": "c", "venue": "Overlook"},
                                                 {"name": "d", "venue": "Chelsea Garden Hall (Queens, NY)"}]}]
        self.assertEqual(scrapers._apply_learned_pins(results), 1)
        b, c, d = results[1]["events"]
        self.assertEqual(b["lat"], 40.7466)
        self.assertNotIn("lat", c)  # one-word names are not shared
        self.assertNotIn("lat", d)  # text says Queens; the learned pin is Manhattan


class TestOutsideNyc(unittest.TestCase):
    def test_unknown_borough_is_citywide_not_outside(self):
        import template
        self.assertEqual(template._event_city("Queer Social: Curated Events For LGBTQ People", "Meetup: Karaoke", None, {}), "citywide")
        self.assertEqual(template._event_city("Lancer's Restaurant (459 Ferry St, Newark, NJ)", "Meetup", None, {}), "other")
        self.assertIn("citywide", template.DEFAULT_CITIES)
        self.assertNotIn("other", template.DEFAULT_CITIES)

    def test_outside_areas(self):
        import nyc_geo, template
        self.assertEqual(nyc_geo.outside_area("Lancer's (459 Ferry St, Newark, NJ)"), "nj")
        self.assertEqual(nyc_geo.outside_area("Mulcahy's Pub (3232 Railroad Ave, Wantagh)"), "long_island")
        self.assertEqual(nyc_geo.outside_area("", 40.744, -74.032), "nj")          # Hoboken pin
        self.assertEqual(nyc_geo.outside_area("", 40.931, -73.899), "westchester_hv")  # Yonkers pin
        self.assertEqual(nyc_geo.outside_area("Fort Lauderdale", 26.1, -80.1), "outside_other")
        self.assertEqual(template.resolve_subarea("other", {"venue": "Wellmont Theater"}, None)[1], "nj")


class TestDuplicateMerging(unittest.TestCase):
    def _ev(self, name, venue, src, hour=20, minute=0, cat="music", lat=None, lng=None):
        when = _future_local(3, hour, minute)
        e = {"name": name, "venue": venue, "_source_venue": src, "date": when.astimezone(timezone.utc).isoformat(),
             "_time": when.astimezone(scrapers.EASTERN), "category": cat, "url": f"https://x.example/{abs(hash((name, src)))}"}
        if lat:
            e["lat"], e["lng"] = lat, lng
        return e

    def test_broadway_suffixes_unicode_and_cross_listings(self):
        import template
        evs = [
            self._ev("MJ", "Neil Simon Theatre (New York, NY)", "Ticketmaster NYC"),
            self._ev("MJ (NY)", "Neil Simon Theatre (New York, NY)", "Ticketmaster NYC"),
            self._ev("MJ - The Musical - New York", "Neil Simon Theatre", "SeatGeek NYC"),
            self._ev("¿Qué?", "Eris Deep Space", "Eris Deep Space", 21, 15, "comedy", 40.7249, -73.9420),
            self._ev("¿Qué?", "Eris Deep Space", "Brooklyn Comedy Collective", 21, 30, "comedy", 40.7249, -73.9420),
            self._ev("#1 REGGAETON BAR in Manhattan Party", "San Antonios", "Perreo Parrty", 22, 0, "clubbing"),
            self._ev("#1 LATIN THURSDAY Party in Manhattan", "San Antonios", "Perreo Parrty", 22, 0, "clubbing"),
            self._ev("Speed Dating for Single Professionals Ages 40s & 50s", "Motto Chelsea", "NY Minute Dating", 19, 0, "community"),
            self._ev("Single Professionals Ages 40s & 50s Speed Dating", "Motto Chelsea", "Singles Events", 19, 0, "community"),
            self._ev("Intermediate Hip-Hop", "The Dance Loft", "DanceUS", 18, 0, "dance"),
            self._ev("Advanced Hip-Hop", "The Dance Loft", "DanceUS", 18, 0, "dance"),
        ]
        out = template._merge_duplicates(evs)
        names = sorted(e["name"] for e in out)
        self.assertEqual(len([n for n in names if n.startswith("MJ")]), 1)
        self.assertEqual(names.count("¿Qué?"), 1)
        self.assertEqual(len([n for n in names if n.startswith("#1")]), 1)
        self.assertEqual(len([n for n in names if "Speed Dating" in n]), 1)
        self.assertIn("Intermediate Hip-Hop", names)
        self.assertIn("Advanced Hip-Hop", names)


class TestDeferredWeeks(unittest.TestCase):
    def test_days_split_into_weekly_files_and_lean_markup(self):
        events = [{"name": f"Show {i}", "venue": "Brooklyn Bowl", "category": "music",
                   "date": _future_local(i, 20).astimezone(timezone.utc).isoformat(), "url": f"https://x.com/{i}"}
                  for i in range(0, 20)]
        payload = {"venues": [{"venue": "Brooklyn Bowl", "url": "https://x.com", "events": events}]}
        page, files = render_page(payload, split_deferred=True)
        # the rest of today (deferred_days_0) and the search index come with the later days
        self.assertEqual((files[0][0], files[-1][0]), ("deferred_days_0.html", "search_index.txt"))
        files = files[1:-1]
        self.assertEqual(len(files), 8)
        m = re.search(r"data-chunks='([^']+)'", page)
        manifest = json.loads(html_unescape(m.group(1)))
        # today inline; the next six days one file each; weekly after that
        self.assertEqual([len(c["dates"]) for c in manifest if "days_0" not in c["src"]], [1, 1, 1, 1, 1, 1, 7, 6])
        self.assertIn("Show 3", files[2][1])
        self.assertIn("Show 19", files[7][1])
        li = re.search(r'<li class="event.*?</li>', files[0][1], re.S).group(0)
        for gone in ("data-subarea-name", "data-event-id", "data-time-str", 'data-guestlist="false"', "style=", "\n  "):
            self.assertNotIn(gone, li)
        self.assertIn(".pc-c-", page)  # pill colours live in the stylesheet


class TestDonycBorough(unittest.TestCase):
    def test_area_maps_to_borough_and_is_used_without_pin(self):
        import template
        self.assertEqual(scrapers._donyc_area_borough("Midtown Manhattan"), "manhattan")
        self.assertEqual(scrapers._donyc_area_borough("East Village / NoHo"), "manhattan")
        self.assertEqual(scrapers._donyc_area_borough("The Bronx"), "bronx")
        self.assertEqual(scrapers._donyc_area_borough("New Jersey"), "other")
        self.assertIsNone(scrapers._donyc_area_borough(""))
        self.assertEqual(template._event_city("Sleepwalk", "DoNYC Citywide", None, {"borough": "brooklyn"}), "brooklyn")


class TestEventTimes(unittest.TestCase):
    def _ev(self, name, days, hour, minute=0, venue="Some Hall", **kw):
        return {"name": name, "venue": venue, "url": f"https://x.example/{name.replace(' ', '')}",
                "date": _future_local(days, hour, minute).astimezone(timezone.utc).isoformat(), **kw}

    def test_time_from_text(self):
        self.assertEqual(scrapers.time_from_text("<b>Showtimes:</b> 7:00 PM &amp; 8:30 PM"), (19, 0))
        self.assertEqual(scrapers.time_from_text("a class every Friday at 6:00pm"), (18, 0))
        self.assertEqual(scrapers.time_from_text("party from 10 p.m."), (22, 0))
        self.assertIsNone(scrapers.time_from_text("Room 5 pm"))
        self.assertIsNone(scrapers.time_from_text("Age 13 and up"))

    def test_allevents_card_times(self):
        from bs4 import BeautifulSoup
        page = """<div class="meta"><div class="meta-top"><div class="date"> Fri, 06 Nov, 2026 - 07:30 PM </div></div>
                  <div class="meta-middle"><div class="title"><a href="https://allevents.in/new-york/show/200030717316036"> Big Show </a></div></div></div>
                  <div class="top"><div class="sec"><h3 class="event-title-v3"> Featured Thing </h3></div>
                  <div class="wrap"><div class="event-date-v3"> Tue, 24 Nov • 09:00 AM + 19 more </div></div></div>
                  <div class="meta"><div class="date">Fri, 05 Mar • 12:00 AM</div><div class="title"><a href="/x/111111111111">No Time</a></div></div>"""
        t = scrapers._allevents_card_times(BeautifulSoup(page, "html.parser"))
        self.assertEqual(t["200030717316036"], ((11, 6), (19, 30)))
        self.assertEqual(t[scrapers._title_key("Featured Thing")], ((11, 24), (9, 0)))
        self.assertNotIn("111111111111", t)

    def test_merged_time_resorts_and_unknown_goes_last(self):
        import template
        feed = [self._ev(f"Date Only {i}", 2, 0, venue=f"Hall {i}") for i in range(3)] + [self._ev("Late Show", 2, 0, venue="Bowery Ballroom")]
        timed = [self._ev("Early Show", 2, 18, venue="Mercury Lounge"), self._ev("Late Show", 2, 22, venue="Bowery Ballroom"),
                 self._ev("Museum Talk", 2, 0, venue="Queens Museum", category="art"),
                 self._ev("Midnight Rave", 2, 0, venue="Elsewhere", category="clubbing")]
        dated, _tba, _on = template.group_by_date([{"venue": "AllEvents", "url": "https://a.example", "events": feed},
                                                   {"venue": "Mixed", "url": "https://b.example", "events": timed}])
        evs = dated[0][1]
        names = [e["name"] for e in evs]
        self.assertLess(names.index("Early Show"), names.index("Late Show"))     # re-sorted after the merge
        late = evs[names.index("Late Show")]
        self.assertFalse(late.get("_time_unknown"))
        self.assertEqual(late["_time"].hour, 22)
        unknown = [e for e in evs if e.get("_time_unknown")]
        self.assertEqual({e["name"] for e in unknown}, {"Date Only 0", "Date Only 1", "Date Only 2", "Museum Talk"})
        self.assertTrue(all(e.get("_time_unknown") for e in evs[-len(unknown):]))  # unknown times sort last
        self.assertIn("Midnight Rave", names[:1])                                  # a real midnight start stays timed
        self.assertEqual(template.format_when(unknown[0]), "Time TBA")

    def test_unknown_time_has_no_epoch_so_today_keeps_it(self):
        events = [self._ev(f"Date Only {i}", 0, 0, venue=f"Hall {i}") for i in range(3)]
        for e in events:
            e["date"] = _future_local(0, 0).astimezone(timezone.utc).isoformat()
        page = render_page({"venues": [{"venue": "AllEvents", "url": "https://a.example", "events": events}]})
        li = re.search(r'<li class="event.*?</li>', page, re.S).group(0)
        self.assertNotIn("data-epoch", li)
        self.assertIn('data-time-mins="-1"', li)
        self.assertIn("Time TBA", li)


class TestVenueScraperFixes(unittest.TestCase):
    def test_town_hall_titles_with_quotes(self):
        when = _future_local(5, 20).strftime("%Y-%m-%dT%H:%M:%S")
        rsc = ('{"title":{"rendered":"LPR Presents: JOHN SCOFIELD\'S \\"ELECTROSPECTIVE\\""},"slug":"scofield",'
               '"meta_box":{"ticketmaster_id":"1","dates":[{"date":"' + when + '"}]}}')
        page = '<script>self.__next_f.push([1,' + json.dumps(rsc) + '])</script>'
        with patch("scrapers._SESSION.get", return_value=_resp(text=page)):
            events = scrapers.scrape_the_town_hall(None, None)
        self.assertEqual([e["name"] for e in events], ['LPR Presents: JOHN SCOFIELD\'S "ELECTROSPECTIVE"'])

    def test_html_cards_follows_pages(self):
        from bs4 import BeautifulSoup
        def page(n):
            if n > 3:
                return BeautifulSoup("<html><body></body></html>", "html.parser")
            d = _future_local(n, 20)
            return BeautifulSoup(f'<div><a href="/tm-event/show-{n}/">Show {n}</a> {d:%B} {d.day}, {d.year} 8:00 PM</div>', "html.parser")
        urls = []
        def fake_soup(url, ua=None, timeout=15):
            urls.append(url)
            return page(1 if url.rstrip("/").endswith(".com") else int(url.rstrip("/").split("/")[-1]))
        with patch("scrapers.fetch_soup", side_effect=fake_soup), patch("scrapers.time.sleep"):
            events = scrapers.scrape_html_cards("https://club.example.com/", None, link_re="^/tm-event/", pages=10)
        self.assertEqual(sorted(e["name"] for e in events), ["Show 1", "Show 2", "Show 3"])
        self.assertEqual(urls[1], "https://club.example.com/page/2/")
        self.assertEqual(len(urls), 4)  # stops at the first page with nothing new


class TestOvationtixCalendar(unittest.TestCase):
    MONTH = """<select onChange="location.href='/trs/cal/621/'+this.value">
<OPTION VALUE='1796101200000' SELECTED >December 2099</OPTION></select>
<td valign='top' class='datePast' ><span class='numberPast'>05</span> <br></td>
<td valign='top' class='date' ><span class='number'>07</span><br/><br/>
 <div class="calendarProd"><div class="prodName">
  <div class="superSubTitle superTitle">wild project presents</div>
  Wild Works: Puppetry On The Edge</div>
 <div style="width:100%;"><div class="perf">
  <a href="https://ci.ovationtix.com/621/production/1271460?performanceId=11887546">7:00pm&nbsp;&raquo;</a>
 </div></div></div>
 <div class="calendarProd"><div class="prodName">Sold Out Thing</div>
 <div style="width:100%;"><div class="perf"><img alt="none left"/> 9:30pm</div></div></div></td>"""
    SERIES = """<td class="prod dates">Sun, Dec 6 - Sun, Dec 20</td>
<td class="super"><div class="calendarProd1"><a href='https://ci.ovationtix.com/35441/production/1295441'></a></div></td>"""

    def test_month_grid(self):
        now = datetime(2099, 12, 1, tzinfo=scrapers.EASTERN)
        evs = scrapers._ovationtix_month(self.MONTH, "https://web.ovationtix.com/trs/cal/621", "Wild Project", "195 E 3rd St", now)
        self.assertEqual([(e["name"], e["date"][:16]) for e in evs],
                         [("Wild Works: Puppetry On The Edge", "2099-12-07T19:00"), ("Sold Out Thing", "2099-12-07T21:30")])
        self.assertIn("performanceId=11887546", evs[0]["url"])
        self.assertNotIn("sold_out", evs[0])
        self.assertTrue(evs[1]["sold_out"])
        self.assertEqual(evs[0]["address"], "195 E 3rd St")

    def test_series_list_reads_performances(self):
        soon = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).strftime("%Y-%m-%d") + " 20:00"
        payload = {"productionName": "SantaCon: The Play", "performances": [
            {"id": 1, "startDate": soon, "allDay": False, "ticketsAvailable": True},
            {"id": 2, "startDate": "2001-01-01 20:00", "allDay": False, "ticketsAvailable": True}]}

        def fake_get(url, **kw):
            return _resp(text=self.SERIES) if "/trs/cal/" in url else _resp(payload=payload)
        with patch("scrapers._SESSION.get", side_effect=fake_get) as get:
            evs = scrapers.scrape_ovationtix_calendar("https://web.ovationtix.com/trs/cal/35441", "UA", venue="TNC")
        self.assertEqual([e["name"] for e in evs], ["SantaCon: The Play"])
        self.assertEqual(evs[0]["url"], "https://ci.ovationtix.com/35441/production/1295441?performanceId=1")
        api_call = [c for c in get.call_args_list if "Production(1295441)" in c.args[0]][0]
        self.assertEqual(api_call.kwargs["headers"]["clientId"], "35441")


class TestCardRangeStartTime(unittest.TestCase):
    """html_cards: a range whose start has no a.m./p.m. ('5:30–8:30 p.m.', Brooklyn Botanic Garden) starts at 5:30 p.m."""

    def test_ranges(self):
        cases = {
            "Thursday, December 10, 2026 | 5:30–8:30 p.m. | Preregistration Required": (17, 30),
            "Tuesday, December 8, 2026 | 4:30–7:30 p.m.*": (16, 30),
            "11–1 p.m.": (11, 0), "12–3 p.m.": (12, 0), "10 a.m.–8 p.m.": (10, 0), "9-11 pm": (21, 0),
            "11–2 am": (23, 0), "Doors 7pm, show 8pm": (20, 0), "Dec 3 - 7 pm show": (19, 0), "12/3-7pm": (19, 0),
            "no time": None,
        }
        for text, want in cases.items():
            self.assertEqual(scrapers._card_time(text), want, text)


class TestNycTriviaList(unittest.TestCase):
    VENUE = {"_id": "c2288477-bc4f-4eb0-a45d-494941124ba0", "coordinates": {"_type": "geopoint", "lat": 40.6739, "lng": -73.9571},
             "day": {"name": "Tuesday"}, "dayNote": None,
             "location": {"city": "Brookyln", "state": "NY", "street": "724 Franklin Ave", "zipcode": "11238"},
             "mixtape": None, "name": "The Crown Inn", "neighborhood": {"name": "Crown Heights"},
             "slug": {"_type": "slug", "current": "the-crown-inn"}, "time": "7:30pm"}

    def _page(self, venues):
        flight = "8:[" + ",".join(json.dumps(v, separators=(",", ":")) for v in venues) + "]"
        return "<html><script>self.__next_f.push(" + json.dumps([1, flight]) + ")</script></html>"

    def test_weekly_quiz_nights(self):
        monthly = dict(self.VENUE, _id="00000000-0000-0000-0000-000000000001", name="Monthly Bar", dayNote="Monthly",
                       slug={"current": "monthly-bar"})
        with patch("scrapers._SESSION.get", return_value=_resp(text=self._page([self.VENUE, monthly]))), \
                patch("scrapers.open", side_effect=OSError, create=True):
            evs = scrapers.scrape_nyc_trivia_list("x", "UA", weeks=2)
        self.assertEqual({e["venue"] for e in evs}, {"The Crown Inn"})
        self.assertEqual(len(evs), 2)
        e = evs[0]
        local = datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((local.weekday(), local.hour, local.minute), (1, 19, 30))
        self.assertEqual(e["name"], "Trivia Night at The Crown Inn")
        self.assertEqual(e["address"], "724 Franklin Ave, Brooklyn, NY 11238")
        self.assertEqual(e["neighborhood"], "Crown Heights")
        self.assertEqual(e["url"], "https://www.nyctrivialist.com/venue/the-crown-inn")

    def test_dates_notes_and_holidays(self):
        from datetime import date as _d
        tue = 1
        self.assertEqual(scrapers._trivia_dates(tue, None, _d(2026, 12, 14), 3), [_d(2026, 12, 15), _d(2026, 12, 22), _d(2026, 12, 29)])
        self.assertEqual(scrapers._trivia_dates(tue, "Last Tuesday of the month", _d(2026, 12, 14), 3), [_d(2026, 12, 29)])
        self.assertEqual(scrapers._trivia_dates(tue, "Every other Tuesday", _d(2026, 12, 14), 3), [])
        self.assertEqual(scrapers._trivia_dates(3, None, _d(2026, 12, 21), 2), [])   # Thu Dec 24 and 31
        self.assertEqual(scrapers._trivia_dates(4, None, _d(2026, 12, 21), 3), [_d(2027, 1, 8)])   # Fri Dec 25, Jan 1 skipped

    def test_refresh_picks_host_page_then_bar_site(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import refresh_trivia_links as r
        page = ('<a href="https://www.instagram.com/crowninnbk/">instagram.com/crowninnbk/</a>'
                '<a href="https://www.geekswhodrink.com/venues/2438424351/">Host Page</a>'
                '<a href="https://www.geekswhodrink.com/">website</a>')
        self.assertEqual(r.best_link(page), "https://www.geekswhodrink.com/venues/2438424351/")
        page2 = ('<a href="https://www.instagram.com/x/">instagram.com/x/</a>'
                 '<a href="https://www.thebarlowbk.com/">thebarlowbk.com</a><a href="https://brainytrivia.com/">website</a>')
        self.assertEqual(r.best_link(page2), "https://www.thebarlowbk.com/")
        self.assertIsNone(r.best_link('<a href="https://www.instagram.com/x/">instagram.com/x/</a>'))
