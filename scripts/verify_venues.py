"""Check each venue's address once, and pin the ones that check out.

Reads a scraped events.json. For every venue name it hasn't checked yet it takes the street addresses the listings
give, and looks for evidence that doesn't come from the same listing:
  - a public register has that name at that address: NYC restaurant inspections, NYC facilities (parks, libraries,
    theaters, museums...), New York State liquor licenses;
  - the venue's own calendar gives it, or two feeds that don't copy each other give the same street number;
  - with --look-up, OpenStreetMap has a place of that name there (one request a second, so it takes a while once).
A venue nobody gives an address for is pinned when exactly one place has exactly that name, of two telling words or more.

Verified venues go into venue_pins.json, which venues_geo.py reads. Every venue checked, verified or not, goes into
venue_checks.json with the reason, and is skipped from then on; it is checked again only when the listings give it an
address they didn't give before, or with --recheck NAME. A wrong pin is worse than none, so a name found at several
places (a chain, "Parish Hall") is never pinned by name: its listings keep their own addresses.

The registers are downloaded once into --registers DIR and reused from there; they are not part of the repository.

usage:
  python3 scripts/verify_venues.py events.json --registers DIR [--look-up] [--dry-run] [--recheck NAME ...]
"""
import argparse
import collections
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
import geocode_venues as gv  # noqa: E402
import nyc_geo  # noqa: E402
import template as T  # noqa: E402
import venues_geo  # noqa: E402

CHECKS_FILE = os.path.join(ROOT, "venue_checks.json")
UA = "venue-pins/1.0"
REGISTERS = {
    "restaurant inspections": ("dohmh.json", "https://data.cityofnewyork.us/resource/43nn-pn8j.json",
                               {"$select": "distinct camis,dba,boro,building,street,zipcode,latitude,longitude", "$limit": 60000}),
    "city facilities": ("facdb.json", "https://data.cityofnewyork.us/resource/ji82-xba5.json",
                        {"$select": "facname,addressnum,streetname,address,boro,zipcode,latitude,longitude,factype,facgroup", "$limit": 60000}),
    "liquor licenses": ("sla.json", "https://data.ny.gov/resource/9s3h-dpkz.json", {"$limit": 80000}),
}
SAME_PLACE_KM = 0.2
# Feeds that agree on an address can still have it geocoded wrong ("162 Bedford Ave, Long Island City" went to Staten Island)
WRONG_GEOCODE_KM = 1
# Words that don't tell one venue from another
GENERIC = set("the a an of and at in on for by nyc new york ny city brooklyn queens bronx manhattan staten island bar cafe coffee restaurant "
              "lounge club grill pub kitchen house hall room studio studios center centre theater theatre church school park library gallery "
              "space inc llc corp ltd co company st saint street avenue ave community parish main stage rooftop hotel building office "
              "gym garden playground museum west east north south upper lower midtown downtown united states municipal senior recreation".split())
NOT_PUBLIC_RE = re.compile(r"'s (?:place|home|house|apartment|apt)\b|\brsvp\b|\bsecret\b|\bprivate\b|\btb[ad]\b|to be (?:determined|announced)|"
                           r"\bonline\b|\bvirtual\b|\bzoom\b|address (?:found|sent|provided)|\bvarious\b|\bmultiple\b", re.I)

HOODS = {part.strip().lower() for name in nyc_geo.neighborhood_boroughs() for part in re.split(r"[-()]", name) if len(part.strip()) > 3}


def key_of(venue):
    return re.sub(r"\s+", " ", venue.split("(")[0]).strip(" ,-–|").lower()


def words(name):
    s = T._fold(name).replace("'", "").replace("’", "").replace("&", " and ")
    return tuple(w for w in re.findall(r"[a-z0-9]+", s) if w not in ("the", "and", "inc", "llc", "corp", "ltd", "nyc", "ny"))


def distinctive(name):
    return {w for w in words(name) if w not in GENERIC and len(w) > 1}


def family(source):
    """Feeds that repeat each other count once: AllEvents re-lists Eventbrite, one site's feeds are one voice."""
    s = source.lower()
    if re.match(r"allevents|eventbrite", s):
        return "allevents/eventbrite"
    for one in ("meetup", "luma", "nyc parks", "danceus", "partiful"):
        if s.startswith(one):
            return one
    return re.split(r"[:(]| nyc\b| - ", s)[0].strip()


def typed_by_us():
    """Sources whose address is written in scrapers.VENUES: they repeat what we typed, so they confirm nothing."""
    import scrapers
    return {v["name"] for v in scrapers.VENUES if any("address" in k for k in v.get("kwargs") or {}) or v.get("address")}


def house(address):
    return venues_geo._house_number(address)


def load_registers(folder):
    os.makedirs(folder, exist_ok=True)
    rows = []
    for label, (fname, url, params) in REGISTERS.items():
        path = os.path.join(folder, fname)
        if not os.path.exists(path):
            r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=300)
            r.raise_for_status()
            with open(path, "wb") as f:
                f.write(r.content)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for x in data:
            if label == "city facilities" and x.get("facgroup") == "TRANSPORTATION":
                continue
            names = [x.get("dba") or x.get("facname")] if label != "liquor licenses" else [x.get("dba"), x.get("legalname")]
            addr = x.get("address") or x.get("actualaddressofpremises") or f"{x.get('building') or ''} {x.get('street') or ''}"
            addr = re.sub(r"(?i)^\d+-(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+", "", addr)  # "1-7" that a spreadsheet made "7-Jan"
            pt = (x.get("georeference") or {}).get("coordinates")
            try:
                lat, lng = (float(pt[1]), float(pt[0])) if pt else (float(x["latitude"]), float(x["longitude"]))
            except (KeyError, TypeError, ValueError):
                continue
            if not nyc_geo.in_nyc(lat, lng):
                continue
            for n in names:
                if n and words(n):
                    rows.append({"name": n, "words": words(n), "address": re.sub(r"\s+", " ", addr).strip(),
                                 "zip": (x.get("zipcode") or "")[:5], "lat": lat, "lng": lng, "register": label})
    by_word = collections.defaultdict(list)
    for r in rows:
        for w in {w for w in r["words"] if w not in GENERIC and len(w) > 1}:
            by_word[w].append(r)
    return by_word


def register_rows(name, by_word, exact=False):
    """Rows for this name: the same words, or (not exact) all of one name's telling words inside the other."""
    mine, want = words(name), distinctive(name)
    if not want:
        return []
    rare = min(want, key=lambda w: len(by_word.get(w, ())))
    out = []
    for r in by_word.get(rare, ()):
        if set(r["words"]) == set(mine):
            out.append(r)
        elif not exact and want == {w for w in r["words"] if w not in GENERIC and len(w) > 1}:
            out.append(r)
    return out


def places(rows):
    """Rows grouped by where they are."""
    out = []
    for r in rows:
        for g in out:
            if venues_geo._km(r["lat"], r["lng"], g[0]["lat"], g[0]["lng"]) <= SAME_PLACE_KM:
                g.append(r)
                break
        else:
            out.append([r])
    return out


def listed(events_json):
    """{venue key: {"name", "count", "addresses": {address: {feed families}}}} for every NYC venue in events.json."""
    with open(events_json, encoding="utf-8") as f:
        data = json.load(f)
    out, ours = {}, typed_by_us()
    for v in data["venues"]:
        for e in v.get("events", []):
            name = (e.get("venue") or "").strip()
            text = f"{name} {e.get('address') or ''}"
            if not name or nyc_geo.outside_nyc_text(text.lower()):
                continue
            k = key_of(name)
            row = out.setdefault(k, {"name": gv.clean_name(name), "count": 0, "addresses": collections.defaultdict(set), "boroughs": set(), "points": []})
            row["count"] += 1
            b = venues_geo._named_borough(text.lower())
            if b:
                row["boroughs"].add(b)
            if e.get("lat") and e.get("lng") and nyc_geo.in_nyc(e["lat"], e["lng"]) and not nyc_geo.is_placeholder(e["lat"], e["lng"]):
                row["points"].append((float(e["lat"]), float(e["lng"])))
            a = nyc_geo.extract_address(e.get("address") or "") or nyc_geo.extract_address(name[len(name.split("(")[0]):])
            if a and not venues_geo.stale_address(k, a):
                row["addresses"][a] |= set() if v["venue"] in ours else {family(v["venue"])}
    return out


def not_checkable(name):
    if NOT_PUBLIC_RE.search(name):
        return "not a public place"
    if nyc_geo._ADDR_RE.search(name):
        return "the name is an address"
    if gv.SKIP_RE.search(name) or len(name) < 3 or not distinctive(name):
        return "not one venue's name"
    left = name.lower()
    if left.strip() in HOODS:
        return "a neighborhood"
    for w in sorted(gv._NEIGHBORHOOD_WORDS, key=len, reverse=True):
        left = re.sub(r"\b" + re.escape(w) + r"\b", " ", left)
    if not distinctive(left):
        return "a neighborhood"
    return None


def check(name, row, by_word, where):
    """(status, reason, pin or None). where(address) -> (lat, lng) or None."""
    why = not_checkable(name)
    if why:
        return "skipped", why, None
    exact = places(register_rows(name, by_word, exact=True))
    at = {}
    for a, feeds in row["addresses"].items():
        pt = where(a)
        if pt:
            at[a] = {"lat": pt[0], "lng": pt[1], "feeds": feeds, "address": a}
    if not at:
        if row["addresses"]:
            return "unverified", "the listed address isn't a known NYC address", None
        if len(exact) != 1 or len(distinctive(name)) < 2:
            return "unverified", "no address listed" + (f", {len(exact)} places with this name" if len(exact) > 1 else ""), None
        # A license alone may be a boat's or a caterer's office
        r = next((x for x in exact[0] if x["register"] != "liquor licenses"), None)
        if not r:
            return "unverified", "no address listed, only a liquor license by this name", None
        if row["boroughs"] and nyc_geo.borough_at(r["lat"], r["lng"]) not in row["boroughs"]:
            return "unverified", "the only place with this name is in another borough", None
        return "verified", f"only place with this name: {r['register']}", dict(r, address=f"{r['address'].title()}, New York, NY {r['zip']}".strip(" ,"))
    groups = places(list(at.values()))
    if len(groups) > 1:
        return "several places", f"{len(groups)} addresses listed", None
    numbers = collections.defaultdict(set)
    for g in groups[0]:
        numbers[house(g["address"])] |= g["feeds"]
    best = max(numbers, key=lambda n: (len(numbers[n]), n or ""))
    here = next(g for g in groups[0] if house(g["address"]) == best)

    def is_here(r):
        return venues_geo._km(r["lat"], r["lng"], here["lat"], here["lng"]) <= SAME_PLACE_KM

    elsewhere = [g for g in exact if not any(is_here(r) for r in g)]
    same = [r for r in register_rows(name, by_word) if is_here(r)
            and (house(r["address"] + ", New York") in numbers or venues_geo._km(r["lat"], r["lng"], here["lat"], here["lng"]) <= 0.06)]
    own = [f for f in numbers[best] if distinctive(f) and distinctive(f) == distinctive(name)]
    if same:
        found = "same name and address: " + ", ".join(sorted({r["register"] for r in same}))
    elif own:
        found = "the venue's own calendar"
    elif len(numbers[best]) >= 2:
        found = "same address from " + ", ".join(sorted(numbers[best]))
        points = row.get("points") or []
        if points and all(venues_geo._km(lat, lng, here["lat"], here["lng"]) > WRONG_GEOCODE_KM for lat, lng in points):
            return "conflict", f"{here['address']} was looked up far from where the listings put it", None
    elif elsewhere:
        return "conflict", f"listed at {here['address']}, {elsewhere[0][0]['register']} has {elsewhere[0][0]['address'] or 'another place'}", None
    else:
        return "unverified", "one feed only: " + (next(iter(numbers[best]), "the address we typed in")), None
    if elsewhere and (same or len(elsewhere) > 1):
        return "several places", f"{here['address']} checks out ({found}), but {len(elsewhere)} more with this name", None
    if elsewhere:
        return "conflict", f"listed at {here['address']} ({found}), {elsewhere[0][0]['register']} has {elsewhere[0][0]['address'] or 'another place'}", None
    return "verified", found, here


def osm_places(name, sess):
    """Every place in the city OpenStreetMap has under this name, or None when the request failed."""
    try:
        r = sess.get("https://nominatim.openstreetmap.org/search", timeout=20,
                     params={"format": "jsonv2", "limit": 10, "countrycodes": "us", "viewbox": "-74.27,40.49,-73.68,40.92",
                             "bounded": 1, "addressdetails": 1, "q": name})
        r.raise_for_status()
        rows = r.json()
    except (requests.RequestException, ValueError):
        return None
    out = []
    for x in rows:
        lat, lng = float(x["lat"]), float(x["lon"])
        got = x.get("name") or ""
        if (x.get("category") or x.get("class")) in ("place", "boundary", "highway") or not nyc_geo.in_nyc(lat, lng) \
                or not distinctive(got) or distinctive(got) != distinctive(name):
            continue
        a = x.get("address") or {}
        street = " ".join(v for v in (a.get("house_number"), a.get("road")) if v)
        street = f"{street}, New York, NY {a.get('postcode') or ''}" if a.get("house_number") and a.get("road") else ""
        out.append({"lat": lat, "lng": lng, "name": got, "address": street.strip(" ,"),
                    "register": "OpenStreetMap"})
    return places(out)


def second_look(name, row, where, found):
    """check() again with what OpenStreetMap has (osm_places), for a venue the registers don't have."""
    if not found:
        return "unverified", "not in the registers or OpenStreetMap", None
    if len(found) > 1:
        return "several places", f"{len(found)} places with this name in OpenStreetMap", None
    r = found[0][0]
    listed_at = [dict(address=a, lat=where(a)[0], lng=where(a)[1]) for a in sorted(row["addresses"]) if where(a)]
    if listed_at:
        here = listed_at[0]
        if venues_geo._km(r["lat"], r["lng"], here["lat"], here["lng"]) <= SAME_PLACE_KM:
            return "verified", "same name and address: OpenStreetMap", here
        return "conflict", f"listed at {here['address']}, OpenStreetMap has {r['address'] or 'another place'}", None
    if row["addresses"] or len(distinctive(name)) < 2 or set(words(r.get("name") or "")) != set(words(name)):
        return "unverified", "OpenStreetMap has one, but nothing to check it against", None
    if row["boroughs"] and nyc_geo.borough_at(r["lat"], r["lng"]) not in row["boroughs"]:
        return "unverified", "the only place with this name is in another borough", None
    return "verified", "only place with this name: OpenStreetMap", r


def geocode_all(addresses, path, read):
    """{address: [lat, lng, borough] or None}, looked up a few at a time and kept in `path` (a failed request isn't)."""
    known = {**nyc_geo.load_geocode_cache(), **read(path, {})}
    sess = requests.Session()
    sess.headers["User-Agent"] = UA

    def look_up(a):
        try:
            return a, nyc_geo.geocode(a, session=sess), True
        except (requests.RequestException, ValueError):
            return a, None, False

    missing = sorted(set(addresses) - set(known))
    print(f"{len(missing)} addresses to geocode", flush=True)
    failed = 0
    with ThreadPoolExecutor(4) as pool:
        for a, hit, ok in pool.map(look_up, missing):
            if ok:
                known[a] = hit
            else:
                failed += 1
    if failed:
        print(f"  ! {failed} lookups failed; run again to retry them", flush=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(known, f)
    return known


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("events_json")
    ap.add_argument("--registers", required=True)
    ap.add_argument("--look-up", action="store_true", help="ask OpenStreetMap about venues the registers don't have")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--recheck", nargs="*", default=[])
    args = ap.parse_args()

    def read(path, empty):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return empty

    checks, pins = read(CHECKS_FILE, {}), read(gv.PINS_FILE, {"pins": {}, "misses": {}})
    sess = requests.Session()
    sess.headers["User-Agent"] = UA
    again = {n.lower() for n in args.recheck}
    todo = {}
    for k, row in listed(args.events_json).items():
        old = checks.get(k)
        if old and k not in again and not set(row["addresses"]) - set(old.get("addresses") or []):
            continue
        todo[k] = row
    print(f"{len(checks)} checked before, {len(todo)} to check", flush=True)
    if not todo:
        return
    by_word = load_registers(args.registers)
    known = geocode_all({a for row in todo.values() for a in row["addresses"]}, os.path.join(args.registers, "geocodes.json"), read)

    def where(address):
        hit = known.get(address)
        return (hit[0], hit[1]) if hit else None

    osm_file = os.path.join(args.registers, "osm_answers.json")  # so a run that is stopped carries on where it was
    osm = read(osm_file, {})
    tally = collections.Counter()
    looked = 0
    for k, row in sorted(todo.items()):
        status, reason, pin = check(row["name"], row, by_word, where)
        by_name = venues_geo._curated(k)
        ours = venues_geo.resolve_event_geo({"venue": row["name"]})
        if status == "unverified" and args.look_up and "another borough" not in reason and (row["addresses"] or not ours):
            if k not in osm:
                t0 = time.time()
                osm[k] = osm_places(row["name"], sess)
                looked += 1
                if osm[k] is None:
                    del osm[k]
                if looked % 50 == 0:
                    with open(osm_file, "w", encoding="utf-8") as f:
                        json.dump(osm, f)
                    print(f"  {looked} looked up", flush=True)
                time.sleep(max(0, 1.1 - (time.time() - t0)))
            if k in osm:
                status, reason, pin = second_look(row["name"], row, where, osm[k])
            else:
                tally["to try again"] += 1
                continue
        keep = bool(ours) and (bool(by_name) or not row["addresses"])  # a pin guessed from a word in the name gives way
        if keep and pin:
            km = venues_geo._km(ours["lat"], ours["lng"], pin["lat"], pin["lng"])
            # A park's pin is its middle, its register entry a gate
            if km > (venues_geo.OWN_ADDRESS_KM if row["addresses"] else 1):
                status, reason = "conflict", f"our pin ({ours['address'] or ours['venue']}) is {km:.1f} km from {pin['address']} ({reason})"
        tally[status] += 1
        old = checks.get(k) or {}
        checks[k] = {"status": status, "why": reason, "checked": date.today().isoformat(),
                     "addresses": sorted(set(row["addresses"]) | set(old.get("addresses") or []))}
        if status == "verified" and not keep:
            lat, lng = round(pin["lat"], 5), round(pin["lng"], 5)
            pins["pins"][k] = {"lat": lat, "lng": lng, "name": row["name"], "neighborhood": nyc_geo.neighborhood_at(lat, lng) or "",
                               "address": pin["address"], "source": "verified", "added": date.today().isoformat(), "matched": reason}
        elif status != "verified" and (pins["pins"].get(k) or {}).get("source") == "verified":
            del pins["pins"][k]  # a new address turned up and the old pin no longer stands
    if looked:
        with open(osm_file, "w", encoding="utf-8") as f:
            json.dump(osm, f)
    print(dict(tally))
    if args.dry_run:
        with open(os.path.join(args.registers, "dry_run.json"), "w", encoding="utf-8") as f:
            json.dump({"checks": checks, "pins": pins["pins"]}, f, indent=0)
        return
    for path, data in ((CHECKS_FILE, checks), (gv.PINS_FILE, pins)):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False, sort_keys=True)
            f.write("\n")


if __name__ == "__main__":
    main()
