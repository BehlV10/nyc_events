"""Descriptions, pictures and end times read from sources and from events' own pages, for the /e/ pages."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scrapers  # noqa: E402
from test_hubs import _dated, _day_at  # noqa: E402

START = datetime(2027, 1, 9, 3, 0, tzinfo=timezone.utc)


def _page(desc, image="https://img.example/a.jpg", day="2027-01-08"):
    ld = {"@type": "MusicEvent", "name": "Show", "startDate": f"{day}T22:00:00-05:00", "endDate": f"{day}T23:30:00-05:00",
          "description": desc, "image": image, "location": {"@type": "Place", "name": "Room", "address": "1 Main St, Brooklyn, NY"}}
    return f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script></head></html>'


class SourceDetailsTest(unittest.TestCase):
    def test_about_text(self):
        self.assertEqual(scrapers.about_text("<p>Doors at <b>8</b></p>\\n\\nLive band &amp; dancing all night"), "Doors at 8 Live band & dancing all night")
        self.assertIsNone(scrapers.about_text("<p>TBA</p>"))
        self.assertEqual(scrapers.about_text("A night of salsa and bachata \U0001d42b\ud835"), "A night of salsa and bachata \U0001d42b")  # text cut mid-letter
        long = scrapers.about_text("word " * 400)
        self.assertLessEqual(len(long), scrapers.ABOUT_MAX + 1)
        self.assertTrue(long.endswith("word…"))

    def test_plausible_end(self):
        self.assertTrue(scrapers.plausible_end(START, START + timedelta(hours=2)))
        for bad in (START, START - timedelta(hours=1), START + timedelta(days=3), "soon", None):
            self.assertIsNone(scrapers.plausible_end(START, bad))

    def _squarespace(self, **over):
        start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)
        item = {"title": "T Blues Band", "startDate": start.timestamp() * 1000, "endDate": (start + timedelta(minutes=115)).timestamp() * 1000,
                "excerpt": "<p>FEATURING: Jr Mack and SaRon Crenshaw</p>", "assetUrl": "https://images.example/1.png", "originalSize": "1200x800",
                "fullUrl": "/events/t-blues"}
        item.update(over)
        resp = mock.Mock(json=lambda: {"upcoming": [item]})
        with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
            return start, scrapers.scrape_squarespace_calendar("https://terra.example/events", "ua", venue="Terra Blues")[0]

    def test_squarespace_calendar_keeps_details(self):
        start, e = self._squarespace()
        self.assertEqual(e["about"], "FEATURING: Jr Mack and SaRon Crenshaw")
        self.assertEqual(e["page_image"], "https://images.example/1.png?format=1000w")
        self.assertEqual(datetime.fromisoformat(e["ends_at"]), start + timedelta(minutes=115))
        self.assertNotIn("description", e)  # kept apart: descriptions decide categories and show on cards

    def test_squarespace_default_hour_and_thumbnail_are_ignored(self):
        start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)
        _s, e = self._squarespace(startDate=start.timestamp() * 1000, endDate=(start + timedelta(hours=1)).timestamp() * 1000, originalSize="197x176")
        self.assertNotIn("ends_at", e)
        self.assertNotIn("page_image", e)


class PageDetailsTest(unittest.TestCase):
    DAY = datetime(2027, 1, 8).date()

    def test_event_page(self):
        d = scrapers.details_from_page(_page("Hard bounce from Berlin, all night long in Brooklyn."), "https://dice.fm/event/1", self.DAY)
        self.assertEqual(d["about"], "Hard bounce from Berlin, all night long in Brooklyn.")
        self.assertEqual(d["page_image"], "https://img.example/a.jpg")
        self.assertEqual(datetime.fromisoformat(d["ends_at"]), datetime(2027, 1, 9, 4, 30, tzinfo=timezone.utc))

    def test_boilerplate_and_logos_are_not_details(self):
        for text in ("Posh - Get tickets for MIRARI by MIRARI - on Thu, Dec 31, 2026", "Eventbrite - Ecstatic Dance presents a night of dancing",
                     "Tuesday, December 22, 2026 Tue 22 Dec 2026 - Tue 22 Dec 2026", "Jo Test at Some Hall on Tuesday, December 22, 2026."):
            html = f'<meta property="og:description" content="{text}"><meta property="og:image" content="https://x.example/site-logo.png">'
            self.assertEqual(scrapers.details_from_page(html, "https://x.example/e/1", self.DAY), {})

    def test_a_page_about_something_else_is_not_read(self):
        page = '<title>Visit | The Test Aquarium</title><meta name="description" content="Each ticket supports our mission to protect the ocean.">'
        get = lambda name: scrapers.details_from_page(page, "https://aquarium.example/visit", self.DAY, name)
        self.assertEqual(get("Winter Wonder"), {})
        self.assertIn("about", get("Aquarium Late Night"))

    def test_posh_page_data(self):
        html = '<script>x("\\"shortDescription\\":\\"Short.\\",\\"description\\":\\"Two hours of open bar, then dancing until four.\\"")</script>'
        self.assertEqual(scrapers.details_from_page(html, "https://posh.vip/e/nye", self.DAY)["about"], "Two hours of open bar, then dancing until four.")

    def _run(self, events, pages, **kw):
        with tempfile.TemporaryDirectory() as d:
            asked = []
            scrapers._fill_event_details([{"venue": "Feed", "url": "https://x.example/list", "events": events}], path=os.path.join(d, "c.json"),
                                         fetch=lambda u: asked.append(u) or pages[u], **kw)
        return asked

    def _event(self, name, n, **kw):
        return dict({"name": name, "date": _day_at(2, 20).isoformat(), "url": f"https://x.example/e/{n}"}, **kw)

    def test_fills_only_what_is_missing(self):
        have = self._event("Has it", 1, description="Ours stays.", image="https://i.example/1.jpg")
        want = self._event("Wants it", 2)
        listing = self._event("Calendar link", 3, url="https://x.example/list")
        asked = self._run([have, want, listing], {"https://x.example/e/2": _page("A long night of new songs and old friends.")})
        self.assertEqual(asked, ["https://x.example/e/2"])
        self.assertEqual(want["about"], "A long night of new songs and old friends.")
        self.assertNotIn("about", have)

    def test_a_sites_own_blurb_is_left_out(self):
        evs = [self._event(f"Show {i}", i) for i in range(3)]
        self._run(evs, {e["url"]: _page("The best comedy club in the whole city, open nightly.", f"https://i.example/{e['name'][-1]}.jpg") for e in evs})
        self.assertTrue(all("about" not in e for e in evs))
        self.assertTrue(all(e["page_image"] for e in evs))

    def test_budget_and_far_off_events(self):
        far = self._event("Far", 9, date=_day_at(60, 20).isoformat(), about="Too early to keep this text in the file.")
        evs = [self._event(f"Show {i}", i) for i in range(4)] + [far]
        asked = self._run(evs, {f"https://x.example/e/{i}": _page(f"Its own story number {i}, told in full.") for i in range(4)}, limit=2)
        self.assertEqual(len(asked), 2)
        self.assertNotIn("about", far)


class MergeKeepsDetailsTest(unittest.TestCase):
    def test_address_and_text_survive_a_merge(self):
        t = _day_at(1, 22)
        dated = _dated({
            "DoNYC Citywide": [("T Blues Band | Mack", t, {"venue": "Terra Blues", "category": "music", "url": "https://donyc.com/events/t"})],
            "Terra Blues (own calendar)": [("T Blues Band | Mack", t, {
                "venue": "Terra Blues", "category": "music", "url": "https://www.terrablues.com/events/t", "address": "149 Bleecker St, New York, NY 10012",
                "about": "Rotating band leaders, nightly.", "ends_at": (t + timedelta(hours=2)).isoformat()})],
        })
        events = [e for _d, evs in dated for e in evs]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["address"], "149 Bleecker St, New York, NY 10012")
        self.assertEqual(events[0]["about"], "Rotating band leaders, nightly.")
        self.assertTrue(events[0]["ends_at"])

    def test_an_address_in_another_borough_is_not_taken(self):
        t = _day_at(1, 19)
        dated = _dated({
            "DoNYC Citywide": [("Focal Point Trivia Night", t, {"venue": "Focal Point Beer (Long Island City)", "category": "gaming",
                                                                 "url": "https://donyc.com/events/f"})],
            "Focal Feed": [("Focal Point Trivia Night", t, {"venue": "Focal Point Beer", "category": "gaming", "url": "https://focal.example/events/f",
                                                             "address": "12 Smith St, Brooklyn, NY 11201"})],
        })
        events = [e for _d, evs in dated for e in evs]
        self.assertFalse(any("Long Island City" in e["venue"] and "Brooklyn" in (e.get("address") or "") for e in events))


if __name__ == "__main__":
    unittest.main()
