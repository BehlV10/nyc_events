#!/usr/bin/env python3
"""Build nyc_neighborhoods.json from NYC's 2020 Neighborhood Tabulation Areas (NYC Open Data 9nt8-h7nd,
Dept. of City Planning), for nyc_geo.neighborhood_at.

Names lose their "(North)"/"(Central)" parts so a neighbourhood split in two reads as one ("Crown Heights");
park-only areas that sit inside a neighbourhood take its name (PARK_HOODS). Rings are simplified to about
10 metres and rounded to 5 decimals, which keeps the file small.

  curl -o /tmp/nta.geojson "https://data.cityofnewyork.us/api/geospatial/9nt8-h7nd?method=export&format=GeoJSON"
  python3 scripts/build_neighborhoods.py /tmp/nta.geojson
"""
import json
import os
import re
import sys

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nyc_neighborhoods.json")
TOLERANCE = 0.0001   # degrees, about 10 m

# Areas that are only a park (ntatype 9) but that people place in the neighbourhood around them
PARK_HOODS = {
    "Lincoln Terrace Park": "Crown Heights",
    "Astoria Park": "Astoria",
    "McGuire Fields": "Marine Park",
    "Calvert Vaux Park": "Bath Beach",
    "Dyker Beach Park": "Dyker Heights",
    "Highbridge Park": "Washington Heights",
    "Inwood Hill Park": "Inwood",
    "Rockaway Community Park": "Rockaway",
}


def clean_name(name):
    name = PARK_HOODS.get(name, name)
    name = re.sub(r"\s*\((?:North|South|East|West|Central)\)", "", name)
    return re.sub(r"\s+", " ", name).strip(" -")


def _simplify(pts, tol):
    """Douglas-Peucker on a list of [x, y]."""
    if len(pts) < 3:
        return pts
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    norm = (dx * dx + dy * dy) ** 0.5
    best, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        d = abs(dy * px - dx * py + x1 * y0 - y1 * x0) / norm if norm else ((px - x0) ** 2 + (py - y0) ** 2) ** 0.5
        if d > best:
            best, idx = d, i
    if best <= tol:
        return [pts[0], pts[-1]]
    return _simplify(pts[:idx + 1], tol)[:-1] + _simplify(pts[idx:], tol)


def simplify_ring(ring):
    mid = len(ring) // 2   # split a closed ring so its two ends aren't the same point
    out = _simplify(ring[:mid + 1], TOLERANCE)[:-1] + _simplify(ring[mid:], TOLERANCE)
    out = [[round(x, 5), round(y, 5)] for x, y in out]
    return out if len(out) >= 4 else [[round(x, 5), round(y, 5)] for x, y in ring]


def build(geojson):
    hoods = {}
    for f in geojson["features"]:
        p = f["properties"]
        name = clean_name(p["ntaname"])
        borough = p["boroname"].lower().replace(" ", "_")
        polys = f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon" else [f["geometry"]["coordinates"]]
        entry = hoods.setdefault(name, {"borough": borough, "polygons": []})
        entry["polygons"] += [[simplify_ring(r) for r in poly] for poly in polys]
    return {"_doc": "NYC neighbourhoods: 2020 Neighborhood Tabulation Areas (NYC Open Data 9nt8-h7nd, Dept. of City "
                    "Planning), built by scripts/build_neighborhoods.py. Rings of [lng, lat], 5 decimals.",
            "neighborhoods": dict(sorted(hoods.items()))}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        data = build(json.load(f))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")
    print(f"{len(data['neighborhoods'])} neighbourhoods -> {OUT} ({os.path.getsize(OUT) // 1024} KB)")
