#!/usr/bin/env python3
"""Check the hand-entered venue pins (venues_geo.py) against the city's own address list (NYC Planning's GeoSearch).

    python scripts/check_venue_coords.py             # pins more than 60 m from their address, from the saved answers
    python scripts/check_venue_coords.py --refresh   # look every address up again first (about a minute) and save
                                                     # tests/fixtures/venue_addresses.json for the offline test

After adding a venue or changing an address, run it with --refresh. scripts/audit_venue_pins.py is the other half: it
finds pins the feeds disagree with (a venue that moved).
"""
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import nyc_geo  # noqa: E402
import venues_geo  # noqa: E402

SNAPSHOT = os.path.join(ROOT, "tests", "fixtures", "venue_addresses.json")
# Parks, campuses and other large sites: the street address is a gate or an office, our pin is the place itself
NOT_AT_ITS_ADDRESS = {
    "Brooklyn Bridge Park", "Woodside-Sunnyside Runners", "Fort Tryon Park", "Prospect Park Boathouse", "Bronx Zoo",
    "Queens County Farm Museum", "Tech Incubator at Queens College", "Socrates Sculpture Park", "Forest Hills Stadium",
    "New York Botanical Garden", "Brooklyn Navy Yard (Duggal Greenhouse)", "Thomas Jefferson Park", "Brookfield Place",
    "Conference House Park", "Hudson River Park (Pier 76)", "Marsha P. Johnson State Park",
    "College of Mount Saint Vincent",
    "Lehman College Art Gallery",   # in the Fine Arts building, inside the campus
}


def curated():
    """Every (lat, lng, neighborhood, address, name) in the hand-entered tables."""
    return [*venues_geo.VENUE_COORDINATES.values(), *(pin for _needle, pin in venues_geo.VENUE_RULES)]


def question(address):
    """What to ask GeoSearch for a table address, always naming a borough; None when it isn't an NYC street address."""
    m = nyc_geo._ADDR_RE.search(address)
    if not m or nyc_geo.outside_nyc_text(address):
        return None
    borough = nyc_geo.zip_borough(address) or venues_geo._named_borough(address.lower())
    if not borough and re.search(r"new york", address, re.I):
        borough = "manhattan"
    return f"{m.group(1)} {m.group(2)}, {borough.replace('_', ' ')}" if borough else None


def refresh():
    import requests
    session = requests.Session()

    def look(address):
        q = question(address)
        hit = nyc_geo.geocode(q, session=session, timeout=30) if q else None
        return address, list(hit[:2]) if hit and hit[2].replace("_", " ") == q.rsplit(", ", 1)[1] else None

    addresses = sorted({pin[3] for pin in curated()})
    with ThreadPoolExecutor(4) as pool:
        saved = dict(pool.map(look, addresses))
    with open(SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=0, ensure_ascii=False)
        f.write("\n")
    print(f"{len(saved)} addresses, {sum(bool(p) for p in saved.values())} in the city's list")


def off_their_address(meters):
    """[(distance, name, address)] of the pins further than `meters` from the city's point for their address."""
    with open(SNAPSHOT, encoding="utf-8") as f:
        saved = json.load(f)
    rows = set()
    for lat, lng, _hood, address, name in curated():
        at = saved.get(address)
        if at and name not in NOT_AT_ITS_ADDRESS:
            d = round(venues_geo._km(lat, lng, *at) * 1000)
            if d > meters:
                rows.add((d, name, address))
    return sorted(rows, reverse=True)


if __name__ == "__main__":
    if "--refresh" in sys.argv:
        refresh()
    for d, name, address in off_their_address(60):
        print(f"{d:>6} m  {name}  ({address})")
