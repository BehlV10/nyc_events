from datetime import datetime, timedelta
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers  # noqa: E402
from template import _free_kind, _is_event_free  # noqa: E402


class TestFreeClaimAccuracy(unittest.TestCase):
    def ev(self, name, **kw):
        e = {
            "name": name,
            "venue": kw.pop("venue", "Somewhere"),
            "_source_venue": kw.pop("source", "Somewhere"),
            "url": kw.pop("url", "https://example.com/event"),
        }
        e.update(kw)
        return e

    def test_bryant_park_paid_attractions_not_free(self):
        carrousel = self.ev("Le Carrousel", venue="Bryant Park", source="DoNYC Citywide",
                            description="Carousel in Bryant Park.")
        sofar = self.ev("Sofar Sounds - Bryant Park", venue="Sofar Sounds - Secret Location",
                        source="DoNYC Citywide")
        tour = self.ev("Park Tour", venue="Bryant Park", source="DoNYC Citywide",
                       description="Tour of Bryant Park NYC.")
        self.assertIsNone(_free_kind(carrousel))
        self.assertFalse(_is_event_free(carrousel))
        self.assertIsNone(_free_kind(sofar))
        self.assertEqual(_free_kind(tour), "free")

    def test_comedy_and_jazz_club_open_mics_without_price_not_assumed_free(self):
        for e in (
            self.ev("FUNNY LINES OPEN MIC", venue="Comedy in Harlem", source="Comedy in Harlem"),
            self.ev("Ladies Stand-Up! Open Mic", venue="The PIT Loft", source="The PIT (People's Improv Theater)"),
            self.ev("New Talent Open Mic Show", venue="The Tiny Cupboard",
                    source="The Tiny Cupboard (Bushwick Rooftop Comedy)"),
            self.ev("Vocal Open Mic Hosted By Noa Chait", venue="Smalls Jazz Club", source="DoNYC Citywide"),
        ):
            self.assertIsNone(_free_kind(e), e)
            self.assertFalse(_is_event_free(e), e)

        # Explicit free price still counts as free
        explicit = self.ev("Open Mic (FREE)", venue="Q.E.D. Astoria", source="DoNYC Citywide")
        self.assertEqual(_free_kind(explicit), "free")

    def test_black_parade_album_title_not_free_parade(self):
        mcr = self.ev("The Vinyl Word presents: The Black Parade - My Chemical Romance",
                      venue="Brooklyn", source="Partiful NYC")
        real_parade = self.ev("2026 Doxie Howliday Parade", venue="Midtown", source="Partiful NYC")
        self.assertIsNone(_free_kind(mcr))
        self.assertEqual(_free_kind(real_parade), "free")

    def test_members_only_and_price_of_admission_not_free(self):
        for e in (
            self.ev("Members-Only Tour: Hill Art Foundation", venue="Poster House", price="Free"),
            self.ev("Reflections at The MoMA: A Member Exclusive Event!", venue="MoMA", price="Free"),
            self.ev("Family Program | Mix, Pour and Make", venue="Cooper Hewitt", price="Free",
                    description="Included with the price of museum admission, and youth 18 and under are always free."),
        ):
            self.assertIsNone(_free_kind(e), e)
            self.assertFalse(_is_event_free(e), e)

    def test_nightlife_b4_early_entry_is_catch(self):
        e = self.ev(
            "Hip Hop, Reggae, Afro Beats and RNB Fridays at Kimoto Rooftop",
            venue="Kimoto Rooftop",
            price="Free",
            description="Join us every Friday from 10pm-3am. Ladies free b4 1am & Gents b4 11.",
        )
        self.assertEqual(_free_kind(e), "catch")

    def test_zinc_bar_resy_tickets_not_no_cover(self):
        e = self.ev(
            "Bryan Eng Trio",
            venue="Zinc Bar",
            description="Showtimes: 10:00 PM | Tickets: RESY Bar Hours: Open from 5:00 PM to 1am no cover charge to enjoy cocktails.",
        )
        self.assertIsNone(_free_kind(e))
        self.assertFalse(_is_event_free(e))

    def test_drink_minimum_comedy_clubs_marked_catch(self):
        for venue in ("Broadway Comedy Club", "Greenwich Village Comedy Club", "The Grisly Pear"):
            e = self.ev("Thursday Free Comedy Show Tickets!", venue=venue, price="Free")
            self.assertEqual(_free_kind(e), "catch", venue)
            self.assertTrue(_is_event_free(e), venue)


class TestAdsAndNonEvents(unittest.TestCase):
    def test_open_for_hours_placeholder_events_filtered(self):
        self.assertTrue(scrapers.is_placeholder_or_closed_event("Open for Cocktails"))
        self.assertTrue(scrapers.is_placeholder_or_closed_event("Open for Bowling"))
        self.assertFalse(scrapers.is_placeholder_or_closed_event("Open Mic Night"))

    def test_service_ad_catches_happy_hour_retail_and_lovemaze(self):
        self.assertTrue(scrapers.is_service_ad(
            "Monday Overtime at Time Out Market USQ | Happy Hour All Day",
            "Time Out Market Union Square",
        ))
        self.assertTrue(scrapers.is_service_ad(
            "Photos with Santa at Total Wireless Bronx",
            "Total Wireless",
        ))
        self.assertTrue(scrapers.is_service_ad(
            "Monday Night, Meet for a Bite",
            "LoveMaze Relationship Science Lab",
            "Sign up at https://favr.town to get started.",
        ))
        self.assertTrue(scrapers.is_service_ad(
            "Meet in the Arts",
            "Metropolitan Museum",
            "https://app.favr.town/polls/s_378XeL85R4csGQ?r=@lovemaze",
        ))
        self.assertFalse(scrapers.is_service_ad(
            "Salsa Thursdays at Time Out Market",
            "Time Out Market New York",
            "Free salsa lessons and dancing.",
        ))

    def test_tribe_events_api_overrides_bogus_free_cost(self):
        base = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
        d1 = base.replace(hour=19).strftime("%Y-%m-%d %H:%M:%S")
        d2 = (base + timedelta(days=1)).replace(hour=18).strftime("%Y-%m-%d %H:%M:%S")
        d3 = (base + timedelta(days=2)).replace(hour=14).strftime("%Y-%m-%d %H:%M:%S")
        fake_payload = {
            "events": [
                {
                    "title": "Lena Moy-Borgen: Cabaret Show",
                    "start_date": d1,
                    "url": "https://shows.donttellmamanyc.com/show/lena/",
                    "cost": "Free",
                    "description": "<p>$20 Cover Charge plus a $20 Minimum (must include 2 drinks) per person</p>",
                    "venue": {"venue": "Don't Tell Mama"},
                },
                {
                    "title": "Members-Only Tour: Hill Art Foundation",
                    "start_date": d2,
                    "url": "https://posterhouse.org/event/members-only-tour/",
                    "cost": "Free",
                    "description": "<p>Poster House members are invited to a private after-hours tour.</p>",
                    "venue": {"venue": "Poster House"},
                },
                {
                    "title": "Open for Cocktails",
                    "start_date": d3,
                    "url": "https://www.zincbar.com/event/open-for-cocktails/",
                    "cost": "",
                    "description": "<p>Bar hours 2pm-2am.</p>",
                    "venue": {"venue": "Zinc Bar"},
                },
            ]
        }
        mock_resp = MagicMock()
        mock_resp.json.return_value = fake_payload
        mock_resp.raise_for_status.return_value = None
        with patch.object(scrapers._SESSION, "get", return_value=mock_resp):
            evs = scrapers.scrape_tribe_events_api(
                "https://shows.donttellmamanyc.com/wp-json/tribe/events/v1/events",
                scrapers.UA_CHROME,
            )
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["price"], "$20")
        self.assertIsNone(evs[1]["price"])

    def test_jsonld_drop_zero_price_and_desc_price_override(self):
        future_iso = (datetime.now(scrapers.EASTERN) + timedelta(days=5)).replace(
            hour=13, minute=0, second=0, microsecond=0
        ).isoformat()
        ev = {
            "@type": "Event",
            "name": "Brooklyn Heights Walking Tour",
            "startDate": future_iso,
            "url": "https://bigonion.com/brooklyn-heights-history-walking-tour/",
            "offers": {"price": "0", "priceCurrency": "USD"},
            "description": "Cost: $30 ($20 Seniors and Full-Time Students)",
        }
        entry = scrapers._jsonld_event_to_entry(ev, "https://bigonion.com/the-schedule/")
        self.assertEqual(entry["price"], "$30")

        # Even without cost in description, drop_zero_price=True drops bogus $0
        html_doc = f"""<html><head><script type="application/ld+json">
        {{"@context":"https://schema.org","@type":"Event","name":"Greenwich Village Tour",
         "startDate":"{future_iso}","offers":{{"price":"0","priceCurrency":"USD"}}}}
        </script></head><body></body></html>"""
        from bs4 import BeautifulSoup
        with patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(html_doc, "html.parser")):
            evs = scrapers.scrape_jsonld("https://bigonion.com/the-schedule/", scrapers.UA_CHROME, drop_zero_price=True)
        self.assertEqual(len(evs), 1)
        self.assertIsNone(evs[0]["price"])

    def test_html_cards_ignores_youth_free_with_admission(self):
        future_label = (datetime.now(scrapers.EASTERN) + timedelta(days=5)).strftime("%B %d, %Y")
        html_doc = f"""<html><body>
        <div class="card">
          <h3><a href="/event/mix-pour-make/">Family Program | Mix, Pour and Make</a></h3>
          <p>{future_label} 11:00 AM. Included with the price of museum admission, and youth 18 and under are always free.</p>
        </div>
        </body></html>"""
        from bs4 import BeautifulSoup
        with patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(html_doc, "html.parser")):
            evs = scrapers.scrape_html_cards(
                "https://www.cooperhewitt.org/events/",
                scrapers.UA_CHROME,
                link_re="/event/",
                venue="Cooper Hewitt",
            )
        self.assertEqual(len(evs), 1)
        self.assertIsNone(evs[0]["price"])

    def test_configs_exclude_lovemaze_and_fix_sculpture_center_url(self):
        with open(os.path.join(ROOT, "eventbrite_organizers.json")) as f:
            eb = json.load(f)
        self.assertFalse(any(s.get("id") == "11643766789" for s in eb["sources"]))
        self.assertTrue(any(s.get("id") == "11643766789" for s in eb["excluded"]))

        with open(os.path.join(ROOT, "meetup_groups.json")) as f:
            mg = json.load(f)
        slugs = {g.get("slug") for g in mg["groups"]}
        for bad in ("lovemaze", "romantic-cooking-club", "singles-by-neighborhood"):
            self.assertNotIn(bad, slugs)

        with open(os.path.join(ROOT, "free_museum_days.json")) as f:
            fmd = json.load(f)
        sc = next(m for m in fmd["museums"] if m["id"] == "sculpture-center")
        self.assertEqual(sc["url"], "https://www.sculpture-center.org/visit/93/admission-and-accessibility")


if __name__ == "__main__":
    unittest.main()
