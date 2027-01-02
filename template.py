"""NYC Events — HTML rendering and template logic."""

import hashlib
import json
import os
import re
import unicodedata
from contextvars import ContextVar
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import html
from html import escape, unescape
from urllib.parse import quote, urlparse

from online_only import online_only
from scrapers import (
    EASTERN,
    CATEGORY_BUCKETS,
    ARTS_SUBCATEGORIES,
    LEGACY_BUCKETS,
    CATEGORY_STYLES,
    DEAL_LINKS,
    STATIC_LINKS,
    category_bucket,
    guess_category,
    infer_music_genre,
    title_or_venue_genre,
    MUSIC_CATEGORIES,
    MUSIC_GENRES,
    fetch_nyc_weather,
    fetch_luckyseat_nyc,
    is_closed_show,
    is_placeholder_or_closed_event,
    is_standing_exhibit,
    is_early_nye_promo,
    is_dropin_dance_class,
    _FEVER_ATTRACTION_RE,
    fever_category,
    is_daily_attraction,
    is_commercial_trip,
    is_dog_show,
    is_music_course,
    is_ticket_add_on,
    is_gallery_run,
    is_paid_class,
    is_santa_visit,
    _BOAT_CRUISE_RE,
    is_utility_event,
    is_kid_family_event,
    is_deal_event,
    special_note,
    is_service_ad,
    fix_doubled_url,
    is_wrong_listing,
    put_at_named_club,
    live_link,
    sanitize_event_url,
    BROADWAY_THEATRES,
    CINEMA_VENUES,
    known_venue_calendar,
    is_noon_placeholder_feed,
    _is_noon_at,
)
from holiday_themes import HOLIDAYS, HOLIDAY_KEYS, feed_note_html, feed_note_js, greeting_html, holiday_calendar, holiday_on, holiday_theme_css
from lgbtq import is_lgbtq_event
import follow_pages
import genre_hubs
import hosts
import near_copies
from newsletter import PAGE_SLUG as NEWSLETTER_SLUG, newsletter_signup_html
import area_pick
import clean_layout
import picks_strip
from pro_games import is_pro_game
import ux_home
from light_theme import LIGHT_THEME_CSS
from static_art import art_url
from scrapers import (  # noqa: E402
    theater_only_by_lookalike,
    drop_title_cancelled,
    film_only_by_health_screening,
    _venue_from_title_or_at,
    drop_overlapping_shifted_ends,
)
from scrapers import _TRIP_RE, _MARKET_OVERRIDABLE, admission_price, is_mario_film, is_mario_game, is_market_or_festival, keep_music_venue_category, meetup_paid_elsewhere, mentions_free
import sys
import place_guard
from venues_geo import _named_borough, resolve_event_geo, stale_address, ticket_town
from markets_hub import (
    is_market,
    is_vendor_festival,
    market_type,
    _markets_split,
    _market_hours,
    _render_market_card,
)


def render_hub_page(slug, dated, site_url=None, max_events=120):
    import seo
    return seo.render_hub_page(slug, dated, site_url=site_url, max_events=max_events)
import nyc_geo
from nyc_geo import TRISTATE_NEEDLES, borough_at, city_level_only, city_names_out, near_borough, neighborhood_boroughs, outside_area

# Buckets hidden until the visitor opts in (library ESL classes, job fairs, toddler storytimes,
# Fever's ad-like "experiences").
DEFAULT_UNCHECKED_BUCKETS = {"Dance Classes", "Classes & Services", "Kids & Family", "Deals & Specials", "Boat Parties & Cruises", "Ticketed Experiences"}

# Active CityConfig while rendering a non-NYC city subpage (e.g. /sanfrancisco/); None = NYC default.
# A ContextVar (not a module global) so concurrent renders on the threaded dev server can't mix cities.
_CITY: ContextVar = ContextVar("active_city", default=None)


def _active_city():
    return _CITY.get()


def _tz():
    city = _active_city()
    return city.tz if city is not None else EASTERN


def _resolve_geo(e):
    """Resolve event coordinates. For non-NYC cities, use the event's own lat/lng rather than NYC venue lookup."""
    city = _active_city()
    if city is not None:
        lat, lng = e.get("lat"), e.get("lng")
        if lat is not None and lng is not None:
            try:
                la, ln = float(lat), float(lng)
                if not city.outside_area(lat=la, lng=ln):
                    return {
                        "lat": la,
                        "lng": ln,
                        "venue": e.get("venue") or "",
                        "neighborhood": e.get("neighborhood") or "",
                        "address": e.get("address") or "",
                    }
            except (TypeError, ValueError):
                pass
        return None
    return resolve_event_geo(e)


CITY_RULES = [
    ("bronx", (
        "yankee stadium", "bronx zoo", "new york botanical garden", "nybg",
        "wave hill", "woodlawn", "bronx brewery",
        "lehman center for the performing arts", "lehman center", "lehman college",
        "clinton hall bronx", "the bronx", "south bronx", "riverdale", "concourse",
        "fordham", "pelham", "mott haven", "city island", "co-op city", "bronx",
    )),
    ("staten_island", (
        "snug harbor", "st. george theatre", "richmond county bank", "richmond county",
        "conference house",
        "staten island", "st. george", "tompkinsville", "new brighton",
    )),
    ("brooklyn", (
        "bk",   # "Roof Terrace BK"
        "brooklyn bowl", "elsewhere", "good room", "public records",
        "the bell house", "bell house", "littlefield", "music hall of williamsburg",
        "brooklyn steel", "warsaw", "brooklyn museum", "bric", "brooklyn flea",
        "smorgasburg (williamsburg)", "smorgasburg (prospect park)", "industry city",
        "baby's all right", "babys all right", "sultan room", "c'mon everybody",
        "market hotel", "our wicked lady", "barclays center", "barclays", "kings theatre",
        "brooklyn academy of music", "bam", "st. ann's warehouse", "pioneer works",
        "pete's candy store", "skinny dennis", "carmelo's", "union pool",
        "books are magic", "greenlight bookstore", "greenlight",
        "brooklyn public library", "bpl", "nitehawk cinema", "nitehawk", "union hall",
        "wonderville", "smashville", "the tiny cupboard", "tiny cupboard",
        "brooklyn comedy collective", "bcc",
        "house of yes", "brooklyn strategist", "the brooklyn strategist", "brooklyn brainery",
        "3 dollar bill", "three dollar bill",
        "xanadu roller arts", "xanadu",
        "eastville comedy club", "eastville comedy",
        "montague diner", "sweet catch bk", "vacations bar", "conor's goat", "conor’s goat",
        "keg & lantern", "brooklyn brewery", "other half brewing", "the wheelhouse",
        "vineapple café", "vineapple cafe", "gowanus gardens", "fancyfree", "nook",
        "superior ingredients", "bossa nova civic club", "bossa nova", "jupiter disco",
        "salsa salsa dance", "salsa salsa",
        "the keep", "young ethel", "box house hotel", "the box house", "transit museum", "java street", "brooklyn swings",
        "vanderbilt open streets", "vanderbilt ave open streets", "abolitionist place", "abolitionist place park", "domino park",
        "mccarren parkhouse", "flop house", "flop house comedy", "liz's book bar", "lizs book bar", "threes brewing",
        "silo brooklyn", "silo", "avant gardner", "brooklyn mirage", "the brooklyn mirage", "brooklyn made", "spectacle theater",
        "paragon", "honey's", "honeys", "gabriela", "mood ring", "prospect park alliance", "brooklyn bridge park",
        "brooklyn trivia", "265 4th ave", "269 4th ave", "prospect park board", "jalsa",
        "nyc resistor", "twenty sided store", "twenty sided", "brooklan", "spritzenhaus33", "spritzenhaus",
        "kent ale house", "old stone house", "ethical culture", "whoopsie daisy", "ange noir",
        "city league coffee", "center for fiction", "sip & play", "sip and play", "farm.one", "kings county",
        "royal palms", "barcade brooklyn", "jackbar", "sunshine laundromat", "chilo's", "chilos",
        "brooklyn", "bklyn", "williamsburg", "bushwick", "greenpoint", "dumbo",
        "bed-stuy", "bedford-stuyvesant", "crown heights", "prospect heights",
        "park slope", "gowanus", "red hook", "flatbush", "bay ridge",
        "fort greene", "clinton hill", "cobble hill", "carroll gardens",
        "boerum hill", "prospect park", "sunset park", "coney island", "downtown brooklyn",
    )),
    ("queens", (
        "knockdown center", "tv eye", "trans-pecos", "nowadays", "basement ny", "basement",
        "h0l0", "bar freda", "the windjammer", "windjammer", "gottscheer hall", "gottscheer",
        "topos bookstore", "topos",
        "forest hills stadium", "forest hills", "citi field", "flushing meadows",
        "moma ps1", "museum of the moving image", "socrates sculpture", "noguchi museum", "noguchi",
        "culture lab lic", "culture lab", "fifth hammer", "focal point beer", "focal point",
        "rockaway brewing", "gantry plaza",
        "kaufman astoria", "terraza 7", "terrasa 7", "queens public library", "qpl",
        "q.e.d.", "qed astoria", "qed", "grove 34", "bohemian hall", "bohemian beer garden",
        "the last word", "last word", "astoria swing", "astoria bookshop", "astoria park",
        "the gaf astoria", "the gaf", "small change", "the ditty", "albatross bar", "albatross",
        "sek'end sun", "sekend sun", "madam marie's", "madam marie", "heart of gold",
        "sweet afton", "the wolfhound", "wolfhound", "diamond dogs", "dominie's", "dominies",
        "judy & punch", "judy and punch", "mosaic", "31st avenue open street", "corner bistro east", "on the 7",
        "mom's astoria", "mom’s astoria", "oliver's astoria", "oliver’s astoria",
        "the bier & cheese collective", "bar dalia", "singlecut beersmiths", "singlecut",
        "sanger hall", "the skillman", "sunswick astoria", "sunswick", "alewife brewing", "alewife",
        "donovan's pub", "donovans pub", "claran's", "clarans",
        "34th avenue open street", "diversity plaza", "world's borough bookshop", "worlds borough",
        "flushing town hall", "queens museum", "queens theatre", "queens botanical garden", "queens botanical",
        "queens county farm", "queens farm", "louis armstrong house", "louis armstrong",
        "kupferberg center", "kupferberg", "colden auditorium", "lefrak concert hall",
        "new york hall of science", "hall of science", "nysci", "queens night market",
        "jamaica center for arts", "jcal", "jamaica performing arts", "jpac", "king manor",
        "hunters point south park", "hunters point waterfront", "hunters point",
        "kew & willow", "kew and willow", "astoria food pantry", "cobblestones pub",
        "pete's grill", "the queensboro", "bratwurst und bier", "queens college",
        "cucala dance", "cucala", "queens county", "break bar", "pig beach",
        "astoria trivia", "queens trivia",
        "queens", "astoria", "long island city", "lic", "flushing",
        "ridgewood", "sunnyside", "jackson heights", "woodside",
        "elmhurst", "east elmhurst", "corona", "rego park", "kew gardens", "briarwood",
        "maspeth", "middle village", "glendale", "woodhaven", "ozone park", "richmond hill",
        "howard beach", "broad channel", "fresh meadows", "oakland gardens", "floral park", "glen oaks",
        "college point", "whitestone", "douglaston", "little neck", "bellerose",
        "hollis", "st. albans", "queens village", "laurelton", "rosedale", "cambria heights",
        "bayside", "jamaica, ny", "jamaica ave", "rockaway", "far rockaway", "arverne", "jacob riis", "fort totten",
    )),
    ("manhattan", (
        "bowery ballroom", "mercury lounge", "webster hall", "terminal 5",
        "irving plaza", "racket nyc", "racket", "le poisson rouge", "lpr",
        "blue note", "caveat", "apollo theater", "apollo",
        "madison square garden", "msg", "radio city", "beacon theatre",
        "carnegie hall", "lincoln center", "david geffen hall", "alice tully hall", "jazz at lincoln center",
        "the slipper room", "slipper room", "bibliotheque", "the shed", "hudson yards",
        "metrograph", "roxy cinema", "angelika", "le bain", "skip the small talk",
        "village vanguard", "dizzy's",
        "comedy cellar", "central park", "summerstage",
        "union square greenmarket", "union square", "grand bazaar nyc", "grand bazaar",
        "the met", "metropolitan museum", "moma", "whitney", "guggenheim",
        "high line", "pier 17", "pier 57", "little island", "chelsea market",
        "town hall", "sony hall", "city winery nyc", "city winery",
        "cutting room", "joe's pub", "public theater", "film forum",
        "strand book store", "strand bookstore", "strand", "mcnally jackson",
        "bluestockings", "p&t knitwear", "housing works",
        "kgb bar", "the bitter end", "bitter end", "arlene's grocery", "arlenes grocery",
        "nublu", "drom", "terra blues", "symphony space", "new york comedy club",
        "tight pants comedy", "tight pants", "greenwich village comedy", "grisly pear", "st. marks comedy",
        "hex & company", "hex and company", "the uncommons", "uncommons",
        "chelsea art gallery", "chelsea gallery", "japan fes", "midnight runners",
        "magnet theater", "asylum nyc", "asylum",
        "new york public library", "nypl",
        "ifc center", "smalls jazz club", "smalls jazz", "manhattan trivia",
        "os nyc", "sobs", "s.o.b.", "sob's", "s.o.b.'s",
        "cafe wha?", "cafe wha", "pubkey", "houston hall", "bleecker street bar",
        "berlin", "night club 101", "culture club", "the culture club",
        "new world stages", "lena horne theatre", "lena horne",
        "chelsea bell", "the chelsea bell",
        "overlook", "american whiskey", "dolly's hell's kitchen", "dolly’s hell’s kitchen",
        "the broadway tavern", "t-squared social", "the hamilton", "faces & names",
        "talea beer co. — bryant park", "talea beer co.", "talea bryant park",
        "draught 55", "bareburger — hell’s kitchen", "bareburger hell's kitchen",
        "dutch fred's", "dutch fred’s", "the district", "due west", "motel no tell", "the high note",
        "reilly's plates & pours", "reilly’s plates & pours", "rocco's sports&rec", "rocco’s sports&rec",
        "ace bar", "milk & hops", "the dakota bar", "lion's head tavern", "lion’s head tavern",
        "the vale public house", "bardough", "the gaf east", "mom's midtown", "mom’s midtown",
        "lexington publick", "the factory 380", "valhalla bar", "the alvin public house",
        "drop off service", "the westbury", "the long hall", "bubby's", "bubby’s",
        "maiden lane", "cooper's craft", "cooper’s craft", "saluggi's east", "saluggi’s east",
        "triona's", "triona’s", "the mayfly", "mad dog & beans", "mama's bar", "mama’s bar",
        "mess hall – harlem", "mess hall harlem", "phil hughes", "blondie's sports", "blondie’s sports",
        "gramercy ale house", "e's bar", "e’s bar", "captain's bar", "captain’s bar",
        "phoenix bar", "the hunterian", "the five lamps", "the hairy lemon", "ryan maguire's", "ryan maguire’s",
        "the winslow", "scrappleland", "rose's r&r bar", "roses r&r bar", "sadie's ward", "sadie’s ward",
        "lily's", "lily’s", "ella's cafe", "ella’s cafe",
        "broadway", "off-broadway", "theater district", "theatre district",
        "gonzalez y gonzalez", "swing 46", "the back room", "back room",
        "mona's", "monas", "pieces bar", "the stonewall inn", "stonewall inn", "stonewall",
        "trivia a.d.", "trivia ad", "barcade", "galway hooker", "cellar dog", "juilliard",
        "somewhere nowhere", "the dl", "harbor nyc", "harbor new york", "230 fifth", "slate nyc", "slate ny", "nebula",
        "taj lounge", "taj ii", "club cache", "cache", "iguana nyc", "iguana",
        "ysbd", "you should be dancing", "frim fram", "danznik", "midtown swings", "hungarian house", "estonian house",
        "good shepherd", "kilowatt", "mehanata", "pangea", "connolly's", "connollys", "connolly",
        "ripley-grier", "prince george ballroom", "sara d roosevelt", "harlem swing dance", "harlem swing",
        "blues dance new york", "this week in swing nyc", "this week in swing",
        "washington square park", "garibaldi plaza", "hudson river park", "pier 45", "pier 76", "sunset salsa",
        "bella abzug park", "bella abzug", "pa' la calle", "pa la calle", "bryant park dance", "bryant park",
        "brookfield place", "port authority", "penn station", "gw bridge", "george washington bridge",
        "the hugh", "pearl studios", "adelante studios", "adelante", "nomad",
        "soho", "tribeca", "noho", "nolita", "chinatown", "lower east side", "les",
        "east village", "west village", "greenwich village", "chelsea",
        "meatpacking", "gramercy", "flatiron", "midtown", "times square",
        "hell's kitchen", "upper west side", "uws", "upper east side", "ues",
        "riverside park", "riverside drive", "79th street greenmarket", "amnh",
        "harlem", "morningside heights", "washington heights", "inwood",
        "battery park", "financial district", "fidi", "governors island",
        "columbus circle", "lincoln square", "meatpacking district",
        "manhattan", "new york, ny", "new york city", "new york", "nyc",
    )),
]

# Outer-borough parks and neighborhoods that NYC Parks / Meetup listings name without an address.
_EXTRA_CITY_NEEDLES = {
    "brooklyn": ("canarsie", "flatlands", "marine park", "sheepshead", "dyker", "bensonhurst", "gravesend",
                 "brighton beach", "east new york", "brownsville", "bergen beach", "mill basin", "owls head",
                 "mccarren", "domino park", "bargemusic", "fort greene park", "sunset park", "kaiser park", "floyd bennett"),
    "queens": ("forest park", "alley pond", "cunningham park", "kissena", "fort totten", "juniper valley",
               "baisley", "rockaway beach", "jacob riis", "astoria park", "gantry plaza"),
    "bronx": ("mill pond park", "van cortlandt", "crotona", "orchard beach", "soundview", "pelham bay", "ferry point",
              "bronx park", "st. mary's park", "claremont park", "starlight park", "concrete plant park"),
    "staten_island": ("greenbelt", "high rock", "clove lakes", "great kills", "wolfe's pond", "wolfes pond",
                      "tottenville", "silver lake park", "conference house", "freshkills", "fresh kills",
                      "willowbrook park", "lemon creek", "blue heron park", "staten island"),
    "manhattan": ("fort tryon", "highbridge park", "randall's island", "randalls island", "marcus garvey",
                  "tompkins square", "inwood hill", "morningside park", "riverside park", "carl schurz"),
}
CITY_RULES = [(city, tuple(needles) + _EXTRA_CITY_NEEDLES.get(city, ())) for city, needles in CITY_RULES]

CITY_LABELS = {
    "manhattan": "Manhattan",
    "brooklyn": "Brooklyn",
    "queens": "Queens",
    "bronx": "The Bronx",
    "staten_island": "Staten Island",
    "citywide": "Citywide / Location TBA",
    "other": "Outside NYC",
}

CITY_COLORS = {
    "manhattan": "#5d9bff",
    "brooklyn": "#e05a6b",
    "queens": "#f29e4c",
    "bronx": "#4ade80",
    "staten_island": "#a78bfa",
    "citywide": "#7dd3c0",
    "other": "#9aa3b2",
}

SUBAREAS_BY_CITY = {
    "manhattan": [
        ("les_ev", "East Village & LES", "🎸"),
        ("village_soho", "Greenwich Village & SoHo", "🍸"),
        ("midtown_chelsea", "Midtown & Chelsea", "🎭"),
        ("uws_lincoln", "Upper West & Lincoln Sq", "🌳"),
        ("ues_museums", "Upper East & Museums", "🏛️"),
        ("harlem_uptown", "Harlem & Uptown", "🎷"),
        ("fidi_tribeca", "FiDi & Tribeca", "⛵"),
        ("manhattan_other", "Other Manhattan", "📍"),
    ],
    "brooklyn": [
        ("williamsburg_gp", "Williamsburg & Greenpoint", "🎸"),
        ("bushwick_ew", "Bushwick & E. Williamsburg", "🎨"),
        ("dumbo_downtown", "DUMBO & Downtown BK", "🌳"),
        ("park_slope_gowanus", "Park Slope & Gowanus", "☕"),
        ("bedstuy_crown", "Bed-Stuy & Crown Heights", "🎺"),
        ("south_bk", "Coney Island & Bay Ridge", "🌊"),
        ("brooklyn_other", "Other Brooklyn", "📍"),
    ],
    "queens": [
        ("astoria_lic", "Astoria & Long Island City", "🍺"),
        ("flushing_ridgewood", "Flushing & Ridgewood", "🍜"),
        ("jh_sunnyside", "Jackson Heights, Sunnyside & Woodside", "🌮"),
        ("forest_hills_rockaway", "Forest Hills, Jamaica & Rockaways", "🌳"),
        ("queens_other", "Other Queens", "📍"),
    ],
    "bronx": [
        ("south_bronx", "South Bronx & Concourse", "🎺"),
        ("bronx_other", "Other Bronx", "📍"),
    ],
    "staten_island": [
        ("staten_island_all", "Staten Island", "🚢"),
    ],
    "citywide": [
        ("citywide_all", "Location TBA", "📍"),
    ],
    "other": [
        ("jersey_city", "Jersey City", "🗽"),
        ("nj", "Other New Jersey", "🌉"),
        ("long_island", "Long Island", "🏖️"),
        ("westchester_hv", "Westchester & Hudson Valley", "🍂"),
        ("ct", "Connecticut", "⛵"),
        ("outside_other", "Elsewhere", "📍"),
    ]
}

# Shown by default; "other" (outside the five boroughs) is opt-in via its chip.
# "citywide" = in NYC but no borough known (e.g. Meetups that show the venue to members only).
DEFAULT_CITIES = ("manhattan", "brooklyn", "queens", "bronx", "staten_island", "citywide")
DEFAULT_VIEW_CITIES = DEFAULT_CITIES  # the page opens on every borough
INLINE_CITIES = ("manhattan",)  # today's events built into the page; the other boroughs load right after it
_NO_BOROUGH = ("citywide", "other")
_OUTSIDE_LABELS = {slug: name for slug, name, _ in SUBAREAS_BY_CITY["other"]}


def resolve_subarea(city, event, geo=None):
    if (_cfg := _active_city()) is not None:
        return _cfg.resolve_subarea(city, event, geo=geo)
    if not geo:
        geo = resolve_event_geo(event)
    vn = (event.get("venue") or "").lower()
    src = (event.get("_source_venue") or "").lower()
    title = (event.get("title") or event.get("name") or "").lower()
    loc = (event.get("location") or event.get("address") or "").lower()
    neigh = (geo.get("neighborhood") or "").lower() if geo else ""
    blob = f"{vn} {src} {title} {loc} {neigh}"

    if city == "manhattan":
        if any(k in blob for k in ["east village", "lower east side", "les", "bowery", "mercury lounge", "rockwood", "pianos", "drom", "nublu", "berlin", "webster hall", "st. marks"]):
            return ("East Village & LES", "les_ev")
        if any(k in blob for k in ["greenwich village", "west village", "soho", "noho", "nolita", "comedy cellar", "le poisson rouge", "lpr", "village vanguard", "blue note", "cafe wha", "pubkey", "houston hall", "bleecker", "the bitter end", "duane park", "angelika", "galway hooker", "cellar dog"]):
            return ("Greenwich Village & SoHo", "village_soho")
        if any(k in blob for k in ["midtown", "chelsea", "hell's kitchen", "times square", "broadway", "hudson yards", "the shed", "high line", "madison square garden", "msg", "radio city", "carnegie hall", "sony hall", "town hall", "terminal 5", "irving plaza", "bryant park", "caveat", "asylum", "magnet", "cutting room", "james earl jones", "cort theatre", "lena horne", "helen hayes", "hayes theater", "palace theatre", "barcade chelsea"]):
            return ("Midtown & Chelsea", "midtown_chelsea")
        if any(k in blob for k in ["upper west side", "uws", "lincoln center", "lincoln square", "columbus circle", "david geffen", "alice tully", "merkin", "symphony space", "central park", "summerstage", "beacon theatre", "american folk art", "library for the performing arts", "juilliard"]):
            return ("Upper West & Lincoln Sq", "uws_lincoln")
        if any(k in blob for k in ["upper east side", "ues", "metropolitan museum", "the met", "guggenheim", "comic strip", "hungarian house", "frick", "cooper hewitt", "92ny", "92nd street y"]):
            return ("Upper East & Museums", "ues_museums")
        if any(k in blob for k in ["harlem", "apollo", "washington heights", "inwood", "united palace", "morningside", "columbia university", "smoke jazz"]):
            return ("Harlem & Uptown", "harlem_uptown")
        if any(k in blob for k in ["fidi", "financial district", "tribeca", "battery park", "brookfield", "pier 17", "governors island", "roxy cinema"]):
            return ("FiDi & Tribeca", "fidi_tribeca")
        if geo and geo.get("lat") is not None and geo.get("lng") is not None:
            lat, lng = geo["lat"], geo["lng"]
            if lat < 40.7355:
                if lat < 40.7155:
                    return ("FiDi & Tribeca", "fidi_tribeca")
                return ("Greenwich Village & SoHo", "village_soho") if lng < -73.994 else ("East Village & LES", "les_ev")
            if lat < 40.7685:
                return ("Midtown & Chelsea", "midtown_chelsea")
            if lat >= 40.796:
                return ("Harlem & Uptown", "harlem_uptown")
            return ("Upper West & Lincoln Sq", "uws_lincoln") if lng < -73.968 else ("Upper East & Museums", "ues_museums")
        return ("Other Manhattan", "manhattan_other")

    elif city == "brooklyn":
        if any(k in blob for k in ["williamsburg", "greenpoint", "brooklyn steel", "brooklyn bowl", "music hall of williamsburg", "baby's all right", "warsaw", "pete's candy store", "skinny dennis", "union pool", "nitehawk", "flop house", "national sawdust", "barcade brooklyn", "jackbar", "sunshine laundromat"]):
            return ("Williamsburg & Greenpoint", "williamsburg_gp")
        if any(k in blob for k in ["bushwick", "east williamsburg", "elsewhere", "avant gardner", "brooklyn mirage", "house of yes", "market hotel", "sultan room", "brooklyn monarch", "the meadows", "saint vitus"]):
            return ("Bushwick & E. Williamsburg", "bushwick_ew")
        if any(k in blob for k in ["dumbo", "downtown brooklyn", "fort greene", "brooklyn navy yard", "brooklyn academy of music", "bam", "st. ann's", "transit museum", "barclays center"]):
            return ("DUMBO & Downtown BK", "dumbo_downtown")
        if any(k in blob for k in ["park slope", "gowanus", "prospect heights", "the bell house", "littlefield", "union hall", "public records", "brooklyn museum", "prospect park", "barbes", "royal palms"]):
            return ("Park Slope & Gowanus", "park_slope_gowanus")
        if any(k in blob for k in ["bed-stuy", "bedstuy", "crown heights", "flatbush", "kings theatre", "c'mon everybody", "chilo's", "chilos"]):
            return ("Bed-Stuy & Crown Heights", "bedstuy_crown")
        if any(k in blob for k in ["coney island", "bay ridge", "sunset park", "industry city", "ford amphitheater"]):
            return ("Coney Island & Bay Ridge", "south_bk")
        if geo and geo.get("lat") is not None and geo.get("lng") is not None:
            lat, lng = geo["lat"], geo["lng"]
            if lat >= 40.703 and lng >= -73.968:
                return ("Bushwick & E. Williamsburg", "bushwick_ew") if lng >= -73.938 else ("Williamsburg & Greenpoint", "williamsburg_gp")
            if lat >= 40.684 and lng < -73.962:
                return ("DUMBO & Downtown BK", "dumbo_downtown")
            if lat >= 40.662 and lng < -73.958:
                return ("Park Slope & Gowanus", "park_slope_gowanus")
            if lat >= 40.655 and lng >= -73.958:
                return ("Bed-Stuy & Crown Heights", "bedstuy_crown")
            return ("Coney Island & Bay Ridge", "south_bk")
        return ("Other Brooklyn", "brooklyn_other")

    elif city == "queens":
        if any(k in blob for k in ["astoria", "lic", "long island city", "q.e.d.", "qed", "moma ps1", "museum of the moving image", "moving image", "socrates", "noguchi", "grove 34", "culture lab", "bohemian hall", "fifth hammer", "focal point", "singlecut", "hunters point", "gantry", "albatross", "the ditty", "judy & punch", "sek'end sun", "madam marie", "sunswick", "last word", "31st avenue", "break bar", "pig beach"]):
            return ("Astoria & Long Island City", "astoria_lic")
        if any(k in blob for k in ["flushing", "ridgewood", "maspeth", "corona", "citi field", "tv eye", "trans-pecos", "nowadays", "h0l0", "knockdown center", "basement", "bar freda", "windjammer", "gottscheer", "topos", "flushing town hall", "queens museum", "queens theatre", "queens botanical", "hall of science", "queens night market", "louis armstrong", "kupferberg"]):
            return ("Flushing & Ridgewood", "flushing_ridgewood")
        if any(k in blob for k in ["jackson heights", "sunnyside", "woodside", "elmhurst", "terraza 7", "terrasa 7", "alewife", "sanger hall", "the skillman", "donovan's", "34th avenue", "diversity plaza", "world's borough"]):
            return ("Jackson Heights, Sunnyside & Woodside", "jh_sunnyside")
        if any(k in blob for k in ["forest hills", "rego park", "kew gardens", "jamaica", "jcal", "rockaway", "far rockaway", "arverne", "bayside", "floral park", "queens farm", "queens county farm", "alley pond", "fort totten"]):
            return ("Forest Hills, Jamaica & Rockaways", "forest_hills_rockaway")
        return ("Other Queens", "queens_other")

    elif city == "bronx":
        if any(k in blob for k in ["south bronx", "concourse", "yankee stadium"]):
            return ("South Bronx & Concourse", "south_bronx")
        return ("Other Bronx", "bronx_other")

    elif city == "staten_island":
        return ("Staten Island", "staten_island_all")

    elif city == "citywide":
        return ("Location TBA", "citywide_all")

    area = outside_area(blob, (geo or {}).get("lat"), (geo or {}).get("lng"))
    return (_OUTSIDE_LABELS[area], area)


def _event_stable_id(e):
    title = (e.get("name") or "").strip().lower()
    venue = (e.get("venue") or e.get("_source_venue") or "").strip().lower()
    date_str = (e.get("date") or "")[:10]
    raw = f"{venue}|{title}|{date_str}"
    return "ev_" + hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


# An upstate New York ZIP (12xxx-14xxx: Albany, the Catskills, Rochester, Buffalo) ending the
# address part: AllEvents and Meetup feeds file a Lowe's food truck in Hornell or a Rochester salsa
# social under NYC. "Queens NY 13035 91st Avenue" is a house number, not a ZIP.
_UPSTATE_ZIP_RE = re.compile(r"\b(?:NY|New York),?\s+1[2-4]\d{3}(?:-\d{4})?(?=\s*(?:,|$|\)|USA\b|United States\b))", re.M)


def _upstate_ny_address(e):
    if re.search(r"(?i)\bfisher center at bard\b|\bannandale-on-hudson\b", f"{e.get('venue') or ''} {e.get('address') or ''}"):
        return True   # The Orchestra Now's home hall, two hours north; its New York City concerts stay
    return bool(_UPSTATE_ZIP_RE.search(f"{e.get('address') or ''}\n{e.get('venue') or ''}\n{e.get('location') or ''}"))


def _is_tristate(hay):
    # Strip "long island city" so Long Island City, Queens is never mistaken for Long Island (Nassau/Suffolk)
    h = city_names_out(f" {hay.lower()} ")
    for n in TRISTATE_NEEDLES:
        if n in h:
            return True
    return bool(_SUBURB_ZIP_RE.search(h))


_SUBURB_ZIP_RE = re.compile(r"\b(?:ny|new york)\s+(?:10[5-9]|115|11[7-9]|12\d)\d{2}\b")  # "Valley Stream, NY 11580"


def _city_from_zip(hay):
    m = re.search(r"\b(10[0-2]\d{2}|103\d{2}|104\d{2}|112\d{2}|1100[45]|11[1346]\d{2})\b", hay)
    if not m:
        return None
    zip_code = int(m.group(1))
    if 10001 <= zip_code <= 10282:
        return "manhattan"
    if 10301 <= zip_code <= 10314:
        return "staten_island"
    if 10451 <= zip_code <= 10475:
        return "bronx"
    if 11201 <= zip_code <= 11256:
        return "brooklyn"
    if 11004 <= zip_code <= 11697:
        return "queens"
    return None


# A title that names a town outside the city outright: "Pottery Party! [Westfield, NJ]",
# "Holiday Party at Stagehouse Tavern, Mountainside, NJ", "Long Island Speed Dating".
_TITLE_OUTSIDE_RE = re.compile(r"(?i),\s*(?:nj|ct)\b|\bnew jersey\b(?!\s+devils)|^long\s+island\b(?!\s+(?:city|iced|university))|"
                               r"^(?:jersey city|hoboken|newark|paramus|white plains|yonkers|new rochelle)\b(?=.*\b(?:crawl|party|speed dating|singles)\b)")


# A listing with no address, at a venue nobody has placed: the ticket link or the title is all that says where.
# ".../alanis-morissette-atlantic-city-new-jersey-01-02-2027/event/...", "First Dance, Newark", "NJ's #1 Sunday Night Party"
_URL_OUTSIDE_RE = re.compile(r"ticketmaster\.com/\S*-(?:new-jersey|connecticut|pennsylvania)-\d\d-\d\d-\d{4}/|resy\.com/cities/[a-z-]+-(?:nj|ct)/")
_TITLE_JERSEY_RE = re.compile(r"(?i)\b(?:newark|hoboken|montclair|paterson|jersey city)\b(?! (?:ave|avenue|st|street)\b)|\bin jersey\b|\bnj['’]s\b")


def _known_nyc_address(geo):
    """True when the pin came with its own street address and is inside the five boroughs."""
    return bool(geo and re.match(r"\s*\d", geo.get("address") or "") and not _is_tristate(geo["address"])
                and borough_at(geo.get("lat"), geo.get("lng")))


def _event_city(venue, source, geo=None, event=None):
    # "New Jersey Spiked Shoe Festival" at the Armory, or a team "vs ..., NJ" on its Bronx court, is in New York:
    # a street address or ZIP in the city beats the town a title names.
    if event and _TITLE_OUTSIDE_RE.search(event.get("name") or "") and not _known_nyc_address(geo):
        return "other"
    if event and not geo and not re.search(r"\d", event.get("address") or "") \
            and (_URL_OUTSIDE_RE.search(event.get("url") or "") or _TITLE_JERSEY_RE.search(event.get("name") or "")):
        return "other"
    return _event_city_inner(venue, source, geo, event)


def _event_city_inner(venue, source, geo=None, event=None):
    """Borough for an event. A map pin decides it when there is one (point-in-polygon against
    the borough boundaries; a pin outside the city is "other"). Without a pin, the event's own
    venue/address/neighborhood text is matched first and the source's name only as a last
    resort (a feed called "NYC Parks ..." used to put every unaddressed park event in
    Manhattan via the "nyc" needle)."""
    if (_cfg := _active_city()) is not None:
        return _cfg.infer_city(venue, source, geo=geo, event=event)
    if geo and geo.get("lat") is not None and geo.get("lng") is not None:
        own = f"{venue or ''} {(event or {}).get('address') or ''}".lower()
        at = borough_at(geo["lat"], geo["lng"])
        # AllEvents ends every address with the page it was found on ("420 W 203rd St, Bronx, NY" is in Inwood)
        page_area = at and (source or "").lower().startswith("allevents")
        if not page_area and not _is_tristate(own):
            # Only near the line, though: people mistype ZIPs
            zc = _city_from_zip(own)
            if zc and (at is None or near_borough(geo["lat"], geo["lng"], zc)):
                return zc  # an explicit ZIP beats a pin a few meters across a border (Wyckoff Ave)
            m = re.search(r"\b(brooklyn|queens|bronx|staten island|manhattan)\s*,\s*(?:ny|new york)\b", own)
            if m and (at is None or near_borough(geo["lat"], geo["lng"], m.group(1).replace(" ", "_"))):
                return m.group(1).replace(" ", "_")  # "Knockdown Center (Queens, NY)"
        return at or "other"
    city = _event_city_from(venue, "", geo, event)
    if city == "citywide" and (event or {}).get("borough") in CITY_LABELS:
        return event["borough"]  # the feed's own borough/area (DoNYC venue area, geocoded address)
    if city == "citywide" and source:
        city = _event_city_from(venue, source, geo, event)
    return city


def _event_city_from(venue, source, geo=None, event=None):
    v = (venue or "").strip().lower()
    hay = f"{v} {(source or '').strip().lower()}"
    if geo:
        hay = f"{hay} {(geo.get('neighborhood') or '').lower()} {(geo.get('address') or '').lower()}"
    if event:
        hay = f"{hay} {(event.get('neighborhood') or '').lower()} {(event.get('address') or '').lower()} {(event.get('location') or '').lower()}"
        if not v or v in ("nyc community location", "tba", "tbd", "various") or v.startswith("nyc meetup") \
                or "secret location" in v:  # "Sofar Sounds - Williamsburg" at "Sofar Sounds - Secret Location"
            hay = f"{hay} {(event.get('name') or '').lower()}"
    # 1. Definitively outside NYC
    if _is_tristate(hay):
        return "other"
    # 2. Match standard NYC Postal Codes
    zc = _city_from_zip(hay)
    if zc:
        return zc
    # 3. Match borough needle rules
    hit = _match_city_rules(hay)
    bare_city = hit and hit[1] == "new york, ny" and not re.search(r"\d", hay)  # "New York, NY", no street or ZIP
    if hit and (hit[1] in _GENERIC_NYC_NEEDLES or bare_city) and event:
        # Only "NYC" / "New York" matched: that's usually a feed's own name standing in for the venue
        # ("The Skint NYC (Ongoing)", "BlkTivity NYC", "CourseHorse NYC Classes"), not a Manhattan
        # address. A specific place in the title wins: "Shop Small Greenpoint Fall Crawl",
        # "Pickleball (Brooklyn)", "Roebling Rink at Brooklyn Bridge Park".
        title = (event.get("name") or "").lower()
        named = _title_borough(title)
        if named and named != "manhattan":
            return named
        if not named and not _says_new_york_place(venue, source, event) and not _MANHATTAN_TITLE_RE.search(title):
            return "citywide"  # nothing but "NYC" says where: Location TBA, not Manhattan
    if hit:
        return hit[0]
    return _city_from_town((event or {}).get("address")) or "citywide"  # in NYC as far as we know, borough unknown


_TOWN_STATE_RE = re.compile(r",\s*([^,\d]+?)\s*,\s*([a-z]{2})(?:\s+\d{5})?(?:\s*,\s*(?:usa|united states))?\s*$", re.I)


def _city_from_town(address):
    """Borough for an address ending in a city neighborhood, "other" for any other town
    ("60 Skyline Drive, Plainview, NY"), None when it doesn't end in a town and state."""
    m = _TOWN_STATE_RE.search(address or "")
    if not m or city_level_only(m.group(1)):
        return None
    town, state = m.group(1).strip().lower(), m.group(2).lower()
    if state != "ny":
        return "other" if state in ("nj", "ct", "pa", "vt", "nh", "ma", "ri", "me", "de", "md") else None
    hoods = {k.lower(): v for k, v in neighborhood_boroughs().items()}
    return hoods.get(town) or "other"


# Manhattan places that name themselves in a title ("Union Square Holiday Market" in a feed that gives no venue)
_MANHATTAN_TITLE_RE = re.compile(
    r"\b(?:union square|bryant park|central park|rockefeller center|hudson yards|times square|columbus circle|high line|"
    r"grand central|guggenheim|lincoln (?:square|center)|metropolitan museum|\bmoma\b(?! ps1)|madison square|herald square|"
    r"new museum|radio city|broadway|museum of (?:the city of new york|the american indian|natural history))\b", re.I)


def _says_new_york_place(venue, source, event):
    """False when the listing's venue and address name no place: empty, only "New York City"/"TBA", or
    the feed's own name standing in for the venue. "Bar 13 (New York, NY)" or "Slate NYC" is a place."""
    v = (venue or "").strip().lower()
    if (event or {}).get("address"):
        return True
    feed = (source or (event or {}).get("_source_venue") or "").strip().lower()
    if not v or v == "nyc parks" or v == feed and (v in _AGGREGATOR_SOURCE_NAMES or v == "posh nyc" or _MISDATED_AGGREGATOR_RE.match(v)):
        return False
    if re.match(r"(?:tba|tbd)\b|(?:secre\w* )?location\b|(?:addy|address)\b", v):
        return False
    if not re.search(r"\b(?:nyc|new york)\b", v):
        return False  # "The Bush" from a feed called "Posh NYC": only the feed says New York
    return not city_level_only(v) or v.replace(",", "") == "new york ny"


# Needles that only say "somewhere in New York City" (feed names, "New York, NY" addresses).
# "Manhattan" and a "New York, NY" address are real location info, so they aren't in this set.
_GENERIC_NYC_NEEDLES = frozenset(("new york city", "new york", "nyc"))


def _title_borough(title):
    """Outer borough a title names by place (whole words: a borough, neighborhood or park), else None.
    Venue names aren't used: "Sip & Play Friday's" at a lounge isn't the Park Slope café."""
    named = _named_borough(title)
    if named:
        return named
    for city, words in _EXTRA_CITY_NEEDLES.items():
        if any(re.search(r"\b" + re.escape(w) + r"\b", title) for w in words):
            return city
    return None


def _match_city_rules(hay):
    """(borough, needle) for the first CITY_RULES needle in hay, else None."""
    for city, needles in CITY_RULES:
        for n in needles:
            if len(n) <= 4:
                if re.search(r"\b" + re.escape(n) + r"\b", hay):
                    return city, n
            elif n in hay:
                return city, n
    return None


def _maps_link(venue, city):
    if (_cfg := _active_city()) is not None:
        return _cfg.maps_link(venue, city)
    if not venue:
        return ""
    if city in _NO_BOROUGH:
        return f"https://www.google.com/maps/search/?api=1&query={quote(venue)}"
    label = CITY_LABELS.get(city)
    v_lower = venue.lower()
    # If the venue already contains address components or borough names, do not append redundant labels
    if not label or f", {label.lower()}" in v_lower or f"({label.lower()})" in v_lower or ", ny" in v_lower or " new york" in v_lower:
        return f"https://www.google.com/maps/search/?api=1&query={quote(venue)}"
    return f"https://www.google.com/maps/search/?api=1&query={quote(f'{venue}, {label}, NY')}"


# Activities that are usually free ("open mic", "board games", "run club"). Only a hint: the venue
# may still charge, so a listed price, a ticket link or an admission-only venue outweighs it.
_FREE_ACTIVITY_RE = re.compile(
    r"\b("
    r"guestlist|"
    r"(?<!black )parade|"
    r"car-free|"
    r"open streets?|"
    r"open studios?|"
    r"summerstage|"
    r"celebrate brooklyn|"
    r"farmers? markets?|"
    r"greenmarket|"
    r"artisan markets?|"
    r"flea markets?|"
    r"craft markets?|"
    r"vintage markets?|"
    r"clothing swaps?|"
    r"book swaps?|"
    r"clean-?ups?|"
    r"book clubs?|"
    r"open mics?|"
    r"board games?|"
    r"storytimes?|"
    r"fun runs?|"
    r"run clubs?"
    r")\b",
    re.IGNORECASE,
)

# Sites that sell paid tickets, so a missing price there never means free ("Iliza Shlesinger:
# Free Nights & Weekends" is a tour name).
_PAID_SELLER_RE = re.compile(
    r"(?:^|[/.])(?:ticketmaster|livenation|axs|ticketweb|etix|seetickets|dice\.fm|tixr|showclix|prekindle|"
    r"holdmyticket|eventim|seatgeek|stubhub|vividseats|telecharge|ovationtix)\.",
    re.IGNORECASE,
)
# Any ticketing page, free or paid; enough to doubt a free guess drawn from an activity word.
_TICKET_LINK_RE = re.compile(
    r"(?:^|[/.])(?:eventbrite|tickettailor|simpletix|ticketleap|brownpapertickets|humanitix|universe|ludus|"
    r"seatengine|eventcombo|withfriends)\.|//tickets?\.|/tickets?(?:[/?#-]|$)|/checkout|/buy-tickets",
    re.IGNORECASE,
)
# Places where an activity is included with paid admission (storytime at a children's museum)
# or where open mics / shows usually charge door cover (comedy & jazz clubs).
_ADMISSION_VENUES = ("children's museum", "childrens museum", "museum of natural history", "hall of science",
                     "aquarium", "zoo", "botanic", "intrepid", "legoland",
                     "comedy club", "comedy in harlem", "the pit", "improv theater", "tiny cupboard",
                     "smalls", "mezzrow", "grisly pear")
# Paid attractions/organizers inside or named after Bryant Park (Le Carrousel is $5–$8/ride; Sofar Sounds is ticketed).
_BRYANT_PARK_PAID_RE = re.compile(
    r"\b(?:le\s+carrousel|carousel|sofar\s+sounds|skate\s+rental|igloo|bumper\s+cars|curling)\b", re.I
)
# NYC comedy clubs with a mandatory showroom drink/item minimum on top of ticket prices.
# Used both to flag "Free" listings as free-with-catch and to show the minimum on cards & feeds.
_CLUB_MINIMUMS = {
    "comedy cellar": "2-item min",
    "gotham comedy club": "2-drink min",
    "west side comedy club": "2-item min",
    "broadway comedy club": "2-drink min",
    "greenwich village comedy club": "2-drink min",
    "grisly pear": "2-item min",
    "eastville comedy club": "2-drink min",
    "comic strip live": "2-item min",
    "st. marks comedy club": "2-drink min",
}
_MIN_SPEND_CLUBS = tuple(_CLUB_MINIMUMS)

_FREE_DESC_PHRASES = [
    "admission: free",
    "admission is free",
    "free admission",
    "free event",
    "free and open",
    "free to attend",
    "free to the public",
    "all events are free",
    "no cover",
    "free entry",
    "complimentary admission",
    "complimentary entry",
    "free outdoor",
    "no tickets required",
    "free dance class",
    "free guestlist",
    "free rsvp",
    "free with rsvp",
    "free w/ rsvp",
    "free before 11",
    "free before 12",
    "free before midnight",
    "free entry before",
]


# "Free" about an extra, not about getting in ("FREE BUFFET", "Free Shirt Friday", "classes with free milonga").
_FREE_PERK_RE = re.compile(
    r"\bfree\s+(?:(?:welcome|champagne)\s+)?(?:drinks?|shots?|champagne|buffet|apps|appetizers|(?:t-?)?shirts?|milonga|slot play|"
    r"parking|biscuits?)\b", re.I)


def _says_free_entry(text):
    """mentions_free, minus the free extras."""
    return mentions_free(_FREE_PERK_RE.sub(" ", text or ""))


# A meal or a menu special posted as an event ("$15 Lunch Special", "Bottomless Brunch"). Its "Free" only means
# there's no door charge or that booking a table costs nothing; you still pay for the food.
_MEAL_RE = re.compile(
    r"\bbottomless\b|\bprix[- ]fixe\b|\bomakase\b|\ball[- ]you[- ]can[- ]eat\b|\bfeast of the (?:seven|7) fishes\b|"
    r"\b(?:holiday|dinner|lunch|brunch) buffet\b|\bdinner show\b|\b(?:lunch|brunch|dinner) specials?\b|^\W*(?:the )?best b(?:irth)?['’]?day specials?\b", re.I)
# These can also be the backdrop of a free event ("$1 Wings & Karaoke", "Jazz Brunch"), so an activity in the name wins.
_FOOD_NAME_RE = re.compile(
    r"\b(?:lunch|brunch|dinner)\b|\btaco tuesdays?\b|\bwing wednesdays?\b|\b(?:half|1/2)[- ]?(?:off|priced?)\b|"
    r"\bhappy hour deals?\b|\bfree biscuits?\b|"
    r"\$\d+(?:\.\d\d)?\s+(?:\S+\s+)?(?:oysters?|wings?|tacos?|burgers?|pizzas?|apps|appetizers|cocktails?|martinis?|margaritas?)\b", re.I)
_ACTIVITY_RE = re.compile(
    r"\b(?:comedy|stand-?up|improv|music|jazz|bluegrass|concert|band|dj|party|parties|drag|trivia|bingo|kar(?:ao|oa)ke|open mic|games?|"
    r"danc(?:e|ing)|bailamos|bailemos|salsa|bachata|tango|show|session|entertainment|watch|class|workshop|talks?|discussion|tour|walk|run|"
    r"book|film|movie|meet-?up|social|mixer|networking|training|tech|founders?|leaders?|games|service|mass|worship)\b", re.I)
# Meals somebody else pays for, or that everyone brings.
_SHARED_MEAL_RE = re.compile(
    r"\bhomemade\b|\bpot-?luck\b|\bblood\b|\bgiveaway\b|\bluncheon\b|\bseniors?\b|\bveterans?\b|"
    r"\bcommunity (?:meal|dinner|lunch|brunch|supper|breakfast)\b|\bsoup kitchen\b|\bfood (?:pantry|drive|distribution)\b", re.I)
_FREE_DOOR_RE = re.compile(r"\bno cover\b|\bfree (?:entry|entrance|admission|to attend|and open)\b|\badmission is free\b", re.I)


def _is_paid_meal(e):
    """True when the event is a meal or a food special that you pay for, whatever its price field says."""
    name = e.get("name") or ""
    desc = e.get("description") or ""
    if not _MEAL_RE.search(name):
        if not _FOOD_NAME_RE.search(name) or _ACTIVITY_RE.search(name):
            return False
        if (e.get("category") or "") in ("music", "comedy", "theater", "dance", "clubbing", "party"):
            return False   # "Brunch: Eddie Seville" is a free set over brunch
    if _says_free_entry(name) or _SHARED_MEAL_RE.search(f"{name} {desc}") or _FREE_DOOR_RE.search(desc):
        return False
    # Hosts invite you to these ("Finance Leaders' Dinner"), so a free one is free
    return not re.search(r"(?:^|[/.])(?:lu\.ma|luma\.com|partiful\.com)/", e.get("url") or "", re.I)


def _free_signal(e):
    """True when the listing says getting in costs nothing (before any catch is weighed)."""
    price = _effective_price(e).lower()
    if price:
        if any(k in price for k in ["free", "no cover", "complimentary", "pay what you can"]):
            return True
        if price in ("0", "$0", "$0.00", "0.00"):
            return True
        if re.search(r"\$[1-9]", price):
            return False

    # Another listing of the same event names a price ("$5" on the venue's page).
    alts = e.get("_alt_sources") or []
    if not price and any(re.search(r"\$\s?[1-9]", a.get("price") or "") for a in alts):
        return False

    name = (e.get("name") or "").lower()
    desc = (e.get("description") or "").lower()
    source = (e.get("_source_venue") or "").lower()
    venue = (e.get("venue") or "").lower()
    urls = [e.get("url") or ""] + [a.get("url") or "" for a in alts]

    if any(_PAID_SELLER_RE.search(u) for u in urls):
        return False

    if any(k in source or k in venue for k in [
        "library", "nypl", "bpl", "parks free", "summerstage",
        "greenmarket", "union square greenmarket", "garibaldi plaza", "sunset salsa",
        "pa' la calle", "pa la calle", "open streets", "abolitionist place",
        "hunters point waterfront", "domino park waterfront"
    ]):
        return True
    if ("bryant park" in source or "bryant park" in venue) and not _BRYANT_PARK_PAID_RE.search(name):
        return True

    if _says_free_entry(name):
        return True

    if any(p in desc for p in _FREE_DESC_PHRASES):
        return True

    if _FREE_ACTIVITY_RE.search(name):
        sells_tickets = any(_TICKET_LINK_RE.search(u) for u in urls)
        charges_admission = any(k in venue or k in source for k in _ADMISSION_VENUES)
        # With no price given, any amount in the text ("show up at the Producers Club. $5") is reason enough to doubt
        return not (admission_price(desc) or _ANY_AMOUNT_RE.search(desc) or sells_tickets or charges_admission)

    return False



# Any dollar amount except a prize or a discount ("earn a $1 gift card per book", "$50 bar tab for the winners").
_ANY_AMOUNT_RE = re.compile(r"\$\s?[1-9][\d,]*(?:\.\d+)?(?![\d,.]*\d)(?!\s*(?:gift|prize|in prizes|off\b|bar tab|cash prize))", re.I)
# "Free" that isn't: the event is included with a paid ticket, or only some people get in free.
_NOT_FREE_RE = re.compile(
    r"\b(?:included\s+with|free\s+with|with|price\s+of)\s+(?:paid\s+|museum\s+|general\s+|regular\s+)?admission\b|"
    r"admission to the grounds|\bfree (?:for|to) (?:ages|kids|children|members|students|seniors|veterans|those|under)\b|"
    r"\bmembers?[- ]only\b|\bmember[- ]exclusive\b",
    re.I,
)
# Free to get in, but you must buy something ("1-drink min", "FREE show (w/ one item minimum)").
_MIN_SPEND_RE = re.compile(
    r"\b(?:(?:\d|one|two)[- ]?(?:drink|item)|drink|food|item|bar)\s+min(?:imum|\.|\b)|"
    r"\b(?:\d|one|two)[- ]?(?:drink|item)\s+min|minimum (?:purchase|spend|food|drink)|purchase required",
    re.I,
)
_NO_MIN_RE = re.compile(r"\bno\s+(?:\w+\s+){0,3}minimums?\b", re.I)
# The listing's own words ask for money, whatever its price field says. Checked in December 2026 against every event
# marked free: Meetup calls an event free whenever Meetup itself doesn't collect the fee ("$5 for 5 minutes", poker
# buy-ins, a $30 dinner), and some organizers post the paid tickets somewhere else.
_PAY_ANYWAY_RE = re.compile(
    r"\$\s?\d+(?:\.\d\d)?\s*(?:for\s+(?:\d+|one|five)\s+(?:min|song)|if you (?:arrive|sign)|includes? \d|to (?:attend|enter|play|join|perform)|"
    r"at the door|cover\b|entry|admission|per person|pp\b|cash|prix fixe|(?:bottomless )?brunch|buy-?in)|"
    r"\$\s?\d+(?:\.\d\d)?\s*(?:&|and)\s*under!|\$\s?\d+(?:\.\d\d)?\s+(?:ayce|ramen|\w+day soccer|soccer)|"
    r"\b(?:soccer|futsal|basketball|volleyball|pickleball|softball|kickball|dodgeball)\b[^.$\n]{0,12}[-–(]\s?\$\s?[1-9]\d?\b(?!\s*(?:prize|k\b))|"
    r"\$?\d+\s?[/-]\s?\$?\d+\s+(?:nlh?|no[- ]limit|pot[- ]limit|plo)\b|\b(?:hold'?em|omaha|poker)\b.*\b(?:game|rake)\b|"
    r"(?:cost|fee|price|cover|tickets?)\s*(?::|is|are)\s*\$\s?[1-9]|all you can eat[^.$]{0,30}\$\s?[1-9]|prix fixe|"
    r"\b(?:to attend,? )?(?:get|buy) (?:your )?tickets (?:to this event|at\b|here\b|on\b)|must use this link|and the cover charge|场地费|"
    r"\$\s?\d+[^.$\n]{0,25}\bget in free\b|\bdues must be paid\b|\bpayment process\b|\bfor this dinner\b|\bwetravel\.com\b|现价|\$\s?\d+\s*/\s*人|"
    r"\b\d{1,2}-day\b[^.]{0,60}\b(?:adventure|safari|retreat|getaway)\b|"
    r"\bladies free\b(?!\s+(?:entry\s+)?(?:before|until|till|b4)\b)|\bfree for (?:the )?(?:ladies|audience members under)",
    re.I,
)
# A meal out arranged on Meetup: joining costs nothing, dinner does
_MEETUP_MEAL_RE = re.compile(
    r"\b(?:dinner|brunch|lunch|ayce|omakase|hot ?pot|dim sum|izakaya|ramen|sushi|bbq|steak ?house|restaurant|food crawl|"
    r"bar crawl|ski|snowboard|broadway|theat(?:er|re) outing|cruise(?! run)|escape room|bowling)\b", re.I)
# ... and groups that only meet over a meal ("ethnyc-dining-out-meetups", "manhattan-ethnic-foodies")
_MEETUP_MEAL_GROUP_RE = re.compile(r"meetup\.com/[^/]*(?:dining|dinners|foodies|restaurants?)\b[^/]*/", re.I)
_BUY_SOMETHING_RE = re.compile(r"\$\s?\d+(?:\.\d\d)?\s+(?:\w+\s+){0,2}(?:purchase|minimum|min\b)|\bwith \$\s?\d+ (?:bar )?purchase", re.I)
# A free tier next to paid ones ("Free - $28.52", "No cover / $10"): most people will pay, so it isn't free.
_FREE_TIER_RE = re.compile(r"(?:free|no cover)\s*(?:[-–/]|or|to)\s*\$\s?[1-9]", re.I)
# Free only early in the night ("Free before 11PM", "Ladies free b4 1am").
_FREE_EARLY_RE = re.compile(r"free (?:entry )?(?:before|until|till|b4) \d", re.I)


def _effective_price(e):
    """Display price for an event, correcting stale 'Free' labels contradicted by the description."""
    price = (e.get("price") or "").strip()
    if price.lower() == "free":
        desc = e.get("description") or ""
        name = e.get("name") or ""
        if not _MIN_SPEND_RE.search(_NO_MIN_RE.sub(" ", f"{name} {desc}")):
            extracted = admission_price(desc)
            if extracted and not mentions_free(name):
                return extracted
            if "meetup.com" in (e.get("url") or "").lower() and meetup_paid_elsewhere(desc):
                return ""
    return price


def _free_kind(e):
    """How free an event is:
    "free"     costs nothing to attend;
    "no_cover" no door charge at a bar or club (you get in for $0, but you're expected to order);
    "catch"    free, but only with a drink/item minimum or before a set hour (still counts as free);
    "tier"     the cheapest of several ticket tiers ("Free - $28.52"), so not free;
    None       paid, unknown, or free only with paid admission.
    """
    price = _effective_price(e)
    desc = e.get("description") or ""
    name = e.get("name") or ""
    if _NOT_FREE_RE.search(price) or (not price and _NOT_FREE_RE.search(f"{name} {desc}")):
        return None
    # A bare "Free" from a feed that calls everything free (NYC Parks, WP Tribe, Luma) loses to the
    # listing's own words ("Free with admission to the grounds", "Members-Only") and to another listing's ticket price ("$35").
    if price.lower() in ("free", "free!"):
        if _NOT_FREE_RE.search(f"{name} {desc}") or any(
                re.match(r"\s*(?:from\s+)?\$\s?[1-9]", a.get("price") or "", re.I)
                for a in e.get("_alt_sources") or []):
            return None
    if not _free_signal(e) or _is_paid_meal(e):
        return None
    if not _says_free_entry(name) or re.search(r"\bladies free\b", name, re.I):
        text = f"{name} {desc}".replace("\uff04", "$")
        if _BUY_SOMETHING_RE.search(text):
            return "catch"
        if _PAY_ANYWAY_RE.search(text):
            return None
        if (_MEETUP_MEAL_GROUP_RE.search(e.get("url") or "")
                or ("meetup.com" in (e.get("url") or "") and _MEETUP_MEAL_RE.search(name))) \
                and not re.search(r"\b(?:homemade|potluck|blood drive)\b", name, re.I) and not mentions_free(desc):
            return None
    if _FREE_TIER_RE.search(price) or _FREE_TIER_RE.search(name) or (not price and _FREE_TIER_RE.search(desc)):
        return "tier"
    if _FREE_EARLY_RE.search(price) or _FREE_EARLY_RE.search(name) or _FREE_EARLY_RE.search(desc):
        return "catch"
    # "Tickets: $40 at the door ... no cover charge to enjoy cocktails at the bar" or "Tickets: RESY ... Bar Hours: no cover" is a paid show.
    if not price and not mentions_free(name) and (
            admission_price(desc)
            or (re.search(r"\btickets?\s*(?::\s*\S|here\b)", desc, re.I) and re.search(r"\bno cover\b", desc, re.I))):
        return None
    if _MIN_SPEND_RE.search(_NO_MIN_RE.sub(" ", f"{price} {name} {desc}")):
        return "catch"
    v_src = f"{e.get('venue') or ''} {e.get('_source_venue') or ''}".lower()
    if any(k in v_src for k in _MIN_SPEND_CLUBS):
        return "catch"
    pl = price.lower()
    if pl.startswith("no cover") or (not pl and "no cover" in f"{name} {desc}".lower()
                                     and not re.search(r"\bfree\b", f"{name} {desc}", re.I)):
        return "no_cover"
    return "free"


_NO_COVER_TIP = "No cover: no charge at the door. It's a bar or club, so plan to buy a drink."
_FREE_CATCH_TIP = "Free with a catch: a drink or item minimum, or free only early. Check the listing."


def _is_event_free(e):
    """Free to get in: "free", "no cover" (no door charge), or free with a small catch (drink minimum, early entry)."""
    return _free_kind(e) in ("free", "no_cover", "catch")


_LUCKYSEAT_NOT_LOTTERY_RE = re.compile(r"brunch|dueling pianos?", re.I)


# Sidebar "Featured Guides": only full guide pages whose listings run one per row under
# date and borough headings. Generic keyword listings (jazz/, books/, ...) aren't listed here.
FEATURED_GUIDES = [
    # Only curated pages: the shared carousel hubs (comedy_hub PROFILES), film, highlights, the
    # visitor's guide and the checked summer-camps list. The plain list hubs (free, jazz, art, talks,
    # food-drink, trivia, board-games, run-clubs, outdoors, tech) stay up but aren't featured until
    # they get a carousel page. Kept in step with boston_events.
    ("✨", "Curated picks", "#f5c35b", [
        ("highlights/", "Highlights: the best picks each day"),
        ("things-to-do/", "Things to do in NYC: visitor's guide"),
        ("free-museum-days/", "Free museum days, by who gets in free"),
    ]),
    ("🎵", "Music & shows", "#a78bfa", [
        ("music/", "Live music & concerts"),
        ("theater/", "Broadway, off-Broadway & theater"),
        ("comedy/", "Stand-up, improv & open mics"),
        ("film/", "Film: showtimes, 35mm & special screenings"),
    ]),
    ("⚡", "DJ & Electronic", "#00f0ff", [("dance-parties/", "Dance parties, club nights & a map"), ("edm/", "EDM, house & techno")]),
    ("🛍️", "Markets & Festivals", "#ff8f75", [("markets-festivals/", "Farmers markets, fleas & craft fairs")]),
    ("👪", "For parents", "#f27e9a", [
        ("kids-family/", "Kids & family events"),
        ("summer-camps/", "Summer camps in NYC"),
    ]),
]
HOLIDAY_GUIDE = ("🎄", "Holiday season", "#2f9e5b", [
    ("holiday/", "Christmas markets, lights, shows & New Year's Eve"),
])


# The /holiday/ page stays up (search traffic, the visitor guide's Winter link) but isn't featured on the home
# page: Markets & Festivals is the better-looking page and carries the holiday markets. Set True to feature it again
# from November to the season's end.
FEATURE_HOLIDAY_GUIDE = False


def _featured_guides(today=None):
    """FEATURED_GUIDES, with the holiday guide second in season when FEATURE_HOLIDAY_GUIDE is on."""
    import holiday_hub
    today = today or datetime.now(_tz()).date()
    in_season = today.month in (11, 12) or (today.month == 1 and today <= holiday_hub.season_end(today))
    if FEATURE_HOLIDAY_GUIDE and in_season:
        return _with_new_years(FEATURED_GUIDES[:1] + [HOLIDAY_GUIDE] + FEATURED_GUIDES[1:], today)
    return _with_new_years(FEATURED_GUIDES, today)


def _with_new_years(guides, today):
    """New Year's Eve first, while it's in season (new_years.in_season)."""
    import new_years
    return [("🥂", "This week", "#f5c542", [(f"{new_years.SLUG}/", "New Year's Eve: picks, parties & free events")])] + guides if new_years.in_season(today) else guides


def _featured_guides_html(today=None):
    cats = "".join(
        f'<div class="useful-cat useful-featured" style="margin-bottom:12px"><div class="useful-cat-head" style="color:{color}">'
        f'{escape(label)}</div><ul>'
        + "".join(f'<li><a href="{href}">{escape(text)}</a></li>' for href, text in links)
        + "</ul></div>"
        for icon, label, color, links in _featured_guides(today)
    )
    return f'''
        <div class="useful-inner useful-featured-guides">
          <h3>Featured Guides</h3>
          {cats}
        </div>'''



_GUESTLIST_RE = re.compile(
    r"\b(guestlist|guest-list|free rsvp|rsvp free|free with rsvp|free w/ rsvp|free before|free entry before|complimentary ticket|vip guestlist)\b",
    re.IGNORECASE,
)


def _is_event_guestlist(e):
    source = (e.get("_source_venue") or "").lower()
    if any(k in source for k in [
        "guestlist", "free rsvp",
    ]):
        return True
    name = (e.get("name") or "").lower()
    price = (e.get("price") or "").lower()
    desc = (e.get("description") or "").lower()
    if re.search(r"\$\s?[1-9]", price) and not re.search(r"free|no cover", price):
        return False  # a paid ticket, whatever the description says about guestlists
    if _GUESTLIST_RE.search(name) or _GUESTLIST_RE.search(price) or _GUESTLIST_RE.search(desc):
        return True
    return False


_SOLD_OUT_PRICE_RE = re.compile(r"[\(\[]?\s*\bsold[\s-]*out\b!*\s*[\)\]]?", re.I)
_AVAILABILITY_KEYS = ("sold_out", "waitlist", "series")


_NON_CLUB_SHOW_RE = re.compile(r"\b(lectures? on tap|after5nyc|magic|karaoke|trivia|open mic|workshop|class|intensive|drink packages?|open bar|pitch night)\b", re.I)


def _apply_club_minimum(e):
    """Note mandatory drink/item minimums on a finished NYC comedy club stand-up card (skipping third-party
    talks/magic/karaoke/open-mics/courses/drink packages or shows that say no minimum). Only after copies are
    merged: written on a listing with no price, the note would count as one and keep out a copy's real price."""
    cat = (e.get("category") or "").lower()
    if cat and cat != "comedy":
        return e
    v_src = f"{e.get('venue') or ''} {e.get('_source_venue') or ''}".lower()
    min_label = next((lbl for club, lbl in _CLUB_MINIMUMS.items() if club in v_src), None)
    if not min_label:
        return e
    text = f"{e.get('name') or ''} {e.get('description') or ''}"
    if _NO_MIN_RE.search(text) or _NON_CLUB_SHOW_RE.search(e.get("name") or ""):
        return e
    price = (e.get("price") or "").strip()
    if re.search(r"\b(min(?:imum)?|drink|item)\b", price, re.I):
        return e
    if re.fullmatch(r"\$0(?:\.00)?", price):
        price = "Free"
    noted = {**e, "price": f"{price} + {min_label}" if price else min_label}
    if _is_event_free(noted) == _is_event_free(e):   # the note never changes whether a show counts as free
        e["price"] = noted["price"]
    return e


def _normalize_sold_out_price(e):
    """Some sources (and older cached listings) put the sell-out in the price: "Sold Out",
    "$25 (sold out)". Move it to the sold_out flag so the price and free checks see a real price."""
    price = e.get("price")
    if isinstance(price, str) and _SOLD_OUT_PRICE_RE.search(price):
        rest = re.sub(r"\s+", " ", _SOLD_OUT_PRICE_RE.sub(" ", price)).strip(" -–·,;:|")
        e["price"] = rest or None
        e["sold_out"] = True
    return e


def _copy_availability(src, dst):
    for key in _AVAILABILITY_KEYS:
        if src.get(key):
            dst[key] = True
        else:
            dst.pop(key, None)


# label, tooltip
SOLD_OUT_LABELS = {
    "sold_out": ("Sold out", "No tickets left on the ticket site."),
    "waitlist": ("Waitlist", "Sold out, but the ticket site has a waitlist you can join."),
    "rsvp_full": ("RSVP full", "The free RSVPs are taken on the ticket site. Walk-ins are often still "
                               "welcome at openings and receptions; check the event page."),
}


def sold_out_state(e, recurring=False):
    """How to show a sold-out listing: "sold_out" (paid, no tickets left), "waitlist", "rsvp_full"
    (a free RSVP that filled up), or None when there's nothing worth saying. A weekly party whose
    free guestlist tier ran out still lets people in at the door, so it gets no label at all (a
    weekly storytime or workshop that's full does)."""
    if not e.get("sold_out"):
        return None
    guestlist = _is_event_guestlist(e)
    free_tier = guestlist or _free_signal(e)
    nightlife = guestlist or category_bucket(e.get("category")) == "Music & nightlife"
    if free_tier and nightlife and (recurring or e.get("series")):
        return None
    if e.get("waitlist"):
        return "waitlist"
    return "rsvp_full" if free_tier else "sold_out"


def sold_out_badge(state):
    if not state:
        return ""
    label, tip = SOLD_OUT_LABELS[state]
    return f'<span class="avail avail-{state.replace("_", "-")}" title="{escape(tip)}">{label}</span>'


def _listing_state(e):
    """sold_out_state as the page showed it (render_page knows whether the event repeats weekly)."""
    return e["_avail"] if "_avail" in e else sold_out_state(e)


def listing_sold_out(e):
    """True when the page shows this listing as sold out, full or waitlist-only."""
    return bool(_listing_state(e))


def price_with_availability(e):
    """Price text with the sell-out noted, for feeds and plain-text roundups: "$25 (sold out)"."""
    price = (e.get("price") or "").strip()
    state = _listing_state(e)
    if not state:
        return price or None
    label = SOLD_OUT_LABELS[state][0]
    return f"{price} ({label.lower()})" if price else label


_NYC_FORM_CITY_OPTIONS = '''<option value="manhattan" selected>Manhattan (East Village, LES, SoHo, Midtown, UWS, UES, Harlem, FiDi)</option>
                <option value="brooklyn">Brooklyn (Williamsburg, Bushwick, DUMBO, Park Slope, Gowanus, Bed-Stuy)</option>
                <option value="queens">Queens (Astoria, Long Island City, Flushing, Ridgewood)</option>
                <option value="bronx">The Bronx</option>
                <option value="staten_island">Staten Island</option>
                <option value="other">Tri-State Area / Suburbs</option>'''


def _build_gcal_link(e, title, venue, city):
    raw_date = e.get("date")
    if not raw_date:
        return None
    try:
        dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(timezone.utc)
        start_str = dt.strftime("%Y%m%dT%H%M%SZ")
        end_dt = dt + timedelta(hours=2)
        end_str = end_dt.strftime("%Y%m%dT%H%M%SZ")
    except (ValueError, TypeError, AttributeError):
        return None
    cfg = _active_city()
    if cfg is not None:   # another city (SF): its own region labels, state and site name
        label = cfg.city_labels.get(city) if city not in ("other", "citywide") else None
        state = f", {cfg.state_code.lower()}"
        if not venue:
            loc = f"{cfg.short_name}, {cfg.state_code}"
        elif not label or state in venue.lower() or label.lower() in venue.lower():
            loc = venue
        else:
            loc = f"{venue}, {label}, {cfg.state_code}"
        details = f"Details & Tickets: {e.get('url') or ''}\n\nDiscovered on {cfg.title}"
        return f"https://calendar.google.com/calendar/render?action=TEMPLATE&text={quote(title)}&dates={start_str}/{end_str}&details={quote(details)}&location={quote(loc)}"
    if not venue:
        loc = "New York, NY"
    elif city in _NO_BOROUGH:
        loc = venue
    else:
        label = CITY_LABELS.get(city)
        v_lower = venue.lower()
        if not label or f", {label.lower()}" in v_lower or f"({label.lower()})" in v_lower or ", ny" in v_lower or " new york" in v_lower:
            loc = venue
        else:
            loc = f"{venue}, {label}, NY"
    details = f"Details & Tickets: {e.get('url') or ''}\n\nDiscovered on NYC Fun Events"
    return f"https://calendar.google.com/calendar/render?action=TEMPLATE&text={quote(title)}&dates={start_str}/{end_str}&details={quote(details)}&location={quote(loc)}"


BANNER_SVG = """
<svg viewBox="0 0 1200 240" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" style="stop-color: var(--sky1, #0c0926)"/>
      <stop offset="35%" style="stop-color: var(--sky2, #31124d)"/>
      <stop offset="65%" style="stop-color: var(--sky3, #b8325a)"/>
      <stop offset="85%" style="stop-color: var(--sky4, #f5793a)"/>
      <stop offset="100%" style="stop-color: var(--sky5, #ffc355)"/>
    </linearGradient>
    <radialGradient id="moon" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0%" stop-color="#fff8e7"/>
      <stop offset="100%" stop-color="#fff8e7" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="water" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" style="stop-color: var(--water1, #142852)"/>
      <stop offset="100%" style="stop-color: var(--water2, #071124)"/>
    </linearGradient>
    <linearGradient id="chrysler_crown" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="100%" stop-color="#4a6fa5"/>
    </linearGradient>
  </defs>

  <rect width="1200" height="240" fill="url(#sky)"/>
  <!-- stars -->
  <g fill="#ffffff" opacity="0.85">
    <circle cx="70" cy="24" r="1.2"/><circle cx="140" cy="48" r="1"/><circle cx="220" cy="20" r="1.3"/>
    <circle cx="330" cy="55" r="1"/><circle cx="440" cy="16" r="1.2"/><circle cx="560" cy="38" r="1"/>
    <circle cx="690" cy="22" r="1.3"/><circle cx="810" cy="52" r="1"/><circle cx="890" cy="16" r="1.2"/>
    <circle cx="1040" cy="44" r="1"/><circle cx="1120" cy="28" r="1.3"/>
  </g>
  <!-- moon -->
  <circle cx="1070" cy="72" r="46" fill="url(#moon)"/>
  <circle cx="1070" cy="72" r="24" fill="#fff8e7"/>

  <!-- Statue of Liberty silhouette (far left) -->
  <g transform="translate(45, 140)" fill="#18233c" opacity="0.95">
    <rect x="-10" y="55" width="20" height="25" rx="1"/>
    <rect x="-7" y="40" width="14" height="15"/>
    <!-- body / robes -->
    <path d="M -5 40 L -7 20 L 7 20 L 5 40 Z"/>
    <!-- head & crown rays -->
    <circle cx="0" cy="15" r="4"/>
    <line x1="-3" y1="12" x2="-6" y2="9" stroke="#18233c" stroke-width="1.5"/>
    <line x1="0" y1="11" x2="0" y2="7" stroke="#18233c" stroke-width="1.5"/>
    <line x1="3" y1="12" x2="6" y2="9" stroke="#18233c" stroke-width="1.5"/>
    <!-- raised arm & torch -->
    <path d="M 4 20 L 11 8 L 9 7 L 3 18 Z"/>
    <polygon points="11,5 14,8 10,9" fill="#ffd866"/>
  </g>

  <!-- One World Trade Center (Freedom Tower) -->
  <g transform="translate(180, 220)">
    <!-- base & chamfered tower -->
    <polygon points="-28,0 28,0 18,-175 -18,-175" fill="#223963"/>
    <polygon points="0,0 28,0 18,-175 0,-175" fill="#325088"/>
    <!-- parapet ring & spire -->
    <rect x="-10" y="-180" width="20" height="5" fill="#cbd5e1"/>
    <line x1="0" y1="-180" x2="0" y2="-218" stroke="#f1f5f9" stroke-width="2.5"/>
    <circle cx="0" cy="-219" r="2" fill="#ff4d4d"/>
    <!-- window glints -->
    <g fill="#ffe8a3" opacity="0.6">
      <rect x="-10" y="-140" width="2" height="4"/><rect x="8" y="-120" width="2" height="4"/>
      <rect x="-4" y="-80" width="2" height="4"/><rect x="12" y="-50" width="2" height="4"/>
    </g>
  </g>

  <!-- Mid-downtown skyline buildings -->
  <g fill="#1a1c38">
    <rect x="235" y="125" width="24" height="95"/>
    <rect x="265" y="105" width="30" height="115"/>
    <rect x="300" y="135" width="22" height="85"/>
  </g>

  <!-- Empire State Building -->
  <g transform="translate(390, 220)">
    <!-- tiered base -->
    <rect x="-42" y="-70" width="84" height="70" fill="#202b4d"/>
    <!-- mid tower -->
    <rect x="-30" y="-130" width="60" height="60" fill="#263660"/>
    <!-- upper setbacks -->
    <rect x="-20" y="-165" width="40" height="35" fill="#2f4273"/>
    <rect x="-12" y="-185" width="24" height="20" fill="#384f88"/>
    <!-- mooring mast & antenna -->
    <rect x="-6" y="-198" width="12" height="13" fill="#cbd5e1"/>
    <line x1="0" y1="-198" x2="0" y2="-218" stroke="#f1f5f9" stroke-width="2.5"/>
    <circle cx="0" cy="-219" r="2" fill="#ff4d4d"/>
    <!-- lit windows -->
    <g fill="#ffd866" opacity="0.6">
      <rect x="-15" y="-125" width="2" height="4"/><rect x="-5" y="-125" width="2" height="4"/><rect x="5" y="-125" width="2" height="4"/><rect x="15" y="-125" width="2" height="4"/>
      <rect x="-15" y="-105" width="2" height="4"/><rect x="-5" y="-105" width="2" height="4"/><rect x="5" y="-105" width="2" height="4"/><rect x="15" y="-105" width="2" height="4"/>
      <rect x="-10" y="-155" width="2" height="4"/><rect x="0" y="-155" width="2" height="4"/><rect x="10" y="-155" width="2" height="4"/>
    </g>
  </g>

  <!-- Chrysler Building -->
  <g transform="translate(490, 220)">
    <rect x="-25" y="-120" width="50" height="120" fill="#1e2848"/>
    <rect x="-18" y="-150" width="36" height="30" fill="#283863"/>
    <!-- art deco terraced arches / crown -->
    <path d="M -16 -150 Q -8 -166 0 -166 Q 8 -166 16 -150 Z" fill="url(#chrysler_crown)"/>
    <path d="M -12 -166 Q -6 -180 0 -180 Q 6 -180 12 -166 Z" fill="url(#chrysler_crown)"/>
    <path d="M -8 -180 Q -4 -192 0 -192 Q 4 -192 8 -180 Z" fill="url(#chrysler_crown)"/>
    <line x1="0" y1="-192" x2="0" y2="-214" stroke="#ffffff" stroke-width="2"/>
    <!-- triangular windows in crown -->
    <polygon points="0,-186 3,-181 -3,-181" fill="#ffd866"/>
    <polygon points="0,-174 4,-169 -4,-169" fill="#ffd866"/>
  </g>

  <!-- Mid-Manhattan buildings -->
  <g fill="#271d4a">
    <rect x="540" y="115" width="28" height="105"/>
    <rect x="575" y="90" width="34" height="130"/>
    <polygon points="575,90 592,72 609,90" fill="#3b2b6e"/>
    <rect x="618" y="130" width="26" height="90"/>
    <rect x="652" y="110" width="32" height="110"/>
  </g>

  <!-- Brooklyn Bridge (spanning across the right foreground) -->
  <g transform="translate(820, 220)">
    <!-- West Tower -->
    <rect x="-95" y="-135" width="30" height="135" fill="#474052"/>
    <!-- Gothic double arches -->
    <path d="M -90 -45 L -90 -105 Q -80 -125 -70 -105 L -70 -45 Z" fill="#0c0926" opacity="0.75"/>
    <path d="M -90 -105 Q -80 -125 -70 -105" stroke="#cbd5e1" stroke-width="1" fill="none"/>
    <rect x="-97" y="-138" width="34" height="5" fill="#645d70"/>

    <!-- East Tower -->
    <rect x="85" y="-135" width="30" height="135" fill="#474052"/>
    <!-- Gothic double arches -->
    <path d="M 90 -45 L 90 -105 Q 100 -125 110 -105 L 110 -45 Z" fill="#0c0926" opacity="0.75"/>
    <path d="M 90 -105 Q 100 -125 110 -105" stroke="#cbd5e1" stroke-width="1" fill="none"/>
    <rect x="83" y="-138" width="34" height="5" fill="#645d70"/>

    <!-- Bridge Deck roadway -->
    <rect x="-180" y="-45" width="380" height="8" fill="#1b1d28"/>
    <line x1="-180" y1="-41" x2="200" y2="-41" stroke="#ffcc00" stroke-width="0.8" stroke-dasharray="8,6"/>

    <!-- Main Suspension Cables -->
    <path d="M -180 -15 Q -130 -85 -80 -135 Q 10 -40 100 -135 Q 150 -85 200 -15" stroke="#f1f5f9" stroke-width="2" fill="none" opacity="0.95"/>
    <!-- Diagonal stay cables from towers -->
    <g stroke="#ffffff" stroke-width="0.7" opacity="0.55">
      <!-- West tower stays -->
      <line x1="-80" y1="-135" x2="-160" y2="-45"/>
      <line x1="-80" y1="-135" x2="-130" y2="-45"/>
      <line x1="-80" y1="-135" x2="-105" y2="-45"/>
      <line x1="-80" y1="-135" x2="-55"  y2="-45"/>
      <line x1="-80" y1="-135" x2="-30"  y2="-45"/>
      <line x1="-80" y1="-135" x2="-5"   y2="-45"/>
      <!-- East tower stays -->
      <line x1="100" y1="-135" x2="25"   y2="-45"/>
      <line x1="100" y1="-135" x2="50"   y2="-45"/>
      <line x1="100" y1="-135" x2="75"   y2="-45"/>
      <line x1="100" y1="-135" x2="125"  y2="-45"/>
      <line x1="100" y1="-135" x2="150"  y2="-45"/>
      <line x1="100" y1="-135" x2="175"  y2="-45"/>
    </g>
  </g>

  <!-- NYC Taxi yellow pin accent -->
  <g transform="translate(1120, 202)">
    <rect x="-18" y="-7" width="36" height="14" rx="3" fill="#ffcc00"/>
    <rect x="-8" y="-12" width="16" height="5" rx="1" fill="#1a1a1a"/>
    <text x="0" y="4" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" font-weight="900" font-size="9" fill="#1a1a1a">NYC</text>
  </g>

  <!-- East River foreground water strip -->
  <rect x="0" y="220" width="1200" height="20" fill="url(#water)"/>
  <g stroke="#5ea5ff" stroke-width="0.6" opacity="0.45" fill="none">
    <path d="M 0 228 q 30 -3 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0"/>
    <path d="M 0 234 q 30 -2 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0 t 60 0"/>
  </g>

  <!-- City lights sparkle confetti -->
  <g opacity="0.85">
    <circle cx="110" cy="115" r="2" fill="#ffd866"/>
    <circle cx="340" cy="85"  r="2" fill="#7ae3ff"/>
    <circle cx="630" cy="135" r="2" fill="#ff77aa"/>
    <circle cx="740" cy="75"  r="2" fill="#ffd866"/>
    <circle cx="980" cy="65"  r="2" fill="#9cf0a0"/>
    <circle cx="1030" cy="140" r="2" fill="#7ae3ff"/>
  </g>
</svg>
"""


def format_time(s):
    if not s:
        return "TBA"
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return s
    return dt.astimezone(_tz()).strftime("%-I:%M %p")


def format_when(e):
    """The card's time, with "thru Sun Nov 23" / "Final day" when it is one day of a multi-day event."""
    base = _format_when_base(e)
    span = e.get("_multiday_span")
    t = e.get("_time")
    if not span or not isinstance(t, datetime):
        return base
    start_d, end_d = span
    cur = t.astimezone(_tz()).date()
    if cur < end_d:
        return f"{base} · thru {end_d.strftime('%a %b %-d')}"
    return f"{base} · Final day" if cur == end_d else base


def _format_when_base(e):
    if e.get("_time_unknown"):
        return "All day" if e.get("all_day") else "Time TBA"
    if isinstance(e.get("_time"), datetime):
        # The same value the card is sorted by (data-epoch, data-time-mins), so they can't disagree.
        return e["_time"].astimezone(_tz()).strftime("%-I:%M %p")
    if not e.get("date") and e.get("ends"):
        try:
            end = datetime.strptime(e["ends"], "%Y-%m-%d")
        except ValueError:
            return format_time(e.get("date"))
        return f"thru {end.month}/{end.day}"
    return format_time(e.get("date"))


def _more_dates_html(e):
    """'more dates Fri 11/21, Sat 11/22 +5' for a run sold one session at a time (Fever plans),
    listed once on its next date rather than on every day."""
    days = []
    for d in e.get("more_dates") or []:
        try:
            days.append(datetime.strptime(str(d)[:10], "%Y-%m-%d"))
        except ValueError:
            continue
    if not days:
        return ""
    fmt = lambda d: f"{d.strftime('%a')} {d.month}/{d.day}"
    shown = ", ".join(fmt(d) for d in days[:3]) + (f" +{len(days) - 3}" if len(days) > 3 else "")
    tip = "Also on " + ", ".join(fmt(d) for d in days) + ". Pick a date on the ticket page."
    return f'<span class="when-alt" title="{escape(tip)}">more dates {escape(shown)}</span>'


def _other_times_html(e):
    others = e.get("_other_times") or []
    if not others or e.get("_time_unknown"):
        return ""
    all_times = ", ".join(t.strftime("%-I:%M %p") for t in others)
    shown = ", ".join(t.strftime("%-I:%M %p") for t in others[:2]) + (f" +{len(others) - 2}" if len(others) > 2 else "")
    tip = f"Other calendars list {all_times}: often doors, or another set. Check the venue's page."
    return f'<span class="when-alt" title="{escape(tip)}">also {escape(shown)}</span>'


def format_date_heading(date_obj):
    today = datetime.now(_tz()).date()
    delta = (date_obj - today).days
    if delta == 0:
        prefix = "Today"
    elif delta == 1:
        prefix = "Tomorrow"
    else:
        prefix = date_obj.strftime("%A")
    return f"{prefix} · {date_obj.strftime('%b %-d')}"


def recurring_key(e):
    """Key compute_recurring files an event under. Venue is part of it: a group posting the same
    title at a different bar each week isn't one recurring event."""
    return ((e.get("name") or "").strip().lower(), e.get("_source_venue") or "", (e.get("venue") or "").strip().lower())


# A title on more weekdays than this is a run (a Broadway show, a nightly comedy showcase), not a weekly
# event. Residencies like Mon+Tue at Birdland or a Thu-Sat salsa night still count as weekly.
WEEKLY_MAX_WEEKDAYS = 3
# Ticket-seller feeds list an arbitrary handful of a run's performances (a Broadway show on five
# Sundays), which looks weekly from the dates alone.
WEEKLY_SKIP_SOURCES = ("Ticketmaster NYC", "SeatGeek NYC")


def compute_recurring(dated):
    """Return set of recurring_key()s for events that appear on the same weekday roughly a week
    apart, on at most WEEKLY_MAX_WEEKDAYS weekdays — treated as weekly recurring."""
    groups = defaultdict(list)
    for _, events in dated:
        for e in events:
            t = e.get("_time")
            key = recurring_key(e)
            if not t or not key[0] or key[1] in WEEKLY_SKIP_SOURCES:
                continue
            groups[key].append(t)
    recurring = set()
    for key, times in groups.items():
        if len(times) < 2 or len({t.weekday() for t in times}) > WEEKLY_MAX_WEEKDAYS:
            continue
        times.sort()
        for i in range(len(times) - 1):
            delta = (times[i + 1].date() - times[i].date()).days
            if 5 <= delta <= 9:
                recurring.add(key)
                break
    return recurring


# A show listed on this many dates in the next RUN_WINDOW_DAYS is a run (a Broadway show, a daily tour,
# a seasonal market), not something special to one day.
RUN_MIN_DATES = 4
RUN_WINDOW_DAYS = 14
# Ids that event_roundups' sync gives a post's picks (scripts/sync_post_highlights.py): "dec05-<slug>".
_POST_SYNC_ID_RE = re.compile(r"^[a-z]{3}\d{2}-")


def run_key(e):
    return ((e.get("name") or "").strip().lower(), (e.get("venue") or "").strip().lower())


def compute_runs(dated, today=None, window_days=RUN_WINDOW_DAYS):
    """run_key()s of events listed on RUN_MIN_DATES+ distinct dates in the next window_days."""
    today = today or datetime.now(_tz()).date()
    end = today + timedelta(days=window_days)
    dates = defaultdict(set)
    for _, events in dated:
        for e in events:
            t = e.get("_time")
            if isinstance(t, datetime) and today <= t.date() < end:
                dates[run_key(e)].add(t.date())
    return {k for k, ds in dates.items() if k[0] and len(ds) >= RUN_MIN_DATES}


def repeat_rank(e, runs, recurring):
    """0 for a one-off, 1 for a weekly event, 2 for a run (`runs` from compute_runs, `recurring` from
    compute_recurring). Something on 4+ dates in two weeks is a run even if it also looks weekly."""
    return 2 if run_key(e) in runs else 1 if recurring_key(e) in recurring else 0


# Shows that play night after night (Broadway, Ailey, a comedy or DJ residency): picked by a roundup post,
# they still aren't a highlight. Seasonal things a post picks (Lightscape, a holiday market) stay.
SHOW_RUN_CATEGORIES = frozenset({"theater", "dance", "comedy", "music", "film", "clubbing", "party"})


def is_post_sync_highlight(h):
    """A pick copied from a roundup post by the sync (one day for a daily post, the days it's picked for a
    weekday/weekend post), rather than a highlight written by hand."""
    return (bool(h) and h.get("badge") == "\u2728 Editor's Pick"
            and bool(_POST_SYNC_ID_RE.match(h.get("id") or "")))


def is_dropped_run_pick(e, hl, runs):
    """True for a post's pick of a show that runs every day: it stays off /highlights/."""
    return (is_post_sync_highlight(hl) and run_key(e) in runs
            and (e.get("category") or "").lower() in SHOW_RUN_CATEGORIES)


GENERIC_HEADS = {
    "trivia", "story hour", "open mic", "board games", "run club", "farmers market",
    "salsa", "bachata", "yoga", "live music", "comedy night", "book club",
    "happy hour", "karaoke", "jazz night", "reunion", "tour", "tours", "market"
}

COMMERCIAL_VENUES = {
    "madison square garden", "msg", "barclays center", "barclays", "radio city", "radio city music hall",
    "beacon theatre", "carnegie hall", "lincoln center", "bowery ballroom", "mercury lounge", "webster hall",
    "terminal 5", "irving plaza", "racket nyc", "racket", "brooklyn steel", "music hall of williamsburg",
    "warsaw", "kings theatre", "forest hills stadium", "yankee stadium", "citi field", "le poisson rouge",
    "lpr", "blue note", "sony hall", "town hall", "the town hall", "city winery", "apollo theater",
    "apollo", "symphony space", "comedy cellar", "gramercy theatre", "somewhere nowhere",
    "superior ingredients", "house of yes", "knockdown center"
}

EXCLUDE_VENUES_OR_SOURCES = {
    "museum", "library", "bookstore", "strand", "greenmarket", "farmers market",
    "board games", "trivia", "run club", "hiking", "volunteer", "central park",
    "church", "cathedral", "parks", "meetup"
}

# Words that only say which holiday it is. "New Year's Eve" at two bars is two parties, and "Christmas with Santi
# Espinosa" is not the "Christmas Spectacular". "X presents" is what's left of "New York Comedy Club Presents".
_OCCASION_WORDS = {"new", "year", "years", "s", "eve", "nye", "2026", "2027", "christmas", "xmas", "holiday", "day", "party", "bash", "ball",
                   "celebration", "night", "nyc", "york", "the", "a", "at", "and", "of", "in", "on", "with", "annual", "presents", "present"}


# ... and words that two neighbouring bars' parties, or the bars themselves, share without being one place.
_PARTY_PLACE_WORDS = _OCCASION_WORDS | {
    "manhattan", "brooklyn", "bklyn", "bk", "queens", "astoria", "harlem", "williamsburg", "bushwick", "bronx", "island", "ny",
    "times", "midtown", "lower", "upper", "side",
    "city", "square", "downtown", "east", "west", "st", "ave", "street", "hotel", "rooftop", "roof", "lounge", "bar",
    "restaurant", "club", "hall", "tavern", "yacht", "cruise", "luxury", "fireworks", "family", "friendly", "gala", "dj",
    "open", "live", "by", "presented", "balldrop", "com", "singles", "largest", "biggest", "toast", "champagne", "ring", "free",
    "show", "dance", "pre", "after", "hour", "to", "for", "from", "dec", "december", "26", "27", "31", "1", "tba", "secret", "location",
    "venue", "warehouse"}


# "Thank Comedy It's Friday @ Comic Strip Live" comes down to "friday", which is no event's name: it took in a
# bar's "Friday Night Fever" in Brooklyn, and "Wednesday at Animal" eight other places' Wednesdays.
_DATE_HEAD_RE = re.compile(
    r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|today|tonight|tomorrow|weekend|morning|afternoon|evening"
    r"|january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec|\d{1,2}(?:st|nd|rd|th))")


def _is_generic_head(head):
    words = set(head.split()) - _OCCASION_WORDS
    dates = {w for w in words if _DATE_HEAD_RE.fullmatch(w)}
    if dates:  # "january 1", but not the musical "1776"
        words = {w for w in words - dates if not w.isdigit()}
    return head in GENERIC_HEADS or not words


GENERIC_DESCRIPTOR_PREFIXES = {
    "recital", "concert", "workshop", "screening", "lecture", "class",
    "showcase", "exhibition", "panel", "presentation", "meeting",
    "discussion", "reception", "webinar", "seminar", "film", "movie",
    "book launch", "reading"
}


def _normalize_title_head(title, venue=None):
    t = unescape(title or "").lower().strip()

    # 1. Strip venue name from title if title starts with venue
    if venue:
        v_clean = re.sub(r"[^a-z0-9]+", " ", venue.lower()).strip()
        v_core = re.sub(r"^the\s+", "", v_clean).strip()
        t_clean = re.sub(r"[^a-z0-9]+", " ", t).strip()
        for v_cand in [v_clean, v_core]:
            if v_cand and len(v_cand) >= 4 and t_clean.startswith(v_cand):
                t = t_clean[len(v_cand):].strip()
                break

    # 2. Strip leading generic words and prefixes
    t = re.sub(r"^(?:george balanchine(?:'s|’s)?|new york city ballet(?:'s|’s)?)\s*(?:[-–—:]\s*)?", "", t, flags=re.I)
    t = re.sub(r"^(?:an evening with|an evening of|a night with|in conversation with)\s+", "", t, flags=re.I)
    t = re.sub(r"^(?:no cover\s+(?:drag\s+)?|free\s+)", "", t, flags=re.I)
    t = re.sub(r"^(?:live|traditional|weekly|annual)\s+", "", t, flags=re.I)
    t = re.sub(r"^(?:a|an)\s+", "", t, flags=re.I)

    # Strip leading author/creator possessives when the remainder is a real title
    # ("Harper Lee's To Kill a Mockingbird" -> "to kill a mockingbird")
    m_poss = re.match(r"^(?:[a-z\.\'\-]+\s+){0,3}[a-z\.\'\-]+(?:'s|’s|')\s+(.+)$", t, flags=re.I)
    if m_poss:
        rem = m_poss.group(1).strip()
        if len(rem.split()) >= 2 or len(rem) >= 8:
            t = rem

    # 3. Strip parentheses / brackets with openers, support, guest, tour, age limits
    t = re.sub(r"\s*[\(\[][^\)\]]*(?:touring|18\+|21\+|sold out|ages|rescheduled|presale|preseason|preview|week\s*\d+|opens|opener|support|guest|special guest|featuring)[^\)\]]*[\)\]]", "", t, flags=re.I)

    # 4. Standard prefixes & suffixes
    t = re.sub(r"^(?:broadway in nyc|presents|live nation presents|bowery presents):\s*", "", t)
    t = re.sub(r"^(?:nba\s+|mlb\s+|nhl\s+|nfl\s+|wnba\s+)?(?:preseason|rescheduled|postponed):\s*", "", t)
    t = re.sub(r"\s+at\s+(?:the\s+)?[a-z0-9\x27\s\.\&\-]+$", "", t)
    t = re.sub(r"\s*-\s*202\d\s+tour.*$", "", t)
    t = re.sub(r"\s*-\s*tour.*$", "", t)
    t = re.sub(r"\s*-\s*(?:nyc|new york)(\b.*)?$", "", t)

    # If title starts with a generic descriptor prefix like "Recital:", strip it
    for p in GENERIC_DESCRIPTOR_PREFIXES:
        if t.startswith(p + ":") or t.startswith(p + " -"):
            t = t[len(p) + 1:].strip()
            break

    GENERIC_CATEGORY_SUFFIXES = (
        "workshop", "class", "clinic", "tour", "screening", "recital",
        "lecture", "discussion", "series", "market", "night", "trivia", "brunch", "show"
    )

    for sep in [":", " @ ", " @", " with ", " feat. ", " feat ", " ft. ", " ft ", " - ", " – ", " — ", " “", " \"", "”", "“", "\""]:
        if sep in t:
            parts = t.split(sep, 1)
            left = parts[0].strip()
            if sep in (":", " - ", " – ", " — ") and any(left.endswith(suff) for suff in GENERIC_CATEGORY_SUFFIXES):
                if len(parts[1].strip()) >= 3:
                    t = parts[1].strip()
                    continue
            if len(left) >= 3 and left not in GENERIC_DESCRIPTOR_PREFIXES and not any(gen in left for gen in ["an evening", "a night", "special"]):
                t = left
                break
    if "," in t:
        parts = t.split(",", 1)
        if len(parts[0].strip()) >= 3:
            t = parts[0].strip()

    t = re.sub(r"^(?:live|traditional|weekly|annual)\s+", "", t, flags=re.I)
    t = re.sub(r"^(?:a|an)\s+", "", t, flags=re.I)
    t = re.sub(r"\bmusic\s+", "", t, flags=re.I)
    t = re.sub(r"[^a-z0-9]+", " ", _strip_accents(t)).strip()
    return t


def _url_priority(url, source=None):
    """Calculate priority score for selecting primary event link.

    Hierarchy:
      10 = Direct venue websites & primary box offices (thestonenyc.com, boweryballroom.com,
           dice.fm, axs.com, telecharge.com, shotgun.live, seetickets.us, etix.com, tixr.com,
           ovationtix.com, ra.co, etc.)
       8 = Ticketmaster / Live Nation / Ticketweb / Universe official ticketing
       5 = Eventbrite
       3 = Meetup
       2 = SeatGeek (resale / secondary aggregator), any link that came from a DoNYC listing
       1 = Aggregators / search fallbacks (doNYC, AllEvents, Songkick, google search)
       0 = Blank / missing
    """
    if not url:
        return 0
    u = url.lower()
    s = (source or "").lower()
    if "donyc.com" in u or "google.com/search" in u or "allevents." in u or s.startswith("allevents"):
        return 1
    if s.startswith("donyc"):
        return 2  # a link DoNYC handed us (sometimes the wrong show's page): any other listing's link wins
    if "songkick.com" in u or s.startswith("songkick"):
        return 1  # a concert directory: the venue or ticket seller it points to is the source
    if "seatgeek.com" in u or "seatgeek" in s:
        return 2
    if any(h in u for h in ("ticketnetwork.com", "vividseats.com", "stubhub.com", "edgetix.us", "tickpick.com",
                            "gametime.co", "viagogo.com", "ticketsmarter.com", "boxofficeticketsales.com")):
        return 1  # resale marketplaces: never the main link when anyone else lists the event
    if any(h in u for h in ("hothousejazz.com", "jazz-nyc.com", "thecomedybureau.com", "bandsintown.com", "jambase.com",
                            "newyorktheatreguide.com")):
        return 1  # show listings guides: the club's or theater's own page is the source
    if "meetup.com" in u or "meetup" in s:
        return 3
    if "eventbrite.com" in u or "eventbrite" in s:
        return 5
    if "lu.ma" in u or "luma" in s:
        return 7
    if any(k in u for k in ("ticketmaster.com", "livenation.com", "ticketweb.com", "universe.com")) or "ticketmaster" in s:
        return 8
    return 10


_RESALE_RE = re.compile(r"(?i)\b(seatgeek|stubhub|vividseats|vivid seats|tickpick|gametime|ticketnetwork|viagogo)\b")


def _is_resale_link(a):
    """A resale marketplace listing; not worth an 'also on' link next to the real seller."""
    return bool(_RESALE_RE.search(a.get("venue") or "") or _RESALE_RE.search(a.get("url") or ""))


def _source_priority(s):
    return _url_priority(None, source=s)


def _source_display_label(src, url=None):
    if url:
        ts = _ticket_source_name(url)
        if ts != "Official Site":
            return ts
    s = (src or "").strip()
    s_low = s.lower()
    if "ticketmaster" in s_low:
        return "Ticketmaster"
    if "seatgeek" in s_low:
        return "SeatGeek"
    if "eventbrite" in s_low:
        return "Eventbrite"
    if "luma" in s_low or "lu.ma" in s_low:
        return "Luma"
    if "donyc" in s_low:
        return "doNYC"
    return s or "Tickets"


# Query parameters that name the event itself ("book?perfcode=931", "?eventid=206566108"). Without
# them every event on such a site has the same URL and they'd all merge.
_EVENT_ID_PARAMS = {"evt", "eid", "eventid", "event_id", "event", "id", "perfcode", "performance", "showid",
                    "show_id", "occurrence", "e"}


def _clean_event_url(u):
    if not u or not isinstance(u, str):
        return ""
    try:
        q = urlparse(u.strip()).query
    except ValueError:
        q = ""
    if re.match(r"https?://(www\.)?google\.[a-z.]+/search\b", u.strip(), re.I):
        # A search link is a fallback for an event with no page of its own. Without its query
        # every one is the same URL, and dozens of unrelated doNYC events merged into one card.
        return ""
    keep = sorted(p for p in q.split("&") if p.split("=", 1)[0].lower() in _EVENT_ID_PARAMS)
    u = re.sub(r"[?#].*$", "", u).strip().rstrip("/")
    if keep and u:
        return u + "?" + "&".join(keep)
    generic = {
        "https://donyc.com",
        "https://theskint.com",
        "https://www.nycgovparks.org",
        "https://www.eventbrite.com",
        "https://boweryballroom.com/events",
        "https://sobs.com/calendar",
        "https://facebook.com",
        "https://instagram.com",
    }
    if u in generic or len(u.split("/")) <= 3:
        return ""
    return u


def _ticket_source_name(url):
    if not url:
        return "Official Site"
    low = url.lower()
    if "ticketmaster.com" in low:
        return "Ticketmaster"
    if "livenation.com" in low:
        return "Live Nation"
    if "dice.fm" in low or "kyd.to" in low:
        return "Dice.fm"
    if "seetickets.us" in low or "seetickets" in low:
        return "SeeTickets"
    if "eventbrite.com" in low:
        return "Eventbrite"
    if "lu.ma" in low or "luma" in low:
        return "Luma"
    if "ticketweb.com" in low:
        return "Ticketweb"
    if "axs.com" in low:
        return "AXS"
    if "ovationtix.com" in low:
        return "OvationTix"
    if "ra.co" in low or "residentadvisor" in low:
        return "Resident Advisor"
    if "etix.com" in low:
        return "Etix"
    if "tixr.com" in low:
        return "Tixr"
    if "telecharge.com" in low:
        return "Telecharge"
    if "seatgeek.com" in low:
        return "SeatGeek"
    if "tickpick.com" in low:
        return "TickPick"
    if "stubhub.com" in low:
        return "StubHub"
    if "donyc.com" in low:
        return "doNYC"
    if "skipthesmalltalk.com" in low:
        return "Skip the Small Talk"
    return "Official Site"


_TITLE_FILLER = {"w", "with", "and", "the", "a", "an", "live", "feat", "ft", "presents", "presented", "by"}
_GENERIC_TITLE_VARIANTS = {"nyc", "newyork", "brooklyn", "queens", "manhattan", "tour", "usa", "concert", "show", "live"}
_VENUE_GENERIC_WORDS = {
    "the", "at", "in", "of", "and", "new", "york", "nyc", "ny", "manhattan", "brooklyn", "queens", "bronx",
    "staten", "island", "public", "library", "branch", "main", "central", "west", "east", "north", "south",
    "university", "college", "school", "church", "museum", "theatre", "theater", "hall", "center", "centre",
    "club", "bar", "pub", "cafe", "café", "lounge", "room", "house", "studio", "brewing", "brewery", "company",
    "co", "downtown", "presented", "by", "music", "arts", "art", "park", "street", "st", "ave", "avenue",
    # building-type and neighborhood words shared by unrelated places
    "square", "sq", "arena", "stadium", "gymnasium", "gym", "ice", "rink", "field",
    # a word many clubs share: "Greenwich Village Comedy Club" is not "Broadway Comedy Club", Sour Mouse not Sugar Mouse
    "comedy", "mouse",
}
# Words that name a place only when nothing else does: "Hotel Chantelle" is not the "Arlo Hotel", "Yard House"
# is not in the Navy Yard, and High Bar is not The High Note.
_WEAK_VENUE_WORDS = {"hotel", "rooftop", "yard", "high", "city"}


def _title_variants(title):
    """Compact spellings of a title for cross-source duplicate detection: the full title and,
    when it has an organizer/series prefix ("MoMA: ...", "X presents: ...", "BAM - ..."),
    the part after it. Each variant is lowercase alphanumerics with filler words removed."""
    t = unescape(title or "").lower()
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", t)          # (18+), [SOLD OUT]
    t = re.sub(r"\s+(?:at|@)\s+(?:the\s+)?[\w'\s\.&-]+$", "", t)  # trailing "at Brooklyn Steel"
    t = re.sub(r"\s*[-–—|,]\s*(?:nyc|new york(?: city)?|brooklyn|queens|manhattan)(?:,?\s*ny)?\s*$", "", t)
    # Broadway listings: "MJ - The Musical - New York", "Six: The Musical", "Hamilton on Broadway"
    t = re.sub(r"\s*[-–—:|,]?\s*(?:the\s+|a\s+new\s+)?musical\s*$", "", t)
    t = re.sub(r"\s+(?:on\s+)?broadway\s*$|\s+tickets\s*$", "", t)
    pieces = [t]
    m = re.search(r"\bpresents?:?\s+(.+)$", t)
    if m:
        pieces.append(m.group(1))
    for sep in (":", " - ", " – ", " — ", " | "):
        if sep in t:
            # Only the part after the prefix: the prefix itself is shared by unrelated events.
            pieces.append(t.split(sep, 1)[1])
    out = []
    for piece in pieces:
        toks = [w for w in re.findall(r"[^\W_]+", piece) if w not in _TITLE_FILLER]  # keeps "qué"
        c = "".join(toks)
        if c and c not in _GENERIC_TITLE_VARIANTS and not (len(toks) <= 2 and _just_a_hood(" ".join(toks))):
            out.append(c)
    return out


def _just_a_hood(text):
    """"Trivia Night @ Talea Beer Co. - Williamsburg": the part after the dash is where, not what."""
    return text in _hood_names()


@lru_cache(maxsize=1)
def _hood_names():
    return frozenset(_fold(name) for name in nyc_geo.neighborhood_boroughs())


# Per-event memo for the O(n^2) duplicate scan. Keys are dropped when a merge rewrites an
# event's name/venue and stripped from events when _merge_duplicates returns.
_MEMO_KEYS = ("_m_geo", "_m_vwords", "_m_head", "_m_variants")


def _memo(e, key, fn):
    if key not in e:
        e[key] = fn()
    return e[key]


def _cached_geo(e):
    return _memo(e, "_m_geo", lambda: resolve_event_geo(e))


# A venue given only as its address: "667 Washington Ave (Brooklyn, NY)"
_ADDRESS_VENUE_RE = re.compile(
    r"^(\s*\d+(?:-\d+)?[a-z]?\s+)([^,(]+?)(?=\s+(?:ave(?:nue)?|st(?:reet)?|blvd|boulevard|rd|road|pl(?:ace)?|pkwy|parkway|dr(?:ive)?|ln|lane)\b)")


def _mark_street_words(venue_low):
    """Mark the street name of an address-only venue ("667 washington_st ave"), so the bookstore at 667
    Washington Ave doesn't pass for the bar called Washington Commons down the street. Two addresses
    still compare by street: one pop-up is at "124b Allen Street" and "125 Allen St"."""
    return _ADDRESS_VENUE_RE.sub(
        lambda m: m.group(1) + re.sub(r"\w+", lambda w: w.group(0) if w.group(0) in _VENUE_GENERIC_WORDS
                                      else re.sub(r"s$", "", w.group(0)) + "_st", m.group(2)), venue_low)


def _strip_accents(t):
    """"Joé Dwèt Filé" -> "Joe Dwet File": one calendar drops an accent another keeps."""
    return "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c))


@lru_cache(maxsize=None)   # asked for every pair of listings on a day: a third of the time a build took
def _plain_venue_words(venue):
    words = {re.sub(r"s$", "", x) for x in re.findall(r"\w+", _mark_street_words((venue or "").lower())) if len(x) >= 2} - _VENUE_GENERIC_WORDS
    return frozenset(words - _WEAK_VENUE_WORDS or words)


def _venue_words(e):
    return _memo(e, "_m_vwords", lambda: _plain_venue_words(e.get("venue")))


def _cached_head(e):
    return _memo(e, "_m_head", lambda: _normalize_title_head(e.get("name") or "", venue=e.get("venue")))


def _cached_variants(e):
    return _memo(e, "_m_variants", lambda: _title_variants(e.get("name") or ""))


# "Intro to Leatherwork" and "Intro to Soldering" share only how a class is titled
_HOW_TO_RE = re.compile(r"(?:intro|introduction|learn|create|make|how|beginners?) ")
_NOT_ADMISSION_RE = re.compile(r"(?i)\bnot (?:an? )?(?:event|concert|show|game) ticket")
_OPPOSITES = (("mens", "womens"), ("boys", "girls"), ("princess", "majesty"))   # teams; two of one line's boats
_BOAT_RE = re.compile(r"(?i)\b(?:cruise|yacht|boat)\b")
_BOAT_WORDS = {"cruise", "cruises", "yacht", "yachts", "boat", "boats", "fireworks", "firework", "harbor", "hudson", "river", "sunset", "midnight", "dinner",
               "newyearseve", "newyear", "skyport", "marina", "pier", "statue", "liberty", "tickets", "ticket", "hour", "drinks", "dancing", "open", "music", "best"}
_SERIES_RE = re.compile(r"\s*:\s+|\s+[-|]\s+")
_MONTH_RE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\b")
_COMPASS = {"east", "west", "north", "south"}
_CITY_ZIP_RE = re.compile(r"\bNY,?\s+1(?:0[0-4]|1[1-46])\d\d\b")   # not 110xx, which Queens shares with Nassau County


def _title_parts(title, with_guest):
    """("ongoing museum exhibit", "voices of 1776"): the series a title names first, and which one of it this is."""
    text = near_copies.fold(title)
    m = _SERIES_RE.search(text) or (re.search(r"\s+with\s+", text) if with_guest else None)
    return (_title_key(text[:m.start()]), text[m.end():]) if m and m.start() else (None, None)


def _names_another(e1, e2):
    """True when the two titles or places say outright that these are two events, however alike the rest is:
      - "Women's Basketball" / "Men's Volleyball", the Cornucopia Princess / the Cornucopia Majesty;
      - one series, two parts: "Ongoing Museum Exhibit: Voices of 1776" / "Ongoing Museum Exhibit: Alice's Terracotta Garden";
      - "The Stand" / "The Stand West";
      - one in the city and one whose address is outside it."""
    n1, n2 = e1.get("name") or "", e2.get("name") or ""
    if _title_key(n1) == _title_key(n2) or _NOT_ADMISSION_RE.search(n1) or _NOT_ADMISSION_RE.search(n2):
        return False
    w1, w2 = (set(re.findall(r"[a-z]+", near_copies.fold(n))) for n in (n1, n2))
    if any((a in w1 and b in w2 and not (b in w1 or a in w2)) or (b in w1 and a in w2 and not (a in w1 or b in w2)) for a, b in _OPPOSITES):
        return True
    source = lambda e: "nyc parks" if "nyc parks" in _fold(e.get("_source_venue")) else _fold(e.get("_source_venue"))  # noqa: E731
    same_source = source(e1) == source(e2)
    (lead1, rest1), (lead2, rest2) = _title_parts(n1, same_source), _title_parts(n2, same_source)
    # Two calendars often subtitle one night differently ("Machine Thirst: Fumi" / "Machine Thirst: Okult"), so
    # across sources the start has to differ too
    if lead1 and lead1 == lead2 and (same_source or e1.get("_time") != e2.get("_time")) and _distinctive_words(n1.split(":")[0]) - _OCCASION_WORDS:
        venue = _venue_words(e1) | _venue_words(e2)
        a, b = (_distinctive_words(_MONTH_RE.sub(" ", r), venue) - _OCCASION_WORDS - _STEP4_STOPWORDS for r in (rest1, rest2))
        if a and b and not any(near_copies._close(x, y) for x in a for y in b):
            return True
    # One class in two places: "Day Camp (Manhattan)" / "Day Camp (DUMBO)". Pins too, as "Chelsea" is in "Manhattan"
    if w1 & _hood_words() and w2 & _hood_words() and not w1 & w2 & _hood_words():
        g1, g2 = _cached_geo(e1), _cached_geo(e2)
        if g1 and g2 and max(abs(g1["lat"] - g2["lat"]), abs(g1["lng"] - g2["lng"])) > 0.01:
            return True
    if all(_BOAT_RE.search(n) for n in (n1, n2)):   # one pier, several boats: "Sundancer Yacht" / "Harmony Yacht"
        a, b = (_distinctive_words(near_copies.fold(re.sub(r"(?i)^.*?\bpresents?\b", "", n))) - _PARTY_PLACE_WORDS - _BOAT_WORDS for n in (n1, n2))
        if a and b and not a & b:
            return True
    r1, r2 = _room_words(e1.get("venue") or ""), _room_words(e2.get("venue") or "")
    if r1 & r2 and len(r1 ^ r2) == 1 and (r1 ^ r2) & _COMPASS and not any(re.search(r"\d", w) for w in r1 | r2):
        return True
    inside = [bool((g := _cached_geo(e)) and borough_at(g.get("lat"), g.get("lng"))) for e in (e1, e2)]
    # A pin in the city beats the text: "13035 91st Avenue" in Queens is not ZIP 13035
    # So does a city ZIP: "38-77 11th St Long Island, NY 11101" is Long Island City
    place = [f"{e.get('venue') or ''} {e.get('address') or ''}" for e in (e1, e2)]
    outside = [not here and not _CITY_ZIP_RE.search(text) and nyc_geo.outside_nyc_text(text) for here, text in zip(inside, place)]
    return inside[0] and outside[1] or inside[1] and outside[0]


def _two_events(e1, e2):
    """No rule may merge these: they are in two places, or their titles name two events."""
    return _elsewhere(e1, e2) or _names_another(e1, e2)


def _same_physical_venue(e1, e2):
    """Stricter venue check than _merge_duplicates' _venue_match: same geo pin, or a shared
    distinctive word ("Nowadays", "Elsewhere") — not just "Public Library" or "Music Hall"."""
    if e1.get("_venue_unknown") or e2.get("_venue_unknown"):
        return True
    if _venue_words(e1) & _venue_words(e2):
        return True
    if _only_occasion_shared(e1, e2):
        return False  # next-door bars, each with a New Year's Eve party
    g1, g2 = _cached_geo(e1), _cached_geo(e2)
    if g1 and g2:
        return abs(g1["lat"] - g2["lat"]) < 0.0015 and abs(g1["lng"] - g2["lng"]) < 0.0015
    return False


_CITY_ONLY_RE = re.compile(r"(?:new|york|ny|nyc|n|y|city|usa|us|manhattan|brooklyn|queens|bronx|the|staten|island|tba|tbd|various|locations?|\W)*", re.I)


def _venue_not_named(e):
    """True when a listing doesn't name its place: hidden, "New York, N.Y.", or just a street address."""
    v = (e.get("venue") or "").strip()
    return bool(e.get("_venue_unknown") or re.match(r"\d", v) or _CITY_ONLY_RE.fullmatch(v))


def _may_share_place(e1, e2):
    """False for two listings that each name a venue, with nothing to say it is the same one. A citywide feed's
    listing can still be merged on its title, but its pin and price then belong to somewhere else."""
    if _venue_not_named(e1) or _venue_not_named(e2) or _same_physical_venue(e1, e2):
        return True
    s1, s2 = _squashed_venue((e1.get("venue") or "").lower()), _squashed_venue((e2.get("venue") or "").lower())
    return bool(s1) and s1 == s2  # "St Marks Comedy Club" / "St. Marks Comedy Club (New York, NY)": no distinctive word


# Two pins farther apart than this are two places, unless one listing has its venue's address wrong.
ELSEWHERE_KM = 0.25
# Within this, a campus or a park and a spot in it: "Rose Hill Gym" / "Fordham University"
SAME_GROUNDS_KM = 0.8
_ROUTINE_WORDS = frozenset("trivia karaoke yoga zumba bingo salsa bachata tango swing comedy open mic jazz jam dance fitness dj "
                           "brunch happy hour run running game games board pilates group class stand live show new york musical theater theatre play".split())
_CITY_WORDS = frozenset("the at in of and new york ny nyc n y city usa us united states county kings".split())
_BOROUGH_WORDS = frozenset("manhattan brooklyn bklyn queens bronx staten".split())


@lru_cache(maxsize=1)
def _hood_words():
    """Words that name one branch among several: "Book Club Bar - Bushwick", "Flushing YMCA"."""
    words = {w for name in nyc_geo.neighborhood_boroughs() for w in re.findall(r"[a-z]{4,}", _fold(name))}
    return frozenset(words | _BOROUGH_WORDS) - {"park", "hill", "hills", "heights", "island", "city", "side", "village", "square", "center",
                                                "beach", "east", "west", "north", "south", "upper", "lower", "gardens", "yards", "point",
                                                "garden", "bridge", "navy", "yard", "terrace", "slope", "place", "town", "bay", "green", "river"}


@lru_cache(maxsize=None)
def _room_words(venue):
    """All the words of a venue's name but the city's: "Gymnasium (in Lost Battalion Hall)" is not
    "Gymnasium (St. John's Recreation Center)", while "Hive Mind Books (Brooklyn, NY)" is Hive Mind Books."""
    v = re.sub(r"\([^()]*\b(?:ny|nyc|new york|n\.y\.)\W*(?:\d{5})?\W*(?:usa)?\W*\)", " ", _fold(venue))
    return frozenset(re.sub(r"(?<=\w\w)s$", "", w) for w in re.findall(r"[a-z0-9]+", v.replace("'", "").replace("\u2019", ""))) - _CITY_WORDS


def _same_named_room(e1, e2):
    """One venue name inside the other, and the extra words don't name a branch."""
    r1, r2 = _room_words(e1.get("venue") or ""), _room_words(e2.get("venue") or "")
    if not r1 or not r2:
        return False
    if not (r1 <= r2 or r2 <= r1):
        s1, s2 = _squashed_venue(_fold(e1.get("venue"))), _squashed_venue(_fold(e2.get("venue")))
        return s1 == s2 and "(" not in f"{e1.get('venue')}{e2.get('venue')}"
    return not (r1 ^ r2) & _hood_words()


def _own_words(e1, e2):
    """Words both titles share that say which event it is, not where, when or what kind."""
    venue = {w for e in (e1, e2) for w in re.findall(r"[a-z0-9]+", _fold(e.get("venue")))}
    shared = {re.sub(r"s$", "", w) for w in _title_words((e1.get("name") or "").replace("'", "").replace("\u2019", ""))} \
        & {re.sub(r"s$", "", w) for w in _title_words((e2.get("name") or "").replace("'", "").replace("\u2019", ""))}
    return {w for w in shared if not _DATE_HEAD_RE.fullmatch(w)} - _OCCASION_WORDS - _SHARED_WORD_STOP - _hood_words() - venue


def _more_exact_room(e, card):
    """e names a branch or a spot the card's venue leaves out ("Book Club Bar - Bushwick" / "Book Club Bar")
    and is pinned somewhere else, under the same title: e knows where the event is."""
    r1, r2 = _room_words(card.get("venue") or ""), _room_words(e.get("venue") or "")
    if not r1 or not r1 < r2 or not (e.get("lat") and e.get("lng")) or e.get("_venue_unknown"):
        return False
    g1, g2 = _cached_geo(card), _cached_geo(e)
    apart = bool(g1 and g2) and max(abs(g1["lat"] - g2["lat"]), abs(g1["lng"] - g2["lng"])) > 0.003
    return apart and (_one_title(e, card) or _title_key(e.get("name")) == _title_key(card.get("name")))


def _one_title(e1, e2):
    """The same title, or one inside the other, with at least two words of its own: not "Zumba", "Trivia Night"."""
    if _is_generic_head(re.sub(r"[^a-z0-9]+", " ", _fold(e1.get("name"))).strip()) or _numbers_conflict(e1.get("name"), e2.get("name")):
        return False
    w1, w2 = _title_words(e1.get("name")), _title_words(e2.get("name"))
    place = _hood_words()
    at = {w for e in (e1, e2) for w in re.findall(r"[a-z]+", _fold(e.get("venue")))}
    if (w1 ^ w2) & (place - at):
        return False  # "Singles Night - Williamsburg" / "Singles Night - Astoria"
    both = {w for w in w1 & w2 if not _DATE_HEAD_RE.fullmatch(w)} - _OCCASION_WORDS - _SHARED_WORD_STOP - place
    return (w1 <= w2 or w2 <= w1) and len(both) >= 2


def _elsewhere(e1, e2):
    """True for listings in two different places, which no rule may merge: each card's place, price and link would be
    wrong for the other's event, and that event would vanish. Two places means pins ELSEWHERE_KM apart, or two
    venue names with nothing in common. A feed can have an address wrong, so the same show still merges when
      - two sources give one title of its own (not "Yoga"), or one venue name and a telling word both titles share; or
      - one source gives both one title and one venue name."""
    g1, g2 = _cached_geo(e1), _cached_geo(e2)
    if g1 and g2:
        dlat, dlng = (g1["lat"] - g2["lat"]) * 111.2, (g1["lng"] - g2["lng"]) * 84.3
        km = (dlat * dlat + dlng * dlng) ** 0.5
        if km <= ELSEWHERE_KM:
            # Next-door theaters: "MJ - The Musical" at the Neil Simon, "The Great Gatsby - The Musical" at the Broadway
            n1, n2 = (_street_number(e.get("address")) or _street_number(g.get("address")) for e, g in ((e1, g1), (e2, g2)))
            return bool(km > 0.04 and n1 and n2 and n1[0] != n2[0] and not _venue_not_named(e1) and not _venue_not_named(e2)
                        and not _venue_words(e1) & _venue_words(e2) and not _same_named_room(e1, e2)
                        and not _own_words(e1, e2) - _ROUTINE_WORDS and _title_key(e1.get("name")) != _title_key(e2.get("name")))
        if km <= SAME_GROUNDS_KM and not _numbers_conflict(e1.get("name"), e2.get("name")):
            own = _own_words(e1, e2)
            if len(own - _ROUTINE_WORDS) >= 2 or _title_key(e1.get("name")) == _title_key(e2.get("name")) and own - _ROUTINE_WORDS:
                return False
    else:
        host = lambda e: _fold(e.get("venue")) == _fold(e.get("_source_venue"))  # an organizer's own name, not a place
        door1, door2 = (_street_number(e.get("address")) or _street_number(e.get("venue")) for e in (e1, e2))
        if not (door1 and door2 and door1[0] != door2[0]) and (_may_share_place(e1, e2) or (host(e1) or host(e2))
                                                                    and (_own_words(e1, e2) or _title_key(e1.get("name")) == _title_key(e2.get("name")))):
            return False
    source = lambda e: "nyc parks" if "nyc parks" in _fold(e.get("_source_venue")) else _fold(e.get("_source_venue"))
    room, title = _same_named_room(e1, e2), _one_title(e1, e2)
    if room and _title_key(e1.get("name")) == _title_key(e2.get("name")) and _own_words(e1, e2) - _ROUTINE_WORDS:
        title = True
    if source(e1) == source(e2) and title and (_more_exact_room(e1, e2) or _more_exact_room(e2, e1)):
        room = True  # the shop's calendar says "Book Club Bar", its ticket page which one
    if source(e1) == source(e2):
        return not (title and (room or _venue_not_named(e1) or _venue_not_named(e2)))
    if title or not (room and g1 and g2):
        return not (title or room)
    hoods = [{w for w in re.findall(r"[a-z]+", _fold(e.get("name"))) if w in _hood_words()} for e in (e1, e2)]
    if all(hoods) and not hoods[0] & hoods[1]:
        return True  # "Foodies + New Friends: Brooklyn" / "Foodies + New Friends: Manhattan"
    said = _own_words(e1, e2)
    same_room = _room_words(e1.get("venue") or "") == _room_words(e2.get("venue") or "")
    return not (said - _ROUTINE_WORDS or same_room and said & _ROUTINE_WORDS - {"group", "class", "stand", "live", "show", "new", "york"})


_RSVP_HOSTS = ("lu.ma", "luma.com", "eventbrite.", "meetup.com", "partiful.com", "heylo.com",
               "dice.fm", "posh.vip", "ticketmaster.", "seatgeek.com", "axs.com", "tixr.com")


def _is_event_specific_link(url):
    """An RSVP/ticket page for one event (lu.ma/8ugz1m1n, eventbrite.com/e/...)."""
    try:
        u = urlparse((url or "").strip())
    except ValueError:
        return False
    path = u.path.strip("/")
    return any(h in u.netloc.lower() for h in _RSVP_HOSTS) and len(path) >= 6 and bool(re.search(r"\d|/", path))


_SLUG_SMALL_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "over", "the", "to", "with"}
_SOURCE_SELLERS = "DICE|Eventbrite|TicketWeb|Withfriends|Heylo|Gathry|Luma|Humanitix|Eventim|RA"
_SOURCE_NOTES_RE = re.compile(r"(?i)\s*\((?:own [a-z ]+|all|(?:official |jazz )?calendar|direct api|serpapi|events|nyc events|queens events)\)$")


def source_label(name):
    """A source's name as visitors should read it: "Meetup group: aces-nyc" -> "Aces Nyc (Meetup)", "7th Borough (own
    Partiful)" -> "7th Borough", "AllEvents: Astoria (all)" -> "Astoria (AllEvents)". Display only: filters keep the raw name."""
    name = " ".join((name or "").split())
    m = re.match(r"Meetup group:\s*(\S+)$", name)
    if m:
        words = m.group(1).replace("-s-", "'s-").replace("_", "-").split("-")
        words = [w if (i and w in _SLUG_SMALL_WORDS) else w[:1].upper() + w[1:] for i, w in enumerate(words) if w]
        return f"{re.sub(r'\bNyc\b', 'NYC', ' '.join(words))} (Meetup)"
    name = _SOURCE_NOTES_RE.sub("", name)
    m = re.match(r"(AllEvents|DanceUS):\s*(.+)$", name)
    if m:
        return f"{m.group(2)} ({m.group(1)})"
    name = re.sub(rf"\((?:{_SOURCE_SELLERS})\)$", lambda x: f"(via {x.group(0)[1:]}", name)
    return re.sub(r"^\(\s*(\w+)\s*\)", r"\1", name)


def _is_generic_link(url):
    """A site root or listing page rather than an event page: "x.com", "x.com/events/"."""
    try:
        u = urlparse((url or "").strip())
    except ValueError:
        return True
    if not u.netloc:
        return True
    path = u.path.strip("/").lower()
    return path in ("", "events", "calendar", "event-calendar", "upcoming-events", "whats-on") and not u.query


def _titles_equivalent(a, b):
    """True when any variant pair is identical, or one is a prefix of the other (>= 6 chars)."""
    for x in a:
        for y in b:
            if x == y and len(x) >= 2:  # "MJ" vs "MJ (NY)"; callers already require same venue/time
                return True
            short, long_ = (x, y) if len(x) <= len(y) else (y, x)
            if len(short) >= 6 and long_.startswith(short):
                return True
    return False


_ATTRACTION_TOUR_RE = re.compile(
    r"\b(museum|stadium|brewery|distillery|historic(?:al)?|walking|architecture|neighborhood|"
    r"food|ghost|harbor|backstage|exhibition|gallery|campus|park|guided)\s+tours?\b|"
    r"\blincoln\s+center\s+tours?\b",
    re.I,
)


def _is_attraction_tour(e):
    """Hourly/daily-departure tours (museum, walking, Lincoln Center...) that collapse and sink below timed shows."""
    name = e.get("name") or ""
    if re.search(r"(?i)\blincoln\s+center\s+tours?\b|\b(exhibition|gallery|museum|architecture|backstage)\s+tours?\b", name):
        return True
    if (e.get("category") or "").lower() in ("music", "comedy", "clubbing"):
        return False
    return bool(_ATTRACTION_TOUR_RE.search(name))


def _event_local_time(e):
    t = e.get("_time")
    if t is None and e.get("date"):
        try:
            t = datetime.fromisoformat(str(e["date"]).replace("Z", "+00:00"))
        except ValueError:
            return None
    if t is None:
        return None
    t = t.replace(tzinfo=_tz()) if t.tzinfo is None else t.astimezone(_tz())
    e["_time"] = t
    return t


_TICKET_SELLER_RE = re.compile(r"ticketmaster\.com|seatgeek\.com|axs\.com|livenation\.com|telecharge\.com|stubhub\.com|tickpick\.com|vividseats\.com", re.I)
_RSVP_HOST_RE = re.compile(r"meetup\.com|partiful\.com|lu\.ma|luma\.com", re.I)
_STEP4_STOPWORDS = {
    "free", "night", "show", "shows", "live", "session", "comedy", "party", "dance", "dancing", "class",
    "social", "meetup", "open", "with", "presents", "featuring", "late", "early", "edition", "special",
    # What kind of event it is: two mixers, classes or meditations at one hour are two events
    "mixer", "networking", "singles", "classes", "workshop", "hands", "person", "group", "beginner", "beginners", "level",
    "meditation", "tech",
}


_AGGREGATOR_SOURCE_NAMES = {
    "donyc citywide", "the skint nyc", "ticketmaster nyc", "seatgeek nyc", "dice.fm nyc",
    "resident advisor nyc", "nyc parks department", "nyc parks free public events", "meetup nyc",
    "nyc broadway lotteries", "luckyseat nyc broadway lotteries", "songkick nyc concerts",
    "partiful nyc", "luma nyc", "nyc parks hikes, rangers & outdoor programs", "secret nyc",
    "greenpointers brooklyn", "curious astoria", "nyc for free (pop-ups & experiences)", "community submissions", "jambase nyc",
    "jazz-nyc.com (daily nyc live jazz)", "the pickleball index (nyc events)", "mahj mahj (nyc mahjong events)",
}


def _is_aggregator_source(source, venue_url=None):
    """True for citywide feeds and keyword searches, which list events but don't present them,
    so their names must never appear as a "presented by" tag."""
    s = (source or "").strip().lower()
    u = (venue_url or "").lower()
    return (s in _AGGREGATOR_SOURCE_NAMES or s.startswith(("eventbrite: ", "meetup: "))
            or "/d/ny--" in u or "/find/?keywords=" in u or "donyc.com/events" in u)


_TITLE_WORD_STOP = {"the", "a", "an", "at", "and", "of", "in", "with", "for", "live", "nyc", "new", "york", "presents",
                    "feat", "ft", "w", "tickets", "event", "i", "to", "on", "by"}


def _title_words(title):
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", unescape(title or "").lower())
    return {w for w in re.findall(r"[^\W_]+", t) if w not in _TITLE_WORD_STOP and len(w) > 1}


_UNRELATED_STOP = {"night", "show", "tour", "featuring", "events"}


_TM_LINK_RE = re.compile(r"(?i)^https?://(?:www\.)?(?:ticketmaster\.com|livenation\.com|ticketweb\.com)/")
# Listing guides and calendars that aren't the event's own page: a card that links one of these
# links the same show's Ticketmaster page instead. A venue's own website, AXS, DICE and other
# original sellers stay the main link.
_GUIDE_LINK_RE = re.compile(
    r"(?i)^https?://(?:[\w-]+\.)*(?:hothousejazz\.com|jazz-nyc\.com|amny\.com|brooklynpaper\.com|bronxtimes\.com|qns\.com|"
    r"newyorktheatreguide\.com|thecomedybureau\.com|nycgovparks\.org|donyc\.com|theskint\.com|secretnyc\.co|"
    r"greenpointers\.com|curiousastoria\.com|nycforfree\.co|allevents\.in|songkick\.com|bandsintown\.com|jambase\.com|"
    r"seatgeek\.com|stubhub\.com|vividseats\.com|tickpick\.com|ticketnetwork\.com|google\.com/search)(?:[/:?#]|$)")


def _price_rank(ev):
    """1 for a price from a ticket seller or the venue, 0 for one a guide or resale site printed."""
    return 0 if _GUIDE_LINK_RE.search(ev.get("url") or "") else 1


def _genre_rank(ev):
    """Genre authority during dedup: Resident Advisor electronic (4) > Ticketmaster (3) > SeatGeek performer genres (2) > direct sources (1) > DoNYC aggregator (0)."""
    src = (ev.get("_source_venue") or "").lower()
    url = (ev.get("url") or "").lower()
    if ev.get("genre") == "electronic" and ("resident advisor" in src or "ra.co/" in url):
        return 4   # RA lists only electronic nights: keep them on /edm/ (port of boston_events#224)
    if "ticketmaster" in src or "ticketmaster.com" in url:
        return 3
    if "seatgeek" in src or "seatgeek.com" in url:
        return 2
    if "donyc" in src or "donyc.com" in url or ev.get("_donyc_path"):
        return 0
    return 1


def _prefer_primary_link(e):
    """Make the event's best real source the card's main link when the card points at a listing
    guide or resale page (_GUIDE_LINK_RE): the venue's own page first, then Ticketmaster / TicketWeb,
    Eventbrite, etc. (_url_priority). The guide page moves to the front of _alt_sources.

    Only when the other listing names the same venue (a shared distinctive word) and a related
    title: merges sometimes pair a club with its sister room's show (Smalls / Mezzrow), or a book
    club's "A Christmas Carol" with a theater's. Listings with no venue/name of their own are
    another link from the same listing, so they qualify. Returns True on a swap."""
    url = e.get("url") or ""
    if not url or not _GUIDE_LINK_RE.search(url):
        return False
    venue_words = _plain_venue_words(e.get("venue"))
    if not venue_words:
        return False
    alts = e.get("_alt_sources") or []
    best, best_score = None, 1
    for a in alts:
        a_url = a.get("url") or ""
        if not a_url or _GUIDE_LINK_RE.search(a_url) or "allevents." in a_url.lower() or _is_resale_link(a):
            continue
        if a.get("event_venue") and not (venue_words & _plain_venue_words(a.get("event_venue"))):
            continue
        if _titles_unrelated(e.get("name"), a.get("name")):
            continue
        score = _url_priority(a_url, a.get("source"))
        if score > best_score:
            best, best_score = a, score
    if best is None:
        return False
    src = e.get("_source_venue") or e.get("source") or "source"
    rest = [x for x in alts if x is not best and x.get("url") != url]
    rest.insert(0, {"venue": _source_display_label(src, url), "source": src, "url": url, "price": e.get("price"),
                    "name": e.get("name"), "event_venue": e.get("venue")})
    e["url"] = best["url"]
    e["_alt_sources"] = rest
    if not e.get("price") and best.get("price"):
        e["price"] = best["price"]
    return True


_prefer_ticketmaster = _prefer_primary_link


CARNEGIE_CALENDAR_URL = "https://www.carnegiehall.org/calendar"
_CARNEGIE_VENUE_RE = re.compile(r"(?i)\bcarnegie hall\b|\bzankel hall\b|\bweill recital hall\b|\bstern auditorium\b")
_CARNEGIE_URL_RE = re.compile(r"(?i)^https?://(?:www\.)?carnegiehall\.org/")


def _carnegie_direct_link(e):
    """Carnegie Hall sells its own tickets, and the Ticketmaster pages its shows are listed under
    are dead. A card at Carnegie that points at Ticketmaster or a guide/resale page links the
    performance's carnegiehall.org page instead (from a merged listing), else Carnegie's calendar.
    Ticketmaster links are dropped from the card; guide and resale pages stay as "also on" links.
    Returns True on a change."""
    url = e.get("url") or ""
    if not _CARNEGIE_VENUE_RE.search(e.get("venue") or ""):
        return False
    alts = e.get("_alt_sources") or []
    if _CARNEGIE_URL_RE.search(url) or not (_TM_LINK_RE.search(url) or _GUIDE_LINK_RE.search(url)):
        live = [a for a in alts if not _TM_LINK_RE.search(a.get("url") or "")]
        if len(live) != len(alts):
            e["_alt_sources"] = live
        return len(live) != len(alts)
    own = next((a for a in alts if _CARNEGIE_URL_RE.search(a.get("url") or "")), None)
    rest = [a for a in alts if a is not own and not _TM_LINK_RE.search(a.get("url") or "")]
    if not _TM_LINK_RE.search(url):
        src = e.get("_source_venue") or e.get("source") or "source"
        rest.insert(0, {"venue": _source_display_label(src, url), "source": src, "url": url, "price": e.get("price"),
                        "name": e.get("name"), "event_venue": e.get("venue")})
    e["url"] = own["url"] if own else CARNEGIE_CALENDAR_URL
    e["_alt_sources"] = rest
    if own and not e.get("price") and own.get("price"):
        e["price"] = own["price"]
    return True


_ACT_FILLER = {"trio", "quartet", "quintet", "sextet", "septet", "octet", "duo", "band", "jazz", "live", "music",
               "orchestra", "ensemble", "group", "with", "the", "and", "feat", "new", "york", "nyc", "jam", "set"}


def _same_act(t1, t2):
    """Two titles naming the same act: a shared name word ("Tyla" / "TYLA - THE A*POP WORLD TOUR"),
    not just "Trio" or "Jazz", or one title running into the other ("KES" / "KESmas")."""
    w1 = _distinctive_words(t1) - _ACT_FILLER
    w2 = _distinctive_words(t2) - _ACT_FILLER
    if w1 & w2:
        return True
    squash = lambda t: re.sub(r"[^a-z0-9]+", "", _fold(t))
    s1, s2 = squash(t1), squash(t2)
    return len(min(s1, s2, key=len)) >= 3 and (s1 in s2 or s2 in s1)


# A guide's stand-in title for a night it has no act for ("Live Music" at Winnie's, "Nightly Jazz"):
# it is the same night as the one show the venue's own calendar has at that hour.
_PLACEHOLDER_GUIDE_TITLE_RE = re.compile(r"^\s*(?:(?:live|nightly)\s+(?:music|jazz)|jazz|music)\s*$", re.I)
_GENRE_VENUE_WORDS = {"jazz", "music", "live", "blue", "comedy", "supper"}


def _placeholder_at(g, c):
    """The guide's placeholder at the same named room ("Winnie's Jazz Bar" / "Winnie's Jazz Club"),
    not just any other jazz club whose set starts at the same hour."""
    return bool(_PLACEHOLDER_GUIDE_TITLE_RE.match(g["name"])
                and (_plain_venue_words(g.get("venue")) - _GENRE_VENUE_WORDS) & _plain_venue_words(c.get("venue")))


def _fold_guide_copies(cards):
    """A guide or resale listing (Hot House, Songkick, SeatGeek, ...) left as its own card while the
    venue's own calendar lists the same show under another title ("Tyla" / "TYLA - THE A*POP WORLD
    TOUR", "KES" / "KESmas"): same venue, start within an hour, related titles. The guide's copy
    becomes an "also on" link of the venue's card. Skipped when more than one card could be it."""
    def guide(e):
        u = e.get("url") or ""
        return bool(_GUIDE_LINK_RE.search(u)) and "nycgovparks.org" not in u

    aware = lambda t: t if t.tzinfo else t.replace(tzinfo=_tz())
    by_word = {}
    for c in cards:
        if not guide(c) and c.get("name") and isinstance(c.get("_time"), datetime):
            for w in _plain_venue_words(c.get("venue")):
                by_word.setdefault(w, []).append(c)
    drop = set()
    for g in cards:
        if not guide(g) or not g.get("name") or not isinstance(g.get("_time"), datetime):
            continue
        near = {id(c): c for w in _plain_venue_words(g.get("venue")) for c in by_word.get(w, ())}
        found = [c for c in near.values() if abs((aware(c["_time"]) - aware(g["_time"])).total_seconds()) <= 3600
                 and (_same_act(g["name"], c["name"]) or _placeholder_at(g, c)) and not _elsewhere(g, c)]
        if len(found) != 1:
            continue
        c = found[0]
        src = g.get("_source_venue") or g.get("source") or "source"
        alts = c.setdefault("_alt_sources", [])
        for a in [{"venue": _source_display_label(src, g["url"]), "source": src, "url": g["url"], "price": g.get("price"),
                   "name": g.get("name"), "event_venue": g.get("venue")}] + list(g.get("_alt_sources") or []):
            if a.get("url") and a["url"] != c.get("url") and not any(x.get("url") == a["url"] for x in alts):
                alts.append(a)
        if not c.get("price") and g.get("price"):
            c["price"] = g["price"]
        if g.get("genre"):
            g_rank = g.get("_genre_rank", _genre_rank(g))
            c_rank = c.get("_genre_rank", _genre_rank(c) if c.get("genre") else -1)
            if not c.get("genre") or g_rank > c_rank:
                c["genre"] = g["genre"]
                c["_genre_rank"] = g_rank
        drop.add(id(g))
    return [e for e in cards if id(e) not in drop]


_DIRECTORY_HOST_RE = re.compile(r"(?i)^https?://(?:[\w-]+\.)*(?:songkick\.com|bandsintown\.com|jambase\.com)(?:[/:?#]|$)")


def _drop_contradicted_directory_cards(cards):
    """Concert directories (Songkick, Bandsintown, JamBase) keep tour dates that were moved or
    dropped: Songkick still had Joé Dwèt Filé at Terminal 5 on a night the venue sold Song Dongye.
    A card that only a directory lists is dropped when the same venue has a card from anyone else
    for a different act within 30 minutes of it. If the directory's act were real, the venue's
    calendar or ticket seller would list it too, and _fold_guide_copies would have merged them."""
    aware = lambda t: t if t.tzinfo else t.replace(tzinfo=_tz())

    def directory_only(e):
        urls = [e.get("url") or ""] + [a.get("url") or "" for a in e.get("_alt_sources") or []]
        return all(_DIRECTORY_HOST_RE.search(u) for u in urls if u) and bool(e.get("url"))

    by_word = {}
    for c in cards:
        if not directory_only(c) and c.get("name") and isinstance(c.get("_time"), datetime) and not c.get("_time_unknown"):
            for w in _plain_venue_words(c.get("venue")):
                by_word.setdefault(w, []).append(c)
    drop = set()
    for g in cards:
        if not directory_only(g) or not g.get("name") or not isinstance(g.get("_time"), datetime) or g.get("_time_unknown"):
            continue
        near = {id(c): c for w in _plain_venue_words(g.get("venue")) for c in by_word.get(w, ())}
        if any(abs((aware(c["_time"]) - aware(g["_time"])).total_seconds()) <= 1800
               and _same_venue_strict(g, c) and _is_seller_or_venue_card(c)
               and _titles_unrelated(g["name"], c["name"]) and not _same_act(g["name"], c["name"])
               for c in near.values()):
            drop.add(id(g))
    return [e for e in cards if id(e) not in drop]


def _same_venue_strict(a, b):
    """One room, not just a shared word: "Plaza Hotel" is not "Irving Plaza", and a hotel's rooftop
    bar is not its ballroom. Same map pin (within ~70 m), or the same distinctive venue words."""
    g1, g2 = _cached_geo(a), _cached_geo(b)
    if g1 and g2:
        return abs(g1["lat"] - g2["lat"]) < 0.0007 and abs(g1["lng"] - g2["lng"]) < 0.0007
    w1, w2 = _plain_venue_words(a.get("venue")), _plain_venue_words(b.get("venue"))
    return bool(w1) and w1 == w2


_OFFSITE_RE = re.compile(r"(?i)^\W*off-?\s?site\b")
_PAGE_ID_RES = (
    ("ticketmaster", re.compile(r"(?i)^(?:[\w-]+\.)*(?:ticketmaster|livenation)\.com/(?:.*/)?event/([0-9a-f]{16})(?:/|$)")),
    ("eventbrite", re.compile(r"(?i)^(?:[\w-]+\.)*eventbrite\.[a-z.]+/e/(?:[^/]*-)?(\d{9,})/?$")),
    ("meetup", re.compile(r"(?i)^(?:[\w-]+\.)*meetup\.com/[^/]+/events/(\d{6,})/?$")),
    # smallslive.com/events/34786-happy-hour. Not a date ("/event/tango/2026-12-22/") or a start time in
    # milliseconds (tockify.com/<any calendar>/detail/855/1798419600000), which unrelated events share.
    (None, re.compile(r"(?i)/(?:events?|shows?)/(?!(?:19|20)\d\d(?:[-/]|$))(\d{4,9})(?:-[^/]*)?/?$")),
)


def _page_id(url):
    """(site, number) of one event's own page, the same however its title or address bar text changes:
    smallslive.com/events/34786-happy-hour and /events/34786-in-the-cafe are one show, retitled."""
    try:
        u = urlparse((url or "").strip())
    except ValueError:
        return None
    host = re.sub(r"^www\.", "", u.netloc.lower())
    for site, rx in _PAGE_ID_RES:
        m = rx.search(host + u.path)
        if m:
            return site or host, m.group(1).lower()
    return None


def _page_ids(e):
    return {i for i in [_page_id(e.get("url"))] + [_page_id(a.get("url")) for a in e.get("_alt_sources") or []] if i}


def _add_copy_links(g, c):
    """Card g is a second copy of c: c gets g's links, and its price when c has none."""
    src = g.get("_source_venue") or "source"
    alts = c.setdefault("_alt_sources", [])
    for a in [{"venue": _source_display_label(src, g.get("url")), "source": src, "url": g.get("url"), "price": g.get("price"),
               "name": g.get("name"), "event_venue": g.get("venue")}] + list(g.get("_alt_sources") or []):
        if a.get("url") and a["url"] != c.get("url") and not any(x.get("url") == a["url"] for x in alts):
            alts.append(a)
    if not c.get("price") and g.get("price"):
        c["price"] = g["price"]
        _copy_availability(g, c)


def _fold_second_copies(cards, word_freq=None):
    """One event still on two cards after merging. Both start within 15 minutes and come from different
    sources, and either:
      - same title, same room: each had merged with a third listing, so they never met;
      - both link to the same event page (_page_id), in the same room or one of them a guide's copy;
      - a citywide guide names a venue whose own calendar has the show in another room (DoNYC puts every
        SmallsLIVE show at Smalls; the club's calendar says which are at Jazzcultural), by title or page number;
      - a guide with no page for the event (a web search, or the venue's calendar) names another place than the organizer does;
      - a shop's calendar gives its own address for an event it calls "Offsite".
    The same title at two bars ("UFC Fight Night", "Trivia Night") is two events and stays."""
    aware = lambda t: t if t.tzinfo else t.replace(tzinfo=_tz())
    guide = lambda e: _is_aggregator_source(e.get("_source_venue"), e.get("venue_url"))
    timed = [e for e in cards if e.get("name") and isinstance(e.get("_time"), datetime)
             and not e.get("_time_unknown") and not e.get("_venue_unknown")]
    groups, ids = {}, {}
    for e in timed:
        ids[id(e)] = _page_ids(e)
        for k in [_title_key(e["name"])] + sorted(ids[id(e)]):
            if k:
                groups.setdefault(k, []).append(e)

    def own_calendar_of(c, venue):
        a, b = _venue_key(venue), _venue_key(c.get("_source_venue"))
        return len(a) >= 5 and len(b) >= 5 and (a.startswith(b) or b.startswith(a))

    def has_organizers_page(c, pg):
        """c took in the organizer's own listing of page pg, at a place c's other listings name too: "UES Comedy Club
        at Bedford Falls" on the card of the Upper East Side Comedy Club at Bedford Falls."""
        alts = c.get("_alt_sources") or []
        for a in alts:
            if _page_id(a.get("url")) == pg and not _is_aggregator_source(a.get("source")):
                others = _venue_words(c).union(*(_plain_venue_words(x.get("event_venue")) for x in alts if x is not a))
                if _plain_venue_words(a.get("event_venue")) & others:
                    return True
        return False

    def copy_of(g, c):
        """Why g is a second copy of c: "twin", "elsewhere" (g has the wrong place), or None."""
        same_title = _title_key(g["name"]) == _title_key(c["name"])
        same_room = _same_venue_strict(g, c)
        pg, pc = _page_id(g.get("url")), _page_id(c.get("url"))
        no_page = _is_generic_link(g.get("url")) or "google.com/search" in g["url"]
        # A card's other links can come from a wrong merge, so they only count for a guide's copy, and
        # only against its own page (or when it has none)
        if same_room and (same_title or (pg and pg == pc)
                          or (guide(g) and (pg in ids[id(c)] or (no_page and pc in ids[id(g)])))):
            if guide(g) != guide(c):
                return "twin" if guide(g) else None
            first = lambda e: own_calendar_of(e, e.get("venue")) or (e.get("_source_venue") or "").lower().startswith("ticketmaster")
            return "twin" if first(c) or not first(g) else None
        if pg and pg == pc and guide(g) and not guide(c):
            return "elsewhere"  # the organizer's own listing of that page knows where it is
        if pg and guide(g) and not guide(c) and not _venue_words(g) & _venue_words(c) and has_organizers_page(c, pg):
            return "elsewhere"  # the organizer's listing merged into c
        if _venue_key(g.get("venue")) == _venue_key(c.get("venue")):
            return None
        if guide(g) and not guide(c):
            if own_calendar_of(c, g.get("venue")) and (same_title or ids[id(g)] & ids[id(c)]):
                return "elsewhere"
            if (same_title and no_page and not _is_generic_link(c.get("url"))
                    and any((word_freq or {}).get(w, 99) <= 4 for w in _distinctive_words(g["name"]))):
                return "elsewhere"
        if same_title and _OFFSITE_RE.match(g["name"]) and own_calendar_of(g, g.get("venue")) and not own_calendar_of(c, c.get("venue")):
            return "elsewhere"
        return None

    drop = set()
    for group in groups.values():
        for g in group:
            for c in group:
                if g is c or id(g) in drop or id(c) in drop or g.get("_source_venue") == c.get("_source_venue"):
                    continue
                if abs((aware(g["_time"]) - aware(c["_time"])).total_seconds()) > 900:
                    continue
                why = copy_of(g, c)
                if not why:
                    continue
                drop.add(id(g))
                if why == "twin":
                    _add_copy_links(g, c)
    return [e for e in cards if id(e) not in drop]


_NYE_TITLE_RE = re.compile(r"\bnye(?:\s*\d\d)?\b|\bnew ?year'?s'? eve\b")


def _street_number(text):
    """"177 2nd Avenue, Brooklyn, NY" and "177 2nd Ave" -> ("177", "2 ave"); None without a street address."""
    m = nyc_geo._ADDR_RE.search(text or "")
    if not m:
        return None
    words = [nyc_geo._STREET_WORDS.get(w, w) for w in re.sub(r"[^a-z0-9 ]", " ", m.group(2).lower()).split()]
    return m.group(1).replace("-", ""), " ".join(re.sub(r"^(\d+)(?:st|nd|rd|th)$", r"\1", w) for w in words)


def _fold_nye_street_address_copies(cards, word_freq=None):
    """One New Year's Eve party on two cards: "One Night Only: New Year's Eve 2027" at "177 2nd Ave" and "One Night
    Only: Brooklyn New Year's Eve at ONE77" at ONE77. The card that names the bar stays and links the other.

    Both titles say New Year's Eve, one venue is only a street address, the other is a name, they come from two
    sources and start within an hour. Then either:
      - same spot, and the titles share two words of their own (not the occasion or the area), or one that few titles have; or
      - same street address, and the address-only title says nothing but the occasion ("New Years Eve in Brooklyn").
    Two pins on one spot under two different street addresses (a corner building) need three shared words.
    A card that fits more than one bar's party stays: "10 Columbus Cir" is a dozen places."""
    title = lambda e: _fold(e.get("name")).replace("\u2019", "'").replace("new york", " ").replace("newyork", " ")
    nye = [e for e in cards if isinstance(e.get("_time"), datetime) and not e.get("_time_unknown") and not e.get("_venue_unknown")
           and _NYE_TITLE_RE.search(_fold((e.get("name") or "").replace("\u2019", "'")))]
    bare = [e for e in nye if nyc_geo.bare_street_address(re.sub(r"\(.*?\)", "", e.get("venue") or ""))]
    named = [e for e in nye if (e.get("venue") or "").strip() and not _ADDRESS_VENUE_RE.match(e["venue"].lower())
             and e["venue"].strip().lower() not in _GENERIC_VENUES and not any(e is b for b in bare)]

    def same_party(a, c):
        if a.get("_source_venue") == c.get("_source_venue") or _numbers_conflict(a.get("name"), c.get("name")):
            return False
        if abs((_event_local_time(a) - _event_local_time(c)).total_seconds()) > 3600:
            return False
        ga, gc = _cached_geo(a), _cached_geo(c)
        apart = max(abs(ga["lat"] - gc["lat"]), abs(ga["lng"] - gc["lng"])) if ga and gc else None
        at_a, at_c = _street_number(a.get("venue")), _street_number(c.get("address")) or _street_number(c.get("venue"))
        same_address = at_a == at_c and (apart is None or apart < 0.003)  # 47 Main St in Brooklyn is not 47 Main St in Queens
        if not same_address and (apart is None or apart > 0.0004):
            return False
        place = _PARTY_PLACE_WORDS | _venue_words(a) | _venue_words(c)
        own_a, own_c = (set(re.findall(r"[a-z]{2,}", title(e))) - place for e in (a, c))
        shared = {w for w in own_a & own_c if len(w) >= 3}
        telling = len(shared) >= 2 or any((word_freq or {}).get(w, 99) <= 40 for w in shared)
        if telling and (same_address or not at_c or len(shared) >= 3):
            return True
        return same_address and not own_a

    drop = set()
    for a in bare:
        found = [c for c in named if same_party(a, c)]
        if len(found) == 1:
            c = found[0]
            seen = c.setdefault("_times_seen", [])
            seen.extend(t for t in (_event_local_time(c), _event_local_time(a)) if t not in seen)
            _add_copy_links(a, c)
            drop.add(id(a))
    return [e for e in cards if id(e) not in drop]


def _is_seller_or_venue_card(c):
    """A listing from the venue's own calendar or a ticket seller (Ticketmaster, DICE, AXS, ...),
    not a community or keyword feed (Meetup, AllEvents) that could be anything at that address."""
    return _url_priority(c.get("url"), c.get("_source_venue") or c.get("source")) >= 8


def _titles_unrelated(t1, t2):
    """No meaningful word in common, and not just a spacing/punctuation variant ("half•alive"/"halfalive")."""
    if not t1 or not t2:
        return False
    w1 = {w for w in _title_words(t1) if len(w) > 2} - _UNRELATED_STOP
    w2 = {w for w in _title_words(t2) if len(w) > 2} - _UNRELATED_STOP
    if not w1 or not w2 or (w1 & w2):
        return False
    squash = lambda t: re.sub(r"[^a-z0-9]+", "", unescape(t).lower())
    s1, s2 = squash(t1), squash(t2)
    return not (s1 and s2 and (s1 in s2 or s2 in s1))


_SHARED_WORD_STOP = _TITLE_WORD_STOP | _UNRELATED_STOP | {
    "this", "that", "your", "our", "you", "all", "from", "day", "edition", "special", "guest", "guests", "sold",
    "out", "free", "party", "series", "club", "group", "meeting", "session", "nights", "music", "concert",
    "festival", "celebration", "annual", "part", "vs", "mens", "womens", "presented", "conversation", "talk",
    "book", "author", "premiere", "world", "american", "brooklyn", "manhattan", "queens", "bronx", "class",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "weekly", "monthly",
}


@lru_cache(maxsize=None)
def _fold(t):
    return unicodedata.normalize("NFKD", unescape(t or "")).encode("ascii", "ignore").decode().lower()


def _distinctive_words(title, venue_words=()):
    return {w for w in re.findall(r"[a-z]+", _fold(title))
            if len(w) >= 3 and w not in _SHARED_WORD_STOP and w not in venue_words}


# Numbers that describe the night rather than the show: door ages ("18+", "21 and over"), dates
# ("11/06", "December 11th") and times ("7:30", "8pm").
_NOT_A_TITLE_NUMBER = re.compile(
    r"\b\d{2}\s*(?:\+|and (?:over|up)|& (?:over|up))|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}(?:st|nd|rd|th)\b|"
    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b")


@lru_cache(maxsize=None)
def _title_numbers(title):
    """Numbers in a title other than years: "Round 3", "Day 2", "No. 5"."""
    # Dashes become hyphens before folding, which would drop them ("25–49" read as "2549"), and
    # leading zeros go ("Party 01.01.27" is the "Party - 1.01" from the venue's own calendar).
    title = re.sub(r"[\u2010-\u2015\u2212]", "-", title or "")
    return frozenset(str(int(n)) for n in re.findall(r"\d+", _NOT_A_TITLE_NUMBER.sub(" ", _fold(title)))
                     if not re.fullmatch(r"(?:19|20)\d\d", n))


def _numbers_conflict(t1, t2):
    """Both titles carry numbers and they differ: "Ages 27-37" vs "Ages 36-48", "Round 3" vs "Round 5"."""
    n1, n2 = _title_numbers(t1), _title_numbers(t2)
    # Neither contains the other: "Brutalismus 3000" vs "Brutalismus 3000 (18+)" is the same show
    # with an extra detail, not a different one.
    return bool(n1 and n2 and not (n1 <= n2 or n2 <= n1))


def title_word_freq(events):
    """How many distinct titles each distinctive word appears in, across the whole calendar."""
    freq = Counter()
    for t in {_fold(e.get("name")).strip() for e in events}:
        freq.update(_distinctive_words(t))
    return freq


def _same_event_retitled(e1, e2, freq):
    """Two sources, same venue, same time, titled differently: "A Conversation with Ada Limon"
    (the venue) and "SOLD OUT! Ada Limon: The Hurting Kind" (the bookstore). Requires shared words
    that are rare across the calendar, so "Sunday Jazz Brunch" and "Sunday Drag Brunch" never merge."""
    t1, t2 = e1.get("_time"), e2.get("_time")
    if not t1 or not t2 or abs((t1 - t2).total_seconds()) > 30 * 60:
        return False
    if (e1.get("_source_venue") or "") == (e2.get("_source_venue") or ""):
        return False
    if (t1.hour, t1.minute) == (0, 0) or (t2.hour, t2.minute) == (0, 0):
        return False
    vw1, vw2 = _venue_words(e1), _venue_words(e2)
    if not (vw1 & vw2) or _numbers_conflict(e1.get("name"), e2.get("name")):
        return False
    vw = vw1 | vw2 | {w.rstrip("s") for w in vw1 | vw2}
    shared = (_distinctive_words(e1.get("name"), vw) & _distinctive_words(e2.get("name"), vw)) - _OCCASION_WORDS
    if len(shared) >= 3:
        return True
    rare = [w for w in shared if freq.get(w, 0) <= 6]
    if len(shared) == 2 and rare:
        return True
    # "New Year's Eve 2027 at The Mean Fiddler" and "The Mean Fiddler's Times Square NYE Party": one title only
    # names the night and the bar, so it is that bar's party that night.
    own = [set(re.findall(r"[a-z]{2,}", _fold(e.get("name")))) - vw - _PARTY_PLACE_WORDS for e in (e1, e2)]
    bar1, bar2 = vw1 - _PARTY_PLACE_WORDS, vw2 - _PARTY_PLACE_WORDS
    if bar1 and bar1 == bar2 and not all(own) and all(re.search(r"\b(?:nye|new years?.? eve)\b", _fold(e.get("name")).replace("'s", "s").replace("’s", "s"))
                            for e in (e1, e2)):
        return True
    return len(shared) == 1 and len(rare) == 1 and len(rare[0]) >= 5 and freq.get(rare[0], 0) <= 4


def _pill_slug(cat):
    return re.sub(r"[^a-z0-9]+", "-", (cat or "other").lower()).strip("-") or "other"


def _compact_li(html_str):
    """Drop the source indentation between an event's block-level children."""
    return re.sub(r"\n\s*", "", html_str)


def _pill_css():
    """One rule per category/genre colour instead of an inline style on ~20k pills."""
    rules = []
    for cat, (color, _icon) in CATEGORY_STYLES.items():
        rules.append(f".pc-c-{_pill_slug(cat)}{{--cat-c:{color};background:{color}18;border-color:{color}33;color:{color}}}")
    for key, info in MUSIC_GENRES.items():
        c = info["color"]
        rules.append(f".pc-g-{key}{{--cat-c:{c};background:{c}18;border-color:{c}33;color:{c}}}")
    return "".join(rules)


def _other_start_times(e):
    """Start times other calendars give for this card, 15+ minutes from its own: doors, or an
    early/late set the card's source doesn't list. Placeholders (midnight, noon) aren't times."""
    own = e["_time"].astimezone(_tz())
    if _is_attraction_tour(e):
        return []
    out = []
    for t in e.get("_times_seen") or []:
        t = t.astimezone(_tz())
        if t.date() != own.date() or (t.hour, t.minute) in ((0, 0), (12, 0)):
            continue
        if abs((t - own).total_seconds()) > 3 * 3600:
            continue  # a different listing altogether (a daytime ride vs an evening event), not a set
        if abs((t - own).total_seconds()) >= 15 * 60 and all(abs((t - o).total_seconds()) >= 60 for o in out):
            out.append(t)
    return sorted(out)


_MISDATED_AGGREGATOR_RE = re.compile(
    r"(?i)^(donyc|allevents|the skint|songkick|secret nyc|greenpointers|curious astoria|nyc for free|resident advisor nyc)\b"
)


def _venue_key(v):
    """'Bowery Ballroom (Main Room)' and 'The Bowery Ballroom' -> 'boweryballroom'."""
    v = re.sub(r"\(.*?\)", "", _fold(v or ""))
    v = re.sub(r"^the\s+", "", v.strip())
    return re.sub(r"[^a-z0-9]+", "", v)


def _title_key(t):
    return re.sub(r"[^a-z0-9]+", "", _fold(t or ""))


def _title_lead(t):
    """First two words, minus a leading 'the' and plural s: 'The Late Night w/ host Theo' -> ('late', 'night')."""
    words = [re.sub(r"s$", "", w) for w in re.findall(r"[a-z0-9]+", _fold(t or ""))]
    if words and words[0] == "the":
        words = words[1:]
    return tuple(words[:2]) if len(words) >= 2 else None


def _drop_misdated_aggregator_listings(buckets, window_days=21):
    """Drop an aggregator's listing when the venue's own calendar contradicts the date:
      - the venue's own feed covers that day (has other events there that day),
      - has nothing that day with a similar title (same first two words), and
      - has the exact same title on a later date within three weeks.
    Anything the venue doesn't list at all is left alone."""
    own = {}  # venue key -> {date: [titles]} from the venue's own scraper
    for day, events in buckets.items():
        for e in events:
            vk = _venue_key(e.get("venue"))
            sk = _venue_key(e.get("_source_venue"))
            if vk and sk and (vk == sk or vk.startswith(sk) or sk.startswith(vk)):
                own.setdefault(vk, {}).setdefault(day, []).append(e.get("name") or "")

    def exact(a, b):
        a, b = _title_key(a), _title_key(b)
        return a and b and (a == b or (min(len(a), len(b)) >= 6 and (a in b or b in a)))

    def similar(a, b):
        return exact(a, b) or (_title_lead(a) is not None and _title_lead(a) == _title_lead(b))

    dropped = 0
    for day, events in buckets.items():
        keep = []
        for e in events:
            vk = _venue_key(e.get("venue"))
            by_day = own.get(vk)
            if by_day and day in by_day and _MISDATED_AGGREGATOR_RE.search(e.get("_source_venue") or ""):
                name = e.get("name")
                here = any(similar(name, t) for t in by_day[day])
                later = any(day < d <= day + timedelta(days=window_days) and any(exact(name, t) for t in ts)
                            for d, ts in by_day.items())
                if later and not here:
                    dropped += 1
                    continue
            keep.append(e)
        buckets[day] = keep
    return dropped


_GAP_SOURCE_RE = re.compile(r"(?i)^thotyssey\b")
_GAP_KINDS = (("karaoke", r"karaoke|queeraoke|karao-kiki"), ("bingo", r"\bbingo"), ("trivia", r"trivia|triviya"), ("piano", r"\bpiano|pianist|sing-?along"),
              ("brunch", r"brunch"), ("comedy", r"stand-?up|comedy"), ("game", r"game night|gayme|smash bros"), ("viewing", r"viewing party"))
_GAP_STOP = set("""the and with for at in on of by new year years eve day nye christmas xmas holiday party parties night nights nightclub club bar lounge dance dancing dj djs
    show shows host hosts hosted hosting spin spins present presents presented featuring feat live music performs perform weekly special guest guests open tba nyc york brooklyn queens
    hells kitchen gogo boys drag queen queens plus other rotating include latin free entry tonight from more their this that over all every saturday saturdays friday fridays sunday sundays
    monday mondays tuesday tuesdays wednesday wednesdays thursday thursdays 2026 2027 room downstairs upstairs celebration gay queer""".split())
_GAP_DAYS = re.compile(r"(?i)\b(mon|tues|wednes|thurs|fri|satur|sun)days?\b")
_GAP_NYE = re.compile(r"(?i)\bnye\b|new year'?s? ?eve")


def _gap_words(text, venue_words):
    return {w for w in re.findall(r"[a-z0-9]{3,}", _strip_accents((text or "").lower()).replace("'", ""))} - _GAP_STOP - venue_words


def _gap_kind(text):
    return next((k for k, rx in _GAP_KINDS if re.search(rx, text or "", re.I)), None)


def _gap_venue(e):
    return _memo(e, "_m_gapv", lambda: re.sub(r"\(.*?\)", "", _strip_accents((e.get("venue") or "").lower()).replace("'", "").replace("’", "")))


def _gap_same_place(a, b):
    va, vb = _gap_venue(a), _gap_venue(b)
    if va and vb and not set(re.findall(r"\w+", va)) & set(re.findall(r"\w+", vb)):
        return False
    if "boxers" in va and "boxers" in vb:
        return ("hk" in va.split()) == ("hk" in vb.split())
    drop = {"hk", "nyc", "new", "york", "ny", "bar", "club", "the", "inn"}
    wa, wb = sorted(([w for w in re.findall(r"\w+", v) if w not in drop] for v in (va, vb)), key=len)
    # "Lips" is "Lips Drag Queen ShowPalace"; "Good Room" isn't "Good Judy"; "Metropolitan" isn't the museum
    if not wa or wb[:len(wa)] != wa or set(wb[len(wa):]) & {"museum", "opera", "library", "church", "garden", "pool", "city", "park"}:
        return False
    ga, gb = _cached_geo(a), _cached_geo(b)
    return not (ga and gb and ga.get("lat") and gb.get("lat")) or \
        abs(ga["lat"] - gb["lat"]) <= DISTINCT_PIN_DEG and abs(ga["lng"] - gb["lng"]) <= DISTINCT_PIN_DEG


def _gap_already_listed(e, other):
    """Is `other`, at the same bar, the night Thotyssey's `e` describes? Titles rarely match ("Friday at Rawhide" is the
    bar's "FRIDAY NIGHT 01.01.27"), so this goes by start time, kind of night, and the names in both."""
    te, to = _event_local_time(e), _event_local_time(other)
    if not te or not to:
        return False
    apart = abs((te - to).total_seconds()) / 60
    if other.get("_time_unknown"):
        apart = 0 if (te - timedelta(hours=6)).date() == to.date() else 999
    if apart > 300:
        return False
    name, oname = e.get("name") or "", other.get("name") or ""
    if _GAP_NYE.search(name) and _GAP_NYE.search(oname):
        return True
    kind, okind = _gap_kind(name), _gap_kind(oname)
    if kind and okind:
        return kind == okind and apart <= 150
    vw = _gap_words(e.get("venue"), set()) | _gap_words(other.get("venue"), set())
    if _gap_words(f"{name} {e.get('description')}", vw) & _gap_words(oname, vw):
        return True
    if kind or okind or _GAP_NYE.search(name) and not re.search(r"(?i)new year", oname):
        return False   # the bar's usual Thursday is not its New Year's Eve party; karaoke upstairs is not the DJ downstairs
    days = {d.lower() for d in _GAP_DAYS.findall(name)}
    plain = not _gap_words(re.sub(r"(?i) at .*", "", name), vw)   # "Friday at ...", "DJ night at ..."
    return apart <= 45 or apart <= 150 and (plain or bool(days & {d.lower() for d in _GAP_DAYS.findall(oname)}))


def _drop_filled_gaps(buckets):
    """Thotyssey lists every queer bar in the city by hand. Keep only the nights no other source has."""
    dropped = 0
    for day, events in list(buckets.items()):
        mine = [e for e in events if _GAP_SOURCE_RE.search(e.get("_source_venue") or "")]
        if not mine:
            continue
        near = [o for d in (day - timedelta(days=1), day, day + timedelta(days=1)) for o in buckets.get(d, ())
                if o.get("venue") and not o.get("film_only") and not _GAP_SOURCE_RE.search(o.get("_source_venue") or "")]
        gone = set()
        for e in mine:
            if any(_gap_same_place(e, o) and _gap_already_listed(e, o) for o in near):
                gone.add(id(e))
        buckets[day] = [e for e in events if id(e) not in gone]
        dropped += len(gone)
    return dropped


# Sister rooms a few doors apart that share artists, owners and a TicketWeb account: a show at
# one is never the same show at the other, though their pins nearly touch.
NEIGHBOR_VENUE_PAIRS = ({"small", "mezzrow"},)
# Pins farther apart than this (~400 m) are different places, whatever a citywide feed says.
DISTINCT_PIN_DEG = 0.004


@lru_cache(maxsize=None)
def _squashed_venue(venue_low):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", venue_low))


def _distinct_venues(v1_low, v2_low, e1, e2):
    """Two named venues that are plainly different places: no distinctive word in common,
    neither name contains the other, and either a known sister-room pair or both pinned far
    apart. Same-place aliases ("New York City Ballet" / "David H. Koch Theater", "Eris" /
    "Brooklyn Comedy Collective") share a pin, so they still merge."""
    w1, w2 = _plain_venue_words(v1_low), _plain_venue_words(v2_low)
    if not w1 or not w2 or (w1 & w2):
        return False
    if ("chocolate" in v1_low and "70 scott" in v2_low) or ("chocolate" in v2_low and "70 scott" in v1_low):
        return False
    s1, s2 = _squashed_venue(v1_low), _squashed_venue(v2_low)
    if not s1 or not s2 or s1 in s2 or s2 in s1:
        return False
    for pair in NEIGHBOR_VENUE_PAIRS:
        a, b = tuple(pair)
        if (a in w1 and b in w2) or (b in w1 and a in w2):
            return True
    if not (e1 and e2) or e1.get("_venue_unknown") or e2.get("_venue_unknown"):
        return False
    g1, g2 = _cached_geo(e1), _cached_geo(e2)
    if not (g1 and g2):
        return False
    return abs(g1["lat"] - g2["lat"]) > DISTINCT_PIN_DEG or abs(g1["lng"] - g2["lng"]) > DISTINCT_PIN_DEG


_GENERIC_VENUES = {"new york city", "nyc", "new york", "new york, ny", "brooklyn", "manhattan", "queens", "bronx",
                   "staten island", "various locations", "tba", "tbd"}


def _venue_from_address(e):
    """An aggregator that couldn't find a venue says "New York City" while its address names the
    place ("Dumbo Archway + Plaza, Brooklyn, 11201"). Use that place as the venue so the listing can
    match the venue's own (The Skint's "Brooklyn flea holiday market" vs Brooklyn Flea's)."""
    if (e.get("venue") or "").strip().lower() not in _GENERIC_VENUES:
        return
    place = (e.get("address") or "").split(",")[0].strip()
    if len(place) >= 4 and not re.match(r"^\d", place) and place.lower() not in _GENERIC_VENUES:
        e["venue"] = place


@lru_cache(maxsize=None)
def _occasion_words(name, source):
    words = set(re.findall(r"[a-z]+|[0-9]+", _fold(name).replace("'", "").replace("\u2019", "")))
    if "nye" in words or "years" in words:
        words |= {"new", "year", "eve"}
    return frozenset(words - (set(re.findall(r"[a-z]{3,}", _fold(source))) - _PARTY_PLACE_WORDS))


def _occasion_words_in(e):
    """A title's words with the holiday spelled one way ("NYE27", "New Years Eve") and the source's own name left out."""
    return _occasion_words(e.get("name"), e.get("_source_venue"))


@lru_cache(maxsize=None)
def _party_venue_words(venue):
    """The words that name a venue, for _only_occasion_shared."""
    words = _plain_venue_words(venue) - _PARTY_PLACE_WORDS
    # "Q.E.D. Astoria" has no word left, but it is a name; "Brooklyn" or "TBA" is not one
    if not words and set(re.findall(r"[a-z0-9]+", _fold(venue))) - _PARTY_PLACE_WORDS:
        words = {re.sub(r"[^a-z0-9]", "", _fold(venue))}
    return frozenset(words)


def _only_occasion_shared(e1, e2):
    """Titles at two differently named venues that share only the occasion: "Le Bain NYE '27" and "Common Ground
    NYE 27 NYC" are two parties, however close the two bars are. So are two plain "New Years Eve Party"s, unless
    both are at one spot (a bar's name and its street address)."""
    vw1, vw2 = _party_venue_words(e1.get("venue")), _party_venue_words(e2.get("venue"))
    if not vw1 or not vw2 or vw1 & vw2:
        return False
    w1, w2 = _occasion_words_in(e1), _occasion_words_in(e2)
    shared = w1 & w2
    if not shared & _OCCASION_WORDS or not shared <= _PARTY_PLACE_WORDS:
        return False
    if _title_key(e1.get("name")) == _title_key(e2.get("name")):
        g1, g2 = _cached_geo(e1), _cached_geo(e2)
        return bool(g1 and g2) and (abs(g1["lat"] - g2["lat"]) > 0.0015 or abs(g1["lng"] - g2["lng"]) > 0.0015)
    return True


# Calendars and guides that list other people's events under names of their own
_NEAR_COPY_GUIDE_RE = re.compile(r"(?i)community|allevents|songkick|bureau|partner|trivia l(?:ist|eague)|thotyssey|chamber|events guide|curious|nightlife cal")


def _fold_near_copies(cards):
    """Listings of one event under nearly the same title, SeatGeek's among them (near_copies.py)."""
    def tier(e):
        src = e.get("_source_venue") or ""
        if _is_aggregator_source(src, e.get("venue_url")) or _NEAR_COPY_GUIDE_RE.search(src):
            return 0
        return 1 if "meetup" in src.lower() else 2

    return near_copies.merge(
        cards,
        venue_words=lambda e: _plain_venue_words(e.get("venue")),
        pin=_cached_geo,
        elsewhere=_two_events,
        is_resale=lambda e: _is_resale_link({"venue": e.get("_source_venue"), "url": e.get("url")}),
        rank=lambda e: (tier(e), near_copies.own_listing(e), bool(e.get("price")), bool(e.get("image")), _url_priority(e.get("url"), e.get("_source_venue"))),
        as_link=lambda e: {"venue": _source_display_label(e.get("_source_venue") or "source", e.get("url")), "source": e.get("_source_venue") or "source",
                           "url": e.get("url"), "price": e.get("price"), "name": e.get("name"), "event_venue": e.get("venue")},
    )


_MATCH_GENERIC_WORDS = {
    "the", "at", "in", "of", "and", "new", "york", "nyc", "manhattan", "brooklyn", "queens", "bronx",
    "theatre", "theater", "tavern", "pub", "bar", "lounge", "brewery",
    "brewing", "cafe", "café", "center", "hall", "club", "studio", "house", "room",
    # every library shares these; branches are told apart by their own names
    "public", "library", "branch", "main", "central", "square", "sq", "arena", "stadium",
    # markets share these: "Artists & Fleas Williamsburg" is not the "Brooklyn Flea"
    "flea", "market",
    # Sour Mouse is not Sugar Mouse, "Old Man Hustle Comedy Club" not "Comedy in Harlem"
    "mouse", "comedy",
}


@lru_cache(maxsize=None)   # _merge_duplicates asks for every pair of listings on a day
def _match_words(venue_low):
    """The words that tell one venue from another, for _merge_duplicates' _venue_match."""
    # len >= 2: the "s" of "Rudy's" / "Lou's" is not a shared venue word
    words = {re.sub(r"s$", "", w) for w in re.findall(r"\w+", _mark_street_words(venue_low)) if len(w) >= 2} - _MATCH_GENERIC_WORDS
    return frozenset(words - _WEAK_VENUE_WORDS or words)


def _merge_duplicates(events, word_freq=None):
    """Collapse events sharing a normalized name or head title within the same day bucket.

    Preserves the best physical venue, merges prices across primary and alt sources,
    and attaches alt sources so users can compare providers. Preserves distinct
    showtimes from the same primary source (e.g. 7:00 PM and 9:30 PM performances),
    while merging cross-source postings of the same show.
    """
    for ev in events:
        if isinstance(ev, dict):
            _venue_from_address(ev)
    seen_exact = {}
    seen_head = {}
    seen_url = {}
    out = []
    generic_sources = {
        "ticketmaster", "seatgeek", "donyc citywide", "the skint nyc",
        "ticketmaster nyc", "seatgeek nyc", "dice.fm nyc", "resident advisor nyc",
        "nyc parks department", "meetup nyc", "nyc broadway lotteries", "luckyseat nyc broadway lotteries",
        "jambase nyc", "jazz-nyc.com (daily nyc live jazz)",
    }

    def _is_generic_feed(ev):
        if not isinstance(ev, dict):
            return False
        v_url = (ev.get("venue_url") or "").lower()
        if "/find/?keywords=" in v_url or "/d/ny--" in v_url or "donyc.com/events" in v_url:
            return True
        src = (ev.get("_source_venue") or ev.get("source") or "").strip().lower()
        if src in generic_sources or src.startswith(("allevents", "songkick")):
            return True
        if any(src.startswith(p) for p in ("meetup: nyc", "meetup: brooklyn", "meetup: queens")) and ("/find" in v_url or not v_url):
            return True
        return False

    def _source_score(ev):
        spec = 0 if _is_generic_feed(ev) else 20
        prio = _url_priority(ev.get("url"), ev.get("_source_venue") or ev.get("source"))
        if (ev.get("_source_venue") or ev.get("source") or "").strip().lower().startswith("jambase"):
            return prio - 20  # a third-party directory: only shows nobody else lists take its title/link/time
        return spec + prio

    def _is_different_show(e1, e2):
        if _only_occasion_shared(e1, e2):
            return True
        t1 = e1.get("_time")
        t2 = e2.get("_time")
        if not t1 and e1.get("date"):
            try:
                t1 = datetime.fromisoformat(str(e1["date"]).replace("Z", "+00:00"))
            except Exception:
                pass
        if not t2 and e2.get("date"):
            try:
                t2 = datetime.fromisoformat(str(e2["date"]).replace("Z", "+00:00"))
            except Exception:
                pass
        if not t1 or not t2:
            return False
        if t1.tzinfo is None:
            t1 = t1.replace(tzinfo=_tz())
        else:
            t1 = t1.astimezone(_tz())
        if t2.tzinfo is None:
            t2 = t2.replace(tzinfo=_tz())
        else:
            t2 = t2.astimezone(_tz())
        if (t1.hour == 0 and t1.minute == 0) or (t2.hour == 0 and t2.minute == 0):
            return False
        # Noon vs an evening show is a broker's untimed placeholder (e.g. SeatGeek 12 PM default)
        if ((t1.hour == 12 and t1.minute == 0 and t2.hour >= 16) or
                (t2.hour == 12 and t2.minute == 0 and t1.hour >= 16)):
            return False
        # Hourly departures of the same attraction tour collapse into one daily listing
        if _is_attraction_tour(e1) and _is_attraction_tour(e2):
            return False
        diff_mins = abs((t1 - t2).total_seconds()) / 60.0
        s1 = (e1.get("_source_venue") or e1.get("source") or "").lower()
        s2 = (e2.get("_source_venue") or e2.get("source") or "").lower()
        # Same source >= 45 min apart: separate sets (7:00 and 9:30), unless one listing comes from a
        # ticket reseller, whose times are often doors or off by an hour.
        resale = any(h in f"{e1.get('url')} {e2.get('url')}".lower() for h in (
            "eventschaser.com", "vividseats.com", "stubhub.com", "ticketnetwork.com", "tickpick.com"))
        if s1 and s1 == s2 and diff_mins >= 45 and not resale:
            return True
        if s1 != s2 and diff_mins <= 90:
            return False
        if diff_mins > 90:
            return True
        return False

    def _separate_listings(e1, e2):
        """A source's own calendar with a page for each: it lists them as two events, so never
        merge them on loose venue/time/keyword similarity. Citywide feeds and promoters do post
        one event twice ("Wicked" / "Wicked New York Tickets"), so this doesn't apply to them."""
        s1 = (e1.get("_source_venue") or "").lower()
        u1, u2 = (e1.get("url") or "").rstrip("/"), (e2.get("url") or "").rstrip("/")
        if not (s1 and s1 == (e2.get("_source_venue") or "").lower() and u1 and u2 and u1 != u2):
            return False
        clubbing = {(e1.get("category") or "").lower(), (e2.get("category") or "").lower()} <= {"clubbing", "party"}
        p1, p2 = _page_id(u1), _page_id(u2)
        if p1 and p2 and p1 != p2 and not clubbing and _titles_unrelated(e1.get("name"), e2.get("name")):
            return True  # Ticketmaster's Rangers and Knicks pages at the Garden, a promoter's speed dating and game night
        if (_is_generic_feed(e1) or _is_aggregator_source(s1, e1.get("venue_url"))
                or s1.startswith(("allevents", "luma", "songkick"))):
            return False
        if clubbing:
            return False
        # A shared fallback (the source's calendar page) is not an event page
        return u1 != (e1.get("venue_url") or "").rstrip("/") and u2 != (e2.get("venue_url") or "").rstrip("/")

    def _far_apart(e1, e2):
        """Same title at two places we can locate, over half a mile apart: separate events
        ("Trivia Night" at two bars, a citywide program at two museums)."""
        g1, g2 = _cached_geo(e1), _cached_geo(e2)
        if not (g1 and g2) or g1.get("lat") is None or g2.get("lat") is None:
            return False
        dlat = (g1["lat"] - g2["lat"]) * 69.0
        dlng = (g1["lng"] - g2["lng"]) * 52.5  # miles per degree of longitude at NYC's latitude
        return (dlat * dlat + dlng * dlng) ** 0.5 > 0.5

    def _venue_match(v1, v2, e1, e2):
        if not v1 or not v2:
            return True
        v1_low = v1.lower()
        v2_low = v2.lower()
        if _distinct_venues(v1_low, v2_low, e1, e2):
            return False  # even through a citywide feed: two real places, two shows
        if v1_low in generic_sources or v2_low in generic_sources or _is_generic_feed(e1) or _is_generic_feed(e2):
            return True
        if v1_low == v2_low:
            return True
        w1, w2 = _match_words(v1_low), _match_words(v2_low)
        if w1 and w2 and (w1 & w2):
            return True
        if e1 and e2:
            g1 = _cached_geo(e1)
            g2 = _cached_geo(e2)
            if g1 and g2:
                if g1.get("venue") and g1.get("venue") == g2.get("venue"):
                    return True
                if abs(g1["lat"] - g2["lat"]) < 0.0015 and abs(g1["lng"] - g2["lng"]) < 0.0015:
                    return True
        return False

    for e in events:
        # Normalize ticket_url
        t_url = e.get("ticket_url")
        if t_url and t_url != e.get("url"):
            p_ticket = _url_priority(t_url)
            p_curr = _url_priority(e.get("url"), e.get("_source_venue") or e.get("source"))
            raw_src = e.get("_source_venue") or e.get("source") or e.get("venue") or "source"
            if p_ticket > p_curr:
                old_u = e.get("url")
                old_s = _source_display_label(raw_src, old_u)
                e["url"] = t_url
                e.setdefault("_alt_sources", [])
                if old_u and not any(a.get("url") == old_u for a in e["_alt_sources"]):
                    e["_alt_sources"].append({"venue": old_s, "source": raw_src, "url": old_u, "price": e.get("price")})
            else:
                src_label = _source_display_label(raw_src, t_url)
                e.setdefault("_alt_sources", [])
                if not any(a.get("url") == t_url for a in e["_alt_sources"]):
                    e["_alt_sources"].append({"venue": src_label, "source": raw_src, "url": t_url, "price": e.get("price")})

        raw_name = unescape(e.get("name") or "").strip()
        e["name"] = raw_name
        full = re.sub(r"[^a-z0-9]+", " ", _strip_accents(raw_name.lower())).strip()
        venue_str = e.get("venue") or ""
        head = _cached_head(e)
        venue = venue_str.lower()
        curl = _clean_event_url(e.get("url"))
        # A link that is just the source's listing page (calendar fallback) identifies the
        # source, not the event: many distinct events share it, so it can't anchor a match.
        v_cal = known_venue_calendar(venue_str)
        if curl and (curl == _clean_event_url(e.get("venue_url")) or (v_cal and curl == _clean_event_url(v_cal))):
            curl = ""

        match = None
        # 0. Canonical specific URL match check
        if curl and curl in seen_url:
            for cand in seen_url[curl]:
                s_cand = (cand.get("_source_venue") or cand.get("source") or "").lower()
                s_cur = (e.get("_source_venue") or e.get("source") or "").lower()
                if s_cand != s_cur or not _is_different_show(e, cand):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 1. Exact match check (cross-posted Meetup/aggregator events with identical title+time
        #    merge even if one organizer pinned a nearby meeting spot >0.5 mi away).
        if not match and full and len(full) >= 4 and full in seen_exact:
            is_gen_e = _is_generic_feed(e) or _is_aggregator_source(e.get("_source_venue"))
            for cand in seen_exact[full]:
                if _is_different_show(e, cand):
                    continue
                if _is_generic_head(full) and not _may_share_place(e, cand):
                    continue  # "New Years Eve Party" at The Ditty and at a warehouse are two parties
                is_gen_c = _is_generic_feed(cand) or _is_aggregator_source(cand.get("_source_venue"))
                if (is_gen_e and is_gen_c) or not _far_apart(e, cand):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 2. Normalized head match check
        if not match and head and len(head) >= 4 and not _is_generic_head(head) and head in seen_head:
            for cand in seen_head[head]:
                c_venue = (cand.get("venue") or "").lower()
                if _numbers_conflict(raw_name, cand.get("name")) or _separate_listings(e, cand):
                    continue
                if _venue_match(venue, c_venue, e, cand):
                    if not _is_different_show(e, cand):
                        if _two_events(e, cand):
                            continue
                        match = cand
                        break

        # 3. Same physical venue title prefix/containment match
        if not match and head and len(head) >= 4 and not _is_generic_head(head):
            for cand in out:
                c_venue = (cand.get("venue") or "").lower()
                if _numbers_conflict(raw_name, cand.get("name")) or _separate_listings(e, cand):
                    continue
                if _venue_match(venue, c_venue, e, cand) and not _is_different_show(e, cand):
                    cand_head = _cached_head(cand)
                    if cand_head and not _is_generic_head(cand_head):
                        # Never between two named venues: "Trivia Night" at one bar, "Trivia Night at AVO TACO"
                        if (cand_head.startswith(head) or head.startswith(cand_head)) and min(len(head), len(cand_head)) >= 6 \
                                and _may_share_place(e, cand):
                            if _two_events(e, cand):
                                continue
                            match = cand
                            break
                        # Looser containment / shared two-word prefix only at the same physical
                        # venue: generic feeds match any venue, and two different "run club" or
                        # "open mic" listings at 7pm must not collapse into one.
                        if not _same_physical_venue(e, cand):
                            continue
                        if (cand_head in head or head in cand_head) and min(len(head), len(cand_head)) >= 6:
                            if _two_events(e, cand):
                                continue
                            match = cand
                            break
                        h_words = head.split()
                        c_words = cand_head.split()
                        if len(h_words) >= 2 and len(c_words) >= 2 and h_words[:2] == c_words[:2]:
                            prefix2 = " ".join(h_words[:2])
                            if not _is_generic_head(prefix2) and len(prefix2) >= 6 and not _HOW_TO_RE.match(prefix2):
                                if _two_events(e, cand):
                                    continue
                                match = cand
                                break

        # 4. Same physical venue & start within 15 min, same comedy/theater/dance/community
        #    category, and a shared distinctive title word. Words from the venue name don't
        #    count, so concurrent rooms ("Comedy Cellar MacDougal" / "Comedy Cellar Village
        #    Underground") stay separate.
        if not match and venue and len(venue) >= 4:
            t_e = e.get("_time")
            cat_e = (e.get("category") or "").lower()
            for cand in out if cat_e in ("comedy", "theater", "dance", "community") else ():
                t_c = cand.get("_time")
                if not t_e or not t_c or abs((t_e - t_c).total_seconds()) > 15 * 60:
                    continue
                if cat_e != (cand.get("category") or "").lower():
                    continue
                if _separate_listings(e, cand) or _numbers_conflict(raw_name, cand.get("name")):
                    continue
                if not _same_physical_venue(e, cand) or _is_different_show(e, cand):
                    continue
                stop = _STEP4_STOPWORDS | set(re.findall(r"\w+", venue)) | set(re.findall(r"\w+", (cand.get("venue") or "").lower()))
                words_e = {w for w in re.findall(r"\w+", raw_name.lower()) if len(w) >= 4} - stop
                words_c = {w for w in re.findall(r"\w+", (cand.get("name") or "").lower()) if len(w) >= 4} - stop
                if words_e & words_c:
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 5. Same venue, start within 90 min, titles that differ only in formatting
        #    ("half•alive"/"halfalive", "MoMA: Free Friday"/"Free Friday", "X presents: Y"/"Y")
        if not match:
            keys_e = _cached_variants(e)
            t_e = e.get("_time")
            for cand in out:
                t_c = cand.get("_time")
                if not t_e or not t_c or abs((t_e - t_c).total_seconds()) > 90 * 60:
                    continue
                if not _same_physical_venue(e, cand) or _is_different_show(e, cand):
                    continue
                if _numbers_conflict(raw_name, cand.get("name")):
                    continue  # "Ages 27-37" vs "Ages 36-48", "Round 3" vs "Round 5"
                keys_c = _cached_variants(cand)
                if _separate_listings(e, cand) and not (
                        (t_e == t_c and keys_e[:1] == keys_c[:1])
                        or (_is_generic_feed(e) and _titles_equivalent(keys_e, keys_c))):
                    # Same source, two pages: separate events, except the same title at the same
                    # minute ("X" / "X (21 and Over)") or a citywide feed listing one show twice
                    continue
                if _titles_equivalent(keys_e, keys_c):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 6. A promoter's double posting of one club night: same source, same venue string,
        #    same start minute, both nightlife/party ("#1 REGGAETON BAR in Manhattan" and
        #    "#1 LATIN THURSDAY Party in Manhattan" at San Antonios, 10 PM). Classes and
        #    shows at multi-room venues keep their separate listings.
        if not match and venue and (e.get("category") or "").lower() in ("clubbing", "party"):
            t_e = e.get("_time")
            s_e = (e.get("_source_venue") or "").lower()
            for cand in out:
                if (t_e and cand.get("_time") == t_e and (cand.get("venue") or "").lower() == venue
                        and (cand.get("_source_venue") or "").lower() == s_e
                        and (cand.get("category") or "").lower() in ("clubbing", "party")):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 7. Cross-listed by different organizers: same physical venue, same start minute and
        #    3/4 of the distinctive title words shared ("Speed Dating for Single Professionals
        #    Ages 40s & 50s" / "Single Professionals Ages 40s & 50s Speed Dating"). Intermediate
        #    vs Advanced Hip-Hop at one studio (2/3 shared) stays two listings.
        if not match and venue:
            t_e = e.get("_time")
            w_e = _title_words(raw_name)
            if t_e and len(w_e) >= 2:
                for cand in out:
                    if cand.get("_time") != t_e or not _same_physical_venue(e, cand):
                        continue
                    w_c = _title_words(cand.get("name"))
                    if (len(w_c) >= 2 and len(w_e & w_c) >= 0.75 * len(w_e | w_c)
                            and not _numbers_conflict(raw_name, cand.get("name"))):
                        if _two_events(e, cand):
                            continue
                        match = cand
                        break

        # 8. Same venue and time from two sources under different titles (see _same_event_retitled)
        if not match and word_freq:
            for cand in out:
                if _same_event_retitled(e, cand, word_freq):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 8b. Collapse AllEvents duplicate onto an existing direct/primary listing at the same
        #     physical venue when distinctive title words overlap (even if AllEvents's start time
        #     is off by a few hours or midnight-placeholder).
        if not match and venue and w_e:
            is_ae_e = "allevents" in (e.get("_source_venue") or "").lower()
            t_e = e.get("_time")
            for cand in out:
                is_ae_c = "allevents" in (cand.get("_source_venue") or "").lower()
                if is_ae_e == is_ae_c:
                    continue
                t_c = cand.get("_time")
                if not t_e or not t_c:
                    continue
                if not _same_physical_venue(e, cand) or _numbers_conflict(raw_name, cand.get("name")) \
                        or _only_occasion_shared(e, cand):
                    continue
                w_c = _title_words(cand.get("name"))
                # One title inside the other ("MJ" / "MJ The Musical Tickets"), not counting words
                # that only name the place ("Q.E.D. Astoria" is not "Free Hookah Mondays at Egypt
                # Astoria"). Then AllEvents' start time doesn't matter: it is often wrong (Rangers at
                # 12:30 for a 7pm game). Looser overlaps still need the times within 4 hours.
                place = _venue_words(e) | _venue_words(cand)
                a_w, c_w = w_e - place, w_c - place
                nested = bool(a_w and c_w) and (a_w <= c_w or c_w <= a_w)
                if not nested and not (e.get("_time_unknown") or cand.get("_time_unknown")) \
                        and abs((t_e - t_c).total_seconds()) > 4 * 3600:
                    continue
                if nested or (len(w_c) >= 2 and len(w_e) >= 2 and len(w_e & w_c) >= max(2, 0.5 * min(len(w_e), len(w_c)))):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        # 8c. A directory's artist-only title against the venue's tour title: "Syd" (Songkick,
        #     SeatGeek) and "Syd: Beard Tour" (the venue, Ticketmaster), same room, same start.
        #     One side must be a citywide directory, and one title must sit inside the other
        #     once words that only name the place are set aside.
        if not match and venue and w_e and e.get("_time") and not e.get("_time_unknown"):
            gen_e = _is_generic_feed(e)
            for cand in out:
                if cand.get("_time") != e["_time"] or cand.get("_time_unknown") or not (gen_e or _is_generic_feed(cand)):
                    continue
                if e.get("_venue_unknown") or cand.get("_venue_unknown"):
                    continue  # a hidden venue matches anything: not enough to go on
                if not _same_physical_venue(e, cand) or _numbers_conflict(raw_name, cand.get("name")):
                    continue
                place = _venue_words(e) | _venue_words(cand)
                a_w, c_w = w_e - place, _title_words(cand.get("name")) - place
                if a_w and c_w and (a_w <= c_w or c_w <= a_w):
                    if _two_events(e, cand):
                        continue
                    match = cand
                    break

        if match:
            same_place = _may_share_place(e, match)  # before the card's venue can change below
            # Every start time the merged listings give; the card shows the others next to its own.
            seen = match.setdefault("_times_seen", [])
            for t in (_event_local_time(match), _event_local_time(e)):
                if t and not match.get("_time_unknown") and t not in seen:
                    seen.append(t)
            # Consolidate hourly tour departures into a single daily listing
            if _is_attraction_tour(match) or _is_attraction_tour(e):
                t_m, t_new = _event_local_time(match), _event_local_time(e)
                times = match.setdefault("_tour_times", [])
                for t in (t_m, t_new):
                    if t and t not in times:
                        times.append(t)
                if t_m and t_new and t_new < t_m:
                    match["_time"] = t_new
                    if e.get("date"):
                        match["date"] = e["date"]
                times.sort()
                if len(times) > 1:
                    match["description"] = (f"Departures from {times[0].strftime('%-I:%M %p')} to "
                                            f"{times[-1].strftime('%-I:%M %p')} at {match.get('venue') or 'the venue'}.")

            # Upgrade a placeholder time (midnight / noon) once a confirmed evening showtime arrives
            m_time, e_time = match.get("_time"), e.get("_time")
            if (m_time and e_time and not e.get("_time_unknown")
                    and (match.get("_time_unknown") or (e_time.hour >= 16
                         and (m_time.hour == 0 or (m_time.hour == 12 and m_time.minute == 0))))):
                match["_time"] = e_time
                match["_time_unknown"] = False
                if e.get("date"):
                    match["date"] = e["date"]

            match.setdefault("_alt_sources", [])
            src_url = e.get("url")
            raw_src = e.get("_source_venue") or e.get("source") or e.get("venue") or "source"
            src_label = _source_display_label(raw_src, src_url)
            if src_url and not any(a.get("url") == src_url for a in match["_alt_sources"]) and src_url != match.get("url"):
                match["_alt_sources"].append({"venue": src_label, "source": raw_src, "url": src_url, "price": e.get("price"), "name": e.get("name"), "event_venue": e.get("venue")})

            if match.get("_venue_unknown") and not e.get("_venue_unknown") and e.get("venue"):
                match["venue"] = e["venue"]
                match.pop("_venue_unknown", None)
                for k in ("lat", "lng", "address"):
                    if e.get(k):
                        match[k] = e[k]
                for k in _MEMO_KEYS:
                    match.pop(k, None)

            cand_t_url = e.get("ticket_url")
            if cand_t_url and cand_t_url != match.get("url"):
                t_label = _source_display_label(raw_src, cand_t_url)
                if not any(a.get("url") == cand_t_url for a in match["_alt_sources"]):
                    match["_alt_sources"].append({"venue": t_label, "source": raw_src, "url": cand_t_url, "price": e.get("price")})

            # Whose price/genre the card shows: noted before the main link can change hands below
            match.setdefault("_price_rank", _price_rank(match))
            match.setdefault("_genre_rank", _genre_rank(match) if match.get("genre") else -1)
            # Upgrade primary source if newly arrived event has higher source specificity or URL priority
            cur_prio = _source_score(match)
            new_prio = _source_score(e)
            # Equal rank: the venue's own listing beats another organization's
            own = lambda x: bool(_venue_words({"venue": x.get("_source_venue")}) & _venue_words(x))
            if new_prio == cur_prio and own(e) and not own(match):
                new_prio += 1
            if new_prio > cur_prio:
                old_url = match.get("url")
                old_src = match.get("_source_venue") or match.get("source") or "source"
                old_label = _source_display_label(old_src, old_url)
                if old_url and not any(a.get("url") == old_url for a in match["_alt_sources"]):
                    match["_alt_sources"].append({"venue": old_label, "source": old_src, "url": old_url, "price": match.get("price"), "name": match.get("name"), "event_venue": match.get("venue")})
                match["url"] = e.get("url")
                match["name"] = e.get("name")
                # The card takes the category of the listing whose title it shows
                if e.get("category") not in (None, "other", "community"):
                    match["category"] = e["category"]
                for k in _MEMO_KEYS:
                    match.pop(k, None)
                if (match.get("venue", "").lower() in generic_sources or _is_generic_feed(match) or (e.get("venue") and not _is_generic_feed(e))) \
                        and (not e.get("_venue_unknown") or match.get("_venue_unknown")):
                    match["venue"] = e.get("venue")  # never replace a real venue with a placeholder
                    if e.get("lat") and e.get("lng"):  # the pin and street are that venue's, not the last one's
                        match["lat"], match["lng"] = e["lat"], e["lng"]
                        if e.get("address"):
                            match["address"] = e["address"]
                        elif not same_place:
                            match.pop("address", None)
                match["_source_venue"] = e.get("_source_venue") or e.get("source")
                if e.get("venue_url"):
                    match["venue_url"] = e.get("venue_url")
                if e.get("_time") and (e["_time"].hour != 0 or e["_time"].minute != 0):
                    match["_time"] = e["_time"]
                    # The label is printed from "date": keep it in step, or a card sorted by the
                    # venue's 7:30 show reads "6:30 PM" (a ticket site's doors time).
                    if e.get("date"):
                        match["date"] = e["date"]
                # Clean up _alt_sources so match["url"] is not duplicated in its own alt list
                match["_alt_sources"] = [a for a in match["_alt_sources"] if a.get("url") != match.get("url")]

            if _more_exact_room(e, match):
                match["venue"], match["lat"], match["lng"] = e["venue"], e["lat"], e["lng"]
                match["address"] = e.get("address")
                for k in _MEMO_KEYS:
                    match.pop(k, None)

            # A venue feed may link only an organizer homepage or /events page; an RSVP page for
            # this specific event (Luma, Eventbrite, Meetup, ...) is the better primary link.
            if _is_generic_link(match.get("url")):
                rsvp = next((a for a in match["_alt_sources"] if _is_event_specific_link(a.get("url"))), None)
                if rsvp:
                    old_url = match.get("url")
                    match["_alt_sources"] = [a for a in match["_alt_sources"] if a is not rsvp]
                    if old_url and not any(a.get("url") == old_url for a in match["_alt_sources"]):
                        old_src = match.get("_source_venue") or "source"
                        match["_alt_sources"].append({"venue": _source_display_label(old_src, old_url), "source": old_src, "url": old_url, "price": match.get("price"), "name": match.get("name"), "event_venue": match.get("venue")})
                    match["url"] = rsvp["url"]

            # If match has 19:00:00 (Eventbrite discovery fallback) while e has a real/earlier time, prefer e
            m_time = match.get("_time")
            e_time = e.get("_time")
            m_src = (match.get("_source_venue") or match.get("venue") or "").lower()
            if "eventbrite" in m_src and m_time and m_time.hour == 19 and m_time.minute == 0 and e_time and not (e_time.hour == 19 and e_time.minute == 0):
                match["_time"] = e_time
                if e.get("date"):
                    match["date"] = e["date"]

            # Presenter tag resolution: only real non-generic co-presenters
            cand_src = (match.get("_source_venue") or "").strip()
            e_src = (e.get("_source_venue") or "").strip()
            v_name = (match.get("venue") or "").strip().lower()
            if e_src and not _is_generic_feed(e) and e_src.lower() not in generic_sources and e_src.lower() not in v_name and e_src.lower() != cand_src.lower():
                match["_presenter"] = e_src
            elif cand_src and not _is_generic_feed(match) and cand_src.lower() not in generic_sources and cand_src.lower() not in v_name and cand_src.lower() != (e_src or "").lower():
                if cand_src.lower() != (match.get("_source_venue") or "").lower():
                    match["_presenter"] = cand_src
                else:
                    match["_presenter"] = None
            else:
                match["_presenter"] = None

            # The venue's own price beats a listings site's ("$5 + fee" over "Free"). Between two
            # amounts, a ticket seller's beats a guide's whichever link ranks higher: Hot House
            # prints Blue Note's $20 minimum where TicketWeb has the $32 ticket. "Free" and other
            # wording keep the old rule, so a merged $1,348 gala can't reprice a free tree lighting.
            amount = lambda p: bool(re.search(r"[1-9]", str(p or ""))) and not re.search(r"\bfree\b", str(p or ""), re.I)
            e_rank, m_rank = _price_rank(e), match["_price_rank"]
            if e.get("price") and match.get("price") and e_rank != m_rank and amount(e["price"]) and amount(match["price"]):
                take_price = e_rank > m_rank
            else:
                take_price = bool(e.get("price")) and (not match.get("price") or new_prio > cur_prio)
            if take_price and (same_place or new_prio > cur_prio):  # or the card is now that listing's
                free_claim = bool(re.search(r"\bfree\b|^\$?0(\.00)?$", str(e["price"]).strip(), re.I))
                # A free Meetup/RSVP listing for a group outing doesn't make a ticketed show free.
                if not (free_claim and _TICKET_SELLER_RE.search(match.get("url") or "")):
                    match["price"] = e["price"]
                    match["_price_rank"] = e_rank
                    _copy_availability(e, match)  # whether it's sold out comes with the price it belongs to
            if e.get("sold_out") and not match.get("sold_out") and not match.get("price"):
                _copy_availability(e, match)
            if (not match.get("lat") or not match.get("lng")) and e.get("lat") and e.get("lng") \
                    and (same_place or match.get("venue") == e.get("venue")):
                match["lat"] = e["lat"]
                match["lng"] = e["lng"]
            if (not match.get("category") or match.get("category") in ("other", "community")) and e.get("category") and e.get("category") not in ("other", "community"):
                match["category"] = e["category"]
            elif match.get("category") == "music" and e.get("category") == "theater":
                m_venue = (match.get("venue") or "").lower()
                e_url = (e.get("url") or "").lower()
                if any(bt in m_venue for bt in BROADWAY_THEATRES) or "theatre" in m_venue or "theater" in m_venue or "broadway" in m_venue or "broadway" in e_url:
                    match["category"] = "theater"
            if not match.get("description") and e.get("description"):
                match["description"] = e["description"]

            if not match.get("image") and e.get("image"):
                match["image"] = e["image"]

            # The rest of what an event's page shows. An address only from the same place: a pin or a
            # street from a loosely matched listing would send people to the wrong door.
            hosts.merge(match, e)
            for _k in ("about", "page_image", "genres", "promoters", "min_age"):
                if not match.get(_k) and e.get(_k):
                    match[_k] = e[_k]
            if e.get("address") and not match.get("address") and not e.get("_venue_unknown") \
                    and not match.get("_venue_unknown") and _same_physical_venue(e, match):
                # ...and only when it agrees with where the card already is ("Party in New Jersey" merged with a
                # Brooklyn one, a Long Island City bar's trivia listed at its Brooklyn room)
                moved = {k: v for k, v in dict(match, address=e["address"]).items() if k not in _MEMO_KEYS}
                area = lambda x: _event_city(x.get("venue"), x.get("_source_venue"), resolve_event_geo(x), x)
                if area(moved) == area({k: v for k, v in match.items() if k not in _MEMO_KEYS}):
                    match["address"] = e["address"]
                    match["_address_for"] = match.get("venue")
            if not match.get("end") and not match.get("ends_at") and match.get("_time") == e.get("_time"):
                _end = e.get("ends_at") or e.get("end")
                if _end:
                    match["ends_at"] = _end

            for _sk in ("onsale", "presale", "presale_count"):
                if not match.get(_sk) and e.get(_sk):
                    match[_sk] = e[_sk]
            if e.get("genre"):
                g_rank = _genre_rank(e)
                if not match.get("genre") or g_rank > match["_genre_rank"]:
                    match["genre"] = e["genre"]
                    match["_genre_rank"] = g_rank
        else:
            if curl:
                seen_url.setdefault(curl, []).append(e)
            if full and len(full) >= 4:
                seen_exact.setdefault(full, []).append(e)
            if head and len(head) >= 4 and not _is_generic_head(head):
                seen_head.setdefault(head, []).append(e)
            out.append(e)

    for ev in out:
        for k in _MEMO_KEYS:
            ev.pop(k, None)
        # A later copy moved the card to another venue: the address borrowed for the first one goes
        borrowed_for = ev.pop("_address_for", None)
        if borrowed_for and not _plain_venue_words(borrowed_for) & _plain_venue_words(ev.get("venue")):
            ev.pop("address", None)
        if "google.com/search" in (ev.get("url") or "") or not ev.get("url"):
            v_cal = known_venue_calendar(ev.get("venue"))
            if v_cal:
                ev["url"] = v_cal
        # An RSVP-platform group outing ("Free" on Meetup) merged with a ticketed show must not
        # advertise the show itself as free.
        if re.search(r"\bfree\b", str(ev.get("price") or ""), re.I):
            urls = [ev.get("url") or ""] + [a.get("url") or "" for a in ev.get("_alt_sources") or []]
            if any(_RSVP_HOST_RE.search(u) for u in urls) and any(_TICKET_SELLER_RE.search(u) for u in urls):
                ev["price"] = None
    out = _fold_guide_copies(out)
    out = _drop_contradicted_directory_cards(out)
    out = _fold_second_copies(out, word_freq)
    out = _fold_nye_street_address_copies(out, word_freq)
    for ev in out:
        _carnegie_direct_link(ev)
        _prefer_primary_link(ev)
        ev.pop("_price_rank", None)
        ev.pop("_genre_rank", None)
    out = _fold_near_copies(out)  # after the links are settled: the card that stays keeps its own
    # One start time per card: "date" (labels, calendar links, .ics, schedule keys, guide pages)
    # always follows _time (sort order, data-epoch), whichever listing's time won above.
    for e in out:
        if isinstance(e.get("_time"), datetime) and not e.get("_time_unknown"):
            e["date"] = e["_time"].astimezone(timezone.utc).isoformat()
            e["_other_times"] = _other_start_times(e)
    return out


# A start at exactly midnight is believable for these; anywhere else it means "no time given".
_REAL_MIDNIGHT_CATEGORIES = {"clubbing", "party", "music", "comedy", "film"}


def _is_keyword_feed(result):
    """A search of someone else's site by keyword or topic ("Meetup: Drag Shows", "AllEvents:
    Theatre"). What it returns only loosely fits the topic: the drag search finds Dungeons &
    Dragons nights, the jazz search finds hip-hop classes at Broadway Dance Center."""
    name = str(result.get("venue") or "").lower()
    return name.startswith(("meetup: ", "allevents", "eventbrite: ")) or "/find/?keywords=" in str(result.get("url") or "").lower()


def _title_says_otherwise(name, venue):
    """True when the title itself places the event in a category other than theater."""
    return guess_category(name, "community", venue=venue) not in ("community", "theater")


# AllEvents' city feeds take in trade fairs abroad ("Shanghai 上海, China") and travel packages
# that "depart" from JFK.
_ALLEVENTS_ELSEWHERE_RE = re.compile(
    r",\s*(china|india|japan|korea|vietnam|thailand|singapore|dubai|uae|united arab emirates|united kingdom|england|"
    r"france|germany|italy|spain|portugal|netherlands|mexico|brazil|colombia|nigeria|ghana|costa rica|canada|australia)\s*$"
    r"|international airport|\bjfk airport\b|laguardia airport", re.I)


# AllEvents' evergreen ticket listings give only the city as the venue ("New York, N.Y."). Only
# AllEvents: other feeds (City Parks Foundation's "Manhattan") name the place in the title.
_CITY_ONLY_VENUE_RE = re.compile(
    r"^\s*(new york( city)?|nyc|manhattan|brooklyn|queens|(the )?bronx|staten island)\s*(,\s*(n\.?\s?y\.?|new york)\s*)?(,?\s*(usa?|united states))?\s*$", re.I)


_AIRPORT_VENUE_RE = re.compile(r"(?i)international airport|\bjfk airport\b|laguardia airport|newark liberty")


def _is_allevents_only(e):
    """Only AllEvents lists this card. Its link may already be a stand-in, not AllEvents: a card at
    Carnegie Hall links Carnegie's calendar, with the AllEvents page kept as an "also on" link, and
    that card must still count as AllEvents' (a bogus three-day Mountain Goats run, Dec 9-11, for
    shows on the 10th and 11th, stayed on the 9th)."""
    if "allevents." in (e.get("url") or "").lower():
        return True
    if not (e.get("_source_venue") or "").lower().startswith("allevents"):
        return False
    alts = [a.get("url") or "" for a in e.get("_alt_sources") or []]
    return bool(alts) and all("allevents." in u.lower() for u in alts)


_PROMO_CATEGORIES = ("clubbing", "party", "dance")
_STOPWORDS_VENUE = {"the", "nyc", "new", "york", "bar", "club", "lounge", "rooftop", "brooklyn", "queens", "parties", "party", "events"}


def _venue_key(v):
    v = re.sub(r"\s*\(.*", "", (v or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", v).strip()[:24]


def _collapse_promoter_repeats(buckets):
    """Eventbrite party promoters post one night under a dozen titles ("Remix Fridays at Kimoto
    Rooftop", "#bestbirthdayspecials every Friday at Kimoto Rooftop", ...). Keep one card per
    promoter, venue and night. A venue's own organizer page (The Delancey's Fridays and its
    reggaeton room) books several real nights and is left alone."""
    for day, evs in buckets.items():
        seen = {}
        keep = []
        for e in sorted(evs, key=lambda x: (x.get("_time") or datetime.max.replace(tzinfo=_tz()), len(x.get("name") or ""))):
            src = e.get("_source_venue") or ""
            if "/organizers/" not in (e.get("venue_url") or "") or (e.get("category") or "") not in _PROMO_CATEGORIES:
                keep.append(e)
                continue
            vk = _venue_key(e.get("venue"))
            src_words = set(re.findall(r"[a-z0-9]+", src.lower())) - _STOPWORDS_VENUE
            if not vk or src_words & set(vk.split()):
                keep.append(e)
                continue
            key = (src, vk)
            if key in seen:
                continue
            seen[key] = e
            keep.append(e)
        if len(keep) != len(evs):
            kept = {id(x) for x in keep}
            buckets[day] = [x for x in evs if id(x) in kept]


def _drop_allevents_off_nights(buckets, window_days=7):
    """AllEvents dates are often wrong: placeholder dates for long-running shows (Wicked on a
    Monday, when the Gershwin is dark) and one-off shows filed a day early (John Scofield at the
    Town Hall on Monday; Ticketmaster and the presenter say Tuesday). When a direct source lists
    the same show at the same venue within a week of the AllEvents date but not on it, the
    AllEvents card is wrong: drop it."""
    runs = {}  # title word -> (day, direct card)
    for day, evs in buckets.items():
        for e in evs:
            if not _is_allevents_only(e):
                for w in _title_words(e.get("name")):
                    runs.setdefault(w, []).append((day, e))
    for day, evs in buckets.items():
        keep = []
        for e in evs:
            words = _title_words(e.get("name")) if _is_allevents_only(e) and not e.get("_venue_unknown") else None
            if words:
                nights = set()
                for w in words:
                    for d, c in runs.get(w, ()):
                        if d in nights or abs((d - day).days) > window_days:
                            continue
                        if c.get("_venue_unknown"):
                            continue
                        wc = _title_words(c.get("name"))
                        # Same title; AllEvents' title a 2+ word short form of the direct one ("Michelle
                        # Wolf" / "Michelle Wolf: Best Job in the World"); or the direct title inside
                        # AllEvents' with 3+ words or half of it ("CBS Sports Classic"), so a bare "New
                        # York Philharmonic" or "Avengers: Doomsday" doesn't stand for every concert or
                        # movie-night hangout.
                        same = (wc == words or (len(words) >= 2 and words <= wc)
                                or (wc <= words and (len(wc) >= 3 or (len(wc) >= 2 and 2 * len(wc) >= len(words)))))
                        if same and _same_physical_venue(e, c):
                            nights.add(d)
                if nights and day not in nights:
                    continue
            keep.append(e)
        buckets[day] = keep
    for day in [d for d, evs in buckets.items() if not evs]:
        del buckets[day]


_CINEMA_CHAIN_RE = re.compile(r"(?i)\b(amc|regal|cinemark|showcase cinemas?|cinepolis|cin[eé]polis|look dine-in cinemas?|imax)\b")


def _cinema_key(e):
    blob = f"{e.get('venue') or ''} {e.get('_source_venue') or ''}".lower()
    if "house of wax" in blob:
        return None
    for fv in CINEMA_VENUES:
        if fv in blob:
            return fv
    # Multiplex chains, for films only: a comedy night upstairs at a Regal is not a screening
    m = _CINEMA_CHAIN_RE.search(e.get("venue") or "")
    if m and (e.get("category") or "").lower() == "film":
        return (e.get("venue") or "").strip().lower()
    return None


def _cinema_title_key(name):
    t = re.sub(r"\s*\(\d{1,2}:\d{2}\s*[ap]m\)\s*$", "", (name or "").strip(), flags=re.I)
    t = re.sub(r"^film\s+forum:\s*", "", t, flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


_FILM_FORMAT_RE = re.compile(r"(?i)\b(35|70|16)\s?mm\b")
_SPECIAL_SCREENING_RE = re.compile(
    r"(?i)\b(q\s?&\s?a|premiere|festival|in person|director|discussion|talkback|"
    r"sneak|preview|party|sing-?along|quote-?along|marathon|introduced|intro by|conversation)\b")


def is_special_screening(e):
    """A screening worth the main calendar: a Q&A, premiere, festival or party. A 35mm or 70mm print shown
    once counts too, but not a new release on 70mm several times a day (see _mark_regular_cinema_runs)."""
    return bool(_SPECIAL_SCREENING_RE.search(f"{e.get('name') or ''} {e.get('film_note') or ''}"))


def _mark_regular_cinema_runs(buckets):
    """At a cinema, a title that plays on 3+ days within a week or has multiple showtimes in one
    day is a regular run: mark it `film_only` (shown on /film/, not the main calendar), keeping
    one-off and special screenings everywhere."""
    days_by_film = {}
    day_showtimes = {}
    for day, evs in buckets.items():
        for e in evs:
            ck = _cinema_key(e)
            if not ck:
                continue
            tk = _cinema_title_key(e.get("name"))
            if not tk:
                continue
            days_by_film.setdefault((ck, tk), set()).add(day)
            n_times = max(1, len(e.get("_times_seen") or []))
            day_showtimes[(ck, tk, day)] = day_showtimes.get((ck, tk, day), 0) + n_times

    drop_films = {
        key for key, days in days_by_film.items()
        if any(sum(1 for d2 in days if 0 <= (d2 - d1).days < 7) >= 3 for d1 in days)
    }
    for day, evs in buckets.items():
        for e in evs:
            ck = _cinema_key(e)
            if ck and not e.get("film_only") and not is_special_screening(e):
                tk = _cinema_title_key(e.get("name"))
                if (ck, tk) in drop_films or day_showtimes.get((ck, tk, day), 0) >= 2:
                    e["film_only"] = True


def _is_date_only_feed(events):
    """True when nearly all of a feed's events sit at local midnight, i.e. it publishes dates
    without times (AllEvents, DanceUS) and its midnights mean nothing."""
    total = midnight = 0
    for e in events:
        try:
            t = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(_tz())
        except (TypeError, ValueError):
            continue
        total += 1
        midnight += t.hour == 0 and t.minute == 0
    return total >= 3 and midnight >= 0.8 * total


def _day_order(e):
    """Timed events by start time, then daily/attraction tours, then events with no known time."""
    t = e.get("_time")
    is_tour = _is_attraction_tour(e) or bool(e.get("_tour_times"))
    return (bool(e.get("_time_unknown")), is_tour, t or datetime.max.replace(tzinfo=_tz()), (e.get("name") or "").lower())


_SPAN_MONTH_DAYS_RE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\s*(?:[-–]|&|and)\s*(\d{1,2})\b", re.I)
_SPAN_FRI_SUN_RE = re.compile(
    r"\bfri(?:day)?[,\s]+sat(?:urday)?[,\s]+(?:&|and)\s+sun(?:day)?\b|\bfri(?:day)?\s*(?:[-–]|through|thru|to)\s*sun(?:day)?\b", re.I)
_SPAN_SAT_SUN_RE = re.compile(r"\bsat(?:urday)?\s*(?:[-–]|&|and|through|thru|to)\s*sun(?:day)?\b", re.I)
_SPAN_THU_SUN_RE = re.compile(r"\bthu(?:rs(?:day)?)?\s*(?:[-–]|through|thru|to)\s*sun(?:day)?\b", re.I)
_SPAN_DAYS_RE = re.compile(r"\b([2-9]|10)\s*days?\s*only\b|\b([2-9]|10)[- ]day\b", re.I)
_SPAN_UNTIL_RE = re.compile(r"(?:goes until|through|thru)\s+(\d{1,2})/(\d{1,2})", re.I)
MULTIDAY_MAX_DAYS = 10  # longer runs are "on view" listings, not a festival to repeat on every day


# Feeds that give a run's last day as a bare date, which reaches us as midnight at the start of that day
_DATE_ONLY_ENDS = ("allevents", "danceus", "findbachata")


def _detect_event_date_span(entry, start_date):
    """Last day of a multi-day event or festival (2 to 10 days), or None.

    Looks at the listing's own end ("end" timestamp or "ends"/"end_date" day) and at span words in the
    title or time text ("Nov 20-23", "Fri-Sun", "3-day", "thru 11/23")."""
    if isinstance(start_date, datetime):
        start_date = start_date.date()
    if not isinstance(start_date, date):
        return None
    end_date = None
    raw_end = entry.get("end")
    if raw_end and isinstance(raw_end, str):
        try:
            clean = raw_end.replace("Z", "+00:00")
            if "T" in clean or " " in clean:
                dt_end = datetime.fromisoformat(clean)
                dt_end = (dt_end if dt_end.tzinfo else dt_end.replace(tzinfo=_tz())).astimezone(_tz())
                # A night that runs past midnight (a party ending at 6 AM, a late show) is one night,
                # not two days: anything under 16 hours long stays on its start day.
                t0 = entry.get("_time")
                if isinstance(t0, datetime) and dt_end - t0 < timedelta(hours=16):
                    pass
                elif isinstance(t0, datetime) and (dt_end.hour, dt_end.minute) == (0, 0) \
                        and (t0.astimezone(_tz()).hour or t0.astimezone(_tz()).minute) \
                        and not (entry.get("_source_venue") or "").lower().startswith(_DATE_ONLY_ENDS):
                    # Noon Friday to midnight Saturday: Saturday is the last day, not Sunday
                    last = dt_end.date() - timedelta(days=1)
                    if last > start_date:
                        end_date = last
                elif dt_end.date() > start_date:
                    end_date = dt_end.date()
            else:
                d = datetime.strptime(clean[:10], "%Y-%m-%d").date()
                if d > start_date:
                    end_date = d
        except (TypeError, ValueError):
            pass
    for k in ("ends", "end_date"):
        v = entry.get(k)
        if v and isinstance(v, str):
            try:
                d = datetime.strptime(v[:10], "%Y-%m-%d").date()
                if d > start_date:
                    end_date = max(end_date or d, d)
            except (TypeError, ValueError):
                pass
    text = f"{entry.get('name') or ''} {entry.get('time') or ''}"

    def _push(cand):
        nonlocal end_date
        end_date = max(end_date or cand, cand)

    m = _SPAN_MONTH_DAYS_RE.search(text)
    if m:
        d1, d2 = int(m.group(1)), int(m.group(2))
        if d1 == start_date.day and d1 < d2 and d2 - d1 <= 10:
            try:
                _push(date(start_date.year, start_date.month, d2))
            except ValueError:
                pass
    if _SPAN_FRI_SUN_RE.search(text) and start_date.weekday() == 4:
        _push(start_date + timedelta(days=2))
    if _SPAN_SAT_SUN_RE.search(text) and start_date.weekday() == 5:
        _push(start_date + timedelta(days=1))
    if _SPAN_THU_SUN_RE.search(text) and start_date.weekday() == 3:
        _push(start_date + timedelta(days=3))
    m = _SPAN_DAYS_RE.search(text)
    if m:
        _push(start_date + timedelta(days=int(m.group(1) or m.group(2)) - 1))
    m = _SPAN_UNTIL_RE.search(text)
    if m:
        mm, dd = int(m.group(1)), int(m.group(2))
        try:
            cand = date(start_date.year + (1 if mm < start_date.month else 0), mm, dd)
            if start_date < cand <= start_date + timedelta(days=10):
                _push(cand)
        except ValueError:
            pass
    if end_date and 2 <= (end_date - start_date).days + 1 <= MULTIDAY_MAX_DAYS:
        return end_date
    return None


_NIGHTLIFE_CATEGORIES = {"clubbing", "nightlife", "party"}
_NIGHTLIFE_MAX = timedelta(hours=16)
NO_END_HOURS = 3  # a listing with no believable end time counts as over this long after it starts


def trusted_end(e):
    """The event's end (in site local tz) when believable, else None.

    Rejects placeholders: end at/before start, under 15 minutes, 11:59 PM, midnight-to-midnight,
    exactly 24 hours, or 12-24 hour spans (e.g. a bogus '7 PM to 8 AM'). Nightlife may run to 16 hours."""
    raw_start, raw_end = e.get("date") or "", e.get("end") or ""
    if not raw_end or ("T" not in raw_start and " " not in raw_start):
        return None
    tz = _tz()
    try:
        start = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(raw_end).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    start = (start if start.tzinfo else start.replace(tzinfo=tz)).astimezone(tz)
    end = (end if end.tzinfo else end.replace(tzinfo=tz)).astimezone(tz)
    length = end - start
    if length < timedelta(minutes=15) or length == timedelta(days=1) or (end.hour, end.minute) == (23, 59):
        return None
    if (start.hour, start.minute) == (0, 0) and (end.hour, end.minute) == (0, 0):
        return None
    if length <= timedelta(hours=12) or (length <= _NIGHTLIFE_MAX and (e.get("category") or "") in _NIGHTLIFE_CATEGORIES):
        return end
    if timedelta(days=1) < length <= timedelta(days=60):
        return end
    return None


def _next_midnight(t):
    return datetime.combine(t.date() + timedelta(days=1), datetime.min.time(), tzinfo=t.tzinfo)


def known_end(e):
    """When this row really ends, or None when we'd be guessing. For one day of a multi-day run that is the
    run's end, on its last day only."""
    t = e["_time"]
    t = t.astimezone(_tz()) if t.tzinfo else t.replace(tzinfo=_tz())
    if e.get("_multiday_span"):
        end = _run_end(e)
        return end if end and t < end <= _next_midnight(t) else None
    if e.get("_time_unknown"):
        return None
    for raw in (e.get("end"), e.get("ends_at")):
        end = trusted_end({**e, "end": raw}) if raw else None
        if end and timedelta(0) < end - t <= _NIGHTLIFE_MAX:
            return end
    return None


def over_at(e):
    """When a listing stops being shown: the one rule for the site build, venue pages and neighborhood pages.
    Its real end if known; the end of its day for a day of a multi-day run, or with no start time; else
    NO_END_HOURS after it starts."""
    t = e["_time"]
    t = t.astimezone(_tz()) if t.tzinfo else t.replace(tzinfo=_tz())
    end = known_end(e)
    if end:
        return end
    if e.get("_multiday_span") or e.get("_time_unknown") or not (t.hour or t.minute):
        return _next_midnight(t)
    run = trusted_end(e)
    if run and run - t > timedelta(days=1):  # a run too long to list on each day
        return _next_midnight(t)
    return t + timedelta(hours=NO_END_HOURS)


def _still_live_past_midnight(entry, now_local):
    """True if a single-night event from yesterday is still on right after midnight (see over_at)."""
    t = entry.get("_time")
    if not isinstance(t, datetime) or entry.get("_time_unknown"):
        return False
    if t.date() != now_local.date() - timedelta(days=1):
        return False
    return over_at(entry) > now_local


def _run_end(e):
    """A listing's own end timestamp as published, in site local time, or None (also for a bare date)."""
    raw = str(e.get("end") or "")
    if "T" not in raw and " " not in raw:
        return None
    try:
        end = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return end.astimezone(_tz()) if end.tzinfo else end.replace(tzinfo=_tz())


def multiday_day_end_epoch(e):
    """When one day of a multi-day run ends: the run's own end if it falls on that day, else midnight
    (port of boston_events#254, which keeps convention days listed until they close)."""
    t = e["_time"]
    local = t.astimezone(_tz()) if t.tzinfo else t.replace(tzinfo=_tz())
    day_end = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), tzinfo=_tz())
    try:
        end = datetime.fromisoformat(str(e.get("end") or e.get("end_date") or ""))
        end = end.astimezone(_tz()) if end.tzinfo else end.replace(tzinfo=_tz())
        if local < end < day_end:
            day_end = end
    except ValueError:
        pass
    return int(day_end.timestamp())


def event_sort_key(e):
    """Order within a day: timed events by start, then "Time TBA" ones (their time is a placeholder),
    then any without a time at all (port of boston_events#254)."""
    t = e.get("_time")
    return (t is None, bool(e.get("_time_unknown")), t or datetime.max.replace(tzinfo=_tz()))


def group_by_date(results, include_film_only=False):
    """Events by day, plus date-less (tba) and ongoing listings. Regular movie showtimes
    (`film_only`) belong on the /film/ page alone, so they're left out unless asked for."""
    now_local = datetime.now(_tz())
    today = now_local.date()
    buckets = {}
    tba = []
    ongoing = []
    for r in drop_title_cancelled(results, tz=_tz()):   # before copies are compared, or a stale one shows as on
        raw_events = drop_overlapping_shifted_ends([dict(ev) for ev in r.get("events", [])], tz=_tz())
        date_only_feed = _is_date_only_feed(raw_events)
        noon_feed = is_noon_placeholder_feed(raw_events)
        for e in raw_events:
            if is_placeholder_or_closed_event(e.get("name")) or is_closed_show(e.get("venue")) or is_standing_exhibit(e):
                continue
            put_at_named_club(e)   # here too, for listings saved before this was known
            if stale_address((e.get("venue") or "").strip().lower(), e.get("address")):
                for k in ("address", "lat", "lng"):   # the venue has moved: its own pin says where
                    e.pop(k, None)
            if not e.get("address") and not e.get("lat") and (town := ticket_town(e.get("url"))):
                e["address"] = town   # "The Paramount" in Huntington is not the Brooklyn Paramount
            if is_early_nye_promo(e.get("name"), e.get("date")):
                continue
            if "fever" in (r.get("venue") or "").lower() and (_FEVER_ATTRACTION_RE.search(e.get("name") or "") or ("T05:00:00" in (e.get("date") or "") and "candlelight" not in (e.get("name") or "").lower())):
                continue
            if is_service_ad(e.get("name"), f"{e.get('venue') or ''} {r.get('venue') or ''}", e.get("description")):
                continue
            if str(r.get("venue") or "").lower().startswith("allevents") and any(
                    _ALLEVENTS_ELSEWHERE_RE.search(str(e.get(k) or "")) for k in ("venue", "address")):
                continue
            if _AIRPORT_VENUE_RE.search(str(e.get("venue") or "")):
                continue  # travel packages that "depart" from JFK, whatever the feed
            n_low = (e.get("name") or "").lower()
            if is_wrong_listing(e) or online_only(e):
                continue
            if re.search(r"\bmerch(?:andise)?\s+(?:bundle|pre-?order)\b", n_low):
                continue
            if is_ticket_add_on(e.get("name")) or is_commercial_trip(e.get("name"), r.get("venue")):
                continue
            if _upstate_ny_address(e):
                continue
            entry = _normalize_sold_out_price({"venue_url": r.get("url", ""), **e, "_source_venue": r.get("venue", "")})
            if (entry.get("category") or "") in ("dance", "community") and re.search(
                    r"\b(?:nutcracker|new york city ballet|american ballet theatre|swan lake|once upon a ballet)\b", n_low):
                entry["category"] = "theater"
            entry["url"] = live_link(sanitize_event_url(fix_doubled_url(entry.get("url")), fallback=r.get("url") or None))
            if entry.get("ticket_url"):  # the same repairs, or the raw copy replaces the link later
                entry["ticket_url"] = live_link(sanitize_event_url(entry["ticket_url"]))
            if (entry.get("price") or "").strip().lower() in ("free", "free!") and _free_kind(entry) is None:
                entry["price"] = ""   # its own words ask for money, so don't print "Free" either
            entry["_hosts"] = hosts.hosts_of(entry, r)
            entry["venue"] = e.get("venue") or r.get("venue", "")
            if (entry.get("venue") or "").strip().lower() == "flatiron nomad partnership":
                split = _venue_from_title_or_at(entry.get("name"))
                if split:
                    entry["venue"], entry["name"] = split
            if (entry.get("venue") or "").strip().lower() == "dance/nyc community calendar":
                entry["venue"] = ""
            if e.get("venue_unknown") or not (entry.get("venue") or "").strip() \
                    or (str(r.get("venue") or "").lower().startswith("allevents") and _CITY_ONLY_VENUE_RE.match(e.get("venue") or "")):
                # The source hid the venue (Meetup does for non-members), so "venue" is only the
                # group name. Dedup may adopt the real venue from another listing.
                entry["_venue_unknown"] = True
            existing_cat = e.get("category")
            deal_src = f'{r.get("url") or ""} {e.get("url") or ""}'
            if existing_cat == "deals" and not is_deal_event(e.get("name"), deal_src):
                existing_cat = None  # the feed filed a karaoke night under its drink specials
            if existing_cat in ("theater", "art") and is_dog_show(e.get("name")):
                existing_cat = None
            if existing_cat == "theater" and theater_only_by_lookalike(e.get("name")):
                existing_cat = None  # stored when "Broadway Dance Center" or "Fort Hamilton" read as a show
            if existing_cat == "film" and film_only_by_health_screening(e.get("name"), e.get("description")):
                existing_cat = None  # health/injury screenings (balance, fall-risk, cancer) aren't movies
            if existing_cat == "theater" and _is_keyword_feed(r) and _title_says_otherwise(e.get("name"), entry["venue"]):
                existing_cat = None  # the drag-show search also returns Dungeons & Dragons nights
            if is_pro_game(e.get("name")):
                entry["category"] = "sports"
            elif is_utility_event(e.get("name")) or "cozymeal" in (r.get("venue") or "").lower():
                entry["category"] = "services"
            elif is_kid_family_event(e.get("name"), entry["venue"]):
                entry["category"] = "family"
            elif is_deal_event(e.get("name"), deal_src):
                entry["category"] = "deals"
            elif ("feverup.com" in (e.get("url") or "").lower() or str(r.get("venue") or "").startswith("Fever NYC")) \
                    and fever_category(e.get("name")):
                entry["category"] = fever_category(e.get("name"))
            elif existing_cat == "theater":
                entry["category"] = "theater"
            else:
                entry["category"] = keep_music_venue_category(
                    guess_category(e.get("name"), existing_cat or r.get("default_category") or "community",
                                   venue=entry["venue"], source_url=deal_src),
                    existing_cat, e.get("description"))
            # At render time, so listings cached before this category existed fill the Markets page
            if is_daily_attraction(e.get("name")):
                entry["category"] = "experiences"
            elif is_santa_visit(e.get("name")):
                entry["category"] = "family"
            elif is_paid_class(e.get("name")) or is_music_course(e.get("name"), entry["category"]):
                entry["category"] = "services"
            elif (entry["category"] in _MARKET_OVERRIDABLE and is_market_or_festival(e.get("name"), r.get("venue"))) \
                    or re.fullmatch(r"(?i)(?:holiday|christmas|winter)\s+(?:market|bazaar)", (e.get("name") or "").strip()):
                entry["category"] = "markets"
            elif _BOAT_CRUISE_RE.search(f"{e.get('name') or ''} {entry['venue']} {r.get('venue') or ''}"):
                entry["category"] = "cruises"
            elif is_dropin_dance_class(e.get("name"), entry["category"], r.get("venue") or ""):
                entry["category"] = "dance class"
            if is_mario_game(entry.get("name")):   # last: a kids' or paint night with Mario Kart is still a game night
                entry["category"] = "gaming"
            elif is_mario_film(entry.get("name")):   # the 1993 movie, listed by a comedy club
                entry["category"] = "film"
            raw = e.get("date")
            key = None
            if raw:
                try:
                    dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(_tz())
                    key = dt.date()
                    entry["_time"] = dt
                    if e.get("time_unknown"):
                        entry["_time_unknown"] = True  # the scraper's time is a placeholder
                    if dt.hour == 0 and dt.minute == 0 and (date_only_feed or entry["category"] not in _REAL_MIDNIGHT_CATEGORIES):
                        entry["_time_unknown"] = True
                    if noon_feed and _is_noon_at(e):
                        entry["_time_unknown"] = True  # a bare noon from a feed with no real times
                except (TypeError, ValueError):
                    pass
            if e.get("_exhibition") or is_gallery_run(e.get("name"), r.get("venue")):
                ongoing.append(entry)
            elif key is None:
                tba.append(entry)
            else:
                span_end = _detect_event_date_span(entry, key)
                if key < today and not span_end and _still_live_past_midnight(entry, now_local):
                    buckets.setdefault(key, []).append(entry)
                    continue
                # A group trip (Grand Canyon week, a ski weekend) shows on the day it leaves, not every day away.
                if e.get("_time_guess") or _TRIP_RE.search(e.get("name") or ""):
                    span_end = None
                if key < today and not (span_end and span_end >= today):
                    ongoing.append(entry)
                elif span_end:   # one that started before today stays listed on the days it has left
                    run_end = _run_end(entry)
                    span_days = (span_end - key).days + 1
                    for i in range(span_days):
                        cur_day = key + timedelta(days=i)
                        if cur_day < today:
                            continue
                        day_entry = dict(entry)
                        day_time = entry["_time"] + timedelta(days=i)
                        if cur_day == span_end and i == 1 and run_end and run_end.date() == cur_day \
                                and (run_end.hour or run_end.minute) and run_end < day_time:
                            # Friday 10 PM to Saturday 6 PM: Saturday has no 10 PM start, it's on until 6
                            day_time = datetime.combine(cur_day, datetime.min.time(), tzinfo=_tz())
                            day_entry["_time_unknown"] = day_entry["all_day"] = True
                        day_entry["_time"] = day_time
                        day_entry["date"] = day_time.astimezone(timezone.utc).isoformat()
                        day_entry["_multiday_span"] = (key, span_end)
                        buckets.setdefault(cur_day, []).append(day_entry)
                else:
                    buckets.setdefault(key, []).append(entry)
    _drop_misdated_aggregator_listings(buckets)
    _drop_filled_gaps(buckets)
    word_freq = title_word_freq([e for evs in buckets.values() for e in evs])
    for date_key, events in list(buckets.items()):
        events.sort(key=event_sort_key)
        # Showtime listings (one film, one cinema, one day) never merge: a guide's post about a
        # special screening must not vanish into a regular run that only /film/ shows.
        showings = [e for e in events if e.get("film_only")]
        events = [e for e in events if not e.get("film_only")]
        # Merging can give a listing a real time, so the day's final order is set afterwards.
        before = place_guard.places_before(events, resolve_event_geo)
        merged = _merge_duplicates(events, word_freq)
        for name, venue in place_guard.keep_own_places(merged, before, resolve_event_geo, _MEMO_KEYS):
            print(f"  place kept: {name} stays at {venue}", file=sys.stderr)
        buckets[date_key] = sorted(merged + showings, key=_day_order)
    _drop_allevents_off_nights(buckets)
    _collapse_promoter_repeats(buckets)
    _mark_regular_cinema_runs(buckets)
    for e in [e for evs in buckets.values() for e in evs] + tba:
        _apply_club_minimum(e)
    if not include_film_only:
        for day in list(buckets):
            buckets[day] = [e for e in buckets[day] if not e.get("film_only")]
            if not buckets[day]:
                del buckets[day]
        tba = [e for e in tba if not e.get("film_only")]
    # Closing soonest first, so a show about to end is near the top
    # A gallery show a feed lists daily is one "On view now" entry
    seen_on_view = set()
    deduped = []
    for e in ongoing:
        k = ((e.get("name") or "").strip().lower(), (e.get("venue") or "").strip().lower())
        if k in seen_on_view:
            continue
        seen_on_view.add(k)
        deduped.append(e)
    ongoing = _link_runs_to_showtimes(deduped, buckets)
    ongoing.sort(key=lambda e: (e.get("ends") or "9999", e.get("venue") or "", e.get("name") or ""))
    return sorted(buckets.items()), tba, ongoing


def _run_key(text):
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    words = [w for w in words if not re.fullmatch(r"20\d\d", w)]
    while words[-2:] == ["new", "york"]:
        words = words[:-2]
    return " ".join(words)


_SEASONAL_DISPLAY_RE = re.compile(r"(?i)\b(?:holidays?|christmas|gingerbread|train show|hanukkah|menorah|winter)\b")


def _without_exhibitions(ongoing):
    """The home page's "On view now" without art shows, which /exhibitions/ lists with a map and filters.
    Shows run in theaters, markets, rinks, film series and seasonal displays stay, wherever they are listed."""
    shows = {_run_key(e.get("name")) for e in ongoing if e.get("_source_venue") == "Museum Exhibitions"}
    kept = []
    for e in ongoing:
        name, source = e.get("name") or "", e.get("_source_venue") or ""
        if source.startswith("Seasonal display") or (_SEASONAL_DISPLAY_RE.search(name) and source != "Museum Exhibitions"):
            kept.append(e)
        elif not (source == "Museum Exhibitions" or e.get("category") == "art" or _run_key(name) in shows
                  or is_gallery_run(name, source) or re.search(r"(?i)\bexhibit(?:ion)?s?\b", name)):
            kept.append(e)
    return kept


def _link_runs_to_showtimes(ongoing, buckets):
    """A run ("On view now": dates but no showtimes) that another source lists performance by performance is
    shown by its performances, in the day lists like everything else; the run listing goes. Performances that
    only had a box-office fallback link (scrapers._use_box_office) take the run's link to the show's own page."""
    by_name = {}
    for evs in buckets.values():
        for e in evs:
            by_name.setdefault(_run_key(e.get("name")), []).append(e)
    kept = []
    for run in ongoing:
        venue = _run_key(re.split(r"[(,]", run.get("venue") or "")[0])
        shows = [e for e in by_name.get(_run_key(run.get("name")), []) if venue and venue in _run_key(e.get("venue"))]
        if not shows:
            kept.append(run)
            continue
        for e in shows:
            if e.get("_box_office") and run.get("url"):
                e["url"] = run["url"]
    return kept


def get_seasonal_theme(dt):
    """(theme_key, icon, label) for the holiday on dt's date, or (None, None, None).
    The holiday list, dates and palettes live in holiday_themes.py."""
    h = holiday_on(dt.date() if isinstance(dt, datetime) else dt)
    return (h["key"], h["emoji"], h["label"]) if h else (None, None, None)


def is_featured_pick(e, hl, runs):
    """True for a pick that opens its hour on the home page. A show that plays night after night gets the gold row
    like any pick but stays at its own time, unless its highlights.json entry says "feature_run": true."""
    return bool(hl) and (bool(hl.get("feature_run")) or run_key(e) not in runs
                         or (e.get("category") or "").lower() not in SHOW_RUN_CATEGORIES)


def _load_highlights(filename=None):
    """Editor's picks from highlights.json (written by scripts/curate_highlights.py or by hand), or from
    the active city's own file (SF: sf_highlights.json) when a city page is rendering.
    Each entry: {"match": {"name_contains", "venue_contains"}, "badge", "note", "start_date", "expires"}."""
    if filename is None:
        cfg = _active_city()
        filename = cfg.highlights_file if cfg is not None else "highlights.json"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    today = datetime.now(_tz()).date().isoformat()
    return [h for h in data if isinstance(h, dict) and not (h.get("expires") and h["expires"] < today)] if isinstance(data, list) else []


def _get_event_highlight(e, highlights):
    if not highlights:
        return None
    name = (e.get("name") or "").lower()
    venue = f"{e.get('venue') or ''} {e.get('_source_venue') or ''}".lower()
    t = e.get("_time")
    date_str = t.date().isoformat() if t else (e.get("date") or "")[:10]
    for h in highlights:
        m = h.get("match") or {}
        nc = (m.get("name_contains") or "").lower()
        vc = (m.get("venue_contains") or "").lower()
        if not nc and not vc:
            continue
        if (nc and nc not in name) or (vc and vc not in venue):
            continue
        if h.get("start_date") and date_str and h["start_date"] > date_str:
            continue
        if h.get("expires") and date_str and h["expires"] < date_str:
            continue
        return h
    return None


def event_genre(e):
    """Music subgenre id for music/club/dance events (memoized on the event), else None."""
    cat = e.get("category") or "other"
    if cat not in MUSIC_CATEGORIES:
        return None
    if "_genre" not in e:
        g = e.get("genre")
        if g == "folk_trad" and re.search(r"\b(?:blues|jazz)\b", e.get("name") or "", re.I) and not re.search(r"\b(?:folk|country|bluegrass)", e.get("name") or "", re.I):
            g = "jazz_blues"  # listings sites file blues bands under folk: "T Blues Band" at Terra Blues
        if g not in MUSIC_GENRES:
            g = infer_music_genre(e.get("name"), e.get("venue"), description=e.get("description"),
                                  native_genre=g if isinstance(g, str) else None, category=cat)
        elif g == "rock_indie":
            # Feeds file whole rosters under Rock/Pop (Ticketmaster's "Lisa Fischer featuring Orrin
            # Evans Trio" at Birdland, Dice's "Gotham Jazz"): the title or a jazz/classical club wins.
            g = title_or_venue_genre(e.get("name"), e.get("venue")) or g
        e["_genre"] = genre_hubs.tidy(e, g)
    return e["_genre"]


DEFERRED_CHUNK_DAYS = 7
# One inline day: tomorrow inline doubled the page (Black Friday alone was 1,133 hidden cards,
# 1.5 MB). Tomorrow is prefetched on idle, and a page loaded after midnight fetches its new
# "today" from deferred_days_1.html (see ensureDeferredDaysHydrated).
INLINE_DAYS = 1
DEFERRED_SINGLE_DAYS = 6


# Cloudflare worker that receives Add Event submissions (cloudflare-worker/). It starts the
# community-event workflow, which opens a review pull request; merging it publishes the event.
# EVENT_SUBMISSION_ENDPOINT overrides it (an empty value turns the form off). NYC only: the SF and
# Chicago pages have no submission backend.
DEFAULT_SUBMISSION_ENDPOINT = "https://nyc-events-submissions.boston-events-submissions.workers.dev"


def submission_endpoint(cfg=None):
    if cfg is not None:
        return ""
    return (os.environ.get("EVENT_SUBMISSION_ENDPOINT", DEFAULT_SUBMISSION_ENDPOINT) or "").strip().rstrip("/")


def render_page(results, split_deferred=False, context_out=None, city_config=None):
    """Render the full page. If context_out is a dict, it receives the deduplicated `dated`
    events plus totals, so the exporter can build SEO pages and feeds without re-merging. With split_deferred=True, days beyond the first week are left
    out of the HTML and returned separately as (page_html, [(filename, html), ...]), one file per
    week of days; the page fetches
    them from deferred_days.html after first paint, keeping index.html small."""
    token = _CITY.set(city_config)
    try:
        return _render_page_impl(results, split_deferred=split_deferred, context_out=context_out, city_config=city_config)
    finally:
        _CITY.reset(token)


def _render_page_impl(results, split_deferred=False, context_out=None, city_config=None):
    cfg = city_config
    clean = clean_layout.mode(cfg)   # the one-line rows; "" is the page from before (CLEAN_LAYOUT=off)
    tz = cfg.tz if cfg else EASTERN
    site_tz = cfg.tz_name if cfg else "America/New_York"
    city_labels = cfg.city_labels if cfg else CITY_LABELS
    city_colors = cfg.city_colors if cfg else CITY_COLORS
    default_cities = cfg.default_cities if cfg else DEFAULT_CITIES
    default_view_cities = cfg.default_view_cities if cfg else DEFAULT_VIEW_CITIES
    inline_cities = default_view_cities if cfg else INLINE_CITIES
    subareas_by_city = cfg.subarea_defs if cfg else SUBAREAS_BY_CITY
    city_day_order_cfg = list(city_labels.keys()) if cfg else ["manhattan", "brooklyn", "queens", "bronx", "staten_island", "citywide", "other"]
    asset_prefix = cfg.asset_prefix if cfg else ""
    map_lat, map_lng = cfg.map_center if cfg else (40.7300, -73.9900)
    map_zoom = cfg.map_zoom if cfg else 12
    storage_prefix = cfg.storage_prefix if cfg else ""

    if isinstance(results, dict):
        venue_list = results.get("venues", [])
    else:
        venue_list = results or []
    dated_all, tba, ongoing = group_by_date(venue_list, include_film_only=True)
    # Regular movie showtimes are for /film/ only; the main calendar, feeds and other guides skip them.
    dated = [(d, kept) for d, evs in dated_all if (kept := [e for e in evs if not e.get("film_only")])]
    tba = [e for e in tba if not e.get("film_only")]
    try:  # tags each event that is on a venue page with e["_venue_slug"], before any card is drawn
        import venue_pages
        venue_index = venue_pages.venue_index(dated_all)
    except Exception as exc:  # noqa: BLE001 - venue links are extra; never block the page
        print(f"Warning: venue index failed: {exc}")
        venue_index = None
    if not cfg and venue_index is not None:
        hosts.group_index(dated_all, venue_index)   # tags events with the groups people can follow
    recurring_keys = compute_recurring(dated)
    show_runs = compute_runs(dated)
    try:
        import event_rank
        event_rank.tag(dated)   # which picks go in the strip on top (picks_strip.py)
        _picks = _load_highlights()
        if clean and _picks:
            picks_strip.mark(dated, lambda e: _get_event_highlight(e, _picks))
    except Exception as ex:  # noqa: BLE001 - only the order of the strip; never stop the page
        print(f"Warning: ranking the picks failed: {ex}")
    total = sum(len(v) for _, v in dated) + len(tba)
    seasonal_key, seasonal_icon, seasonal_label = get_seasonal_theme(datetime.now(tz))
    default_theme = seasonal_key or "classic"
    seasonal_btn_html = (
        f'<button type="button" class="theme-pill-btn theme-pill-holiday{" active" if seasonal_key else ""}" id="theme-pill-holiday" data-theme="{seasonal_key or ""}" role="radio" '
        f'aria-checked="{"true" if seasonal_key else "false"}" title="{escape(seasonal_label or "")} theme"{"" if seasonal_key else " hidden"}><span class="holiday-pill-emoji">{seasonal_icon or ""}</span><span class="holiday-pill-label">{escape(seasonal_label or "")}</span></button>'
    )
    import seo  # local import: seo lazily imports template helpers
    site_url = seo.get_site_url()
    if cfg:
        sub_url = f"{site_url.rstrip('/')}/{cfg.slug}/"
        desc_text = cfg.description_template.format(total=total) if cfg.description_template else f"Live calendar of {total:,} upcoming {cfg.short_name} events."
        seo_head = (
            f'<title>{escape(cfg.title)}: Live Calendar of Things to Do</title>\n'
            f'<meta name="description" content="{escape(desc_text)}">\n'
            f'<link rel="canonical" href="{escape(sub_url)}">\n'
            f'<link rel="icon" href="/favicon.svg" type="image/svg+xml">\n'
            f'<link rel="icon" href="/favicon.ico" sizes="any">\n'
            f'<link rel="apple-touch-icon" href="/apple-touch-icon.png">\n'
            f'<meta property="og:title" content="{escape(cfg.title)}">\n'
            f'<meta property="og:description" content="{escape(desc_text)}">\n'
            f'<meta property="og:type" content="website">\n'
            f'<meta property="og:url" content="{escape(sub_url)}">'
        )
        if cfg.share_image:
            share_img = escape(f"{site_url.rstrip('/')}/{cfg.share_image}?v={seo._OG_IMAGE_VERSION}")
            seo_head += (
                f'\n<meta property="og:site_name" content="{escape(cfg.title)}">\n'
                f'<meta property="og:image" content="{share_img}">\n'
                f'<meta property="og:image:secure_url" content="{share_img}">\n'
                f'<meta property="og:image:type" content="image/jpeg">\n'
                f'<meta property="og:image:width" content="1200">\n'
                f'<meta property="og:image:height" content="630">\n'
                f'<meta property="og:image:alt" content="{escape(cfg.title)}: live event calendar">\n'
                f'<meta name="twitter:card" content="summary_large_image">\n'
                f'<meta name="twitter:title" content="{escape(cfg.title)}">\n'
                f'<meta name="twitter:description" content="{escape(desc_text)}">\n'
                f'<meta name="twitter:image" content="{share_img}">'
            )
        json_ld = ""
        seo_directory_html = ""
        if cfg.key == "sf":
            import sf_hubs
            seo_directory_html = sf_hubs.build_sf_hub_directory_html()
    else:
        seo_head = seo.build_seo_meta_tags(description=seo.default_description(total), site_url=site_url)
        json_ld = seo.build_json_ld(dated, total, site_url=site_url)
        seo_directory_html = seo.build_seo_directory_html()
    newsletter_html = "" if cfg else newsletter_signup_html()   # the weekly email is NYC's
    site_name = cfg.title if cfg else "NYC Fun Events"
    submission_endpoint_js = json.dumps(submission_endpoint(cfg))
    site_place = cfg.short_name if cfg else "NYC"
    maps_suffix = f"{cfg.short_name}, {cfg.state_code}" if cfg else "New York NY"
    venue_fallback = f"{cfg.short_name}, {cfg.state_code}" if cfg else "New York, NY"
    if cfg:
        _opts = [(k, v) for k, v in cfg.city_labels.items() if k not in ("citywide",)]
        form_city_options = "".join(
            f'<option value="{k}"{" selected" if i == 0 else ""}>{escape(v if k != "other" else cfg.elsewhere_label)}</option>'
            for i, (k, v) in enumerate(_opts))
    else:
        form_city_options = _NYC_FORM_CITY_OPTIONS
    if isinstance(context_out, dict):
        context_out.update({"dated": dated, "dated_all": dated_all, "total": total, "n_sources": len(venue_list), "site_url": site_url,
                            "venue_index": venue_index})
    failed = [r for r in venue_list if r.get("error")]
    all_venue_names = sorted(list({r["venue"] for r in venue_list if r.get("venue")}))

    _banner_rel = cfg.banner_image if (cfg and cfg.banner_image) else "banner.jpg"
    banner_src = asset_prefix + art_url(_banner_rel)
    light_theme_css = LIGHT_THEME_CSS.replace("url('banner.jpg')", f"url('{banner_src}')")

    weather = (results.get("weather") if isinstance(results, dict) else None) if cfg else fetch_nyc_weather()
    weather_city_label = cfg.weather_label if cfg else "NYC (Central Park)"
    weather_pill_html = ""
    if weather:
        weather_pill_html = f'<span class="pill-weather" title="{weather.get("label", "")} in {escape(weather_city_label)}">{weather.get("icon", "🌤️")} {weather.get("temp", "--")}°F <span class="weather-label">{weather.get("label", "")}</span></span>'

    highlights = _load_highlights() if (not cfg or cfg.include_highlights) else []
    newsletter_url = f"{site_url}/{NEWSLETTER_SLUG}/"

    def is_recurring(e):
        return recurring_key(e) in recurring_keys

    def avail_of(e):
        """sold_out_state, worked out once per event."""
        if "_avail" not in e:
            e["_avail"] = sold_out_state(e, is_recurring(e))
        return e["_avail"]

    # Cards whose event has its own page (/e/<slug>/): the panel fetches its picture and full text from there.
    page_slugs, nights = {}, None
    if not cfg and split_deferred:
        import event_pages
        import night_plan
        pages = event_pages.event_page_index(dated)
        links = event_pages.link_counts(pages)
        page_slugs = {event_pages.series_key(pg["events"][0]): (slug, bool(pg["events"][0].get("image") or pg["events"][0].get("page_image")))
                      for slug, pg in pages.items()}
        try:
            nights = night_plan.tag(dated, pages)   # "Make a night of it": marks the events that have something after them
        except Exception as exc:  # noqa: BLE001 - the button is extra; never block the page
            print(f"Warning: failed to plan the nights: {exc}")
    if isinstance(context_out, dict):
        context_out["nights"] = nights

    rendered_cards = []  # words of every card in page order, for the search index

    def render_event(e):
        raw_title = e.get("name") or "Untitled"
        title = escape(raw_title)
        link = (
            f'<a href="{escape(e["url"])}" target="_blank" rel="noopener">{title}</a>'
            if e.get("url") else title
        )
        free_kind = _free_kind(e)
        is_free = free_kind in ("free", "no_cover", "catch")
        eff_price = _effective_price(e)
        price_raw = escape(eff_price) if eff_price else ""
        if free_kind == "free":
            price_tag = f'<span class="price free">{price_raw or "Free"}</span>'
        elif free_kind == "no_cover":
            price_tag = f'<span class="price free" title="{_NO_COVER_TIP}">{price_raw or "No cover"}</span>'
        elif free_kind == "catch":
            price_tag = f'<span class="price free-catch" title="{_FREE_CATCH_TIP}">{price_raw or "Free*"}</span>'
        elif price_raw:
            price_tag = f'<span class="price">{price_raw}</span>'
        else:
            price_tag = ""   # no known price: say nothing
        avail = avail_of(e)
        price_tag += sold_out_badge(avail)

        cat = e.get("category") or "other"
        bucket = category_bucket(cat)
        genre = event_genre(e)
        genre_attr = f' data-genre="{genre}"' if genre else ""
        if genre:
            ginfo = MUSIC_GENRES[genre]
            gcolor = ginfo["color"]
            cat_tag = f'<button type="button" class="cat-pill genre-pill pc-g-{genre}" data-genre="{genre}">{escape(ginfo["label"])}</button>'
        else:
            color, icon = CATEGORY_STYLES.get(cat, CATEGORY_STYLES["other"])
            cat_tag = f'<span class="cat-pill pc-c-{_pill_slug(cat if cat in CATEGORY_STYLES else "other")}"><span class="chip-icon">{icon} </span>{escape(cat)}</span>'
        venue = e.get("venue") or ""
        source = e.get("_source_venue") or ""
        geo = _resolve_geo(e)
        geo_attrs = ""
        geo_btn = ""
        if geo:
            geo_attrs = f' data-lat="{geo["lat"]}" data-lng="{geo["lng"]}" data-venue-name="{escape(geo["venue"])}" data-neighborhood="{escape(geo["neighborhood"])}"'
            geo_btn = ' <button type="button" class="venue-map-jump" aria-label="Show on map">📍</button>'

        city = _event_city(venue, source, geo=geo, event=e)
        sub_name, sub_slug = resolve_subarea(city, e, geo=geo)
        # On phones the second line always names a place, so an event without a known area says its borough there.
        subarea_tag = (f' <span class="subarea-tag"><i>· </i>{escape(sub_name)}</span>' if sub_name and not sub_name.startswith("Other ")
                       else f' <span class="subarea-tag only-phone"><i>· </i>{escape(city_labels.get(city) or "Area not listed")}</span>')
        recurring = is_recurring(e)
        recur_flag = "weekly" if recurring else "once"
        is_hourly = len(e.get("_tour_times") or []) > 1
        recur_badge = '<span class="recur">↻ hourly</span>' if is_hourly else ""
        also_listed_html = ""
        # Other listings of the same event aren't linked (one link per card), except one merged
        # under a different title: maybe a different event (or a tour name vs the band), so its
        # title is shown and it's never hidden.
        other_titles, seen_alt_urls = [], {_clean_event_url(e.get("url")) or e.get("url")}
        for a in e.get("_alt_sources") or []:
            a_url = a.get("url")
            a_key = _clean_event_url(a_url) or a_url
            if not a_url or a_key in seen_alt_urls:
                continue
            if "allevents." in a_url.lower() or str(a.get("venue") or "").lower().startswith("allevents") or _is_resale_link(a):
                continue
            if _titles_unrelated(raw_title, a.get("name")):
                seen_alt_urls.add(a_key)
                other_titles.append(f'<a href="{escape(a_url)}" target="_blank" rel="noopener">{escape(a["name"])}</a>'
                                    f' <span class="also-src">({escape(a.get("venue") or "source")})</span>')
        if other_titles:
            also_listed_html = f'<span class="also-listed">Also listed: {" · ".join(other_titles)}</span>'

        presenter = e.get("_presenter") or ""
        if presenter and _is_aggregator_source(presenter):
            presenter = ""
        if not presenter and source and venue and not _is_aggregator_source(source, e.get("venue_url")):
            s_clean = source.strip().lower()
            v_clean = venue.strip().lower()
            if s_clean not in v_clean and v_clean not in s_clean:
                presenter = source

        community_badge = ' <span class="badge-community" title="Community submitted event">Community</span>' if e.get("_is_community") else ""

        if venue and e.get("_venue_slug"):
            venue_html = (f'<a class="venue-link" href="venues/{e["_venue_slug"]}/" title="Upcoming events at {escape(venue)}">'
                          f'{escape(venue)}</a>')
        elif venue:
            maps_url = _maps_link(venue, city)
            venue_html = f'<a class="venue-link" href="{escape(maps_url)}" target="_blank" rel="noopener">{escape(venue)}</a>'
        else:
            venue_html = ""

        cal_html = '<button type="button" class="cal-btn" aria-label="Add to calendar" title="Add to calendar" aria-haspopup="menu" aria-expanded="false">📅</button>' if e.get("date") else ""

        raw_desc = (e.get("description") or "").replace("***", "").replace("**", "").replace("__", "").replace("`", "").strip()
        if "[" in raw_desc:
            raw_desc = re.sub(r'\[/?[a-zA-Z0-9_-]+[^\]]*\]?', ' ', raw_desc)
            raw_desc = re.sub(r'\[(?:>>\s*)?(?:please\s+)?(?:register|rsvp|ticket)[^\]]*\]\([^)]+\)', '', raw_desc, flags=re.I)
            raw_desc = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', raw_desc)
        if "<" in raw_desc:
            raw_desc = re.sub(r'<[^>]+>', ' ', raw_desc)
        raw_desc = unescape(raw_desc)
        raw_desc = re.sub(r'\s+', ' ', raw_desc).strip()
        desc = raw_desc[:180]
        desc_html = f'<div class="desc">{escape(desc)}</div>' if desc else ""
        is_guestlist = _is_event_guestlist(e)
        guestlist_badge = '<span class="badge-guestlist" title="Free club guestlist or RSVP entry">Guestlist</span>' if is_guestlist else ""
        is_meetup = "meetup.com" in (e.get("url") or "").lower()
        meetup_badge = '<span class="badge-meetup" title="Meetup group event">Meetup</span>' if is_meetup else ""
        special = special_note(f'{e.get("name") or ""} {e.get("description") or ""}') if cat != "deals" else None
        if special:
            guestlist_badge += f'<span class="badge-special" title="Special: {escape(special)}">{escape(special)}</span>'
        free_flag = "true" if is_free else "false"
        # No epoch for an unknown time: it would read as "started at midnight" and hide the event.
        epoch_attr = f' data-epoch="{int(e["_time"].timestamp())}"' if e.get("_time") and not e.get("_time_unknown") else ''
        t_obj = e.get("_time")
        if epoch_attr:
            if e.get("_multiday_span"):
                epoch_attr += f' data-end-epoch="{multiday_day_end_epoch(e)}"'
            else:
                end_dt = known_end(e)
                if end_dt:
                    epoch_attr += f' data-end-epoch="{int(end_dt.timestamp())}"'
        raw_date = e.get("date") or ""
        is_date_only = len(raw_date) == 10 or ("T00:00:00" in raw_date and not (t_obj and (t_obj.hour != 0 or t_obj.minute != 0)))
        if t_obj and not is_date_only and not e.get("_time_unknown"):
            time_mins = t_obj.hour * 60 + t_obj.minute
            time_attr = f' data-time-mins="{time_mins}"'
        else:
            time_attr = ' data-time-mins="-1"'
        # "also on" carries its own " · " so hiding it on phones takes the dot with it
        # One link per card: other listings of the same event (guides, second sellers) aren't shown.
        # "Also listed" stays: a differently titled merge might be a separate event.
        extra_html = f" · {also_listed_html}" if also_listed_html else ""
        pres_attr = f' data-presenter="{escape(presenter)}"' if presenter else ''
        ev_id = _event_stable_id(e)
        hl = _get_event_highlight(e, highlights)
        hl_class = (" highlighted spotlight" if hl.get("spotlight") else " highlighted") if hl else ""
        hl_attr = ' data-highlight="true"' if hl else ""
        b_text = re.sub(r"(?i)editor's pick", "Our pick", hl.get("badge") or "Our pick") if hl else ""
        hl_badge = f'<span class="badge-highlight">{escape(b_text.replace("✨", "").strip())}</span>' if hl else ""
        hl_note = f'<div class="curator-note"><span class="note-label">Why we picked it:</span> {clean_layout.note_text(hl["note"])}</div>' if (hl and hl.get("note")) else ""
        body_desc = hl_note or desc_html

        # Flags are emitted only when true (the page tests `=== 'true'`), and nothing that the
        # page can derive (subarea name, HH:MM) is repeated per event: deferred days are ~17k <li>s.
        flag_attrs = (' data-soldout="true"' if avail else "") + hl_attr + (' data-free="true"' if free_flag == "true" else "") + (' data-lgbtq="true"' if is_lgbtq_event(e) else "")
        if e.get("_show_id"):
            flag_attrs += f' data-show="{e["_show_id"]}"'
        if page_slugs:
            slug, has_pic = page_slugs.get(event_pages.series_key(e), ("", False))
            flag_attrs += (f' data-e="{slug}"' if slug else "") + (' data-pic="1"' if has_pic else "")
            # The organizer's link isn't about this one event, so Share sends our page instead
            flag_attrs += ' data-sp="1"' if slug and not event_pages.own_link(e.get("url"), links) else ""
            flag_attrs += f' data-night="{e["_night"]}"' if slug and e.get("_night") else ""
        if e.get("_groups"):   # who's putting it on, to follow from the details panel
            flag_attrs += f' data-h="{escape(json.dumps(e["_groups"], ensure_ascii=False, separators=(",", ":")))}"'
        if clean and run_key(e) in show_runs:   # goes last at its start time in the by-hour view (clean_layout.py)
            flag_attrs += ' data-run="1"'
        if clean and is_featured_pick(e, hl, show_runs):
            flag_attrs += ' data-feature="1"'
        if clean:
            flag_attrs += picks_strip.attrs(e, is_featured_pick(e, hl, show_runs))
        li_class = ("event soldout" if avail else "event") + hl_class
        rendered_cards.append({
            "main": f'{raw_title} {venue} {source if not _is_aggregator_source(source) else ""} {presenter} {sub_name or ""} '
                    f'{city_labels.get(city, "")} {cat} {bucket} {MUSIC_GENRES[genre]["label"] if genre else ""} {ux_home.meetup_group_name(e)}',
            "more": desc,
            "names": [raw_title, venue, sub_name],
            "flags": [f for f, on in (("free", is_free), ("pick", hl), ("lgbtq", "data-lgbtq" in flag_attrs),
                                      # what the area and category filters look for (HOME_JS uxNarrow)
                                      (f"c-{city}", city), (f"s-{sub_slug}", sub_slug), ("b-" + "-".join(ux_home.words(bucket)), bucket),
                                      (f"g-{genre}", genre), (f"k-{cat}", bucket == "Arts & culture")) if on],
        })
        li_open = f'''<li class="{li_class}" data-cat="{escape(cat)}" data-bucket="{escape(bucket)}"{genre_attr} data-venue="{escape(source)}"{pres_attr} data-city="{escape(city)}" data-subarea="{escape(sub_slug)}" data-recur="{recur_flag}"{flag_attrs}{epoch_attr}{time_attr}{geo_attrs}>'''
        if clean:
            if genre:
                kind = MUSIC_GENRES[genre]["label"]
            else:
                kind = "Film" if cat == "film" else cat[:1].upper() + cat[1:]
            area = sub_name if sub_name and not sub_name.startswith("Other ") else (city_labels.get(city) or "")
            return _compact_li(clean_layout.row(
                li_open=li_open, when=format_when(e), more_dates=_more_dates_html(e), title_link=link,
                venue_html=venue_html.replace(f">{escape(venue)}</a>", f">{escape(clean_layout.short_venue(venue))}</a>"), area=area,
                price_full=price_tag if not avail else price_tag.replace(sold_out_badge(avail), ""), price_text=eff_price or "",
                free_kind=free_kind if is_free else None, avail_html=sold_out_badge(avail), kind=kind, kind_html=cat_tag,
                pick=b_text, badges=hl_badge + guestlist_badge + meetup_badge + recur_badge + community_badge,
                other_times=_other_times_html(e), also_listed=also_listed_html, body=body_desc, has_cal=bool(cal_html)))
        return _compact_li(f'''{li_open}
          <div class="when">{escape(format_when(e))}{_more_dates_html(e)}</div>
          <div class="what"><button type="button" class="star-btn" aria-label="Add to My Schedule">☆</button>{link}{hl_badge}{guestlist_badge}{meetup_badge}{recur_badge}
            <div class="venue-tag"><span class="vt1">{f"{price_tag} · " if price_tag else ""}{cat_tag}{f" · {venue_html}" if venue_html else ""}</span><span class="vt2">{geo_btn}{community_badge}{subarea_tag}{extra_html}{_other_times_html(e)}{cal_html}</span></div>
            {body_desc}
          </div>
        </li>''')

    bucket_name_order = [b for b, _ in CATEGORY_BUCKETS]
    city_day_order = city_day_order_cfg

    def _render_buckets(events):
        by_bucket = {b: [] for b in bucket_name_order}
        for e in events:
            by_bucket.setdefault(category_bucket(e.get("category")), []).append(e)
        bucket_blocks = []
        for bname in bucket_name_order:
            bucket_events = by_bucket.get(bname) or []
            if not bucket_events:
                continue
            cats = dict(CATEGORY_BUCKETS).get(bname, [])
            accent = CATEGORY_STYLES.get(cats[0], CATEGORY_STYLES["other"])[0] if cats else CATEGORY_STYLES["other"][0]
            # Sold-out and full listings go last (they're hidden while "Skip sold-out events" is on).
            # Under Stage, shows with the same start time go one-off, weekly, long run (mostly Broadway), then A-Z.
            bucket_events = sorted(bucket_events, key=lambda e: (
                bool(avail_of(e)),
                *((*_day_order(e)[:3], repeat_rank(e, show_runs, recurring_keys)) if bname == "Stage" else ())))
            if clean:
                bucket_events = clean_layout.picks_first(
                    bucket_events, lambda e: is_featured_pick(e, _get_event_highlight(e, highlights), show_runs),
                    lambda e: (bool(avail_of(e)), *_day_order(e)[:2], e["_time"].replace(minute=0, second=0, microsecond=0) if e.get("_time") else None))
            ux_home.mark_repeat_shows(bucket_events, "s")
            items = "\n".join(render_event(e) for e in bucket_events)
            bucket_blocks.append(f'''
            <div class="bucket" data-bucket="{escape(bname)}" style="--accent:{accent};">
              <div class="bucket-head" role="button" tabindex="0" aria-expanded="true">
                <span class="bucket-name">{escape(bname)}</span>
                <span class="count">{len(bucket_events)}</span>
                <span class="bucket-chev" aria-hidden="true">▾</span>
              </div>
              <ul>{items}</ul>
            </div>''')
        return "".join(bucket_blocks)

    today = datetime.now(tz).date()
    today_iso = today.isoformat()

    def _render_day_section(heading_html, events, date_attr="", rest_out=None):
        """One day. With rest_out (a list), boroughs outside the default view are appended there instead."""
        by_city = {c: [] for c in city_day_order}
        for e in events:
            geo = _resolve_geo(e)
            c = _event_city(e.get("venue"), e.get("_source_venue"), geo=geo, event=e)
            by_city.setdefault(c, []).append(e)
        city_blocks = []
        for cname in city_day_order:
            city_events = by_city.get(cname) or []
            if not city_events:
                continue
            later = rest_out is not None and cname not in inline_cities
            (rest_out if later else city_blocks).append(f'''
          <div class="city-section" data-city="{escape(cname)}">
            <h3 class="city-head"><span class="city-pill" role="button" tabindex="0" aria-expanded="true"><span class="city-dot"></span>{escape(city_labels[cname])}</span><span class="count">{len(city_events)}</span></h3>
            <div class="buckets">{_render_buckets(city_events)}</div>
          </div>''')
        is_today = (date_attr == today_iso)
        day_class = "day" if is_today else "day out-of-week"
        past_banner_html = '''
          <div class="past-events-banner" id="past-events-banner" style="display: none;">
            <div class="past-banner-info">
              <span class="past-banner-badge" id="past-banner-badge">Earlier today</span>
              <span class="past-banner-text" id="past-banner-text"></span>
            </div>
            <div class="past-banner-actions">
              <button type="button" class="past-banner-btn" id="btn-toggle-past">Show earlier today</button>
              <button type="button" class="past-banner-btn btn-tomorrow" id="btn-banner-tomorrow" style="display: none;">See tomorrow</button>
            </div>
          </div>''' if is_today else ""
        return f'''
        <section class="{day_class}" data-date="{date_attr}">
          <h2><span class="h2-date">{heading_html}</span><span class="count">{len(events)}</span></h2>
          {past_banner_html}
          <div class="near-me-stream" style="display: none;"></div>
          <div class="cities">{"".join(city_blocks)}</div>
        </section>'''

    initial_sections = []
    # Only the first day is in the page: the default view is "today", and a day is ~900 cards
    # (1.2-1.5 MB of markup), so three inline days made a 5 MB page of which two-thirds was
    # hidden. The next DEFERRED_SINGLE_DAYS days are one file each (tomorrow is prefetched on
    # idle; "this weekend" fetches two days, not a 10 MB week); later days load in weekly files.
    deferred_chunks = []  # [{"dates": [...], "html": [...]}]
    index_days, today_rest = [], []
    inline_days = INLINE_DAYS + (1 if dated and dated[0][0] < today else 0)
    for idx, (date_obj, events) in enumerate(dated):
        first_card = len(rendered_cards)
        rest_out = today_rest if (split_deferred and date_obj == today and idx < inline_days) else None
        sec_html = _render_day_section(escape(format_date_heading(date_obj)), events, date_obj.isoformat(), rest_out)
        index_days.append((date_obj.isoformat(), rendered_cards[first_card:]))
        if idx < inline_days:
            initial_sections.append(sec_html)
            continue
        if (not deferred_chunks or idx < inline_days + DEFERRED_SINGLE_DAYS + 1
                or len(deferred_chunks[-1]["dates"]) >= DEFERRED_CHUNK_DAYS):
            deferred_chunks.append({"dates": [], "html": []})
        deferred_chunks[-1]["dates"].append(date_obj.isoformat())
        deferred_chunks[-1]["html"].append(sec_html)
    if tba:
        if not deferred_chunks:
            deferred_chunks.append({"dates": [], "html": []})
        first_card = len(rendered_cards)
        deferred_chunks[-1]["dates"].append("tba")
        deferred_chunks[-1]["html"].append(_render_day_section("Date TBA", tba, "tba"))
        index_days.append(("tba", rendered_cards[first_card:]))

    all_event_dates = [d.isoformat() for d, _ in dated]

    deferred_html = "".join(h for c in deferred_chunks for h in c["html"])
    deferred_files = []
    if split_deferred:
        manifest = []
        if today_rest:
            # Today's boroughs outside the default view: half the page, and most visitors never open them.
            body = f'<section class="day" data-date="{today_iso}"><div class="cities">{"".join(today_rest)}</div></section>'
            deferred_files.append(("deferred_days_0.html", body))
            manifest.append({"src": f"deferred_days_0.html?v={hashlib.sha1(body.encode('utf-8')).hexdigest()[:10]}",
                             "dates": [today_iso], "rest": 1})
        for n, chunk in enumerate(deferred_chunks, 1):
            body = "".join(chunk["html"])
            name = f"deferred_days_{n}.html"
            deferred_files.append((name, body))
            manifest.append({"src": f"{name}?v={hashlib.sha1(body.encode('utf-8')).hexdigest()[:10]}", "dates": chunk["dates"]})
        index_text = ux_home.build_search_index(index_days)
        deferred_files.append((ux_home.INDEX_NAME, index_text))
        index_src = f"{ux_home.INDEX_NAME}?v={hashlib.sha1(index_text.encode('utf-8')).hexdigest()[:10]}"
        deferred_tag = f"<template id=\"deferred-days\" data-index='{index_src}' data-chunks='{escape(json.dumps(manifest), quote=True)}'></template>"
    else:
        deferred_tag = f'<template id="deferred-days">{deferred_html}</template>'

    useful_sidebar = ""
    active_deal_links = cfg.deal_links if cfg else DEAL_LINKS
    active_static_links = cfg.static_links if cfg else STATIC_LINKS
    if active_static_links or active_deal_links:
        deals_block = ""
        # LuckySeat also sells dueling-piano brunches; only the theater lotteries belong here.
        lucky_shows = [] if (cfg and not cfg.include_luckyseat) else [s for s in fetch_luckyseat_nyc() if not _LUCKYSEAT_NOT_LOTTERY_RE.search(s.get("name") or "")]
        if active_deal_links or lucky_shows:
            lucky_html = ""
            if lucky_shows:
                def _lucky_li(s):
                    price = s.get("price")
                    price_str = f" · ${price:.0f}" if isinstance(price, (int, float)) else ""
                    return (
                        f'<li><a href="{escape(s["url"])}" target="_blank" rel="noopener">'
                        f'<span class="deal-name">{escape(s["name"] or "Show")}</span>'
                        f'<span class="deal-meta">{escape(s["venue"] or "")}{escape(price_str)}</span>'
                        f'</a></li>'
                    )
                lucky_items = "".join(_lucky_li(s) for s in lucky_shows)
                lucky_html = f'''
          <div class="deals-sub">
            <div class="deals-sub-head"><a href="https://www.luckyseat.com/" target="_blank" rel="noopener">LuckySeat ticket lotteries (not free)</a></div>
            <ul class="deals-list">{lucky_items}</ul>
          </div>'''
            others = [(n, u) for n, u in active_deal_links if not (lucky_shows and "luckyseat" in u.lower())]
            other_deals_html = ""
            if others:
                other_items = "".join(
                    f'<li><a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a></li>'
                    for n, u in others
                )
                other_deals_html = f'''
          <div class="deals-sub">
            <div class="deals-sub-head">Discounts &amp; free passes</div>
            <ul class="deals-list">{other_items}</ul>
          </div>'''
            deals_block = f'''
        <div class="useful-inner">
          <h3>{"Deals &amp; free passes" if cfg else "Deals &amp; lotteries"}</h3>
          {lucky_html}
          {other_deals_html}
        </div>'''

        useful_block = ""
        top_guides_html = ""   # the city's own Featured Guides head the sidebar, as NYC's do
        if cfg and cfg.key == "sf":
            import sf_hubs
            top_guides_html = f'''
        <div class="useful-inner">
          {sf_hubs.build_sf_featured_guides_html()}
        </div>'''
        if active_static_links:
            if cfg:
                sf_guides_html = ""
                link_items = "".join(
                    f'<li><a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a></li>'
                    for n, u in active_static_links
                )
                useful_block = f'''
        <div class="useful-inner">
          {sf_guides_html}
          <h3{' style="margin-top:16px;"' if sf_guides_html else ''}>Useful {escape(cfg.short_name)} links</h3>
          <ul class="deals-list">{link_items}</ul>
        </div>'''
            else:
                by_cat = {}
                for cat, name, link in active_static_links:
                    by_cat.setdefault(cat, []).append((name, link))
                parts = []
                for cat, pairs in by_cat.items():
                    color, icon = CATEGORY_STYLES.get(cat, CATEGORY_STYLES["other"])
                    link_items = "".join(
                        f'<li><a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a></li>'
                        for n, u in pairs
                    )
                    parts.append(
                        f'<div class="useful-cat"><div class="useful-cat-head" style="color:{color}">{escape(cat)}</div><ul>{link_items}</ul></div>'
                    )
                useful_block = f'''
        <div class="useful-inner">
          <h3>Useful links</h3>
          <p class="hint">Venues without a scrapable calendar.</p>
          {"".join(parts)}
        </div>'''

        useful_sidebar = f'''
      <aside class="useful">{top_guides_html if cfg else _featured_guides_html()}{deals_block}{useful_block}
      </aside>'''

    ongoing_section = ""
    ongoing_hint = "Museum exhibitions and other long runs, closing soonest first."
    if cfg is None:  # San Francisco has no exhibitions page to send people to
        ongoing = _without_exhibitions(ongoing)
        ongoing_hint = ('Shows, markets, rinks and other long runs, closing soonest first. '
                        'For art, see <a href="exhibitions/">museum and gallery exhibitions</a>.')
    if ongoing:
        items = "\n".join(render_event(e) for e in ongoing)
        ongoing_section = f'''
      <section class="ongoing">
        <h2>On view now<span class="count">{len(ongoing)}</span></h2>
        <p class="hint">{ongoing_hint}</p>
        <ul>{items}</ul>
      </section>'''

    bucket_order = [b for b, _ in CATEGORY_BUCKETS]
    bucket_counts = {b: 0 for b in bucket_order}
    other_count = 0
    recurring_count = 0
    once_count = 0
    all_events_flat = [e for _, es in dated for e in es] + list(tba)
    for e in all_events_flat:
        bucket_counts[category_bucket(e.get("category"))] = bucket_counts.get(category_bucket(e.get("category")), 0) + 1
        if (e.get("category") or "other") == "other":
            other_count += 1
        if is_recurring(e):
            recurring_count += 1
        else:
            once_count += 1

    genre_counts = {g: 0 for g in MUSIC_GENRES}
    for e in all_events_flat:
        g = event_genre(e)
        if g:
            genre_counts[g] += 1
    genre_boxes = "\n".join(
        f'''<label class="chk chk-subgenre">
              <input type="checkbox" class="genre-chk" value="{gid}" checked>
              <span><span class="genre-swatch" style="background:{ginfo['color']}"></span>{escape(ginfo['label'])} <span class="count">{genre_counts[gid]}</span></span>
            </label>'''
        for gid, ginfo in MUSIC_GENRES.items()
    )
    subgenres_html = f'''
          <div class="subgenre-container" id="subgenre-container">
            <div class="subgenre-header">
              <span>Subgenres</span><span class="spacer"></span>
              <button type="button" id="genre-all" class="subgenre-btn" title="Select all subgenres">all</button>
              <button type="button" id="genre-none" class="subgenre-btn" title="Deselect all subgenres">none</button>
            </div>
            <div class="subgenre-grid">{genre_boxes}</div>
          </div>'''
    # Art / Books / Talks / Film under Arts & culture, like the genres under Music.
    arts_counts = {k: 0 for k, _ in ARTS_SUBCATEGORIES}
    for e in all_events_flat:
        c = e.get("category")
        if category_bucket(c) == "Arts & culture":
            k = "art" if c == "arts" else c
            if k in arts_counts:
                arts_counts[k] += 1
    arts_boxes = "\n".join(
        f'''<label class="chk chk-subgenre">
              <input type="checkbox" class="artsub-chk" value="{escape(k)}" checked>
              <span>{escape(re.sub(r"^[^\w(]+", "", lbl))} <span class="count">{arts_counts[k]}</span></span>
            </label>'''
        for k, lbl in ARTS_SUBCATEGORIES
    )
    artsub_html = f'''
          <div class="subgenre-container" id="artsub-container">
            <div class="subgenre-header">
              <span>Art, books, talks &amp; film</span>
            </div>
            <div class="subgenre-grid">{arts_boxes}</div>
          </div>'''
    sub_panels = {"Music & nightlife": subgenres_html, "Arts & culture": artsub_html}
    bucket_boxes = "\n".join(
        f'''<label class="chk">
            <input type="checkbox" class="cat-chk" value="{escape(b)}"{"" if b in DEFAULT_UNCHECKED_BUCKETS else " checked"}>
            <span>{escape(b)} <span class="count">{bucket_counts.get(b, 0)}</span></span>
          </label>''' + sub_panels.get(b, "")
        for b in bucket_order
    )

    recur_boxes = f'''
        <label class="chk">
          <input type="checkbox" class="recur-chk" value="once" checked>
          <span>One-time <span class="count">{once_count}</span></span>
        </label>
        <label class="chk">
          <input type="checkbox" class="recur-chk" value="weekly" checked>
          <span>Weekly recurring <span class="count">{recurring_count}</span></span>
        </label>'''

    venue_counts = {v: 0 for v in all_venue_names}
    for e in all_events_flat:
        src = e.get("_source_venue", "")
        if src in venue_counts:
            venue_counts[src] += 1
        pres = e.get("_presenter", "")
        if pres and pres in venue_counts and pres != src:
            venue_counts[pres] += 1

    venue_boxes = "\n".join(
        # A source with nothing coming up is there but not shown: a saved filter must still know it when it has events again
        f'''<label class="chk"{"" if venue_counts.get(v) else " hidden data-empty"}>
            <input type="checkbox" class="venue-chk" value="{escape(v)}" checked>
            <span>{escape(source_label(v))} <span class="count">{venue_counts.get(v, 0)}</span></span>
          </label>'''
        for v in sorted(all_venue_names, key=lambda name: source_label(name).lower())
    )

    city_order = city_day_order_cfg
    city_counts = {c: 0 for c in city_order}
    for e in all_events_flat:
        geo = _resolve_geo(e)
        c = _event_city(e.get("venue"), e.get("_source_venue"), geo=geo, event=e)
        city_counts[c] = city_counts.get(c, 0) + 1

    city_boxes = "\n".join(
        f'''<label class="chk">
            <input type="checkbox" class="city-chk" value="{escape(c)}"{" checked" if c in default_view_cities else ""}>
            <span><span class="city-swatch" style="background:{city_colors[c]}"></span>{escape(city_labels[c])} <span class="count">{city_counts.get(c, 0)}</span></span>
          </label>'''
        for c in city_order
    )

    if cfg:
        banner_top_tag = f'{escape(cfg.short_name.upper())} LIVE EVENTS &amp; SHOWS'
        banner_title_text = escape(cfg.title)
        banner_home_href = f"/{cfg.slug}/"
        area_heading = escape(cfg.region_heading)
        all_areas_label = f"All {escape(cfg.short_name)}"
        loc_chip_items = [f'<button type="button" class="loc-chip active" data-city="all">{all_areas_label}</button>']
        for c in city_order:
            if c == "citywide":
                continue
            loc_chip_items.append(
                f'<button type="button" class="loc-chip" data-city="{escape(c)}"><span class="city-dot" style="background:{city_colors[c]}"></span>{escape(city_labels[c])}</button>'
            )
        location_chips_html = "\n        ".join(loc_chip_items)
    else:
        banner_top_tag = 'NYC LIVE EVENTS &amp; SHOWS'
        banner_title_text = 'NYC Fun Events'
        banner_home_href = '/'
        area_heading = "Borough / Area"
        location_chips_html = '''<button type="button" class="loc-chip active" data-city="all">All Boroughs</button>
        <button type="button" class="loc-chip" data-city="manhattan"><span class="city-dot" style="background:#5d9bff"></span>Manhattan</button>
        <button type="button" class="loc-chip" data-city="brooklyn"><span class="city-dot" style="background:#e05a6b"></span>Brooklyn</button>
        <button type="button" class="loc-chip" data-city="queens"><span class="city-dot" style="background:#f29e4c"></span>Queens</button>
        <button type="button" class="loc-chip" data-city="bronx"><span class="city-dot" style="background:#4ade80"></span>The Bronx</button>
        <button type="button" class="loc-chip" data-city="staten_island"><span class="city-dot" style="background:#a78bfa"></span>Staten Island</button>
        <button type="button" class="loc-chip" data-city="other" title="New Jersey, Long Island, Westchester &amp; more"><span class="city-dot" style="background:#9aa3b2"></span>Outside NYC</button>'''

    page_html = f"""<!doctype html>
<html lang="en"{f' data-layout="{clean}"' if clean else ""}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0">
{seo_head}
{json_ld}
<script>
  // Seasonal themes switch on automatically unless the visitor picked one today.
  var HOLIDAY_CALENDAR = {json.dumps(holiday_calendar(datetime.now(tz).date() - timedelta(days=2), 400))};
  var HOLIDAY_KEYS = {json.dumps(HOLIDAY_KEYS)};
  var HOLIDAY_META = {json.dumps({h["key"]: {"label": h["label"], "emoji": h["emoji"]} for h in HOLIDAYS}, ensure_ascii=False)};
  var BASE_THEMES = ['classic', 'light', 'indie', 'anime'];
  function localISODate(dt) {{
    return dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') + '-' + String(dt.getDate()).padStart(2, '0');
  }}
  function getClientSeasonalTheme(dt) {{
    return HOLIDAY_CALENDAR[localISODate(dt)] || null;
  }}
  // Visitors who haven't picked a theme get their device's setting: light or dark.
  function systemTheme() {{
    try {{
      return (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'classic';
    }} catch (e) {{ return 'classic'; }}
  }}
  // Which theme to show: a ?theme= preview; else today's holiday, unless the visitor picked a
  // theme today; else the visitor's last regular theme; else their device's light/dark setting.
  function pickTheme() {{
    var preview = new URLSearchParams(location.search).get('theme');
    if (preview && (BASE_THEMES.indexOf(preview) !== -1 || HOLIDAY_KEYS.indexOf(preview) !== -1)) return preview;
    var now = new Date(), today = localISODate(now), holiday = getClientSeasonalTheme(now), stored = null, pickedOn = null;
    try {{
      stored = localStorage.getItem('nyc_events_theme');
      pickedOn = localStorage.getItem('nyc_events_theme_manual');
    }} catch (e) {{}}
    if (holiday) return (pickedOn === today && stored) ? stored : holiday;
    return (stored && BASE_THEMES.indexOf(stored) !== -1) ? stored : systemTheme();
  }}
  try {{
    document.documentElement.setAttribute('data-theme', pickTheme());
  }} catch (e) {{}}
  {"" if cfg else feed_note_js()}
</script>
<style>
  {_pill_css()}
  :root {{
    --bg: #0c0e14;
    --card: #151822;
    --card-hover: #1c202e;
    --fg: #eef1f8;
    --muted: #8e96a8;
    --accent: #5d9bff;
    --accent-glow: rgba(93, 155, 255, 0.25);
    --border: rgba(255, 255, 255, 0.08);
    --border-hover: rgba(255, 255, 255, 0.16);
    --green: #4ade80;
    --green-bg: rgba(74, 222, 128, 0.14);
    --green-border: rgba(74, 222, 128, 0.32);
    --warn: #f0a07a;
    --radius-lg: 16px;
    --radius-md: 10px;
    --radius-sm: 6px;
  }}
  *, *::before, *::after {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    max-width: 100vw;
    overflow-x: hidden;
    overflow-x: clip; /* clips like hidden without becoming a scroll box, so sticky headers still stick */
    -webkit-text-size-adjust: 100%;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--fg);
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }}

  /* Modern Hero Banner */
  .banner {{
    position: relative;
    min-height: 340px;
    display: flex;
    align-items: flex-end;
    background-color: #0c0926;
    background-image:
      linear-gradient(90deg, rgba(12, 14, 20, 0.62) 0%, rgba(12, 14, 20, 0.22) 42%, rgba(12, 14, 20, 0.0) 70%),
      linear-gradient(180deg, rgba(12, 14, 20, 0.08) 0%, rgba(12, 14, 20, 0.04) 48%, rgba(12, 14, 20, 0.42) 82%, rgba(12, 14, 20, 0.88) 100%),
      url('{banner_src}');
    background-size: cover;
    background-position: center 90%;
    padding: 40px 24px 28px;
    overflow: hidden;
  }}
  .banner-svg-wrap {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
    z-index: 0;
    display: none;
  }}
  .banner-svg-wrap svg {{
    width: 100%;
    height: 100%;
    object-fit: cover;
  }}
  .banner-gradient-overlay {{
    position: absolute;
    inset: 0;
    background: linear-gradient(180deg, rgba(12, 14, 20, 0.15) 0%, rgba(12, 14, 20, 0.65) 60%, rgba(12, 14, 20, 0.98) 100%);
    pointer-events: none;
    z-index: 1;
    display: none;
  }}
  .banner-inner {{
    position: relative;
    z-index: 2;
    max-width: 1320px;
    width: 100%;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .banner-top-tag {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 12px;
    font-weight: 700;
    color: #ffd866;
    text-shadow: 0 1px 8px rgba(0,0,0,0.6);
  }}
  .live-pulse {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #4ade80;
  }}
  .banner-title {{
    margin: 0;
    font-size: 44px;
    font-weight: 850;
    letter-spacing: -0.035em;
    color: #ffffff;
    line-height: 1.05;
    text-shadow: 0 2px 20px rgba(0,0,0,0.6);
  }}
  .banner-meta-pill {{
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    align-self: flex-start;
    background: rgba(18, 21, 31, 0.9);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 999px;
    padding: 6px 16px;
    font-size: 13px;
    color: var(--fg);
    box-shadow: 0 4px 20px rgba(0,0,0,0.35);
  }}
  .pill-weather {{ display: inline-flex; align-items: center; gap: 4px; font-weight: 600; color: #fff; }}
  .weather-label {{ font-weight: 400; color: var(--muted); }}
  .pill-dot {{ color: var(--muted); opacity: 0.6; }}
  .pill-stat {{ color: var(--fg); }}
  .pill-submit-btn {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    background: linear-gradient(135deg, #ffd866 0%, #f29e4c 100%);
    color: #0c0e14;
    border: none;
    border-radius: 999px;
    padding: 3px 12px;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.02em;
    cursor: pointer;
    font-family: inherit;
    box-shadow: 0 2px 8px rgba(255, 216, 102, 0.3);
    transition: transform 0.15s ease, box-shadow 0.15s ease, filter 0.15s ease;
    line-height: 1.3;
    vertical-align: middle;
  }}
  .pill-submit-btn:hover {{
    transform: translateY(-1px) scale(1.02);
    box-shadow: 0 4px 12px rgba(255, 216, 102, 0.45);
    filter: brightness(1.06);
  }}
  .pill-submit-btn:active {{
    transform: translateY(1px);
  }}

  /* Layout */
  .layout {{
    max-width: 1320px;
    margin: 0 auto;
    padding: 20px 24px 48px;
    display: grid;
    grid-template-columns: 240px minmax(0, 1fr) 240px;
    gap: 18px;
    align-items: start;
  }}
  /* Both side bars run down the page with it (no sticky box, no inner scrollbar), as on Boston. */
  aside.filters {{
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  aside.useful {{
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  aside.useful .useful-inner {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 12px 14px;
  }}
  aside.useful .deals-list {{ list-style: none; margin: 0; padding: 0; }}
  aside.useful .deals-list li {{ margin: 6px 0; }}
  aside.useful .deals-list a {{ color: var(--accent); text-decoration: none; display: block; }}
  aside.useful .deals-list a:hover {{ text-decoration: underline; }}
  aside.useful .deal-name {{ display: block; font-weight: 500; }}
  aside.useful .deal-meta {{ display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }}
  aside.useful .deals-sub {{ margin-top: 8px; }}
  aside.useful .deals-sub:first-child {{ margin-top: 0; }}
  aside.useful .deals-sub-head {{ font-size: 12px; color: var(--muted); margin-bottom: 4px; }}
  aside.useful .deals-sub-head a {{ color: var(--muted); text-decoration: none; }}
  aside.useful .deals-sub-head a:hover {{ color: var(--accent); }}
  aside.useful h3 {{ margin: 0 0 4px; font-size: 12px; color: var(--muted); }}
  aside.useful p.hint {{ margin: 0 0 10px; color: var(--muted); font-size: 12px; }}
  .useful-cat {{ margin-top: 10px; }}
  .useful-cat:first-of-type {{ margin-top: 4px; }}
  .useful-cat-head {{ font-size: 12px; font-weight: 600; letter-spacing: 0.02em; margin-bottom: 4px; }}
  .useful-cat ul {{ list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 2px; }}
  .useful-cat li a {{ color: var(--accent); text-decoration: none; font-size: 12px; display: block; padding: 2px 0; }}
  .useful-cat li a:hover {{ text-decoration: underline; }}

  main {{ display: flex; flex-direction: column; gap: 14px; min-width: 0; }}

  /* Top-Level Location Bar */
  .location-chips-bar {{
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 8px 12px;
    overflow-x: auto;
    white-space: nowrap;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    -ms-overflow-style: none;
    max-width: 100%;
  }}
  .location-chips-bar::-webkit-scrollbar {{
    display: none;
  }}
  .loc-chip {{
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--border);
    color: var(--fg);
    padding: 5px 13px;
    border-radius: 999px;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
    white-space: nowrap;
    transition: all 0.15s ease;
  }}
  .loc-chip:hover {{
    background: rgba(255, 255, 255, 0.08);
    border-color: var(--accent);
    color: #fff;
  }}
  .loc-chip.active {{
    background: rgba(255, 255, 255, 0.12);
    border-color: rgba(255, 255, 255, 0.35);
    color: #fff;
    font-weight: 700;
  }}
  .loc-chip.active[data-city="manhattan"] {{
    border-color: #5d9bff;
    background: rgba(93, 155, 255, 0.18);
    color: #79aeff;
  }}
  .loc-chip.active[data-city="brooklyn"] {{
    border-color: #e05a6b;
    background: rgba(224, 90, 107, 0.18);
    color: #ff7a8a;
  }}
  .loc-chip.active[data-city="queens"] {{
    border-color: #f29e4c;
    background: rgba(242, 158, 76, 0.18);
    color: #ffb169;
  }}
  .loc-chip.active[data-city="bronx"] {{
    border-color: #4ade80;
    background: rgba(74, 222, 128, 0.18);
    color: #86efac;
  }}
  .loc-chip.active[data-city="staten_island"] {{
    border-color: #a78bfa;
    background: rgba(167, 139, 250, 0.18);
    color: #c4b5fd;
  }}
  .city-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
    flex-shrink: 0;
  }}

  /* Secondary Subarea Chips Bar */
  .subarea-chips-bar {{
    display: flex;
    align-items: center;
    gap: 6px;
    background: rgba(255, 255, 255, 0.02);
    border: 1px dashed var(--border);
    border-radius: var(--radius-md);
    padding: 6px 10px;
    overflow-x: auto;
    white-space: nowrap;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    -ms-overflow-style: none;
    max-width: 100%;
  }}
  .subarea-chips-bar::-webkit-scrollbar {{
    display: none;
  }}
  .sub-chip {{
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--border);
    color: var(--muted);
    padding: 4px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    flex-shrink: 0;
    white-space: nowrap;
    transition: all 0.15s ease;
  }}
  .sub-chip:hover {{
    background: rgba(255, 255, 255, 0.08);
    border-color: rgba(255, 255, 255, 0.3);
    color: #fff;
  }}
  .sub-chip.active {{
    background: rgba(93, 155, 255, 0.16);
    border-color: var(--accent);
    color: #fff;
    font-weight: 700;
    box-shadow: 0 1px 6px rgba(0, 0, 0, 0.3);
  }}

  .chip {{
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--border);
    color: var(--fg);
    padding: 5px 13px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
    transition: all 0.15s ease;
  }}
  .chip:hover {{
    background: rgba(255, 255, 255, 0.08);
    border-color: var(--accent);
    color: #fff;
  }}
  .chip.active {{
    background: var(--accent);
    color: #0c0e14;
    border-color: var(--accent);
    font-weight: 700;
    box-shadow: 0 2px 10px var(--accent-glow);
  }}
  .when-alt {{ display: block; font-size: 12px; line-height: 1.25; font-weight: 500; color: var(--muted); cursor: help; overflow-wrap: anywhere; }}
  .badge-special {{ display:inline-block; margin-left: 6px; font-size: 12px; padding: 1px 6px; border-radius: 5px; color: #c678dd; border: 1px solid rgba(198,120,221,.35); white-space: nowrap; }}
  .badge-guestlist {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    color: #ff76ac;
    background: rgba(255, 118, 172, 0.15);
    border: 1px solid rgba(255, 118, 172, 0.35);
    letter-spacing: 0.02em;
    vertical-align: middle;
    margin-left: 6px;
  }}

  /* Day Section */
  .day {{ background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 14px 18px 12px; content-visibility: auto; contain-intrinsic-size: auto 500px; }}
  .day h2 {{ margin: 0 0 12px; font-size: 17px; font-weight: 700; display:flex; align-items:center; gap:8px; color: var(--fg); position: sticky; top: 0; background: var(--card); padding: 4px 0 8px; z-index: 2; }}
  .count {{ background: rgba(255, 255, 255, 0.06); color: var(--muted); font-size: 12px; padding: 2px 8px; border-radius: 999px; font-weight: 500; }}
  .cities {{ display: flex; flex-direction: column; gap: 14px; }}
  .city-section {{ --city-color: var(--accent); border-top: 1px solid var(--border); padding-top: 12px; padding-left: 10px; border-left: 3px solid var(--city-color); }}
  .city-section:first-child {{ border-top: none; padding-top: 0; }}
  .city-section.empty {{ display: none; }}
  .city-section[data-city="manhattan"]     {{ --city-color: #5d9bff; }}
  .city-section[data-city="brooklyn"]      {{ --city-color: #e05a6b; }}
  .city-section[data-city="queens"]        {{ --city-color: #f29e4c; }}
  .city-section[data-city="bronx"]         {{ --city-color: #4ade80; }}
  .city-section[data-city="staten_island"] {{ --city-color: #a78bfa; }}
  .city-section[data-city="citywide"]      {{ --city-color: #7dd3c0; }}
  .city-section[data-city="other"]         {{ --city-color: #9aa3b2; }}
  .cities {{ display: flex; flex-direction: column; gap: 18px; margin-top: 6px; }}
  .city-section {{
    --city-bg: rgba(255, 255, 255, 0.02);
    background: var(--city-bg);
    border: 1px solid var(--border);
    border-left: 4px solid var(--city-color, var(--accent));
    border-radius: var(--radius-md);
    padding: 14px 14px 10px 14px;
  }}
  .city-head {{
    margin: 0 0 12px;
    font-size: 13px;
    font-weight: 700;
    color: var(--fg);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
    cursor: pointer;
    user-select: none;
  }}
  .city-head::after {{
    content: "▾";
    font-size: 12px;
    color: var(--muted);
    margin-left: 8px;
    transition: transform 0.15s ease;
    flex-shrink: 0;
  }}
  .city-section.collapsed > .buckets {{ display: none; }}
  .city-section.collapsed > .city-head {{
    margin-bottom: 0;
    padding-bottom: 0;
    border-bottom-color: transparent;
  }}
  .city-section.collapsed > .city-head::after {{ transform: rotate(-90deg); }}
  .banner-title .banner-home {{ color: inherit; text-decoration: none; }}
  .city-pill {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    background: rgba(127, 127, 127, 0.1);
    color: var(--city-color, var(--accent));
    border: 1px solid var(--border);
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
  }}
  .city-pill .city-dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; background: var(--city-color, var(--accent)); box-shadow: 0 0 8px var(--city-color, var(--accent)); }}
  .city-head .count {{ margin-left: auto; background: rgba(127, 127, 127, 0.12); color: var(--muted); font-size: 12px; padding: 2px 8px; border-radius: 999px; font-weight: 600; }}
  .buckets {{ display: flex; flex-direction: column; gap: 10px; }}
  .bucket {{ border-left: 3px solid var(--accent, #444); padding: 2px 0 2px 12px; border-left-color: var(--accent); }}
  .bucket-head {{ display: flex; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 12px; color: var(--accent); font-weight: 600; cursor: pointer; user-select: none; }}
  .bucket-head:hover {{ opacity: 0.85; }}
  .bucket-head .count {{ background: transparent; color: var(--muted); }}
  .bucket-chev {{ margin-left: auto; font-size: 12px; color: var(--muted); transition: transform 0.15s ease; }}
  .bucket.collapsed .bucket-chev {{ transform: rotate(-90deg); }}
  .bucket.collapsed > ul {{ display: none; }}
  .bucket ul {{ list-style: none; padding: 0; margin: 0; }}

  /* Event Cards */
  .event {{
    padding: 10px 14px;
    border-radius: var(--radius-sm);
    background: rgba(255, 255, 255, 0.015);
    border: 1px solid rgba(255, 255, 255, 0.04);
    margin-bottom: 6px;
    display: grid;
    grid-template-columns: 78px minmax(0, 1fr);
    gap: 12px;
    font-size: 14px;
    min-width: 0;
    transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
  }}
  .event:hover {{
    background: rgba(255, 255, 255, 0.04);
    border-color: rgba(93, 155, 255, 0.3);
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.22);
  }}
  .when {{ color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; padding-top: 2px; font-weight: 500; }}
  .what {{ min-width: 0; overflow-wrap: break-word; word-break: break-word; }}
  .what a {{ color: #79aeff; text-decoration: none; font-weight: 500; }}
  .what a:hover {{ text-decoration: underline; color: #a5caff; }}
  .venue-tag {{ color: var(--muted); font-size: 12px; margin-top: 4px; display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }}
  .venue-link {{ color: var(--muted); text-decoration: none; border-bottom: 1px dotted rgba(154,163,178,0.4); }}
  .venue-link:hover {{ color: var(--fg); border-bottom-color: var(--fg); }}
  .subarea-tag {{ color: var(--accent); font-weight: 500; font-size: 12px; }}
  .subarea-tag i {{ font-style: normal; }}
  .vt1, .vt2 {{ display: contents; }}
  .cat-pill {{ display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 5px; font-size: 12px; font-weight: 600; line-height: 1.3; border: 1px solid; }}
  .price {{ display:inline-block; margin-left: 8px; background: rgba(255,255,255,0.06); color: var(--muted); font-size: 12px; padding: 2px 7px; border-radius: 5px; font-weight: 500; }}
  .price.free {{ background: var(--green-bg); color: var(--green); border: 1px solid var(--green-border); font-weight: 700; }}
  .price.free-catch {{ background: transparent; color: var(--green); border: 1px dashed var(--green-border); font-weight: 600; }}
  .price[title] {{ cursor: help; }}
  .price.ticketed {{ background: rgba(139, 178, 255, 0.12); color: #8bb2ff; border: 1px solid rgba(139, 178, 255, 0.3); font-weight: 600; font-size: 12px; }}
  .avail {{ display:inline-block; margin-left: 6px; font-size: 12px; padding: 1px 6px; border-radius: 5px; border: 1px dashed var(--border-hover); color: var(--muted); cursor: help; }}
  .avail-sold-out, .avail-waitlist {{ color: var(--warn); border-color: currentColor; font-weight: 600; }}
  .event.soldout .what > a {{ opacity: .7; }}
  .soldout-skip-toggle {{ display: flex; align-items: center; gap: 8px; margin-top: 6px; font-size: 12px; font-weight: 600; cursor: pointer; color: var(--muted); user-select: none; }}
  .soldout-skip-toggle input {{ accent-color: var(--accent); width: 14px; height: 14px; cursor: pointer; margin: 0; }}
  .cal-links {{ display: inline-flex; align-items: center; gap: 4px; margin-left: 4px; }}
  .cal-btn {{ background: rgba(255,255,255,0.04); border: 1px solid var(--border); color: var(--muted); padding: 2px 7px; border-radius: 5px; font-size: 12px; font-weight: 500; text-decoration: none; cursor: pointer; line-height: 1.3; display: inline-flex; align-items: center; gap: 3px; font-family: inherit; transition: all 0.15s ease; }}
  .cal-btn:hover {{ color: #fff; border-color: var(--accent); background: rgba(93,155,255,0.15); }}
  .recur {{ display:inline-block; margin-left: 8px; background: rgba(255,122,178,0.14); color: #ff7ab2; font-size: 12px; padding: 2px 6px; border-radius: 4px; letter-spacing: 0.02em; }}
  .presenter-tag {{ display: inline-block; color: #ff9e64; font-size: 12px; font-weight: 600; background: rgba(255,158,100,0.12); padding: 1px 6px; border-radius: 4px; border: 1px solid rgba(255,158,100,0.25); }}
  .alt-sources {{ color: var(--muted); font-size: 12px; }}
  .alt-sources a {{ color: var(--accent); text-decoration: none; }}
  .alt-sources a:hover {{ text-decoration: underline; }}
  .also-listed {{ display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }}
  .also-listed a {{ color: var(--accent); text-decoration: none; }}
  .also-listed a:hover {{ text-decoration: underline; }}
  .desc {{
    color: var(--muted);
    font-size: 12px;
    margin-top: 5px;
    line-height: 1.45;
    word-break: break-word;
    overflow-wrap: break-word;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    max-width: 100%;
  }}
  .bucket.empty {{ display: none; }}

  /* Filter Groups */
  .filter-group {{ background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-md); padding: 10px 12px; }}
  .filter-group h3 {{ margin: 0 0 8px; font-size: 12px; color: var(--muted); display: flex; align-items:center; gap:8px; flex-wrap:wrap; }}
  .filter-group h3 .spacer {{ flex:1; }}
  .filter-group h3 button {{ background: none; border: 1px solid var(--border); color: var(--muted); font-size: 12px; padding: 1px 8px; border-radius: 999px; cursor: pointer; font-family: inherit; letter-spacing: 0; text-transform: none; }}
  .filter-group h3 button:hover {{ color: var(--fg); border-color: var(--fg); }}
  .filter-badge {{ background: var(--accent); color: #0d1117; font-size: 12px; font-weight: 700; padding: 1px 7px; border-radius: 999px; text-transform: none; letter-spacing: 0; }}
  .reset-filters-bar {{ margin-bottom: 8px; }}
  .btn-reset-filters {{
    width: 100%;
    background: rgba(224, 90, 107, 0.12);
    border: 1px solid rgba(224, 90, 107, 0.35);
    color: #ff7b72;
    font-size: 12px;
    font-weight: 600;
    padding: 6px 12px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    font-family: inherit;
    transition: all 0.15s ease;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
  }}
  .btn-reset-filters:hover {{
    background: rgba(224, 90, 107, 0.22);
    border-color: #ff7b72;
    color: #ffffff;
  }}
  .filter-group.venues .chk-grid {{ max-height: 280px; overflow-y: auto; }}
  .chk-grid {{ display:flex; flex-direction: column; gap:2px; }}
  .chk {{ display: flex; align-items: center; gap: 6px; font-size: 12px; cursor: pointer; padding: 3px 4px; border-radius: 6px; }}
  .chk[hidden] {{ display: none; }}
  .chk:hover {{ background: rgba(255,255,255,0.03); }}
  .chk input {{ accent-color: var(--accent); margin: 0; flex-shrink: 0; }}
  .subgenre-container {{ margin: 2px 0 6px 14px; padding: 6px 8px 6px 10px; background: rgba(255,255,255,0.02); border-left: 2px solid rgba(255,255,255,0.12); border-radius: 0 6px 6px 0; transition: opacity 0.2s ease; }}
  .subgenre-container.disabled {{ opacity: 0.4; pointer-events: none; }}
  .subgenre-header {{ display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; color: var(--muted); margin-bottom: 4px; }}
  .subgenre-header .spacer {{ flex: 1; }}
  .subgenre-btn {{ background: none; border: none; color: var(--muted); font-size: 12px; font-weight: 600; cursor: pointer; padding: 0 4px; border-radius: 3px; font-family: inherit; }}
  .subgenre-btn:hover {{ color: var(--fg); background: rgba(255,255,255,0.1); }}
  .subgenre-grid {{ display: flex; flex-direction: column; gap: 1px; }}
  .chk-subgenre {{ font-size: 12px; padding: 2px 4px; }}
  .genre-swatch {{ display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }}
  button.genre-pill {{ font-family: inherit; cursor: pointer; }}
  button.genre-pill:hover {{ filter: brightness(1.2); }}
  .chk > span {{ display: flex; align-items: center; gap: 6px; flex: 1; min-width: 0; }}
  .chk > span > .count {{ margin-left: auto; }}
  .city-swatch {{ display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }}
  .free-toggle {{ display: flex; align-items: center; gap: 8px; font-size: 12px; font-weight: 600; cursor: pointer; color: var(--green); user-select: none; }}
  .free-toggle input {{ accent-color: var(--green); width: 14px; height: 14px; cursor: pointer; margin: 0; }}
  .lgbtq-toggle {{ display: flex; align-items: center; gap: 8px; margin-top: 6px; font-size: 12px; font-weight: 600; cursor: pointer; color: var(--fg); user-select: none; }}
  .lgbtq-toggle input {{ accent-color: #a855f7; width: 14px; height: 14px; cursor: pointer; margin: 0; }}

  /* Search Box */
  .search-input-wrap {{ position: relative; display: flex; align-items: center; }}
  #search-input {{ width:100%; background:var(--bg); border:1px solid var(--border); color:var(--fg); padding:8px 36px 8px 10px; border-radius:var(--radius-sm); font-size:13px; font-family:inherit; transition: border-color 0.15s ease, box-shadow 0.15s ease; }}
  #search-input:focus {{ outline:none; border-color:var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }}
  #search-input::placeholder {{ color:var(--muted); }}
  .search-kbd {{ position: absolute; right: 10px; background: rgba(255, 255, 255, 0.08); color: var(--muted); font-size: 12px; padding: 1px 6px; border-radius: 4px; pointer-events: none; font-family: monospace; border: 1px solid rgba(255,255,255,0.06); }}
  .search-clear-btn {{ position: absolute; right: 8px; background: none; border: none; color: var(--muted); font-size: 16px; cursor: pointer; padding: 2px 6px; line-height: 1; }}
  .search-clear-btn:hover {{ color: var(--fg); }}
  .search-status {{ margin-top: 6px; font-size: 12px; color: var(--accent); font-weight: 500; }}

  /* Week navigation */
  .week-nav {{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-md); padding: 8px 12px; }}
  .week-nav.bottom {{ justify-content: center; }}
  .week-nav button {{ background: transparent; color: var(--fg); border: 1px solid var(--border); border-radius: 999px; padding: 4px 12px; font-size: 12px; cursor: pointer; font-family: inherit; }}
  .week-nav button:hover {{ border-color: var(--accent); color: var(--accent); }}
  .week-nav button[aria-pressed="true"], .week-nav button.active {{ background: var(--accent); color: #0c0e14; border-color: var(--accent); font-weight: 600; }}
  #week-label, #week-label-b {{ font-size: 13px; font-weight: 600; color: var(--fg); flex: 1; text-align: center; min-width: 160px; }}
  /* Size to the date text (flex: 0 squeezed it to one word per line); wrap only when the row is too narrow. */
  .week-nav.bottom #week-label-b {{ flex: 0 1 auto; min-width: 0; padding: 0 12px; }}
  .mini-cal {{ background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-md); padding: 10px 12px; }}
  .mini-cal-head {{ display:flex; align-items:center; gap:8px; margin-bottom: 6px; }}
  .mini-cal-head button {{ background: transparent; color: var(--fg); border: 1px solid var(--border); border-radius: 6px; padding: 2px 10px; font-size: 14px; cursor: pointer; font-family: inherit; line-height: 1; }}
  .mini-cal-head button:hover {{ border-color: var(--accent); color: var(--accent); }}
  #cal-month-label {{ flex: 1; text-align: center; font-size: 13px; font-weight: 600; }}
  .mini-cal-grid {{ display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; font-size: 12px; }}
  .mini-cal-grid .dow {{ text-align: center; color: var(--muted); font-size: 12px; padding: 2px 0; letter-spacing: 0.04em; }}
  .mini-cal-grid .d {{ text-align: center; padding: 5px 0; border-radius: 6px; cursor: pointer; color: var(--muted); background: transparent; border: 1px solid transparent; position: relative; }}
  .mini-cal-grid .d.has-events {{ color: var(--fg); }}
  .mini-cal-grid .d.has-events::after {{ content:''; position:absolute; bottom: 2px; left: 50%; transform: translateX(-50%); width: 4px; height: 4px; border-radius: 50%; background: var(--accent); }}
  .mini-cal-grid .d.today {{ border-color: var(--border); }}
  .mini-cal-grid .d.in-week {{ background: rgba(93,155,255,0.12); color: var(--fg); }}
  .mini-cal-grid .d.anchor {{ background: var(--accent); color: #0c0e14; font-weight: 700; }}
  .mini-cal-grid .d.anchor::after {{ background: #0c0e14; }}
  .mini-cal-grid .d.range-start {{ background: var(--accent); color: #0c0e14; font-weight: 700; border-radius: 6px 0 0 6px; }}
  .mini-cal-grid .d.range-end {{ background: var(--accent); color: #0c0e14; font-weight: 700; border-radius: 0 6px 6px 0; }}
  .mini-cal-grid .d.range-start.range-end {{ border-radius: 6px; }}
  .mini-cal-grid .d.range-start::after, .mini-cal-grid .d.range-end::after {{ background: #0c0e14; }}
  .mini-cal-grid .d.in-range {{ background: rgba(93,155,255,0.22); color: var(--fg); border-radius: 0; }}
  .mini-cal-hint {{ font-size: 12px; color: var(--muted); text-align: center; margin-top: 8px; padding-top: 6px; border-top: 1px solid var(--border); }}
  .mini-cal-grid .d.blank {{ cursor: default; }}
  .mini-cal-grid .d:not(.blank):hover {{ border-color: var(--accent); }}
  .event.hidden {{ display: none; }}
  .day.empty, .day.out-of-week {{ display: none; }}
  .no-events-msg {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 36px 20px;
    text-align: center;
    color: var(--muted);
    margin: 8px 0 16px;
  }}
  .no-events-msg p {{
    margin: 0 0 14px;
    font-size: 14px;
    color: var(--fg);
  }}
  .no-events-msg p.no-events-hint {{ margin-top: -8px; font-size: 13px; color: var(--muted); }}
  .no-events-msg.loading p {{ margin: 0; color: var(--muted); }}
  .no-events-msg.loading p::before {{
    content: ""; display: inline-block; width: 12px; height: 12px; margin-right: 8px; vertical-align: -1px;
    border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%;
    animation: no-events-spin 0.8s linear infinite;
  }}
  @keyframes no-events-spin {{ to {{ transform: rotate(360deg); }} }}

  /* Past Events Filter Banner */
  .past-events-banner {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 8px 12px;
    margin: 8px 0 16px;
  }}
  .past-banner-info {{
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 13px;
    color: var(--fg);
  }}
  .past-banner-badge {{
    background: rgba(93, 155, 255, 0.15);
    color: var(--accent);
    border: 1px solid rgba(93, 155, 255, 0.3);
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
  }}
  .past-banner-badge.badge-all {{
    background: rgba(255, 255, 255, 0.08);
    color: var(--fg);
    border-color: var(--border);
  }}
  .past-banner-badge.badge-done {{
    background: rgba(242, 158, 76, 0.15);
    color: #f29e4c;
    border-color: rgba(242, 158, 76, 0.35);
  }}
  .past-banner-text strong {{
    color: #fff;
  }}
  .past-banner-actions {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .past-banner-btn {{
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid var(--border);
    color: var(--fg);
    padding: 4px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    font-family: inherit;
    transition: all 0.15s ease;
  }}
  .past-banner-btn:hover {{
    background: rgba(255, 255, 255, 0.12);
    border-color: var(--accent);
    color: #fff;
  }}
  .past-banner-btn.btn-tomorrow {{
    background: var(--accent);
    color: #0c0e14;
    border-color: var(--accent);
    font-weight: 700;
  }}
  .past-banner-btn.btn-tomorrow:hover {{
    box-shadow: 0 2px 8px var(--accent-glow);
  }}
  .event.past-time {{
    opacity: 0.55;
    transition: opacity 0.15s ease;
  }}
  .event.past-time:hover {{
    opacity: 0.95;
  }}
  .event.past-time .when::after {{
    content: " (earlier)";
    font-size: 12px;
    opacity: 0.7;
    font-weight: 400;
  }}

  /* View Switcher */
  .view-switch-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 6px 12px;
  }}
  .view-toggle {{
    display: inline-flex;
    align-items: center;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 2px;
    gap: 2px;
  }}
  .view-btn {{
    background: transparent;
    border: none;
    color: var(--muted);
    font-size: 12px;
    font-weight: 600;
    padding: 5px 14px;
    border-radius: 999px;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    transition: all 0.15s ease;
  }}
  .view-btn:hover {{
    color: var(--fg);
  }}
  .view-btn.active {{
    background: var(--accent);
    color: #0c0e14;
    font-weight: 700;
    box-shadow: 0 2px 8px var(--accent-glow);
  }}
  .view-actions {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
  }}
  .map-toggle-btn,
  .simple-view-btn {{
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid var(--border);
    color: var(--muted);
    font-size: 12.5px;
    font-weight: 600;
    padding: 5px 14px;
    min-width: 64px;
    border-radius: 999px;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    transition: all 0.15s ease;
  }}
  .map-toggle-btn:hover,
  .simple-view-btn:hover {{
    color: var(--fg);
    border-color: var(--accent);
  }}
  .map-toggle-btn.active,
  .simple-view-btn.active {{
    background: var(--accent-glow);
    border-color: var(--accent);
    color: var(--accent);
    font-weight: 700;
  }}
  /* Highlighted / spotlight picks from highlights.json: a plain row like any other event (as on the
     Boston site); the gold badge and the "Why we picked it" note are what mark a pick. */
  .badge-highlight {{
    display: inline-block;
    font-size: 12px;
    font-weight: 700;
    padding: 1px 7px;
    margin-left: 6px;
    border-radius: 999px;
    background: rgba(255, 196, 0, 0.18);
    border: 1px solid rgba(255, 196, 0, 0.48);
    color: #ffd866;
    vertical-align: middle;
  }}
  .curator-note {{
    margin-top: 6px;
    padding: 6px 10px;
    border-radius: 8px;
    background: rgba(255, 196, 0, 0.09);
    border-left: 2px solid #ffc400;
    font-size: 12.5px;
    line-height: 1.45;
    color: #f3e8c8;
  }}
  .curator-note .note-label {{
    font-weight: 700;
    color: #ffca47;
    margin-right: 5px;
  }}
  .curator-note .note-nl {{
    display: inline-block;
    margin-left: 4px;
    font-weight: 700;
    font-size: 12px;
    color: #ffca47;
    white-space: nowrap;
  }}
  /* Simple View: compact scan mode showing just time, title, and venue */
  body.simple-view li.event {{
    padding: 6px 10px;
  }}
  body.simple-view li.event .desc,
  body.simple-view li.event .curator-note,
  body.simple-view li.event .badge-highlight,
  body.simple-view li.event .alt-sources,
  body.simple-view li.event .also-on,
  body.simple-view li.event .also-listed,
  body.simple-view li.event .badge-guestlist,
  body.simple-view li.event .badge-special,
  body.simple-view li.event .badge-community,
  body.simple-view li.event .badge-meetup,
  body.simple-view li.event .recur,
  body.simple-view li.event .cal-links,
  body.simple-view li.event .cat-pill,
  body.simple-view li.event .subarea-tag,
  body.simple-view li.event .presenter-tag,
  body.simple-view li.event .geo-btn,
  body.simple-view li.event .price {{
    display: none !important;
  }}
  body.simple-view li.event .venue-tag {{
    font-size: 0;
    margin-top: 2px;
  }}
  body.simple-view li.event .venue-link {{
    font-size: 12px;
  }}
  /* Full-width Time Window Popover (next to Pick date) */
  .timeframe-popover {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 12px 14px;
    margin-top: 8px;
    width: 100%;
    box-sizing: border-box;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
  }}
  .timeframe-popover .timeframe-popover-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 10px;
  }}
  .btn-clear-time-range {{
    background: transparent;
    border: 1px solid var(--border);
    color: var(--muted);
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 12px;
    cursor: pointer;
    font-family: inherit;
  }}
  .btn-clear-time-range:hover {{
    border-color: var(--accent);
    color: var(--accent);
  }}
  /* Phones: simpler event cards (hide scraped description, presenter, and "also on" clutter) */
  @media (max-width: 640px) {{
    .event .desc, .event .presenter-tag, .event .also-on {{ display: none; }}
  }}
  .share-filter-btn {{
    background: transparent;
    border: 1px solid var(--border);
    color: var(--muted);
    font-size: 12px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 999px;
    cursor: pointer;
    font-family: inherit;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    transition: all 0.15s ease;
  }}
  .share-filter-btn:hover {{
    color: var(--fg);
    border-color: var(--accent);
  }}
  .share-filter-btn.copied {{
    background: rgba(35, 134, 54, 0.2);
    border-color: #238636;
    color: #3fb950;
  }}
  .dist-badge {{
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 12px;
    font-weight: 700;
    padding: 1px 7px;
    border-radius: 999px;
    background: rgba(46, 160, 67, 0.15);
    color: #3fb950;
    border: 1px solid rgba(46, 160, 67, 0.35);
    margin-left: 6px;
    vertical-align: middle;
  }}
  [data-theme="indie"] .dist-badge {{
    background: rgba(56, 189, 248, 0.12);
    color: #38bdf8;
    border-color: rgba(56, 189, 248, 0.3);
  }}
  [data-theme="anime"] .dist-badge {{
    background: rgba(255, 75, 147, 0.15);
    color: #ff79c6;
    border-color: rgba(255, 75, 147, 0.35);
  }}
  [data-theme="halloween"] .dist-badge {{
    background: rgba(255, 121, 63, 0.18);
    color: #ff9f43;
    border-color: rgba(255, 121, 63, 0.4);
    box-shadow: 0 0 8px rgba(255, 121, 63, 0.2);
  }}
  .near-stream-banner {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: var(--card);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    padding: 10px 14px;
    border-radius: var(--radius-md);
    margin-bottom: 12px;
    font-size: 13px;
    gap: 10px;
    flex-wrap: wrap;
  }}
  .near-stream-actions {{
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }}
  .pin-hint {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    padding: 8px 12px;
    border: 1px dashed var(--accent);
    border-radius: var(--radius-sm);
    font-size: 12px;
    color: var(--fg);
  }}
  .pin-hint[hidden] {{ display: none; }}
  .leaflet-map.placing-pin,
  .leaflet-map.placing-pin .leaflet-interactive {{ cursor: crosshair; }}
  .drop-pin-marker {{ background: none; border: none; }}
  /* MapLibre (vector) map */
  .leaflet-map.gl-map {{ background: #0c0e14; }}
  [data-theme="light"] .leaflet-map.gl-map {{ background: #f2f1ee; }}
  .leaflet-map.placing-pin .maplibregl-canvas-container.maplibregl-interactive {{ cursor: crosshair; }}
  .gl-drop-pin {{ z-index: 3; }}
  .gl-venue-popup .maplibregl-popup-content {{
    background: #151822;
    color: #eef1f8;
    border: 1px solid rgba(255, 255, 255, 0.15);
    box-shadow: 0 16px 36px rgba(0, 0, 0, 0.85);
    border-radius: 12px;
    padding: 12px 14px;
    font-family: inherit;
  }}
  .gl-venue-popup.maplibregl-popup-anchor-bottom .maplibregl-popup-tip,
  .gl-venue-popup.maplibregl-popup-anchor-bottom-left .maplibregl-popup-tip,
  .gl-venue-popup.maplibregl-popup-anchor-bottom-right .maplibregl-popup-tip {{ border-top-color: #151822; }}
  .gl-venue-popup.maplibregl-popup-anchor-top .maplibregl-popup-tip,
  .gl-venue-popup.maplibregl-popup-anchor-top-left .maplibregl-popup-tip,
  .gl-venue-popup.maplibregl-popup-anchor-top-right .maplibregl-popup-tip {{ border-bottom-color: #151822; }}
  .gl-venue-popup.maplibregl-popup-anchor-left .maplibregl-popup-tip {{ border-right-color: #151822; }}
  .gl-venue-popup.maplibregl-popup-anchor-right .maplibregl-popup-tip {{ border-left-color: #151822; }}
  .gl-venue-popup .maplibregl-popup-close-button {{ color: var(--muted); font-size: 18px; padding: 2px 8px; }}
  .gl-venue-popup .maplibregl-popup-close-button:hover {{ color: #fff; background: none; }}
  .leaflet-map.gl-map .maplibregl-ctrl-attrib {{ font-size: 10px; }}
  .drop-pin-marker span {{
    font-size: 28px;
    line-height: 1;
    filter: drop-shadow(0 2px 3px rgba(0, 0, 0, 0.6));
    cursor: grab;
  }}
  .near-stream-info {{
    display: flex;
    align-items: center;
    gap: 8px;
    color: var(--fg);
  }}
  .near-stream-clear-btn {{
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid var(--border);
    color: var(--fg);
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.15s ease;
  }}
  .near-stream-clear-btn:hover {{
    background: var(--accent);
    color: #0c0e14;
  }}
  .near-events-list {{
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .time-select-row {{
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .time-input-wrap {{
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 3px;
  }}
  .time-input-wrap label {{
    font-size: 12px;
    color: var(--muted);
    font-weight: 600;
  }}
  .time-dropdown {{
    width: 100%;
    background: var(--bg);
    border: 1px solid var(--border);
    color: var(--fg);
    padding: 5px 6px;
    border-radius: var(--radius-sm);
    font-size: 12px;
    font-family: inherit;
    cursor: pointer;
    transition: border-color 0.15s ease;
  }}
  .time-dropdown:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-glow);
  }}
  .time-range-arrow {{
    color: var(--muted);
    font-size: 13px;
    padding-top: 14px;
    user-select: none;
  }}
  .time-range-active-indicator {{
    margin-top: 6px;
    font-size: 12px;
    color: var(--accent);
    font-weight: 600;
    line-height: 1.3;
  }}
  .chip-time-custom {{
    background: rgba(255, 121, 63, 0.15) !important;
    border-color: #ff793f !important;
    color: #ff9f43 !important;
  }}

  /* Classic Dark: remove distracting emojis from category badges and category filters */
  :root .cat-pill .chip-icon,
  [data-theme="classic"] .cat-pill .chip-icon,
  :root .cat-pill.genre-pill .chip-icon,
  [data-theme="classic"] .cat-pill.genre-pill .chip-icon,
  :root .chk-grid .cat-chk ~ span .chip-icon,
  [data-theme="classic"] .chk-grid .cat-chk ~ span .chip-icon {{
    display: none !important;
  }}
  .map-venue-stat {{
    font-size: 12px;
    color: var(--muted);
  }}
  .map-venue-stat strong {{
    color: var(--accent);
  }}

  /* Map View Wrapper */
  .map-view-wrapper {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    position: relative;
  }}
  .map-header {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    padding: 0 4px;
  }}
  .map-header-title {{
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    color: var(--fg);
  }}
  .map-hint {{
    color: var(--muted);
    font-size: 12px;
  }}
  .map-tool-btn {{
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid var(--border);
    color: var(--fg);
    border-radius: var(--radius-sm);
    padding: 3px 10px;
    font-size: 12px;
    cursor: pointer;
    font-family: inherit;
    transition: all 0.15s ease;
  }}
  .map-tool-btn:hover {{
    border-color: var(--accent);
    color: var(--accent);
  }}
  .leaflet-map {{
    width: 100%;
    height: 520px;
    border-radius: var(--radius-md);
    border: 1px solid var(--border);
    background: #0c0e14;
    z-index: 1;
  }}
  .leaflet-container.osm-dark-tiles,
  .leaflet-container.osm-dark-tiles .leaflet-tile-container {{
    background: #0c0e14 !important;
  }}
  .leaflet-container.osm-dark-tiles .leaflet-tile-pane {{
    filter: invert(100%) hue-rotate(180deg) brightness(88%) contrast(95%);
  }}
  .leaflet-control-attribution {{
    background: rgba(12, 14, 20, 0.85) !important;
    color: var(--muted) !important;
    border-radius: var(--radius-sm);
    font-size: 10px !important;
    padding: 2px 6px !important;
  }}
  .leaflet-control-attribution a {{
    color: var(--accent) !important;
    text-decoration: none !important;
  }}
  .leaflet-control-attribution a:hover {{
    text-decoration: underline !important;
  }}
  .leaflet-bar a {{
    background-color: #141824 !important;
    color: #eef1f8 !important;
    border: 1px solid var(--border) !important;
    border-bottom: 1px solid var(--border) !important;
  }}
  .leaflet-bar a:hover {{
    background-color: #1e2436 !important;
    color: var(--accent) !important;
  }}

  /* Venue Map Pin in Leaflet */
  .custom-venue-icon {{
    background: transparent !important;
    border: none !important;
  }}
  .venue-marker {{
    background: #141824;
    border: 1.5px solid var(--accent);
    color: #eef1f8;
    border-radius: 999px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    box-shadow: 0 4px 14px rgba(0,0,0,0.7), 0 0 10px rgba(93, 155, 255, 0.35);
    cursor: pointer;
    white-space: nowrap;
    transition: transform 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
    transform: translate(-50%, -50%);
    user-select: none;
  }}
  .venue-marker:hover, .venue-marker.highlighted {{
    transform: translate(-50%, -50%) scale(1.12);
    background: var(--accent);
    color: #0c0e14;
    border-color: #fff;
    box-shadow: 0 6px 20px rgba(93, 155, 255, 0.6);
    z-index: 9999 !important;
  }}
  .venue-marker .pin-count {{
    background: var(--accent);
    color: #0c0e14;
    border-radius: 999px;
    font-size: 10px;
    padding: 1px 6px;
    font-weight: 800;
    line-height: 1.2;
  }}
  .venue-marker:hover .pin-count, .venue-marker.highlighted .pin-count {{
    background: #0c0e14;
    color: #fff;
  }}
  /* Compact numbers-only mode */
  .leaflet-map.hide-pin-names .venue-marker {{
    min-width: 24px;
    height: 24px;
    padding: 0 4px;
    border-radius: 999px;
    justify-content: center;
    gap: 0;
  }}
  .leaflet-map.hide-pin-names .venue-marker .pin-name {{
    display: none !important;
  }}
  .leaflet-map.hide-pin-names .venue-marker .pin-count {{
    background: transparent;
    color: var(--accent);
    padding: 0;
    font-size: 11px;
    font-weight: 800;
  }}
  .leaflet-map.hide-pin-names .venue-marker:hover .pin-count,
  .leaflet-map.hide-pin-names .venue-marker.highlighted .pin-count {{
    color: #0c0e14;
  }}
  .venue-map-jump {{
    background: none;
    border: none;
    cursor: pointer;
    font-size: 12px;
    padding: 0 2px;
    line-height: 1;
    opacity: 0.75;
    transition: transform 0.12s ease, opacity 0.12s ease;
    display: inline-block;
    vertical-align: middle;
  }}
  .venue-map-jump:hover {{
    opacity: 1;
    transform: scale(1.3);
  }}

  /* Dark theme Leaflet Popups */
  .leaflet-popup-content-wrapper, .leaflet-popup-tip {{
    background: #151822 !important;
    color: #eef1f8 !important;
    border: 1px solid rgba(255, 255, 255, 0.15) !important;
    box-shadow: 0 16px 36px rgba(0, 0, 0, 0.85) !important;
    border-radius: 12px !important;
  }}
  .leaflet-popup-content {{
    margin: 12px 14px !important;
    line-height: 1.4 !important;
    font-family: inherit !important;
  }}
  .leaflet-container a.leaflet-popup-close-button {{
    color: var(--muted) !important;
    padding: 8px 10px !important;
  }}
  .leaflet-container a.leaflet-popup-close-button:hover {{
    color: #fff !important;
  }}
  .map-popup {{
    min-width: 220px;
    max-width: 280px;
  }}
  .popup-head {{
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid var(--border);
  }}
  .popup-head strong {{
    font-size: 13px;
    color: #fff;
  }}
  .popup-neighborhood {{
    font-size: 12px;
    color: var(--accent);
    font-weight: 500;
  }}
  .popup-events {{
    display: flex;
    flex-direction: column;
    gap: 6px;
    max-height: 220px;
    overflow-y: auto;
  }}
  .popup-event-item {{
    font-size: 12px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 4px 6px;
    border-radius: 6px;
    background: rgba(255, 255, 255, 0.03);
  }}
  .popup-time {{
    font-size: 12px;
    color: var(--muted);
  }}
  .popup-title {{
    color: var(--fg);
    text-decoration: none;
    font-weight: 500;
  }}
  .popup-title:hover {{
    color: var(--accent);
    text-decoration: underline;
  }}
  .popup-price {{
    font-size: 12px;
    color: var(--muted);
  }}
  .popup-price.free {{
    color: var(--green);
    font-weight: 600;
  }}
  .popup-more {{
    font-size: 12px;
    color: var(--muted);
    text-align: center;
    padding: 4px 0 2px;
  }}
  .popup-foot {{
    margin-top: 8px;
    padding-top: 6px;
    border-top: 1px solid var(--border);
    text-align: right;
  }}
  .popup-dir-link {{
    font-size: 12px;
    color: var(--accent);
    text-decoration: none;
  }}
  .popup-dir-link:hover {{
    text-decoration: underline;
  }}

  /* Slide-down venue card below map */
  .map-venue-card {{
    background: rgba(255, 255, 255, 0.02);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 12px 14px;
  }}
  .map-venue-card-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid var(--border);
  }}
  .map-venue-card-head h3 {{
    margin: 0;
    font-size: 15px;
    color: #fff;
  }}
  .panel-sub {{
    margin: 2px 0 0;
    font-size: 12px;
    color: var(--muted);
  }}
  .panel-close {{
    background: none;
    border: none;
    color: var(--muted);
    font-size: 16px;
    cursor: pointer;
    padding: 2px 6px;
    line-height: 1;
  }}
  .panel-close:hover {{
    color: #fff;
  }}
  .panel-events {{
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
    max-height: 240px;
    overflow-y: auto;
  }}
  .ongoing {{ margin-top: 4px; }}
  .ongoing h2 {{ margin: 0 0 4px; font-size: 15px; font-weight: 600; display:flex; align-items:center; gap:8px; color: var(--fg); }}
  .ongoing .hint {{ margin: 0 0 10px; color: var(--muted); font-size: 12px; }}
  .ongoing ul {{ list-style: none; padding: 14px 18px; margin: 0; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-md); max-height: 420px; overflow-y: auto; }}
  .ongoing .event {{ padding: 8px 12px; }}
  footer {{ max-width: 1320px; margin: 0 auto; padding: 0 24px 32px; color: var(--muted); font-size: 12px; text-align: center; }}
  .seo-directory {{ margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--border); line-height: 1.9; }}
  .seo-directory h2 {{ font-size: 12px; margin: 0 0 6px; color: var(--fg); }}
  .seo-directory p {{ margin: 0 auto; max-width: 980px; }}
  .seo-directory a {{ color: var(--muted); text-decoration: none; display: inline-block; max-width: 100%; }}
  .seo-directory a:hover {{ color: var(--accent); text-decoration: underline; }}

  /* Mobile Responsive */
  .mobile-filter-bar {{ display: none; }}
  .mobile-filter-close {{ display: none; }}
  @media (max-width: 1100px) {{
    .layout {{ grid-template-columns: 240px minmax(0, 1fr); }}
    aside.useful {{ position: static; grid-column: 1 / -1; max-height: none; }}
  }}
  @media (max-width: 860px) {{
    .banner-title {{ font-size: 28px; }}
    .banner {{ min-height: 240px; background-position: 70% 88%; padding: 76px 16px 16px; width: 100%; max-width: 100vw; }}
    .banner-meta-pill {{
      border-radius: var(--radius-md);
      font-size: 12px;
      padding: 6px 12px;
      gap: 6px 10px;
      max-width: 100%;
    }}
    .view-switch-bar {{
      flex-wrap: wrap;
      gap: 8px;
      padding: 6px 8px;
    }}
    .view-toggle {{
      flex: 1 1 auto;
      min-width: 0;
    }}
    .view-btn {{
      padding: 5px 10px;
      font-size: 12px;
      white-space: nowrap;
      flex: 1 1 auto;
      justify-content: center;
    }}
    .view-actions {{
      gap: 6px;
      margin-left: auto;
    }}
    .map-toggle-btn,
    .simple-view-btn {{
      padding: 5px 11px;
      font-size: 12px;
      min-width: 0;
      white-space: nowrap;
    }}
    .layout {{
      grid-template-columns: minmax(0, 1fr);
      padding: 8px 6px;
      gap: 10px;
      width: 100%;
      max-width: 100vw;
      box-sizing: border-box;
      overflow-x: hidden;
      overflow-x: clip;
    }}
    .mobile-filter-bar {{ display: block; margin-bottom: 8px; }}
    .mobile-filter-btn {{
      width: 100%;
      background: var(--card);
      border: 1px solid var(--border);
      color: var(--fg);
      padding: 10px 14px;
      border-radius: var(--radius-md);
      font-size: 13px;
      font-weight: 600;
      display: flex;
      align-items: center;
      justify-content: space-between;
      cursor: pointer;
      font-family: inherit;
    }}
    aside.filters {{ display: none; }}
    aside.filters.mobile-open {{
      display: flex;
      position: fixed;
      inset: 0;
      z-index: 999;
      background: var(--bg);
      padding: 20px;
      max-height: 100vh;
      overflow-y: auto;
    }}
    .mobile-filter-close {{
      display: block;
      background: var(--accent);
      color: #0c0e14;
      border: none;
      padding: 10px;
      border-radius: var(--radius-sm);
      font-weight: 700;
      font-size: 14px;
      cursor: pointer;
      font-family: inherit;
      margin-bottom: 12px;
    }}
    .location-chips-bar {{
      padding: 6px 10px;
      gap: 6px;
    }}
    .loc-chip {{
      padding: 5px 12px;
      font-size: 12px;
    }}
    .subarea-chips-bar {{
      padding: 5px 8px;
      gap: 5px;
    }}
    .sub-chip {{
      padding: 3px 9px;
      font-size: 12px;
    }}
    .chip {{
      flex-shrink: 0;
      padding: 5px 12px;
      font-size: 12px;
    }}

    .week-nav {{
      justify-content: space-between;
      gap: 4px;
      padding: 8px 8px;
      flex-wrap: wrap;
    }}
    .week-nav button {{
      padding: 4px 7px;
      font-size: 12px;
      white-space: nowrap;
      flex-shrink: 0;
    }}
    #week-label, #week-label-b {{
      min-width: 0;
      width: 100%;
      flex-basis: 100%;
      order: -1;
      margin-bottom: 4px;
      font-size: 12px;
      text-align: center;
    }}

    .bucket {{
      border-left: none;
      padding: 0;
    }}
    .bucket-head {{
      gap: 6px;
      padding: 4px 4px 4px 8px;
      border-left: 3px solid var(--accent);
      margin-bottom: 6px;
    }}
    .event {{
      position: relative;
      display: flex;
      flex-direction: column;
      gap: 2px;
      padding: 8px 34px 8px 10px;
      border-left: 3px solid var(--accent);
      margin-bottom: 5px;
    }}
    .when {{
      font-size: 12px;
      font-weight: 600;
      color: var(--accent);
      padding-top: 0;
      line-height: 1.25;
      display: flex;
      align-items: baseline;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .when-alt {{
      display: inline;
      font-size: 12px;
    }}
    .what {{
      min-width: 0;
      overflow-wrap: break-word;
      word-break: break-word;
    }}
    .what .star-btn {{
      position: absolute;
      top: 6px;
      right: 4px;
      margin: 0;
      padding: 4px 6px;
    }}
    .cat-pill {{
      font-size: 12px;
      padding: 1px 5px;
    }}
    .venue-tag {{
      font-size: 12px;
      gap: 4px;
    }}
    .cal-links {{
      margin-left: 0;
      margin-top: 2px;
    }}
    .day {{
      padding: 10px 8px 8px;
    }}
    .day h2 {{
      font-size: 15px;
    }}
    aside.useful {{
      grid-column: 1 / -1;
      width: 100%;
      max-width: 100%;
      box-sizing: border-box;
    }}
    .leaflet-map {{
      height: 380px;
    }}
    .map-header {{
      flex-direction: column;
      align-items: flex-start;
      gap: 6px;
    }}
    /* Mobile: Default to compact numbers-only pins to prevent clutter */
    .venue-marker {{
      min-width: 24px;
      height: 24px;
      padding: 0 4px;
      border-radius: 999px;
      justify-content: center;
      gap: 0;
    }}
    .venue-marker .pin-name {{
      display: none;
    }}
    .venue-marker .pin-count {{
      background: transparent;
      color: var(--accent);
      padding: 0;
      font-size: 11px;
      font-weight: 800;
    }}
    .venue-marker:hover .pin-count,
    .venue-marker.highlighted .pin-count {{
      color: #0c0e14;
    }}
    /* Mobile: If user toggles names on */
    .leaflet-map.show-pin-names-mobile .venue-marker {{
      min-width: auto;
      height: auto;
      padding: 3px 8px;
      border-radius: 999px;
      gap: 5px;
    }}
    .leaflet-map.show-pin-names-mobile .venue-marker .pin-name {{
      display: inline !important;
    }}
    .leaflet-map.show-pin-names-mobile .venue-marker .pin-count {{
      background: var(--accent);
      color: #0c0e14;
      padding: 1px 6px;
    }}
  }}

  /* Community Badge */
  .badge-community {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 7px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    background: rgba(93, 155, 255, 0.15);
    border: 1px solid rgba(93, 155, 255, 0.3);
    color: #5d9bff;
    vertical-align: middle;
  }}

  /* Meetup Source Badge */
  .badge-meetup {{
    display: inline-flex;
    align-items: center;
    margin-left: 6px;
    padding: 1px 6px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.03em;
    background: rgba(246, 64, 96, 0.14);
    border: 1px solid rgba(246, 64, 96, 0.32);
    color: #f65873;
    vertical-align: middle;
  }}
  [data-theme="light"] .badge-meetup {{
    background: rgba(225, 29, 72, 0.09);
    border-color: rgba(225, 29, 72, 0.28);
    color: #be123c;
  }}

  .footer-pwa-btn {{ background: none; border: none; color: inherit; font: inherit; text-decoration: underline; cursor: pointer; padding: 0; }}
  .star-btn {{
    background: none;
    border: none;
    color: var(--muted);
    cursor: pointer;
    font-size: 15px;
    line-height: 1;
    padding: 0 6px 0 0;
    vertical-align: baseline;
  }}
  .star-btn:hover {{ color: #ffd866; }}
  .star-btn.starred {{ color: #ffd866; text-shadow: 0 0 8px rgba(255, 216, 102, 0.45); }}
  @media (pointer: coarse) {{
    .star-btn {{ font-size: 18px; padding: 8px 10px 8px 2px; }}
  }}
  .schedule-bar {{
    position: fixed;
    left: 50%;
    transform: translateX(-50%);
    bottom: calc(14px + env(safe-area-inset-bottom, 0px));
    z-index: 9000;
    display: flex;
    gap: 4px;
    padding: 4px;
    background: var(--card);
    border: 1px solid var(--border-hover, var(--border));
    border-radius: 999px;
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
    max-width: calc(100vw - 32px);
  }}
  .schedule-bar button {{
    border: 0;
    border-radius: 999px;
    padding: 8px 14px;
    font: inherit;
    font-size: 13px;
    font-weight: 700;
    cursor: pointer;
    white-space: nowrap;
  }}
  .schedule-bar-view {{ background: transparent; color: var(--fg); }}
  .schedule-bar-view[aria-pressed="true"] {{ background: rgba(127, 127, 127, 0.18); }}
  .schedule-bar-share {{ background: var(--accent); color: #0c0e14; }}
  .schedule-bar button:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  .schedule-share-card {{ max-width: 460px; display: grid; gap: 8px; }}
  .schedule-share-label {{ font-size: 13px; font-weight: 600; color: var(--muted); margin-top: 6px; }}
  .schedule-share-card input {{
    width: 100%;
    box-sizing: border-box;
    padding: 9px 10px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: rgba(127, 127, 127, 0.1);
    color: var(--fg);
    font: inherit;
    font-size: 14px;
  }}
  .schedule-share-actions {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 10px; }}
  .schedule-share-copy, .schedule-share-send {{
    border: 0;
    border-radius: var(--radius-sm);
    padding: 9px 16px;
    font: inherit;
    font-weight: 700;
    cursor: pointer;
  }}
  .schedule-share-copy {{ background: var(--accent); color: #0c0e14; }}
  .schedule-share-send {{ background: rgba(127, 127, 127, 0.18); color: var(--fg); }}
  .schedule-share-open {{ color: var(--accent); font-size: 14px; }}
  .modal-overlay {{
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background: rgba(6, 8, 12, 0.78);
    z-index: 99999;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
    overflow-y: auto;
    animation: modalFadeIn 0.2s ease-out;
  }}
  @keyframes modalFadeIn {{
    from {{ opacity: 0; }}
    to {{ opacity: 1; }}
  }}
  .modal-card {{
    background: #141722;
    border: 1px solid var(--border-hover);
    border-radius: var(--radius-lg);
    box-shadow: 0 24px 64px rgba(0, 0, 0, 0.7), 0 0 0 1px rgba(255, 255, 255, 0.05);
    width: 100%;
    max-width: 580px;
    max-height: 90vh;
    overflow-y: auto;
    padding: 28px 24px;
    position: relative;
    animation: modalCardPop 0.22s cubic-bezier(0.16, 1, 0.3, 1);
  }}
  @keyframes modalCardPop {{
    from {{ transform: scale(0.95) translateY(12px); opacity: 0; }}
    to {{ transform: scale(1) translateY(0); opacity: 1; }}
  }}
  .modal-header {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    margin-bottom: 16px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}
  .modal-tabs {{
    display: flex;
    gap: 6px;
    margin-bottom: 18px;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    padding: 4px;
  }}
  .modal-tab {{
    flex: 1;
    background: transparent;
    border: none;
    color: var(--muted);
    font-size: 13px;
    font-weight: 700;
    padding: 8px 12px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    font-family: inherit;
    transition: all 0.15s ease;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
  }}
  .modal-tab:hover {{
    color: #ffffff;
  }}
  .modal-tab.active {{
    background: var(--accent);
    color: #0c0e14;
    box-shadow: 0 2px 8px var(--accent-glow);
  }}
  .modal-title {{
    margin: 0;
    font-size: 20px;
    font-weight: 800;
    color: #ffffff;
    letter-spacing: -0.02em;
  }}
  .modal-sub {{
    margin: 6px 0 0;
    font-size: 13px;
    color: var(--muted);
    line-height: 1.4;
  }}
  .modal-close-btn {{
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid var(--border);
    color: var(--muted);
    font-size: 16px;
    width: 32px;
    height: 32px;
    border-radius: 50%;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    transition: all 0.15s ease;
    flex-shrink: 0;
  }}
  .modal-close-btn:hover {{
    background: rgba(255, 255, 255, 0.15);
    color: #ffffff;
  }}
  .modal-form {{
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .form-row {{
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}
  .form-grid-2 {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
  }}
  @media (max-width: 520px) {{
    .form-grid-2 {{
      grid-template-columns: 1fr;
    }}
  }}
  .form-label {{
    font-size: 12px;
    font-weight: 700;
    color: #c9d1d9;
    letter-spacing: 0.02em;
  }}
  .form-label .req {{
    color: #e05a6b;
  }}
  .form-label .hint {{
    font-weight: 400;
    color: var(--muted);
  }}
  .form-input, .form-select, .form-textarea {{
    width: 100%;
    box-sizing: border-box;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 9px 12px;
    color: #ffffff;
    font-size: 13px;
    font-family: inherit;
    transition: border-color 0.15s ease, background 0.15s ease;
  }}
  .form-input:focus, .form-select:focus, .form-textarea:focus {{
    outline: none;
    border-color: var(--accent);
    background: rgba(93, 155, 255, 0.08);
  }}
  .form-select option {{
    background: #151822;
    color: #ffffff;
  }}
  .price-input-row {{
    display: flex;
    gap: 8px;
    align-items: center;
  }}
  .btn-pill-free {{
    background: rgba(74, 222, 128, 0.14);
    border: 1px solid rgba(74, 222, 128, 0.35);
    color: #4ade80;
    font-weight: 700;
    font-size: 12px;
    padding: 8px 12px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    white-space: nowrap;
    transition: all 0.15s ease;
  }}
  .btn-pill-free:hover {{
    background: rgba(74, 222, 128, 0.25);
  }}
  .form-status {{
    padding: 10px 14px;
    border-radius: var(--radius-sm);
    font-size: 13px;
    font-weight: 600;
    line-height: 1.4;
  }}
  .form-status.success {{
    background: rgba(74, 222, 128, 0.15);
    border: 1px solid rgba(74, 222, 128, 0.4);
    color: #4ade80;
  }}
  .form-status.error {{
    background: rgba(224, 90, 107, 0.15);
    border: 1px solid rgba(224, 90, 107, 0.4);
    color: #ff7b8b;
  }}
  .form-actions {{
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 10px;
    margin-top: 8px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }}
  .btn-cancel {{
    background: transparent;
    border: 1px solid var(--border);
    color: var(--muted);
    font-weight: 600;
    font-size: 13px;
    padding: 9px 16px;
    border-radius: var(--radius-sm);
    cursor: pointer;
  }}
  .btn-cancel:hover {{
    color: #ffffff;
    border-color: var(--border-hover);
  }}
  .btn-primary-submit {{
    background: linear-gradient(135deg, #5d9bff 0%, #3b82f6 100%);
    border: none;
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    padding: 10px 20px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    box-shadow: 0 4px 14px rgba(59, 130, 246, 0.35);
    transition: all 0.15s ease;
  }}
  .btn-primary-submit:hover {{
    box-shadow: 0 6px 20px rgba(59, 130, 246, 0.5);
    filter: brightness(1.08);
  }}
  .form-footer-note {{
    font-size: 12px;
    color: var(--muted);
    text-align: center;
    margin-top: 4px;
  }}
  /* ---- Visual themes (ported from Boston events) ---- */
  .banner-theme-slot {{
    position: absolute;
    top: 14px;
    right: 16px;
    z-index: 5;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 8px;
  }}
  .theme-toggle-wrap {{
    display: inline-flex;
    align-items: center;
    background: rgba(15, 18, 25, 0.9);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 999px;
    padding: 2px;
    margin-left: auto;
  }}
  .theme-toggle-label {{
    display: none;
  }}
  .theme-toggle-pills {{
    display: inline-flex;
    gap: 1px;
    background: transparent;
    border-radius: 999px;
    padding: 0;
  }}
  .theme-pill-btn {{
    border: none;
    background: transparent;
    color: var(--muted);
    font-size: 12px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 999px;
    cursor: pointer;
    transition: all 0.15s ease;
    font-family: inherit;
    line-height: 1.35;
  }}
  .theme-pill-btn:hover {{
    color: #fff;
  }}
  .theme-pill-btn.active {{
    background: #f4f5f8;
    color: #0c0e14;
    font-weight: 700;
    box-shadow: 0 1px 4px rgba(0,0,0,0.3);
  }}
  .theme-pill-holiday {{ display: inline-flex; align-items: center; gap: 5px; font-weight: 700; color: #fff; }}
  .theme-pill-holiday[hidden] {{ display: none !important; }}
  .holiday-pill-label {{ font-size: 12px; letter-spacing: 0.01em; white-space: nowrap; }}
  @media (max-width: 520px) {{
    .holiday-pill-label {{ display: none; }}
    /* 28x19 pills were too small to tap reliably; keep them near a 32px touch target. */
    .theme-pill-btn {{ padding: 6px 8px; font-size: 13px; min-width: 32px; }}
  }}

  [data-theme="light"] {{
    color-scheme: light;
    --bg: #f5f6fa;
    --card: #ffffff;
    --card-hover: #f0f2f8;
    --fg: #161a24;
    --muted: #5b6475;
    --accent: #2563eb;
    --accent-glow: rgba(37, 99, 235, 0.16);
    --border: rgba(15, 23, 42, 0.11);
    --border-hover: rgba(15, 23, 42, 0.24);
    --green: #15803d;
    --green-bg: rgba(22, 163, 74, 0.10);
    --green-border: rgba(22, 163, 74, 0.35);
    --warn: #c2410c;
  }}
  [data-theme="indie"] {{
    --bg: #0e1014;
    --card: #15181e;
    --card-hover: #1c2028;
    --fg: #f4f5f8;
    --muted: #8c93a4;
    --accent: #e2a85a;
    --accent-glow: transparent;
    --border: rgba(255, 255, 255, 0.08);
    --border-hover: rgba(255, 255, 255, 0.16);
    --green: #48bb78;
    --green-bg: rgba(72, 187, 120, 0.12);
    --green-border: rgba(72, 187, 120, 0.25);
    --warn: #e07a5f;
    --radius-lg: 10px;
    --radius-md: 6px;
    --radius-sm: 4px;
  }}
  [data-theme="anime"] {{
    --bg: #0d0a1c;
    --card: #17122e;
    --card-hover: #211a42;
    --fg: #f5f0ff;
    --muted: #a49abf;
    --accent: #ff4b93;
    --accent-glow: rgba(255, 75, 147, 0.4);
    --border: rgba(255, 107, 181, 0.22);
    --border-hover: rgba(0, 240, 255, 0.45);
    --green: #00f0ff;
    --green-bg: rgba(0, 240, 255, 0.14);
    --green-border: rgba(0, 240, 255, 0.38);
    --warn: #ff758f;
    --radius-lg: 18px;
    --radius-md: 12px;
    --radius-sm: 8px;
  }}
  [data-theme="indie"] .dist-badge {{
    background: rgba(56, 189, 248, 0.12);
    color: #38bdf8;
    border-color: rgba(56, 189, 248, 0.3);
  }}
  [data-theme="anime"] .dist-badge {{
    background: rgba(255, 75, 147, 0.15);
    color: #ff79c6;
    border-color: rgba(255, 75, 147, 0.35);
  }}
  [data-theme="halloween"] .dist-badge {{
    background: rgba(255, 121, 63, 0.18);
    color: #ff9f43;
    border-color: rgba(255, 121, 63, 0.4);
    box-shadow: 0 0 8px rgba(255, 121, 63, 0.2);
  }}
  [data-theme="anime"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #ff4b93 0%, #a855f7 100%);
    color: #ffffff;
    box-shadow: 0 0 10px rgba(255, 75, 147, 0.5);
  }}
  [data-theme="halloween"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #ff793f 0%, #ff4757 100%);
    color: #ffffff;
    box-shadow: 0 0 10px rgba(255, 121, 63, 0.5);
  }}
  [data-theme="election"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #2563eb 0%, #dc2626 100%);
    color: #ffffff;
    box-shadow: 0 0 10px rgba(37, 99, 235, 0.5);
  }}
  [data-theme="veterans"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #d4af37 0%, #1e3a8a 100%);
    color: #ffffff;
    box-shadow: 0 0 10px rgba(212, 175, 55, 0.5);
  }}
  [data-theme="thanksgiving"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #ea580c 0%, #be123c 100%);
    color: #ffffff;
    box-shadow: 0 0 10px rgba(234, 88, 12, 0.5);
  }}
  [data-theme="blackfriday"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #facc15 0%, #eab308 100%);
    color: #000000;
    box-shadow: 0 0 10px rgba(250, 204, 21, 0.5);
  }}
  [data-theme="cybermonday"] .theme-pill-btn.active {{
    background: linear-gradient(135deg, #06b6d4 0%, #9333ea 100%);
    color: #ffffff;
    box-shadow: 0 0 10px rgba(6, 182, 212, 0.5);
  }}
  [data-theme="indie"] .chip-icon,
  [data-theme="indie"] .live-pulse {{
    display: none !important;
  }}
  [data-theme="indie"] .banner {{
    background-color: #0b0d11;
    background-image:
      linear-gradient(90deg, rgba(11, 13, 17, 0.65) 0%, rgba(11, 13, 17, 0.24) 45%, rgba(11, 13, 17, 0.0) 72%),
      linear-gradient(180deg, rgba(11, 13, 17, 0.14) 0%, rgba(11, 13, 17, 0.18) 52%, rgba(11, 13, 17, 0.88) 100%),
      url('{banner_src}');
    background-size: cover;
    background-position: center 90%;
    min-height: 300px;
    padding: 34px 24px 26px;
  }}
  [data-theme="indie"] .banner-top-tag {{
    color: #cbd5e1;
    font-size: 12px;
    letter-spacing: 0.16em;
    font-weight: 650;
    text-shadow: none;
  }}
  [data-theme="indie"] .banner-title {{
    font-size: 42px;
    letter-spacing: -0.04em;
    font-weight: 850;
  }}
  [data-theme="indie"] .banner-meta-pill {{
    background: rgba(18, 21, 28, 0.88);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 8px;
    padding: 6px 14px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.4);
  }}
  [data-theme="indie"] .pill-submit-btn {{
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.2);
    color: #f4f5f8;
    box-shadow: none;
    border-radius: 6px;
    font-weight: 600;
    padding: 4px 11px;
  }}
  [data-theme="indie"] .pill-submit-btn:hover {{
    background: rgba(255, 255, 255, 0.16);
    border-color: rgba(255, 255, 255, 0.35);
    transform: none;
    filter: none;
    box-shadow: none;
  }}
  [data-theme="indie"] .chip,
  [data-theme="indie"] .loc-chip,
  [data-theme="indie"] .genre-chip,
  [data-theme="indie"] .transit-chip,
  [data-theme="indie"] .sub-chip {{
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.01em;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.08);
    padding: 6px 13px;
  }}
  [data-theme="indie"] .chip.active,
  [data-theme="indie"] .loc-chip.active,
  [data-theme="indie"] .genre-chip.active,
  [data-theme="indie"] .sub-chip.active {{
    background: rgba(226, 168, 90, 0.14);
    border-color: #e2a85a;
    color: #f6c888;
    font-weight: 600;
  }}
  [data-theme="indie"] .chip:hover,
  [data-theme="indie"] .loc-chip:hover,
  [data-theme="indie"] .genre-chip:hover,
  [data-theme="indie"] .transit-chip:hover,
  [data-theme="indie"] .sub-chip:hover {{
    background: rgba(255, 255, 255, 0.07);
    border-color: rgba(255, 255, 255, 0.18);
    color: #fff;
  }}
  [data-theme="indie"] .day {{
    border-radius: 8px;
    padding: 16px 18px 14px;
    background: var(--card);
  }}
  [data-theme="indie"] .day h2 {{
    font-size: 16px;
    font-weight: 700;
    letter-spacing: -0.01em;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    padding-bottom: 8px;
    margin-bottom: 12px;
  }}
  [data-theme="indie"] .event {{
    padding: 9px 12px;
    border-radius: 4px;
    background: transparent;
    border: 1px solid transparent;
    border-bottom: 1px solid rgba(255, 255, 255, 0.04);
    margin-bottom: 2px;
  }}
  [data-theme="indie"] .event:hover {{
    background: rgba(255, 255, 255, 0.035);
    border-color: rgba(255, 255, 255, 0.08);
    box-shadow: none;
  }}
  [data-theme="indie"] .event .when {{
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    color: #9aa1b2;
    font-weight: 500;
  }}
  [data-theme="indie"] .event .what a {{
    color: #f4f5f8;
    font-weight: 600;
  }}
  [data-theme="indie"] .event .what a:hover {{
    color: #e2a85a;
    text-decoration: underline;
  }}
  [data-theme="indie"] .cat-pill {{
    font-size: 12px;
    font-weight: 600;
    border-radius: 3px;
    padding: 2px 6px;
    background: rgba(255, 255, 255, 0.05) !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    color: #b5bcc9 !important;
  }}
  [data-theme="indie"] .cal-btn {{
    border-radius: 4px;
    font-size: 12px;
    padding: 1px 7px;
    border: 1px solid rgba(255, 255, 255, 0.12);
    background: transparent;
    color: var(--muted);
  }}
  [data-theme="indie"] .cal-btn:hover {{
    background: rgba(255, 255, 255, 0.08);
    color: #fff;
    border-color: rgba(255, 255, 255, 0.25);
  }}
  [data-theme="indie"] .view-toggle {{
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 6px;
    padding: 2px;
  }}
  [data-theme="indie"] .view-btn {{
    border-radius: 4px;
    font-size: 12px;
    font-weight: 500;
    padding: 5px 12px;
  }}
  [data-theme="indie"] .view-btn.active {{
    background: rgba(255, 255, 255, 0.1);
    color: #fff;
    box-shadow: none;
  }}
  [data-theme="indie"] .share-filter-btn {{
    border-radius: 6px;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
    font-size: 12px;
  }}
  [data-theme="indie"] .past-events-banner {{
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 6px;
    box-shadow: none;
    color: var(--muted);
  }}
  [data-theme="indie"] .past-banner-badge {{
    background: rgba(255, 255, 255, 0.08);
    color: #e2a85a;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    border-radius: 3px;
    padding: 2px 7px;
  }}
  [data-theme="indie"] .past-banner-btn {{
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.15);
    border-radius: 4px;
    color: #eef1f8;
    font-weight: 500;
  }}
  [data-theme="indie"] .past-banner-btn:hover {{
    background: rgba(255, 255, 255, 0.12);
  }}
  [data-theme="indie"] .indie-jump-label {{
    display: inline-block;
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 3px;
    padding: 1px 5px;
    line-height: 1.2;
    vertical-align: middle;
  }}
  [data-theme="indie"] .venue-map-jump:hover .indie-jump-label {{
    color: #fff;
    border-color: rgba(255, 255, 255, 0.3);
  }}
  [data-theme="anime"] .banner {{
    background-color: #110d28;
    background-image:
      linear-gradient(90deg, rgba(24, 14, 52, 0.62) 0%, rgba(18, 12, 40, 0.24) 45%, rgba(18, 12, 40, 0.0) 72%),
      linear-gradient(180deg, rgba(30, 15, 60, 0.20) 0%, rgba(18, 12, 40, 0.22) 52%, rgba(13, 10, 28, 0.90) 100%),
      url('{banner_src}');
    background-size: cover;
    background-position: center 90%;
    border-bottom: 2px solid rgba(255, 75, 147, 0.3);
    box-shadow: 0 4px 30px rgba(168, 85, 247, 0.18);
  }}
  [data-theme="anime"] .banner-top-tag {{
    color: #00f0ff;
    text-shadow: 0 0 12px rgba(0, 240, 255, 0.7);
    letter-spacing: 0.18em;
    font-weight: 700;
  }}
  [data-theme="anime"] .banner-title {{
    background: linear-gradient(135deg, #ffffff 20%, #ff79c6 60%, #00f0ff 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 25px rgba(255, 75, 147, 0.35));
    letter-spacing: -0.02em;
  }}
  [data-theme="anime"] .banner-meta-pill {{
    background: rgba(28, 20, 56, 0.85);
    border: 1px solid rgba(255, 107, 181, 0.35);
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.4), 0 0 18px rgba(255, 75, 147, 0.22);
    border-radius: 999px;
  }}
  [data-theme="anime"] .pill-submit-btn {{
    background: linear-gradient(135deg, #ff4b93 0%, #9333ea 100%);
    border: 1px solid rgba(255, 255, 255, 0.3);
    color: #fff;
    box-shadow: 0 0 12px rgba(255, 75, 147, 0.45);
    font-weight: 700;
    border-radius: 999px;
  }}
  [data-theme="anime"] .pill-submit-btn:hover {{
    filter: brightness(1.2);
    box-shadow: 0 0 20px rgba(255, 75, 147, 0.7);
    transform: translateY(-1px) scale(1.02);
  }}
  [data-theme="anime"] .live-pulse {{
    background: #00f0ff;
    box-shadow: 0 0 10px #00f0ff, 0 0 20px #00f0ff;
  }}
  [data-theme="anime"] .chip,
  [data-theme="anime"] .loc-chip,
  [data-theme="anime"] .genre-chip,
  [data-theme="anime"] .transit-chip,
  [data-theme="anime"] .sub-chip {{
    border-radius: 999px;
    background: rgba(30, 22, 60, 0.65);
    border: 1px solid rgba(255, 107, 181, 0.22);
    color: #d1c7e8;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    transition: all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1);
  }}
  [data-theme="anime"] .chip:hover,
  [data-theme="anime"] .loc-chip:hover,
  [data-theme="anime"] .genre-chip:hover,
  [data-theme="anime"] .transit-chip:hover,
  [data-theme="anime"] .sub-chip:hover {{
    border-color: #00f0ff;
    color: #fff;
    box-shadow: 0 0 12px rgba(0, 240, 255, 0.4);
    transform: translateY(-2px);
  }}
  [data-theme="anime"] .chip.active,
  [data-theme="anime"] .loc-chip.active,
  [data-theme="anime"] .genre-chip.active,
  [data-theme="anime"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(255, 75, 147, 0.3) 0%, rgba(168, 85, 247, 0.3) 100%);
    border-color: #ff4b93;
    color: #fff;
    box-shadow: 0 0 14px rgba(255, 75, 147, 0.4);
    font-weight: 700;
  }}
  [data-theme="anime"] .day {{
    background: rgba(23, 18, 46, 0.7);
    border: 1px solid rgba(255, 107, 181, 0.18);
    box-shadow: 0 4px 24px rgba(0, 0, 0, 0.3);
    border-radius: var(--radius-lg);
  }}
  [data-theme="anime"] .day h2 {{
    color: #fce7f3;
    border-bottom: 1px solid rgba(255, 107, 181, 0.18);
  }}
  [data-theme="anime"] .day h2 .count {{
    background: rgba(255, 75, 147, 0.2);
    border: 1px solid rgba(255, 75, 147, 0.45);
    color: #ff85be;
    border-radius: 999px;
  }}
  [data-theme="anime"] .event {{
    background: rgba(30, 24, 62, 0.55);
    border: 1px solid rgba(255, 107, 181, 0.15);
    border-radius: var(--radius-md);
    transition: all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1);
  }}
  [data-theme="anime"] .event:hover {{
    background: rgba(42, 34, 88, 0.85);
    border-color: rgba(255, 75, 147, 0.5);
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35), 0 0 14px rgba(255, 75, 147, 0.3);
  }}
  [data-theme="anime"] .event .what a {{
    color: #f5f0ff;
  }}
  [data-theme="anime"] .event .what a:hover {{
    color: #00f0ff;
    text-shadow: 0 0 10px rgba(0, 240, 255, 0.6);
  }}
  [data-theme="anime"] .cat-pill {{
    border-radius: 999px;
    font-weight: 700;
    box-shadow: 0 0 8px rgba(0, 0, 0, 0.2);
  }}
  [data-theme="anime"] .star-btn:hover,
  [data-theme="anime"] .star-btn.starred {{
    color: #ff4b93;
    text-shadow: 0 0 12px rgba(255, 75, 147, 0.8);
  }}
  [data-theme="anime"] .view-toggle {{
    border-radius: 999px;
    background: rgba(30, 22, 60, 0.65);
    border: 1px solid rgba(255, 107, 181, 0.25);
    padding: 3px;
  }}
  [data-theme="anime"] .view-btn {{
    border-radius: 999px;
  }}
  [data-theme="anime"] .view-btn.active {{
    background: linear-gradient(135deg, #ff4b93 0%, #9333ea 100%);
    color: #fff;
    box-shadow: 0 0 12px rgba(255, 75, 147, 0.45);
  }}
  [data-theme="anime"] .share-filter-btn {{
    border-radius: 999px;
    background: rgba(30, 22, 60, 0.65);
    border: 1px solid rgba(255, 107, 181, 0.25);
  }}
  [data-theme="halloween"] {{
    --bg: #09050e;
    --card: #130a1c;
    --card-hover: #1c1028;
    --fg: #fffcf6;
    --muted: #a395b5;
    --accent: #ff793f;
    --accent-glow: rgba(255, 121, 63, 0.35);
    --border: rgba(255, 121, 63, 0.22);
    --border-hover: rgba(255, 121, 63, 0.45);
    --green: #00d2d3;
    --green-bg: rgba(0, 210, 211, 0.14);
    --green-border: rgba(0, 210, 211, 0.35);
    --warn: #ff9f43;
    --radius-lg: 16px;
    --radius-md: 10px;
    --radius-sm: 6px;
  }}
  [data-theme="halloween"] body {{
    background-color: var(--bg);
    background-image:
      radial-gradient(ellipse 80% 50% at 50% -10%, rgba(255, 121, 63, 0.08) 0%, transparent 70%),
      radial-gradient(ellipse 60% 40% at 90% 40%, rgba(142, 68, 173, 0.06) 0%, transparent 60%);
    background-attachment: fixed;
    color: var(--fg);
  }}
  [data-theme="halloween"] .banner {{
    background-color: #0d0617;
    background-image:
      linear-gradient(180deg, rgba(13, 6, 23, 0.45) 0%, rgba(20, 9, 34, 0.75) 55%, rgba(9, 5, 14, 0.98) 100%);
    background-position: center 85%;
    background-size: cover;
    border-bottom: 2px solid rgba(255, 121, 63, 0.45);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.5), 0 0 20px rgba(255, 121, 63, 0.15);
  }}
  [data-theme="halloween"] .banner-top-tag {{
    color: #ff9f43;
    text-shadow: 0 0 14px rgba(255, 159, 67, 0.7);
    letter-spacing: 0.18em;
    font-weight: 800;
  }}
  [data-theme="halloween"] .live-pulse {{
    background: #ff793f;
    box-shadow: 0 0 10px #ff793f, 0 0 20px #ff793f;
  }}
  [data-theme="halloween"] .banner-title {{
    background: linear-gradient(135deg, #ffffff 15%, #ff9f43 55%, #ff5252 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 25px rgba(255, 121, 63, 0.4));
    letter-spacing: -0.02em;
  }}
  [data-theme="halloween"] .banner-meta-pill {{
    background: rgba(22, 11, 36, 0.88);
    border: 1px solid rgba(255, 121, 63, 0.4);
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.5), 0 0 16px rgba(255, 121, 63, 0.18);
    border-radius: 999px;
    backdrop-filter: blur(10px);
  }}
  [data-theme="halloween"] .pill-submit-btn {{
    background: linear-gradient(135deg, #ff4757 0%, #ff793f 60%, #f39c12 100%);
    border: 1px solid rgba(255, 255, 255, 0.35);
    color: #fff;
    box-shadow: 0 0 14px rgba(255, 121, 63, 0.5);
    font-weight: 800;
    border-radius: 999px;
  }}
  [data-theme="halloween"] .pill-submit-btn:hover {{
    filter: brightness(1.15);
    box-shadow: 0 0 22px rgba(255, 121, 63, 0.75);
    transform: translateY(-1px) scale(1.02);
  }}
  [data-theme="halloween"] .chip,
  [data-theme="halloween"] .loc-chip,
  [data-theme="halloween"] .genre-chip,
  [data-theme="halloween"] .transit-chip,
  [data-theme="halloween"] .sub-chip {{
    border-radius: 999px;
    background: rgba(26, 14, 42, 0.7);
    border: 1px solid rgba(255, 121, 63, 0.25);
    color: #d8cde8;
    backdrop-filter: blur(8px);
    transition: all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1);
  }}
  [data-theme="halloween"] .chip:hover,
  [data-theme="halloween"] .loc-chip:hover,
  [data-theme="halloween"] .genre-chip:hover,
  [data-theme="halloween"] .transit-chip:hover,
  [data-theme="halloween"] .sub-chip:hover {{
    border-color: #ff9f43;
    color: #ffffff;
    box-shadow: 0 0 14px rgba(255, 159, 67, 0.4);
    transform: translateY(-2px);
  }}
  [data-theme="halloween"] .chip.active,
  [data-theme="halloween"] .loc-chip.active,
  [data-theme="halloween"] .genre-chip.active,
  [data-theme="halloween"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(255, 121, 63, 0.4) 0%, rgba(224, 86, 253, 0.28) 100%);
    border-color: #ff793f;
    color: #ffeaa7;
    box-shadow: 0 0 14px rgba(255, 121, 63, 0.4);
    font-weight: 700;
  }}
  [data-theme="halloween"] .day {{
    background: rgba(19, 10, 31, 0.75);
    border: 1px solid rgba(255, 121, 63, 0.22);
    box-shadow: 0 4px 24px rgba(0, 0, 0, 0.4);
    border-radius: var(--radius-lg);
  }}
  [data-theme="halloween"] .day h2 {{
    color: #fff2df;
    border-bottom: 1px solid rgba(255, 121, 63, 0.22);
  }}
  [data-theme="halloween"] .day h2 .count {{
    background: rgba(255, 121, 63, 0.2);
    border: 1px solid rgba(255, 121, 63, 0.5);
    color: #ff9f43;
    border-radius: 999px;
  }}
  [data-theme="halloween"] .event {{
    background: rgba(26, 14, 42, 0.6);
    border: 1px solid rgba(255, 121, 63, 0.18);
    border-radius: var(--radius-md);
    transition: all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1);
  }}
  [data-theme="halloween"] .event:hover {{
    background: rgba(36, 20, 58, 0.9);
    border-color: rgba(255, 121, 63, 0.6);
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.4), 0 0 16px rgba(255, 121, 63, 0.3);
  }}
  [data-theme="halloween"] .event .what a {{
    color: #ffffff;
  }}
  [data-theme="halloween"] .event .what a:hover {{
    color: #ff9f43;
    text-shadow: 0 0 10px rgba(255, 159, 67, 0.6);
  }}
  [data-theme="halloween"] .filter-group {{
    background: rgba(19, 10, 31, 0.85);
    border: 1px solid rgba(255, 121, 63, 0.25);
  }}
  [data-theme="election"] {{
    --bg: #090d16;
    --card: #121826;
    --card-hover: #1b2438;
    --fg: #f1f5f9;
    --muted: #94a3b8;
    --accent: #3b82f6;
    --accent-glow: rgba(59, 130, 246, 0.35);
    --border: rgba(59, 130, 246, 0.22);
    --border-hover: rgba(59, 130, 246, 0.45);
    --green: #22c55e;
    --green-bg: rgba(34, 197, 94, 0.14);
    --green-border: rgba(34, 197, 94, 0.35);
    --warn: #ef4444;
    --radius-lg: 14px;
    --radius-md: 8px;
    --radius-sm: 5px;
  }}
  [data-theme="election"] body {{
    background-color: var(--bg);
    background-image:
      radial-gradient(ellipse 80% 50% at 20% -10%, rgba(59, 130, 246, 0.10) 0%, transparent 65%),
      radial-gradient(ellipse 70% 40% at 85% 20%, rgba(239, 68, 68, 0.08) 0%, transparent 60%);
    background-attachment: fixed;
  }}
  [data-theme="election"] .banner {{
    background-color: #0c1220;
    border-bottom: 2px solid rgba(59, 130, 246, 0.45);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.5), 0 0 20px rgba(59, 130, 246, 0.15);
  }}
  [data-theme="election"] .banner-top-tag {{
    color: #60a5fa;
    text-shadow: 0 0 12px rgba(96, 165, 250, 0.6);
  }}
  [data-theme="election"] .live-pulse {{
    background: #3b82f6;
    box-shadow: 0 0 10px #3b82f6, 0 0 20px #3b82f6;
  }}
  [data-theme="election"] .banner-title {{
    background: linear-gradient(135deg, #ffffff 15%, #93c5fd 60%, #fca5a5 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 20px rgba(59, 130, 246, 0.35));
  }}
  [data-theme="election"] .pill-submit-btn {{
    background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 50%, #dc2626 100%);
    color: #fff;
    box-shadow: 0 0 14px rgba(37, 99, 235, 0.45);
    border-radius: 999px;
  }}
  [data-theme="election"] .chip.active,
  [data-theme="election"] .loc-chip.active,
  [data-theme="election"] .genre-chip.active,
  [data-theme="election"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(37, 99, 235, 0.35) 0%, rgba(220, 38, 38, 0.25) 100%);
    border-color: #3b82f6;
    color: #ffffff;
    box-shadow: 0 0 12px rgba(59, 130, 246, 0.35);
  }}
  [data-theme="veterans"] {{
    --bg: #090d18;
    --card: #111a2e;
    --card-hover: #182542;
    --fg: #f8fafc;
    --muted: #94a3b8;
    --accent: #d4af37;
    --accent-glow: rgba(212, 175, 55, 0.35);
    --border: rgba(212, 175, 55, 0.25);
    --border-hover: rgba(212, 175, 55, 0.50);
    --green: #38bdf8;
    --green-bg: rgba(56, 189, 248, 0.14);
    --green-border: rgba(56, 189, 248, 0.35);
    --warn: #f59e0b;
    --radius-lg: 14px;
    --radius-md: 8px;
    --radius-sm: 5px;
  }}
  [data-theme="veterans"] body {{
    background-color: var(--bg);
    background-image:
      radial-gradient(ellipse 80% 50% at 50% -10%, rgba(212, 175, 55, 0.08) 0%, transparent 70%),
      radial-gradient(ellipse 60% 40% at 90% 40%, rgba(30, 58, 138, 0.16) 0%, transparent 60%);
    background-attachment: fixed;
  }}
  [data-theme="veterans"] .banner {{
    background-color: #0c1322;
    border-bottom: 2px solid rgba(212, 175, 55, 0.45);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.5), 0 0 20px rgba(212, 175, 55, 0.15);
  }}
  [data-theme="veterans"] .banner-top-tag {{
    color: #fbbf24;
    text-shadow: 0 0 12px rgba(251, 191, 36, 0.6);
  }}
  [data-theme="veterans"] .live-pulse {{
    background: #d4af37;
    box-shadow: 0 0 10px #d4af37, 0 0 20px #d4af37;
  }}
  [data-theme="veterans"] .banner-title {{
    background: linear-gradient(135deg, #ffffff 20%, #fde047 65%, #60a5fa 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 20px rgba(212, 175, 55, 0.35));
  }}
  [data-theme="veterans"] .pill-submit-btn {{
    background: linear-gradient(135deg, #b45309 0%, #d97706 50%, #1e3a8a 100%);
    color: #fff;
    box-shadow: 0 0 14px rgba(212, 175, 55, 0.45);
    border-radius: 999px;
  }}
  [data-theme="veterans"] .chip.active,
  [data-theme="veterans"] .loc-chip.active,
  [data-theme="veterans"] .genre-chip.active,
  [data-theme="veterans"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(212, 175, 55, 0.35) 0%, rgba(30, 58, 138, 0.35) 100%);
    border-color: #d4af37;
    color: #fef08a;
    box-shadow: 0 0 12px rgba(212, 175, 55, 0.35);
  }}
  [data-theme="thanksgiving"] {{
    --bg: #100b08;
    --card: #1a120c;
    --card-hover: #261b12;
    --fg: #fef7ed;
    --muted: #bfa094;
    --accent: #ea580c;
    --accent-glow: rgba(234, 88, 12, 0.35);
    --border: rgba(234, 88, 12, 0.22);
    --border-hover: rgba(234, 88, 12, 0.45);
    --green: #84cc16;
    --green-bg: rgba(132, 204, 22, 0.14);
    --green-border: rgba(132, 204, 22, 0.35);
    --warn: #f59e0b;
    --radius-lg: 16px;
    --radius-md: 10px;
    --radius-sm: 6px;
  }}
  [data-theme="thanksgiving"] body {{
    background-color: var(--bg);
    background-image:
      radial-gradient(ellipse 80% 50% at 50% -10%, rgba(234, 88, 12, 0.09) 0%, transparent 70%),
      radial-gradient(ellipse 60% 40% at 85% 35%, rgba(190, 18, 60, 0.07) 0%, transparent 60%);
    background-attachment: fixed;
  }}
  [data-theme="thanksgiving"] .banner {{
    background-color: #170f0a;
    border-bottom: 2px solid rgba(234, 88, 12, 0.45);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.5), 0 0 20px rgba(234, 88, 12, 0.15);
  }}
  [data-theme="thanksgiving"] .banner-top-tag {{
    color: #fb923c;
    text-shadow: 0 0 12px rgba(251, 146, 60, 0.6);
  }}
  [data-theme="thanksgiving"] .live-pulse {{
    background: #ea580c;
    box-shadow: 0 0 10px #ea580c, 0 0 20px #ea580c;
  }}
  [data-theme="thanksgiving"] .banner-title {{
    background: linear-gradient(135deg, #fffbeb 20%, #fb923c 60%, #e11d48 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 20px rgba(234, 88, 12, 0.35));
  }}
  [data-theme="thanksgiving"] .pill-submit-btn {{
    background: linear-gradient(135deg, #c2410c 0%, #ea580c 50%, #be123c 100%);
    color: #fff;
    box-shadow: 0 0 14px rgba(234, 88, 12, 0.5);
    border-radius: 999px;
  }}
  [data-theme="thanksgiving"] .chip.active,
  [data-theme="thanksgiving"] .loc-chip.active,
  [data-theme="thanksgiving"] .genre-chip.active,
  [data-theme="thanksgiving"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(234, 88, 12, 0.4) 0%, rgba(190, 18, 60, 0.3) 100%);
    border-color: #ea580c;
    color: #ffedd5;
    box-shadow: 0 0 12px rgba(234, 88, 12, 0.4);
  }}
  [data-theme="blackfriday"] {{
    --bg: #050608;
    --card: #0f1116;
    --card-hover: #181c24;
    --fg: #fafafa;
    --muted: #a1a1aa;
    --accent: #facc15;
    --accent-glow: rgba(250, 204, 21, 0.35);
    --border: rgba(250, 204, 21, 0.22);
    --border-hover: rgba(250, 204, 21, 0.45);
    --green: #22c55e;
    --green-bg: rgba(34, 197, 94, 0.14);
    --green-border: rgba(34, 197, 94, 0.35);
    --warn: #f97316;
    --radius-lg: 12px;
    --radius-md: 8px;
    --radius-sm: 4px;
  }}
  [data-theme="blackfriday"] body {{
    background-color: var(--bg);
    background-image:
      radial-gradient(ellipse 80% 50% at 50% -10%, rgba(250, 204, 21, 0.08) 0%, transparent 70%),
      radial-gradient(ellipse 60% 40% at 10% 40%, rgba(239, 68, 68, 0.06) 0%, transparent 60%);
    background-attachment: fixed;
  }}
  [data-theme="blackfriday"] .banner {{
    background-color: #07090f;
    border-bottom: 2px solid rgba(250, 204, 21, 0.5);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.6), 0 0 20px rgba(250, 204, 21, 0.2);
  }}
  [data-theme="blackfriday"] .banner-top-tag {{
    color: #facc15;
    text-shadow: 0 0 14px rgba(250, 204, 21, 0.7);
  }}
  [data-theme="blackfriday"] .live-pulse {{
    background: #facc15;
    box-shadow: 0 0 10px #facc15, 0 0 20px #facc15;
  }}
  [data-theme="blackfriday"] .banner-title {{
    background: linear-gradient(135deg, #ffffff 20%, #fde047 60%, #f97316 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 22px rgba(250, 204, 21, 0.4));
  }}
  [data-theme="blackfriday"] .pill-submit-btn {{
    background: linear-gradient(135deg, #ca8a04 0%, #eab308 50%, #dc2626 100%);
    color: #000;
    font-weight: 800;
    box-shadow: 0 0 16px rgba(250, 204, 21, 0.5);
    border-radius: 999px;
  }}
  [data-theme="blackfriday"] .chip.active,
  [data-theme="blackfriday"] .loc-chip.active,
  [data-theme="blackfriday"] .genre-chip.active,
  [data-theme="blackfriday"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(250, 204, 21, 0.35) 0%, rgba(249, 115, 22, 0.25) 100%);
    border-color: #facc15;
    color: #fef08a;
    box-shadow: 0 0 12px rgba(250, 204, 21, 0.35);
  }}
  [data-theme="cybermonday"] {{
    --bg: #050811;
    --card: #0c1222;
    --card-hover: #131c35;
    --fg: #f0fdf4;
    --muted: #7dd3fc;
    --accent: #06b6d4;
    --accent-glow: rgba(6, 182, 212, 0.45);
    --border: rgba(6, 182, 212, 0.25);
    --border-hover: rgba(6, 182, 212, 0.55);
    --green: #10b981;
    --green-bg: rgba(16, 185, 129, 0.14);
    --green-border: rgba(16, 185, 129, 0.35);
    --warn: #ec4899;
    --radius-lg: 14px;
    --radius-md: 8px;
    --radius-sm: 5px;
  }}
  [data-theme="cybermonday"] body {{
    background-color: var(--bg);
    background-image:
      radial-gradient(ellipse 80% 50% at 50% -10%, rgba(6, 182, 212, 0.12) 0%, transparent 70%),
      radial-gradient(ellipse 60% 40% at 85% 30%, rgba(168, 85, 247, 0.10) 0%, transparent 60%);
    background-attachment: fixed;
  }}
  [data-theme="cybermonday"] .banner {{
    background-color: #070e1c;
    border-bottom: 2px solid rgba(6, 182, 212, 0.5);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.6), 0 0 20px rgba(6, 182, 212, 0.2);
  }}
  [data-theme="cybermonday"] .banner-top-tag {{
    color: #22d3ee;
    text-shadow: 0 0 14px rgba(34, 211, 238, 0.7);
  }}
  [data-theme="cybermonday"] .live-pulse {{
    background: #06b6d4;
    box-shadow: 0 0 10px #06b6d4, 0 0 20px #06b6d4;
  }}
  [data-theme="cybermonday"] .banner-title {{
    background: linear-gradient(135deg, #ffffff 20%, #22d3ee 60%, #c084fc 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 0 20px rgba(6, 182, 212, 0.4));
  }}
  [data-theme="cybermonday"] .pill-submit-btn {{
    background: linear-gradient(135deg, #0891b2 0%, #06b6d4 50%, #9333ea 100%);
    color: #fff;
    box-shadow: 0 0 16px rgba(6, 182, 212, 0.5);
    border-radius: 999px;
  }}
  [data-theme="cybermonday"] .chip.active,
  [data-theme="cybermonday"] .loc-chip.active,
  [data-theme="cybermonday"] .genre-chip.active,
  [data-theme="cybermonday"] .sub-chip.active {{
    background: linear-gradient(135deg, rgba(6, 182, 212, 0.35) 0%, rgba(168, 85, 247, 0.25) 100%);
    border-color: #06b6d4;
    color: #cffafe;
    box-shadow: 0 0 12px rgba(6, 182, 212, 0.4);
  }}
  [data-theme="classic"] .theme-pill-btn.active {{
    background: var(--accent);
    color: #0c0e14;
  }}

  /* Holiday themes generated from holiday_themes.py: skyline colors, greeting, palettes */
  {holiday_theme_css()}

{ux_home.HOME_CSS}{ux_home.top_bar_css() if not cfg else ""}
  /* Light theme overrides (light_theme.py) */
{light_theme_css}
{clean_layout.CSS + picks_strip.CSS if clean else ''}</style>
</head>
<body>
  <a class="skip-link" href="#main">Skip to events</a>
  {ux_home.top_bar_html() if not cfg else ""}
  <div class="banner">
    <div class="banner-theme-slot">
      <div class="theme-toggle-wrap">
        <div class="theme-toggle-pills" role="radiogroup" aria-label="Visual theme">
          {seasonal_btn_html}
          <button type="button" class="theme-pill-btn{' active' if default_theme == 'classic' else ''}" data-theme="classic" role="radio" aria-checked="{'true' if default_theme == 'classic' else 'false'}" title="Classic dark theme" aria-label="Classic dark theme">🌙</button>
          <button type="button" class="theme-pill-btn" data-theme="light" role="radio" aria-checked="false" title="Light theme" aria-label="Light theme">☀️</button>
          <button type="button" class="theme-pill-btn" data-theme="indie" role="radio" aria-checked="false" title="Indie guide theme" aria-label="Indie guide theme">📰</button>
          <button type="button" class="theme-pill-btn" data-theme="anime" role="radio" aria-checked="false" title="Anime theme" aria-label="Anime theme">🌸</button>
        </div>
      </div>
      <button type="button" class="pill-submit-btn" id="btn-open-submit-modal" aria-haspopup="dialog" aria-expanded="false">
        <span>＋ Add Event</span>
      </button>
    </div>
    <div class="banner-svg-wrap">
      {BANNER_SVG}
    </div>
    <div class="banner-gradient-overlay"></div>
    <div class="banner-inner">
      <div class="banner-top-tag"><span class="live-pulse"></span> {banner_top_tag}</div>
      {"" if cfg else greeting_html() + feed_note_html(datetime.now(tz).date())}
      <h1 class="banner-title"><a href="{banner_home_href}" class="banner-home" title="Back to all events">{banner_title_text}</a></h1>
      <div class="banner-meta-pill">
        {weather_pill_html}
        <span class="pill-dot">·</span>
        <span class="pill-stat"><strong>{total:,}</strong> events<span class="pill-venues"> · <strong>{len(venue_list):,}</strong> venues &amp; feeds</span></span>
      </div>
    </div>
  </div>
  {clean_layout.bar_html() if clean else ""}<div class="layout">
    <aside class="filters" id="sidebar-filters">
      <button type="button" id="mobile-filter-close" class="mobile-filter-close">Show events</button>
      <div id="reset-filters-bar" class="reset-filters-bar" style="display: none;">
        <button type="button" id="btn-reset-filters" class="btn-reset-filters">↺ Reset All Filters</button>
      </div>
      <div class="filter-group">
        <label class="free-toggle" for="free-only-chk">
          <input type="checkbox" id="free-only-chk">
          <span>Free events only</span>
        </label>
        <label class="lgbtq-toggle" for="lgbtq-only-chk">
          <input type="checkbox" id="lgbtq-only-chk">
          <span>LGBTQ+ events only</span>
        </label>
        <label class="free-toggle" for="picks-only-chk">
          <input type="checkbox" id="picks-only-chk">
          <span>Highlights only</span>
        </label>
        <label class="soldout-skip-toggle" for="skip-soldout-chk" title="Hides sold-out shows, waitlists and full RSVPs. Searching or viewing My Schedule still shows them.">
          <input type="checkbox" id="skip-soldout-chk" checked>
          <span>Skip sold-out events</span>
        </label>
      </div>
      <div class="filter-group">
        <h3>Category <span class="spacer"></span> <button type="button" id="cat-all">all</button> <button type="button" id="cat-none">none</button></h3>
        <div class="chk-grid">{bucket_boxes}</div>
      </div>
      <div class="filter-group">
        <h3>{area_heading} <span class="spacer"></span> <button type="button" id="city-all">all</button> <button type="button" id="city-none">none</button></h3>
        <div class="chk-grid">{city_boxes}</div>
      </div>
      <div class="filter-group">
        <h3>Recurrence</h3>
        <div class="chk-grid">{recur_boxes}</div>
      </div>
      <div class="filter-group venues">
        <h3>Venue <span id="venue-filter-count" class="filter-badge" style="display:none;"></span><span class="spacer"></span> <button type="button" id="venue-all">all</button> <button type="button" id="venue-none">none</button></h3>
        <div class="chk-grid">{venue_boxes}</div>
      </div>
    </aside>
    <main id="main" tabindex="-1">
      <div class="home-search" role="search">
        <div class="search-input-wrap">
          <input type="search" id="search-input" placeholder="Search every date: events, venues, performers" aria-label="Search events" autocomplete="off" enterkeyhint="search">
          <span class="search-kbd" id="search-kbd" title="Press / or Cmd+K to search">/</span>
          <button type="button" id="search-clear" class="search-clear-btn" aria-label="Clear search" hidden>×</button>
        </div>
        <div id="search-status" class="search-status" hidden>
          <span id="search-count">0</span> in this view <button type="button" class="tag-btn clear" id="search-widen">Search every date and area</button>
        </div>
        <span class="sr-only" id="search-live" role="status"></span>
      </div>
      <div class="home-bar" id="home-bar">
        <div class="week-nav" id="week-nav" role="group" aria-label="Dates">
          <button type="button" data-when="today" id="week-today">Today</button>
          <button type="button" data-when="tomorrow">Tomorrow</button>
          <button type="button" data-when="weekend"><span class="only-wide">This weekend</span><span class="only-phone">Weekend</span></button>
          <button type="button" data-when="week">Next 7 days</button>
          <button type="button" id="cal-toggle" aria-expanded="false"><span class="only-wide">Pick date</span><span class="only-phone">Date</span></button>
          <button type="button" id="timeframe-toggle-btn" aria-expanded="false" title="Only show events that start between certain hours">Time of day</button>
          <button type="button" class="chip chip-time-custom" id="quick-custom-time-chip" style="display:none;" title="Click to clear timeframe filter"><span id="active-timeframe-label"></span> <span class="chip-icon" style="margin-left:4px;">✕</span></button>
          <span id="week-label" class="sr-only" aria-live="polite">Today, {today.strftime("%b %d")}</span>
        </div>
        <div class="quick-row" role="group" aria-label="Quick filters">
          <button type="button" class="quick-btn only-phone" id="area-toggle" aria-expanded="false" aria-controls="location-chips"><span id="area-label">Area</span> ▾</button>
          <button type="button" class="quick-btn only-phone" id="mobile-filter-toggle">Filters <span id="mobile-filter-badge" class="count"></span></button>
          <button type="button" class="quick-btn" id="quick-free" aria-pressed="false">Free</button>
          <button type="button" class="quick-btn" id="quick-picks" aria-pressed="false">Highlights</button>
          <button type="button" class="quick-btn" id="quick-lgbtq" aria-pressed="false">LGBTQ+</button>
        </div>
      <div class="location-chips-bar" id="location-chips">
        {location_chips_html}
      </div>
      <div class="subarea-chips-bar" id="subarea-chips-bar" style="display: none;"></div>
      <div class="timeframe-popover custom-time-range" id="custom-time-range" style="display: none;">
        <div class="timeframe-popover-head">
          <label class="timeframe-toggle" for="timeframe-enable-chk">
            <input type="checkbox" id="timeframe-enable-chk">
            <span>Starting between</span>
          </label>
          <button type="button" class="btn-clear-time-range" id="btn-clear-time-window">Clear</button>
        </div>
        <div class="time-quick">
          <button type="button" class="quick-btn" data-window="06:00-12:00">Morning</button>
          <button type="button" class="quick-btn" data-window="12:00-17:00">Afternoon</button>
          <button type="button" class="quick-btn" data-window="17:00-21:00">Evening</button>
          <button type="button" class="quick-btn" data-window="21:00-26:00">Late</button>
        </div>
        <div class="time-select-row">
          <div class="time-input-wrap">
            <label for="time-from-select">From</label>
            <select id="time-from-select" class="time-dropdown"></select>
          </div>
          <div class="time-range-arrow">→</div>
          <div class="time-input-wrap">
            <label for="time-to-select">To</label>
            <select id="time-to-select" class="time-dropdown"></select>
          </div>
        </div>
        <div class="time-range-active-indicator" id="time-range-active-indicator" style="display:none;"></div>
      </div>
      <div class="mini-cal" id="mini-cal" hidden>
        <div class="mini-cal-head">
          <button type="button" id="cal-prev-month" aria-label="Previous month">‹</button>
          <span id="cal-month-label"></span>
          <button type="button" id="cal-next-month" aria-label="Next month">›</button>
        </div>
        <div class="mini-cal-grid" id="mini-cal-grid"></div>
        <div class="mini-cal-hint" id="cal-hint">Pick a date, or click a second date for a range</div>
      </div>
      </div>
      <div class="view-switch-bar">
        <div class="view-toggle" role="group" aria-label="Feed presentation">
          <button type="button" class="view-btn active" id="btn-view-list" data-view="list" title="Browse events grouped by category and {"region" if cfg else "borough"}">
            <span>By category</span>
          </button>
          <button type="button" class="view-btn" id="btn-by-time" data-view="time" title="One list in order of start time">
            <span>By start time</span>
          </button>
          <button type="button" class="view-btn" id="btn-near-me" data-view="near" title="Sort events by distance to your current location">
            <span id="near-me-btn-label">Near Me</span>
          </button>
          <button type="button" class="view-btn" id="btn-drop-pin" data-view="pin" title="Tap the map to drop a pin and sort events by distance from it">
            <span id="drop-pin-btn-label">Drop Pin</span>
          </button>
        </div>
        <div class="view-actions">
          <button type="button" class="map-toggle-btn" id="btn-view-map" title="Toggle interactive venue map">
            <span id="map-btn-label">Map</span>
          </button>
          <button type="button" class="simple-view-btn" id="btn-simple-view" aria-pressed="false" title="Toggle compact simple view (time, title, and venue only)">
            <span>Simple<span class="only-phone"> view</span></span>
          </button>
          <button type="button" class="share-filter-btn" id="btn-share-filter" title="Copy a link to this view"><span id="share-btn-text">Share</span></button>
        </div>
      </div>
      <div class="tag-row" id="active-tags" aria-label="Active filters" hidden></div>
      <div class="jump-row" id="cat-jump" aria-label="Jump to a category" hidden></div>
      <div id="map-view-wrapper" class="map-view-wrapper" style="display: none;">
        <div class="map-header">
          <div class="map-header-title">
            <span class="live-pulse"></span>
            <strong>{site_place} Live Map</strong>
            <span id="map-venue-stat" class="map-venue-stat" hidden>· <strong id="map-venue-count"></strong> <span id="map-venue-noun">venues</span></span>
            <span class="map-hint">· Pins update with your date &amp; filters</span>
          </div>
          <div class="map-header-actions">
            <button type="button" id="map-label-toggle-btn" class="map-tool-btn" title="Show venue names on pins">Numbers Only</button>
            <button type="button" id="map-recenter-btn" class="map-tool-btn" title="Center map on {site_place}">Center {site_place}</button>
          </div>
        </div>
        <div id="pin-hint" class="pin-hint" hidden>
          <span><span class="chip-icon">📌 </span><strong>Tap the map to drop your pin.</strong> Events will be sorted by distance from it.</span>
          <button type="button" id="pin-cancel-btn" class="map-tool-btn">Cancel</button>
        </div>
        <div id="leaflet-map" class="leaflet-map hide-pin-names"></div>
        <div id="map-selected-venue" class="map-venue-card" style="display: none;">
          <div class="map-venue-card-head">
            <div>
              <h3 id="panel-venue-name"></h3>
              <p id="panel-venue-sub" class="panel-sub"></p>
            </div>
            <button type="button" id="panel-close-btn" class="panel-close" aria-label="Close panel">✕</button>
          </div>
          <ul id="panel-events-list" class="panel-events"></ul>
        </div>
      </div>
      <div id="no-events-msg" class="no-events-msg" style="display: none;" aria-live="polite">
        <p id="no-events-text"></p>
        <p id="no-events-hint" class="no-events-hint">Check your filters (area, category, date or search), or try another day.</p>
        <div id="no-events-actions" style="display:flex; justify-content:center; gap:8px; flex-wrap:wrap;">
          <button type="button" class="chip" id="no-events-week-btn">View Next 7 Days</button>
          <button type="button" class="chip" id="no-events-all-btn">All Upcoming</button>
          <button type="button" class="chip" id="no-events-reset-btn" style="display: none;">↺ Reset All Filters</button>
        </div>
      </div>
      <section id="search-results" aria-label="Search results" hidden></section>
      {"".join(initial_sections)}
      {deferred_tag}
      <div class="week-nav bottom">
        <button type="button" id="week-prev-b" aria-label="Previous week">← prev</button>
        <span id="week-label-b"></span>
        <button type="button" id="week-next-b" aria-label="Next week">next →</button>
      </div>
      {ongoing_section}
    </main>
    {useful_sidebar}
  </div>
  <footer>
    {newsletter_html}
    <p>{site_name} · Live local music, comedy, arts, outdoors &amp; community events across {escape(cfg.place_phrase) if cfg else "New York City"}.</p>
    <p id="pwa-install-wrap" hidden style="margin-top:6px; font-size:12px;"><button type="button" class="footer-pwa-btn" id="pwa-install-btn">Add {site_name} to your home screen</button></p>
    <p style="margin-top:6px; font-size:12px; opacity:0.85;">Data compiled directly from venue calendars and official local community feeds. Not affiliated with any commercial ticketing broker.</p>
    <p class="footer-legal" style="margin-top:6px; font-size:12px;"><a href="{asset_prefix}privacy/">Privacy</a> · <a href="{asset_prefix}terms/">Terms</a> · <a href="{asset_prefix}support/">Help &amp; contact</a> · <a href="{asset_prefix}support/#assistant">Use in Claude or ChatGPT</a></p>
    {seo_directory_html}
  </footer>

  <div class="cal-menu" id="cal-menu" role="menu" aria-label="Add to calendar" hidden>
    <button type="button" role="menuitem" data-cal="google">Google Calendar</button>
    <button type="button" role="menuitem" data-cal="ics">Apple Calendar</button>
    <button type="button" role="menuitem" data-cal="ics">Outlook or other (.ics)</button>
  </div>
  <!-- Community Event & Venue Submission Modal -->
  <div id="schedule-bar" class="schedule-bar" style="display:none;">
    <button type="button" class="schedule-bar-view" id="schedule-view" aria-pressed="false">★ My Schedule <span id="schedule-count"></span></button>
    <button type="button" class="schedule-bar-share" id="schedule-share">Share</button>
  </div>
  <div id="schedule-share-modal" class="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="schedule-share-title" style="display:none;">
    <div class="modal-card schedule-share-card">
      <div class="modal-header">
        <div>
          <h2 class="modal-title" id="schedule-share-title">Share your schedule</h2>
          <p class="modal-sub" id="schedule-share-sub"></p>
        </div>
        <button type="button" class="modal-close-btn" id="schedule-share-close" aria-label="Close">✕</button>
      </div>
      <label class="schedule-share-label" for="schedule-share-name">Your name (optional)</label>
      <input type="text" id="schedule-share-name" maxlength="40" placeholder="Shows as “Sam's weekend”" autocomplete="given-name">
      <label class="schedule-share-label" for="schedule-share-link">Link to send</label>
      <input type="text" id="schedule-share-link" readonly>
      <div class="schedule-share-actions">
        <button type="button" class="schedule-share-copy" id="schedule-share-copy">Copy link</button>
        <button type="button" class="schedule-share-send" id="schedule-share-send" style="display:none;">Send</button>
        <a class="schedule-share-open" id="schedule-share-open" href="{asset_prefix}schedule/" target="_blank" rel="noopener">Preview</a>
      </div>
    </div>
  </div>
  <div id="submit-event-modal" class="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="modal-submit-title" style="display:none;">
    <div class="modal-card" id="submit-modal-card">
      <div class="modal-header">
        <div>
          <h2 class="modal-title" id="modal-submit-title">Add to {site_name}</h2>
          <p class="modal-sub" id="modal-submit-sub">Share an event or suggest a new venue / space for automatic tracking.</p>
        </div>
        <button type="button" class="modal-close-btn" id="btn-close-submit-modal" aria-label="Close modal">✕</button>
      </div>

      <div class="modal-tabs" role="tablist">
        <button type="button" class="modal-tab active" id="tab-btn-event" role="tab" aria-selected="true">
          Add an Event
        </button>
        <button type="button" class="modal-tab" id="tab-btn-venue" role="tab" aria-selected="false">
          Suggest a Venue
        </button>
      </div>

      <!-- Tab 1: Submit an Event Form -->
      <div id="modal-view-event">
        <form id="community-event-form" class="modal-form" novalidate>
          <input type="text" name="_hp_company" class="hp-field" tabindex="-1" autocomplete="off" aria-hidden="true" style="display:none !important;">

          <div class="form-row">
            <label for="ev-title" class="form-label">
              Event Title <span class="req">*</span>
            </label>
            <input type="text" id="ev-title" name="name" class="form-input" placeholder="e.g., Live Jazz Trio, Rooftop Party, {"Mission Comedy Showcase" if cfg else "Brooklyn Comedy Showcase"}" required maxlength="150">
          </div>

          <div class="form-grid-2">
            <div class="form-row">
              <label for="ev-venue" class="form-label">
                Venue / Location <span class="req">*</span>
              </label>
              <input type="text" id="ev-venue" name="venue" class="form-input" placeholder="e.g., {"The Fillmore, The Independent, Golden Gate Park" if cfg else "Blue Note, Brooklyn Steel, Central Park"}" required maxlength="150">
            </div>
            <div class="form-row">
              <label for="ev-city" class="form-label">
                {"Region" if cfg else "Borough / Area"} <span class="req">*</span>
              </label>
              <select id="ev-city" name="city" class="form-select" required>
                {form_city_options}
              </select>
            </div>
          </div>

          <div class="form-row">
            <label for="ev-address" class="form-label">
              Street Address / Neighborhood <span class="hint">(optional, helps map accurately)</span>
            </label>
            <input type="text" id="ev-address" name="address" class="form-input" placeholder="e.g., 131 W 3rd St, Greenwich Village" maxlength="150">
          </div>

          <div class="form-grid-2">
            <div class="form-row">
              <label for="ev-date" class="form-label">
                Date <span class="req">*</span>
              </label>
              <input type="date" id="ev-date" name="date" class="form-input" required>
            </div>
            <div class="form-row">
              <label for="ev-time" class="form-label">
                Start Time <span class="hint">(optional)</span>
              </label>
              <input type="time" id="ev-time" name="time" class="form-input" value="19:00">
            </div>
          </div>

          <div class="form-grid-2">
            <div class="form-row">
              <label for="ev-category" class="form-label">
                Category <span class="req">*</span>
              </label>
              <select id="ev-category" name="category" class="form-select" required>
                <option value="music">Music / Concert</option>
                <option value="comedy">Comedy</option>
                <option value="theater">Stage &amp; Theater</option>
                <option value="dance">Dance / Social</option>
                <option value="clubbing">Clubbing &amp; DJ</option>
                <option value="art">Art &amp; Gallery</option>
                <option value="food">Food &amp; Drink</option>
                <option value="fitness">Fitness &amp; Outdoors</option>
                <option value="books">Books &amp; Talks</option>
                <option value="gaming">Trivia &amp; Games</option>
                <option value="community">Community &amp; Pop-up</option>
                <option value="other" selected>Other</option>
              </select>
            </div>
            <div class="form-row">
              <label for="ev-price" class="form-label">
                Price <span class="hint">(e.g., Free, $15, $20-$30)</span>
              </label>
              <div class="price-input-row">
                <input type="text" id="ev-price" name="price" class="form-input" placeholder="e.g., Free or $15">
                <button type="button" id="btn-quick-free" class="btn-pill-free">Free</button>
              </div>
            </div>
          </div>

          <div class="form-row">
            <label for="ev-url" class="form-label">
              Event Website / Ticket URL <span class="req">*</span>
            </label>
            <input type="url" id="ev-url" name="url" class="form-input" placeholder="https://..." required>
          </div>

          <div class="form-row">
            <label for="ev-desc" class="form-label">
              Short Description / Notes <span class="hint">(optional)</span>
            </label>
            <textarea id="ev-desc" name="description" class="form-textarea" rows="2" placeholder="Brief note about the performers, dress code, RSVP details..." maxlength="400"></textarea>
          </div>

          <div class="form-status" id="form-submit-status" style="display:none;"></div>

          <div class="form-actions">
            <button type="button" class="btn-cancel" id="btn-cancel-submit">Cancel</button>
            <button type="submit" class="btn-primary-submit" id="btn-submit-action">
              <span class="btn-text">Publish Event ↗</span>
              <span class="btn-spinner" style="display:none;">Adding...</span>
            </button>
          </div>

          <div class="form-footer-note">
            <span>Submissions are instantly verified and added to the live schedule.</span>
          </div>
        </form>
      </div>

      <!-- Tab 2: Suggest a Venue Form -->
      <div id="modal-view-venue" style="display:none;">
        <form id="suggest-venue-form" class="modal-form" novalidate>
          <input type="text" name="_hp_company" class="hp-field" tabindex="-1" autocomplete="off" aria-hidden="true" style="display:none !important;">

          <div class="form-row">
            <label for="vn-name" class="form-label">
              Venue / Space Name <span class="req">*</span>
            </label>
            <input type="text" id="vn-name" name="name" class="form-input" placeholder="e.g., S.O.B.'s, Flop House, Baby's All Right" required maxlength="150">
          </div>

          <div class="form-row">
            <label for="vn-url" class="form-label">
              Venue Website or Calendar Page <span class="req">*</span>
            </label>
            <input type="url" id="vn-url" name="url" class="form-input" placeholder="https://..." required>
          </div>

          <div class="form-grid-2">
            <div class="form-row">
              <label for="vn-city" class="form-label">
                {"Region" if cfg else "Borough / Area"} <span class="req">*</span>
              </label>
              <select id="vn-city" name="city" class="form-select" required>
                {form_city_options}
              </select>
            </div>
            <div class="form-row">
              <label for="vn-category" class="form-label">
                Primary Genre / Type
              </label>
              <select id="vn-category" name="category" class="form-select">
                <option value="music" selected>Live Music &amp; Concerts</option>
                <option value="comedy">Comedy</option>
                <option value="theater">Stage &amp; Theater</option>
                <option value="dance">Dance / Social</option>
                <option value="clubbing">Clubbing &amp; DJ</option>
                <option value="food">Brewery / Bar / Food</option>
                <option value="books">Books &amp; Talks</option>
                <option value="art">Gallery &amp; Art Space</option>
                <option value="community">Community &amp; Pop-up</option>
                <option value="other">Other</option>
              </select>
            </div>
          </div>

          <div class="form-row">
            <label for="vn-address" class="form-label">
              Address / Neighborhood <span class="hint">(optional)</span>
            </label>
            <input type="text" id="vn-address" name="address" class="form-input" placeholder="e.g., 204 Varick St, SoHo" maxlength="150">
          </div>

          <div class="form-row">
            <label for="vn-notes" class="form-label">
              Notes / Events to Scrape <span class="hint">(optional)</span>
            </label>
            <textarea id="vn-notes" name="notes" class="form-textarea" rows="2" placeholder="e.g., Live salsa every Friday and comedy on weekends..." maxlength="400"></textarea>
          </div>

          <div class="form-status" id="form-venue-status" style="display:none;"></div>

          <div class="form-actions">
            <button type="button" class="btn-cancel" id="btn-cancel-venue">Cancel</button>
            <button type="submit" class="btn-primary-submit" id="btn-submit-venue">
              <span class="btn-text">Submit Suggestion ↗</span>
              <span class="btn-spinner" style="display:none;">Submitting...</span>
            </button>
          </div>

          <div class="form-footer-note">
            <span>Suggested venues are reviewed and plugged into our automated 30-minute scrapers!</span>
          </div>
        </form>
      </div>
    </div>
  </div>
  <script>
    const catBoxes = document.querySelectorAll('.cat-chk');
    const genreBoxes = document.querySelectorAll('.genre-chk');
    const MUSIC_BUCKET = 'Music & nightlife';
    // Art / Books / Talks / Film under Arts & culture follow its box, like the genres follow Music
    const ARTS_BUCKET = 'Arts & culture';
    const artsBoxes = document.querySelectorAll('.artsub-chk');
    const artKey = (cat) => cat === 'arts' ? 'art' : (cat || '');
    // Bucket names from before the split: old links and saved choices map to today's buckets
    const LEGACY_BUCKETS = {json.dumps(LEGACY_BUCKETS)};
    const expandLegacy = (names) => {{
      const out = new Set();
      names.forEach(n => (LEGACY_BUCKETS[n] || [n]).forEach(x => out.add(x)));
      return out;
    }};
    const syncSubgenreUI = () => {{
      const box = document.getElementById('subgenre-container');
      const music = Array.from(catBoxes).find(b => b.value === MUSIC_BUCKET);
      if (box && music) box.classList.toggle('disabled', !music.checked);
      const artsPanel = document.getElementById('artsub-container');
      const arts = Array.from(catBoxes).find(b => b.value === ARTS_BUCKET);
      if (artsPanel && arts) artsPanel.classList.toggle('disabled', !arts.checked);
    }};
    const defaultUncheckedCats = new Set({json.dumps(sorted(DEFAULT_UNCHECKED_BUCKETS))});
    const isDefaultCat = (b) => !defaultUncheckedCats.has(b.value);
    const isCatFilteredFn = () => Array.from(catBoxes).some(b => b.checked !== isDefaultCat(b));
    const venueBoxes = document.querySelectorAll('.venue-chk');
    const recurBoxes = document.querySelectorAll('.recur-chk');
    const cityBoxes = document.querySelectorAll('.city-chk');
    // Manhattan is the default initial view; "All Boroughs" selects all five boroughs + citywide.
    const DEFAULT_CITIES = new Set({json.dumps(list(default_view_cities))});
    const INLINE_CITIES = new Set({json.dumps(list(inline_cities))});
    const ALL_BOROUGH_CITIES = new Set({json.dumps(list(default_cities))});
    function isDefaultCities(checked) {{
      return checked.length === DEFAULT_CITIES.size && checked.every(c => DEFAULT_CITIES.has(c));
    }}
    function isAllBoroughs(checked) {{
      return checked.length === ALL_BOROUGH_CITIES.size && checked.every(c => ALL_BOROUGH_CITIES.has(c));
    }}
    function setDefaultCities() {{
      cityBoxes.forEach(b => {{ b.checked = DEFAULT_CITIES.has(b.value); }});
    }}
    function setAllBoroughs() {{
      cityBoxes.forEach(b => {{ b.checked = ALL_BOROUGH_CITIES.has(b.value); }});
    }}
    const searchInput = document.getElementById('search-input');
    const searchKbd = document.getElementById('search-kbd');
    const searchClear = document.getElementById('search-clear');
    const searchStatus = document.getElementById('search-status');
    const searchCount = document.getElementById('search-count');
    const freeOnlyChk = document.getElementById('free-only-chk');
    const lgbtqOnlyChk = document.getElementById('lgbtq-only-chk');
    const picksOnlyChk = document.getElementById('picks-only-chk');
    const skipSoldoutChk = document.getElementById('skip-soldout-chk');

    const locChips = document.querySelectorAll('#location-chips .loc-chip');
    const subareaBar = document.getElementById('subarea-chips-bar');
    const SUBAREAS_DATA = {json.dumps(subareas_by_city)};
    function subareaLabel(li) {{
      const hit = (SUBAREAS_DATA[li.dataset.city] || []).find(s => s[0] === li.dataset.subarea);
      return hit ? hit[1] : '';
    }}
    const CITY_LABELS_MAP = {json.dumps(city_labels)};
    let activeSubarea = 'all';
    let renderedSubareaCity = null;
    const uxAllAreas = checked => !checked.length || isAllBoroughs(checked), uxSetAllAreas = setAllBoroughs;
    const uxLine = () => '', uxClearLine = () => {{}};   // no subway line filter here
{area_pick.JS}    // My Schedule: starred cards, kept in this browser. Keys are built from the card itself
    // (day|start|title), so the page doesn't carry an id on every event.
    let starredOnly = false;
    let starredEvents = new Set();
    const scheduleBar = document.getElementById('schedule-bar');
    const scheduleCount = document.getElementById('schedule-count');
    const scheduleView = document.getElementById('schedule-view');
    const quickCustomTimeChip = document.getElementById('quick-custom-time-chip');
    const activeTimeframeLabel = document.getElementById('active-timeframe-label');
    const timeFromSelect = document.getElementById('time-from-select');
    const timeToSelect = document.getElementById('time-to-select');
    const timeframeEnableChk = document.getElementById('timeframe-enable-chk');
    const customTimeRangeDiv = document.getElementById('custom-time-range');
    const timeRangeIndicator = document.getElementById('time-range-active-indicator');
    let timeFrom = null;
    let timeTo = null;
    let timeFilter = 'today';
    let uxViewOnly = false;   // search inside the current view instead of every date
    let uxLastNightOpen = false;   // after midnight: last night's list unfolded (ux_home.py uxFoldLastNight)
    let uxByTime = false;     // one list in start-time order instead of borough and category
    const UX_PREFIX = '{storage_prefix}';
    const UX_TZ = '{site_tz}';
    let currentView = 'list';
    let showPastToday = false;
    let leafletMap = null;
    let markersLayer = null;
    let mapLoading = false;
    let nearMeActive = false;
    // A dropped pin works like Near Me, measured from wherever the pin is instead of from you.
    let pinCoords = null;
    let pinPlacing = false;
    let pinMarker = null;
    let userCoords = null;
    // Map engine: MapLibre GL (vector, Carto styles) when the browser can draw WebGL, Leaflet otherwise.
    let glMap = null;
    let glPopup = null;
    let mapEngine = null;      // 'gl' | 'leaflet', settled on first open
    let mapVenues = [];        // venues on the map right now, for click lookups
    const MAPLIBRE_JS = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js';
    const MAPLIBRE_CSS = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css';
    const GL_STYLE_DARK = 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json';
    const GL_STYLE_LIGHT = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json';

    function nearOrigin() {{
      if (pinCoords) return {{ lat: pinCoords.lat, lng: pinCoords.lng, kind: 'pin' }};
      if (userCoords && userCoords.lat && userCoords.lng) return {{ lat: userCoords.lat, lng: userCoords.lng, kind: 'me' }};
      return null;
    }}

    function updatePinUI() {{
      const hint = document.getElementById('pin-hint');
      if (hint) hint.hidden = !pinPlacing;
      const mapEl = document.getElementById('leaflet-map');
      if (mapEl) mapEl.classList.toggle('placing-pin', pinPlacing);
      const pinBtn = document.getElementById('btn-drop-pin');
      if (pinBtn) pinBtn.classList.toggle('active', pinPlacing || (nearMeActive && !!pinCoords));
      const nearBtn = document.getElementById('btn-near-me');
      if (nearBtn) nearBtn.classList.toggle('active', nearMeActive && !pinCoords);
      const label = document.getElementById('drop-pin-btn-label');
      if (label) label.textContent = pinPlacing ? 'Tap the map…' : (pinCoords ? 'Move Pin' : 'Drop Pin');
    }}

    function drawPin() {{
      if (glMap) {{
        if (!pinCoords) {{
          if (pinMarker) {{ pinMarker.remove(); pinMarker = null; }}
          return;
        }}
        if (!pinMarker) {{
          const el = document.createElement('div');
          el.className = 'drop-pin-marker gl-drop-pin';
          el.title = 'Your pin: drag to move it';
          el.innerHTML = '<span>📌</span>';
          pinMarker = new maplibregl.Marker({{ element: el, draggable: true, anchor: 'bottom' }})
            .setLngLat([pinCoords.lng, pinCoords.lat]).addTo(glMap);
          pinMarker.on('dragend', () => {{
            const p = pinMarker.getLngLat();
            placePin(p.lat, p.lng);
          }});
        }} else {{
          pinMarker.setLngLat([pinCoords.lng, pinCoords.lat]);
        }}
        return;
      }}
      if (!leafletMap || typeof L === 'undefined') return;
      if (!pinCoords) {{
        if (pinMarker) {{ leafletMap.removeLayer(pinMarker); pinMarker = null; }}
        return;
      }}
      if (!pinMarker) {{
        pinMarker = L.marker([pinCoords.lat, pinCoords.lng], {{
          icon: L.divIcon({{ className: 'drop-pin-marker', html: '<span>📌</span>', iconSize: [32, 32], iconAnchor: [9, 30] }}),
          draggable: true,
          zIndexOffset: 1000,
          title: 'Your pin: drag to move it',
        }}).addTo(leafletMap);
        pinMarker.on('dragend', () => {{
          const p = pinMarker.getLatLng();
          placePin(p.lat, p.lng);
        }});
      }} else {{
        pinMarker.setLatLng([pinCoords.lat, pinCoords.lng]);
      }}
    }}

    function startPinDrop() {{
      pinPlacing = true;
      updatePinUI();
      toggleMap(true);
      const mapWrapper = document.getElementById('map-view-wrapper');
      if (mapWrapper && mapWrapper.scrollIntoView) mapWrapper.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    }}

    function cancelPinDrop() {{
      pinPlacing = false;
      updatePinUI();
    }}

    function placePin(lat, lng) {{
      pinCoords = {{ lat: Math.round(lat * 1e5) / 1e5, lng: Math.round(lng * 1e5) / 1e5 }};
      pinPlacing = false;
      drawPin();
      setNearMe(true);
    }}

    function clearPin() {{
      pinCoords = null;
      pinPlacing = false;
      drawPin();
      updatePinUI();
    }}

    const HOURLY_TIMES = [
      {{ val: '00:00', mins: 0, label: '12:00 AM (Midnight)' }},
      {{ val: '01:00', mins: 60, label: '1:00 AM' }},
      {{ val: '02:00', mins: 120, label: '2:00 AM' }},
      {{ val: '03:00', mins: 180, label: '3:00 AM' }},
      {{ val: '04:00', mins: 240, label: '4:00 AM' }},
      {{ val: '05:00', mins: 300, label: '5:00 AM' }},
      {{ val: '06:00', mins: 360, label: '6:00 AM' }},
      {{ val: '07:00', mins: 420, label: '7:00 AM' }},
      {{ val: '08:00', mins: 480, label: '8:00 AM' }},
      {{ val: '09:00', mins: 540, label: '9:00 AM' }},
      {{ val: '10:00', mins: 600, label: '10:00 AM' }},
      {{ val: '11:00', mins: 660, label: '11:00 AM' }},
      {{ val: '12:00', mins: 720, label: '12:00 PM (Noon)' }},
      {{ val: '13:00', mins: 780, label: '1:00 PM' }},
      {{ val: '14:00', mins: 840, label: '2:00 PM' }},
      {{ val: '15:00', mins: 900, label: '3:00 PM' }},
      {{ val: '16:00', mins: 960, label: '4:00 PM' }},
      {{ val: '17:00', mins: 1020, label: '5:00 PM' }},
      {{ val: '18:00', mins: 1080, label: '6:00 PM' }},
      {{ val: '19:00', mins: 1140, label: '7:00 PM' }},
      {{ val: '20:00', mins: 1200, label: '8:00 PM' }},
      {{ val: '21:00', mins: 1260, label: '9:00 PM' }},
      {{ val: '22:00', mins: 1320, label: '10:00 PM' }},
      {{ val: '23:00', mins: 1380, label: '11:00 PM' }},
      {{ val: '24:00', mins: 1440, label: '12:00 AM (Next Midnight)' }},
      {{ val: '26:00', mins: 1560, label: '2:00 AM (Late Night)' }}
    ];

    function initTimeDropdowns() {{
      if (!timeFromSelect) return;
      timeFromSelect.innerHTML = '';
      HOURLY_TIMES.slice(0, 24).forEach(item => {{
        const opt = document.createElement('option');
        opt.value = item.val;
        opt.textContent = item.label;
        if (item.val === '20:00') opt.selected = true;
        timeFromSelect.appendChild(opt);
      }});
      syncToOptions(timeFromSelect.value, '24:00');
    }}

    function syncToOptions(fromVal, preferredToVal) {{
      if (!timeToSelect) return;
      const fromMins = parseTimeToMinutes(fromVal) ?? 1200;
      const targetToMins = parseTimeToMinutes(preferredToVal);

      let validOptions = HOURLY_TIMES.filter(item => item.mins > fromMins);
      if (validOptions.length === 0) {{
        validOptions = HOURLY_TIMES.slice(24);
      }}

      timeToSelect.innerHTML = '';
      validOptions.forEach(item => {{
        const opt = document.createElement('option');
        opt.value = item.val;
        opt.textContent = item.label;
        timeToSelect.appendChild(opt);
      }});

      const hasTarget = validOptions.some(item => item.mins === targetToMins);
      if (hasTarget && targetToMins !== null) {{
        timeToSelect.value = formatMinutesToHHMM(targetToMins);
      }} else {{
        timeToSelect.value = validOptions[0].val;
      }}
    }}

    function parseTimeToMinutes(str) {{
      if (!str || typeof str !== 'string') return null;
      str = str.trim().toLowerCase();
      if (str === 'midnight' || str === '24:00') return 1440;
      if (str === 'noon' || str === '12:00') return 720;

      const ampmMatch = str.match(/^(\\d{{1,2}})(?::(\\d{{2}}))?\\s*(am|pm)$/);
      if (ampmMatch) {{
        let h = parseInt(ampmMatch[1], 10);
        const m = ampmMatch[2] ? parseInt(ampmMatch[2], 10) : 0;
        const ampm = ampmMatch[3];
        if (ampm === 'pm' && h < 12) h += 12;
        if (ampm === 'am' && h === 12) h = 0;
        return h * 60 + m;
      }}

      const colonMatch = str.match(/^(\\d{{1,2}}):(\\d{{2}})$/);
      if (colonMatch) {{
        const h = parseInt(colonMatch[1], 10);
        const m = parseInt(colonMatch[2], 10);
        return h * 60 + m;
      }}

      const numMatch = str.match(/^(\\d{{1,2}})$/);
      if (numMatch) {{
        const n = parseInt(numMatch[1], 10);
        return n * 60;
      }}

      return null;
    }}

    function formatMinutesToHHMM(mins) {{
      if (mins === null || mins === undefined) return '';
      if (mins === 1440) return '24:00';
      if (mins === 1560) return '26:00';
      const h = Math.floor(mins / 60);
      const m = mins % 60;
      return `${{String(h).padStart(2, '0')}}:${{String(m).padStart(2, '0')}}`;
    }}

    function formatMinutesToLabel(mins) {{
      if (mins === null || mins === undefined) return '';
      if (mins === 1440) return 'Midnight';
      if (mins === 1560) return '2:00 AM';
      if (mins === 720) return '12:00 PM';
      const h24 = Math.floor(mins / 60) % 24;
      const m = mins % 60;
      const ampm = (Math.floor(mins / 60) >= 12 && Math.floor(mins / 60) < 24) ? 'PM' : 'AM';
      let h12 = h24 % 12;
      if (h12 === 0) h12 = 12;
      return m > 0 ? `${{h12}}:${{String(m).padStart(2, '0')}} ${{ampm}}` : `${{h12}} ${{ampm}}`;
    }}

    function updateTimeUI() {{
      const isCustomActive = (timeFrom !== null || timeTo !== null);
      if (timeframeEnableChk) {{
        timeframeEnableChk.checked = isCustomActive;
      }}
      // The panel is a popover that only the "Time of day" button opens; a time range from a
      // shared link or a reset just lights up (or clears) the button
      const tfBtn = document.getElementById('timeframe-toggle-btn');
      if (tfBtn) tfBtn.classList.toggle('active', isCustomActive);

      if (timeFromSelect && timeFrom !== null) {{
        timeFromSelect.value = formatMinutesToHHMM(timeFrom);
      }}
      const curFrom = (timeFromSelect && timeFromSelect.value) ? timeFromSelect.value : (timeFrom !== null ? formatMinutesToHHMM(timeFrom) : '20:00');
      const curTo = (timeTo !== null) ? formatMinutesToHHMM(timeTo) : (timeToSelect ? timeToSelect.value : '24:00');
      syncToOptions(curFrom, curTo);

      if (timeToSelect && timeTo !== null) {{
        timeToSelect.value = formatMinutesToHHMM(timeTo);
      }}

      if (timeRangeIndicator) {{
        if (isCustomActive) {{
          let desc = '';
          if (timeFrom !== null && timeTo !== null) {{
            desc = `Active: ${{formatMinutesToLabel(timeFrom)}} – ${{formatMinutesToLabel(timeTo)}}`;
          }} else if (timeFrom !== null) {{
            desc = `Active: From ${{formatMinutesToLabel(timeFrom)}} onwards`;
          }} else if (timeTo !== null) {{
            desc = `Active: Until ${{formatMinutesToLabel(timeTo)}}`;
          }}
          timeRangeIndicator.textContent = desc;
          timeRangeIndicator.style.display = 'block';
        }} else {{
          timeRangeIndicator.style.display = 'none';
        }}
      }}

      if (quickCustomTimeChip && activeTimeframeLabel) {{
        if (isCustomActive) {{
          let label = '';
          if (timeFrom !== null && timeTo !== null) {{
            label = `${{formatMinutesToLabel(timeFrom)}} – ${{formatMinutesToLabel(timeTo)}}`;
          }} else if (timeFrom !== null) {{
            label = `From ${{formatMinutesToLabel(timeFrom)}}`;
          }} else if (timeTo !== null) {{
            label = `Until ${{formatMinutesToLabel(timeTo)}}`;
          }}
          activeTimeframeLabel.textContent = `${{label}}`;
          quickCustomTimeChip.style.display = 'inline-flex';
        }} else {{
          quickCustomTimeChip.style.display = 'none';
        }}
      }}
    }}

    function setTimeRange(fromVal, toVal, skipApply = false) {{
      timeFrom = parseTimeToMinutes(fromVal);
      timeTo = parseTimeToMinutes(toVal);
      if (timeFrom !== null && timeTo !== null && timeTo <= timeFrom) {{
        timeTo = (timeFrom < 1440) ? 1440 : timeFrom + 60;
      }}
      if (timeFrom !== null && timeFrom < 720 && timeFilter === 'today') {{
        showPastToday = true;
      }}
      updateTimeUI();
      if (!skipApply) {{
        apply();
        stateToHash();
      }}
    }}

    const NEAR_PICK_MILES = 1, NEAR_PICK_COUNT = 3;
    function haversineMiles(lat1, lon1, lat2, lon2) {{
      const R = 3958.8;
      const dLat = (lat2 - lat1) * Math.PI / 180;
      const dLon = (lon2 - lon1) * Math.PI / 180;
      const a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
                Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
                Math.sin(dLon / 2) * Math.sin(dLon / 2);
      const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
      return R * c;
    }}

    function toggleNearMe() {{
      if (nearMeActive && !pinCoords) {{
        setNearMe(false);
        return;
      }}
      if (pinCoords) {{  // Near Me measures from you, not the pin
        clearPin();
        setNearMe(false);
      }}
      if (userCoords && userCoords.lat && userCoords.lng) {{
        setNearMe(true);
        return;
      }}
      const label = document.getElementById('near-me-btn-label');
      if (label) label.textContent = 'Locating...';
      if (!navigator.geolocation) {{
        alert('Geolocation is not supported by your browser.');
        if (label) label.textContent = 'Near Me';
        return;
      }}
      navigator.geolocation.getCurrentPosition(
        (pos) => {{
          userCoords = {{ lat: pos.coords.latitude, lng: pos.coords.longitude }};
          if (label) label.textContent = 'Near Me';
          setNearMe(true);
        }},
        (err) => {{
          if (label) label.textContent = 'Near Me';
          alert('Could not determine your location (' + (err.message || 'permission denied') + '). Please ensure location permissions are allowed in your browser.');
        }},
        {{ timeout: 10000, enableHighAccuracy: false, maximumAge: 60000 }}
      );
    }}

    function setNearMe(active) {{
      nearMeActive = !!active;
      const nearBtn = document.getElementById('btn-near-me');
      const listBtn = document.getElementById('btn-view-list');
      if (nearBtn) nearBtn.classList.toggle('active', nearMeActive);
      if (listBtn) listBtn.classList.toggle('active', !nearMeActive);
      if (!nearMeActive && pinCoords) clearPin();
      updatePinUI();
      apply();
      stateToHash();
    }}

    const mobileToggle = document.getElementById('mobile-filter-toggle');
    const mobileClose = document.getElementById('mobile-filter-close');
    const sidebarFilters = document.getElementById('sidebar-filters');
    const mobileBadge = document.getElementById('mobile-filter-badge');

    let daySections = Array.from(document.querySelectorAll('main > .day[data-date]'));
    const ALL_EVENT_DATES = {json.dumps(all_event_dates)};
    const eventDates = new Set(ALL_EVENT_DATES);

    // Days past the first are inlined in <template> (live server) or split into
    // deferred_days_N.html files (static export): one file per day for the next six days, then
    // weekly. A view fetches only the files it shows; tomorrow is prefetched on idle; "all
    // dates" and search load everything.
    let deferredHydrated = false;
    const deferredTmpl = document.getElementById('deferred-days');
    let deferredChunks = [];
    try {{ deferredChunks = JSON.parse((deferredTmpl && deferredTmpl.dataset.chunks) || '[]'); }} catch (_) {{}}
    deferredChunks.forEach(c => {{ c.state = 'idle'; }});
    const CITY_ORDER = {json.dumps(city_day_order)};
    // Today's boroughs outside the default view arrive in their own file and join today's section.
    const restChunk = deferredChunks.find(c => c.rest);
    function ensureRestOfToday() {{
      if (!restChunk || restChunk.state === 'done' || restChunk.text === undefined) return;
      restChunk.state = 'done';
      const day = document.querySelector(`main > .day[data-date="${{restChunk.dates[0]}}"]`);
      const holder = document.createElement('template');
      holder.innerHTML = restChunk.text;
      const box = day && day.querySelector('.cities');
      if (box) holder.content.querySelectorAll('.city-section').forEach(sec => {{
        const at = CITY_ORDER.indexOf(sec.dataset.city);
        const next = Array.from(box.children).find(x => CITY_ORDER.indexOf(x.dataset.city) > at);
        markStars(sec);
        box.insertBefore(sec, next || null);
      }});
      if (day) day._citySections = null;
    }}
    function loadRestOfToday() {{
      if (!restChunk || restChunk.state !== 'idle') return;
      restChunk.state = 'loading';
      fetchChunk(restChunk).then(() => {{ ensureRestOfToday(); apply(); }});
    }}
    if (!deferredTmpl) deferredHydrated = true;
    function insertDayFragment(fragment) {{
      const bottomNav = document.querySelector('.week-nav.bottom');
      const days = Array.from(fragment.querySelectorAll ? fragment.querySelectorAll('.day[data-date]') : []);
      const first = days.length ? days[0].dataset.date : null;
      // Keep days in date order whatever order the weeks arrive in ("tba" sorts last).
      const later = first ? Array.from(document.querySelectorAll('main > .day[data-date]'))
        .find(d => d.dataset.date !== 'tba' && (first === 'tba' ? false : d.dataset.date > first)) : null;
      const before = later || bottomNav;
      days.forEach(markStars);
      if (before && before.parentNode) before.parentNode.insertBefore(fragment, before);
      daySections = Array.from(document.querySelectorAll('main > .day[data-date]'));
      updateDayHeadings();
    }}
    function fetchChunk(c) {{
      if (!c.fetch) c.fetch = fetch(c.src).then(r => r.ok ? r.text() : '').catch(() => '').then(text => {{ c.text = text; return text; }});
      return c.fetch;
    }}
    function ensureDeferredDaysHydrated(wantedDates) {{
      if (deferredHydrated) return;
      if (!deferredChunks.length) {{
        // Live server: everything is inline in the <template>.
        if (deferredTmpl) {{ insertDayFragment(deferredTmpl.content); deferredTmpl.remove(); }}
        deferredHydrated = true;
        return;
      }}
      const want = wantedDates ? new Set(wantedDates) : null;
      deferredChunks.forEach(c => {{
        if (c.rest) {{ if (!want) loadRestOfToday(); return; }}
        if (c.state !== 'idle') return;
        if (want && !c.dates.some(d => want.has(d))) return;
        c.state = 'loading';
        fetchChunk(c).then(text => {{
          const holder = document.createElement('template');
          holder.innerHTML = text || '';
          insertDayFragment(holder.content);
          c.state = 'done';
          if (deferredChunks.every(x => x.state === 'done')) {{
            deferredHydrated = true;
            if (deferredTmpl) deferredTmpl.remove();
          }}
          apply();
        }});
      }});
    }}
    (function prefetchNextWeek() {{
      const next = deferredChunks.slice(0, restChunk ? 2 : 1);
      if (!next.length) return;
      const go = () => next.forEach(fetchChunk);
      if ('requestIdleCallback' in window) requestIdleCallback(go, {{ timeout: 4000 }});
      else setTimeout(go, 2000);
    }})();
    function parseISO(s) {{ const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); }}
    function fmtISO(d) {{
      const y = d.getFullYear(), m = String(d.getMonth() + 1).padStart(2, '0'), da = String(d.getDate()).padStart(2, '0');
      return `${{y}}-${{m}}-${{da}}`;
    }}
    function addDays(d, n) {{ const c = new Date(d); c.setDate(c.getDate() + n); return c; }}
    const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
    const DAYS_FULL = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
    function fmtShort(d) {{ return MONTHS[d.getMonth()] + ' ' + d.getDate(); }}
    function fmtMonth(d) {{ return d.toLocaleString('en-US', {{ month: 'long', year: 'numeric' }}); }}

    function getEasternTodayISO() {{
      try {{
        const formatter = new Intl.DateTimeFormat('en-CA', {{
          timeZone: '{site_tz}',
          year: 'numeric',
          month: '2-digit',
          day: '2-digit'
        }});
        return formatter.format(new Date());
      }} catch (e) {{
        return "{today_iso}";
      }}
    }}

    let todayISO = getEasternTodayISO();
    let anchor = parseISO(todayISO);
    let showAll = false;
    let calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
    // Date range from the mini calendar: first click picks a day, a second click sets the range.
    let rangeStart = null;
    let rangeEnd = null;
    function clearRange() {{ rangeStart = null; rangeEnd = null; }}
    function rangeDates() {{
      const out = [];
      if (!rangeStart || !rangeEnd) return out;
      for (let d = parseISO(rangeStart); fmtISO(d) <= rangeEnd; d = addDays(d, 1)) out.push(fmtISO(d));
      return out;
    }}

    function updateDayHeadings() {{
      const tDate = parseISO(todayISO);
      daySections.forEach(day => {{
        const dStr = day.dataset.date;
        if (!dStr || dStr === 'tba') return;
        const dObj = parseISO(dStr);
        const diffDays = Math.round((dObj - tDate) / 86400000);
        const h2 = day.querySelector('h2');
        if (!h2) return;
        const countSpan = h2.querySelector('.count');
        const countHtml = countSpan ? countSpan.outerHTML : '';
        const dayName = DAYS_FULL[dObj.getDay()];
        const shortStr = `${{MONTHS[dObj.getMonth()]}} ${{dObj.getDate()}}`;
        // "Today · Thursday, Nov 5", but just "Saturday, Nov 7" for other days (not "Saturday · Saturday")
        const prefix = diffDays === 0 ? 'Today' : diffDays === 1 ? 'Tomorrow' : diffDays === -1 ? 'Yesterday' : '';
        h2.innerHTML = `<span class="h2-date">${{prefix ? prefix + ' · ' : ''}}${{dayName}}, ${{shortStr}}</span>${{countHtml}}`;
        day._countEl = null;  // the heading was rebuilt, so the cached count element is gone
      }});
    }}

    function repositionPastBanner() {{
      let pastBanner = document.getElementById('past-events-banner');
      const todaySec = document.querySelector(`.day[data-date="${{todayISO}}"]`);
      if (!todaySec) return;
      const h2 = todaySec.querySelector('h2');
      if (!h2) return;
      if (!pastBanner) {{
        pastBanner = document.createElement('div');
        pastBanner.className = 'past-events-banner';
        pastBanner.id = 'past-events-banner';
        pastBanner.style.display = 'none';
        pastBanner.innerHTML = `
          <div class="past-banner-info">
            <span class="past-banner-badge" id="past-banner-badge">Earlier today</span>
            <span class="past-banner-text" id="past-banner-text"></span>
          </div>
          <div class="past-banner-actions">
            <button type="button" class="past-banner-btn" id="btn-toggle-past">Show earlier today</button>
            <button type="button" class="past-banner-btn btn-tomorrow" id="btn-banner-tomorrow" style="display: none;">See tomorrow</button>
          </div>
        `;
        h2.insertAdjacentElement('afterend', pastBanner);
      }} else if (pastBanner.parentElement !== todaySec) {{
        h2.insertAdjacentElement('afterend', pastBanner);
      }}
    }}

    function msUntilEasternMidnight() {{
      try {{
        const now = new Date();
        const parts = new Intl.DateTimeFormat('en-US', {{
          timeZone: '{site_tz}',
          hour12: false,
          hour: 'numeric',
          minute: 'numeric',
          second: 'numeric'
        }}).formatToParts(now);
        const h = parseInt(parts.find(p => p.type === 'hour').value, 10) % 24;
        const m = parseInt(parts.find(p => p.type === 'minute').value, 10);
        const s = parseInt(parts.find(p => p.type === 'second').value, 10);
        const ms = now.getMilliseconds();
        const secondsPassed = h * 3600 + m * 60 + s;
        const secondsUntilMidnight = 86400 - secondsPassed;
        return Math.max(1000, (secondsUntilMidnight * 1000) - ms + 1000);
      }} catch (e) {{
        return 60000;
      }}
    }}

    function checkDayRollover() {{
      const currentEasternISO = getEasternTodayISO();
      if (currentEasternISO && currentEasternISO !== todayISO) {{
        const wasToday = (timeFilter === 'today');
        todayISO = currentEasternISO;
        if (wasToday) {{
          anchor = parseISO(todayISO);
          calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
        }}
        repositionPastBanner();
        updateDayHeadings();
        apply();
      }}
    }}

    function scheduleMidnightRefresh() {{
      const ms = msUntilEasternMidnight();
      setTimeout(() => {{
        checkDayRollover();
        scheduleMidnightRefresh();
      }}, Math.min(ms, 2147483647));
    }}

    function weekDates() {{
      const out = [];
      for (let i = 0; i < 7; i++) out.push(fmtISO(addDays(anchor, i)));
      return out;
    }}
    // Friday to Sunday, as on the This Weekend page. Prev and next move the anchor by a week.
    function weekendDates() {{
      const back = (anchor.getDay() + 2) % 7;           // days since Friday
      const fri = addDays(anchor, back <= 2 ? -back : 7 - back);
      return [0, 1, 2].map(i => fmtISO(addDays(fri, i)));
    }}
    function updateWeekLabel() {{
      const end = addDays(anchor, 6);
      let label = '';
      if (timeFilter === 'all' || showAll) {{
        label = 'Showing all upcoming';
      }} else if (timeFilter === 'today') {{
        label = `Today, ${{fmtShort(anchor)}}`;
      }} else if (timeFilter === 'tomorrow') {{
        label = `Tomorrow, ${{fmtShort(anchor)}}`;
      }} else if (timeFilter === 'weekend') {{
        const [fri, , sun] = weekendDates().map(parseISO);
        label = `Weekend: ${{fmtShort(fri)}} – ${{fmtShort(sun)}}`;
      }} else if (timeFilter === 'range' && rangeStart && rangeEnd) {{
        const rs = parseISO(rangeStart), re_ = parseISO(rangeEnd);
        label = `${{fmtShort(rs)}} – ${{fmtShort(re_)}}, ${{re_.getFullYear()}}`;
      }} else if (timeFilter === 'day') {{
        label = `${{DAYS_FULL[anchor.getDay()]}}, ${{fmtShort(anchor)}}, ${{anchor.getFullYear()}}`;
      }} else {{
        label = `${{fmtShort(anchor)}} – ${{fmtShort(end)}}, ${{end.getFullYear()}}`;
      }}
      document.getElementById('week-label').textContent = label;
      const calToggle = document.getElementById('cal-toggle');
      if (calToggle) {{
        const picked = (timeFilter === 'range' && rangeStart && rangeEnd)
          ? `${{fmtShort(parseISO(rangeStart))}} – ${{fmtShort(parseISO(rangeEnd))}}`
          : (timeFilter === 'day' ? fmtShort(anchor) : '');
        const phoneWeek = timeFilter === 'week' ? '7 days' : '';   // the phone keeps "Next 7 days" in the Filters sheet
        if (picked) calToggle.textContent = `${{picked}}`;
        else calToggle.innerHTML = `<span class="only-wide">Pick date</span><span class="only-phone">${{phoneWeek || 'Date'}}</span>`;
        calToggle.classList.toggle('phone-on', !!phoneWeek);
        calToggle.classList.toggle('active', !!picked);
      }}
      const b = document.getElementById('week-label-b');
      if (b) b.textContent = label;
      const btn = document.getElementById('week-all');
      if (btn) {{
        btn.textContent = (timeFilter === 'all' || showAll) ? 'today view' : 'show all';
        btn.setAttribute('aria-pressed', (timeFilter === 'all' || showAll) ? 'true' : 'false');
      }}
    }}

    function escapeHTML(str) {{
      if (!str) return '';
      return String(str)
        .split('&').join('&amp;')
        .split('<').join('&lt;')
        .split('>').join('&gt;')
        .split('"').join('&quot;')
        .split("'").join('&#39;');
    }}

    function loadLeaflet(callback) {{
      if (window.L) {{ callback(); return; }}
      if (mapLoading) {{
        const interval = setInterval(() => {{
          if (window.L) {{ clearInterval(interval); callback(); }}
        }}, 50);
        return;
      }}
      mapLoading = true;
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css';
      document.head.appendChild(css);

      const script = document.createElement('script');
      script.src = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
      script.onload = () => {{
        mapLoading = false;
        callback();
      }};
      document.head.appendChild(script);
    }}

    function webglSupported() {{
      try {{
        const c = document.createElement('canvas');
        return !!(window.WebGLRenderingContext && (c.getContext('webgl2') || c.getContext('webgl')));
      }} catch (_) {{ return false; }}
    }}

    // ?mapengine=leaflet (or #mapengine=leaflet) forces the old map, for comparison and testing.
    function wantGlMap() {{
      const p = new URLSearchParams(location.search || location.hash.slice(1));
      const h = new URLSearchParams(location.hash.slice(1));
      if (p.get('mapengine') === 'leaflet' || h.get('mapengine') === 'leaflet') return false;
      return webglSupported();
    }}

    let mapEngineWaiters = null;
    function loadMapEngine(callback) {{
      if (mapEngine === 'gl' && window.maplibregl) {{ callback(); return; }}
      if (mapEngine === 'leaflet') {{ loadLeaflet(callback); return; }}
      if (mapEngineWaiters) {{ mapEngineWaiters.push(callback); return; }}
      if (!wantGlMap()) {{ mapEngine = 'leaflet'; loadLeaflet(callback); return; }}
      mapEngineWaiters = [callback];
      const finish = (kind) => {{
        mapEngine = kind;
        const waiting = mapEngineWaiters;
        mapEngineWaiters = null;
        const run = () => waiting.forEach(f => f());
        if (kind === 'leaflet') loadLeaflet(run); else run();
      }};
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = MAPLIBRE_CSS;
      document.head.appendChild(css);
      const script = document.createElement('script');
      script.src = MAPLIBRE_JS;
      script.onload = () => finish(window.maplibregl ? 'gl' : 'leaflet');
      script.onerror = () => finish('leaflet');
      document.head.appendChild(script);
    }}

    // Leaflet zoom z shows the same area as MapLibre zoom z - 1 (512px vs 256px tiles).
    function mapSetView(lat, lng, leafletZoom) {{
      if (glMap) glMap.easeTo({{ center: [lng, lat], zoom: leafletZoom - 1 }});
      else if (leafletMap) leafletMap.setView([lat, lng], leafletZoom, {{ animate: true }});
    }}

    function mapResize() {{
      if (glMap) glMap.resize();
      else if (leafletMap) leafletMap.invalidateSize();
    }}

    function glStyleUrl() {{
      return document.documentElement.getAttribute('data-theme') === 'light' ? GL_STYLE_LIGHT : GL_STYLE_DARK;
    }}

    function glNamesOn() {{
      const el = document.getElementById('leaflet-map');
      return !(el && el.classList.contains('hide-pin-names'));
    }}

    function glVenueData() {{
      return {{
        type: 'FeatureCollection',
        features: mapVenues.map((v, i) => ({{
          type: 'Feature',
          geometry: {{ type: 'Point', coordinates: [v.lng, v.lat] }},
          properties: {{ i, name: shortenVenueName(v.name), count: v.events.length, color: v.color }},
        }})),
      }};
    }}

    function addGlLayers() {{
      if (!glMap || glMap.getSource('venues')) return;
      const light = glStyleUrl() === GL_STYLE_LIGHT;
      const accent = (getComputedStyle(document.documentElement).getPropertyValue('--accent') || '').trim() || '#5d9bff';
      const halo = light ? '#ffffff' : '#0c0e14';
      const ink = light ? '#1b1f2a' : '#eef1f8';
      const font = ['Montserrat Medium', 'Open Sans Semibold', 'Noto Sans Regular'];
      const fontBold = ['Montserrat Bold', 'Open Sans Bold', 'Noto Sans Bold'];
      glMap.addSource('venues', {{
        type: 'geojson', data: glVenueData(),
        cluster: true, clusterRadius: 34, clusterMaxZoom: 11,
        clusterProperties: {{ total: ['+', ['get', 'count']] }},
      }});
      glMap.addLayer({{ id: 'venue-cluster-glow', type: 'circle', source: 'venues', filter: ['has', 'point_count'],
        paint: {{ 'circle-color': accent, 'circle-opacity': 0.18, 'circle-blur': 0.6,
                 'circle-radius': ['interpolate', ['linear'], ['get', 'total'], 5, 26, 50, 38, 300, 54] }} }});
      glMap.addLayer({{ id: 'venue-clusters', type: 'circle', source: 'venues', filter: ['has', 'point_count'],
        paint: {{ 'circle-color': accent, 'circle-stroke-color': halo, 'circle-stroke-width': 2,
                 'circle-radius': ['interpolate', ['linear'], ['get', 'total'], 5, 15, 50, 22, 300, 32] }} }});
      glMap.addLayer({{ id: 'venue-cluster-count', type: 'symbol', source: 'venues', filter: ['has', 'point_count'],
        layout: {{ 'text-field': ['to-string', ['get', 'total']], 'text-size': 13, 'text-font': fontBold }},
        paint: {{ 'text-color': '#0c0e14' }} }});
      glMap.addLayer({{ id: 'venue-dots', type: 'circle', source: 'venues', filter: ['!', ['has', 'point_count']],
        paint: {{ 'circle-color': ['get', 'color'], 'circle-stroke-color': halo, 'circle-stroke-width': 1.5,
                 'circle-radius': ['interpolate', ['linear'], ['get', 'count'], 1, 8, 5, 10, 20, 14] }} }});
      // Event count inside each dot (venues with 2+ events).
      glMap.addLayer({{ id: 'venue-dot-count', type: 'symbol', source: 'venues',
        filter: ['all', ['!', ['has', 'point_count']], ['>', ['get', 'count'], 1]],
        layout: {{ 'text-field': ['to-string', ['get', 'count']], 'text-size': 10.5, 'text-font': fontBold,
                  'text-allow-overlap': true, 'text-ignore-placement': true }},
        paint: {{ 'text-color': '#0c0e14' }} }});
      // Names (off until the visitor turns them on): the site's dark pill with the count in the accent
      // color, above the dot. Busier venues win where pills would overlap; the rest wait for a zoom-in.
      glMap.addLayer({{ id: 'venue-hot', type: 'circle', source: 'venues', filter: ['==', ['get', 'i'], -1],
        paint: {{ 'circle-color': accent, 'circle-opacity': 0.35, 'circle-stroke-color': ink, 'circle-stroke-width': 3, 'circle-radius': 18 }} }});
      if (!glMap.hasImage('venue-pill')) glMap.addImage('venue-pill', ...glPillImage(accent));
      glMap.addLayer({{ id: 'venue-labels', type: 'symbol', source: 'venues', filter: ['!', ['has', 'point_count']],
        minzoom: 11.5,
        layout: {{ visibility: glNamesOn() ? 'visible' : 'none',
                  'text-field': ['format', ['get', 'name'], {{}}, '  ', {{}},
                                 ['to-string', ['get', 'count']], {{ 'text-color': accent }}],
                  'text-size': 11, 'text-font': font, 'text-max-width': 14,
                  'text-anchor': 'bottom', 'text-offset': [0, -1.35],
                  'icon-image': 'venue-pill', 'icon-text-fit': 'both', 'icon-text-fit-padding': [3, 7, 3, 7],
                  'symbol-sort-key': ['-', 0, ['get', 'count']] }},
        paint: {{ 'text-color': '#eef1f8' }} }});
    }}

    // A stretchable rounded pill (dark fill, accent border) drawn once on a canvas for the name labels.
    function glPillImage(accent) {{
      const r = window.devicePixelRatio || 1, S = 28, R = 12;
      const c = document.createElement('canvas');
      c.width = c.height = S * r;
      const g = c.getContext('2d');
      g.scale(r, r);
      g.beginPath();
      g.moveTo(R + 1, 1); g.arcTo(S - 1, 1, S - 1, S - 1, R); g.arcTo(S - 1, S - 1, 1, S - 1, R);
      g.arcTo(1, S - 1, 1, 1, R); g.arcTo(1, 1, S - 1, 1, R); g.closePath();
      g.fillStyle = 'rgba(20, 24, 36, 0.94)';
      g.fill();
      g.lineWidth = 1.5;
      g.strokeStyle = accent;
      g.stroke();
      const img = g.getImageData(0, 0, S * r, S * r);
      return [{{ width: img.width, height: img.height, data: new Uint8Array(img.data.buffer) }},
              {{ pixelRatio: r, stretchX: [[R * r, (S - R) * r]], stretchY: [[R * r, (S - R) * r]],
                content: [R * r, 4 * r, (S - R) * r, (S - 4) * r] }}];
    }}

    function applyGlLabels() {{
      if (glMap && glMap.getLayer('venue-labels')) {{
        glMap.setLayoutProperty('venue-labels', 'visibility', glNamesOn() ? 'visible' : 'none');
      }}
    }}

    function openGlVenue(v) {{
      if (!glMap || !v) return;
      if (glPopup) glPopup.remove();
      glPopup = new maplibregl.Popup({{ maxWidth: '300px', offset: 12, className: 'gl-venue-popup' }})
        .setLngLat([v.lng, v.lat]).setHTML(venuePopupHtml(v)).addTo(glMap);
      showVenuePanel(v);
    }}

    function fallBackToLeaflet() {{
      const el = document.getElementById('leaflet-map');
      try {{ if (glMap) glMap.remove(); }} catch (_) {{}}
      glMap = null; glPopup = null; pinMarker = null; mapEngine = 'leaflet';
      if (el) {{ el.classList.remove('gl-map'); el.innerHTML = ''; }}
      loadLeaflet(() => {{ initMap(); mapResize(); updateMapMarkers(); }});
    }}

    function initGlMap(mapEl) {{
      try {{
        glMap = new maplibregl.Map({{
          container: mapEl, style: glStyleUrl(), center: [{map_lng:.4f}, {map_lat:.4f}], zoom: {map_zoom - 1},
          minZoom: 9, maxZoom: 18, attributionControl: {{ compact: true }},
        }});
      }} catch (_) {{
        glMap = null;
        fallBackToLeaflet();
        return;
      }}
      mapEl.classList.add('gl-map');
      mapEl.classList.add('hide-pin-names');  // names start off; the toggle turns them on
      if (typeof updateLabelToggleState === 'function') updateLabelToggleState();
      let styled = false;
      // A style that never loads (Carto down, WebGL lost) falls back to Leaflet; later tile errors don't.
      glMap.on('error', () => {{ if (!styled) fallBackToLeaflet(); }});
      glMap.on('style.load', () => {{ styled = true; addGlLayers(); }});
      glMap.addControl(new maplibregl.NavigationControl({{ visualizePitch: true }}), 'top-right');
      glMap.on('click', (ev) => {{
        if (pinPlacing) placePin(ev.lngLat.lat, ev.lngLat.lng);
      }});
      const onVenue = (ev) => {{
        if (pinPlacing || !ev.features || !ev.features.length) return;
        openGlVenue(mapVenues[ev.features[0].properties.i]);
      }};
      glMap.on('click', 'venue-dots', onVenue);
      glMap.on('click', 'venue-labels', onVenue);
      glMap.on('click', 'venue-dot-count', onVenue);
      glMap.on('click', 'venue-clusters', async (ev) => {{
        if (pinPlacing) return;
        const f = ev.features[0];
        try {{
          const zoom = await glMap.getSource('venues').getClusterExpansionZoom(f.properties.cluster_id);
          glMap.easeTo({{ center: f.geometry.coordinates, zoom }});
        }} catch (_) {{}}
      }});
      ['venue-dots', 'venue-labels', 'venue-clusters'].forEach(id => {{
        glMap.on('mouseenter', id, () => {{ if (!pinPlacing) glMap.getCanvas().style.cursor = 'pointer'; }});
        glMap.on('mouseleave', id, () => {{ glMap.getCanvas().style.cursor = ''; }});
      }});
      drawPin();
      if (pinCoords) glMap.jumpTo({{ center: [pinCoords.lng, pinCoords.lat], zoom: 13 }});  // a shared pin link opens on the pin
    }}

    function initMap() {{
      if (leafletMap || glMap) return;
      const mapEl = document.getElementById('leaflet-map');
      if (!mapEl) return;
      if (mapEngine === 'gl' && window.maplibregl) {{ initGlMap(mapEl); return; }}

      leafletMap = L.map(mapEl, {{
        center: [{map_lat}, {map_lng}],
        zoom: {map_zoom},
        minZoom: 9,
        maxZoom: 18,
      }});

      mapEl.classList.add('osm-dark-tiles');
      const osmUrl = (location.protocol === 'file:')
        ? 'https://tile.openstreetmap.de/{{z}}/{{x}}/{{y}}.png'
        : 'https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png';

      const tiles = L.tileLayer(osmUrl, {{
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
        maxZoom: 19
      }});

      tiles.on('tileerror', function(error) {{
        if (error.tile && error.tile.src && error.tile.src.includes('openstreetmap.org')) {{
          error.tile.src = error.tile.src.replace('tile.openstreetmap.org', 'tile.openstreetmap.de');
        }}
      }});

      tiles.addTo(leafletMap);
      markersLayer = L.layerGroup().addTo(leafletMap);
      updateMapMarkers();
      leafletMap.on('click', (ev) => {{
        if (pinPlacing) placePin(ev.latlng.lat, ev.latlng.lng);
      }});
      drawPin();
      if (pinCoords) leafletMap.setView([pinCoords.lat, pinCoords.lng], 14);  // a shared pin link opens on the pin
    }}

    // The map opens above the feed and is independent of the Category / Near Me choice.
    function toggleMap(forcedState) {{
      switchView((typeof forcedState === 'boolean' ? forcedState : currentView !== 'map') ? 'map' : 'list');
    }}

    function switchView(mode) {{
      currentView = mode;
      if (mode !== 'map' && pinPlacing) cancelPinDrop();
      const mapBtn = document.getElementById('btn-view-map');
      const mapWrapper = document.getElementById('map-view-wrapper');
      const mapStat = document.getElementById('map-venue-stat');
      document.body.classList.toggle('map-open', mode === 'map');

      if (mapBtn) mapBtn.classList.toggle('active', mode === 'map');
      if (mapWrapper) mapWrapper.style.display = (mode === 'map') ? 'flex' : 'none';
      // Shown by updateMapMarkers once the pins are counted: until the map script loads (or if it
      // never does) the header said "0 venues".
      if (mapStat && mode !== 'map') mapStat.hidden = true;

      if (mode === 'map') {{
        loadMapEngine(() => {{
          initMap();
          if (leafletMap || glMap) {{
            mapResize();
            updateMapMarkers();
          }}
        }});
      }}
      stateToHash();
    }}

    function shortenVenueName(name) {{
      if (!name) return '';
      const OVERRIDES = {{
        'Lincoln Center for the Performing Arts': 'Lincoln Center',
        'David Geffen Hall at Lincoln Center': 'David Geffen Hall',
        'Alice Tully Hall at Lincoln Center': 'Alice Tully Hall',
        'Metropolitan Museum of Art': 'The Met',
        'The Metropolitan Museum of Art': 'The Met',
        'Museum of Modern Art (MoMA)': 'MoMA',
        'Museum of the Moving Image': 'Moving Image',
        'American Folk Art Museum': 'Folk Art Museum',
        'Brooklyn Academy of Music': 'BAM',
        'Music Hall of Williamsburg': 'Music Hall of Wmsburg',
        'Brooklyn Paramount Theater': 'BK Paramount',
        'Brooklyn Museum': 'BK Museum',
        'New York Public Library': 'NYPL',
        'New York Botanical Garden': 'NYBG',
        'Brooklyn Botanic Garden': 'BK Botanic',
        'Madison Square Garden': 'MSG',
        'Radio City Music Hall': 'Radio City',
        'The Bell House': 'Bell House',
        "Pete's Candy Store": "Pete's Candy",
        "Baby's All Right": "Baby's All Right",
        'Skinny Dennis': 'Skinny Dennis',
        'Flop House Comedy Club': 'Flop House',
        'Comedy Cellar': 'Comedy Cellar',
        'Village Vanguard': 'Village Vanguard',
        'Blue Note Jazz Club': 'Blue Note',
        'Smalls Jazz Club': 'Smalls Jazz',
        'Mezzrow Jazz Club': 'Mezzrow',
        "S.O.B.'s": "S.O.B.'s",
        'House of Yes': 'House of Yes',
        'Brooklyn Steel': 'BK Steel',
        'Brooklyn Monarch': 'BK Monarch',
        'Webster Hall': 'Webster Hall',
        'Mercury Lounge': 'Mercury Lounge',
        'Bowery Ballroom': 'Bowery Ballroom',
        'Irving Plaza': 'Irving Plaza',
        'Gramercy Theatre': 'Gramercy',
        'Kings Theatre': 'Kings Theatre',
        'Knockdown Center': 'Knockdown Center',
        'Carnegie Hall': 'Carnegie Hall',
      }};
      if (OVERRIDES[name]) return OVERRIDES[name];
      let s = name;
      s = s.replace(/\\s*\\((?:via\\s+[^)]+|NYC|New York)\\)/gi, '');
      s = s.replace(/,?\\s*(?:New York|NYC|Brooklyn|Queens|Manhattan|Bronx|Staten Island)(?:,\\s*NY)?$/gi, '');
      s = s.replace(/\\s+(?:Brewing(?:\\s+Co\\.?)?|Brewery|Booksellers(?:\\s*&\\s*Cafe)?|Music\\s+Hall|Jazz\\s+Club|Center\\s+for\\s+the\\s+Arts)$/gi, '');
      s = s.trim();
      if (s.length > 18 && s.startsWith('The ')) {{
        s = s.slice(4).trim();
      }}
      if (s.length > 18) {{
        s = s.slice(0, 16).trim() + '…';
      }}
      return s;
    }}

    function updateMapMarkers() {{
      if (!glMap && (!leafletMap || !markersLayer)) return;

      const visibleDaySecs = document.body.classList.contains('searching') ? Array.from(document.querySelectorAll('.search-day'))
        : daySections.filter(d => !d.classList.contains('out-of-week') && !d.classList.contains('empty'));
      const venueMap = new Map();

      visibleDaySecs.forEach(day => {{
        const dayDate = day.dataset.date;
        day.querySelectorAll(day.classList.contains('search-day') ? '.event' : '.cities .event:not(.hidden)').forEach(li => {{
          // Unchecked boroughs/categories collapse their section (.empty) without hiding each event
          if (li.closest('.empty')) return;
          const lat = parseFloat(li.dataset.lat);
          const lng = parseFloat(li.dataset.lng);
          if (isNaN(lat) || isNaN(lng)) return;

          const vName = li.dataset.venueName || li.dataset.venue || 'Venue';
          const key = `${{lat.toFixed(4)}},${{lng.toFixed(4)}}`;
          if (!venueMap.has(key)) {{
            venueMap.set(key, {{
              lat, lng,
              name: vName,
              neighborhood: li.dataset.neighborhood || subareaLabel(li) || '',
              events: []
            }});
          }}

          const linkEl = li.querySelector('.what a');
          const title = linkEl ? linkEl.textContent.trim() : (li.querySelector('.what')?.textContent || '');
          const url = linkEl ? linkEl.getAttribute('href') : '';
          const when = li.querySelector('.when')?.textContent.trim() || '';
          const price = li.querySelector('.price')?.textContent.trim() || '';
          const isFree = li.dataset.free === 'true';
          const pill = li.querySelector('.cat-pill');
          // The category's own color, not the pill's text color: the light theme mixes that with black, and
          // MapLibre can't read a color-mix() result, so it drew every pin black.
          const color = (pill && getComputedStyle(pill).getPropertyValue('--cat-c').trim()) || '';

          venueMap.get(key).events.push({{
            title, url, when, price, isFree, date: dayDate, color
          }});
        }});
      }});

      const countBadge = document.getElementById('map-venue-count');
      if (countBadge) countBadge.textContent = venueMap.size;
      const venueNoun = document.getElementById('map-venue-noun');
      if (venueNoun) venueNoun.textContent = venueMap.size === 1 ? 'venue' : 'venues';
      const venueStat = document.getElementById('map-venue-stat');
      if (venueStat) venueStat.hidden = !venueMap.size || currentView !== 'map';

      mapVenues = Array.from(venueMap.values());
      mapVenues.forEach(v => {{
        const n = {{}};
        v.events.forEach(ev => {{ if (ev.color) n[ev.color] = (n[ev.color] || 0) + 1; }});
        const top = Object.keys(n).sort((a, b) => n[b] - n[a])[0];
        v.color = top || '#5d9bff';
      }});
      if (glMap) {{
        const src = glMap.getSource('venues');
        if (src) src.setData(glVenueData());
        return;
      }}

      markersLayer.clearLayers();
      venueMap.forEach(v => {{
        const count = v.events.length;
        const shortName = shortenVenueName(v.name);
        const icon = L.divIcon({{
          className: 'custom-venue-icon',
          html: `<div class="venue-marker" data-key="${{v.lat.toFixed(4)}},${{v.lng.toFixed(4)}}" title="${{escapeHTML(v.name)}} (${{count}} event${{count === 1 ? '' : 's'}})"><span class="pin-name">${{escapeHTML(shortName)}}</span><span class="pin-count">${{count}}</span></div>`,
          iconSize: null,
          iconAnchor: [0, 0],
        }});

        const marker = L.marker([v.lat, v.lng], {{ icon: icon }});

        const popupHtml = venuePopupHtml(v);
        marker.bindPopup(popupHtml, {{ maxWidth: 300 }});
        marker.on('click', () => {{
          showVenuePanel(v);
        }});
        markersLayer.addLayer(marker);
      }});
    }}

    function venuePopupHtml(v) {{
      let popupHtml = `<div class="map-popup">
          <div class="popup-head">
            <strong>${{escapeHTML(v.name)}}</strong>
            ${{v.neighborhood ? `<span class="popup-neighborhood">📍 ${{escapeHTML(v.neighborhood)}}</span>` : ''}}
          </div>
          <div class="popup-events">`;

        v.events.slice(0, 5).forEach(ev => {{
          popupHtml += `<div class="popup-event-item">
            <span class="popup-time">${{escapeHTML(ev.when)}}</span>
            <a href="${{escapeHTML(ev.url)}}" target="_blank" rel="noopener" class="popup-title">${{escapeHTML(ev.title)}}</a>
            ${{ev.price ? `<span class="popup-price ${{ev.isFree ? 'free' : ''}}">${{escapeHTML(ev.price)}}</span>` : ''}}
          </div>`;
        }});
        if (v.events.length > 5) {{
          popupHtml += `<div class="popup-more">+ ${{v.events.length - 5}} more events</div>`;
        }}
        const mapsQuery = encodeURIComponent(`${{v.name}}, {maps_suffix}`);
        popupHtml += `</div>
          <div class="popup-foot">
            <a href="https://www.google.com/maps/search/?api=1&query=${{mapsQuery}}" target="_blank" rel="noopener" class="popup-dir-link">Google Maps Directions ↗</a>
          </div>
        </div>`;

      return popupHtml;
    }}

    function showVenuePanel(v) {{
      uxHotCards(`${{v.lat.toFixed(4)}},${{v.lng.toFixed(4)}}`, true);
      const panel = document.getElementById('map-selected-venue');
      if (!panel) return;
      document.getElementById('panel-venue-name').textContent = v.name;
      document.getElementById('panel-venue-sub').textContent = v.neighborhood ? `📍 ${{v.neighborhood}} · ${{v.events.length}} event(s)` : `${{v.events.length}} event(s)`;

      const list = document.getElementById('panel-events-list');
      list.innerHTML = v.events.map(ev => `
        <li class="popup-event-item">
          <span class="popup-time">${{escapeHTML(ev.when)}}</span>
          <a href="${{escapeHTML(ev.url)}}" target="_blank" rel="noopener" class="popup-title">${{escapeHTML(ev.title)}}</a>
          ${{ev.price ? `<span class="popup-price ${{ev.isFree ? 'free' : ''}}">${{escapeHTML(ev.price)}}</span>` : ''}}
        </li>
      `).join('');
      panel.style.display = 'block';
    }}


    function updateSearchUI() {{
      const val = searchInput.value.trim();
      if (searchClear) searchClear.hidden = !val;
      if (searchKbd) searchKbd.hidden = !!val;
      if (searchStatus && searchCount) {{
        if (val && !uxSearchAll()) {{
          const matched = document.querySelectorAll('main > .day:not(.out-of-week) .cities .event:not(.hidden)').length;
          searchCount.textContent = matched;
          searchStatus.hidden = false;
        }} else {{
          searchStatus.hidden = true;
        }}
      }}
    }}

    function updateMobileBadge() {{
      const isCatFiltered = isCatFilteredFn();
      const allVenues = venueBoxes.length;
      const chkVenues = Array.from(venueBoxes).filter(b => b.checked).length;
      const citiesDefault = isDefaultCities(Array.from(cityBoxes).filter(b => b.checked).map(b => b.value));
      const allRecurs = recurBoxes.length;
      const chkRecurs = Array.from(recurBoxes).filter(b => b.checked).length;
      const isFree = freeOnlyChk && freeOnlyChk.checked;
      const isLgbtq = lgbtqOnlyChk && lgbtqOnlyChk.checked;
      const isPicks = picksOnlyChk && picksOnlyChk.checked;
      const showsSoldout = skipSoldoutChk && !skipSoldoutChk.checked;
      const isTimeFiltered = (timeFrom !== null || timeTo !== null);
      const isGenreFiltered = Array.from(genreBoxes).some(b => !b.checked) || Array.from(artsBoxes).some(b => !b.checked);
      const isFiltered = isCatFiltered || isGenreFiltered || (chkVenues < allVenues) || !citiesDefault || (chkRecurs < allRecurs) || isFree || isLgbtq || isPicks || showsSoldout || starredOnly || isTimeFiltered || (activeSubarea !== 'all') || (searchInput && !!searchInput.value.trim());


      const resetBar = document.getElementById('reset-filters-bar');
      if (resetBar) {{
        resetBar.style.display = isFiltered ? 'block' : 'none';
      }}
      const noEventsResetBtn = document.getElementById('no-events-reset-btn');
      if (noEventsResetBtn) {{
        noEventsResetBtn.style.display = isFiltered ? 'inline-block' : 'none';
      }}

      const venueFilterCount = document.getElementById('venue-filter-count');
      if (venueFilterCount) {{
        if (chkVenues > 0 && chkVenues < allVenues) {{
          venueFilterCount.textContent = `${{chkVenues}} selected`;
          venueFilterCount.style.display = 'inline';
        }} else {{
          venueFilterCount.style.display = 'none';
        }}
      }}
    }}

    function buildStateHash() {{
      const params = new URLSearchParams();
      const q = searchInput.value.trim();
      if (q) params.set('q', q);
      if (nearMeActive && pinCoords) params.set('pin', `${{pinCoords.lat}},${{pinCoords.lng}}`);

      if (isCatFilteredFn()) {{
        const checkedCats = Array.from(catBoxes).filter(b => b.checked).map(b => b.value);
        if (checkedCats.length === catBoxes.length) params.set('cat', 'all');
        else params.set('cat', checkedCats.length ? checkedCats.join(',') : 'none');
      }}
      const checkedGenres = Array.from(genreBoxes).filter(b => b.checked).map(b => b.value);
      if (checkedGenres.length < genreBoxes.length) params.set('genre', checkedGenres.length ? checkedGenres.join(',') : 'none');
      const checkedArts = Array.from(artsBoxes).filter(b => b.checked).map(b => b.value);
      if (checkedArts.length < artsBoxes.length) params.set('arts', checkedArts.length ? checkedArts.join(',') : 'none');

      const checkedCities = Array.from(cityBoxes).filter(b => b.checked).map(b => b.value);
      if (checkedCities.length > 0 && !isDefaultCities(checkedCities)) params.set('city', checkedCities.join(','));
      // With neighborhoods picked the link always names the boroughs too: the others show whole
      if (uxHoods().length) {{ params.set('city', checkedCities.join(',')); params.set('sub', uxHoods().join(',')); }}

      const allRecurs = Array.from(recurBoxes).map(b => b.value);
      const checkedRecurs = Array.from(recurBoxes).filter(b => b.checked).map(b => b.value);
      if (checkedRecurs.length > 0 && checkedRecurs.length < allRecurs.length) params.set('recur', checkedRecurs.join(','));

      const allVenues = Array.from(venueBoxes).map(b => b.value);
      const checkedVenues = Array.from(venueBoxes).filter(b => b.checked).map(b => b.value);
      if (checkedVenues.length > 0 && checkedVenues.length < allVenues.length) params.set('venues', checkedVenues.join(';'));

      if (freeOnlyChk && freeOnlyChk.checked) params.set('free', '1');
      if (lgbtqOnlyChk && lgbtqOnlyChk.checked) params.set('lgbtq', '1');
      if (picksOnlyChk && picksOnlyChk.checked) params.set('picks', '1');
      if (uxByTime) params.set('order', 'time');
      if (q && uxViewOnly) params.set('scope', 'view');
      if (skipSoldoutChk && !skipSoldoutChk.checked) params.set('soldout', '1');
      if (starredOnly) params.set('saved', '1');
      if (timeFrom !== null || timeTo !== null) {{
        if (timeFrom !== null) params.set('from', formatMinutesToHHMM(timeFrom));
        if (timeTo !== null) params.set('to', formatMinutesToHHMM(timeTo));
      }}

      if (timeFilter !== 'today') params.set('t', timeFilter);
      if (timeFilter === 'range' && rangeStart && rangeEnd) {{
        params.set('d', rangeStart);
        params.set('d_end', rangeEnd);
      }} else if ((timeFilter === 'day' || timeFilter === 'week') && fmtISO(anchor) !== todayISO) {{
        params.set('d', fmtISO(anchor));
      }}
      if (currentView !== 'list') params.set('v', currentView);
      if (showPastToday) params.set('past', '1');

      return params.toString();
    }}

    function stateToHash() {{
      const hash = buildStateHash();
      history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);
    }}

    function hashToState() {{
      const hash = location.hash.slice(1);
      const params = hash ? new URLSearchParams(hash) : null;

      if (window.__DEFAULT_HIGHLIGHTS__ && !(params && params.has('picks'))) {{
        if (picksOnlyChk) picksOnlyChk.checked = true;
        if (!(params && params.has('t'))) {{
          timeFilter = 'all';
          showAll = true;
        }}
      }}

      if (params) {{
        if (params.has('q')) searchInput.value = params.get('q');
        if ((params.get('free') === '1' || params.get('free') === '2') && freeOnlyChk) freeOnlyChk.checked = true;
        if (params.get('lgbtq') === '1' && lgbtqOnlyChk) lgbtqOnlyChk.checked = true;
        if (params.get('picks') === '1' && picksOnlyChk) picksOnlyChk.checked = true;
        uxByTime = params.get('order') === 'time';
        uxViewOnly = params.get('scope') === 'view';
        if (params.get('soldout') === '1' && skipSoldoutChk) skipSoldoutChk.checked = false;
        if (params.get('saved') === '1') starredOnly = true;
        if (params.get('past') === '1') showPastToday = true;
        if (params.get('v') === 'map') {{
          switchView('map');
        }}
        const pinParam = params.has('pin') ? params.get('pin').split(',').map(Number) : null;
        if (pinParam && pinParam.length === 2 && pinParam.every(n => isFinite(n)) &&
            Math.abs(pinParam[0]) <= 90 && Math.abs(pinParam[1]) <= 180) {{
          pinCoords = {{ lat: pinParam[0], lng: pinParam[1] }};
          nearMeActive = true;
          updatePinUI();
          switchView('map');
        }}

        if (params.has('from') || params.has('tfrom') || params.has('to') || params.has('tto')) {{
          const f = params.get('from') || params.get('tfrom');
          const t = params.get('to') || params.get('tto');
          setTimeRange(f, t, true);
        }} else {{
          setTimeRange(null, null, true);
        }}

        if (params.has('t')) {{
          timeFilter = params.get('t');
          showAll = (timeFilter === 'all');
        }}

        if (params.has('cat')) {{
          const catVal = params.get('cat');
          if (catVal === 'all') catBoxes.forEach(b => {{ b.checked = true; }});
          else if (catVal === 'none') catBoxes.forEach(b => {{ b.checked = false; }});
          else {{
            const vals = expandLegacy(catVal.split(','));
            catBoxes.forEach(b => {{ b.checked = vals.has(b.value); }});
          }}
        }}
        {{
          const gVal = params.get('genre');
          const gVals = gVal ? new Set(gVal.split(',')) : null;
          genreBoxes.forEach(b => {{ b.checked = !gVals || gVals.has(b.value); }});
          const aVal = params.get('arts');
          const aVals = aVal ? new Set(aVal.split(',')) : null;
          const artsOn = (Array.from(catBoxes).find(b => b.value === ARTS_BUCKET) || {{}}).checked !== false;
          artsBoxes.forEach(b => {{ b.checked = artsOn && (!aVals || aVals.has(b.value)); }});
          syncSubgenreUI();
        }}

        if (params.has('city')) {{
          const vals = new Set(params.get('city').split(','));
          cityBoxes.forEach(b => {{ b.checked = vals.has(b.value); }});
        }} else {{
          setDefaultCities();
        }}

        if (params.has('sub')) {{
          activeSubarea = params.get('sub');
          uxFixHoods(params.has('city'));
        }} else {{
          activeSubarea = 'all';
        }}

        if (params.has('recur')) {{
          const vals = new Set(params.get('recur').split(','));
          recurBoxes.forEach(b => {{ b.checked = vals.has(b.value); }});
        }}

        if (params.has('venues')) {{
          const rawVenues = params.get('venues').split(';').map(s => s.trim()).filter(Boolean);
          const vals = new Set(rawVenues);
          venueBoxes.forEach(b => {{ b.checked = vals.has(b.value); }});
          try {{
            localStorage.setItem('{storage_prefix}nyc_saved_venues', JSON.stringify(Array.from(vals)));
          }} catch (_) {{}}
        }}

        if (params.has('d')) {{
          const d = params.get('d');
          if (d === 'all') {{
            showAll = true;
            timeFilter = 'all';
          }} else if (params.has('d_end')) {{
            rangeStart = d;
            rangeEnd = params.get('d_end');
            timeFilter = 'range';
            showAll = false;
            anchor = parseISO(rangeStart);
            calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
          }} else {{
            anchor = parseISO(d);
            calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
            if (!params.has('t')) {{
              if (d === todayISO) {{
                timeFilter = 'today';
                showAll = false;
              }} else if (d === fmtISO(addDays(parseISO(todayISO), 1))) {{
                timeFilter = 'tomorrow';
                showAll = false;
              }} else {{
                timeFilter = 'day';
                showAll = false;
              }}
            }}
          }}
        }}
      }}

      if (!params || !params.has('city')) uxRestoreArea();

      // Category choices made on an earlier visit (someone who turned Dance Classes on shouldn't
      // have to do it every time). A link that names its categories wins. Boxes the saved choice
      // doesn't mention, such as a category added since, keep their default.
      if (!params || !params.has('cat')) {{
        try {{
          const savedCats = JSON.parse(localStorage.getItem('{storage_prefix}nyc_saved_cats') || 'null');
          if (savedCats && Array.isArray(savedCats.on) && Array.isArray(savedCats.off)) {{
            const on = expandLegacy(savedCats.on), off = uxSavedOff(savedCats, expandLegacy(savedCats.off), catBoxes, isDefaultCat);
            catBoxes.forEach(b => {{ b.checked = on.has(b.value) || (!off.has(b.value) && isDefaultCat(b)); }});
          }}
        }} catch (_) {{}}
      }}

      if (!params || !params.has('venues')) {{
        try {{
          const saved = JSON.parse(localStorage.getItem('{storage_prefix}nyc_saved_venues') || 'null');
          if (Array.isArray(saved) && saved.length > 0 && saved.length < venueBoxes.length) {{
            const savedSet = new Set(saved);
            venueBoxes.forEach(b => {{ b.checked = savedSet.has(b.value); }});
          }}
        }} catch (_) {{}}
      }}
    }}

    function apply(syncHash) {{
      // My Schedule shows everything saved, whatever the category and borough boxes say.
      const boxOn = b => starredOnly || b.checked;
      const cats = new Set(Array.from(catBoxes).filter(boxOn).map(b => b.value));
      const genres = new Set(Array.from(genreBoxes).filter(boxOn).map(b => b.value));
      const allGenresOn = genres.size === genreBoxes.length;
      const arts = new Set(Array.from(artsBoxes).filter(boxOn).map(b => b.value));
      const allArtsOn = arts.size === artsBoxes.length;
      const genreOkFor = (bucket, genre, cat) => (bucket === ARTS_BUCKET)
        ? (allArtsOn || arts.has(artKey(cat)))
        : (allGenresOn || bucket !== MUSIC_BUCKET || (!!genre && genres.has(genre)));
      const venues = new Set(Array.from(venueBoxes).filter(boxOn).map(b => b.value));
      const recurs = new Set(Array.from(recurBoxes).filter(boxOn).map(b => b.value));
      const cities = new Set(Array.from(cityBoxes).filter(boxOn).map(b => b.value));
      const starDates = starredOnly ? new Set(Array.from(starredEvents).map(k => k.split('|')[0])) : null;
      const searchText = searchInput.value.trim().toLowerCase();
      const searchWords = uxQueryWords(searchText);
      if (uxSearchMode()) {{   // results from every date take the place of the day list
        renderCal(); updateWeekLabel(); updateScheduleBar(); updateLocChipsUI(); updateSearchUI(); updateMobileBadge(); uxSync(0);
        if (syncHash !== false) stateToHash();
        return;
      }}
      // Searching or viewing saved events shows sold-out listings even while they're skipped.
      const skipSoldout = !!(skipSoldoutChk && skipSoldoutChk.checked) && !searchText && !starredOnly;
      const freeOnly = freeOnlyChk ? freeOnlyChk.checked : false;
      const lgbtqOnly = lgbtqOnlyChk ? lgbtqOnlyChk.checked : false;
      const picksOnly = picksOnlyChk ? picksOnlyChk.checked : false;
      const week = new Set(weekDates());

      const nowEpoch = Math.floor(Date.now() / 1000);
      const noEndCutoff = nowEpoch - {NO_END_HOURS * 3600};
      const todayDate = parseISO(todayISO);
      const weekend = new Set(timeFilter === 'weekend' ? weekendDates() : []);
      const yesterdayISO = fmtISO(addDays(todayDate, -1));
      const tomorrowISO = fmtISO(addDays(todayDate, 1));
      const anchorISO = fmtISO(anchor);

      let hiddenPastCount = 0;
      let totalVisible = 0;
      let totalTodayEventsCount = 0;
      let visibleTonightCount = 0;

      // Load the deferred weeks this view needs ("all dates" and search need every week)
      if (!deferredHydrated) {{
        if (starredOnly) {{
          const loaded = new Set(daySections.map(d => d.dataset.date));
          const missing = Array.from(starDates).filter(dt => eventDates.has(dt) && !loaded.has(dt));
          if (missing.length) ensureDeferredDaysHydrated(missing);
        }} else if (timeFilter === 'all' || showAll || (searchText.length > 0 && !uxIndexUrl)) {{
          ensureDeferredDaysHydrated(null);
        }} else {{
          const wanted = timeFilter === 'today' ? [yesterdayISO, todayISO]
            : timeFilter === 'tomorrow' ? [tomorrowISO]
            : timeFilter === 'weekend' ? Array.from(weekend)
            : timeFilter === 'day' ? [anchorISO]
            : timeFilter === 'range' ? rangeDates()
            : Array.from(week || []);
          const loaded = new Set(daySections.map(d => d.dataset.date));
          const missing = wanted.filter(dt => eventDates.has(dt) && !loaded.has(dt));
          if (missing.length) ensureDeferredDaysHydrated(missing);
        }}
        if (starredOnly || Array.from(cities).some(c => !INLINE_CITIES.has(c))) loadRestOfToday();
      }}

      // Determine active days first so we only filter DOM nodes inside visible days
      const activeDays = daySections.filter(day => {{
        const date = day.dataset.date;
        let inTime = true;
        if (starredOnly) {{
          inTime = starDates.has(date);
        }} else if (timeFilter === 'today') {{
          inTime = (date === todayISO || date === yesterdayISO);
        }} else if (timeFilter === 'tomorrow') {{
          inTime = (date === tomorrowISO);
        }} else if (timeFilter === 'weekend') {{
          inTime = weekend.has(date);
        }} else if (timeFilter === 'day') {{
          inTime = (date === anchorISO);
        }} else if (timeFilter === 'week') {{
          inTime = (date === 'tba' || week.has(date));
        }} else {{
          inTime = (timeFilter === 'range' && rangeStart && rangeEnd)
            ? (date >= rangeStart && date <= rangeEnd)
            : (showAll || date === 'tba' || week.has(date));
        }}
        day.classList.toggle('out-of-week', !inTime);
        return inTime;
      }});

      activeDays.forEach(day => {{
        const date = day.dataset.date;
        const isToday = (date === todayISO);
        const isYesterday = (date === yesterdayISO);
        const isPastDay = Boolean(date && date !== 'tba' && date < todayISO);

        // Walk day -> borough section -> category bucket, skipping whole containers that are
        // filtered out, caching each card's parsed attributes, and touching the DOM only when a
        // card's visibility or a count actually changes.
        const setCount = (el, n) => {{ if (el && el._val !== n) {{ el._val = n; el.textContent = n; }} }};
        const startLabel = (mins) => {{
          if (mins < 0) return 'All Day / TBA';
          const h = Math.floor(mins / 60), mm = mins % 60;
          const h12 = h % 12 || 12, ap = h < 12 ? 'AM' : 'PM';
          return mm ? `${{h12}}:${{String(mm).padStart(2, '0')}} ${{ap}}` : `${{h12}} ${{ap}}`;
        }};
        const pruneEvents = (container, events) => {{
          if (container._pruned) return;
          container._pruned = true;
          events.forEach(li => {{
            if (li._meta && !li._meta.hidden) {{ li._meta.hidden = true; li.classList.add('hidden'); }} else if (!li._meta) li.classList.add('hidden');
          }});
        }};
        let dayVisible = 0;
        const citySections = day._citySections || (day._citySections = Array.from(day.querySelectorAll('.cities .city-section')));
        citySections.forEach(sec => {{
          const buckets = sec._buckets || (sec._buckets = Array.from(sec.querySelectorAll('.bucket')));
          const secEvents = sec._events || (sec._events = Array.from(sec.querySelectorAll('.event')));
          const secCity = sec.dataset.city;
          if (secCity && !cities.has(secCity)) {{
            pruneEvents(sec, secEvents);
            buckets.forEach(b => {{ b._pruned = true; b.classList.add('empty'); setCount(b._countEl || (b._countEl = b.querySelector('.bucket-head .count')), 0); }});
            sec.classList.add('empty');
            setCount(sec._countEl || (sec._countEl = sec.querySelector('.city-head .count')), 0);
            return;
          }}
          sec._pruned = false;
          let cityVisible = 0;
          buckets.forEach(b => {{
            const events = b._events || (b._events = Array.from(b.querySelectorAll('.event')));
            const countEl = b._countEl || (b._countEl = b.querySelector('.bucket-head .count'));
            if (!cats.has(b.dataset.bucket)) {{
              pruneEvents(b, events);
              b.classList.add('empty');
              setCount(countEl, 0);
              return;
            }}
            b._pruned = false;
            let bucketVisible = 0;
            const shows = new Map(), shown = [];
            events.forEach(li => {{
              let m = li._meta;
              if (!m) {{
                const tm = li.dataset.timeMins;
                m = li._meta = {{
                  bucket: li.dataset.bucket,
                  genre: li.dataset.genre || '',
                  cat: li.dataset.cat || '',
                  venue: li.dataset.venue,
                  presenter: li.dataset.presenter || '',
                  recur: li.dataset.recur,
                  city: li.dataset.city,
                  subarea: li.dataset.subarea,
                  free: li.dataset.free === 'true',
                  lgbtq: li.dataset.lgbtq === 'true',
                  soldout: li.dataset.soldout === 'true',
                  timeMins: tm ? parseInt(tm, 10) : -1,
                  epoch: li.dataset.epoch ? parseInt(li.dataset.epoch, 10) : 0,
                  endEpoch: li.dataset.endEpoch ? parseInt(li.dataset.endEpoch, 10) : 0,
                  hasAltTime: !!li.querySelector('.when-alt, .also-on'),
                  chip: null,
                  wt: false,
                  show: li.dataset.show || '',
                  text: null,
                  hidden: li.classList.contains('hidden'),
                  past: li.classList.contains('past-time'),
                }};
              }}
              // a real true/false: '' here (no presenter) counted the card as hidden without ever hiding it
              const venueOk = venues.has(m.venue) || (!!m.presenter && venues.has(m.presenter));
              const recurOk = recurs.has(m.recur);
              const cityOk = cities.has(m.city);
              const subareaOk = uxHoodOk(m.city, m.subarea);
              const freeOk = !freeOnly || m.free;
              const lgbtqOk = !lgbtqOnly || m.lgbtq;
              const picksOk = !picksOnly || li.dataset.highlight === 'true';
              const soldoutOk = !skipSoldout || !m.soldout;
              const starOk = !starredOnly || starredEvents.has(eventKey(li));
              const searchOk = !searchWords.length || uxCardMatches(li, m, searchWords);

              let todOk = true;
              if (timeFrom !== null || timeTo !== null) {{
                if (m.timeMins >= 0) {{
                  if (timeFrom !== null && m.timeMins < timeFrom) todOk = false;
                  if (timeTo !== null && m.timeMins > timeTo) todOk = false;
                }} else {{
                  todOk = false;
                }}
              }}

              // Over once it ends; with no (believable) end time, three hours after it starts (NO_END_HOURS).
              // Carry over still-live events from yesterday across midnight (10-11 PM starts or events with an end time past midnight).
              const stillLiveFromYesterday = isYesterday && m.epoch > 0 &&
                (m.endEpoch > 0 ? m.endEpoch > nowEpoch : m.epoch >= noEndCutoff);
              const isPastTime = isToday && m.epoch > 0 && (m.endEpoch > 0 ? m.endEpoch <= nowEpoch : m.epoch < noEndCutoff);
              const isPast = (isPastDay && !stillLiveFromYesterday) || isPastTime;
              if (isToday && m.epoch > 0) totalTodayEventsCount++;
              if (m.past !== isPast) {{ m.past = isPast; li.classList.toggle('past-time', isPast); }}

              let timePastOk = true;
              if (isPast && !starredOnly) {{
                if (isPastDay) {{
                  timePastOk = false;
                }} else if (!showPastToday) {{
                  timePastOk = false;
                  hiddenPastCount++;
                }}
              }}

              const genreOk = genreOkFor(m.bucket, m.genre, m.cat);
              let isVisible = genreOk && venueOk && recurOk && cityOk && subareaOk && searchOk && freeOk && lgbtqOk && picksOk && soldoutOk && starOk && todOk && timePastOk;
              if (isVisible && m.show && !starredOnly) {{
                const first = shows.get(m.show);
                if (first && uxStarted(first.li) && !uxStarted(li)) {{
                  // The early show is under way: the next one is the card now.
                  uxShowTimes(first.li, []);
                  first.li._meta.hidden = true; first.li.classList.add('hidden');
                  shown.splice(shown.indexOf(first.li), 1); bucketVisible--;
                  first.li = li; first.times = [];
                }} else if (first) {{ first.times.push({{ li, mins: m.timeMins, t: startLabel(m.timeMins) }}); isVisible = false; }}
                else shows.set(m.show, {{ li, times: [] }});
              }}
              if (m.hidden === isVisible) {{ m.hidden = !isVisible; li.classList.toggle('hidden', !isVisible); }}
              if (isVisible) {{
                bucketVisible++;
                shown.push(li);
                if ((isToday || stillLiveFromYesterday) && !isPast) visibleTonightCount++;
              }}
            }});
            shows.forEach(s => uxShowTimes(s.li, s.times));
            uxLimitBucket(b, shown);
            b.classList.toggle('empty', bucketVisible === 0);
            setCount(countEl, bucketVisible);
            cityVisible += bucketVisible;
          }});
          sec.classList.toggle('empty', cityVisible === 0);
          setCount(sec._countEl || (sec._countEl = sec.querySelector('.city-head .count')), cityVisible);
          dayVisible += cityVisible;
        }});

        const visible = dayVisible;
        day.classList.toggle('empty', visible === 0);
        setCount(day._countEl || (day._countEl = day.querySelector('h2 .count')), visible);

        // Proximity calculation & Near Me sorting (only when Near Me button was clicked)
        const nearStream = day.querySelector('.near-me-stream');
        const citiesDiv = day.querySelector('.cities');

        if (nearStream && citiesDiv) {{
          const origin = nearMeActive ? nearOrigin() : null;
          if (origin) {{
            citiesDiv.style.display = 'none';
            nearStream.style.display = 'block';

            // Always query the master list of visible events in citiesDiv
            const visibleEvents = Array.from(citiesDiv.querySelectorAll('.event:not(.hidden)')).filter(ev => !ev.closest('.empty'));

            const eventDistances = [];
            visibleEvents.forEach(ev => {{
              const lat = parseFloat(ev.dataset.lat);
              const lng = parseFloat(ev.dataset.lng);
              let dist = 99999;
              if (!isNaN(lat) && !isNaN(lng)) {{
                dist = haversineMiles(origin.lat, origin.lng, lat, lng);
              }}
              const timeMins = parseInt(ev.dataset.timeMins || '9999', 10);
              eventDistances.push({{ ev: ev, dist: dist, timeMins: timeMins }});
            }});

            eventDistances.sort((a, b) => {{
              if (a.dist !== b.dist) return a.dist - b.dist;
              return a.timeMins - b.timeMins;
            }});

            const locatedCount = eventDistances.filter(item => item.dist < 9999).length;

            let banner = nearStream.querySelector('.near-stream-banner');
            if (!banner) {{
              banner = document.createElement('div');
              banner.className = 'near-stream-banner';
              nearStream.appendChild(banner);
            }}
            const fromPin = origin.kind === 'pin';
            banner.innerHTML = `
              <div class="near-stream-info">
                <span class="chip-icon">${{fromPin ? '📌' : '📍'}} </span>
                <span><strong>Sorted by distance from ${{fromPin ? 'your pin' : 'your location'}}</strong> (${{locatedCount}} events nearby)</span>
              </div>
              <div class="near-stream-actions">
                ${{fromPin ? '<button type="button" class="near-stream-clear-btn" id="btn-move-pin">Move Pin</button>' : ''}}
                <button type="button" class="near-stream-clear-btn" id="btn-reset-near">Reset to Category View</button>
              </div>
            `;

            // Our hand picks within a mile lead, the closest three, one to a venue. Nothing else fills the
            // block: with no pick that close there is none.
            nearStream.querySelectorAll('.near-picks, .near-head').forEach(x => x.remove());
            const pickVenues = new Set();
            const picks = eventDistances.filter(item => {{
              const venue = item.ev.dataset.venueName || `${{item.ev.dataset.lat}},${{item.ev.dataset.lng}}`;
              if (item.dist > NEAR_PICK_MILES || !item.ev.dataset.highlight || item.ev.classList.contains('past-time') || pickVenues.has(venue)) return false;
              pickVenues.add(venue);
              return true;
            }}).slice(0, NEAR_PICK_COUNT);

            let list = nearStream.querySelector('.near-events-list:not(.near-picks)');
            if (!list) {{
              list = document.createElement('ul');
              list.className = 'near-events-list';
              nearStream.appendChild(list);
            }}
            list.innerHTML = '';

            const addTo = (target, item) => {{
              // Clone the element so the master list in citiesDiv remains 100% intact
              const clone = item.ev.cloneNode(true);
              clone.classList.remove('hidden', 'over');
              const bucket = item.ev.closest('.bucket');
              if (bucket) clone.style.setProperty('--row-c', bucket.style.getPropertyValue('--accent'));

              if (item.dist < 9999) {{
                const away = origin.kind === 'pin' ? 'from pin' : 'away';
                const dStr = item.dist < 0.1 ? `< 0.1 mi` : `${{item.dist.toFixed(1)}} mi`;
                let badge = clone.querySelector('.dist-badge');
                if (!badge) {{
                  badge = document.createElement('span');
                  badge.className = 'dist-badge';
                  const vTag = clone.querySelector('.venue-tag');
                  if (vTag) (vTag.querySelector('.vt2') || vTag).insertBefore(badge, vTag.querySelector('.cal-btn'));
                }}
                badge.title = `${{item.dist.toFixed(2)}} miles ${{away}}`;
                badge.innerHTML = `<span class="chip-icon">📍 </span>${{dStr}}<span class="dist-word"> ${{away}}</span>`;
              }}

              target.appendChild(clone);
            }};
            if (picks.length) {{
              const head = text => {{
                const h = document.createElement('h3');
                h.className = 'near-head';
                h.textContent = text;
                return h;
              }};
              const top = document.createElement('ul');
              top.className = 'near-events-list near-picks';
              picks.forEach(item => addTo(top, item));
              list.before(head(fromPin ? 'Top picks near your pin' : 'Top picks near you'), top, head('Everything else, nearest first'));
            }}
            eventDistances.filter(item => !picks.includes(item)).forEach(item => addTo(list, item));
          }} else if (uxByTime) {{
            uxTimeStream(day, nearStream, citiesDiv);
          }} else {{
            nearStream.style.display = 'none';
            nearStream.innerHTML = '';
            citiesDiv.style.display = 'block';
          }}
        }}
        totalVisible += dayVisible;
      }});

      daySections.filter(d => !activeDays.includes(d)).forEach(day => {{
        const nearStream = day.querySelector('.near-me-stream');
        const citiesDiv = day.querySelector('.cities');
        if (nearStream && citiesDiv) {{
          nearStream.style.display = 'none';
          nearStream.innerHTML = '';
          citiesDiv.style.display = 'block';
        }}
      }});

      totalVisible -= uxFoldLastNight(yesterdayISO, !deferredHydrated && deferredChunks.some(c => c.state === 'loading'));

      // Update past events notice banner
      const pastBanner = document.getElementById('past-events-banner');
      if (pastBanner) {{
        const showBanner = (timeFilter === 'today' || (timeFilter === 'all' && showAll)) && (hiddenPastCount > 0 || showPastToday);
        if (showBanner && (hiddenPastCount > 0 || (showPastToday && totalTodayEventsCount > 0))) {{
          pastBanner.style.display = 'flex';
          const badge = document.getElementById('past-banner-badge');
          const text = document.getElementById('past-banner-text');
          const toggleBtn = document.getElementById('btn-toggle-past');
          const tomorrowBtn = document.getElementById('btn-banner-tomorrow');

          if (!showPastToday) {{
            if (visibleTonightCount === 0 && hiddenPastCount > 0) {{
              if (badge) {{ badge.textContent = 'That’s today'; badge.className = 'past-banner-badge badge-done'; }}
              if (text) {{ text.innerHTML = `Everything listed for today is over or well under way. <strong>${{hiddenPastCount}}</strong> earlier event${{hiddenPastCount === 1 ? ' is' : 's are'}} hidden.`; }}
              if (toggleBtn) {{ toggleBtn.textContent = 'Show them'; }}
              if (tomorrowBtn) {{ tomorrowBtn.style.display = 'inline-block'; }}
            }} else {{
              if (badge) {{ badge.textContent = 'Earlier today'; badge.className = 'past-banner-badge'; }}
              if (text) {{ text.innerHTML = `<strong>${{hiddenPastCount}}</strong> earlier event${{hiddenPastCount === 1 ? '' : 's'}} hidden`; }}
              if (toggleBtn) {{ toggleBtn.textContent = 'Show them'; }}
              if (tomorrowBtn) {{ tomorrowBtn.style.display = 'none'; }}
            }}
          }} else {{
            if (badge) {{ badge.textContent = 'All Day'; badge.className = 'past-banner-badge badge-all'; }}
            if (text) {{ text.innerHTML = `Showing everything for today, including what's already over.`; }}
            if (toggleBtn) {{ toggleBtn.textContent = 'Hide earlier events'; }}
            if (tomorrowBtn) {{ tomorrowBtn.style.display = 'none'; }}
          }}
        }} else {{
          pastBanner.style.display = 'none';
        }}
      }}

      const ongoingEl = document.querySelector('.ongoing');
      if (ongoingEl) {{
        const showOngoing = !starredOnly && (timeFilter === 'all' || timeFilter === 'today' || timeFilter === 'week' || showAll);
        let onView = 0;
        if (showOngoing) {{
          ongoingEl.querySelectorAll('.event').forEach(li => {{
            const catOk = cats.has(li.dataset.bucket);
            const venueOk = venues.has(li.dataset.venue) || (li.dataset.presenter && venues.has(li.dataset.presenter));
            const recurOk = recurs.has(li.dataset.recur);
            const cityOk = cities.has(li.dataset.city);
            const subareaOk = uxHoodOk(li.dataset.city, li.dataset.subarea);
            const freeOk = !freeOnly || li.dataset.free === 'true';
            const lgbtqOk = !lgbtqOnly || li.dataset.lgbtq === 'true';
            const picksOk = !picksOnly || li.dataset.highlight === 'true';
            const soldoutOk = !skipSoldout || li.dataset.soldout !== 'true';
            const searchOk = !searchWords.length || uxCardMatches(li, {{}}, searchWords);
            const genreOk = genreOkFor(li.dataset.bucket, li.dataset.genre, li.dataset.cat);
            const isVisible = catOk && genreOk && venueOk && recurOk && cityOk && subareaOk && searchOk && freeOk && lgbtqOk && picksOk && soldoutOk;
            li.classList.toggle('hidden', !isVisible);
            if (isVisible) onView++;
          }});
          ongoingEl.querySelector('h2 .count').textContent = onView;
        }}
        ongoingEl.style.display = onView ? '' : 'none';
      }}

      const visibleDays = daySections.filter(d => !d.classList.contains('out-of-week') && !d.classList.contains('empty')).length;
      const noEventsEl = document.getElementById('no-events-msg');
      if (noEventsEl) {{
        // Days this view needs may still be on their way (deferred_days_N.html): say so, and only
        // call it empty once every fetch has landed (apply() runs again as each one arrives).
        const loadingDays = !deferredHydrated && deferredChunks.some(c => c.state === 'loading');
        const isLoading = visibleDays === 0 && loadingDays;
        noEventsEl.style.display = (visibleDays === 0) ? 'block' : 'none';
        noEventsEl.classList.toggle('loading', isLoading);
        const txt = document.getElementById('no-events-text');
        if (txt) txt.textContent = isLoading ? 'Loading events…' : 'No events match this selection.';
        const hint = document.getElementById('no-events-hint');
        if (hint) hint.style.display = isLoading ? 'none' : '';
        const actions = document.getElementById('no-events-actions');
        if (actions) actions.style.display = isLoading ? 'none' : 'flex';
      }}

      renderCal();
      updateWeekLabel();
      updateScheduleBar();
      updateLocChipsUI();
      updateSearchUI();

      const allVenues = venueBoxes.length;
      const checkedVenuesList = Array.from(venueBoxes).filter(b => b.checked).map(b => b.value);
      if (checkedVenuesList.length > 0 && checkedVenuesList.length < allVenues) {{
        try {{
          localStorage.setItem('{storage_prefix}nyc_saved_venues', JSON.stringify(checkedVenuesList));
        }} catch (_) {{}}
      }} else if (checkedVenuesList.length === allVenues) {{
        try {{
          localStorage.removeItem('{storage_prefix}nyc_saved_venues');
        }} catch (_) {{}}
      }}

      updateMobileBadge();
      if (currentView === 'map' && (leafletMap || glMap)) {{
        updateMapMarkers();
      }}
      uxSync(totalVisible);
      if (syncHash !== false) stateToHash();
    }}

    function renderCal() {{
      const grid = document.getElementById('mini-cal-grid');
      if (!grid) return;
      const year = calMonth.getFullYear(), month = calMonth.getMonth();
      document.getElementById('cal-month-label').textContent = fmtMonth(calMonth);
      const first = new Date(year, month, 1);
      const startPad = first.getDay();
      const daysInMonth = new Date(year, month + 1, 0).getDate();
      const week = new Set(weekDates());
      let html = ['Su','Mo','Tu','We','Th','Fr','Sa'].map(d => `<div class="dow">${{d}}</div>`).join('');
      for (let i = 0; i < startPad; i++) html += '<div class="d blank"></div>';
      for (let d = 1; d <= daysInMonth; d++) {{
        const iso = fmtISO(new Date(year, month, d));
        const classes = ['d'];
        if (eventDates.has(iso)) classes.push('has-events');
        if (iso === todayISO) classes.push('today');
        if (timeFilter === 'range' && rangeStart && rangeEnd) {{
          if (iso === rangeStart) classes.push('range-start');
          if (iso === rangeEnd) classes.push('range-end');
          if (iso > rangeStart && iso < rangeEnd) classes.push('in-range');
        }} else {{
          if (!showAll && timeFilter === 'week' && week.has(iso)) classes.push('in-week');
          if (iso === fmtISO(anchor)) classes.push(rangeStart && !rangeEnd ? 'range-start' : 'anchor');
        }}
        html += `<div class="${{classes.join(' ')}}" data-date="${{iso}}">${{d}}</div>`;
      }}
      grid.innerHTML = html;
      const hint = document.getElementById('cal-hint');
      if (hint) {{
        if (timeFilter === 'range' && rangeStart && rangeEnd) hint.textContent = `${{fmtShort(parseISO(rangeStart))}} – ${{fmtShort(parseISO(rangeEnd))}} · click any date to start over`;
        else if (rangeStart && !rangeEnd) hint.textContent = `${{fmtShort(parseISO(rangeStart))}} selected · click a second date for a range`;
        else hint.textContent = 'Pick a date, or click a second date for a range';
      }}
    }}

    function shiftNav(delta) {{
      if (timeFilter === 'range' && rangeStart && rangeEnd) {{
        const span = rangeDates().length;
        rangeStart = fmtISO(addDays(parseISO(rangeStart), delta * span));
        rangeEnd = fmtISO(addDays(parseISO(rangeEnd), delta * span));
        anchor = parseISO(rangeStart);
        showAll = false;
        calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
        apply();
        return;
      }}
      clearRange();
      if (timeFilter === 'week') {{
        anchor = addDays(anchor, delta * 7);
      }} else if (timeFilter === 'today' || timeFilter === 'tomorrow' || timeFilter === 'day') {{
        anchor = addDays(anchor, delta);
        const iso = fmtISO(anchor);
        if (iso === todayISO) {{
          timeFilter = 'today';
        }} else if (iso === fmtISO(addDays(parseISO(todayISO), 1))) {{
          timeFilter = 'tomorrow';
        }} else {{
          timeFilter = 'day';
        }}
      }} else if (timeFilter === 'weekend') {{
        anchor = addDays(anchor, delta * 7);
      }} else {{
        // 'all'
        anchor = addDays(parseISO(todayISO), delta > 0 ? 1 : 0);
        const iso = fmtISO(anchor);
        timeFilter = (iso === todayISO) ? 'today' : (iso === fmtISO(addDays(parseISO(todayISO), 1)) ? 'tomorrow' : 'day');
      }}
      showAll = false;
      calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      apply();
    }}

    function setAnchor(iso) {{
      if (iso === todayISO) {{
        timeFilter = 'today';
      }} else if (iso === fmtISO(addDays(parseISO(todayISO), 1))) {{
        timeFilter = 'tomorrow';
      }} else {{
        timeFilter = 'day';
      }}
      showAll = false;
      anchor = parseISO(iso);
      calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      apply();
    }}

    if (lgbtqOnlyChk) lgbtqOnlyChk.addEventListener('change', apply);
    if (picksOnlyChk) picksOnlyChk.addEventListener('change', apply);
    if (skipSoldoutChk) skipSoldoutChk.addEventListener('change', apply);

    document.addEventListener('keydown', (e) => {{
      if ((e.key === '/' || ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k')) &&
          document.activeElement !== searchInput &&
          !['input', 'textarea'].includes((document.activeElement.tagName || '').toLowerCase())) {{
        e.preventDefault();
        searchInput.focus();
        searchInput.select();
      }} else if (e.key === 'Escape' && document.activeElement === searchInput) {{
        searchInput.value = '';
        searchInput.blur();
        apply();
      }}
    }});

    if (searchClear) {{
      searchClear.addEventListener('click', () => {{
        searchInput.value = '';
        apply();
        searchInput.focus();
      }});
    }}

    if (mobileToggle && sidebarFilters) {{
      mobileToggle.addEventListener('click', () => {{
        sidebarFilters.classList.add('mobile-open');
        document.body.style.overflow = 'hidden';
      }});
    }}
    if (mobileClose && sidebarFilters) {{
      mobileClose.addEventListener('click', () => {{
        sidebarFilters.classList.remove('mobile-open');
        document.body.style.overflow = '';
      }});
    }}

    const prevB = document.getElementById('week-prev-b');
    if (prevB) prevB.addEventListener('click', () => shiftNav(-1));
    const nextB = document.getElementById('week-next-b');
    if (nextB) nextB.addEventListener('click', () => shiftNav(1));
    const weekAllBtn = document.getElementById('week-all');
    if (weekAllBtn) weekAllBtn.addEventListener('click', () => {{
      clearRange();
      if (showAll || timeFilter === 'all') {{
        showAll = false;
        timeFilter = 'today';
        anchor = parseISO(todayISO);
      }} else {{
        showAll = true;
        timeFilter = 'all';
      }}
      calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      apply();
    }});

    const noEventsWeek = document.getElementById('no-events-week-btn');
    if (noEventsWeek) {{
      noEventsWeek.addEventListener('click', () => {{
        timeFilter = 'week';
        showAll = false;
        anchor = parseISO(todayISO);
        calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
        apply();
      }});
    }}
    const noEventsAll = document.getElementById('no-events-all-btn');
    if (noEventsAll) {{
      noEventsAll.addEventListener('click', () => {{
        timeFilter = 'all';
        showAll = true;
        calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
        apply();
      }});
    }}
    document.getElementById('cal-toggle').addEventListener('click', (e) => {{
      const cal = document.getElementById('mini-cal');
      const open = cal.hasAttribute('hidden');
      if (open) {{
        cal.removeAttribute('hidden');
        // One popover at a time: opening the calendar closes the time window
        const tw = document.getElementById('custom-time-range');
        if (tw) tw.style.display = 'none';
        const twBtn = document.getElementById('timeframe-toggle-btn');
        if (twBtn) twBtn.setAttribute('aria-expanded', 'false');
      }} else {{
        cal.setAttribute('hidden', '');
      }}
      e.currentTarget.setAttribute('aria-expanded', open ? 'true' : 'false');
    }});
    document.getElementById('cal-prev-month').addEventListener('click', () => {{
      calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() - 1, 1);
      renderCal();
    }});
    document.getElementById('cal-next-month').addEventListener('click', () => {{
      calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() + 1, 1);
      renderCal();
    }});
    document.getElementById('mini-cal-grid').addEventListener('click', (e) => {{
      const cell = e.target.closest('.d:not(.blank)');
      if (!cell || !cell.dataset.date) return;
      const iso = cell.dataset.date;
      if (rangeStart && !rangeEnd && iso !== rangeStart) {{
        rangeEnd = iso > rangeStart ? iso : rangeStart;
        rangeStart = iso > rangeStart ? rangeStart : iso;
        timeFilter = 'range';
        showAll = false;
        anchor = parseISO(rangeStart);
        apply();
        return;
      }}
      rangeStart = iso;
      rangeEnd = null;
      setAnchor(iso);
    }});

    if (freeOnlyChk) freeOnlyChk.addEventListener('change', apply);
    catBoxes.forEach(b => b.addEventListener('change', () => {{
      if (b.value === MUSIC_BUCKET) genreBoxes.forEach(g => {{ g.checked = b.checked; }});
      if (b.value === ARTS_BUCKET) artsBoxes.forEach(a => {{ a.checked = b.checked; }});
      syncSubgenreUI();
      apply();
    }}));
    artsBoxes.forEach(a => a.addEventListener('change', () => {{
      const artsBox = Array.from(catBoxes).find(b => b.value === ARTS_BUCKET);
      if (artsBox) artsBox.checked = Array.from(artsBoxes).some(x => x.checked);
      syncSubgenreUI();
      apply();
    }}));
    genreBoxes.forEach(g => g.addEventListener('change', () => {{
      const music = Array.from(catBoxes).find(b => b.value === MUSIC_BUCKET);
      if (music) music.checked = Array.from(genreBoxes).some(x => x.checked);
      syncSubgenreUI();
      apply();
    }}));
    const setAllGenres = (on) => {{
      genreBoxes.forEach(g => {{ g.checked = on; }});
      const music = Array.from(catBoxes).find(b => b.value === MUSIC_BUCKET);
      if (music) music.checked = on;
      syncSubgenreUI();
      apply();
    }};
    const genreAllBtn = document.getElementById('genre-all');
    if (genreAllBtn) genreAllBtn.addEventListener('click', () => setAllGenres(true));
    const genreNoneBtn = document.getElementById('genre-none');
    if (genreNoneBtn) genreNoneBtn.addEventListener('click', () => setAllGenres(false));
    // Clicking a genre pill on a card shows only that genre; clicking it again shows all.
    document.addEventListener('click', (e) => {{
      const pill = e.target.closest && e.target.closest('button.genre-pill');
      if (!pill) return;
      e.preventDefault();
      e.stopPropagation();
      const gid = pill.dataset.genre;
      const onlyThis = Array.from(genreBoxes).every(g => g.checked === (g.value === gid));
      genreBoxes.forEach(g => {{ g.checked = onlyThis ? true : (g.value === gid); }});
      const music = Array.from(catBoxes).find(b => b.value === MUSIC_BUCKET);
      if (music) music.checked = true;
      syncSubgenreUI();
      apply();
    }});
    // Remember category choices only when the visitor changes them, so opening a shared link
    // that names its own categories doesn't overwrite their preference.
    function saveCatChoice() {{
      try {{
        if (isCatFilteredFn()) {{
          localStorage.setItem('{storage_prefix}nyc_saved_cats', JSON.stringify(uxCatChanges(catBoxes, isDefaultCat)));
        }} else {{
          localStorage.removeItem('{storage_prefix}nyc_saved_cats');
        }}
      }} catch (_) {{}}
    }}
    document.addEventListener('change', ev => {{
      if (ev.target && ev.target.classList && ev.target.classList.contains('cat-chk')) saveCatChoice();
    }});
    document.addEventListener('click', ev => {{
      if (ev.target && ev.target.closest && ev.target.closest('#cat-all, #cat-none')) setTimeout(saveCatChoice, 0);
    }});
    venueBoxes.forEach(b => b.addEventListener('change', apply));
    recurBoxes.forEach(b => b.addEventListener('change', apply));
    cityBoxes.forEach(b => b.addEventListener('change', apply));
    searchInput.addEventListener('input', () => {{ if (!searchInput.value.trim()) uxViewOnly = false; apply(); }});
    document.getElementById('search-widen').addEventListener('click', () => {{ uxViewOnly = false; apply(); }});
    document.getElementById('cat-all').addEventListener('click', () => {{ catBoxes.forEach(b => b.checked = true); genreBoxes.forEach(g => g.checked = true); artsBoxes.forEach(a => a.checked = true); syncSubgenreUI(); apply(); }});
    document.getElementById('cat-none').addEventListener('click', () => {{ catBoxes.forEach(b => b.checked = false); genreBoxes.forEach(g => g.checked = false); artsBoxes.forEach(a => a.checked = false); syncSubgenreUI(); apply(); }});
    document.getElementById('venue-all').addEventListener('click', () => {{
      venueBoxes.forEach(b => b.checked = true);
      try {{ localStorage.removeItem('{storage_prefix}nyc_saved_venues'); }} catch (_) {{}}
      apply();
    }});
    document.getElementById('venue-none').addEventListener('click', () => {{ venueBoxes.forEach(b => b.checked = false); apply(); }});
    document.getElementById('city-all').addEventListener('click', () => {{ activeSubarea = 'all'; cityBoxes.forEach(b => b.checked = true); apply(); }});
    document.getElementById('city-none').addEventListener('click', () => {{ activeSubarea = 'all'; cityBoxes.forEach(b => b.checked = false); apply(); }});

    function resetAllFilters() {{
      if (searchInput) searchInput.value = '';
      if (freeOnlyChk) freeOnlyChk.checked = false;
      if (lgbtqOnlyChk) lgbtqOnlyChk.checked = false;
      if (picksOnlyChk) picksOnlyChk.checked = false;
      if (skipSoldoutChk) skipSoldoutChk.checked = true;
      starredOnly = false;
      uxViewOnly = false;
      clearRange();
      timeFrom = null;
      timeTo = null;
      if (timeframeEnableChk) timeframeEnableChk.checked = false;
      if (customTimeRangeDiv) customTimeRangeDiv.style.display = 'none';
      updateTimeUI();
      activeSubarea = 'all';
      catBoxes.forEach(b => b.checked = isDefaultCat(b));
      genreBoxes.forEach(g => g.checked = true);
      artsBoxes.forEach(a => a.checked = true);
      syncSubgenreUI();
      setDefaultCities();
      recurBoxes.forEach(b => b.checked = true);
      venueBoxes.forEach(b => b.checked = true);
      try {{ localStorage.removeItem('{storage_prefix}nyc_saved_venues'); localStorage.removeItem('{storage_prefix}nyc_saved_cats'); localStorage.removeItem(UX_AREA_KEY); }} catch (_) {{}}
      apply();
    }}

    const btnResetFilters = document.getElementById('btn-reset-filters');
    if (btnResetFilters) btnResetFilters.addEventListener('click', resetAllFilters);

    const noEventsResetBtn = document.getElementById('no-events-reset-btn');
    if (noEventsResetBtn) noEventsResetBtn.addEventListener('click', resetAllFilters);

    const btnShareFilter = document.getElementById('btn-share-filter');
    if (btnShareFilter) {{
      btnShareFilter.addEventListener('click', async () => {{
        const p = new URLSearchParams(buildStateHash());
        // Always name the area: whoever opens the link may have another one saved
        if (!p.has('city')) p.set('city', Array.from(cityBoxes).filter(b => b.checked).map(b => b.value).join(','));
        const h = p.toString();
        const shareUrl = location.href.split('#')[0] + (h ? '#' + h : '');
        try {{
          await navigator.clipboard.writeText(shareUrl);
          const shareText = document.getElementById('share-btn-text');
          if (shareText) shareText.textContent = 'Link copied';
          btnShareFilter.classList.add('copied');
          setTimeout(() => {{
            if (shareText) shareText.textContent = 'Share';
            btnShareFilter.classList.remove('copied');
          }}, 2000);
        }} catch (_) {{
          prompt('Copy this link to share your filtered view:', shareUrl);
        }}
      }});
    }}

    window.addEventListener('hashchange', () => {{
      hashToState();
      apply(false);
    }});

    // Collapsible borough and category/bucket sections on click (delegated so deferred days work too)
    document.addEventListener('click', (e) => {{
      const cityHead = e.target.closest('.city-head');
      if (cityHead) {{
        const sec = cityHead.closest('.city-section');
        if (sec) {{
          const collapsed = sec.classList.toggle('collapsed');
          cityHead.querySelector('.city-pill').setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        }}
        return;
      }}
      const head = e.target.closest('.bucket-head');
      if (!head) return;
      const bucket = head.closest('.bucket');
      if (!bucket) return;
      const collapsed = bucket.classList.toggle('collapsed');
      head.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    }});
    document.addEventListener('keydown', (e) => {{
      if (e.key !== 'Enter' && e.key !== ' ') return;
      const head = e.target.closest('.bucket-head, .city-pill');
      if (!head) return;
      e.preventDefault();
      head.click();
    }});

    const timeframeToggleBtn = document.getElementById('timeframe-toggle-btn');
    const btnClearTimeWindow = document.getElementById('btn-clear-time-window');
    const btnSimpleView = document.getElementById('btn-simple-view');

    function setSimpleView(on) {{
      document.body.classList.toggle('simple-view', !!on);
      if (btnSimpleView) {{
        btnSimpleView.classList.toggle('active', !!on);
        btnSimpleView.setAttribute('aria-pressed', on ? 'true' : 'false');
      }}
      try {{ localStorage.setItem('nyc_events_simple_view', on ? '1' : '0'); }} catch (e) {{}}
    }}
    try {{
      if (localStorage.getItem('nyc_events_simple_view') === '1') setSimpleView(true);
    }} catch (e) {{}}
    if (btnSimpleView) {{
      btnSimpleView.addEventListener('click', () => setSimpleView(!document.body.classList.contains('simple-view')));
    }}

    function closeTimeframePopover() {{
      if (customTimeRangeDiv) customTimeRangeDiv.style.display = 'none';
      if (timeframeToggleBtn) timeframeToggleBtn.setAttribute('aria-expanded', 'false');
    }}

    if (timeframeToggleBtn && customTimeRangeDiv) {{
      timeframeToggleBtn.addEventListener('click', () => {{
        const open = customTimeRangeDiv.style.display !== 'none';
        if (open) {{
          closeTimeframePopover();
        }} else {{
          const cal = document.getElementById('mini-cal');
          if (cal) cal.setAttribute('hidden', '');
          const calBtn = document.getElementById('cal-toggle');
          if (calBtn) calBtn.setAttribute('aria-expanded', 'false');
          customTimeRangeDiv.style.display = 'block';
          timeframeToggleBtn.setAttribute('aria-expanded', 'true');
        }}
      }});
    }}

    if (btnClearTimeWindow) {{
      btnClearTimeWindow.addEventListener('click', () => {{
        if (timeframeEnableChk) timeframeEnableChk.checked = false;
        setTimeRange(null, null);
        closeTimeframePopover();
      }});
    }}

    // The title goes to "/" with no #filters; also clear saved venue/category picks so it resets to the default view
    const bannerHome = document.querySelector('.banner-home');
    if (bannerHome) bannerHome.addEventListener('click', () => {{
      try {{ localStorage.removeItem('{storage_prefix}nyc_saved_venues'); localStorage.removeItem('{storage_prefix}nyc_saved_cats'); localStorage.removeItem('{storage_prefix}nyc_saved_area'); }} catch (_) {{}}
    }});

    if (quickCustomTimeChip) {{
      quickCustomTimeChip.addEventListener('click', () => {{
        if (timeframeEnableChk) timeframeEnableChk.checked = false;
        closeTimeframePopover();
        setTimeRange(null, null);
      }});
    }}

    if (timeframeEnableChk) {{
      timeframeEnableChk.addEventListener('change', () => {{
        if (timeframeEnableChk.checked) {{
          if (customTimeRangeDiv) customTimeRangeDiv.style.display = 'block';
          const f = (timeFromSelect && timeFromSelect.value) ? timeFromSelect.value : '20:00';
          const t = (timeToSelect && timeToSelect.value) ? timeToSelect.value : '24:00';
          setTimeRange(f, t);
        }} else {{
          if (customTimeRangeDiv) customTimeRangeDiv.style.display = 'none';
          setTimeRange(null, null);
        }}
      }});
    }}

    if (timeFromSelect) {{
      timeFromSelect.addEventListener('change', () => {{
        const f = timeFromSelect.value;
        const currentTo = timeToSelect ? timeToSelect.value : '24:00';
        syncToOptions(f, currentTo);
        const t = timeToSelect ? timeToSelect.value : '24:00';
        if (timeframeEnableChk) timeframeEnableChk.checked = true;
        setTimeRange(f, t);
      }});
    }}
    if (timeToSelect) {{
      timeToSelect.addEventListener('change', () => {{
        const f = timeFromSelect ? timeFromSelect.value : '20:00';
        const t = timeToSelect.value;
        if (timeframeEnableChk) timeframeEnableChk.checked = true;
        setTimeRange(f, t);
      }});
    }}

    const btnViewList = document.getElementById('btn-view-list');
    if (btnViewList) btnViewList.addEventListener('click', () => {{ if (nearMeActive) setNearMe(false); }});

    const btnViewMap = document.getElementById('btn-view-map');
    if (btnViewMap) btnViewMap.addEventListener('click', () => toggleMap());

    const btnNearMe = document.getElementById('btn-near-me');
    if (btnNearMe) btnNearMe.addEventListener('click', () => toggleNearMe());
    const btnDropPin = document.getElementById('btn-drop-pin');
    if (btnDropPin) {{
      btnDropPin.addEventListener('click', () => {{
        if (pinPlacing) cancelPinDrop();
        else startPinDrop();
      }});
    }}
    const pinCancelBtn = document.getElementById('pin-cancel-btn');
    if (pinCancelBtn) pinCancelBtn.addEventListener('click', cancelPinDrop);

    const mapRecenterBtn = document.getElementById('map-recenter-btn');
    if (mapRecenterBtn) {{
      mapRecenterBtn.addEventListener('click', () => {{
        mapSetView({map_lat:.4f}, {map_lng:.4f}, {map_zoom});
      }});
    }}

    const mapLabelToggleBtn = document.getElementById('map-label-toggle-btn');
    const mapEl = document.getElementById('leaflet-map');

    function updateLabelToggleState() {{
      if (!mapLabelToggleBtn || !mapEl) return;
      const isMobile = window.innerWidth <= 860 && !glMap;  // the vector map keeps one setting for every screen
      if (isMobile) {{
        const namesOn = mapEl.classList.contains('show-pin-names-mobile');
        mapLabelToggleBtn.textContent = namesOn ? 'Names: On' : 'Numbers Only';
        mapLabelToggleBtn.title = namesOn ? 'Switch to compact numbers only' : 'Show venue names on pins';
      }} else {{
        const namesOff = mapEl.classList.contains('hide-pin-names');
        mapLabelToggleBtn.textContent = namesOff ? 'Numbers Only' : 'Names: On';
        mapLabelToggleBtn.title = namesOff ? 'Show venue names on pins' : 'Switch to compact numbers only';
      }}
    }}

    if (mapLabelToggleBtn && mapEl) {{
      mapLabelToggleBtn.addEventListener('click', () => {{
        const isMobile = window.innerWidth <= 860 && !glMap;
        if (isMobile) {{
          mapEl.classList.toggle('show-pin-names-mobile');
        }} else {{
          mapEl.classList.toggle('hide-pin-names');
        }}
        applyGlLabels();
        updateLabelToggleState();
      }});
      window.addEventListener('resize', updateLabelToggleState);
      updateLabelToggleState();
    }}

    const panelCloseBtn = document.getElementById('panel-close-btn');
    if (panelCloseBtn) {{
      panelCloseBtn.addEventListener('click', () => {{
        const p = document.getElementById('map-selected-venue');
        if (p) p.style.display = 'none';
      }});
    }}

    document.addEventListener('click', (e) => {{
      const jumpBtn = e.target.closest('.venue-map-jump');
      if (jumpBtn) {{
        e.preventDefault();
        const pinLi = jumpBtn.closest('li') || jumpBtn;
        const lat = parseFloat(jumpBtn.dataset.lat || pinLi.dataset.lat);
        const lng = parseFloat(jumpBtn.dataset.lng || pinLi.dataset.lng);
        if (isNaN(lat) || isNaN(lng)) return;
        switchView('map');
        loadMapEngine(() => {{
          initMap();
          if (leafletMap || glMap) {{
            mapSetView(lat, lng, 15);
            const mapWrap = document.getElementById('map-view-wrapper');
            if (mapWrap) mapWrap.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
          }}
        }});
      }}
    }});

    document.addEventListener('click', (e) => {{
      if (e.target && e.target.id === 'btn-reset-near') {{
        setNearMe(false);
      }} else if (e.target && e.target.id === 'btn-move-pin') {{
        startPinDrop();
      }} else if (e.target && e.target.id === 'btn-toggle-past') {{
        showPastToday = !showPastToday;
        apply();
      }} else if (e.target && e.target.id === 'btn-banner-tomorrow') {{
        clearRange();
        timeFilter = 'tomorrow';
        showAll = false;
        anchor = addDays(parseISO(todayISO), 1);
        calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
        apply();
      }}
    }});

    window.addEventListener('focus', () => {{
      checkDayRollover();
      if (timeFilter === 'today' && !showPastToday) {{
        apply();
      }}
    }});

    document.addEventListener('visibilitychange', () => {{
      if (document.visibilityState === 'visible') {{
        checkDayRollover();
      }}
    }});

    function extractEventMetaFromLi(li) {{
      const a = li.querySelector('.what a');
      const title = a ? a.textContent.trim() : 'Event';
      const url = a ? a.href : '';
      const vLink = li.querySelector('.venue-link');
      const venue = vLink ? vLink.textContent.trim() : (li.dataset.venue || '');
      const city = li.dataset.city || 'nyc';
      const daySec = li.closest('[data-date]');
      const dayDate = daySec ? daySec.dataset.date : '';
      const whenText = (li.querySelector('.when')?.textContent || '').trim();
      let dt = null;
      if (dayDate && dayDate !== 'tba') {{
        const timeMatch = whenText.match(/(\\d{{1,2}})(?::(\\d{{2}}))?\\s*(am|pm)/i);
        let h = 19, m = 0;
        if (timeMatch) {{
          h = parseInt(timeMatch[1], 10);
          m = timeMatch[2] ? parseInt(timeMatch[2], 10) : 0;
          const ap = timeMatch[3].toLowerCase();
          if (ap === 'pm' && h < 12) h += 12;
          if (ap === 'am' && h === 12) h = 0;
        }}
        const [y, mo, da] = dayDate.split('-').map(Number);
        dt = new Date(y, mo - 1, da, h, m);
      }}
      return {{ title, url, venue, city, dt, dayDate }};
    }}

    // --- Community Event & Venue Submission Modal Logic ---
    const submitModal = document.getElementById('submit-event-modal');
    const btnOpenSubmit = document.getElementById('btn-open-submit-modal');
    const btnCloseSubmit = document.getElementById('btn-close-submit-modal');
    const btnCancelSubmit = document.getElementById('btn-cancel-submit');
    const communityForm = document.getElementById('community-event-form');
    const evDateInput = document.getElementById('ev-date');
    const btnQuickFree = document.getElementById('btn-quick-free');
    const evPriceInput = document.getElementById('ev-price');
    const formStatus = document.getElementById('form-submit-status');
    const btnSubmitAction = document.getElementById('btn-submit-action');

    const tabBtnEvent = document.getElementById('tab-btn-event');
    const tabBtnVenue = document.getElementById('tab-btn-venue');
    const modalViewEvent = document.getElementById('modal-view-event');
    const modalViewVenue = document.getElementById('modal-view-venue');
    const modalSubmitTitle = document.getElementById('modal-submit-title');
    const modalSubmitSub = document.getElementById('modal-submit-sub');
    const formVenueStatus = document.getElementById('form-venue-status');
    const suggestVenueForm = document.getElementById('suggest-venue-form');
    const btnCancelVenue = document.getElementById('btn-cancel-venue');
    const btnSubmitVenue = document.getElementById('btn-submit-venue');

    function switchModalTab(tab) {{
      if (tab === 'venue') {{
        if (tabBtnVenue) {{ tabBtnVenue.classList.add('active'); tabBtnVenue.setAttribute('aria-selected', 'true'); }}
        if (tabBtnEvent) {{ tabBtnEvent.classList.remove('active'); tabBtnEvent.setAttribute('aria-selected', 'false'); }}
        if (modalViewVenue) modalViewVenue.style.display = 'block';
        if (modalViewEvent) modalViewEvent.style.display = 'none';
        if (modalSubmitTitle) modalSubmitTitle.textContent = 'Suggest a Venue to Track';
        if (modalSubmitSub) modalSubmitSub.textContent = 'Know a music venue, comedy club, theater, or community space we should automatically scrape?';
        const vnInput = document.getElementById('vn-name');
        if (vnInput) setTimeout(() => vnInput.focus(), 60);
      }} else {{
        if (tabBtnEvent) {{ tabBtnEvent.classList.add('active'); tabBtnEvent.setAttribute('aria-selected', 'true'); }}
        if (tabBtnVenue) {{ tabBtnVenue.classList.remove('active'); tabBtnVenue.setAttribute('aria-selected', 'false'); }}
        if (modalViewEvent) modalViewEvent.style.display = 'block';
        if (modalViewVenue) modalViewVenue.style.display = 'none';
        if (modalSubmitTitle) modalSubmitTitle.textContent = 'Add an Event to {site_name}';
        if (modalSubmitSub) modalSubmitSub.textContent = 'Hosting a show, party, dance, meetup, or know of an event we missed? Submit it below.';
        const evInput = document.getElementById('ev-title');
        if (evInput) setTimeout(() => evInput.focus(), 60);
      }}
    }}

    if (tabBtnEvent) tabBtnEvent.addEventListener('click', () => switchModalTab('event'));
    if (tabBtnVenue) tabBtnVenue.addEventListener('click', () => switchModalTab('venue'));

    function openSubmitModal(initialTab) {{
      if (!submitModal) return;
      submitModal.style.display = 'flex';
      document.body.style.overflow = 'hidden';
      switchModalTab(initialTab === 'venue' ? 'venue' : 'event');
      if (evDateInput && !evDateInput.value) {{
        evDateInput.value = todayISO;
      }}
      if (formStatus) {{
        formStatus.style.display = 'none';
        formStatus.className = 'form-status';
      }}
      if (formVenueStatus) {{
        formVenueStatus.style.display = 'none';
        formVenueStatus.className = 'form-status';
      }}
    }}

    function closeSubmitModal() {{
      if (!submitModal) return;
      submitModal.style.display = 'none';
      document.body.style.overflow = '';
      if (formStatus) formStatus.style.display = 'none';
      if (formVenueStatus) formVenueStatus.style.display = 'none';
    }}

    if (btnOpenSubmit) btnOpenSubmit.addEventListener('click', () => openSubmitModal('event'));
    if (btnCloseSubmit) btnCloseSubmit.addEventListener('click', closeSubmitModal);
    if (btnCancelSubmit) btnCancelSubmit.addEventListener('click', closeSubmitModal);
    if (btnCancelVenue) btnCancelVenue.addEventListener('click', closeSubmitModal);

    // "Suggest a gallery or show" on /exhibitions/ links here as /?suggest=art
    const suggestType = new URLSearchParams(location.search).get('suggest');
    if (suggestType) {{
      openSubmitModal('venue');
      const vnCategory = document.getElementById('vn-category');
      if (vnCategory && [...vnCategory.options].some((o) => o.value === suggestType)) vnCategory.value = suggestType;
    }}

    if (submitModal) {{
      submitModal.addEventListener('click', (e) => {{
        if (e.target === submitModal) {{
          closeSubmitModal();
        }}
      }});
    }}

    document.addEventListener('keydown', (e) => {{
      if (e.key === 'Escape' && submitModal && submitModal.style.display === 'flex') {{
        closeSubmitModal();
      }}
    }});

    if (btnQuickFree && evPriceInput) {{
      btnQuickFree.addEventListener('click', () => {{
        evPriceInput.value = 'Free';
      }});
    }}

    function injectUserEventIntoDOM(ev) {{
      const dateKey = (ev.date || todayISO).slice(0, 10);
      let daySection = document.querySelector(`.day[data-date="${{dateKey}}"]`);
      if (!daySection) {{
        daySection = document.querySelector(`.day[data-date="${{todayISO}}"]`) || document.querySelector('.day');
      }}
      if (!daySection) return;

      const city = ev.city || 'manhattan';
      let citySection = daySection.querySelector(`.city-section[data-city="${{city}}"]`);
      if (!citySection) {{
        citySection = daySection.querySelector('.city-section') || daySection;
      }}

      let bucketSection = citySection.querySelector('.bucket');
      let targetUl = bucketSection ? bucketSection.querySelector('ul') : null;
      if (!targetUl) {{
        targetUl = daySection.querySelector('ul');
      }}
      if (!targetUl) return;

      let timeStr = 'TBA';
      try {{
        const dt = new Date(ev.date);
        if (!isNaN(dt)) {{
          let h = dt.getHours();
          const m = dt.getMinutes();
          const ampm = h >= 12 ? 'pm' : 'am';
          h = h % 12 || 12;
          timeStr = `${{h}}:${{String(m).padStart(2, '0')}}${{ampm}}`;
        }}
      }} catch (_) {{}}

      const priceTag = ev.price ? `<span class="price ticketed">${{escapeHTML(ev.price)}}</span>` : '<span class="price free">Free</span>';
      const mapsUrl = `https://www.google.com/maps/search/?api=1&query=${{encodeURIComponent(ev.venue + ', NY')}}`;

      let evId = ev.id;
      if (!evId) {{
        const raw = `${{ev.venue || ''}}|${{ev.name || ''}}|${{dateKey}}`.toLowerCase();
        let hash = 0;
        for (let i = 0; i < raw.length; i++) {{
          hash = ((hash << 5) - hash) + raw.charCodeAt(i);
          hash |= 0;
        }}
        evId = 'ev_' + (hash >>> 0).toString(16);
      }}

      const li = document.createElement('li');
      li.className = 'event';
      li.dataset.cat = ev.category || 'other';
      li.dataset.bucket = 'Other';
      li.dataset.venue = ev.venue;
      li.dataset.city = city;
      li.dataset.recur = 'once';
      li.dataset.free = (!ev.price || ev.price.toLowerCase().includes('free')) ? 'true' : 'false';
      li.dataset.eventId = evId;

      li.innerHTML = `
        <div class="when">${{timeStr}}</div>
        <div class="what">
          <a href="${{escapeHTML(ev.url || '#')}}" target="_blank" rel="noopener">${{escapeHTML(ev.name)}}</a>
          ${{priceTag}}
          <span class="cat-pill" style="--cat-c:#4ade80; background:#4ade8018; border-color:#4ade8033; color:#4ade80">Added Just Now</span>
          <div class="venue-tag">
            <a class="venue-link" href="${{mapsUrl}}" target="_blank" rel="noopener">${{escapeHTML(ev.venue)}}</a>
            <span class="badge-community">Community</span>
          </div>
        </div>
      `;

      targetUl.prepend(li);
    }}

    function loadLocalCommunityEvents() {{
      try {{
        const raw = localStorage.getItem('nyc_community_events');
        if (!raw) return;
        const events = JSON.parse(raw);
        if (!Array.isArray(events)) return;
        const nowMs = Date.now();
        events.forEach(ev => {{
          try {{
            const evMs = new Date(ev.date).getTime();
            if (evMs >= nowMs - (24 * 3600 * 1000)) {{
              injectUserEventIntoDOM(ev);
            }}
          }} catch (_) {{}}
        }});
      }} catch (_) {{}}
    }}

    if (communityForm) {{
      communityForm.addEventListener('submit', async (e) => {{
        e.preventDefault();

        const hp = communityForm.querySelector('input[name="_hp_company"]');
        if (hp && hp.value) {{
          closeSubmitModal();
          return;
        }}

        const nameInput = document.getElementById('ev-title');
        const venueInput = document.getElementById('ev-venue');
        const dateInput = document.getElementById('ev-date');
        const timeInput = document.getElementById('ev-time');
        const citySelect = document.getElementById('ev-city');
        const categorySelect = document.getElementById('ev-category');
        const priceInput = document.getElementById('ev-price');
        const urlInput = document.getElementById('ev-url');
        const descInput = document.getElementById('ev-desc');

        const name = (nameInput.value || '').trim();
        const venue = (venueInput.value || '').trim();
        const dateVal = (dateInput.value || '').trim();
        const timeVal = (timeInput.value || '19:00').trim();
        const city = citySelect ? citySelect.value : 'manhattan';
        const category = categorySelect ? categorySelect.value : 'other';
        const price = (priceInput.value || '').trim();
        const url = (urlInput.value || '').trim();
        const desc = (descInput.value || '').trim();

        const addressInput = document.getElementById('ev-address');
        const address = (addressInput ? addressInput.value : '').trim();

        if (!name || name.length < 2) {{
          showFormStatus('Please enter an event title (at least 2 characters).', 'error');
          nameInput.focus();
          return;
        }}
        if (!venue || venue.length < 2) {{
          showFormStatus('Please enter a venue or location.', 'error');
          venueInput.focus();
          return;
        }}
        if (!dateVal) {{
          showFormStatus('Please choose an event date.', 'error');
          dateInput.focus();
          return;
        }}
        if (!url || !url.startsWith('http')) {{
          showFormStatus('Please enter a valid website link (starting with http:// or https://).', 'error');
          urlInput.focus();
          return;
        }}

        // No offset: the server reads it as New York time, so daylight saving is handled there
        // (a hard-coded -04:00 put winter events an hour off).
        const isoDate = `${{dateVal}}T${{timeVal}}:00`;

        const newEvent = {{
          name: name,
          venue: venue,
          date: isoDate,
          url: url,
          category: category,
          city: city,
          address: address,
          price: price || null,
          description: desc,
          _is_community: true,
          submitted_at: new Date().toISOString(),
        }};

        if (btnSubmitAction) {{
          btnSubmitAction.disabled = true;
          const btnText = btnSubmitAction.querySelector('.btn-text');
          const btnSpinner = btnSubmitAction.querySelector('.btn-spinner');
          if (btnText) btnText.style.display = 'none';
          if (btnSpinner) btnSpinner.style.display = 'inline';
        }}

        // Send it first and say it's added only once the server accepted it. The form used to show
        // the event in the visitor's own browser and report success whatever happened (Dec 2026).
        const submitEndpoint = window.EVENT_SUBMISSION_ENDPOINT || {submission_endpoint_js};
        let sent = false;
        let failMsg = 'This site is not taking event submissions yet.';
        if (submitEndpoint) {{
          try {{
            const resp = await fetch(submitEndpoint, {{
              method: 'POST',
              headers: {{ 'Content-Type': 'application/json' }},
              body: JSON.stringify(newEvent),
            }});
            let data = {{}};
            try {{ data = await resp.json(); }} catch (_) {{}}
            sent = resp.ok && data.success !== false;
            if (!sent) failMsg = (data && data.error) || `The server answered ${{resp.status}}. Please try again.`;
          }} catch (err) {{
            console.warn('Event submission failed:', err);
            failMsg = 'We could not reach the server. Check your connection and try again.';
          }}
        }}

        if (!sent) {{
          showFormStatus(`Your event was not added. ${{failMsg}}`, 'error');
          if (btnSubmitAction) {{
            btnSubmitAction.disabled = false;
            const btnText = btnSubmitAction.querySelector('.btn-text');
            const btnSpinner = btnSubmitAction.querySelector('.btn-spinner');
            if (btnText) btnText.style.display = 'inline';
            if (btnSpinner) btnSpinner.style.display = 'none';
          }}
          return;
        }}

        // Submissions are checked by hand before they're published, so the event isn't shown here yet.
        showFormStatus('Thanks! We got your event. We check each one by hand, and it will be on the site once it’s approved, usually within a day.', 'success');

        setTimeout(() => {{
          closeSubmitModal();
          communityForm.reset();
          if (btnSubmitAction) {{
            btnSubmitAction.disabled = false;
            const btnText = btnSubmitAction.querySelector('.btn-text');
            const btnSpinner = btnSubmitAction.querySelector('.btn-spinner');
            if (btnText) btnText.style.display = 'inline';
            if (btnSpinner) btnSpinner.style.display = 'none';
          }}
        }}, 1400);
      }});
    }}

    function showFormStatus(msg, type) {{
      if (!formStatus) return;
      formStatus.textContent = msg;
      formStatus.className = `form-status ${{type}}`;
      formStatus.style.display = 'block';
    }}

    function showVenueFormStatus(msg, type) {{
      if (!formVenueStatus) return;
      formVenueStatus.textContent = msg;
      formVenueStatus.className = `form-status ${{type}}`;
      formVenueStatus.style.display = 'block';
    }}

    if (suggestVenueForm) {{
      suggestVenueForm.addEventListener('submit', async (e) => {{
        e.preventDefault();

        const hp = suggestVenueForm.querySelector('input[name="_hp_company"]');
        if (hp && hp.value) {{
          closeSubmitModal();
          return;
        }}

        const nameInput = document.getElementById('vn-name');
        const urlInput = document.getElementById('vn-url');
        const citySelect = document.getElementById('vn-city');
        const catSelect = document.getElementById('vn-category');
        const addrInput = document.getElementById('vn-address');
        const notesInput = document.getElementById('vn-notes');

        const name = (nameInput.value || '').trim();
        const url = (urlInput.value || '').trim();
        const city = citySelect ? citySelect.value : 'manhattan';
        const category = catSelect ? catSelect.value : 'music';
        const address = (addrInput ? addrInput.value : '').trim();
        const notes = (notesInput ? notesInput.value : '').trim();

        if (!name || name.length < 2) {{
          showVenueFormStatus('Please enter a venue or space name.', 'error');
          nameInput.focus();
          return;
        }}
        if (!url || !url.startsWith('http')) {{
          showVenueFormStatus('Please enter a valid website link (starting with http:// or https://).', 'error');
          urlInput.focus();
          return;
        }}

        const newVenue = {{
          type: 'suggest_venue',
          name: name,
          url: url,
          city: city,
          category: category,
          address: address,
          notes: notes,
          submitted_at: new Date().toISOString(),
        }};

        if (btnSubmitVenue) {{
          btnSubmitVenue.disabled = true;
          const btnText = btnSubmitVenue.querySelector('.btn-text');
          const btnSpinner = btnSubmitVenue.querySelector('.btn-spinner');
          if (btnText) btnText.style.display = 'none';
          if (btnSpinner) btnSpinner.style.display = 'inline';
        }}

        try {{
          const stored = JSON.parse(localStorage.getItem('nyc_suggested_venues') || '[]');
          stored.push(newVenue);
          localStorage.setItem('nyc_suggested_venues', JSON.stringify(stored.slice(-20)));
        }} catch (_) {{}}

        // Same as events: report success only when the server took it.
        const submitEndpoint = window.EVENT_SUBMISSION_ENDPOINT || {submission_endpoint_js};
        let venueSent = false;
        let venueFail = 'This site is not taking suggestions yet.';
        if (submitEndpoint) {{
          try {{
            const resp = await fetch(submitEndpoint, {{
              method: 'POST',
              headers: {{ 'Content-Type': 'application/json' }},
              body: JSON.stringify(newVenue),
            }});
            let data = {{}};
            try {{ data = await resp.json(); }} catch (_) {{}}
            venueSent = resp.ok && data.success !== false;
            if (!venueSent) venueFail = (data && data.error) || `The server answered ${{resp.status}}. Please try again.`;
          }} catch (err) {{
            console.warn('Venue suggestion failed:', err);
            venueFail = 'We could not reach the server. Check your connection and try again.';
          }}
        }}

        if (!venueSent) {{
          showVenueFormStatus(`Your suggestion was not sent. ${{venueFail}}`, 'error');
          if (btnSubmitVenue) {{
            btnSubmitVenue.disabled = false;
            const btnText = btnSubmitVenue.querySelector('.btn-text');
            const btnSpinner = btnSubmitVenue.querySelector('.btn-spinner');
            if (btnText) btnText.style.display = 'inline';
            if (btnSpinner) btnSpinner.style.display = 'none';
          }}
          return;
        }}

        showVenueFormStatus('Venue suggestion received! Thank you for helping {site_name} grow.', 'success');

        setTimeout(() => {{
          closeSubmitModal();
          suggestVenueForm.reset();
          if (btnSubmitVenue) {{
            btnSubmitVenue.disabled = false;
            const btnText = btnSubmitVenue.querySelector('.btn-text');
            const btnSpinner = btnSubmitVenue.querySelector('.btn-spinner');
            if (btnText) btnText.style.display = 'inline';
            if (btnSpinner) btnSpinner.style.display = 'none';
          }}
        }}, 1600);
      }});
    }}

    repositionPastBanner();
    updateDayHeadings();
    scheduleMidnightRefresh();
    setInterval(checkDayRollover, 60000);

    loadLocalCommunityEvents();
    initTimeDropdowns();
    const THEME_KEY = 'nyc_events_theme';
    const THEME_MANUAL_KEY = 'nyc_events_theme_manual';
    const VALID_THEMES = BASE_THEMES.concat(HOLIDAY_KEYS);
    function setTheme(t, save) {{
      const theme = VALID_THEMES.includes(t) ? t : 'classic';
      const wasLight = document.documentElement.getAttribute('data-theme') === 'light';
      document.documentElement.setAttribute('data-theme', theme);
      if (glMap && wasLight !== (theme === 'light')) glMap.setStyle(glStyleUrl(), {{ diff: false }});
      document.querySelectorAll('.theme-pill-btn').forEach(b => {{
        const on = b.dataset.theme === theme;
        b.classList.toggle('active', on);
        b.setAttribute('aria-checked', on ? 'true' : 'false');
      }});
      if (save) {{
        try {{ localStorage.setItem(THEME_KEY, theme); localStorage.setItem(THEME_MANUAL_KEY, localISODate(new Date())); }} catch (_) {{}}
      }}
    }}
    // The holiday pill: today's holiday (or a ?theme= holiday preview) gets a labeled button
    // at the front of the picker; hidden on ordinary days.
    (function () {{
      const btn = document.getElementById('theme-pill-holiday');
      if (!btn) return;
      const preview = new URLSearchParams(location.search).get('theme');
      const key = HOLIDAY_KEYS.includes(preview) ? preview : getClientSeasonalTheme(new Date());
      const meta = key && HOLIDAY_META[key];
      if (!meta) {{ btn.hidden = true; return; }}
      btn.dataset.theme = key;
      btn.title = meta.label + ' theme';
      btn.innerHTML = '<span class="holiday-pill-emoji">' + meta.emoji + '</span><span class="holiday-pill-label">' + meta.label + '</span>';
      btn.hidden = false;
    }})();
    document.querySelectorAll('.theme-pill-btn').forEach(btn => btn.addEventListener('click', () => setTheme(btn.dataset.theme, true)));
    setTheme(document.documentElement.getAttribute('data-theme') || '{default_theme}', false);
    // Until the visitor picks a theme, follow their device when it switches (e.g. at sunset).
    try {{
      const schemeQuery = window.matchMedia('(prefers-color-scheme: light)');
      const followDevice = () => {{
        let picked = null;
        try {{ picked = localStorage.getItem(THEME_KEY); }} catch (_) {{}}
        if (!picked) setTheme(pickTheme(), false);
      }};
      if (schemeQuery.addEventListener) schemeQuery.addEventListener('change', followDevice);
      else if (schemeQuery.addListener) schemeQuery.addListener(followDevice);
    }} catch (_) {{}}

    // My Schedule. Sharing puts the event details in the link itself, so a shared schedule needs no
    // account or server and keeps working after its events roll off the site.
    const scheduleModal = document.getElementById('schedule-share-modal');
    const scheduleName = document.getElementById('schedule-share-name');
    const scheduleLink = document.getElementById('schedule-share-link');
    const scheduleSub = document.getElementById('schedule-share-sub');
    const scheduleCopy = document.getElementById('schedule-share-copy');
    const scheduleSend = document.getElementById('schedule-share-send');
    const scheduleOpen = document.getElementById('schedule-share-open');
    const STARRED_KEY = '{storage_prefix}nyc_starred_events';
    const SCHEDULE_DETAILS_KEY = '{storage_prefix}nyc_schedule_events';
    const SCHEDULE_NAME_KEY = '{storage_prefix}nyc_schedule_name';
    let scheduleEvents = [];

    function eventKey(li) {{
      const day = li.closest('[data-date]');
      const a = li.querySelector('.what a');
      return `${{day ? day.dataset.date : ''}}|${{li.dataset.epoch || ''}}|${{a ? a.textContent.trim() : ''}}`;
    }}

    function setStar(btn, on) {{
      btn.classList.toggle('starred', on);
      btn.textContent = on ? '★' : '☆';
      btn.setAttribute('aria-label', on ? 'Remove from My Schedule' : 'Add to My Schedule');
    }}

    function markStars(root) {{
      if (!starredEvents.size) return;
      root.querySelectorAll('.event').forEach(li => {{
        const btn = li.querySelector('.star-btn');
        if (btn && starredEvents.has(eventKey(li))) setStar(btn, true);
      }});
    }}

    function updateScheduleBar() {{
      if (!scheduleBar) return;
      const n = starredEvents.size;
      scheduleBar.style.display = n > 0 ? 'flex' : 'none';
      scheduleCount.textContent = n > 0 ? `(${{n}})` : '';
      scheduleView.setAttribute('aria-pressed', starredOnly ? 'true' : 'false');
      if (!n && starredOnly) {{ starredOnly = false; apply(); stateToHash(); }}
    }}

    function scheduleDetails() {{
      try {{
        const d = JSON.parse(localStorage.getItem(SCHEDULE_DETAILS_KEY) || '{{}}');
        return (d && typeof d === 'object') ? d : {{}};
      }} catch (_) {{ return {{}}; }}
    }}

    function scheduleRow(li) {{
      const m = extractEventMetaFromLi(li);
      if (!m.dt || isNaN(m.dt.getTime())) return null;
      const epoch = li.dataset.epoch ? parseInt(li.dataset.epoch, 10) : Math.floor(m.dt.getTime() / 1000);
      // The last field marks a listing with a date but no time, so it isn't shown at a made-up hour
      return [m.title, epoch, m.venue, m.url, li.dataset.epoch ? 0 : 1];
    }}

    // With something saved, keep the My Schedule page in this browser so it opens without a signal (sw.js)
    const keepOffline = () => {{
      if (!UX_PREFIX && starredEvents.size && 'serviceWorker' in navigator && location.protocol !== 'file:') {{
        navigator.serviceWorker.register('{asset_prefix}sw.js').catch(() => {{}});
      }}
    }};

    function saveStars(details) {{
      keepOffline();
      try {{
        localStorage.setItem(STARRED_KEY, JSON.stringify(Array.from(starredEvents)));
        localStorage.setItem(SCHEDULE_DETAILS_KEY, JSON.stringify(details));
      }} catch (_) {{}}
      document.dispatchEvent(new CustomEvent('stars-saved'));   // follow_pages.py saves them online
    }}

    const readStars = () => {{
      try {{
        const raw = JSON.parse(localStorage.getItem(STARRED_KEY) || '[]');
        if (Array.isArray(raw)) starredEvents = new Set(raw);
      }} catch (_) {{}}
    }};
    // Starred or removed in another tab, or on another device with the same list
    const starsChanged = () => {{
      readStars();
      document.querySelectorAll('.event .star-btn').forEach(btn => {{
        const on = starredEvents.has(eventKey(btn.closest('.event')));
        if (btn.classList.contains('starred') !== on) setStar(btn, on);
      }});
      updateScheduleBar();
      if (starredOnly) apply();
    }};
    document.addEventListener('stars-change', starsChanged);
    window.addEventListener('storage', e => {{ if (e.key === STARRED_KEY) starsChanged(); }});

    // My Schedule keeps an event for 24 hours after it starts
    function loadStarredState() {{
      readStars();
      const details = scheduleDetails();
      const cutoff = Math.floor(Date.now() / 1000) - 86400;
      const past = Object.keys(details).filter(k => Array.isArray(details[k]) && details[k][1] < cutoff);
      if (past.length) {{
        past.forEach(k => {{ delete details[k]; starredEvents.delete(k); }});
        saveStars(details);
      }}
      markStars(document);
    }}

    document.addEventListener('click', e => {{
      const btn = e.target.closest && e.target.closest('.star-btn');
      if (!btn) return;
      e.preventDefault();
      const li = btn.closest('.event');
      if (!li) return;
      const key = eventKey(li);
      readStars();
      const nowStarred = !starredEvents.has(key);
      const details = scheduleDetails();
      if (nowStarred) {{
        starredEvents.add(key);
        const row = scheduleRow(li);
        if (row) details[key] = row;
      }} else {{
        starredEvents.delete(key);
        delete details[key];
      }}
      saveStars(details);
      // A Near Me list holds copies of the cards, so update every copy of this one
      // and a search result is a copy of a card in the day list
      document.querySelectorAll(`[data-date="${{key.split('|')[0]}}"] .event`).forEach(other => {{
        if (eventKey(other) === key) {{
          const b = other.querySelector('.star-btn');
          if (b) setStar(b, nowStarred);
        }}
      }});
      updateScheduleBar();
      if (starredOnly) apply();
    }});

    async function encodeSchedule(obj) {{
      let bytes = new TextEncoder().encode(JSON.stringify(obj));
      let tag = 'j';
      if (window.CompressionStream) {{
        try {{
          const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream('deflate-raw'));
          bytes = new Uint8Array(await new Response(stream).arrayBuffer());
          tag = 'z';
        }} catch (_) {{}}
      }}
      let bin = '';
      bytes.forEach(b => {{ bin += String.fromCharCode(b); }});
      return tag + btoa(bin).split('+').join('-').split('/').join('_').split('=').join('');
    }}

    async function refreshScheduleLink() {{
      const name = scheduleName.value.trim();
      try {{ localStorage.setItem(SCHEDULE_NAME_KEY, name); }} catch (_) {{}}
      const hash = await encodeSchedule({{ v: 1, n: name, e: scheduleEvents }});
      // Relative to this page: the site lives under /nyc_events/ on GitHub Pages
      const link = `${{new URL('{asset_prefix}schedule/', location.href).href}}#${{hash}}`;
      scheduleLink.value = link;
      scheduleOpen.href = link;
    }}

    async function openScheduleShare() {{
      const saved = scheduleDetails();
      const cutoff = Math.floor(Date.now() / 1000) - 86400;
      scheduleEvents = Array.from(starredEvents).map(k => saved[k]).filter(r => Array.isArray(r) && r[1] >= cutoff)
        .sort((a, b) => a[1] - b[1]);
      const left = starredEvents.size - scheduleEvents.length;
      scheduleSub.textContent = `${{scheduleEvents.length}} upcoming ${{scheduleEvents.length === 1 ? 'event' : 'events'}}` +
        (left > 0 ? `. ${{left}} past or undated ${{left === 1 ? 'event is' : 'events are'}} left out.` : '.');
      try {{ scheduleName.value = localStorage.getItem(SCHEDULE_NAME_KEY) || ''; }} catch (_) {{}}
      await refreshScheduleLink();
      scheduleSend.style.display = navigator.share ? 'inline-block' : 'none';
      scheduleCopy.disabled = scheduleEvents.length === 0;
      scheduleModal.style.display = 'flex';
      scheduleCopy.focus();
    }}

    function closeScheduleShare() {{
      scheduleModal.style.display = 'none';
    }}

    if (scheduleBar) {{
      scheduleView.addEventListener('click', () => {{
        starredOnly = !starredOnly;
        apply();
        stateToHash();
        if (starredOnly) window.scrollTo({{ top: 0 }});
      }});
      document.getElementById('schedule-share').addEventListener('click', openScheduleShare);
      document.getElementById('schedule-share-close').addEventListener('click', closeScheduleShare);
      scheduleModal.addEventListener('click', e => {{ if (e.target === scheduleModal) closeScheduleShare(); }});
      document.addEventListener('keydown', e => {{
        if (e.key === 'Escape' && scheduleModal.style.display !== 'none') closeScheduleShare();
      }});
      scheduleName.addEventListener('input', refreshScheduleLink);
      scheduleCopy.addEventListener('click', async () => {{
        try {{
          await navigator.clipboard.writeText(scheduleLink.value);
        }} catch (_) {{
          scheduleLink.select();
          document.execCommand('copy');
        }}
        scheduleCopy.textContent = 'Copied';
        setTimeout(() => {{ scheduleCopy.textContent = 'Copy link'; }}, 1500);
      }});
      scheduleSend.addEventListener('click', () => {{
        navigator.share({{ title: 'My schedule', url: scheduleLink.value }}).catch(() => {{}});
      }});
    }}

    // No install banner: the browser's offer waits behind a small link in the footer.
    let pwaPrompt = null;
    window.addEventListener('beforeinstallprompt', e => {{
      e.preventDefault();
      pwaPrompt = e;
      document.getElementById('pwa-install-wrap').hidden = false;
    }});
    document.getElementById('pwa-install-btn').addEventListener('click', () => {{
      if (!pwaPrompt) return;
      pwaPrompt.prompt();
      pwaPrompt.userChoice.finally(() => {{
        pwaPrompt = null;
        document.getElementById('pwa-install-wrap').hidden = true;
      }});
    }});

{clean_layout.JS_PRE if clean else ''}{ux_home.HOME_JS}
    loadStarredState();
    hashToState();
{clean_layout.JS_POST + picks_strip.JS if clean else ''}    apply(false);
  </script>
  {"" if cfg else follow_pages.script_tag(asset_prefix)}
</body>
</html>"""
    if split_deferred:
        return page_html, deferred_files
    return page_html
