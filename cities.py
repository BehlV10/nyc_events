"""Multi-city configuration (regions, neighborhoods, timezone, weather, bounds, branding).

NYC remains the default (when city_config is None in template.py). Additional cities such as
San Francisco Bay Area (/sanfrancisco/) plug into the same renderer and export pipeline via a
CityConfig object.
"""

import re
from dataclasses import dataclass, field
from typing import Callable, Optional
from zoneinfo import ZoneInfo


PACIFIC = ZoneInfo("America/Los_Angeles")


@dataclass
class CityConfig:
    key: str
    slug: str                          # "" for root NYC, "sanfrancisco" for /sanfrancisco/
    title: str                         # "SF Bay Area Fun Events"
    short_name: str                    # "SF Bay Area"
    tz_name: str                       # "America/Los_Angeles"
    weather_lat: float
    weather_lng: float
    weather_label: str                 # "SF"
    map_center: tuple                  # (37.7749, -122.4194)
    map_zoom: int                      # 11
    storage_prefix: str                # "sf_" ("" for NYC)
    asset_prefix: str                  # "/" for subpages, "" for root
    state_code: str                    # "CA"
    city_labels: dict
    city_colors: dict
    default_cities: tuple
    default_view_cities: tuple
    subarea_defs: dict
    infer_city: Callable
    resolve_subarea: Callable
    outside_area: Callable
    maps_link: Callable
    deal_links: list = field(default_factory=list)
    static_links: list = field(default_factory=list)
    description_template: str = ""
    include_luckyseat: bool = False
    include_seo_directory: bool = False
    include_highlights: bool = False
    highlights_file: str = "highlights.json"   # editor's picks for this city
    banner_image: str = "banner.jpg"
    share_image: str = ""   # 1200x630 link-preview (og:image) for the city's main page

    @property
    def tz(self):
        return ZoneInfo(self.tz_name)


# ---------------------------------------------------------------------------
# San Francisco Bay Area (wider Bay Area: SF, East Bay, Peninsula, South Bay, North Bay)
# ---------------------------------------------------------------------------

SF_CITY_LABELS = {
    "sf": "San Francisco",
    "east_bay": "East Bay",
    "peninsula": "Peninsula",
    "south_bay": "South Bay",
    "north_bay": "North Bay",
    "citywide": "Bay Area",
    "other": "Other",
}

SF_CITY_COLORS = {
    "sf": "#5d9bff",
    "east_bay": "#e05a6b",
    "peninsula": "#4fc87e",
    "south_bay": "#e69a3e",
    "north_bay": "#a97af0",
    "citywide": "#5bb8c9",
    "other": "#8b92a8",
}

SF_DEFAULT_CITIES = ("sf", "east_bay", "peninsula", "south_bay", "north_bay", "citywide")
SF_DEFAULT_VIEW_CITIES = ("sf", "east_bay", "peninsula", "south_bay", "north_bay", "citywide")

SF_SUBAREA_DEFS = {
    "sf": [
        ("sf_mission_castro", "Mission / Castro", "🌮"),
        ("sf_soma_mission_bay", "SoMa / Mission Bay", "🏟️"),
        ("sf_downtown_fidi", "Downtown / Union Sq", "🏙️"),
        ("sf_north_beach_marina", "North Beach / Marina / Fillmore", "🌉"),
        ("sf_hayes_civic", "Hayes Valley / Civic Center", "🎭"),
        ("sf_haight_ggp", "Haight / Golden Gate Park", "🌲"),
        ("sf_dogpatch_potrero", "Dogpatch / Potrero", "🏭"),
        ("sf_sunset_richmond", "Sunset / Richmond", "🌊"),
        ("sf_other", "Other SF", "📍"),
    ],
    "east_bay": [
        ("eb_oakland", "Oakland", "🌳"),
        ("eb_berkeley", "Berkeley", "🐻"),
        ("eb_other", "Other East Bay", "📍"),
    ],
}

SF_CITY_RULES = [
    ("east_bay", (
        "oakland", "berkeley", "alameda", "emeryville", "richmond, ca", "el cerrito",
        "albany, ca", "walnut creek", "concord, ca", "pleasant hill", "lafayette, ca",
        "orinda", "moraga", "fremont", "hayward", "san leandro", "castro valley",
        "livermore", "pleasanton", "dublin, ca", "san ramon", "danville", "martinez",
        "pittsburg, ca", "antioch", "union city", "newark, ca", "piedmont", "hercules",
        "fox theater oakland", "fox theater (oakland", "the new parish", "new parish",
        "greek theatre berkeley", "greek theatre (berkeley", "the uc theatre", "uc theatre",
        "freight & salvage", "cornerstone berkeley", "cornerstone craft beer",
        "yoshi's", "yoshis", "crybaby oakland", "thee stork club", "stork club",
        "starline social club", "paramount theatre oakland", "paramount theatre (oakland",
        "oakland arena", "oakland coliseum", "924 gilman", "ivy room", "eli's mile high",
        "elis mile high", "ashkenaz", "berkeley rep", "aurora theatre", "zellerbach hall",
        "california memorial stadium", "haas pavilion", "oakland museum", "chabot space",
        "jack london square", "lake merritt", "temescal", "rockridge", "east bay",
    )),
    ("south_bay", (
        "san jose", "santa clara", "sunnyvale", "cupertino", "campbell", "los gatos",
        "milpitas", "saratoga", "morgan hill", "gilroy", "santa cruz", "capitola",
        "sap center", "levi's stadium", "levis stadium", "paypal park", "shoreline",
        "san jose improv", "san jose civic", "center for the performing arts",
        "mountain winery", "the ritz san jose", "the ritz (san jose", "guild theatre",
        "catalyst club", "the catalyst", "kuumbwa jazz", "santa cruz boardwalk",
        "great america", "south bay", "silicon valley",
    )),
    ("peninsula", (
        "palo alto", "menlo park", "mountain view", "redwood city", "san mateo",
        "burlingame", "daly city", "south san francisco", "san bruno", "millbrae",
        "san carlos", "belmont, ca", "foster city", "half moon bay", "pacifica",
        "woodside", "atherton", "los altos", "east palo alto", "stanford",
        "shoreline amphitheatre", "frost amphitheater", "bing concert hall",
        "fox theatre redwood city", "club fox", "cow palace", "filoli", "coyote point",
        "guild theatre menlo", "peninsula",
    )),
    ("north_bay", (
        "marin", "sausalito", "mill valley", "san rafael", "novato", "tiburon",
        "corte madera", "larkspur", "fairfax, ca", "san anselmo", "ross, ca",
        "stinson beach", "point reyes", "napa", "sonoma", "petaluma", "santa rosa",
        "sebastopol", "healdsburg", "vallejo", "benicia", "rohnert park", "cotati",
        "sweetwater music hall", "marin center", "terrapin crossroads", "hopmonk",
        "mystic theatre", "phoenix theater petaluma", "luther burbank center",
        "green music center", "uptown theatre napa", "blue note napa", "oxbow",
        "bottle rock", "bottlerock", "north bay", "wine country",
    )),
    ("sf", (
        "san francisco", "sf,", "sf ", "(sf)", "s.f.",
        "chase center", "oracle park", "the fillmore", "fillmore auditorium",
        "the warfield", "warfield", "the masonic", "nob hill masonic",
        "the independent", "rickshaw stop", "bottom of the hill", "the chapel",
        "great american music hall", "gamh", "august hall", "bimbo's 365", "bimbos 365",
        "the midway", "midway sf", "public works", "audio sf", "halcyon", "monarch sf",
        "1015 folsom", "dna lounge", "great northern", "f8 1192 folsom", "cat club",
        "the stud", "oasis sf", "el rio", "make-out room", "make out room",
        "knockout sf", "the knockout", "brick & mortar", "brick and mortar",
        "cafe du nord", "swedish american hall", "regency ballroom", "bill graham civic",
        "davies symphony", "war memorial opera", "sfjazz", "sf jazz", "black cat sf",
        "punch line san francisco", "punch line sf", "cobb's comedy", "cobbs comedy",
        "cheaper than therapy", "the function", "don't tell comedy sf",
        "castro theatre", "roxie theater", "alamo drafthouse new mission", "new mission",
        "balboa theater", "4 star theater", "vogue theater", "sfmoma", "de young",
        "legion of honor", "exploratorium", "cal academy", "california academy of sciences",
        "asian art museum", "yerba buena", "fort mason", "presidio", "golden gate park",
        "mission dolores", "dolores park", "ferry building", "pier 39", "pier 27",
        "fisherman's wharf", "north beach", "chinatown sf", "union square sf",
        "hayes valley", "haight-ashbury", "lower haight", "castro", "noe valley",
        "dogpatch", "potrero hill", "bernal heights", "marina district", "cow hollow",
        "pacific heights", "russian hill", "nob hill", "tenderloin", "civic center sf",
        "soma", "mission bay", "inner sunset", "outer sunset", "inner richmond",
        "outer richmond", "japantown sf", "west portal", "excelsior", "glen park",
        "orpheum theatre", "golden gate theatre", "curran theatre", "a.c.t.", "strand theater",
        "club fugazi", "beach blanket", "marines' memorial", "herbst theatre",
        "city lights", "green apple books", "booksmith", "omnivore books",
        "kezar", "crissy field", "lands end", "twin peaks", "embarcadero",
    )),
]

# Bay Area zip prefixes / ranges
def _sf_city_from_zip(hay):
    m = re.search(r"\b(94\d{3}|95\d{3})\b", hay)
    if not m:
        return None
    z = int(m.group(1))
    if 94101 <= z <= 94188:
        return "sf"
    if 94601 <= z <= 94720 or 94501 <= z <= 94588:
        return "east_bay"
    if 94002 <= z <= 94080 or 94301 <= z <= 94404:
        return "peninsula"
    if 95002 <= z <= 95196 or 94085 <= z <= 94089:
        return "south_bay"
    if 94901 <= z <= 94999 or 94558 <= z <= 94559 or 95401 <= z <= 95476:
        return "north_bay"
    return None


def sf_outside_area(lat=None, lng=None, text=None):
    """True if coordinates are clearly outside the greater SF Bay Area."""
    if lat is not None and lng is not None:
        try:
            la, ln = float(lat), float(lng)
            # Greater Bay Area bounding box (Santa Cruz / Gilroy to Santa Rosa / Napa, coast to Livermore)
            if not (36.85 <= la <= 38.65 and -123.15 <= ln <= -121.35):
                return True
        except (TypeError, ValueError):
            pass
    if text:
        low = text.lower()
        if any(k in low for k in (
            ", ny", "new york, ny", "brooklyn, ny", "los angeles, ca", "san diego, ca",
            "sacramento, ca", "seattle, wa", "portland, or", "las vegas, nv", "austin, tx",
            "chicago, il", "miami, fl", "boston, ma", "denver, co", "phoenix, az",
        )):
            return True
    return False


# Rough mid-channel longitude of SF Bay by latitude (south -> north). West of it is the Peninsula,
# east of it the East Bay. Interpolated linearly between points.
_BAY_MIDLINE = (
    (37.42, -121.97),
    (37.45, -122.00),
    (37.50, -122.08),
    (37.55, -122.13),
    (37.60, -122.18),
    (37.70, -122.25),
    (37.815, -122.34),
)


def _bay_midline_lng(la):
    pts = _BAY_MIDLINE
    if la <= pts[0][0]:
        return pts[0][1]
    for (la0, ln0), (la1, ln1) in zip(pts, pts[1:]):
        if la <= la1:
            return ln0 + (ln1 - ln0) * (la - la0) / (la1 - la0)
    return pts[-1][1]


def _sf_region_from_coords(lat, lng):
    """Lat/lng region classification for the SF Bay Area."""
    try:
        la, ln = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if sf_outside_area(la, ln):
        return "other"
    # San Francisco proper
    if 37.705 <= la <= 37.815 and -122.52 <= ln <= -122.355:
        return "sf"
    # North of the Golden Gate / San Pablo Bay: Marin, Sonoma, Napa, Solano
    if la > 38.05 or (la > 37.815 and ln < -122.38):
        return "north_bay"
    if la > 37.815:
        return "east_bay"  # Richmond, Berkeley, Walnut Creek, Concord
    # Santa Clara Valley and Santa Cruz. Mountain View / Los Altos count as Peninsula,
    # Milpitas as South Bay.
    if la < 37.42:
        return "peninsula" if ln <= -122.06 else "south_bay"
    if la < 37.47 and ln > -121.95:
        return "south_bay"
    return "east_bay" if ln > _bay_midline_lng(la) else "peninsula"


def sf_infer_city(venue, source="", geo=None, event=None):
    """Infer Bay Area region key ('sf', 'east_bay', 'peninsula', 'south_bay', 'north_bay', 'citywide', 'other')."""
    v = (venue or "").strip().lower()
    hay = f"{v} {(source or '').strip().lower()}"
    if geo:
        hay = f"{hay} {(geo.get('neighborhood') or '').lower()} {(geo.get('address') or '').lower()}"
    if event:
        hay = f"{hay} {(event.get('neighborhood') or '').lower()} {(event.get('address') or '').lower()} {(event.get('location') or '').lower()}"
        if not v or v in ("tba", "tbd", "various", "san francisco"):
            hay = f"{hay} {(event.get('name') or '').lower()}"

    if sf_outside_area(text=hay):
        return "other"

    # Check coordinates first if available on geo or event
    lat = (geo or {}).get("lat") if geo else None
    lng = (geo or {}).get("lng") if geo else None
    if lat is None and event:
        lat, lng = event.get("lat"), event.get("lng")
    if lat is not None and lng is not None:
        reg = _sf_region_from_coords(lat, lng)
        if reg and reg != "citywide":
            return reg

    # Postal code
    zc = _sf_city_from_zip(hay)
    if zc:
        return zc

    # Explicit region/city/venue needles
    for region, needles in SF_CITY_RULES:
        for n in needles:
            if len(n) <= 4:
                # Short needles ("sf,", "(sf)", "gamh") must stand alone; \b can't sit next to punctuation.
                if re.search(r"(?<![a-z0-9])" + re.escape(n.strip()) + r"(?![a-z0-9])", hay):
                    return region
            elif n in hay:
                return region

    return "citywide"


# SF ZIP codes that sit inside one subarea. Mixed ZIPs (94102 Tenderloin/Civic Center,
# 94107 SoMa/Potrero/Dogpatch, 94109 Nob Hill/Polk, 94118 Richmond/Golden Gate Park) are left
# to the venue and street needles.
_SF_ZIP_SUBAREAS = {
    **dict.fromkeys(("94110", "94114", "94131"), ("Mission / Castro", "sf_mission_castro")),
    **dict.fromkeys(("94103", "94105", "94158"), ("SoMa / Mission Bay", "sf_soma_mission_bay")),
    **dict.fromkeys(("94104", "94108", "94111"), ("Downtown / Union Sq", "sf_downtown_fidi")),
    **dict.fromkeys(("94115", "94123", "94129", "94133"), ("North Beach / Marina / Fillmore", "sf_north_beach_marina")),
    "94117": ("Haight / Golden Gate Park", "sf_haight_ggp"),
    **dict.fromkeys(("94116", "94121", "94122"), ("Sunset / Richmond", "sf_sunset_richmond")),
}


def sf_resolve_subarea(city, event, geo=None):
    """Map an SF or East Bay event to a neighborhood subarea (label, slug)."""
    if city not in SF_SUBAREA_DEFS:
        return (None, "")
    parts = [
        (event or {}).get("venue") or "",
        (event or {}).get("address") or "",
        (event or {}).get("neighborhood") or "",
        (event or {}).get("name") or "",
        (geo or {}).get("neighborhood") or "",
        (geo or {}).get("address") or "",
    ]
    blob = " ".join(parts).lower()

    if city == "sf":
        # Mission St runs from the Embarcadero through SoMa into the Mission District:
        # the street number says which.
        m = re.search(r"\b(\d{1,4})\s+mission\s+st", blob)
        if m:
            if int(m.group(1)) >= 1600:
                return ("Mission / Castro", "sf_mission_castro")
            return ("SoMa / Mission Bay", "sf_soma_mission_bay")
        zm = re.search(r"\b(941\d\d)\b", blob)
        if zm and zm.group(1) in _SF_ZIP_SUBAREAS:
            return _SF_ZIP_SUBAREAS[zm.group(1)]
        if any(k in blob for k in ("soma", "folsom", "howard st", "harrison st", "brannan", "mission bay", "chase center", "oracle park", "1015 folsom", "dna lounge", "audio sf", "halcyon", "monarch", "public works", "f8 ", "cat club", "the stud", "oasis", "yerba buena", "sfmoma", "moscone")):
            return ("SoMa / Mission Bay", "sf_soma_mission_bay")
        if any(k in blob for k in ("mission district", "the mission", "valencia", "castro", "noe valley", "the chapel", "el rio", "make-out", "knockout", "roxie", "new mission", "dolores", "bernal", "24th st")):
            return ("Mission / Castro", "sf_mission_castro")
        if any(k in blob for k in ("union square", "financial district", "fidi", "market st", "embarcadero", "ferry building", "nob hill", "chinatown", "tenderloin", "august hall", "warfield", "masonic", "punch line", "black cat", "great american music hall", "gamh", "regency", "orpheum", "curran", "golden gate theatre", "geary")):
            return ("Downtown / Union Sq", "sf_downtown_fidi")
        if any(k in blob for k in ("north beach", "marina", "cow hollow", "fillmore", "japantown", "fort mason", "presidio", "crissy", "fisherman's wharf", "pier 39", "pier 27", "cobb's", "cobbs", "bimbo's", "bimbos", "club fugazi", "city lights", "chestnut st", "union st", "pacific heights", "russian hill")):
            return ("North Beach / Marina / Fillmore", "sf_north_beach_marina")
        if any(k in blob for k in ("hayes valley", "civic center", "van ness", "sfjazz", "davies symphony", "war memorial", "herbst", "bill graham", "rickshaw stop", "asian art museum", "the function")):
            return ("Hayes Valley / Civic Center", "sf_hayes_civic")
        if any(k in blob for k in ("haight", "golden gate park", "de young", "cal academy", "academy of sciences", "botanical garden", "the independent", "divisadero", "nopa", "alamo square", "cole valley", "panhandle", "kezar")):
            return ("Haight / Golden Gate Park", "sf_haight_ggp")
        if any(k in blob for k in ("dogpatch", "potrero", "bottom of the hill", "the midway", "midway", "great northern", "minnesota st", "3rd st")):
            return ("Dogpatch / Potrero", "sf_dogpatch_potrero")
        if any(k in blob for k in ("sunset", "richmond", "balboa theater", "4 star", "lands end", "ocean beach", "legion of honor", "clement st", "irving st", "judah st")):
            return ("Sunset / Richmond", "sf_sunset_richmond")
        return ("Other SF", "sf_other")

    if city == "east_bay":
        if any(k in blob for k in ("oakland", "fox theater", "new parish", "yoshi's", "yoshis", "crybaby", "stork club", "starline", "paramount theatre", "lake merritt", "jack london", "temescal", "rockridge", "piedmont")):
            return ("Oakland", "eb_oakland")
        if any(k in blob for k in ("berkeley", "uc theatre", "greek theatre", "freight & salvage", "cornerstone", "ashkenaz", "924 gilman", "zellerbach", "haas pavilion")):
            return ("Berkeley", "eb_berkeley")
        return ("Other East Bay", "eb_other")

    return (None, "")


def sf_maps_link(venue, city):
    from urllib.parse import quote
    if not venue:
        return ""
    v_low = venue.lower()
    if ", ca" in v_low or "california" in v_low or "san francisco" in v_low or "oakland" in v_low or "san jose" in v_low or "berkeley" in v_low:
        return f"https://www.google.com/maps/search/?api=1&query={quote(venue)}"
    label = SF_CITY_LABELS.get(city)
    if not label or city in ("citywide", "other"):
        return f"https://www.google.com/maps/search/?api=1&query={quote(f'{venue}, San Francisco Bay Area, CA')}"
    return f"https://www.google.com/maps/search/?api=1&query={quote(f'{venue}, {label}, CA')}"


SF_DEAL_LINKS = [
    ("Funcheap SF (free & cheap events)", "https://sf.funcheap.com/"),
    ("SFPL Discover & Go (free museum passes)", "https://sfpl.discoverandgo.net/"),
    ("Free Museum Days in the Bay Area", "https://sf.funcheap.com/city-guide/monthly-free-museum-days/"),
    ("TodayTix SF (rush & lottery theater)", "https://www.todaytix.com/sf-bay-area/"),
    ("19hz Bay Area (EDM & underground)", "https://19hz.info/eventlisting_BayArea.php"),
]

SF_STATIC_LINKS = [
    ("DoTheBay", "https://dothebay.com/"),
    ("SF Recreation & Parks", "https://sfrecpark.org/calendar.aspx"),
    ("SFMOMA Calendar", "https://www.sfmoma.org/events/"),
    ("Exploratorium After Dark", "https://www.exploratorium.edu/visit/calendar/after-dark"),
    ("BART Service Advisories", "https://www.bart.gov/schedules/advisories"),
    ("Caltrain Schedules", "https://www.caltrain.com/schedules"),
]


SF_CONFIG = CityConfig(
    key="sf",
    slug="sanfrancisco",
    title="SF Bay Area Fun Events",
    short_name="SF Bay Area",
    tz_name="America/Los_Angeles",
    weather_lat=37.7749,
    weather_lng=-122.4194,
    weather_label="San Francisco",
    map_center=(37.7749, -122.4194),
    map_zoom=11,
    storage_prefix="sf_",
    asset_prefix="/",
    state_code="CA",
    city_labels=SF_CITY_LABELS,
    city_colors=SF_CITY_COLORS,
    default_cities=SF_DEFAULT_CITIES,
    default_view_cities=SF_DEFAULT_VIEW_CITIES,
    subarea_defs=SF_SUBAREA_DEFS,
    infer_city=sf_infer_city,
    resolve_subarea=sf_resolve_subarea,
    outside_area=sf_outside_area,
    maps_link=sf_maps_link,
    deal_links=SF_DEAL_LINKS,
    static_links=SF_STATIC_LINKS,
    description_template="Live, daily-updated calendar of {total:,} upcoming SF Bay Area events — concerts, comedy, nightlife, free things to do, and cultural happenings across San Francisco, East Bay, Peninsula, South Bay, and North Bay.",
    include_luckyseat=False,
    include_seo_directory=False,
    include_highlights=True,
    highlights_file="sf_highlights.json",
    banner_image="banner-sf.jpg",
    share_image="sf-share.jpg",
)


CITIES = {
    "sf": SF_CONFIG,
    "sanfrancisco": SF_CONFIG,
}


def get_city_config(key):
    if not key or key.lower() in ("nyc", "ny", "newyork"):
        return None
    return CITIES.get(key.lower())
