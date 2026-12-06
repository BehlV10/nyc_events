"""Carnegie Hall links its own pages (the Ticketmaster pages it is listed under are dead), and
JamBase venue pages as a low-tier source that links the real ticket seller."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _sitemap(*locs):
    body = "".join(f"<url><loc>{u}</loc><lastmod>2026-11-01</lastmod></url>" for u in locs)
    return f'<?xml version="1.0" encoding="utf-8"?><urlset>{body}</urlset>'


class CarnegieSitemapTest(unittest.TestCase):
    def setUp(self):
        d = datetime.now(S.EASTERN).date() + timedelta(days=3)
        self.ymd = f"{d.year}/{d.month:02d}/{d.day:02d}"
        self.day = d

    def _run(self, locs, tm):
        with patch.object(S, "fetch_text", return_value=(200, _sitemap(*locs))), \
                patch.object(S, "scrape_carnegie_hall_tm", return_value=tm):
            return S.scrape_carnegie_hall("https://www.carnegiehall.org/calendar", "ua")

    def test_links_carnegie_page_and_keeps_ticketmaster_title_and_hall(self):
        page = f"https://www.carnegiehall.org/Calendar/{self.ymd}/Leslie-Odom-Jr-0800PM"
        start = datetime(self.day.year, self.day.month, self.day.day, 20, 0, tzinfo=S.EASTERN)
        tm = [{"name": "Leslie Odom Jr.", "date": start.astimezone(S.timezone.utc).isoformat().replace("+00:00", "Z"),
               "url": "https://www.ticketmaster.com/event/Z7r9jZ1A70Ma7", "price": "$60 - $150",
               "venue": "Stern Auditorium / Perelman Stage at Carnegie Hall", "category": "music"}]
        ev = self._run([page, page + "/Text-Notifications"], tm)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["url"], page)
        self.assertEqual(ev[0]["name"], "Leslie Odom Jr.")
        self.assertEqual(ev[0]["venue"], "Stern Auditorium / Perelman Stage at Carnegie Hall")
        self.assertEqual(ev[0]["price"], "$60 - $150")
        self.assertEqual(datetime.fromisoformat(ev[0]["date"]).astimezone(S.EASTERN).hour, 20)

    def test_page_only_show_gets_title_from_slug_and_tm_only_show_links_calendar(self):
        page = f"https://www.carnegiehall.org/Calendar/{self.ymd}/Bravitalia---I-Talenti-Musicali-Italiani-0230PM"
        tm = [{"name": "A Night of Inspiration", "date": "2099-01-01T01:00:00Z",
               "url": "https://www.ticketmaster.com/event/Z7r9jZ1AA7app", "venue": "Carnegie Hall", "category": "music"}]
        ev = {e["name"]: e for e in self._run([page], tm)}
        self.assertIn("Bravitalia – I Talenti Musicali Italiani", ev)
        self.assertEqual(datetime.fromisoformat(ev["Bravitalia – I Talenti Musicali Italiani"]["date"]).astimezone(S.EASTERN).hour, 14)
        self.assertEqual(ev["A Night of Inspiration"]["url"], S.CARNEGIE_CALENDAR_URL)

    def test_skips_past_pages_and_competition_rentals(self):
        past = datetime.now(S.EASTERN).date() - timedelta(days=2)
        locs = [f"https://www.carnegiehall.org/Calendar/{past.year}/{past.month:02d}/{past.day:02d}/Old-Show-0800PM",
                f"https://www.carnegiehall.org/Calendar/{self.ymd}/American-Protege-Winners-Recital-0100PM",
                f"https://www.carnegiehall.org/Calendar/{self.ymd}/Golden-Classical-Music-Awards-Ceremony-0700PM",
                f"https://www.carnegiehall.org/Calendar/{self.ymd}/Vienna-Boys-Choir-0200PM"]
        self.assertEqual([e["name"] for e in self._run(locs, [])], ["Vienna Boys Choir"])


class CarnegieDirectLinkTest(unittest.TestCase):
    def test_ticketmaster_link_swaps_to_carnegie_page_and_is_dropped(self):
        e = {"name": "Leslie Odom Jr.", "venue": "Stern Auditorium / Perelman Stage at Carnegie Hall",
             "url": "https://www.ticketmaster.com/event/Z7r9jZ1A70Ma7", "_source_venue": "Ticketmaster NYC",
             "_alt_sources": [{"venue": "SeatGeek", "url": "https://seatgeek.com/x"},
                              {"venue": "Carnegie Hall", "url": "https://www.carnegiehall.org/Calendar/2026/12/07/Leslie-Odom-Jr-0800PM"}]}
        self.assertTrue(T._carnegie_direct_link(e))
        self.assertEqual(e["url"], "https://www.carnegiehall.org/Calendar/2026/12/07/Leslie-Odom-Jr-0800PM")
        self.assertEqual([a["url"] for a in e["_alt_sources"]], ["https://seatgeek.com/x"])

    def test_resale_only_card_links_calendar_and_keeps_resale_as_alt(self):
        e = {"name": "Daniil Trifonov", "venue": "Carnegie Hall (New York, NY)", "url": "https://seatgeek.com/trifonov",
             "_source_venue": "SeatGeek NYC"}
        self.assertTrue(T._carnegie_direct_link(e))
        self.assertEqual(e["url"], T.CARNEGIE_CALENDAR_URL)
        self.assertEqual(e["_alt_sources"][0]["url"], "https://seatgeek.com/trifonov")

    def test_leaves_other_venues_and_carnegie_links_alone(self):
        other = {"name": "X", "venue": "Radio City Music Hall", "url": "https://www.ticketmaster.com/event/1"}
        own = {"name": "Y", "venue": "Zankel Hall", "url": "https://www.carnegiehall.org/Calendar/2026/12/09/Y-0730PM"}
        self.assertFalse(T._carnegie_direct_link(other))
        self.assertFalse(T._carnegie_direct_link(own))
        self.assertEqual(own["url"], "https://www.carnegiehall.org/Calendar/2026/12/09/Y-0730PM")

    def test_carnegie_card_drops_dead_ticketmaster_alt(self):
        e = {"name": "Leslie Odom Jr.", "venue": "Carnegie Hall",
             "url": "https://www.carnegiehall.org/Calendar/2026/12/07/Leslie-Odom-Jr-0800PM",
             "_alt_sources": [{"url": "https://seatgeek.com/x"}, {"url": "https://www.ticketmaster.com/event/Z7r9jZ1A70Ma7"}]}
        self.assertTrue(T._carnegie_direct_link(e))
        self.assertEqual([a["url"] for a in e["_alt_sources"]], ["https://seatgeek.com/x"])


def _jambase_page(*events):
    ld = [{"@context": "https://schema.org", "@type": "MusicVenue", "name": "Market Hotel"}]
    ld += list(events)
    return "".join(f'<script type="application/ld+json">{json.dumps(x)}</script>' for x in ld)


def _jb_event(name, start, offer_url, region="NY"):
    return {"@type": "MusicEvent", "name": name, "startDate": start,
            "url": "https://www.jambase.com/show/x-market-hotel-20991216",
            "location": {"@type": "MusicVenue", "name": "Market Hotel",
                         "address": {"streetAddress": "1140 Myrtle Ave", "addressLocality": "Brooklyn", "addressRegion": region}},
            "offers": [{"@type": "Offer", "url": offer_url, "category": "primary"}]}


class JamBaseTest(unittest.TestCase):
    def test_links_ticket_seller_strips_title_tail_and_affiliate_tags(self):
        page = _jambase_page(
            _jb_event("Model/Actriz - Brooklyn - Market Hotel - Dec 16, 2099", "2099-12-16T19:00:00",
                      "https://ticketmaster.evyy.net/c/1/2/3?u=https%3A%2F%2Fwww.ticketweb.com%2Fevent%2Fmodel-actriz%3Futm_source%3Djambase"),
            _jb_event("Homepage Show - Brooklyn - Market Hotel - Dec 17, 2099", "2099-12-17T19:00:00",
                      "https://www.markethotel.org/?utm_source=jambase"),
            _jb_event("Elsewhere Show - Chicago - Market Hotel - Dec 18, 2099", "2099-12-18T19:00:00",
                      "https://example.com/e/1", region="IL"),
        )
        with patch.object(S, "fetch_text", return_value=(200, page)):
            ev = S.scrape_jambase_venues("", "ua", venues=("market-hotel",), pause=0)
        by = {e["name"]: e for e in ev}
        self.assertEqual(set(by), {"Model/Actriz", "Homepage Show"})
        self.assertEqual(by["Model/Actriz"]["url"], "https://www.ticketweb.com/event/model-actriz")
        # A bare venue homepage is not the show's page: JamBase's show page stands in (a guide link)
        self.assertTrue(by["Homepage Show"]["url"].startswith("https://www.jambase.com/show/"))
        self.assertEqual(S._unwrap_ticket_link("https://www.axs.com/events/1/x?cid=usaffjambase&s=2"),
                         "https://www.axs.com/events/1/x?s=2")

    def test_jambase_is_an_aggregator_and_never_takes_over_a_merged_card(self):
        self.assertTrue(T._is_aggregator_source("JamBase NYC"))
        when = "2099-12-16T00:00:00+00:00"
        evs = [
            {"name": "Model/Actriz", "date": when, "venue": "Market Hotel", "url": "https://www.ticketweb.com/event/model-actriz",
             "_source_venue": "JamBase NYC", "category": "music"},
            {"name": "Model/Actriz", "date": when, "venue": "Market Hotel", "url": "https://www.ticketmaster.com/event/abc",
             "_source_venue": "Ticketmaster NYC", "category": "music"},
        ]
        out = T._merge_duplicates(evs)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["url"], "https://www.ticketmaster.com/event/abc")


if __name__ == "__main__":
    unittest.main()
