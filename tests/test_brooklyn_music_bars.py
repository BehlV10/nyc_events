"""Tests for Brooklyn/Queens/Manhattan direct venue scrapers & geo."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import venues_geo  # noqa: E402


class YoungEthelsScraperTest(unittest.TestCase):
    def test_parses_events_times_categories_and_skips_tba(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=2)
        d2 = d1 + timedelta(days=1)
        html = f"""
        <ul class="list-none space-y-8 text-xl">
          <li class="grid">
            <time datetime="{d1.isoformat()}T12:00:00.000Z">FRI</time>
            <ul>
              <li>
                <time datetime="{d1.isoformat()}T12:00:00.000Z">1-4pm</time>
                <div><span class="block">BYRH (Music)</span></div>
              </li>
              <li>
                <time datetime="{d1.isoformat()}T12:00:00.000ZT19:30">7:30pm</time>
                <div><span class="block">POP CULTURE TRIVIA (Trivia)</span></div>
              </li>
              <li>
                <time datetime="{d1.isoformat()}T12:00:00.000Z">5pm</time>
                <div><span class="block">TBA (Music)</span></div>
              </li>
            </ul>
          </li>
          <li class="grid">
            <time datetime="{d2.isoformat()}T12:00:00.000Z">SAT</time>
            <ul>
              <li>
                <time datetime="{d2.isoformat()}T12:00:00.000Z">Free shows at 7,8,9, and 10pm with a jam to follow</time>
                <div><span class="block">YOUNG ETHEL'S BAR-PROV EXPERIMENT (Improv Comedy)</span></div>
              </li>
              <li>
                <time datetime="{d2.isoformat()}T12:00:00.000Z">9pm 'til midnight</time>
                <div><span class="block">ANALOG MONSTERS (Music)</span></div>
              </li>
            </ul>
          </li>
        </ul>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_young_ethels("https://youngethels.com/events", scrapers.UA_CHROME)

        self.assertEqual(len(evs), 4)
        by_name = {e["name"]: e for e in evs}
        self.assertNotIn("TBA", by_name)

        self.assertEqual(by_name["BYRH"]["category"], "music")
        dt_byrh = datetime.fromisoformat(by_name["BYRH"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_byrh.hour, dt_byrh.minute), (13, 0))

        self.assertEqual(by_name["POP CULTURE TRIVIA"]["category"], "gaming")
        dt_triv = datetime.fromisoformat(by_name["POP CULTURE TRIVIA"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_triv.hour, dt_triv.minute), (19, 30))

        barprov = by_name["YOUNG ETHEL'S BAR-PROV EXPERIMENT"]
        self.assertEqual(barprov["category"], "comedy")
        self.assertEqual(barprov["price"], "Free")
        dt_bp = datetime.fromisoformat(barprov["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_bp.hour, dt_bp.minute), (19, 0))

        self.assertEqual(by_name["ANALOG MONSTERS"]["category"], "music")
        self.assertIsNone(by_name["ANALOG MONSTERS"]["price"])
        dt_am = datetime.fromisoformat(by_name["ANALOG MONSTERS"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt_am.hour, dt_am.minute), (21, 0))


class RegistrationAndGeoTest(unittest.TestCase):
    def test_venues_geocoded(self):
        dice_venues = dict(scrapers.DICE_VENUE_PAGES)
        self.assertIn("Gold Sounds", dice_venues)

        for venue, hood in (
            ("Bar Freda", "Ridgewood"),
            ("Young Ethel's", "Park Slope"),
            ("Freddy's Bar & Backroom", "Park Slope"),
            ("Gold Sounds", "Bushwick"),
            ("The Wolfhound", "Astoria"),
            ("H0L0", "Ridgewood"),
            ("Flux Factory", "Long Island City"),
            ("Flux IV", "Long Island City"),
            ("Queens Museum", "Flushing Meadows"),
            ("The Ditty", "Astoria"),
            ("Jalopy Theatre", "Red Hook"),
            ("Crown Hill Theater", "Crown Heights"),
            ("Threes Brewing (Gowanus)", "Gowanus"),
            ("Threes Brewing (Greenpoint)", "Greenpoint"),
            ("Syndicated Bar Theater Kitchen", "Bushwick"),
            ("Liz's Book Bar", "Carroll Gardens"),
            ("P&T Knitwear", "Lower East Side"),
            ("The Astoria Bookshop", "Astoria"),
            ("Books Are Magic", "Cobble Hill"),
            ("Community Bookstore", "Park Slope"),
            ("Hive Mind Books", "Ridgewood"),
            ("Book Club Bar", "East Village"),
            ("The Mysterious Bookshop", "TriBeCa"),
            ("Anyone Comics", "Crown Heights"),
            ("Kew & Willow Books", "Kew Gardens"),
            ("Studio Museum in Harlem", "Harlem"),
            ("Italian Cultural Institute of New York", "Upper East Side"),
            ("Hester Street Fair", "Lower East Side"),
        ):
            geo = venues_geo.resolve_event_geo({"venue": venue, "name": "Live Music"}) or {}
            self.assertIn(hood, str(geo), venue)

    def test_new_direct_sources_registered_once(self):
        names = [v["name"] for v in scrapers.VENUES]
        by_name = {v["name"]: v for v in scrapers.VENUES}
        expect = {
            "Young Ethel's (own calendar)": scrapers.scrape_young_ethels,
            "The Wolfhound (own calendar)": scrapers.scrape_squarespace_calendar,
            "Flux Factory (own calendar)": scrapers.scrape_tribe_events_api,
            "Queens Museum (own calendar)": scrapers.scrape_queens_museum,
            "The Ditty (own calendar)": scrapers.scrape_spothopper_events,
            "Jalopy Theatre (own calendar)": scrapers.scrape_viewcy,
            "Crown Hill Theater (own calendar)": scrapers.scrape_tv_eye,
            "Threes Brewing (own calendar)": scrapers.scrape_threes_brewing,
            "Liz's Book Bar (own calendar)": scrapers.scrape_bookmanager_events,
            "P&T Knitwear (own calendar)": scrapers.scrape_bookmanager_events,
            "Astoria Bookshop (own calendar)": scrapers.scrape_bookmanager_events,
            "Books Are Magic (own calendar)": scrapers.scrape_bookmanager_events,
            "Community Bookstore (own calendar)": scrapers.scrape_bookmanager_events,
            "Hive Mind Books (own calendar)": scrapers.scrape_bookmanager_events,
            "Book Club Bar (own calendar)": scrapers.scrape_bookmanager_events,
            "The Mysterious Bookshop (own calendar)": scrapers.scrape_bookmanager_events,
            "Kew & Willow Books (Humanitix)": scrapers.scrape_humanitix_host,
            "Italian Cultural Institute of New York (own calendar)": scrapers.scrape_italian_cultural_institute,
            "Hester Street Fair (own calendar)": scrapers.scrape_hester_street_fair,
            "Royal Palms Shuffleboard Club (own calendar)": scrapers.scrape_squarespace_calendar,
            "Bar Freda (own calendar)": scrapers.scrape_venuepilot,
            "Hex & Company West Side (own calendar)": scrapers.scrape_ical,
            "Hex & Company East Side (own calendar)": scrapers.scrape_ical,
            "Hex & Company Union Square (own calendar)": scrapers.scrape_ical,
            "Gamestoria (own calendar)": scrapers.scrape_ical,
            "Twenty Sided Store (own calendar)": scrapers.scrape_ical,
        }
        for name, fn in expect.items():
            self.assertEqual(names.count(name), 1, name)
            self.assertIs(by_name[name]["scraper"], fn, name)


class QueensMuseumAndCulturalTest(unittest.TestCase):
    def test_queens_museum_parses_event_links(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=4)
        ds = d1.strftime("%m.%d.%y")
        html = f"""
        <div class="post-item">
          <a class="item-content" href="https://queensmuseum.org/event/open-studios/">
            ArtAccess: Open Studios {ds}, 11:30 am – 4:00 pm
          </a>
        </div>
        <div class="post-item">
          <a class="item-content" href="https://queensmuseum.org/event/holiday-market/">
            Queens Museum Holiday Market {ds}
          </a>
        </div>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_queens_museum("https://queensmuseum.org/calendar/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 2)
        by_name = {e["name"]: e for e in evs}
        self.assertEqual(by_name["ArtAccess: Open Studios"]["category"], "art")
        dt = datetime.fromisoformat(by_name["ArtAccess: Open Studios"]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((dt.hour, dt.minute), (11, 30))
        self.assertEqual(by_name["Queens Museum Holiday Market"]["category"], "community")


class TrendyBarsAndBookmanagerTest(unittest.TestCase):
    def test_threes_brewing_splits_locations_and_skips_huntington(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=2)
        html = f"""
        <section class="day">
          <h3>{d1.strftime('%A, %B')} {d1.day}</h3>
          <a class="ev" href="/events/trivia">
            <span class="evname">Trivia in the Main Bar</span>
            <span class="evtime">7:30pm to 10pm · Gowanus</span>
          </a>
          <a class="ev" href="/events/gp-jazz">
            <span class="evname">Live Jazz</span>
            <span class="evtime">8pm to 11pm · Greenpoint</span>
          </a>
          <a class="ev" href="/events/li-only">
            <span class="evname">Huntington Quiz</span>
            <span class="evtime">7pm · Huntington</span>
          </a>
        </section>
        """
        with mock.patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_threes_brewing("https://events.threesbrewing.com/events", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 2)
        by_name = {e["name"]: e for e in evs}
        self.assertEqual(by_name["Trivia in the Main Bar"]["venue"], "Threes Brewing (Gowanus)")
        self.assertEqual(by_name["Trivia in the Main Bar"]["category"], "gaming")
        self.assertEqual(by_name["Live Jazz"]["venue"], "Threes Brewing (Greenpoint)")
        self.assertEqual(by_name["Live Jazz"]["category"], "music")

    def test_bookmanager_v2_parses_events(self):
        d1 = datetime.now(scrapers.EASTERN).date() + timedelta(days=3)
        sess_resp = mock.Mock(json=mock.Mock(return_value={"session_id": "abc"}))
        v2_resp = mock.Mock(json=mock.Mock(return_value={"rows": [{
            "id": 999,
            "title": "Skip the Small Talk Millennial Speed-Dating",
            "date": d1.strftime("%Y%m%d"),
            "start_time": "18:30:00",
        }]}))
        with mock.patch.object(scrapers._SESSION, "post", side_effect=[sess_resp, v2_resp]):
            evs = scrapers.scrape_bookmanager_events(
                "https://www.lizsbookbar.com/events",
                scrapers.UA_CHROME,
                san="9936106",
                store_id=1246130,
                venue="Liz's Book Bar",
                address="315 Smith St, Brooklyn, NY 11231",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["venue"], "Liz's Book Bar")
        self.assertEqual(evs[0]["category"], "community")
        self.assertEqual(evs[0]["url"], "https://www.lizsbookbar.com/events/999")

    def _bookmanager_v1(self, weeks):
        """P&T Knitwear's saved getList answer, moved by whole weeks (weeks=0 starts next week)."""
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bookmanager_getlist_v1.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        week = 7 * 86400
        now = int(datetime.now(scrapers.EASTERN).timestamp())
        shift = ((now - data["rows"][0]["from"]) // week + 2 + weeks) * week
        for r in data["rows"]:
            r["from"] += shift
            r["to"] += shift
        posts = [mock.Mock(json=mock.Mock(return_value=x)) for x in ({"session_id": "abc"}, {"rows": []}, data)]
        with mock.patch.object(scrapers._SESSION, "post", side_effect=posts):
            return scrapers.scrape_bookmanager_events(
                "https://ptknitwear.com/events", scrapers.UA_CHROME, san="7802919", store_id=786343,
                venue="P&T Knitwear", address="180 Orchard St, New York, NY 10002")

    def test_bookmanager_v1_times_are_the_stores_clock(self):
        """The older list's timestamps hold the store's clock time at UTC-7; they were read as real UTC, two hours
        late in winter (three in summer)."""
        for weeks in (0, 13, 26, 39):  # winter and summer time
            evs = self._bookmanager_v1(weeks)
            self.assertEqual([datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN).strftime("%a %H:%M:%S") for e in evs],
                             ["Sun 12:00:00", "Wed 18:30:00", "Tue 18:30:00", "Wed 19:00:00"], weeks)


if __name__ == "__main__":
    unittest.main()
