"""The "Make a night of it" button: what follows an event (night_plan.py), and the pages that carry it."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
import night_plan as N  # noqa: E402
from scrapers import EASTERN  # noqa: E402

# Two blocks apart in the West Village, then further away
HERE, NEAR, FAR = (40.73440, -74.00210), (40.73620, -74.00120), (40.74800, -73.99600)


def tomorrow(hour, minute=0):
    """That time tomorrow night: 25 is 1 AM the morning after."""
    day = datetime.now(EASTERN).date() + timedelta(days=1 + hour // 24)
    return datetime(day.year, day.month, day.day, hour % 24, minute, tzinfo=EASTERN)


def ev(name, at, venue=None, pin=NEAR, category="music", **k):
    e = {"name": name, "venue": venue or f"{name} Room", "category": category, "_time": at, "date": at.isoformat(),
         "url": f"https://x.test/shows/{abs(hash(name)) % 10**6}", "lat": pin and pin[0], "lng": pin and pin[1], "_rank": 60, **k}
    if e.get("end"):
        e["end"] = e["end"].isoformat()
    return e


def plan(*events):
    """tag() on these events: ({title: [titles that follow it]}, the nights, the events by title)."""
    from unittest import mock

    pages = {}
    for i, e in enumerate(events):
        pages.setdefault(e.get("slug") or f"p{i}", {"events": []})["events"].append(e)
    with mock.patch("event_pages._pin", lambda e: (e["lat"], e["lng"]) if e.get("lat") else None):
        nights = N.tag([], pages)
    got = {}
    for data in nights.values():
        for slug, chains in data["after"].items():
            for c in chains:
                got.setdefault(pages[slug]["events"][0]["name"], []).extend(data["events"][s[0]][0] for s in c[4])
    return got, nights, {e["name"]: e for e in events}


class WhatFollows(unittest.TestCase):
    def test_a_short_walk_only(self):
        got, _n, _e = plan(ev("Early Set", tomorrow(19), pin=HERE), ev("Close Comics", tomorrow(22), category="comedy"),
                           ev("Distant Comics", tomorrow(22), pin=FAR, category="comedy"))
        self.assertEqual(got, {"Early Set": ["Close Comics"]})

    def test_the_river_is_not_a_walk(self):
        """Manhattan and Roosevelt Island, half a mile apart with the East River between them."""
        got, _n, _e = plan(ev("Sutton Set", tomorrow(19), pin=(40.7565, -73.9600)), ev("Island Comics", tomorrow(22), pin=(40.7590, -73.9530), category="comedy"))
        self.assertEqual(got, {})

    def test_it_starts_after_the_first_one_ends(self):
        first = ev("Early Set", tomorrow(19), pin=HERE, end=tomorrow(21))
        got, _n, _e = plan(first, ev("During", tomorrow(20), category="comedy"), ev("No Time To Walk", tomorrow(21, 5), category="comedy"),
                           ev("Just Right", tomorrow(21, 30), category="comedy"), ev("Hours Later", tomorrow(24), category="drag"))
        self.assertEqual(got["Early Set"], ["Just Right"])

    def test_you_can_leave_a_party_but_not_a_show(self):
        late = ev("Late Comics", tomorrow(21), category="comedy")
        got, _n, _e = plan(ev("House Party", tomorrow(19), pin=HERE, category="party", end=tomorrow(23)), late)
        self.assertEqual(got, {"House Party": ["Late Comics"]})
        got, _n, _e = plan(ev("Long Show", tomorrow(19), pin=HERE, category="theater", end=tomorrow(23)), late)
        self.assertEqual(got, {})

    def test_after_midnight_belongs_to_the_night_before(self):
        got, nights, e = plan(ev("Late Set", tomorrow(22), pin=HERE), ev("Small Hours", tomorrow(25, 30), category="clubbing"))
        self.assertEqual(got, {"Late Set": ["Small Hours"]})
        (night, data), = nights.items()
        self.assertEqual(night, tomorrow(22).date())
        self.assertEqual(data["events"][0][2], 1530)
        self.assertEqual(e["Late Set"]["_night"], int(tomorrow(25, 30).timestamp()))
        self.assertNotIn("_night", e["Small Hours"])

    def test_unknown_times_are_left_out_on_both_sides(self):
        got, _n, e = plan(ev("No Time", tomorrow(19), pin=HERE, _time_unknown=True), ev("Comics", tomorrow(22), category="comedy"))
        self.assertEqual(got, {})
        got, _n, e = plan(ev("Early Set", tomorrow(19), pin=HERE), ev("Comics", tomorrow(22), category="comedy", _time_unknown=True),
                          ev("Midnight Means Unknown", tomorrow(24), category="comedy"))
        self.assertEqual(got, {})
        self.assertNotIn("_night", e["Early Set"])

    def test_events_without_a_pin_are_left_out_on_both_sides(self):
        self.assertEqual(plan(ev("Early Set", tomorrow(19), pin=None), ev("Comics", tomorrow(22), category="comedy"))[0], {})
        self.assertEqual(plan(ev("Early Set", tomorrow(19), pin=HERE), ev("Comics", tomorrow(22), pin=None, category="comedy"))[0], {})
        secret = ev("Loft Rave", tomorrow(22), category="clubbing", address="Address sent after RSVP")
        self.assertEqual(plan(ev("Early Set", tomorrow(19), pin=HERE), secret)[0], {})

    def test_the_same_event_or_place_is_not_somewhere_to_go_next(self):
        first = ev("Anna Webber Trio", tomorrow(19), "Smalls Jazz Club", HERE)
        for other in (ev("Late Comics", tomorrow(22), "Smalls Jazz Club", category="comedy"),              # the same room
                      ev("Late Comics", tomorrow(22), "Another Name", HERE, category="comedy"),            # the same spot
                      ev("Late Comics", tomorrow(22), "Smalls", (40.7345, -74.0022), category="comedy"),   # one place under two names
                      ev("Anna Webber Trio", tomorrow(22), "Mezzrow")):                                    # the same show elsewhere
            self.assertEqual(plan(first, other)[0], {}, other)

    def test_one_event_listed_twice_is_suggested_once(self):
        """By the bar's name, and by its street address."""
        a = ev("New Year's Eve Disco Ball", tomorrow(22), "Kettle Bar", (40.73620, -74.00120), "party")
        b = ev("Disco Ball New Year's Eve Party", tomorrow(22), "59 Christopher St", (40.73625, -74.00115), "clubbing")
        got, _n, _e = plan(ev("Early Set", tomorrow(19), pin=HERE), a, b)
        self.assertEqual(len(got["Early Set"]), 1)

    def test_no_more_than_two_alike_and_eight_in_all(self):
        many = [ev(f"Act{i} Number{i}", tomorrow(22), pin=(NEAR[0] + i / 5000, NEAR[1]), category=c)
                for i, c in enumerate(["comedy", "drag", "film", "art", "party", "clubbing", "theater"] * 3)]
        got, nights, _e = plan(ev("Early Set", tomorrow(19), pin=HERE), *many)
        data = next(iter(nights.values()))
        kinds = [data["events"][s[0]][3] for s in data["after"]["p0"][0][4]]
        self.assertEqual(len(kinds), N.KEEP)
        self.assertLessEqual(max(kinds.count(k) for k in kinds), 2)

    def test_errands_classes_and_sold_out_shows_are_not_suggested(self):
        first = ev("Early Set", tomorrow(19), pin=HERE)
        for other in (ev("Beginner Salsa Class", tomorrow(22), category="dance"), ev("AA Meeting", tomorrow(22), category="community"),
                      ev("Kids Movie", tomorrow(22), category="film"), ev("Big Show", tomorrow(22), category="comedy", sold_out=True, price="$40")):
            self.assertEqual(plan(first, other)[0], {}, other["name"])

    def test_two_shows_of_one_series_keep_their_own_list(self):
        got, nights, _e = plan(ev("Two Shows", tomorrow(18), "Club", HERE, "comedy", slug="two", end=tomorrow(19, 30)), ev("Two Shows", tomorrow(21), "Club", HERE, "comedy", slug="two", end=tomorrow(22, 30)),
                               ev("Middle Band", tomorrow(20)), ev("Last Band", tomorrow(23)))
        data = next(iter(nights.values()))
        self.assertEqual([[data["events"][s[0]][0] for s in c[4]] for c in data["after"]["two"]], [["Middle Band"], ["Last Band"]])

    def test_a_guessed_end_is_marked(self):
        end = N.end_of(ev("A", tomorrow(20), category="comedy", end=tomorrow(21, 45)), "comedy")
        self.assertEqual(end, (105, False))
        self.assertEqual(N.end_of(ev("A", tomorrow(20), category="comedy"), "comedy"), (90, True))
        self.assertEqual(N.end_of(ev("A", tomorrow(20), end=tomorrow(21)), "music"), (150, True))   # one hour is a calendar's filler


class WhatIsPublished(unittest.TestCase):
    def setUp(self):
        first = ev("Early Set", tomorrow(19), pin=HERE, description="A private blurb")
        self.nights = plan(first, ev("Comics", tomorrow(22), category="comedy", description="A private blurb"), ev("Nobody Leads Here", tomorrow(22), pin=FAR))[1]

    def test_only_what_the_button_needs(self):
        text = json.dumps(self.nights[tomorrow(19).date()])
        for private in ("https://", "blurb", "Nobody Leads Here", "40.73", "Early Set"):
            self.assertNotIn(private, text)

    def test_a_file_per_night_and_old_ones_go(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "night"))
            open(os.path.join(d, "night", "2020-01-01.json"), "w").close()
            N.write(d, self.nights)
            self.assertEqual(sorted(os.listdir(os.path.join(d, "night"))), [f"{tomorrow(19).date()}.json", "night.js"])


@unittest.skipUnless(shutil.which("node"), "needs node")
class TheList(unittest.TestCase):
    """night_plan.js, run by somebody whose clock is not in New York."""

    def choose(self, now, first=None, tz="Asia/Tokyo"):
        first = first or ev("Early Set", tomorrow(19), pin=HERE)
        _g, nights, _e = plan(first, ev("Comics", tomorrow(22), category="comedy"), ev("Small Hours", tomorrow(22, 45), pin=(40.7350, -74.0040), category="clubbing"))
        (night, data), = nights.items()
        at = int(first["_time"].timestamp())
        code = (f"const P=require({json.dumps(os.path.join(ROOT, 'night_plan.js'))});"
                f"console.log(JSON.stringify([P.nightOf({at}),P.nightOf({at}+6*3600),P.nightOf({at}+11*3600),P.choose({json.dumps(data)},'p0',{at},{now.timestamp()})]))")
        out = json.loads(subprocess.run([shutil.which("node"), "-e", code], capture_output=True, text=True, check=True, env={**os.environ, "TZ": tz}).stdout)
        self.assertEqual(out[0], night.isoformat())
        self.assertEqual(out[1], night.isoformat())                         # 1 AM
        self.assertEqual(out[2], (night + timedelta(days=1)).isoformat())   # 6 AM
        return out[3]

    def test_times_are_new_yorks_and_a_guess_says_so(self):
        got = self.choose(tomorrow(12))
        self.assertEqual([r["when"] for r in got["rows"]], ["10 PM", "10:45 PM"])
        self.assertEqual(got["ends"], "Ends around 9:30 PM. That's our guess: the listing doesn't say.")
        self.assertIn("min walk", got["rows"][0]["note"])

    def test_a_listed_end_is_not_called_a_guess(self):
        got = self.choose(tomorrow(12), ev("Early Set", tomorrow(19), pin=HERE, end=tomorrow(21, 15)))
        self.assertEqual(got["ends"], "Ends at 9:15 PM.")

    def test_a_party_says_when_to_leave(self):
        got = self.choose(tomorrow(12), ev("Early Set", tomorrow(19), pin=HERE, category="party", end=tomorrow(23, 30)))
        self.assertTrue(got["ends"].startswith("Leave when you like."))
        self.assertIn("leave by 9:5", got["rows"][0]["note"])

    def test_what_has_started_is_left_out(self):
        for tz in ("Asia/Tokyo", "America/Los_Angeles"):
            self.assertEqual([r["name"] for r in self.choose(tomorrow(22, 1), tz=tz)["rows"]], ["Small Hours"])
        self.assertEqual(self.choose(tomorrow(22, 50))["rows"], [])


class ThePages(unittest.TestCase):
    def test_every_panel_page_passes_the_night(self):
        import comedy_hub
        import dance_hub
        import event_panel
        import neighborhood_pages
        import ux_home

        self.assertIn("ev.slug && ev.night > Date.now() / 1000 ?", event_panel.JS)
        self.assertIn("night: +li.dataset.night || 0", ux_home.HOME_JS)
        self.assertIn("night: s.n || 0", comedy_hub.COMEDY_JS)
        self.assertIn("night: s.ni || 0", dance_hub.JS)
        self.assertIn(("ni", "night"), neighborhood_pages._ROW_DATA)

    def test_the_built_site(self):
        """From the home page's build to the night's file: every button leads to a list."""
        import re

        import event_pages
        import template
        from datetime import timezone

        def listing(name, venue, hour, category):
            return {"name": name, "date": tomorrow(hour).astimezone(timezone.utc).isoformat(), "venue": venue, "category": category, "url": f"https://x.example/e/{len(name)}{hour}"}
        rows = [listing("Panel Test Trio", "Mezzrow", 19, "music"), listing("Midnight Laughs", "Comedy Cellar", 22, "comedy")]
        data = {"generated_at": datetime.now(timezone.utc).isoformat(), "venues": [{"venue": "Test Feed", "events": rows, "error": None}]}
        ctx = {}
        html, _later = template.render_page(data, split_deferred=True, context_out=ctx)
        text = html + "".join(body for _n, body in _later)
        last = int(tomorrow(22).timestamp())
        self.assertEqual(re.findall(r'data-night="(\d+)"', text), [str(last)])
        slug = re.search(r'data-e="([^"]+)"[^>]*data-night=', text).group(1)
        (night, plan_), = ctx["nights"].items()
        self.assertEqual(list(plan_["after"]), [slug])

        pages = event_pages.event_page_index(ctx["dated"])
        page = event_pages.render_event_page(pages[slug])
        at = int(tomorrow(19).timestamp())
        self.assertIn(f'data-night="{last}" data-slug="{slug}" data-at="{at}" aria-expanded="false" hidden>Make a night of it</button>', page)
        self.assertNotIn("?v=", page)
        other = next(s for s in pages if s != slug)
        self.assertNotIn("Make a night of it</button>", event_pages.render_event_page(pages[other]))


if __name__ == "__main__":
    unittest.main()
