import os
import sys
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import film_hub  # noqa: E402
import scrapers as S  # noqa: E402
import seo  # noqa: E402
import sf_hubs  # noqa: E402
import template as T  # noqa: E402
from scrapers import EASTERN  # noqa: E402


def _at(days, hour, minute=0):
    d = datetime.now(EASTERN).date() + timedelta(days=days)
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


class CinemaListingsTests(unittest.TestCase):
    def test_regular_rows_fold_per_film_and_day(self):
        rows = [{"title": "Fjord", "dt": _at(1, 13), "url": "u1", "regular": True},
                {"title": "Fjord", "dt": _at(1, 19), "url": "u1", "regular": True},
                {"title": "Fjord", "dt": _at(2, 19), "url": "u1", "regular": True},
                {"title": "Basic Instinct", "dt": _at(1, 21), "url": "u2", "regular": False, "note": "Femme Noir"}]
        ev = S._cinema_listings(rows, "Quad Cinema", "34 W 13th St")
        regular = [e for e in ev if e.get("film_only")]
        self.assertEqual(len(regular), 2)
        self.assertEqual(regular[0]["showtimes"], [_iso(_at(1, 13)), _iso(_at(1, 19))])
        special = [e for e in ev if not e.get("film_only")]
        self.assertEqual([e["name"] for e in special], ["Basic Instinct"])
        self.assertEqual(special[0]["film_note"], "Femme Noir")

    def test_q_and_a_showing_is_never_folded(self):
        rows = [{"title": "Hamnet + Q&A with the director", "dt": _at(1, 19), "regular": True}]
        self.assertFalse(S._cinema_listings(rows, "IFC Center", "")[0].get("film_only"))

    def test_bare_cinema_clock(self):
        self.assertEqual(S._clock("7.30pm"), (19, 30))
        self.assertEqual(S._clock("12:20"), (12, 20))
        self.assertEqual(S._clock("4:40"), (16, 40))
        self.assertEqual(S._clock("11:00 AM"), (11, 0))

    def test_same_film_two_cinemas_same_time_both_kept(self):
        base = {"name": "Wicked", "date": _iso(_at(1, 19)), "category": "film", "film_only": True}
        out = S._clean_scraped_events([dict(base, venue="Alamo Drafthouse (Lower Manhattan)"),
                                       dict(base, venue="Alamo Drafthouse (Staten Island)")])
        self.assertEqual(len(out), 2)

    def test_chain_film_only_showtimes_kept_but_plain_multiplex_dropped(self):
        base = {"name": "Wicked", "date": _iso(_at(1, 19)), "category": "film"}
        out = S._clean_scraped_events([dict(base, venue="AMC Empire 25", film_only=True),
                                       dict(base, venue="Regal Union Square", film_only=True),
                                       dict(base, venue="AMC Kips Bay 15")])
        self.assertEqual(sorted(e["venue"] for e in out), ["AMC Empire 25", "Regal Union Square"])


class FilmOnlyPlacementTests(unittest.TestCase):
    def _venues(self):
        showing = {"name": "Fjord", "date": _iso(_at(1, 13)), "showtimes": [_iso(_at(1, 13)), _iso(_at(1, 19))],
                   "venue": "Quad Cinema", "category": "film", "film_only": True, "lat": 40.7357, "lng": -73.9963}
        special = {"name": "Basic Instinct (35mm)", "date": _iso(_at(1, 21)), "venue": "Quad Cinema",
                   "category": "film", "lat": 40.7357, "lng": -73.9963}
        return [{"venue": "Quad Cinema", "events": [showing, special]}]

    def test_main_calendar_skips_regular_showtimes(self):
        dated, _tba, _ = T.group_by_date(self._venues())
        names = [e["name"] for _d, evs in dated for e in evs]
        self.assertEqual(names, ["Basic Instinct (35mm)"])
        dated_all, _tba, _ = T.group_by_date(self._venues(), include_film_only=True)
        self.assertEqual(sum(len(v) for _d, v in dated_all), 2)

    def test_regular_runs_are_marked_not_dropped(self):
        evs = [{"name": "Tangles", "date": _iso(_at(i, 18)), "venue": "IFC Center", "category": "film"} for i in range(1, 5)]
        evs.append({"name": "Tangles + Q&A", "date": _iso(_at(5, 20)), "venue": "IFC Center", "category": "film"})
        dated_all, _, _ = T.group_by_date([{"venue": "IFC Center", "events": evs}], include_film_only=True)
        flat = [e for _d, v in dated_all for e in v]
        self.assertEqual(sum(1 for e in flat if e.get("film_only")), 4)
        self.assertFalse([e for e in flat if "Q&A" in e["name"]][0].get("film_only"))

    def test_film_page_lists_showtimes_other_guides_do_not(self):
        dated_all, _, _ = T.group_by_date(self._venues(), include_film_only=True)
        html = seo.render_hub_page("film", dated_all)
        self.assertIn("Fjord", html)
        self.assertIn('class="film-time"', html)
        self.assertIn("Basic Instinct", html)
        hub = dict(seo.HUBS["manhattan"])
        self.assertEqual([e["name"] for e in seo.hub_events(hub, dated_all)], ["Basic Instinct (35mm)"])


class TodaysRowOutlivesItsFirstShowingTests(unittest.TestCase):
    """On Dec 23, 2026 every AMC and Regal left /film/ by mid-afternoon: a row was dropped once its first
    showing was two hours old, with the evening still to come."""

    def _row(self, *hours, **extra):
        now = datetime.now(EASTERN).replace(microsecond=0)
        times = [now + timedelta(hours=h) for h in hours]
        return dict({"name": "Avengers: Doomsday", "venue": "AMC Kips Bay 15", "category": "film", "film_only": True,
                     "_time": times[0], "date": _iso(times[0]), "showtimes": [_iso(t) for t in times]}, **extra)

    def test_kept_with_only_the_times_left(self):
        for upcoming in (seo._upcoming, sf_hubs._sf_upcoming):
            row = self._row(-6, -3, 1, 4)
            out = upcoming([row])
            self.assertEqual(len(out), 1)
            self.assertEqual(out[0]["showtimes"], row["showtimes"][2:])
            self.assertEqual(out[0]["date"], row["showtimes"][2])
            self.assertEqual(out[0]["_time"], row["_time"] + timedelta(hours=7))
            self.assertEqual(len(row["showtimes"]), 4)  # the shared listing itself is untouched

    def test_dropped_after_the_last_showing(self):
        for upcoming in (seo._upcoming, sf_hubs._sf_upcoming):
            self.assertEqual(upcoming([self._row(-6, -3)]), [])

    def test_other_events_still_go_by_their_start(self):
        for upcoming in (seo._upcoming, sf_hubs._sf_upcoming):
            self.assertEqual(upcoming([self._row(-6, 1, film_only=False)]), [])


class FilmKeyTests(unittest.TestCase):
    def test_titles_from_different_calendars_group(self):
        self.assertEqual(film_hub.film_key("Film Forum: RAISE THE RED LANTERN (35mm)"), film_hub.film_key("Raise the Red Lantern"))
        self.assertEqual(film_hub.film_key("Pearl (Alamo Drafthouse x A24 Cinema Club)"), film_hub.film_key("Pearl"))
        self.assertEqual(film_hub.theater_name({"venue": "SVA Theatre (333 W 23rd St, New York, NY 10011, USA)"}), "SVA Theatre")


FILM_FORUM_HTML = """<div class="showtimes-container"><div id="tabs-0"> <!-- %d -->
<p><strong><a href="https://filmforum.org/film/fatherland">FATHERLAND</a></strong><br/><span>12:30(OC)</span><span>4:00</span><span>8:15</span></p>
<p><a href="https://filmforum.org/series/rossellini">ROSSELLINI 120</a><br/><strong><a href="https://filmforum.org/film/rome">ROME, OPEN CITY</a></strong><br/><span>10:00</span></p>
</div></div>"""


class FilmForumParserTests(unittest.TestCase):
    def test_grid(self):
        class Resp:
            status_code = 200
            text = FILM_FORUM_HTML % (datetime.now(EASTERN) + timedelta(days=1)).day
        orig = S._SESSION.get
        S._SESSION.get = lambda *a, **k: Resp()
        try:
            ev = S.scrape_film_forum(None, None)
        finally:
            S._SESSION.get = orig
        run = [e for e in ev if e.get("film_only")]
        self.assertEqual(len(run), 1)
        self.assertEqual(run[0]["showtimes"], [_iso(_at(1, 12, 30)), _iso(_at(1, 16)), _iso(_at(1, 20, 15))])
        rep = [e for e in ev if not e.get("film_only")][0]
        self.assertEqual(rep["date"], _iso(_at(1, 22)))  # a lone bare 10:00 is a late show
        self.assertIn("ROSSELLINI", rep["film_note"])

    def _starts(self, html):
        class Resp:
            status_code = 200
            text = '<div id="tabs-0"> <!-- %d -->%s</div>' % ((datetime.now(EASTERN) + timedelta(days=1)).day, html)
        with mock.patch.object(S._SESSION, "get", lambda *a, **k: Resp()):
            events = S.scrape_film_forum(None, None)
        return sorted({t for e in events for t in (e.get("showtimes") or [e["date"]])})

    def test_morning_matinees_are_not_late_shows(self):
        # filmforum.org, 2026-12-13: THE PARENT TRAP at 11:00 and 11:05 was listed at 11:05 PM
        row = '<p>%s<strong><a href="https://filmforum.org/film/x">X</a></strong><br/>%s</p>'
        jr = '<a href="https://filmforum.org/series/film-forum-jr.-series-page">FILM FORUM JR.</a><br/>'
        spans = lambda *t: "".join(f"<span>{x}</span>" for x in t)
        both = [_iso(_at(1, 11)), _iso(_at(1, 11, 5))]
        self.assertEqual(self._starts(row % (jr, spans("11:00", "11:05"))), both)
        self.assertEqual(self._starts(row % ("", spans("11:00", "11:05"))), both)
        self.assertEqual(self._starts(row % (jr, spans("11:00"))), both[:1])
        # after an afternoon show, the row's last 10:00 is still a late one
        self.assertEqual(self._starts(row % ("", spans("11:00", "7:30", "10:00"))),
                         [_iso(_at(1, 11)), _iso(_at(1, 19, 30)), _iso(_at(1, 22))])


if __name__ == "__main__":
    unittest.main()
