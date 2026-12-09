"""Where a styled hub page is: the NYC defaults, or the SF Bay Area.

comedy_hub (comedy, music, EDM, markets, theater), tech_hub and film_hub draw the same layout for both
cities. An HubArea carries what differs: time zone, the region filter (boroughs or Bay Area regions),
where map pins come from, the map's starting view and a few words of copy. NYC is the default
everywhere, so NYC pages render exactly as before.
"""
from dataclasses import dataclass, field
from typing import Callable, Optional
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class HubArea:
    key: str
    tz: ZoneInfo
    tz_name: str
    order: tuple            # region keys, in filter order; the last is the catch-all
    display: dict           # region key -> label with emoji (filters, list headers)
    short: dict             # region key -> plain label (film rows)
    filter_title: str       # "Borough" / "Region"
    name: str               # "NYC" / "Bay Area": short place name in copy
    long_name: str          # "New York" / "SF Bay Area"
    center: tuple           # (lat, lng, zoom) the map opens on
    geo: Callable           # event -> {"lat", "lng", "neighborhood", ...} or None
    venue_pages: bool = True        # events carry _venue_slug for ../venues/<slug>/
    fallback_venue: str = ""        # replaces the NYC profile's "NYC Comedy Club" etc. when set
    h1_suffix: str = ""
    store_prefix: str = "nycfun_"   # localStorage keys
    rooms: dict = field(default_factory=dict)   # comedy_hub kind -> profile overrides (big_rooms, ...)
    neighborhood: Optional[Callable] = None     # (region, event, geo) -> label, when geo has none
    highlights_file: str = "highlights.json"    # editor's picks (template._load_highlights)

    @property
    def is_default(self):
        return self.key == "nyc"


def _nyc_geo(e):
    from venues_geo import resolve_event_geo
    return resolve_event_geo(e)


def _nyc():
    from scrapers import EASTERN
    return HubArea(
        key="nyc", tz=EASTERN, tz_name="America/New_York",
        order=("manhattan", "brooklyn", "queens", "bronx", "staten_island", "citywide"),
        display={"manhattan": "🗽 Manhattan", "brooklyn": "🌉 Brooklyn", "queens": "🚇 Queens",
                 "bronx": "🏙️ The Bronx", "staten_island": "⛴️ Staten Island", "citywide": "📍 NYC"},
        short={"manhattan": "Manhattan", "brooklyn": "Brooklyn", "queens": "Queens", "bronx": "Bronx",
               "staten_island": "Staten Island", "citywide": "NYC"},
        filter_title="Borough", name="NYC", long_name="New York", center=(40.728, -73.988, 11), geo=_nyc_geo,
    )


NYC = _nyc()


# Bay Area rooms for the "Big ..." carousels (substring match on the lower-cased venue name)
SF_MUSIC_BIG_ROOMS = (
    "chase center", "oracle park", "bill graham", "the fillmore", "fillmore", "the warfield", "warfield",
    "masonic", "fox theater", "fox theatre", "greek theatre", "frost amphitheater", "shoreline",
    "sap center", "concord pavilion", "golden gate park", "the regency", "regency ballroom",
    "palace of fine arts", "davies symphony", "san jose civic", "the independent", "great american music hall",
    "august hall", "the uc theatre", "uc theatre", "the chapel", "bimbo's", "the midway",
)
SF_MUSIC_HEADLINE_ROOMS = ("chase center", "oracle park", "bill graham", "shoreline", "sap center",
                           "frost amphitheater", "greek theatre", "concord pavilion", "golden gate park")
SF_COMEDY_BIG_ROOMS = (
    "masonic", "the warfield", "warfield", "palace of fine arts", "curran", "orpheum", "golden gate theatre",
    "fox theater", "fox theatre", "davies symphony", "chase center", "sap center", "san jose civic",
    "herbst theatre", "nourse", "the regency", "regency ballroom", "bill graham", "city arts & lectures",
)
SF_EDM_BIG_ROOMS = (
    "bill graham", "chase center", "the midway", "1015 folsom", "audio", "temple", "public works",
    "the great northern", "monarch", "halcyon", "the warfield", "warfield", "fox theater", "fox theatre",
    "cow palace", "shoreline", "the regency", "regency ballroom", "masonic", "august hall",
)
SF_EDM_HEADLINE_ROOMS = ("bill graham", "chase center", "cow palace", "shoreline", "the midway", "fox theater",
                         "fox theatre", "the warfield", "warfield", "masonic")
# Nightclubs on that list: big DJs, but also nightly regulars (see comedy_hub PROFILES["edm"])
SF_EDM_CLUB_ROOMS = ("1015 folsom", "audio", "temple", "public works", "the great northern", "monarch", "halcyon")
SF_MAJOR_MARKETS = (
    "ferry plaza", "ferry building", "fort mason", "dickens fair", "cow palace", "heart of the city",
    "alemany", "jack london square", "union square", "civic center", "renegade", "west coast craft",
    "treasure island", "golden gate park", "oakland museum",
)
SF_THEATER_BIG_ROOMS = ("orpheum", "curran", "golden gate theatre", "war memorial opera house", "davies symphony",
                        "a.c.t.", "toni rembe", "berkeley rep", "san jose center for the performing arts",
                        "herbst theatre", "palace of fine arts")


def _sf_geo(e):
    from cities import sf_outside_area
    lat, lng = e.get("lat"), e.get("lng")
    if lat is None or lng is None:
        return None
    try:
        la, ln = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if sf_outside_area(lat=la, lng=ln):
        return None
    return {"lat": la, "lng": ln, "venue": e.get("venue") or "", "neighborhood": e.get("neighborhood") or "",
            "address": e.get("address") or ""}


def _sf_neighborhood(region, e, geo):
    from cities import sf_resolve_subarea
    label, _slug = sf_resolve_subarea(region, e, geo)
    return label or ""


def _sf():
    from cities import PACIFIC
    return HubArea(
        key="sf", tz=PACIFIC, tz_name="America/Los_Angeles",
        order=("sf", "east_bay", "peninsula", "south_bay", "north_bay", "citywide"),
        display={"sf": "🌉 San Francisco", "east_bay": "🌳 East Bay", "peninsula": "🚆 Peninsula",
                 "south_bay": "💻 South Bay", "north_bay": "🍇 North Bay", "citywide": "📍 Bay Area"},
        short={"sf": "SF", "east_bay": "East Bay", "peninsula": "Peninsula", "south_bay": "South Bay",
               "north_bay": "North Bay", "citywide": "Bay Area"},
        filter_title="Region", name="Bay Area", long_name="SF Bay Area", center=(37.79, -122.33, 9), geo=_sf_geo,
        venue_pages=False, fallback_venue="Bay Area venue", h1_suffix=" · SF Bay Area", store_prefix="sffun_",
        rooms={
            "comedy": {"big_rooms": SF_COMEDY_BIG_ROOMS},
            "music": {"big_rooms": SF_MUSIC_BIG_ROOMS, "headline_rooms": SF_MUSIC_HEADLINE_ROOMS},
            "edm": {"big_rooms": SF_EDM_BIG_ROOMS, "headline_rooms": SF_EDM_HEADLINE_ROOMS,
                    "club_rooms": SF_EDM_CLUB_ROOMS},
            "markets": {"big_rooms": SF_MAJOR_MARKETS},
            "theater": {"big_rooms": SF_THEATER_BIG_ROOMS},
            "highlights": {"h1": "Event Highlights", "fallback_venue": "Bay Area venue",
                           "big_rooms": SF_MUSIC_BIG_ROOMS + SF_THEATER_BIG_ROOMS + SF_COMEDY_BIG_ROOMS},
        },
        neighborhood=_sf_neighborhood,
        highlights_file="sf_highlights.json",
    )


SF = _sf()
