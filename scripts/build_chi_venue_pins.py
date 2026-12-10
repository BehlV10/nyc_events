#!/usr/bin/env python3
"""Pin Chicago venues that the scrape lists without coordinates, using OpenStreetMap.

Reads chi_events.json, collects venue names whose events carry no lat/lng, and looks each one up
among named OpenStreetMap places in Chicagoland (the caches scripts/discover_venues.py --city
chicago downloads, plus public libraries). Only a name that matches one place, or several places
within 300 m of each other, is pinned. Writes chi_venue_pins.json ({"pins": {venue: [lat, lng]}}),
which chicago_scrapers applies to events without coordinates.

  python3 scripts/build_chi_venue_pins.py            # refresh pins (keeps existing ones)
"""
import json
import math
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PINS_FILE = os.path.join(ROOT, "chi_venue_pins.json")
EVENTS_FILE = os.path.join(ROOT, "chi_events.json")
CACHE = os.path.join(ROOT, ".cache")
LIBRARY_CACHE = os.path.join(CACHE, "osm_chicago_libraries.json")

_DROP_WORDS = {"the", "chicago", "il", "illinois", "inc", "llc", "and", "of", "at"}


def norm(name):
    """'Hegewisch (Chicago, IL)' -> 'hegewisch'; 'The Hideout' -> 'hideout'."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = s.replace("&", " and ")
    words = [w for w in re.findall(r"[a-z0-9]+", s) if w not in _DROP_WORDS]
    return " ".join(words)


def _km(a, b):
    dlat = math.radians(b[0] - a[0])
    dlng = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371 * math.hypot(dlat, dlng)


def osm_places():
    """{norm(name): [(lat, lng), ...]} from the cached OpenStreetMap downloads."""
    import discover_venues as dv
    dv.configure_city("chicago")
    if not os.path.exists(LIBRARY_CACHE):
        text = dv._overpass_tiled(lambda box: f'[out:json][timeout:120];nwr["amenity"="library"]["name"]({box});out center tags;')
        if text:
            with open(LIBRARY_CACHE, "w", encoding="utf-8") as f:
                f.write(text)
    idx = {}
    for name in sorted(os.listdir(CACHE)):
        if not (name.startswith("osm_chicago_") and name.endswith(".json")):
            continue
        try:
            with open(os.path.join(CACHE, name), encoding="utf-8") as f:
                elements = json.load(f).get("elements") or []
        except (OSError, ValueError):
            continue
        for el in elements:
            tags = el.get("tags") or {}
            lat = el.get("lat") or (el.get("center") or {}).get("lat")
            lng = el.get("lon") or (el.get("center") or {}).get("lon")
            if not (tags.get("name") and lat and lng):
                continue
            keys = {norm(tags["name"])}
            if tags.get("amenity") == "library":   # CPL lists a branch by its bare name ("Legler Regional")
                keys.add(norm(re.sub(r"(?i)\b(branch|public library|library)\b", " ", tags["name"])))
            for k in keys:
                if k:
                    idx.setdefault(k, []).append((round(lat, 5), round(lng, 5)))
    return idx


def pin_for(places):
    """One pin if every place with this name sits within 300 m of the first (a chain doesn't)."""
    first = places[0]
    return list(first) if all(_km(first, p) <= 0.3 for p in places) else None


def main():
    with open(EVENTS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    try:
        with open(PINS_FILE, encoding="utf-8") as f:
            pins = json.load(f).get("pins") or {}
    except (OSError, ValueError):
        pins = {}
    wanted = {}
    for src in data.get("venues") or []:
        for e in src.get("events") or []:
            if e.get("lat") is None and e.get("venue") and e["venue"] not in pins:
                wanted[e["venue"]] = wanted.get(e["venue"], 0) + 1
    idx = osm_places()
    added = 0
    for venue, n in sorted(wanted.items(), key=lambda kv: -kv[1]):
        key = norm(re.sub(r"(?i)\b(branch|public library|library)\b", " ", venue)) if "(Chicago, IL)" in venue else norm(venue)
        if len(key) < 4 or key not in idx:
            continue
        pin = pin_for(idx[key])
        if pin:
            pins[venue] = pin
            added += 1
    with open(PINS_FILE, "w", encoding="utf-8") as f:
        json.dump({"_note": "Venue -> [lat, lng] from OpenStreetMap for venues the Chicago feeds list "
                            "without coordinates. Built by scripts/build_chi_venue_pins.py.",
                   "pins": dict(sorted(pins.items()))}, f, indent=1, ensure_ascii=False)
    print(f"{len(wanted)} venues without coordinates; pinned {added} new ({len(pins)} in all)")


if __name__ == "__main__":
    main()
