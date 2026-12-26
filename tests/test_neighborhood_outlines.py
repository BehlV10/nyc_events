"""The outlines drawn on the neighborhood maps (neighborhood_themes.py)."""
import json
import unittest

import neighborhood_themes as T
import nyc_geo
import venue_pages


def _area(rings):
    return sum(abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1]))) / 2 for r in rings)


class Outlines(unittest.TestCase):
    def test_every_area_keeps_its_size(self):
        with open("nyc_neighborhoods.json", encoding="utf-8") as f:
            raw = json.load(f)["neighborhoods"]
        drawn = T._nta_polys()
        for name, entry in raw.items():
            slug = venue_pages.venue_slug(name)
            real = _area([p[0] for p in entry["polygons"]])
            self.assertLess(abs(_area(drawn[slug]) / real - 1), .05, slug)

    def test_gowanus_corner_belongs_to_carroll_gardens(self):
        x, y = -73.9845, 40.6765
        self.assertEqual(venue_pages.venue_slug(nyc_geo.neighborhood_at(y, x)), "carroll-gardens-cobble-hill-gowanus-red-hook")
        self.assertTrue(any(nyc_geo._in_ring(x, y, r) for r in T.polys_for("carroll-gardens-cobble-hill-gowanus-red-hook")))

    def test_neighbors_still_meet(self):
        drawn = T._nta_polys()
        a, b = ({tuple(p) for r in drawn[s] for p in r} for s in ("park-slope", "carroll-gardens-cobble-hill-gowanus-red-hook"))
        self.assertGreaterEqual(len(a & b), 2)

    def test_a_border_is_the_same_from_both_sides(self):
        shared = [(0, 0), (.1, .203), (.2, .397), (.4, .8), (0, 1)]
        left, right = T._simplify_together([[(-1, 0), *shared, (-1, 1)], [(1, 1), *shared[::-1], (1, 0)]], .01)
        self.assertEqual({tuple(p) for p in left} & {tuple(p) for p in right}, {(0, 0), (.4, .8), (0, 1)})


if __name__ == "__main__":
    unittest.main()
