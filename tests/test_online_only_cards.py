"""A calendar's own "Online" tag keeps a Zoom event off the site (Noguchi's Drawing from a Distance, 2026-12-21)."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

URL = "https://www.noguchi.org/museum/calendar/"
DAY = datetime.now(scrapers.EASTERN) + timedelta(days=5)


def _card(slug, title, *tags):
    eyebrow = "<span>, </span>".join(f'<a class="eyebrow" href="{URL}browse/{t.lower()}/">{t}</a>' for t in tags)
    return (f'<div class="grid-events"><div class="image"><a href="{URL}event/{slug}/"><img></a></div>'
            f'<div class="info"><div>{eyebrow}</div><h3><a href="{URL}event/{slug}/">{title}</a></h3>'
            f"<div>7:30 pm–9 pm</div></div></div>")


def _day(*cards):
    return f"<main><div><div>{DAY:%A, %B} {DAY.day}, {DAY.year}</div>{''.join(cards)}</div></main>"


def _scrape(page, **kwargs):
    with mock.patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(page, "html.parser")):
        return scrapers.scrape_html_cards(URL, "ua", link_re="/calendar/event/", venue="Noguchi Museum", **kwargs)


class OnlineOnlyCardTests(unittest.TestCase):
    def test_online_card_is_dropped(self):
        self.assertEqual(_scrape(_day(_card("a", "Drawing from a Distance", "Online", "Workshop", "Free"))), [])

    def test_in_person_and_hybrid_cards_stay(self):
        for tags in (("Families", "Free"), ("Online", "In-Person"), ("Hybrid", "Online")):
            events = _scrape(_day(_card("a", "Gallery Kit", *tags)))
            self.assertEqual([e["name"] for e in events], ["Gallery Kit"], tags)

    def test_a_neighbours_tag_does_not_count(self):
        page = _day(_card("a", "Gallery Kit", "Families"), _card("b", "Drawing from a Distance", "Online"))
        self.assertIn("Gallery Kit", [e["name"] for e in _scrape(page)])

    def test_guides_copy_is_dropped_too(self):
        source = next(v for v in scrapers.VENUES if v["name"] == "Noguchi Museum (own calendar)")
        self.assertTrue(source["kwargs"].get("note_cancelled"))
        own = _scrape(_day(_card("a", "Drawing from a Distance", "Online")), note_cancelled=True)
        copy = {"name": "Drawing from a Distance", "venue": "Noguchi Museum", "url": "https://donyc.com/x",
                "date": DAY.replace(hour=19, minute=30).isoformat()}
        results = [{"venue": "Noguchi Museum (own calendar)", "events": own}, {"venue": "DoNYC Citywide", "events": [copy]}]
        scrapers.drop_cancelled_events(results)
        self.assertEqual([e for r in results for e in r["events"]], [])

    def test_known_zoom_program_goes_from_any_source(self):
        # The museum's site sometimes refuses us, so a guide's copy can arrive without the "Online" tag.
        copy = {"name": "Drawing from a Distance", "venue": "Noguchi Museum", "url": "https://donyc.com/x", "date": DAY.isoformat()}
        self.assertEqual(scrapers._clean_scraped_events([copy]), [])


if __name__ == "__main__":
    unittest.main()
