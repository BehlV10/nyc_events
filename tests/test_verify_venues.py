"""scripts/verify_venues.py: each venue's address is checked once, against something other than its own listing."""
import collections
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import geocode_venues as gv  # noqa: E402
import venues_geo  # noqa: E402
import verify_venues as V  # noqa: E402

AT = {"12 example st, brooklyn": (40.7000, -73.9500), "900 sample ave, queens": (40.7500, -73.8500)}


def _register(*rows):
    out = collections.defaultdict(list)
    for name, address, lat, lng, register in rows:
        r = {"name": name, "words": V.words(name), "address": address, "zip": "11211", "lat": lat, "lng": lng, "register": register}
        for w in V.distinctive(name):
            out[w].append(r)
    return out


def _row(name, boroughs=(), **addresses):
    return {"name": name, "count": 1, "boroughs": set(boroughs), "addresses": {a: set(f) for a, f in addresses.get("at", {}).items()}}


HERE = "12 example st, brooklyn"


class Evidence(unittest.TestCase):
    def _check(self, name, row, *register):
        return V.check(name, row, _register(*register), AT.get)

    def test_a_public_register_agrees(self):
        status, why, pin = self._check("Molly Example's", _row("Molly Example's", at={HERE: ["allevents/eventbrite"]}),
                                       ("MOLLY EXAMPLES", "12 EXAMPLE STREET", 40.7001, -73.9501, "liquor licenses"))
        self.assertEqual((status, pin["address"]), ("verified", HERE), why)

    def test_one_feed_is_not_enough_and_a_copy_is_the_same_voice(self):
        self.assertEqual(self._check("Molly Example's", _row("x", at={HERE: ["posh"]}))[0], "unverified")
        self.assertEqual(self._check("Molly Example's", _row("x", at={HERE: ["posh", "resident advisor"]}))[0], "verified")
        self.assertEqual(V.family("AllEvents: Queens (all)"), V.family("Eventbrite NYC"))
        self.assertEqual(V.family("Meetup: Dance"), V.family("Meetup group: frenchies"))
        self.assertEqual(V.family("Luma NYC"), V.family("Luma Calendars"))

    def test_an_address_looked_up_in_the_wrong_borough_is_no_pin(self):
        """Qahwah House Williamsburg went to Staten Island, Urban Garden Center in East Harlem to Crown Heights (2026-12-28)."""
        row = _row("x", at={HERE: ["posh", "resident advisor"]})
        self.assertEqual(self._check("Molly Example's", dict(row, points=[(40.8, -73.94)]))[0], "conflict")
        self.assertEqual(self._check("Molly Example's", dict(row, points=[(40.8, -73.94), (40.7001, -73.9501)]))[0], "verified")

    def test_the_venues_own_calendar_counts(self):
        self.assertEqual(self._check("Molly Example's", _row("x", at={HERE: ["molly example's"]}))[0], "verified")

    def test_a_chain_is_not_pinned_by_name(self):
        rows = [("Molly Example's", "12 EXAMPLE STREET", 40.7, -73.95, "liquor licenses"),
                ("Molly Example's", "900 SAMPLE AVE", 40.75, -73.85, "liquor licenses")]
        self.assertEqual(self._check("Molly Example's", _row("x", at={HERE: ["posh"]}), *rows)[0], "several places")
        both = _row("x", at={HERE: ["posh"], "900 sample ave, queens": ["dice"]})
        self.assertEqual(self._check("Molly Example's", both)[0], "several places")

    def test_the_register_says_somewhere_else(self):
        row = _row("x", at={HERE: ["posh"]})
        self.assertEqual(self._check("Molly Example's", row, ("Molly Example's", "900 SAMPLE AVE", 40.75, -73.85, "city facilities"))[0], "conflict")

    def test_by_name_alone(self):
        place = ("Molly Example's", "12 EXAMPLE STREET", 40.7, -73.95, "restaurant inspections")
        self.assertEqual(self._check("Molly Example's", _row("x"), place)[0], "verified")
        self.assertEqual(self._check("Molly Example's", _row("x", ["bronx"]), place)[0], "unverified")  # listed in the Bronx
        self.assertEqual(self._check("Felix", _row("x"), ("FELIX", "12 EXAMPLE STREET", 40.7, -73.95, "restaurant inspections"))[0], "unverified")
        boat = ("Liberty Example", "12 EXAMPLE STREET", 40.7, -73.95, "liquor licenses")
        self.assertEqual(self._check("Liberty Example", _row("x"), boat)[0], "unverified")

    def test_homes_and_neighborhoods_are_left_alone(self):
        for name in ("Lisa's place", "Chinatown", "Secret Location", "12 Example Street", "Brooklyn (RSVP for address)"):
            self.assertEqual(self._check(name, _row(name, at={HERE: ["posh", "dice"]}))[0], "skipped", name)


class CheckedOnce(unittest.TestCase):
    def _run(self, folder, address, *args):
        events = os.path.join(folder, "events.json")
        with open(events, "w") as f:
            json.dump({"venues": [{"venue": "Posh NYC", "events": [{"name": "Party", "venue": "Molly Example's", "address": address}]}]}, f)
        register = _register(("Molly Example's", "12 EXAMPLE STREET", 40.7, -73.95, "liquor licenses"))
        with mock.patch.object(V, "CHECKS_FILE", os.path.join(folder, "checks.json")), \
                mock.patch.object(gv, "PINS_FILE", os.path.join(folder, "pins.json")), \
                mock.patch.object(V, "load_registers", return_value=register) as opened, \
                mock.patch.object(V, "geocode_all", return_value=AT), \
                mock.patch.object(sys, "argv", ["x", events, "--registers", folder, *args]), mock.patch("builtins.print"):
            V.main()
        with open(os.path.join(folder, "checks.json")) as f, open(os.path.join(folder, "pins.json")) as g:
            return opened.called, json.load(f)["molly example's"], json.load(g)["pins"]

    def test_second_run_does_nothing_until_a_new_address_shows_up(self):
        with tempfile.TemporaryDirectory() as folder:
            looked, check, pins = self._run(folder, "12 Example St, Brooklyn, NY")
            self.assertEqual((looked, check["status"], "molly example's" in pins), (True, "verified", True))
            self.assertFalse(self._run(folder, "12 Example St, Brooklyn, NY")[0])
            self.assertTrue(self._run(folder, "12 Example St, Brooklyn, NY", "--recheck", "Molly Example's")[0])
            looked, check, pins = self._run(folder, "900 Sample Ave, Queens, NY")
            self.assertEqual((looked, check["status"], "molly example's" in pins), (True, "conflict", False))


class PinsFile(unittest.TestCase):
    def test_every_verified_pin_was_checked_and_is_in_the_city(self):
        import nyc_geo
        with open(V.CHECKS_FILE, encoding="utf-8") as f:
            checks = json.load(f)
        with open(gv.PINS_FILE, encoding="utf-8") as f:
            pins = {k: p for k, p in json.load(f)["pins"].items() if p["source"] == "verified"}
        self.assertGreater(len(pins), 1000)
        for k, p in pins.items():
            self.assertEqual((checks.get(k) or {}).get("status"), "verified", k)
            self.assertTrue(nyc_geo.in_nyc(p["lat"], p["lng"]), k)


class ListingsOwnAddress(unittest.TestCase):
    def test_another_branch_keeps_its_own_address(self):
        g = venues_geo.resolve_event_geo({"venue": "Hex & Company (Union Square)", "address": "801 Broadway, New York, NY 10003",
                                          "lat": 40.73285, "lng": -73.9918})
        self.assertAlmostEqual(g["lat"], 40.73285, 3)

    def test_an_old_address_does_not_move_the_venue(self):
        g = venues_geo.resolve_event_geo({"venue": "Pacha New York", "address": "618 W. 46th Street, New York, NY 10036",
                                          "lat": 40.7636, "lng": -73.9976})
        self.assertAlmostEqual(g["lat"], 40.7106, 3)


if __name__ == "__main__":
    unittest.main()
