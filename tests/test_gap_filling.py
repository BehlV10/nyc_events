"""Thotyssey fills gaps: its nights stay only where no other source lists them. Also the Wix sitemap reader."""
import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402
import template  # noqa: E402


def ev(name, venue, when, source="Own calendar", **more):
    at = datetime.fromisoformat(when).replace(tzinfo=scrapers.EASTERN)
    return dict({"name": name, "venue": venue, "date": at.isoformat(), "_time": at, "_source_venue": source, "url": "https://x.test/" + name}, **more)


def kept(theirs, *ours):
    e = ev(*theirs, source="Thotyssey nightlife calendar")
    buckets = {}
    for x in (e, *ours):
        buckets.setdefault(x["_time"].date(), []).append(x)
    template._drop_filled_gaps(buckets)
    assert all(o in buckets[o["_time"].date()] for o in ours)
    return e in buckets[e["_time"].date()]


class GapFilling(unittest.TestCase):
    def test_a_night_nobody_else_lists_stays(self):
        self.assertTrue(kept(("Kick Baq at The Ritz", "The Ritz", "2026-12-24T22:00")))
        self.assertTrue(kept(("Garage at Oberon", "Oberon", "2026-12-27T22:00"), ev("EXTRA DIRTY Sunday Cabaret", "Oberon", "2026-12-27T21:00")))

    def test_the_same_night_goes_even_across_midnight(self):
        self.assertFalse(kept(("Commando at Hush", "HUSH HK", "2026-12-23T21:00"), ev("Commando @ Hush", "HUSH HK", "2026-12-24T00:00")))
        self.assertFalse(kept(("Friday at Rawhide", "Club Rawhide", "2027-01-01T22:00"), ev("Club Rawhide FRIDAY NIGHT 01.01.27", "Club Rawhide", "2027-01-01T21:00")))

    def test_a_different_kind_of_night_stays(self):
        self.assertTrue(kept(("Karaoke at Good Judy", "Good Judy", "2026-12-29T21:00"), ev("Trivia Night at Good Judy", "Good Judy", "2026-12-29T20:00")))
        self.assertTrue(kept(("Red Room at Hush", "HUSH HK", "2026-12-29T23:00"), ev("Karaoke", "HUSH HK", "2026-12-29T22:30")))

    def test_new_years_eve_is_not_the_usual_thursday(self):
        self.assertTrue(kept(("New Years Eve at Albatross", "Albatross", "2026-12-31T21:00"), ev("Drag Bingo", "Albatross", "2026-12-31T20:30")))
        self.assertTrue(kept(("Pop Rave NYE at Boxers HK", "Boxers HK", "2026-12-31T22:00"), ev("The Yard", "Boxers HK", "2026-12-31T22:00")))
        self.assertFalse(kept(("New Years Eve at Rockbar", "Rockbar NYC", "2026-12-31T22:00"), ev("NEW YEAR'S EVE!", "Rockbar", "2026-12-31T21:00")))

    def test_only_the_same_place_counts(self):
        same = template._gap_same_place
        self.assertTrue(same({"venue": "Lips"}, {"venue": "Lips Drag Queen ShowPalace"}))
        for a, b in (("Good Judy", "Good Room"), ("Metropolitan", "Metropolitan Museum of Art"), ("Boxers HK", "Boxers NYC"), ("Suite", "Suite Garden")):
            self.assertFalse(same({"venue": a}, {"venue": b}), (a, b))


class WixSitemap(unittest.TestCase):
    MAP = """<urlset><url><loc>https://m.test/events/tea-2026-12-27-17-00</loc><lastmod>2026-03-07</lastmod></url>
      <url><loc>https://m.test/events/tea-2027-03-27-17-00</loc><lastmod>2026-03-07</lastmod></url>
      <url><loc>https://m.test/events/listed-2026-12-26-17-00</loc><lastmod>2026-03-07</lastmod></url>
      <url><loc>https://m.test/events/new-years-eve</loc><lastmod>2026-12-03</lastmod></url>
      <url><loc>https://m.test/events/old-special</loc><lastmod>2021-12-03</lastmod></url></urlset>"""

    def test_specials_and_the_next_three_weeks(self):
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, self.MAP)):
            got = scrapers._wix_unlisted_pages("https://m.test", {"https://m.test/events/listed-2026-12-26-17-00"}, "ua", today=date(2026, 12, 22))
        self.assertEqual(got, ["https://m.test/events/new-years-eve", "https://m.test/events/tea-2026-12-27-17-00"])

    def test_one_event_page(self):
        page = '<script type="application/ld+json">{"@type":"Event","name":"NYE","startDate":"2026-12-31T21:00:00-05:00","eventStatus":"https://schema.org/%s"}</script>'
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, page % "EventScheduled")):
            self.assertEqual(scrapers._wix_event_page("u", "ua", "The Monster")["date"][:16], "2027-01-01T02:00")
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, page % "EventCancelled")):
            self.assertIsNone(scrapers._wix_event_page("u", "ua"))


if __name__ == "__main__":
    unittest.main()
