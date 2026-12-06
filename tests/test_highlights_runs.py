"""/highlights/ leaves out shows that run every day when only a roundup post's sync picked them, and the
featured row no longer breaks ties alphabetically."""
import datetime as _dt
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as ch  # noqa: E402
import seo  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402

TODAY = _dt.datetime.now(EASTERN).date()


def _ev(name, venue, days, category="theater", hour=19):
    t = _dt.datetime.now(EASTERN).replace(hour=hour, minute=0, second=0, microsecond=0) + _dt.timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "category": category, "url": "https://t/" + name.replace(" ", "")}


def _synced(slug, name, venue, day):
    d = (TODAY + _dt.timedelta(days=day)).isoformat()
    tag = (TODAY + _dt.timedelta(days=day)).strftime("%b%d").lower()
    return {"id": f"{tag}-{slug}", "match": {"name_contains": name, "venue_contains": venue},
            "badge": "✨ Editor's Pick", "spotlight": True, "start_date": d, "expires": d, "note": "x"}


class PostSyncHighlights(unittest.TestCase):
    def test_post_sync_ids_are_recognised(self):
        self.assertTrue(template.is_post_sync_highlight(_synced("2-22", "2:22", "lortel", 1)))
        hand = {"id": "wknd-nov27-seven", "start_date": "2026-11-27", "expires": "2026-11-29", "badge": "Theater Pick"}
        self.assertFalse(template.is_post_sync_highlight(hand))
        weekend = dict(_synced("lightscape", "lightscape", "", 0), expires=(TODAY + _dt.timedelta(days=2)).isoformat())
        self.assertTrue(template.is_post_sync_highlight(weekend))
        self.assertFalse(template.is_post_sync_highlight({"id": "dec-12-04-00", "start_date": "2026-12-04",
                                                          "expires": "2026-12-04"}))

    def test_runs_need_four_dates_in_the_window(self):
        dated = [("d", [_ev("2:22 - A Ghost Story", "Lucille Lortel", i) for i in range(6)]
                  + [_ev("Weekly Jazz", "Smalls", 0), _ev("Weekly Jazz", "Smalls", 7)]
                  + [_ev("Far Run", "Somewhere", 20 + i) for i in range(6)])]
        runs = template.compute_runs(dated, today=TODAY)
        self.assertIn(("2:22 - a ghost story", "lucille lortel"), runs)
        self.assertNotIn(("weekly jazz", "smalls"), runs)
        self.assertNotIn(("far run", "somewhere"), runs)


class HighlightsHubRuns(unittest.TestCase):
    def test_synced_pick_of_a_daily_run_is_left_out(self):
        run = [_ev("2:22 - A Ghost Story", "Lucille Lortel Theatre", i) for i in range(1, 8)]
        one_off = _ev("Bonobo", "Brooklyn Paramount", 1, category="music")
        picks = [_synced("2-22", "2:22", "lucille lortel", 1), _synced("bonobo", "bonobo", "", 1)]
        with mock.patch("template._load_highlights", return_value=picks):
            got = [e["name"] for e in seo.hub_events(seo.HUBS["highlights"], [("d", run + [one_off])])]
        self.assertEqual(got, ["Bonobo"])

    def test_hand_written_pick_of_a_run_stays(self):
        run = [_ev("Seven Guitars", "Lincoln Center", i) for i in range(1, 8)]
        hand = [{"id": "nyc-wk48-seven-guitars", "match": {"name_contains": "seven guitars"},
                 "badge": "Theater Pick", "start_date": TODAY.isoformat(),
                 "expires": (TODAY + _dt.timedelta(days=9)).isoformat()}]
        with mock.patch("template._load_highlights", return_value=hand):
            got = seo.hub_events(seo.HUBS["highlights"], [("d", run)])
        self.assertEqual(len(got), 7)

    def test_weekend_post_pick_of_a_nightly_show_is_left_out(self):
        run = [_ev("Hamilton", "Richard Rodgers Theatre", i) for i in range(0, 8)]
        pick = _synced("hamilton", "hamilton", "richard rodgers", 0)
        pick["expires"] = (TODAY + _dt.timedelta(days=2)).isoformat()   # a weekend post's three-day pick
        with mock.patch("template._load_highlights", return_value=[pick]):
            got = seo.hub_events(seo.HUBS["highlights"], [("d", run)])
        self.assertEqual(got, [])

    def test_post_pick_of_a_seasonal_run_stays(self):
        # Starts tomorrow so tonight's 7 PM show having already ended can't change the count.
        run = [_ev("Lightscape", "Brooklyn Botanic Garden", i, category="outdoors") for i in range(1, 9)]
        pick = _synced("lightscape", "lightscape", "brooklyn botanic", 1)
        pick["expires"] = (TODAY + _dt.timedelta(days=3)).isoformat()
        with mock.patch("template._load_highlights", return_value=[pick]):
            got = seo.hub_events(seo.HUBS["highlights"], [("d", run)])
        self.assertEqual(len(got), 3)

    def test_broadway_houses_are_not_big_rooms_on_highlights(self):
        import inspect
        src = inspect.getsource(seo)
        self.assertIn('"highlights": NYC_MUSIC_BIG_ROOMS + comedy_hub.MAJOR_THEATERS}', src)


class FeaturedTieBreak(unittest.TestCase):
    def test_capped_row_is_not_filled_alphabetically(self):
        names = [f"{c}{c} Show" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] * 3
        rows = []
        for i, n in enumerate(names):
            t = f"{n} {i}"
            rows.append({"title": t, "url": "https://t/" + str(i), "venue": f"Room {i}", "image": "https://i/x.jpg",
                         "date": TODAY.isoformat(), "date_short": "Sat", "time_lbl": "8 PM", "hour": 20,
                         "price_num": 0, "soldout": False, "style": "music", "pick": True, "major": False,
                         "on_topic": True})
        html, n = ch._build_featured_cards(rows, ch._profile("highlights"))
        self.assertEqual(n, ch._FEAT_MAX)
        shown = {t[0] for t in names if t in html}
        firsts = [r["title"][0] for r in rows if f'>{r["title"]}</a>' in html]
        self.assertGreater(len(set(firsts)), 20, "picks should come from across the alphabet")
        self.assertTrue(shown)


if __name__ == "__main__":
    unittest.main()
