"""Bay Area venues whose own calendars SF venue discovery found but couldn't read on its own:
Freight & Salvage (Tessitura TNEW), San Francisco Performances, The Back Room (Humanitix
JSON-LD list), Henry J. Kaiser Center (Elfsight), Arcana and Tamarack (iCal), Mothership
(Tockify) and The Love Potion Library (Luma)."""

import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers
import sf_scrapers
from sf_direct_enrichment import is_blocked_aggregator_url


def _resp(text="", payload=None):
    r = MagicMock()
    r.status_code = 200
    r.text = text
    r.json.return_value = payload
    r.raise_for_status.return_value = None
    return r


def _local(iso):
    return datetime.fromisoformat(iso).astimezone(sf_scrapers.PACIFIC)


class TnewTest(unittest.TestCase):
    def _payload(self, when):
        return {"productions": [
            {"productionTitle": "2026 The Fretliners", "listingImageUrl": "https://thefreight.org/x.jpg",
             "productionSeasonActionUrl": "https://secure.thefreight.org/16168",
             "performances": [{
                 "iso8601DateString": when.strftime("%Y-%m-%dT%H:%M:%S.0000000-08:00"),
                 "performanceTitle": 'The Fretliners<br><font style="font-size:80%">When The Kettle Sings Tour</font>',
                 "actionUrl": "https://secure.thefreight.org/16168/16169-fretliners",
                 "isPerformanceVisible": True, "isOnSale": True}]},
            {"productionTitle": "Hidden", "performances": [{
                "iso8601DateString": when.strftime("%Y-%m-%dT%H:%M:%S.0000000-08:00"),
                "performanceTitle": "Members only", "isPerformanceVisible": False}]},
            {"productionTitle": "Gone", "performances": [{
                "iso8601DateString": when.strftime("%Y-%m-%dT%H:%M:%S.0000000-08:00"),
                "performanceTitle": "Jane Doe - CANCELLED", "isPerformanceVisible": True}]},
        ]}

    def test_reads_productionseasons_in_pacific_time(self):
        when = (datetime.now(sf_scrapers.PACIFIC) + timedelta(days=3)).replace(hour=20, minute=0, second=0, microsecond=0)
        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.post.return_value = _resp(payload=self._payload(when))
            evs = sf_scrapers.scrape_tnew_sf("https://secure.thefreight.org/events", "ua", venue="Freight & Salvage",
                                             address="2020 Addison St, Berkeley, CA 94704")
        url, kwargs = sess.post.call_args[0][0], sess.post.call_args[1]
        self.assertEqual(url, "https://secure.thefreight.org/api/products/productionseasons")
        self.assertIn("startDate", kwargs["json"])
        self.assertEqual(len(evs), 1)  # hidden and cancelled performances are left out
        ev = evs[0]
        self.assertEqual(ev["name"], "The Fretliners")
        self.assertEqual((_local(ev["date"]).hour, _local(ev["date"]).minute), (20, 0))
        self.assertEqual(ev["url"], "https://secure.thefreight.org/16168/16169-fretliners")
        self.assertEqual(ev["venue"], "Freight & Salvage")
        self.assertEqual(ev["address"], "2020 Addison St, Berkeley, CA 94704")
        self.assertFalse(is_blocked_aggregator_url(ev["url"]))


SFP_HTML = """
<div class="calendar-content-month"><h2>December 2026</h2>
  <div class="listing-container-new" data-link="2627/angel-blue">
    <h3><span class="performance-listing-block">Angel Blue<span class="performance-listing-instrument">Soprano</span></span>
        <span class="performance-listing-block">Bryan Wagorn<span class="performance-listing-instrument">Piano</span></span></h3>
    <p class="listing-container-performance-date">Fri Dec 11<span class="bar">&ensp;|&ensp;</span> 7:30pm</p>
  </div>
  <div class="listing-container-new" data-link="2627/saturday-morning-3">
    <h3><span class="performance-listing-block">Esm&eacute; Quartet</span></h3>
    <p class="listing-container-performance-subhead">Saturday Mornings</p>
    <p class="listing-container-performance-date">Sat Dec 12<span class="bar">&ensp;|&ensp;</span> 10:00am</p>
  </div>
</div>
<div class="calendar-content-month"><h2>January 2027</h2>
  <div class="listing-container-new" data-link="2627/ptdc-1">
    <h3><span class="performance-listing-block">Paul Taylor Dance Company&mdash;Airs</span></h3>
    <p class="listing-container-performance-date">Thu Jan 7<span class="bar">&ensp;|&ensp;</span> 7:30pm</p>
  </div>
</div>
"""

SFP_SHOW = {
    "2627/angel-blue": '<script type="application/ld+json">{"location": {"@type": "Place", "name": "Herbst Theatre"}}</script>'
                       '<p class="perfinfo-price-new">$85/$75/$65</p>',
    "2627/saturday-morning-3": '<p class="perfinfo-venue-new">Herbst Theatre<a href="#">Venue Information</a></p>',
    "2627/ptdc-1": '<script type="application/ld+json">{"location": {"@type": "Place", "name": "Presidio Theatre"}}</script>',
}


class SfPerformancesTest(unittest.TestCase):
    def test_parses_calendar_months(self):
        shows = sf_scrapers.parse_sf_performances_calendar(SFP_HTML)
        self.assertEqual([(t, d, p) for t, d, p in shows], [
            ("Angel Blue & Bryan Wagorn", datetime(2026, 12, 11, 19, 30), "2627/angel-blue"),
            ("Saturday Mornings: Esmé Quartet", datetime(2026, 12, 12, 10, 0), "2627/saturday-morning-3"),
            ("Paul Taylor Dance Company—Airs", datetime(2027, 1, 7, 19, 30), "2627/ptdc-1"),
        ])

    def test_scrape_reads_hall_and_price_from_show_pages(self):
        def fake_fetch(url, headers=None, **_kw):
            for path, body in SFP_SHOW.items():
                if url.endswith(path + ".html"):
                    return 200, body
            return 200, SFP_HTML
        with patch.object(sf_scrapers, "fetch_text", side_effect=fake_fetch):
            evs = sf_scrapers.scrape_sf_performances("https://sfperformances.org/performances/performance-calendar.html",
                                                    "ua", today=date(2026, 12, 10))
        by_name = {e["name"]: e for e in evs}
        blue = by_name["Angel Blue & Bryan Wagorn"]
        self.assertEqual(blue["venue"], "Herbst Theatre")
        self.assertEqual(blue["address"], "401 Van Ness Ave, San Francisco, CA 94102")
        self.assertEqual(blue["price"], "$65+")
        self.assertEqual(blue["url"], "https://sfperformances.org/performances/2627/angel-blue.html")
        self.assertEqual(blue["date"], datetime(2026, 12, 12, 3, 30, tzinfo=timezone.utc).isoformat())  # 7:30pm PST
        self.assertEqual(by_name["Saturday Mornings: Esmé Quartet"]["venue"], "Herbst Theatre")
        taylor = by_name["Paul Taylor Dance Company—Airs"]
        self.assertEqual(taylor["venue"], "Presidio Theatre")
        self.assertIn("Moraga", taylor["address"])


class JsonLdItemListTest(unittest.TestCase):
    def test_humanitix_collection_item_list(self):
        start = (datetime.now(sf_scrapers.PACIFIC) + timedelta(days=4)).replace(hour=20, minute=0, second=0, microsecond=0)
        sd = start.strftime("%Y-%m-%dT%H:%M:%S%z")  # "-0800", as Humanitix writes it
        doc = {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [
            {"@type": "ListItem", "position": 0, "item": {"@type": "Event", "name": "HowellDevine",
                                                          "url": "https://events.humanitix.com/howelldevine", "startDate": sd}},
            {"@type": "ListItem", "position": 1, "item": {"@type": "Event", "name": "Moved show", "startDate": sd,
                                                          "eventStatus": "https://schema.org/EventCancelled"}},
        ]}
        page = f'<script type="application/ld+json">{json.dumps(doc)}</script>'
        with patch.object(sf_scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(page)
            evs = sf_scrapers.scrape_jsonld_sf("https://collections.humanitix.com/the-back-room-calendar", "ua",
                                               venue="The Back Room", address="1984 Bonita Ave, Berkeley, CA 94704")
        self.assertEqual([e["name"] for e in evs], ["HowellDevine"])
        self.assertEqual(_local(evs[0]["date"]).hour, 20)
        self.assertEqual(evs[0]["url"], "https://events.humanitix.com/howelldevine")
        self.assertEqual(evs[0]["venue"], "The Back Room")


class ElfsightPacificTest(unittest.TestCase):
    def test_entry_without_zone_reads_as_pacific(self):
        day = (datetime.now(sf_scrapers.PACIFIC) + timedelta(days=2)).date()
        settings = {"events": [{"name": "Holiday at the Temple", "start": {"date": day.isoformat(), "time": "19:00"},
                                "repeatPeriod": "noRepeat"}]}
        boot = {"data": {"widgets": {"w1": {"status": 1, "data": {"settings": settings}}}}}
        with patch.object(scrapers, "_SESSION") as sess:
            sess.get.return_value = _resp(payload=boot)
            evs = sf_scrapers.SF_GENERIC_SCRAPERS["elfsight"]("https://www.thehenryj.org/upcoming-events", "ua", widget_id="w1",
                                                              venue="Henry J. Kaiser Center for the Arts")
        self.assertEqual(len(evs), 1)
        self.assertEqual((_local(evs[0]["date"]).date(), _local(evs[0]["date"]).hour), (day, 19))


class DiscoveredPlaceWrapperTest(unittest.TestCase):
    def test_address_and_title_strip(self):
        when = "2026-12-20T03:00:00+00:00"
        raw = [{"name": "Sunday Dinner (recurring)", "date": when, "address": "Tamarack"},
               {"name": "Sunday Dinner", "date": when},
               {"name": "Book Club", "date": "2026-12-21T02:30:00+00:00", "address": "Arcana, 2512 Mission Street"}]
        run = sf_scrapers._with_place(lambda url, ua: [dict(e) for e in raw], "1501 Harrison St, Oakland, CA 94612",
                                      r"(?i)\s*\(recurring\)")
        out = run("u", "ua")
        self.assertEqual([e["name"] for e in out], ["Sunday Dinner", "Book Club"])
        self.assertTrue(all(e["address"] == "1501 Harrison St, Oakland, CA 94612" for e in out))

    def test_new_entries_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "src.json")
            with open(path, "w") as f:
                json.dump({"sources": [
                    {"name": "Tamarack (own calendar)", "url": "https://calendar.google.com/x.ics", "scraper": "ical",
                     "venue_name": "Tamarack", "address": "1501 Harrison St, Oakland, CA 94612",
                     "title_strip_re": r"(?i)\s*\(recurring\)", "drop_re": "(?i)^reserved"},
                    {"name": "Henry J", "url": "https://www.thehenryj.org/upcoming-events", "scraper": "elfsight",
                     "kwargs": {"widget_id": "w1", "venue": "Henry J. Kaiser Center for the Arts"}},
                ]}, f)
            loaded = {s["name"]: s for s in sf_scrapers.load_sf_discovered_sources(path)}
        self.assertEqual(set(loaded), {"Tamarack (own calendar)", "Henry J"})
        self.assertEqual(loaded["Henry J"]["kwargs"], {"widget_id": "w1", "venue": "Henry J. Kaiser Center for the Arts"})

    def test_sources_registered(self):
        names = {v["name"] for v in sf_scrapers.SF_VENUES}
        for name in ("Mothership", "Freight & Salvage", "San Francisco Performances", "Arcana (own calendar)",
                     "Tamarack (own calendar)", "Henry J. Kaiser Center for the Arts (own calendar)",
                     "The Back Room (Berkeley) (own calendar)"):
            self.assertIn(name, names)
        self.assertIn("cal-9xlm8rlcNcsBdxW", sf_scrapers.SF_LUMA_CALENDAR_SEEDS)  # The Love Potion Library


if __name__ == "__main__":
    unittest.main()
