#!/usr/bin/env python3
"""Pull NYC's venues out of a downloaded OpenStreetMap file, for sweep_neighbourhood.py.

Geofabrik publishes New York State as one file, rebuilt daily: the same data Overpass serves, without
asking its volunteer-run servers anything. To refresh (about 500 MB, deletable afterwards):

  curl -L -o /tmp/ny.osm.pbf https://download.geofabrik.de/north-america/us/new-york-latest.osm.pbf
  python3 scripts/osm_places.py /tmp/ny.osm.pbf

Writes .cache/osm_nyc_places.json: every named place of the KINDS below, with its website, address and
position. Data © OpenStreetMap contributors (ODbL). Standard library only.
"""
import argparse
import datetime
import json
import multiprocessing
import os
import re
import struct
import sys
import zlib
from itertools import accumulate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACES_FILE = os.path.join(ROOT, ".cache", "osm_nyc_places.json")
NYC_BOX = (40.47, -74.28, 40.93, -73.68)   # south, west, north, east

KINDS = {
    "amenity": "bar|pub|cafe|restaurant|nightclub|theatre|cinema|arts_centre|library|community_centre|events_venue|"
               "music_venue|social_centre|biergarten|coworking_space|studio",
    "shop": "books|music|games|art|craft|comics|wine|tea|coffee|bicycle|pottery|ceramics|candles|florist|bakery|cheese",
    "tourism": "museum|gallery",
    "leisure": "dance|hackerspace|escape_game",
    "craft": "pottery|ceramics|painter|printmaker|handicraft|brewery|winery|distillery",
    "office": "coworking",
}
_KINDS = {k: set(v.split("|")) for k, v in KINDS.items()}
_KEYS = {k.encode() for k in KINDS}


# ---- the .osm.pbf format (protobuf): https://wiki.openstreetmap.org/wiki/PBF_Format ----

def _varint(buf, i):
    n = shift = 0
    while True:
        b = buf[i]
        i += 1
        n |= (b & 127) << shift
        if b < 128:
            return n, i
        shift += 7


def _fields(buf):
    """(field number, value) pairs of a protobuf message; bytes for length-delimited fields."""
    i, end = 0, len(buf)
    while i < end:
        tag, i = _varint(buf, i)
        kind = tag & 7
        if kind == 0:
            v, i = _varint(buf, i)
        elif kind == 2:
            n, i = _varint(buf, i)
            v, i = buf[i:i + n], i + n
        else:
            n = {1: 8, 5: 4}[kind]
            v, i = buf[i:i + n], i + n
        yield tag >> 3, v


def _packed(buf):
    if buf.isascii():          # every number fits one byte
        return list(buf)
    out, n, shift = [], 0, 0
    for b in buf:
        if b < 128:
            out.append(n | b << shift)
            n = shift = 0
        else:
            n |= (b & 127) << shift
            shift += 7
    return out


def _deltas(buf):
    """A packed list of zigzag differences, summed back into the values."""
    return list(accumulate((n >> 1) ^ -(n & 1) for n in _packed(buf)))


def _blobs(path):
    """(offset, size) of each data block."""
    out = []
    with open(path, "rb") as f:
        while head := f.read(4):
            info = dict(_fields(f.read(struct.unpack(">I", head)[0])))
            if info[1] == b"OSMData":
                out.append((f.tell(), info[3]))
            f.seek(info[3], 1)
    return out


def _block(path, blob):
    """(strings, groups, position scale) of one data block."""
    with open(path, "rb") as f:
        f.seek(blob[0])
        data = dict(_fields(f.read(blob[1])))
    if 1 not in data and 3 not in data:
        raise ValueError("this .osm.pbf uses a compression other than zlib")
    strings, groups, scale = [], [], {17: 100, 19: 0, 20: 0}
    for k, v in _fields(data[1] if 1 in data else zlib.decompress(data[3])):
        if k == 1:
            strings = [s for _, s in _fields(v)]
        elif k == 2:
            groups.append(v)
        elif k in scale:
            scale[k] = v
    return strings, groups, scale


def _wanted(tags):
    return bool(tags.get("name", "").strip()) and any(tags.get(k) in v for k, v in _KINDS.items())


def _tags(strings, pairs):
    return {strings[k].decode("utf-8", "replace"): strings[v].decode("utf-8", "replace") for k, v in pairs}


def _in_box(lat, lng):
    return NYC_BOX[0] <= lat <= NYC_BOX[2] and NYC_BOX[1] <= lng <= NYC_BOX[3]


def _positions(dense, scale):
    return ([1e-9 * (scale[19] + scale[17] * n) for n in _deltas(dense[8])],
            [1e-9 * (scale[20] + scale[17] * n) for n in _deltas(dense[9])])


def _find(job):
    """The wanted places of one block: [(lat, lng, tags)], [(tags, node ids)], [(tags, way ids, node ids)]."""
    path, blob = job
    strings, groups, scale = _block(path, blob)
    keys = {i for i, s in enumerate(strings) if s in _KEYS}
    points, ways, relations = [], [], []
    if not keys:
        return points, ways, relations
    for group in groups:
        for kind, buf in _fields(group):
            if kind == 1:
                raise ValueError("this .osm.pbf stores nodes one by one, which this reader doesn't know")
            if kind == 2:
                dense = dict(_fields(buf))
                kv = _packed(dense.get(10, b""))
                if keys.isdisjoint(kv):
                    continue
                lats, lngs = _positions(dense, scale)
                i = 0
                for lat, lng in zip(lats, lngs):
                    end = kv.index(0, i)
                    if end > i and _in_box(lat, lng) and not keys.isdisjoint(kv[i:end:2]):
                        tags = _tags(strings, zip(kv[i:end:2], kv[i + 1:end:2]))
                        if _wanted(tags):
                            points.append((lat, lng, tags))
                    i = end + 1
            elif kind in (3, 4):
                item = dict(_fields(buf))
                ks = _packed(item.get(2, b""))
                if keys.isdisjoint(ks):
                    continue
                tags = _tags(strings, zip(ks, _packed(item[3])))
                if not _wanted(tags):
                    continue
                if kind == 3:
                    ways.append((tags, _deltas(item.get(8, b""))))
                else:
                    members = list(zip(_deltas(item.get(9, b"")), _packed(item.get(10, b""))))
                    relations.append((tags, [m for m, t in members if t == 1], [m for m, t in members if t == 0]))
    return points, ways, relations


_need = frozenset()


def _set_need(ids):
    global _need
    _need = frozenset(ids)


def _way_nodes(job):
    """{way id: node ids} for the needed ways in one block."""
    out = {}
    for group in _block(*job)[1]:
        for kind, buf in _fields(group):
            if kind == 3:
                item = dict(_fields(buf))
                if item[1] in _need:
                    out[item[1]] = _deltas(item.get(8, b""))
    return out


def _node_positions(job):
    """{node id: (lat, lng)} for the needed nodes in one block."""
    out = {}
    _, groups, scale = _block(*job)
    for group in groups:
        for kind, buf in _fields(group):
            if kind == 2:
                dense = dict(_fields(buf))
                ids = _deltas(dense[1])
                if not _need.isdisjoint(ids):
                    lats, lngs = _positions(dense, scale)
                    out.update((n, p) for n, p in zip(ids, zip(lats, lngs)) if n in _need)
    return out


def _lookup(jobs, read, ids, workers):
    found = {}
    if ids:
        with multiprocessing.Pool(workers, _set_need, (ids,)) as pool:
            for part in pool.imap_unordered(read, jobs, 16):
                found.update(part)
    return found


def _place(lat, lng, tags):
    site = tags.get("website") or tags.get("contact:website") or tags.get("url") or ""
    if site and not site.startswith("http"):
        site = "https://" + site
    return {"name": tags["name"].strip(), "kind": next(f"{k}={tags[k]}" for k in _KINDS if tags.get(k) in _KINDS[k]),
            "website": site,
            "address": " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x),
            "lat": round(lat, 6), "lng": round(lng, 6), "instagram": tags.get("contact:instagram") or ""}


def extract(path, workers=1):
    """Every wanted place in the file, inside NYC_BOX. A building sits at the middle of its outline."""
    jobs = [(path, blob) for blob in _blobs(path)]
    points, ways, relations = [], [], []
    with multiprocessing.Pool(workers) as pool:
        for p, w, r in pool.imap_unordered(_find, jobs, 16):
            points += p
            ways += w
            relations += r
    way_nodes = _lookup(jobs, _way_nodes, {w for _, ws, _ in relations for w in ws}, workers)
    shapes = ways + [(tags, nodes + [n for w in ws for n in way_nodes.get(w, [])]) for tags, ws, nodes in relations]
    where = _lookup(jobs, _node_positions, {n for _, nodes in shapes for n in nodes}, workers)
    for tags, nodes in shapes:
        spots = [where[n] for n in nodes if n in where]
        if spots:
            lats, lngs = zip(*spots)
            lat, lng = (min(lats) + max(lats)) / 2, (min(lngs) + max(lngs)) / 2
            if _in_box(lat, lng):
                points.append((lat, lng, tags))
    return sorted((_place(*p) for p in points), key=lambda p: (p["name"], p["lat"], p["lng"]))


def load(path=PLACES_FILE):
    """The saved places, with a note when they're getting old."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"No {path}. Make it from a downloaded map file: see the top of scripts/osm_places.py.")
    age = (datetime.date.today() - datetime.date.fromisoformat(data["map_date"])).days
    if age > 90:
        print(f"The map data is {age} days old; scripts/osm_places.py says how to refresh it.", file=sys.stderr)
    return data["places"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("--out", default=PLACES_FILE)
    ap.add_argument("--map-date", help="YYYY-MM-DD; read from a dated file name, else today")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = ap.parse_args()
    m = re.search(r"-(\d\d)(\d\d)(\d\d)\.osm\.pbf$", args.pbf)
    day = args.map_date or (f"20{m[1]}-{m[2]}-{m[3]}" if m else datetime.date.today().isoformat())
    found = extract(args.pbf, args.workers)
    if not found:
        raise SystemExit("No NYC places in that file; nothing written.")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"map_date": datetime.date.fromisoformat(day).isoformat(), "places": found}, f, ensure_ascii=False)
    os.replace(args.out + ".tmp", args.out)
    print(f"{len(found)} places, {sum(bool(p['website']) for p in found)} with a website -> {args.out}")


if __name__ == "__main__":
    main()
