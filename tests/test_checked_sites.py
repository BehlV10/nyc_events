"""checked_sites.json: which websites the discovery scripts leave alone, and until when."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]

import checked_sites as C  # noqa: E402
import discover_venues as dv  # noqa: E402
import osm_places  # noqa: E402
import scrapers  # noqa: E402
import sweep_neighbourhood as SW  # noqa: E402

DAY = date(2027, 1, 1)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.path = tmp.name, os.path.join(tmp.name, "checked.json")

    def sites(self, days=0):
        return C.CheckedSites(self.path, DAY + timedelta(days=days))

    def saved(self, *rows, days=0):
        s = self.sites(days)
        for url, result in rows:
            s.record(url, result)
        s.save()


class Waits(Base):
    def test_each_result_has_its_wait(self):
        for result, days in (("refused", 180), ("unreachable", 30), ("no calendar", 90), ("links only", 90), ("not added", 90)):
            with self.subTest(result):
                self.saved(("https://a.com", result))
                self.assertTrue(self.sites(days - 1).not_due("https://a.com"))
                self.assertIsNone(self.sites(days).not_due("https://a.com"))
                self.sites().forget("https://a.com")

    def test_a_site_that_stays_down_waits_longer(self):
        day, waits = 0, []
        for _ in range(5):
            self.saved(("https://a.com", "unreachable"), days=day)
            row = self.sites().find("https://a.com")
            waits.append((self.sites().next_look(row) - (DAY + timedelta(days=day))).days)
            day += waits[-1]
        self.assertEqual(waits, [30, 60, 120, 180, 180])

    def test_trying_twice_in_a_day_counts_once_and_an_answer_starts_over(self):
        self.saved(("https://a.com", "unreachable"), ("https://a.com", "unreachable"))
        self.assertEqual(self.sites().find("https://a.com")["fails"], 1)
        self.saved(("https://a.com", "no calendar"), ("https://a.com", "unreachable"), days=40)
        self.assertEqual(self.sites().find("https://a.com")["fails"], 1)


class Addresses(Base):
    def test_same_site_however_it_is_written(self):
        self.saved(("http://www.A.com/", "no calendar"))
        for url in ("https://a.com", "a.com", "https://a.com/?utm=1"):
            self.assertTrue(self.sites().not_due(url), url)
        self.assertIsNone(self.sites().not_due("https://a.com/brooklyn"))   # another branch's page may have one
        self.assertIsNone(self.sites().not_due(None))

    def test_a_refusal_covers_the_whole_site(self):
        self.saved(("https://a.com/events", "refused"))
        self.assertTrue(self.sites().not_due("https://www.a.com/visit"))

    def test_our_own_lost_connection_is_not_held_against_sites(self):
        s = self.sites()
        with mock.patch("sys.stderr"):
            s.record_all([(f"https://{i}.com", "unreachable") for i in range(25)] + [("https://ok.com", "no calendar")])
        self.assertEqual(list(s.sites), ["ok.com"])

    def test_a_calendar_found_later_clears_the_row(self):
        self.saved(("https://a.com", "no calendar"))
        s = self.sites()
        s.record_all([("https://a.com", None)])
        self.assertEqual(s.sites, {})


class Outcome(unittest.TestCase):
    def test_reasons(self):
        with mock.patch.dict(scrapers.HOST_GATE.refused, {"no.com": "403", "slow.com": "429"}, clear=True):
            self.assertEqual(C.outcome("https://no.com/x", True, True), "refused")
            self.assertEqual(C.outcome("https://slow.com", False), "unreachable")
            self.assertEqual(C.outcome("https://a.com", True, True), "links only")
            self.assertEqual(C.outcome("https://a.com", True), "no calendar")


class Sweep(Base):
    def sweep(self, places, probe, *flags):
        out = os.path.join(self.dir, "o.json")
        with mock.patch.object(osm_places, "load", return_value=places), mock.patch.object(SW, "probe", probe), \
                mock.patch.object(SW, "known_coverage", return_value=(set(), set())), \
                mock.patch.object(SW, "set_aside", return_value={"aside.com"}), \
                mock.patch.object(C, "PATH", self.path), \
                mock.patch.object(sys, "argv", ["sweep", "prospect-park", "--out", out, *flags]):
            SW.main()
        with open(out) as f:
            return {r["name"]: r["status"] for r in json.load(f)}

    def test_second_sweep_asks_only_new_and_working_sites(self):
        place = lambda n: {"name": n, "website": f"https://{n}.com", "lat": 40.6700, "lng": -73.9700}
        results = {"none": "no calendar", "insta": "signals", "no": "refused", "down": "unreachable", "good": "found", "new": "no calendar"}
        calls = []

        def probe(p):
            calls.append(p["name"])
            return {**p, "status": results[p["name"]]}
        first = [place(n) for n in ("none", "insta", "no", "down", "good", "aside")]
        self.assertEqual(self.sweep(first, probe)["aside"], "set aside")
        self.assertEqual(sorted(calls), ["down", "good", "insta", "no", "none"])
        calls.clear()
        rows = self.sweep(first + [place("new")], probe)
        self.assertEqual(sorted(calls), ["good", "new"])
        self.assertEqual([rows[n] for n in ("none", "insta", "no", "down")], ["checked before"] * 4)
        calls.clear()
        self.sweep(first, probe, "--recheck")
        self.assertEqual(sorted(calls), ["down", "good", "insta", "no", "none"])   # never one set aside by hand

    def test_probe_tells_a_refusal_from_a_dead_site(self):
        with mock.patch.object(dv, "candidates", return_value=[]), \
                mock.patch.dict(scrapers.HOST_GATE.refused, {"no.com": "403"}, clear=True):
            self.assertEqual(SW.probe({"name": "A", "website": "https://no.com"})["status"], "refused")
            self.assertEqual(SW.probe({"name": "A", "website": "https://a.com"})["status"], "unreachable")


class DiscoverVenues(Base):
    def test_records_what_was_opened(self):
        found = {"found": True, "url": "x"}
        rows = [("https://a.com", {"found": False, "reached": True, "links_to": []}), ("https://b.com", {"found": False, "reached": False}),
                ("https://c.com", found), ("https://d.com", {"found": False, "outside": True}), (None, {"found": False, "reached": False}),
                ("https://e.com", {"found": False, "reached": True, "links_to": ["DICE"]})]
        with mock.patch.dict(scrapers.HOST_GATE.refused, {}, clear=True):
            dv.record_checked(self.sites(), [{"website": u, "probe": p} for u, p in rows])
        self.assertEqual({k: r["result"] for k, r in self.sites().sites.items()},
                         {"a.com": "no calendar", "b.com": "unreachable", "e.com": "links only"})


class CommittedFile(unittest.TestCase):
    def test_loads_and_is_valid(self):
        s = C.CheckedSites()
        self.assertGreater(len(s.sites), 6000)
        for k, row in s.sites.items():
            self.assertEqual(C.key(k), k)
            s.next_look(row)
        self.assertEqual(s.find("https://fountainbookshop.com/events")["result"], "refused")


if __name__ == "__main__":
    unittest.main()
