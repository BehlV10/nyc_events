#!/usr/bin/env python3
"""Sweep a neighbourhood for every place that might post events, and check each one's website.

discover_venues.py starts from venues the aggregators already list, so a bar or bookshop that never
shows up on Eventbrite, Luma or AllEvents stays invisible to it. This starts from the map instead:

  1. Places: every bar, pub, cafe, restaurant, nightclub, theatre, cinema, arts centre, gallery,
     museum, library, community centre, bookshop and record shop inside the neighbourhood's
     outline in OpenStreetMap, with the website OSM has for it.
  2. Covered: a place whose website domain (or name) a source already reads is marked covered.
  3. Probe: the rest go through discover_venues.candidates() (embedded ticket widgets, the
     WordPress Events Calendar, Squarespace, JSON-LD, iCal, plain-HTML calendars) plus a few
     signals it doesn't follow: Google Calendar embeds (read as iCal), Luma, Viewcy, Instagram.
  4. Report: JSON with one row per place: covered / found (engine, url, upcoming count, sample) /
     signals only / no calendar / no website / unreachable. Nothing is added to the scrape:
     hits go into discovered_sources.json by hand after a look.

usage:
  python3 scripts/sweep_neighbourhood.py crown-heights --out /tmp/ch.json
  python3 scripts/sweep_neighbourhood.py all --out /tmp/sweep.json --workers 6
"""
import argparse
import concurrent.futures
import json
import os
import re
import sys
from urllib.parse import quote, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import discover_venues as dv  # noqa: E402

# Rough outlines, (lat, lng) going round. Generous at the edges: the roundup's own venue filter
# decides what's in a post; this only decides which websites get checked.
AREAS = {
    "prospect-heights": [(40.6846, -73.9780), (40.6740, -73.9703), (40.6716, -73.9636), (40.6829, -73.9634)],
    "prospect-park": [(40.6740, -73.9703), (40.6612, -73.9800), (40.6508, -73.9730), (40.6530, -73.9615),
                      (40.6628, -73.9610), (40.6716, -73.9636)],
    "crown-heights": [(40.6829, -73.9634), (40.6628, -73.9610), (40.6627, -73.9205), (40.6790, -73.9205)],
    "east-village": [(40.7246, -73.9926), (40.7337, -73.9876), (40.7306, -73.9740), (40.7195, -73.9770)],
    "astoria": [(40.7560, -73.9330), (40.7700, -73.9400), (40.7860, -73.9230), (40.7790, -73.9020),
                (40.7570, -73.9050)],
    "lic-sunnyside": [(40.7390, -73.9600), (40.7560, -73.9560), (40.7560, -73.9100), (40.7390, -73.9100)],
    "bed-stuy": [(40.6780, -73.9580), (40.6960, -73.9580), (40.6960, -73.9220), (40.6780, -73.9220)],
}


def _load_all_nyc_areas():
    """Load all 243 NYC neighborhood polygons from nyc_neighborhoods.json as (lat, lng) rings."""
    nb_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nyc_neighborhoods.json")
    borough_groups = {}
    try:
        with open(nb_path, encoding="utf-8") as f:
            neighborhoods = json.load(f).get("neighborhoods") or {}
    except (OSError, ValueError):
        return borough_groups
    for name, info in neighborhoods.items():
        polys = info.get("polygons") or []
        if not polys:
            continue
        # Pick the largest exterior ring and decimate to <= 40 vertices so Overpass poly queries stay fast
        ring = max((p[0] for p in polys if p and p[0]), key=len, default=[])
        if len(ring) < 3:
            continue
        if len(ring) > 40:
            step = max(1, len(ring) // 40)
            ring = ring[::step]
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if slug and slug not in AREAS:
            AREAS[slug] = [(round(pt[1], 5), round(pt[0], 5)) for pt in ring]
        boro = (info.get("borough") or "").replace("_", "-")
        if boro and slug:
            borough_groups.setdefault(boro, []).append(slug)
    return borough_groups


_BOROUGH_GROUPS = _load_all_nyc_areas()
GROUPS = {
    "all": sorted(AREAS),
    "prospect-heights+park": ["prospect-heights", "prospect-park"],
    **{b: sorted(set(slugs)) for b, slugs in _BOROUGH_GROUPS.items()},
}

AMENITY = "bar|pub|cafe|restaurant|nightclub|theatre|cinema|arts_centre|library|community_centre|events_venue|music_venue|social_centre|biergarten|coworking_space|studio"
SHOP = "books|music|games|art|craft|comics|wine|tea|coffee|bicycle|pottery|ceramics|candles|florist|bakery|cheese"
TOURISM = "museum|gallery"
LEISURE = "dance|hackerspace|escape_game"
CRAFT = "pottery|ceramics|painter|printmaker|handicraft|brewery|winery|distillery"
OFFICE = "coworking"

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


def overpass_query(poly):
    p = " ".join(f"{lat} {lng}" for lat, lng in poly)
    parts = [f'nwr["amenity"~"^({AMENITY})$"](poly:"{p}");', f'nwr["shop"~"^({SHOP})$"](poly:"{p}");',
             f'nwr["tourism"~"^({TOURISM})$"](poly:"{p}");', f'nwr["leisure"~"^({LEISURE})$"](poly:"{p}");',
             f'nwr["craft"~"^({CRAFT})$"](poly:"{p}");', f'nwr["office"~"^({OFFICE})$"](poly:"{p}");']
    return "[out:json][timeout:120];(" + "".join(parts) + ");out center tags;"


def places(area):
    text = dv._overpass(overpass_query(AREAS[area]))   # overpass_client waits and backs off itself
    if not text:
        raise SystemExit(f"Overpass gave no answer for {area}")
    out = []
    for el in json.loads(text).get("elements", []):
        t = el.get("tags") or {}
        name = (t.get("name") or "").strip()
        if not name:
            continue
        kind = next((f"{k}={t[k]}" for k in ("amenity", "shop", "tourism", "leisure", "craft", "office") if k in t), "")
        site = t.get("website") or t.get("contact:website") or t.get("url") or ""
        if site and not site.startswith("http"):
            site = "https://" + site
        addr = " ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street")) if x)
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        out.append({"area": area, "name": name, "kind": kind, "website": site, "address": addr,
                    "lat": lat, "lng": lng, "instagram": t.get("contact:instagram") or ""})
    return out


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
        row.update(status="unreachable")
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
        row["status"] = "signals" if sig else "no calendar"
    if sig:
        row["signals"] = sig
    row["outbound"] = dv.outbound(seen)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("area", choices=sorted(AREAS) + sorted(GROUPS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    areas = GROUPS.get(args.area, [args.area])
    allp, seen_keys = [], set()
    for a in areas:
        for p in places(a):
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
    print(f"{len(allp)} places: {len(rows)} covered or without a website, probing {len(todo)}", file=sys.stderr)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for i, row in enumerate(pool.map(probe, todo), 1):
            rows.append(row)
            if i % 20 == 0:
                print(f"  probed {i}/{len(todo)}", file=sys.stderr)
    rows.sort(key=lambda r: (r["area"], r["status"], r["name"].lower()))
    with open(args.out, "w") as f:
        json.dump(rows, f, indent=1, ensure_ascii=False)
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(json.dumps(counts), file=sys.stderr)


if __name__ == "__main__":
    main()
