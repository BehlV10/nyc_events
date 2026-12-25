"""Tests for neighborhood discovery, outer-borough Luma matching, and studio sweep signals."""
import json
import os
import sys
import struct
import tempfile
import unittest
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "scripts"))

import scrapers as S  # noqa: E402
import discover_reddit as R  # noqa: E402
import osm_places as OSM  # noqa: E402
import sweep_neighbourhood as SW  # noqa: E402


class NeighborhoodDiscoveryTests(unittest.TestCase):
    def test_luma_near_nyc_accepts_outer_borough_hidden_addresses(self):
        for loc in (
            "Astoria (RSVP for address)",
            "Ridgewood (RSVP for address)",
            "Park Slope (RSVP for address)",
            "Harlem (RSVP for address)",
            "Long Island City (RSVP for address)",
            "Bed-Stuy (RSVP for address)",
            "Forest Hills (RSVP for address)",
            "Mott Haven (RSVP for address)",
            "Ditmas Park (RSVP for address)",
            "Bayside (RSVP for address)",
        ):
            self.assertTrue(
                S._near_nyc({"name": "Pottery Workshop", "venue": loc}),
                f"Expected _near_nyc to accept {loc}",
            )
        for loc in (
            "Astoria (Online)",
            "Austin, TX",
            "Glendale, CA",
            "Chelsea, London",
            "Green Room (RSVP for address)",
            "Silver Lake (RSVP for address)",
            "South Beach (RSVP for address)",
            "Charleston (RSVP for address)",
            "Union Square, San Francisco",
        ):
            self.assertFalse(
                S._near_nyc({"name": "Pottery", "venue": loc}),
                f"Expected _near_nyc to reject {loc}",
            )
        self.assertFalse(S._near_nyc({"name": "Zoom Pottery", "venue": "Astoria (RSVP for address)"}))

    def test_near_nyc_keeps_new_york_addresses_that_name_other_places(self):
        for loc in ("Austin Street, Forest Hills", "Boston Road, Bronx", "India Street, Greenpoint, Brooklyn",
                    "Paris Theater, Manhattan", "Berlin, East Village, New York", "London Terrace, Chelsea",
                    "Canada House, Midtown", "Bar, in Brooklyn", "Studio, or Bushwick", "Brooklyn, me and you",
                    "The Paris, London, Brooklyn, NY 11201", "Jamaica, Queens", "Kensington, Brooklyn",
                    "263 W 86th St, New York, SC 10024", "Far Rockaway", "Rockaway Beach",
                    "Hell\u2019s Kitchen"):
            self.assertTrue(S._near_nyc({"name": "Pottery", "venue": loc}), loc)
        self.assertTrue(S._near_nyc({"name": "Pottery", "venue": "Paris", "neighborhood": "Chelsea"}))

    def test_near_nyc_rejects_towns_elsewhere(self):
        for loc in ("Rockaway, NJ", "Richmond Hill, Ontario", "Kensington (RSVP for address)", "Kensington, MD",
                    "Brooklyn, OH", "Chelsea, MA 02150, USA", "Brooklyn Bowl, Philadelphia", "Sunset Park, Tampa"):
            self.assertFalse(S._near_nyc({"name": "Pottery", "venue": loc}), loc)
        self.assertFalse(S._near_nyc({"name": "Pottery", "venue": "Soho House", "neighborhood": "London"}))

    def test_neighborhoods_still_match_without_the_data_file(self):
        with mock.patch("builtins.open", side_effect=FileNotFoundError):
            rx = S._build_nyc_hidden_loc_re()
        for name in ("Astoria", "Harlem", "Mott Haven", "Bed-Stuy"):
            self.assertTrue(rx.search(name), name)

    def test_astoria_luma_calendars_seeded(self):
        for cal_id in ("cal-U7KGMwCAA2v4w5g", "cal-6BTpkiNCZaLsB3T", "cal-TBQVZki7Wd086Ah"):
            self.assertIn(cal_id, S.LUMA_CALENDAR_SEEDS)

    def test_discover_reddit_includes_neighborhood_subs_and_partiful_events(self):
        for sub in ("astoria", "ridgewood", "Bushwick", "parkslope", "Harlem"):
            self.assertIn(sub, R.SUBREDDITS)
        self.assertEqual(
            R.lead_for("https://partiful.com/e/7XXZdLt487AVbf1XkGto")[:2],
            ("partiful_event", "7XXZdLt487AVbf1XkGto"),
        )

    def test_every_lead_kind_can_be_reported(self):
        for kind, _, _ in R._PATHS:
            self.assertIn(kind, R._HOW)
            self.assertIn(kind, R._KIND_LABEL)
        leads = R.rank([("https://partiful.com/e/7XXZdLt487AVbf1XkGto", "astoria", "p1", "/r/x", 0)], {})
        self.assertIn("Partiful Event", R.report(leads, 1, 1))

    def test_sweep_neighbourhood_covers_all_nyc_and_maker_studios(self):
        self.assertGreaterEqual(len(SW.AREAS), 240)
        for slug, ring in SW._HAND_DRAWN.items():
            self.assertIn(ring, SW.AREAS[slug], f"{slug} lost its hand-drawn outline")
        for boro in ("manhattan", "brooklyn", "queens", "bronx", "staten-island"):
            self.assertIn(boro, SW.GROUPS)
            self.assertGreater(len(SW.GROUPS[boro]), 10)
        self.assertIn("coworking_space", OSM.KINDS["amenity"])
        self.assertIn("pottery", OSM.KINDS["craft"])
        sigs = SW.signals(['<a href="/collections/workshops">Pottery Classes</a>'])
        self.assertIn("workshops/classes", sigs)

    def test_sweep_uses_every_shape_of_a_neighborhood(self):
        """Neighborhoods come in several shapes (Bushwick, Harlem, Inwood): all of them count."""
        with open(os.path.join(ROOT, "nyc_neighborhoods.json"), encoding="utf-8") as f:
            data = json.load(f)["neighborhoods"]
        for name in ("Bushwick", "Harlem", "Inwood", "Crown Heights"):
            hand = name.lower().replace(" ", "-") in SW._HAND_DRAWN
            self.assertEqual(len(SW.AREAS[name.lower().replace(" ", "-")]), len(data[name]["polygons"]) + hand, name)

    def test_places_picks_those_inside_the_area(self):
        found = [{"name": "In", "lat": 40.7630, "lng": -73.9230}, {"name": "Out", "lat": 40.6700, "lng": -73.9700}]
        self.assertEqual([(p["area"], p["name"]) for p in SW.places("astoria", found)][0], ("astoria", "In"))
        self.assertNotIn("Out", [p["name"] for p in SW.places("astoria", found)])

    def test_interrupted_sweep_does_not_probe_twice(self):
        found = [{"name": n, "website": f"https://{n}.com", "lat": 40.6700, "lng": -73.9700} for n in ("one", "two")]
        calls = []

        def probe(p):
            calls.append(p["name"])
            return {**p, "status": "no calendar"}
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.json")
            done = {**found[0], "area": "prospect-park", "status": "found"}
            SW._save(out + ".progress.json", {SW._key(done): done})
            with mock.patch.object(OSM, "load", return_value=found), mock.patch.object(SW, "probe", probe), \
                    mock.patch.object(SW, "known_coverage", return_value=(set(), set())), \
                    mock.patch.object(SW.checked_sites, "PATH", os.path.join(d, "checked.json")), \
                    mock.patch.object(sys, "argv", ["sweep", "prospect-park", "--out", out]):
                SW.main()
            with open(out) as f:
                self.assertEqual({r["name"]: r["status"] for r in json.load(f)}, {"one": "found", "two": "no calendar"})
            self.assertEqual(calls, ["two"])
            self.assertEqual(sorted(os.listdir(d)), ["checked.json", "o.json"])

    def test_chain_website_is_checked_once(self):
        chain = [{"name": f"Cafe {i}", "website": f"https://www.chain.com/store/{i}"} for i in range(8, 13)]
        own = [{"name": "Own", "website": "https://own.com"}, {"name": "Insta", "website": "https://www.instagram.com/x"}]
        keep, rows = SW._one_per_chain(chain + own)
        self.assertEqual([p["name"] for p in keep], ["Cafe 8", "Own"])
        self.assertEqual(sorted(r["status"] for r in rows), ["no own website"] + ["shared website"] * 4)

    def test_reads_points_and_buildings_from_a_map_file(self):
        def num(n):
            out = b""
            while n > 127:
                out, n = out + bytes([n & 127 | 128]), n >> 7
            return out + bytes([n])

        def msg(field, body):
            return num(field << 3 | 2) + num(len(body)) + body

        def deltas(values):
            steps = [b - a for a, b in zip([0] + values, values)]
            return b"".join(num(s << 1 if s >= 0 else (-s << 1) - 1) for s in steps)

        def units(values):
            return deltas([round(v * 1e7) for v in values])
        strings = ["", "name", "Corner Books", "shop", "books", "Upstate Books", "The Hall", "amenity", "theatre",
                   "website", "hall.org", "Quad Museum", "tourism", "museum"]
        # node 1 is a bookshop, node 2 one in Albany, nodes 10 and 300 two corners of a theatre
        dense = (msg(1, deltas([1, 2, 10, 300])) + msg(8, units([40.70, 42.65, 40.72, 40.74]))
                 + msg(9, units([-73.95, -73.75, -73.99, -73.97])) + msg(10, bytes([1, 2, 3, 4, 0, 1, 5, 3, 4, 0, 0, 0])))
        way = b"\x08\x05" + msg(2, bytes([1, 7, 9])) + msg(3, bytes([6, 8, 10])) + msg(8, deltas([10, 300]))
        relation = b"\x08\x06" + msg(2, bytes([1, 12])) + msg(3, bytes([11, 13])) + msg(9, deltas([5])) + msg(10, b"\x01")
        block = msg(1, b"".join(msg(1, s.encode()) for s in strings)) + b"".join(
            msg(2, g) for g in (msg(2, dense), msg(3, way), msg(4, relation)))
        blob = msg(3, zlib.compress(block))
        head = msg(1, b"OSMData") + b"\x18" + num(len(blob))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.osm.pbf")
            with open(path, "wb") as f:
                f.write(struct.pack(">I", len(head)) + head + blob)
            got = OSM.extract(path)
        self.assertEqual([(p["name"], p["kind"], p["website"], p["lat"], p["lng"]) for p in got], [
            ("Corner Books", "shop=books", "", 40.70, -73.95),
            ("Quad Museum", "tourism=museum", "", 40.73, -73.98),
            ("The Hall", "amenity=theatre", "https://hall.org", 40.73, -73.98)])


if __name__ == "__main__":
    unittest.main()
