"""Which NYC borough a coordinate falls in, from the official borough boundaries.

Uses the water-inclusive boundaries (nyc_boroughs.json), so piers, boats and island venues
resolve to the borough that governs them, and anything outside the city (Hoboken, Jersey
City, Yonkers, Nassau) resolves to None. A lat/lng rectangle can't tell those apart.
"""

import json
import math
import os
import re
import zlib
from datetime import date
import time
from functools import lru_cache

import requests

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nyc_boroughs.json")


@lru_cache(maxsize=1)
def _boroughs():
    with open(_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)["boroughs"]
    out = []
    for name, polys in raw.items():
        for poly in polys:
            ring = poly[0]
            xs = [p[0] for p in ring]
            ys = [p[1] for p in ring]
            out.append((name, (min(xs), min(ys), max(xs), max(ys)), poly))
    return out


def _in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


@lru_cache(maxsize=50000)
def borough_at(lat, lng):
    """'manhattan' | 'brooklyn' | 'queens' | 'bronx' | 'staten_island', or None outside NYC."""
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    for name, (x0, y0, x1, y1), poly in _boroughs():
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        if _in_ring(x, y, poly[0]) and not any(_in_ring(x, y, hole) for hole in poly[1:]):
            return name
    return None


def in_nyc(lat, lng):
    return borough_at(lat, lng) is not None


_HOODS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nyc_neighborhoods.json")


@lru_cache(maxsize=1)
def _neighborhoods():
    try:
        with open(_HOODS_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)["neighborhoods"]
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for name, entry in raw.items():
        for poly in entry["polygons"]:
            xs = [p[0] for p in poly[0]]
            ys = [p[1] for p in poly[0]]
            out.append((name, (min(xs), min(ys), max(xs), max(ys)), poly))
    return out


@lru_cache(maxsize=1)
def neighborhood_boroughs():
    """{neighbourhood name: borough slug} for every area in nyc_neighborhoods.json."""
    try:
        with open(_HOODS_PATH, "r", encoding="utf-8") as f:
            return {name: entry["borough"] for name, entry in json.load(f)["neighborhoods"].items()}
    except (OSError, ValueError, KeyError):
        return {}


def near_borough(lat, lng, borough, m=700):
    """True when a point is in `borough` or within `m` metres of it: streets on the Brooklyn/Queens line,
    and piers just outside the drawn shoreline, can be named for either side."""
    if borough_at(lat, lng) == borough:
        return True
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    pad = m / 80000
    return any(name == borough and x0 - pad <= x <= x1 + pad and y0 - pad <= y <= y1 + pad
               and _dist_to_ring_m(x, y, poly[0]) <= m
               for name, (x0, y0, x1, y1), poly in _boroughs())


BORDER_M = 150   # a place this close to another neighbourhood's edge is listed in both


def _dist_to_ring_m(x, y, ring):
    """Metres from (lng x, lat y) to the nearest edge of a ring (flat-earth; fine at city scale)."""
    kx = 111320 * math.cos(math.radians(y))
    ky = 110540
    best = float("inf")
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        ax, ay = (x1 - x) * kx, (y1 - y) * ky
        bx, by = (x2 - x) * kx, (y2 - y) * ky
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy
        t = 0.0 if not seg else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg))
        px, py = ax + t * dx, ay + t * dy
        best = min(best, px * px + py * py)
    return best ** 0.5


@lru_cache(maxsize=50000)
def areas_at(lat, lng, border_m=BORDER_M):
    """Every neighbourhood a place belongs to: the one it is in first, then any other whose boundary is
    within border_m (a bar on Washington Ave is in both Prospect Heights and Crown Heights). [] outside NYC."""
    try:
        y, x = round(float(lat), 5), round(float(lng), 5)
    except (TypeError, ValueError):
        return []
    home = neighborhood_at(y, x)
    if not home:
        return []
    pad_y = border_m / 110540
    pad_x = border_m / (111320 * math.cos(math.radians(y)))
    near = []
    for name, (x0, y0, x1, y1), poly in _neighborhoods():
        if name == home or name in near or not (x0 - pad_x <= x <= x1 + pad_x and y0 - pad_y <= y <= y1 + pad_y):
            continue
        if any(_dist_to_ring_m(x, y, ring) <= border_m for ring in poly[:1]):
            near.append(name)
    return [home] + sorted(near)


# Boroughs whose neighbourhoods meet on land (Bushwick and Ridgewood). Everywhere else two boroughs meet in
# a river, and the city's areas run out to the borough line mid-river, so the East Village would "touch"
# Williamsburg.
_LAND_BOROUGHS = {frozenset(("brooklyn", "queens"))}


@lru_cache(maxsize=1)
def adjacent_areas(tol_m=60):
    """{neighbourhood name: set of names sharing a border with it}. Two areas touch when at least two corners of
    one lie within tol_m of the other's (the outlines are simplified to ~10 m, so shared edges keep matching
    corners; a single corner meeting diagonally doesn't count). Across a river they don't (see _LAND_BOROUGHS)."""
    boroughs = neighborhood_boroughs()
    cell_y = tol_m / 110540
    cell_x = tol_m / (111320 * math.cos(math.radians(40.7)))
    grid, pts = {}, []
    for name, _box, poly in _neighborhoods():
        for x, y in poly[0]:
            pts.append((name, x, y))
            grid.setdefault((int(x // cell_x), int(y // cell_y)), []).append((name, x, y))
    hits = {}
    for name, x, y in pts:
        cx, cy = int(x // cell_x), int(y // cell_y)
        near = {other for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                for other, ox, oy in grid.get((cx + dx, cy + dy), ())
                if other != name and math.hypot((ox - x) / cell_x, (oy - y) / cell_y) <= 1}
        for other in near:
            hits[(name, other)] = hits.get((name, other), 0) + 1
    out = {name: set() for name in boroughs}
    for (a, b), n in hits.items():
        same = boroughs.get(a) == boroughs.get(b) or frozenset((boroughs.get(a), boroughs.get(b))) in _LAND_BOROUGHS
        if same and (n >= 2 or hits.get((b, a), 0) >= 2):
            out.setdefault(a, set()).add(b)
            out.setdefault(b, set()).add(a)
    return out


@lru_cache(maxsize=50000)
def neighborhood_at(lat, lng):
    """The NYC neighbourhood a coordinate is in ("Crown Heights", "East Village", "Astoria-Ditmars-Steinway"),
    from the city's 2020 Neighborhood Tabulation Areas (nyc_neighborhoods.json), or None outside NYC."""
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    for name, (x0, y0, x1, y1), poly in _neighborhoods():
        if x0 <= x <= x1 and y0 <= y <= y1 and _in_ring(x, y, poly[0]) \
                and not any(_in_ring(x, y, hole) for hole in poly[1:]):
            return name
    return None


# Out-of-city places that NYC feeds list (text markers; matched as substrings, lowercase).
# Out-of-city places that NYC feeds list, by area (text markers; lowercase substrings).
OUTSIDE_AREAS = {
    "jersey_city": (
        "jersey city", "white eagle hall", "liberty science center", "mana contemporary",
        "loew's jersey", "loews jersey", "art house productions", "jersey city theater center",
        "pet shop bar", "departed soles", "zeppelin hall", "paulus hook", "journal square",
        "exchange place", "liberty state park", "smush gallery", "monty hall",
        "07302", "07304", "07305", "07306", "07307", "07310", "07311",
    ),
    "nj": (
        "new jersey", ", nj", " nj ", " nj,", "hoboken", "newark", "asbury park",
        "montclair", "paramus", "hackensack", "westwood", "maywood", "weehawken", "secaucus",
        "englewood", "fort lee", "edgewater", "morristown", "lyndhurst", "wanaque", "loch arbour",
        "wyckoff, nj", "wyckoff nj", "ridgewood, nj", "ridgewood nj",
        "west orange", "paterson", "clifton", "passaic", "teaneck", "ridgefield", "leonia", "tenafly",
        "bogota, nj", "saddle brook", "metlife stadium", "wellmont theater", "count basie",
        "prudential center", "stone pony", "pnc bank arts center", "njpac", "new jersey performing arts", "atlantic city", "red bank",
        "hard rock hotel & casino", "paper mill playhouse", "central jersey",
    ),
    "ct": (
        "connecticut", ", ct", " ct ", " ct,", "stamford", "greenwich, ct", "greenwich ct",
        "norwalk", "new haven", "bridgeport", "darien", "westport", "klein memorial",
    ),
    "westchester_hv": ("pelham public library", "pelham, ny", 
        "new rochelle", "white plains", "yonkers", "port chester", "tarrytown", "nyack",
        "scarsdale", "mount vernon, ny", "mount vernon ny", "peekskill", "ossining", "mamaroneck", "rye, ny", "rye ny",
        "bethel woods", "hudson valley", "woodbury", "poughkeepsie", "beacon, ny", "sleepy hollow",
        "westchester", "valhalla", "catskills", "kaatsbaan", "bearsville", "woodstock, ny",
    ),
    "long_island": (
        "long island", "nassau county", "suffolk county", "huntington", "garden city", "hempstead",
        "patchogue", "babylon", "montauk", "hamptons", "riverhead", "westbury, ny",
        "mineola", "rockville centre", "nassau coliseum", "tilles center", "stephen talkhouse", "amagansett",
        "woodmere", "wantagh", "jones beach", "westbury music fair", "jericho turnpike", "new hyde park", "great neck", "manhasset",
    ),
}
TRISTATE_NEEDLES = tuple(n for needles in OUTSIDE_AREAS.values() for n in needles)


def outside_area(text, lat=None, lng=None):
    """Which out-of-city area an event is in: 'jersey_city' | 'nj' | 'long_island' | 'westchester_hv' | 'ct',
    or 'outside_other'. Text markers first, then a coarse read of the pin (west of the Hudson
    is Jersey City / New Jersey, north of the Bronx is Westchester, east of Queens is Long Island)."""
    h = f" {(text or '').lower()} ".replace("long island city", "")
    for area, needles in OUTSIDE_AREAS.items():
        if any(n in h for n in needles):
            return area
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return "outside_other"
    if not (39.0 <= y <= 42.2 and -75.6 <= x <= -71.8):
        return "outside_other"
    if 40.665 <= y <= 40.7365 and -74.115 <= x <= -74.025:
        return "jersey_city"
    if x < -74.05 or (x < -73.93 and y < 41.0 and y > 40.6):
        return "nj"
    if y > 40.98 and x > -73.66:
        return "ct"
    if y > 40.88 and x <= -73.66:
        return "westchester_hv"
    if x > -73.76:
        return "long_island"
    return "outside_other"


_CITY_NAMES_RE = re.compile(r"long island city|\bwestchester (?=(?:sq|square|ave|avenue)\b)")


def city_names_out(low):
    """Lowercase text without the city's own names that sound suburban: Long Island City is in Queens, and
    Westchester Square and Avenue are in the Bronx (Port Chester and White Plains name themselves)."""
    return _CITY_NAMES_RE.sub("", low)


def outside_nyc_text(text):
    """True when venue/address text names a place outside the five boroughs."""
    h = city_names_out(f" {(text or '').lower()} ")
    if any(n in h for n in TRISTATE_NEEDLES):
        return True
    m = re.search(r"\b(\d{5})(?:-\d{4})?\b", h)
    if m and not re.match(r"1(?:0[0-4]|1[0-46])\d{2}$", m.group(1)):
        return True  # a ZIP outside 100xx-104xx / 110xx-114xx / 116xx
    return False


# An address that says outright it is somewhere else: a state other than NY/NJ/CT, a Canadian province
# with its postal code, or a country. Only the address form counts ("Beverly Hills, CA 90212",
# "Washington, DC", "Toronto, ON M4Y 2E2, Canada"), never a name on its own: Beverly Hills Manor is in the
# Bronx, Georgia Room on Lexington Avenue, and Alaska Street and Vermont Place are in the city.
_FAR_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NM": "New Mexico", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
_FAR_COUNTRIES = ("Canada|Mexico|Brazil|Peru|Chile|Argentina|Colombia|UK|United Kingdom|England|Scotland|Ireland|"
                  "France|Germany|Italy|Spain|Portugal|Netherlands|Japan|China|India|South Korea|Singapore|"
                  "Thailand|Vietnam|Australia|Hong Kong|Tanzania|Kenya")
_ADDR_END = r"(?=\s*(?:$|[)|]|,?\s*(?:USA?|United States)\b))"
_STATE_ALT = "|".join(_FAR_STATES)
_STATE_NAME_ALT = "|".join(_FAR_STATES.values())
_FAR_PLACE_RES = (
    # "CA 90212": a ZIP ends its part of the address, so a house number after a word is not one
    re.compile(rf"\b(?P<st>{_STATE_ALT}),?\s+(?P<zip>\d{{5}})(?:-\d{{4}})?(?=\s*(?:$|[,)|]|USA?\b|United States\b))"),
    re.compile(rf",\s*(?P<st>{_STATE_ALT}){_ADDR_END}"),
    re.compile(rf",\s*(?P<st>(?i:{_STATE_NAME_ALT}))(?:,?\s+(?P<zip>\d{{5}})(?:-\d{{4}})?)?{_ADDR_END}"),
    re.compile(r"\b(?P<st>ON|QC|BC|AB|MB|SK|NS|NB|NL|PE)\s+[A-Z]\d[A-Z]\s?\d[A-Z]\d\b"),
    re.compile(rf",\s*(?P<st>{_FAR_COUNTRIES})(?=\s*(?:$|[,)|·]))"),
)
# "Westside Arts District, Atlanta": a big city closes the address with no state (a feed may add its own ", New York")
_FAR_CITY_RE = re.compile(r",\s*(?P<st>Atlanta|Chicago|Los Angeles|San Francisco|San Diego|Miami|Orlando|Philadelphia|Boston|Austin|Dallas|Denver|"
                          r"Seattle|Nashville|New Orleans|Las Vegas|Detroit|Baltimore)\s*$", re.I)
# "Portland, OR, 97210, New York, NY": the state with its own ZIP is the address, what follows is the feed's page
_FAR_THEN_HOME_RE = re.compile(rf",\s*(?P<st>{_STATE_ALT}),?\s+(?P<zip>\d{{5}}),\s*New York,\s*NY\s*$")
_HOME_STATE_RE = re.compile(r",\s*(?:NY|N\.Y\.|NJ|N\.J\.|CT)(?![\w])|\b(?:NY|NJ|CT)\s+\d{5}\b")
# What a feed adds when it only knows its own page: "Miami, FL" at "New York, NY"; "Rae Loft, 97232, New York, NY"
_FEED_CITY_RE = re.compile(r"\s*New York(?: City)?(?:,\s*(?:NY|New York))?(?:,\s*(?:USA?|United States))?\s*$", re.I)
_CITY_STATE_RE = re.compile(rf"[A-Z][A-Za-z. ]+,\s*(?P<st>{_STATE_ALT})\s*$")
_FAR_ZIP_RE = re.compile(r",\s*(?P<zip>\d{5}),\s*New York,\s*NY\s*$")
_HOME_ZIP_RE = re.compile(r"0(?:05|6\d|[78]\d)\d\d|1[0-4]\d{3}")  # New York, New Jersey and Connecticut

# A local group's own outing is listed where it goes: a hike in the Berkshires, a ski day in the Poconos,
# a weekend in Montreal. Those stay when the place is near enough to be one; a "trip to" anywhere stays.
_OUTING_STATES = {"PA", "MA", "NH", "VT", "ME", "RI", "DE", "MD", "QC", "ON", "Canada"}
_OUTING_STATES |= {_FAR_STATES[s] for s in _OUTING_STATES if s in _FAR_STATES}
_OUTING_RE = re.compile(r"\b(?:trips?|hik(?:e|es|ing)|trek|traverse|trail(?:head)?|ski(?:ing)?|snowboard(?:ing)?|camping|"
                        r"backpacking|retreat|getaway|anniversary march)\b", re.I)
_TRIP_TO_RE = re.compile(r"\btrip to\b", re.I)


def far_away_place(event):
    """The state or country an event's own venue/address puts it in ("CA", "Canada") when that is outside
    New York, New Jersey and Connecticut, else None. An address that also names one of those three
    ("New York City, NY / Alabama, AL") is not far, and neither is an outing (_OUTING_RE) or a bare country
    name: that is where a group is travelling ("Colombia New Year's Adventure" at "Colombia"), not an address."""
    fields = [f for f in (event.get("venue"), event.get("address"), event.get("location")) if isinstance(f, str)]
    if not _TRIP_TO_RE.search(event.get("name") or ""):
        for rx, field in ((_FAR_THEN_HOME_RE, event.get("address")), (_FAR_CITY_RE, event.get("address"))):
            m = rx.search(field) if isinstance(field, str) else None
            if m and not _HOME_ZIP_RE.fullmatch(m.groupdict().get("zip") or "") and not re.search(r"\b1[01]\d{3}\b", field):
                return m.group("st")
        venue, address = event.get("venue"), event.get("address")
        m = _CITY_STATE_RE.match(venue) if isinstance(venue, str) else None
        if m and (not address or isinstance(address, str) and _FEED_CITY_RE.match(address)):
            return m.group("st")
        m = _FAR_ZIP_RE.search(address) if isinstance(address, str) else None
        if m and not _HOME_ZIP_RE.fullmatch(m.group("zip")):
            return m.group("zip")
    if any(_HOME_STATE_RE.search(f) for f in fields) or _TRIP_TO_RE.search(event.get("name") or ""):
        return None
    for field in fields:
        for rx in _FAR_PLACE_RES:
            for m in rx.finditer(field):
                if _HOME_ZIP_RE.fullmatch(m.groupdict().get("zip") or ""):
                    continue  # a New York ZIP beats a mistyped state
                place = m.group("st")
                if not re.sub(rf"\b{place}\b|[^\w]", "", field):
                    continue
                venue_name = (event.get("venue") or "").split("(")[0]
                if place in _OUTING_STATES and _OUTING_RE.search(f"{event.get('name') or ''} {venue_name}"):
                    return None
                return place
    return None


# Coordinates some feeds use when they only know "New York, NY" (City Hall; Resident Advisor sends 41, -74,
# which is in New Jersey).
_PLACEHOLDERS = ((40.7128, -74.0060), (40.7127, -74.0059), (41.0, -74.0))


def is_placeholder(lat, lng):
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    return any(abs(y - py) < 0.0003 and abs(x - px) < 0.0003 for py, px in _PLACEHOLDERS)


def is_rounded(lat, lng):
    """True for coordinates cut to two decimals (Resident Advisor's "40.72, -73.99"): up to 700 m off, and
    every venue in that square lands on one spot."""
    try:
        return all(abs(float(v) * 100 - round(float(v) * 100)) < 1e-6 for v in (lat, lng))
    except (TypeError, ValueError):
        return False


_COUNTY_BOROUGHS = (("kings county", "brooklyn"), ("queens county", "queens"), ("bronx county", "bronx"),
                    ("richmond county", "staten island"), ("new york county", "manhattan"))
_BOROUGH_NAMES = ("manhattan", "brooklyn", "queens", "bronx", "staten island")


def zip_borough(text):
    """Borough of the last NYC ZIP code in an address, else None. A five-digit house number
    ("11201 Shore Rd") is not a ZIP."""
    for m in reversed(list(re.finditer(r"(?<![\d-])1[01]\d{3}(?!\d)", text or ""))):
        if re.match(r"\s+(?:[\w.']+\s+){1,3}(?:" + _SUFFIX + r")\b", (text or "")[m.end():], re.I):
            continue
        n = int(m.group(0))
        for lo, hi, name in ((10001, 10282, "manhattan"), (10301, 10314, "staten_island"), (10451, 10475, "bronx"),
                             (11201, 11256, "brooklyn"), (11004, 11005, "queens"),
                             (11101, 11120, "queens"), (11351, 11499, "queens"), (11690, 11697, "queens")):  # 115xx is Nassau
            if lo <= n <= hi:
                return name
    return None


_CITY_WORDS = {"new", "york", "ny", "nyc", "city", "united", "states", "usa", "us", "of", "america", "manhattan",
               "brooklyn", "queens", "bronx", "the", "staten", "island", "astoria", "flushing", "long", "harlem",
               "williamsburg", "bushwick", "county", "kings", "richmond", "area", "metro", "greater"}


def city_level_only(address, venue=""):
    """True for an address that names only a city/borough ("Misse Tango, New York City, United
    States"). Some feeds geocode those to an arbitrary point, so their coordinates mean nothing."""
    a = (address or "").lower()
    if not a.strip():
        return False
    for part in sorted(re.split(r"[,()]", (venue or "").lower()), key=len, reverse=True):
        part = part.strip()
        if len(part) > 2:
            a = a.replace(part, " ")
    words = re.findall(r"[a-z0-9]+", a)
    return not any(w not in _CITY_WORDS for w in words)


_SUFFIX = (r"st|street|ave|avenue|av|blvd|boulevard|rd|road|pl|place|pkwy|parkway|dr|drive|ln|lane|"
           r"ter|terrace|sq|square|way|plaza|plz|hwy|highway|ct|court|tpke|turnpike|broadway|bowery|loop|walk|slip|row|"
           r"cir|circle|alley|concourse")
# "170 Central Park West", "15 Gramercy Pk S": the side is part of the name
_PARK_SIDE = r"(?:central|gramercy|prospect|morningside|marcus garvey|van cortlandt)\s+p(?:ar|r)?k\.?\s+(?:southwest|west|south|north|east|sw|[nsew])\b"
_ADDR_RE = re.compile(
    r"\b(\d{1,5}(?:-\d{1,4})?)[a-d]?\s+((?:[nsew]\.?\s+|north\s+|south\s+|east\s+|west\s+)?"
    r"(?:broadway|bowery|avenue of the americas|chelsea piers|" + _PARK_SIDE + r"|ave(?:nue)?\.? [a-z](?![a-z])|(?:[a-z0-9.'&]+\s+){1,4}?(?:" + _SUFFIX + r")"
    r"(?:\.?\s+(?:s|south|ext|extension)(?=\.?\s*(?:[,(#]|\d|$|new york|brooklyn|manhattan))"
    r"|(?:(?<=blvd)|(?<=boulevard))\.?\s+(?:west|east|w|e)(?=\.?\s*(?:[,(#]|\d|$|new york|bronx)))?))\b\.?"   # Bedford Park Blvd W
    r"(?:\s*(?:#|suite|ste\.?|fl\.?|floor|unit|apt\.?)\s*[\w-]+)?"
    r"(?:\s*,\s*([a-z .'-]{3,30}))?", re.I)
_LOCALITY_OK = re.compile(r"new york|nyc|\bny\s*,\s*ny\b|(?:kings|queens|bronx|richmond|new york) county|manhattan|brooklyn|queens|bronx|staten island|astoria|flushing|long island city|"
                          r"ridgewood|jamaica|forest hills|jackson heights|elmhurst|woodside|sunnyside|corona|bayside|"
                          r"harlem|williamsburg|bushwick|greenpoint|maspeth|rockaway|kew gardens|rego park|whitestone", re.I)


def extract_address(text):
    """'358 w 44th st, new york' from venue/address text, or None when there is no street
    address or nothing marks it as NYC (GeoSearch confidently matches any address to the
    nearest NYC street, so non-NYC text must never reach it)."""
    t = (text or "").replace("\n", " ")
    if outside_nyc_text(t):
        return None
    for county, name in _COUNTY_BOROUGHS:  # GeoSearch finds "26 Scott Ave, Kings County" on Staten Island
        t = re.sub(county, name, t, flags=re.I)
    m = _ADDR_RE.search(t)
    if not m:
        return None
    house, street, locality = m.group(1), m.group(2), (m.group(3) or "").strip(" .")
    zipm = re.search(r"\b(1(?:0[0-4]|1[0-46])\d{2})\b", t)
    if not (zipm or _LOCALITY_OK.search(t)):
        return None
    if locality and _LOCALITY_OK.search(locality):
        where = locality
    elif zipm:
        where = zipm.group(1)
    else:  # "67 West Street, Unit 304, Brooklyn, NY": the borough comes later in the address
        named = [b for b in _BOROUGH_NAMES if re.search(rf"\b{b}\s*(?:,|$|\))", t[m.end(2):], re.I)]
        where = named[0] if len(named) == 1 else "new york"
    return re.sub(r"\s+", " ", f"{house} {street}, {where}".lower()).strip()


_STREET_WORDS = {"street": "st", "avenue": "ave", "av": "ave", "boulevard": "blvd", "road": "rd", "place": "pl",
                 "parkway": "pkwy", "drive": "dr", "lane": "ln", "terrace": "ter", "square": "sq", "plaza": "plz",
                 "highway": "hwy", "court": "ct", "circle": "cir", "southwest": "sw", "turnpike": "tpke", "north": "n", "south": "s", "east": "e", "west": "w"}


def _street_key(street):
    street = re.sub(r"\bb'?way\b", "broadway", (street or "").lower())  # GeoSearch spells it B'WAY
    street = street.replace("avenue of the americas", "6 avenue")
    street = re.sub(r"\bp(?:r)?k\b", "park", street)
    words = re.sub(r"[^a-z0-9 ]", " ", street).split()
    words = [_STREET_WORDS.get(w, w) for w in words]
    words = [re.sub(r"^(\d+)(st|nd|rd|th)$", r"\1", w) for w in words]
    core = [w for w in words if w not in ("st", "ave", "blvd", "rd", "pl", "pkwy", "dr", "ln", "ter", "sq", "plz", "hwy", "ct", "tpke", "n", "s", "e", "w")]
    return core or words  # "Court St" -> ["ct", "st"], not [] (every Court St used to be rejected)


def park_side(street):
    """"w" for "Central Prk W" and "CENTRAL PARK WEST", "" for a street that isn't along a park."""
    m = re.search(_PARK_SIDE, street or "", re.I)
    side = m.group(0).split()[-1].lower() if m else ""
    return _STREET_WORDS.get(side, side)


def _other_street(want, got, manhattan=True):
    """True for a different street of nearly the same name: "East 45th St" and "WEST 45 STREET", "6th Ave" and
    "EAST 6 STREET". A direction only one of the two gives is a difference outside Manhattan, where 51st St
    (Sunset Park) and East 51st St (East Flatbush) are two streets."""
    def parts(street):
        street = (street or "").lower().replace("avenue of the americas", "6 avenue")
        words = [_STREET_WORDS.get(w, w) for w in re.sub(r"[^a-z0-9 ]", " ", street).split()]
        side = words[0] if len(words) > 2 and words[0] in ("n", "s", "e", "w") else ""
        kind = re.search(r"\b\d+(?:st|nd|rd|th)? (st|ave|pl|rd|dr|ln|ter|ct)\b", " ".join(words))
        return side, kind.group(1) if kind else ""
    (side, kind), (got_side, got_kind) = parts(want), parts(got)
    if kind and got_kind and kind != got_kind:
        return True
    return side != got_side and bool((side and got_side) or (not manhattan and kind))


def _same_house(want, got, queens=False):
    """"500-510 8th Ave" is a range that starts at 500; a Queens number like "7-02" is one number, not 7 or 2."""
    if want.replace("-", "") == got.replace("-", ""):
        return True
    first, _, last = want.partition("-")
    return bool(last) and not queens and not last.startswith("0") and got in (first, last)


ANY_BOROUGH = "any borough"


def bare_street_address(venue):
    """"140 Wilson Ave" or "TBA - 511 W 41st St" given as a venue, with nothing saying which borough ->
    "140 wilson ave, any borough" (geocode() then accepts it only if one borough has that address)."""
    v = re.sub(r"^(?:tba|tbd|secret location)\s*[-–:]\s*", "", (venue or "").strip(), flags=re.I)
    m = _ADDR_RE.match(v)
    if not m or outside_nyc_text(v) or re.sub(r"[\s.,]+", "", v[m.end(2):]):
        return None
    return re.sub(r"\s+", " ", f"{m.group(1)} {m.group(2)}, {ANY_BOROUGH}".lower())


GEOSEARCH_URL = "https://geosearch.planninglabs.nyc/v2/search"


def _asked_borough(address):
    last = (address or "").rsplit(",", 1)[-1].strip().lower()
    return last.replace(" ", "_") if last in _BOROUGH_NAMES else None


# Remembered from before geocode() compared East with West, avenues with streets, and Queens numbers whole
_ANSWERED_WITH_ANOTHER_STREET = {"405 e 45th st, new york", "198 e houston st, new york", "35-58 37th st, 11106",
                                 "3977-3959 61st street, queens", "7-02 seneca ave, ridgewood"}


def _worth_asking_again(address, hit):
    """A remembered answer in another borough than the one asked for, from before geocode() compared them.
    Answers checked since carry a fourth item, so each is asked again once."""
    if hit and len(hit) == 3 and address in _ANSWERED_WITH_ANOTHER_STREET:
        return True
    asked = _asked_borough(address)
    return bool(asked and hit and len(hit) == 3 and hit[2] != asked)


def geocode(address, session=None, timeout=10):
    """(lat, lng, borough) for an NYC street address via NYC Planning's GeoSearch, or None.

    GeoSearch always answers with its closest match, so the result is kept only when its
    house number and street name agree with the request."""
    m = _ADDR_RE.search(address or "")
    if not m:
        return None
    house, street = m.group(1), m.group(2)
    any_borough = address.endswith(f", {ANY_BOROUGH}")
    text = address[:-len(ANY_BOROUGH) - 2] if any_borough else address
    r = (session or requests).get(GEOSEARCH_URL, params={"text": text, "size": 10}, timeout=timeout)
    r.raise_for_status()
    asked = _asked_borough(address)
    found, near_miss = [], False
    for feat in r.json().get("features") or []:
        props = feat.get("properties") or {}
        got_house = str(props.get("housenumber") or "")
        if not got_house or not _same_house(house, got_house, props.get("borough") == "Queens"):
            continue
        want, got = _street_key(street), _street_key(props.get("street") or "")
        if not want or not got or want[0] != got[0]:
            continue
        if _other_street(street, props.get("street"), props.get("borough") in (None, "Manhattan")):
            # The same house on the other side of town: East for West
            near_miss = near_miss or (props.get("borough") == "Manhattan"
                                      and re.sub(r"^(?:east|west|e|w)\b\W*", "", street, flags=re.I) != street
                                      and re.match(r"(?i)(?:east|west) ", props.get("street") or "") is not None)
            continue
        if park_side(street) != park_side(props.get("street") or ""):
            continue  # 111 Central Park North is not 111 Central Park West
        if any(bool(re.search(rx, street, re.I)) != bool(re.search(rx, props.get("street") or "", re.I))
               for rx in (r"\bave(?:nue)?\.? (?:s|south)$", r"\bext(?:ension)?$")):
            continue  # 178 7th Ave S (West Village) is not 178 7th Ave (Chelsea)
        lng, lat = feat["geometry"]["coordinates"][:2]
        borough = borough_at(lat, lng)
        if asked and borough != asked and near_borough(lat, lng, asked, m=150):
            borough = asked  # Furman St and its piers fall just outside Brooklyn's drawn shoreline
        if borough:
            found.append((round(lat, 6), round(lng, 6), borough))
    if not found or (any_borough and len({f[2] for f in found}) > 1):
        return None
    if near_miss and address.endswith(", new york") and found[0][2] != "manhattan":
        return None  # "405 E 45th St, New York": Manhattan only has the West one, and Brooklyn's 45th St isn't meant
    # The borough asked for, when it has this address; GeoSearch puts "21 Meadow Street, Brooklyn" on Staten Island
    # first. When it hasn't, the first answer: AllEvents writes "420 W 203rd St, Bronx" for a bar in Inwood.
    best = next((f for f in found if f[2] == asked), found[0])
    if asked and best[2] != asked and "staten_island" in (asked, best[2]):
        return None  # nobody mixes those two up; it is another street of the same name
    return best


GEOCODE_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geocode_cache.json")


def load_geocode_cache(path=GEOCODE_CACHE_FILE):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_geocode_cache(cache, path=GEOCODE_CACHE_FILE):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(cache.items())), f, indent=0, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


MISS_RETRY_DAYS = 14


def _misses_due(addresses, cache, today=None):
    """Addresses GeoSearch once had no answer for, a fourteenth of them a day: "1 Centre St" and "121 St Marks Pl" were
    remembered as not found long after it could find them."""
    day = (today or date.today()).toordinal() % MISS_RETRY_DAYS
    return [a for a in addresses if a in cache and cache[a] is None and zlib.crc32(a.encode()) % MISS_RETRY_DAYS == day]


def geocode_missing(addresses, cache, limit=400, gap=0.25, session=None):
    """Look up addresses not yet in `cache` (misses are cached as None too), one request at a
    time, `gap` seconds apart, at most `limit` per call. Returns how many were looked up."""
    asked = list(dict.fromkeys(addresses))
    todo = [a for a in asked if a not in cache or _worth_asking_again(a, cache[a])]
    todo = (todo + _misses_due(asked, cache))[:limit]
    for n, addr in enumerate(todo):
        if n:
            time.sleep(gap)
        try:
            hit = geocode(addr, session=session)
        except (requests.RequestException, ValueError, KeyError):
            break  # service trouble: stop for this run, try the rest next time
        cache[addr] = list(hit) if hit else None
        if hit and _worth_asking_again(addr, cache[addr]):
            cache[addr].append("checked")
    return len(todo)


_PARKS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nyc_parks.json")


@lru_cache(maxsize=1)
def _parks():
    try:
        with open(_PARKS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)["parks"]
    except (OSError, ValueError, KeyError):
        return {}


def _norm_name(text):
    t = (text or "").lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t)).strip()


def park_pin(name, context=""):
    """(lat, lng, borough) for the NYC Parks property named in `name` (longest match, 2+ words),
    e.g. "Juniper Valley Park Tennis Courts" -> Juniper Valley Park. A name that exists in several
    boroughs needs the borough in `name`/`context`, else None."""
    words = _norm_name(name).split()
    parks = _parks()
    best = None
    for size in range(min(6, len(words)), 1, -1):
        for i in range(len(words) - size + 1):
            key = " ".join(words[i:i + size])
            # "Park Slope" is also the name of a Queens property: only names ending in a
            # park word count, so neighborhoods don't match
            if key in parks and words[i + size - 1] in _PARK_WORDS:
                best = parks[key]
                break
        if best:
            break
    if not best:
        return None
    hay = f" {_norm_name(name)} {_norm_name(context)} "
    named = [b for b in ("manhattan", "brooklyn", "queens", "bronx", "staten_island") if f" {b.replace('_', ' ')} " in hay]
    for lat, lng, borough in best:
        if (len(best) == 1 and not named) or borough in named:
            return lat, lng, borough
    return None


_PARK_WORDS = {"park", "playground", "garden", "gardens", "triangle", "square", "plaza", "mall", "malls", "field",
               "fields", "green", "pool", "grove", "woods", "island", "oval", "pier", "ballfield", "ballfields",
               "beach", "preserve", "reservation", "wetlands", "lawn", "meadow", "meadows", "promenade", "esplanade"}


def pin_contradicts_address(event):
    """True when the event's own address (its address field, or the "(...)" part of the venue)
    names exactly one borough and the feed's coordinates fall in another. The venue *name* is
    not used: "Brooklyn Diner" is in Manhattan."""
    venue = event.get("venue") or ""
    paren = venue[venue.find("("):] if "(" in venue else ""
    text = f" {_norm_name(event.get('address'))} {_norm_name(paren)} "
    named = {b for b in ("manhattan", "brooklyn", "queens", "bronx", "staten_island") if f" {b.replace('_', ' ')} " in text}
    at = borough_at(event.get("lat"), event.get("lng"))
    zipped = zip_borough(event.get("address"))
    if not named and zipped:  # "352 Onderdonk Avenue, Ridgewood, NY 11385" pinned in Williamsburg
        named = {zipped}
    if len(named) != 1:
        return False
    if at in named:
        return False
    if at is None:  # a pin in the Hudson or New Jersey for an address with a New York ZIP
        return bool(zipped)
    return not (zipped and near_borough(event.get("lat"), event.get("lng"), zipped))
