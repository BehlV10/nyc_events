"""Second pass over Dec 4-13 2026 listings: attractions, Santa visits, cruises, ads, online,
paid classes, gallery runs and tour-operator trips."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _iso(days=1, hour=20):
    when = (datetime.now(S.EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return when.astimezone(timezone.utc).isoformat()


def _run(name, src="DoNYC Citywide", cat="community", venue="Somewhere", days=1, **extra):
    feed = {"venue": src, "url": "https://example.com/feed", "events": [
        {"name": name, "venue": venue, "date": _iso(days), "category": cat, "url": "https://example.com/e/1", **extra}]}
    buckets, _tba, ongoing = T.group_by_date([feed])
    return [e for _d, evs in buckets for e in evs], ongoing


class Reclassified(unittest.TestCase):
    def test_categories(self):
        for name, cat, want in (
            ("Glimpse of Greatness", "sports", "experiences"),
            ("Le Carrousel", "community", "experiences"),
            ("Foxtail’s Holiday Hideaway", "community", "experiences"),
            ("Photos with Santa at Queens Center", "community", "family"),
            ("Applebee's Breakfast with Santa - Staten Island Mall", "community", "family"),
            ("AIANY Architecture Boat Tour", "community", "cruises"),
            ("Holiday Jazz Cruise", "music", "cruises"),
            ('Cocoa & Carols "Sing-Along" Holiday Cruise', "music", "cruises"),
            ("Boozy Ice Cream Cocktail Class in Astoria", "food", "services"),
            ("RUNWAY WALKING CLASS", "community", "services"),
            ("Model Comp Card Creation", "community", "services"),
            ("In-Person Class: Handmade Dumplings (NYC)", "food", "services"),
            ("Info Session #1: Graduate Study Abroad in Summer 2027", "community", "services"),
            ("Holiday Market", "music", "markets"),
        ):
            cards, _ = _run(name, cat=cat)
            self.assertEqual([c["category"] for c in cards], [want], name)

    def test_left_alone(self):
        for name, cat in (
            ("Santa Land 7Th Annual Community Parade", "community"),
            ("NYC SANTA CRAWL 2026 ONLY $15", "clubbing"),
            ("Corona Holiday Hideaway", "community"),
            ("Wreathmaking Workshop", "outdoors"),
            ("Lloyd Night: WET & Cruise Control", "comedy"),
        ):
            cards, _ = _run(name, cat=cat)
            self.assertEqual([c["category"] for c in cards], [cat], name)


class Dropped(unittest.TestCase):
    def test_ads_online_and_operator_trips(self):
        for name, src in (
            ("PRIVATE CHARTER on Yacht MANHATTAN", "DoNYC Citywide"),
            ("NYC Private Boat & Yacht Rentals | Parties & Events Up to 400 Guests", "Ismada Productions"),
            ("Open Call to Artists: BHS 26th Annual Winter Art Show", "NYC Parks Public Events"),
            ("New York Holiday Craft Fair- Vendor Application Open", "AllEvents: Queens (all)"),
            ("Meet for A Happy Hour", "LoveMaze Relationship Science Lab"),
            ("Livestream: Christmas Time In The City Livestream Pass Only", "The Town Hall"),
            ("E-Bike Advocacy Training Webinar", "Transportation Alternatives"),
            ("Philadelphia Christmas Village & Holiday Market Bus Trip from NYC", "AllEvents NYC (by topic)"),
            ("Pennsylvania Christmas Day Trip from Brooklyn — Strasburg Rail Road", "Brooklyn Paper Community Calendar"),
        ):
            cards, ongoing = _run(name, src=src)
            self.assertEqual(cards + ongoing, [], name)

    def test_group_trips_and_hybrid_stay(self):
        self.assertEqual(len(_run("DAY Trip to Philly!", src="Meetup group: ny-gwc")[0]), 1)
        self.assertEqual(len(_run("Dignity/New York Liturgy & Social - IN-PERSON & Streaming", cat="music")[0]), 1)

    def test_trip_shows_on_its_start_day_only(self):
        cards, _ = _run("Grand Canyon 7-Day/6-Night Trip", src="Meetup group: trailbound", cat="outdoors", venue="Grand Canyon Village")
        self.assertEqual(len(cards), 1)


class GalleryRuns(unittest.TestCase):
    def test_daily_show_listing_goes_on_view_once(self):
        feed = {"venue": "Textile Art Gallery NYC", "url": "https://example.com", "events": [
            {"name": "Julie Sevilla Drake: How to Love This World | Art Exhibition", "venue": "Textile Art Gallery NYC",
             "date": _iso(d), "category": "art", "url": "https://example.com/e"} for d in range(1, 6)]}
        buckets, _tba, ongoing = T.group_by_date([feed])
        self.assertEqual([e for _d, evs in buckets for e in evs], [])
        self.assertEqual(len(ongoing), 1)

    def test_openings_tours_and_group_visits_stay_dated(self):
        for name, src in (
            ("Stories We Keep — Exhibition Opening", "Luma NYC"),
            ("Exhibition Tour: Roy Lichtenstein: Like New", "Whitney Museum of American Art"),
            ("Doll Dressing Exhibit at FIT", "Meetup group: nyc-genx"),
            ("NYC Homeschool Meetup: Museum of the City of NY | Gingerbread Great Borough Bake-Off Exhibit", "Luma NYC"),
        ):
            cards, ongoing = _run(name, src=src, cat="art")
            self.assertEqual((len(cards), len(ongoing)), (1, 0), name)


if __name__ == "__main__":
    unittest.main()
