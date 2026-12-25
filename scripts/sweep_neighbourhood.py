#!/usr/bin/env python3
"""Sweep a neighbourhood for every place that might post events, and check each one's website.

discover_venues.py starts from venues the aggregators already list, so a bar or bookshop that never
shows up on Eventbrite, Luma or AllEvents stays invisible to it. This starts from the map instead:

  1. Places: every bar, pub, cafe, restaurant, nightclub, theatre, cinema, arts centre, gallery,
     museum, library, community centre, bookshop and record shop inside the neighbourhood's
     outline in OpenStreetMap, with the website OSM has for it. Read from .cache/osm_nyc_places.json,
     which scripts/osm_places.py makes from a downloaded map file: nothing is asked of Overpass.
  2. Covered: a place whose website domain (or name) a source already reads is marked covered.
  3. Probe: the rest go through discover_venues.candidates() (embedded ticket widgets, the
     WordPress Events Calendar, Squarespace, JSON-LD, iCal, plain-HTML calendars) plus a few
     signals it doesn't follow: Google Calendar embeds (read as iCal), Luma, Viewcy, Instagram.
     A site that gave nothing last time is left alone until it is due again: see checked_sites.py.
  4. Report: JSON with one row per place: covered / found (engine, url, upcoming count, sample) /
     signals only / no calendar / no website / refused / unreachable / checked before / set aside. Nothing is added to the scrape:
     hits go into discovered_sources.json by hand after a look.

usage:
  python3 scripts/sweep_neighbourhood.py crown-heights --out /tmp/ch.json
  python3 scripts/sweep_neighbourhood.py queens --out /tmp/queens.json --workers 6

Probed websites are kept in OUT.progress.json until the sweep is done, so running the same command
again after an interruption carries on from there. What a sweep learns goes into checked_sites.json: commit it.
"""
import argparse
import concurrent.futures
import json
import os
import re
import sys
from urllib.parse import quote, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checked_sites  # noqa: E402
import discover_venues as dv  # noqa: E402
import osm_places  # noqa: E402

# Rough outlines, (lat, lng) going round. Generous at the edges: the roundup's own venue filter
# decides what's in a post; this only decides which websites get checked. An area is a list of outlines:
# the hand-drawn one here, if any, plus the neighborhood's own shapes from nyc_neighborhoods.json.
_HAND_DRAWN = {
    "prospect-heights": [(40.6846, -73.9780), (40.6740, -73.9703), (40.6716, -73.9636), (40.6829, -73.9634)],
    "prospect-park": [(40.6740, -73.9703), (40.6612, -73.9800), (40.6508, -73.9730), (40.6530, -73.9615),
                      (40.6628, -73.9610), (40.6716, -73.9636)],
    "crown-heights": [(40.6829, -73.9634), (40.6628, -73.9610), (40.6627, -73.9205), (40.6790, -73.9205)],
    "east-village": [(40.7246, -73.9926), (40.7337, -73.9876), (40.7306, -73.9740), (40.7195, -73.9770)],
    "astoria": [(40.7560, -73.9330), (40.7700, -73.9400), (40.7860, -73.9230), (40.7790, -73.9020),
                (40.7570, -73.9050)],
    "lic-sunnyside": [(40.7390, -73.9600), (40.7560, -73.9560), (40.7560, -73.9100), (40.7390, -73.9100)],
    "ridgewood": [(40.6960, -73.9180), (40.7130, -73.9150), (40.7130, -73.8880), (40.6960, -73.8900)],
    "bushwick": [(40.6850, -73.9400), (40.7080, -73.9360), (40.7080, -73.9050), (40.6850, -73.9050)],
    "greenpoint": [(40.7190, -73.9630), (40.7380, -73.9600), (40.7380, -73.9360), (40.7190, -73.9380)],
    "park-slope": [(40.6600, -73.9920), (40.6820, -73.9880), (40.6820, -73.9680), (40.6600, -73.9720)],
    "harlem": [(40.7980, -73.9640), (40.8240, -73.9580), (40.8240, -73.9320), (40.7980, -73.9320)],
    "bed-stuy": [(40.6780, -73.9580), (40.6960, -73.9580), (40.6960, -73.9220), (40.6780, -73.9220)],
}


def _load_areas():
    """({slug: [outline, ...]}, {borough: [slug, ...]}) for every neighborhood in nyc_neighborhoods.json."""
    areas = {slug: [ring] for slug, ring in _HAND_DRAWN.items()}
    boroughs = {}
    with open(os.path.join(ROOT, "nyc_neighborhoods.json"), encoding="utf-8") as f:
        neighborhoods = json.load(f)["neighborhoods"]
    for name, info in neighborhoods.items():
        shapes = [[(p[1], p[0]) for p in poly[0]] for poly in info.get("polygons") or [] if poly]
        if shapes:
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            areas.setdefault(slug, []).extend(shapes)
            boroughs.setdefault(info["borough"].replace("_", "-"), []).append(slug)
    return areas, boroughs


AREAS, _BOROUGHS = _load_areas()
GROUPS = {"all": sorted(AREAS), "prospect-heights+park": ["prospect-heights", "prospect-park"],
          **{b: sorted(slugs) for b, slugs in _BOROUGHS.items()}}

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

_GCAL = re.compile(r"calendar\.google\.com/calendar/(?:u/\d+/)?embed\?[^\"'<> ]*?src=([^&\"'<> ]+)")
_LUMA = re.compile(r"https?://(?:lu\.ma|luma\.com)/(?!e/|event/|discover|signin|create|home|ios|android|privacy|terms)([A-Za-z0-9_-]{3,})")
_VIEWCY = re.compile(r"viewcy\.com/([a-z0-9_]+)(?:[\"'/?]|$)")
_INSTAGRAM = re.compile(r"instagram\.com/([A-Za-z0-9_.]+)/?[\"'?]")
_SIGNALS = {
    "partiful": re.compile(r"partiful\.com/"),
    "posh": re.compile(r"posh\.vip/"),
    "dice": re.compile(r"dice\.fm/"),
    "resident advisor": re.compile(r"ra\.co/(?:events|clubs)/"),
    "eventbrite": re.compile(r"eventbrite\.com/"),
    "tock/resy events": re.compile(r"exploretock\.com/[^\"']+/event|resy\.com/[^\"']*events"),
    "bandsintown widget": re.compile(r"widget\.bandsintown\.com|bandsintown\.com/a/"),
    "songkick widget": re.compile(r"songkick\.com/(?:venues|artists)/"),
    "timely": re.compile(r"time\.ly/|timely\.fun"),
    "tockify": re.compile(r"tockify\.com/"),
    "eventbrite embed": re.compile(r"eventbrite\.com/static/widgets"),
    "workshops/classes": re.compile(
        r"(?i)(?:href=[\"'][^\"']*(?:/workshops|/classes|/collections/[^\"']*(?:class|workshop))|"
        r"acuityscheduling\.com|bookeo\.com|hisawyer\.com|coursehorse\.com)"
    ),
}


def _inside(lat, lng, ring):
    hit = False
    for (y1, x1), (y2, x2) in zip(ring, ring[-1:] + ring[:-1]):
        if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def places(area, found):
    """Those of found (osm_places.load()) inside the area."""
    out = []
    for ring in AREAS[area]:
        lats, lngs = zip(*ring)
        s, n, w, e = min(lats), max(lats), min(lngs), max(lngs)
        out += [p for p in found if s <= p["lat"] <= n and w <= p["lng"] <= e and _inside(p["lat"], p["lng"], ring)]
    return [{"area": area, **p} for p in out]


def known_coverage():
    """(domains, names) the scrape already reads directly."""
    import scrapers
    domains, names = set(), set()
    srcs = list(scrapers._ALL_VENUES) + list(scrapers.load_discovered_sources())
    for s in srcs:
        d = dv._domain(s.get("url") or "")
        if d and not dv._skip_domain(d):
            domains.add(dv._base_domain(d))
        for k in ("name",):
            n = re.sub(r"\s*\((?:own calendar|.*?)\)\s*$", "", s.get(k) or "")
            if n:
                names.add(dv.norm(n))
        kw = s.get("kwargs") or {}
        if kw.get("venue"):
            names.add(dv.norm(kw["venue"]))
    try:
        with open(scrapers.EVENTBRITE_ORGANIZERS_FILE) as f:
            for r in json.load(f).get("sources", []):
                names.add(dv.norm(re.sub(r"\s*\(.*\)$", "", r.get("name") or "")))
    except (OSError, ValueError):
        pass
    return domains, names


def signals(texts):
    out = {}
    joined = "\n".join(texts)
    cals = sorted({quote(re.sub(r"%40", "@", m), safe="@.") for m in _GCAL.findall(joined)})
    if cals:
        out["google calendar"] = [f"https://calendar.google.com/calendar/ical/{c.replace('@', '%40')}/public/basic.ics" for c in cals]
    for label, rx in (("luma", _LUMA), ("viewcy", _VIEWCY), ("instagram", _INSTAGRAM)):
        hits = sorted(set(rx.findall(joined)) - {"p", "explore", "accounts", "reel", "share", "sharer"})
        if hits:
            out[label] = hits[:3]
    for label, rx in _SIGNALS.items():
        if rx.search(joined):
            out[label] = True
    return out


def probe(place):
    row = dict(place)
    site = place["website"]
    seen = []
    try:
        cands = dv.candidates(site, UA, seen_pages=seen)
    except Exception as ex:  # one broken site never stops the sweep
        row.update(status="unreachable", error=f"{type(ex).__name__}")
        return row
    if not seen:
        row.update(status=checked_sites.outcome(site, False))
        return row
    sig = signals(seen)
    engines = dv._engines()
    cand = {"name": place["name"]}
    for url in sig.get("google calendar", []):
        cands.insert(0, ("ical", url, {}))
    for key, url, extra in cands:
        if key not in engines:
            continue
        try:
            found = dv._upcoming(engines[key](url, UA, **dv._kwargs(key, cand, extra)))
        except Exception:
            continue
        if found:
            found.sort(key=lambda e: e.get("date") or "")
            row.update(status="found", engine=key, url=url, kwargs=dv._kwargs(key, cand, extra), upcoming=len(found),
                       sample=[f"{e.get('date', '')[:16]} {e.get('name', '')[:60]}" for e in found[:5]])
            break
    else:
        result = checked_sites.outcome(site, True, bool(sig))
        row["status"] = "signals" if result == "links only" else result
    if sig:
        row["signals"] = sig
    row["outbound"] = dv.outbound(seen)
    return row


def _key(p):
    return f"{dv.norm(p['name'])}|{round(p['lat'] or 0, 3)}|{round(p['lng'] or 0, 3)}|{p['website']}"


def _load_probed(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def _save(path, data):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(path + ".tmp", path)


MAX_PER_SITE = 3      # a website more places than this share is a chain or a library system: look once


def _one_per_chain(todo):
    """(places to probe, rows for the rest): a chain's site is probed for one of its places only."""
    by_site = {}
    for p in todo:
        by_site.setdefault(dv._domain(p["website"]), []).append(p)
    keep, rows = [], []
    for site, group in by_site.items():
        if dv._skip_domain(site):      # Instagram, Facebook and the like
            rows += [{**p, "status": "no own website"} for p in group]
        elif len(group) > MAX_PER_SITE:
            first = min(group, key=lambda p: len(p["website"]))
            keep.append(first)
            rows += [{**p, "status": "shared website", "checked_as": first["name"]} for p in group if p is not first]
        else:
            keep += group
    return keep, rows


def set_aside():
    """Domains excluded by hand or waiting for a decision in discovered_sources.json."""
    d = dv.load_discovered()
    found = {dv._domain(r.get("from_website") or r.get("url")) for k in ("excluded", "pending") for r in d[k]}
    return {x for x in found if x and not dv._skip_domain(x)}


def _leave_alone(todo, checked, aside, recheck=False):
    """(places to probe, rows for the sites that were set aside by hand or, unless recheck, looked at lately)"""
    keep, rows = [], []
    for p in todo:
        last = None if recheck else checked.not_due(p["website"])
        if dv._domain(p["website"]) in aside:
            rows.append({**p, "status": "set aside"})
        elif last:
            rows.append({**p, "status": "checked before", "last": last, "next_look": checked.next_look(last).isoformat()})
        else:
            keep.append(p)
    return keep, rows


_RESULT = {"signals": "links only", "found": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("area", choices=sorted(AREAS) + sorted(GROUPS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--recheck", action="store_true", help="look again at sites checked lately")
    args = ap.parse_args()
    areas = GROUPS.get(args.area, [args.area])
    progress_path = args.out + ".progress.json"
    probed = _load_probed(progress_path)
    found = osm_places.load()
    allp, seen_keys = [], set()
    for a in areas:
        for p in places(a, found):
            key = (dv.norm(p["name"]), round(p["lat"] or 0, 3), round(p["lng"] or 0, 3))
            if key not in seen_keys:
                seen_keys.add(key)
                allp.append(p)
    domains, names = known_coverage()
    rows, todo = [], []
    for p in allp:
        d = dv._base_domain(dv._domain(p["website"])) if p["website"] else ""
        if (d and d in domains) or dv.norm(p["name"]) in names:
            rows.append({**p, "status": "covered"})
        elif not p["website"]:
            rows.append({**p, "status": "no website"})
        else:
            todo.append(p)
    todo, shared = _one_per_chain(todo)
    rows += shared + [probed[_key(p)] for p in todo if _key(p) in probed]
    looked = [probed[_key(p)] for p in todo if _key(p) in probed]
    todo = [p for p in todo if _key(p) not in probed]
    checked = checked_sites.CheckedSites()
    todo, left = _leave_alone(todo, checked, set_aside(), args.recheck)
    rows += left
    print(f"{len(allp)} places: {len(rows)} need no check or have had one, probing {len(todo)}", file=sys.stderr)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for i, row in enumerate(pool.map(probe, todo), 1):
            rows.append(row)
            looked.append(row)
            probed[_key(row)] = row
            if i % 20 == 0:
                _save(progress_path, probed)
                print(f"  probed {i}/{len(todo)}", file=sys.stderr)
    rows.sort(key=lambda r: (r["area"], r["status"], r["name"].lower()))
    _save(args.out, rows)
    checked.record_all((r["website"], _RESULT.get(r["status"], r["status"])) for r in looked)
    checked.save()
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(json.dumps(counts), file=sys.stderr)
    if os.path.exists(progress_path):
        os.remove(progress_path)


if __name__ == "__main__":
    main()
