"""SF Bay Area hub/category subpages under /sanfrancisco/<slug>/.

Provides the same rich category, vibe, time, and regional subpages as the main
NYC site, tailored for the San Francisco Bay Area (America/Los_Angeles timezone,
Bay Area regions, SF-specific venues, and zero NYC copy).
"""

import json
import os
import re
from datetime import datetime, timedelta
from html import escape

import cities
import comedy_hub
import edm_hub
import film_hub
import hub_theme
import markets_hub
import seo
import tech_hub
from lgbtq import is_lgbtq_event
from scrapers import category_bucket

SF_SITE_NAME = "SF Bay Area Fun Events"
SF_PATH_PREFIX = "sanfrancisco"

_SF_REGIONS = (
    ("sf", "San Francisco"),
    ("east_bay", "East Bay"),
    ("peninsula", "Peninsula"),
    ("south_bay", "South Bay"),
    ("north_bay", "North Bay"),
    ("citywide", "Bay Area"),
)

SF_HUBS = {
    # Time hubs
    "today": {
        "title": "SF Bay Area Events Today & Tonight",
        "time": "today",
        "subtitle": "What's happening in San Francisco and across the Bay Area today and tonight: concerts, comedy, DJ sets, art, and free things to do.",
        "badge": "TODAY IN SF BAY AREA",
        "query": "",
        "group": "time",
        "icon": "📅",
    },
    "this-weekend": {
        "title": "Things to Do in SF Bay Area This Weekend",
        "time": "weekend",
        "subtitle": "Concerts, comedy, DJ nights, markets, film screenings, and free events across San Francisco, East Bay, Peninsula, South Bay, and North Bay this weekend.",
        "badge": "THIS WEEKEND",
        "query": "#t=weekend",
        "group": "time",
        "icon": "🗓️",
    },
    # Categories & Vibes
    "live-music": {
        "title": "Live Music & Concerts in SF Bay Area",
        "bucket": "Music & nightlife",
        "cats": {"music"},
        "subtitle": "Concerts and indie shows at The Fillmore, The Warfield, The Independent, Fox Theater Oakland, Greek Theatre Berkeley, and intimate rooms across the Bay.",
        "badge": "LIVE MUSIC",
        "query": "#cat=Music+%26+nightlife",
        "group": "vibe",
        "icon": "🎸",
    },
    "edm": {
        "title": "EDM, Techno & DJ Nights in SF Bay Area",
        "matcher": "edm",
        "style": "edm",
        "limit": edm_hub.CARD_LIMIT,
        "subtitle": "Techno, house, bass, and underground dance parties at The Midway, Public Works, 1015 Folsom, Audio, Halcyon, Monarch, DNA Lounge, and East Bay clubs.",
        "badge": "EDM & DJ NIGHTS",
        "query": "#cat=Music+%26+nightlife",
        "group": "vibe",
        "icon": "⚡",
    },
    "comedy": {
        "title": "Stand-Up Comedy Shows in SF Bay Area",
        "matcher": "comedy",
        "style": "comedy",
        "limit": comedy_hub.CARD_LIMIT,
        "subtitle": "Stand-up, improv, and comedy nights at Punch Line SF, Cobb's Comedy Club, Cheaper Than Therapy, The Function, San Jose Improv, and local showcases.",
        "badge": "COMEDY",
        "query": "#cat=Arts+%26+culture",
        "group": "vibe",
        "icon": "🎤",
    },
    "free": {
        "title": "Free Events & Things to Do in SF Bay Area",
        "free": True,
        "subtitle": "Free concerts, park programs, museum days, gallery openings, community gatherings, and free nightlife across the Bay Area.",
        "badge": "FREE EVENTS",
        "query": "#free=1",
        "group": "vibe",
        "icon": "🆓",
    },
    "jazz": {
        "title": "Live Jazz & Blues in SF Bay Area",
        "matcher": "jazz",
        "subtitle": "Live jazz and blues sets at SFJAZZ, Black Cat, Yoshi's Oakland, Blue Note Napa, Kuumbwa Jazz, Mr. Tipple's, and neighborhood clubs.",
        "badge": "JAZZ & BLUES",
        "query": "#cat=Music+%26+nightlife&q=jazz",
        "group": "vibe",
        "icon": "🎷",
    },
    "film": {
        "title": "SF Bay Area Movie Showtimes & Film Screenings",
        "matcher": "film",
        "style": "film",
        "use_dated_all": True,
        "limit": film_hub.CARD_LIMIT,
        "subtitle": "Indie films, 35mm revivals, Q&As, and showtimes at Roxie Theater, Castro Theatre, Alamo Drafthouse New Mission, Balboa, 4 Star, BAMPFA, Grand Lake, and more.",
        "badge": "MOVIES & FILM",
        "query": "#cat=Arts+%26+culture&q=film",
        "group": "vibe",
        "icon": "🎬",
    },
    "markets": {
        "title": "Markets, Fairs & Festivals in SF Bay Area",
        "matcher": "markets",
        "style": "markets",
        "limit": markets_hub.CARD_LIMIT,
        "subtitle": "Farmers markets, flea markets, night markets, craft fairs, vintage pop-ups, and street festivals across San Francisco and the Bay Area.",
        "badge": "MARKETS & FESTIVALS",
        "query": "#cat=Markets+%26+Festivals",
        "group": "vibe",
        "icon": "🛍️",
    },
    "dance": {
        "title": "Social Dance in SF Bay Area — Salsa, Bachata, Swing & Tango",
        "matcher": "dance",
        "subtitle": "Salsa, bachata, swing, lindy hop, tango, contra, and social dance nights across San Francisco, Oakland, Berkeley, and the South Bay.",
        "badge": "SOCIAL DANCE",
        "query": "#cat=Music+%26+nightlife&q=dance",
        "group": "vibe",
        "icon": "💃",
    },
    "books": {
        "title": "Book Talks, Author Readings & Poetry in SF Bay Area",
        "matcher": "books",
        "subtitle": "Author talks, book launches, and poetry readings at City Lights, Green Apple Books, The Booksmith, Book Passage, Kepler's, and Bay Area libraries.",
        "badge": "BOOKS & LITERARY",
        "query": "#cat=Arts+%26+culture",
        "group": "vibe",
        "icon": "📚",
    },
    "trivia-board-games": {
        "title": "Trivia, Board Games & Game Nights in SF Bay Area",
        "matcher": "games",
        "subtitle": "Weekly bar trivia, board game nights, tabletop RPGs, chess meetups, mahjong, and arcade socials across the Bay Area.",
        "badge": "GAMES & TRIVIA",
        "query": "#q=trivia",
        "group": "vibe",
        "icon": "🎲",
    },
    "theater": {
        "title": "Theater, Musicals & Performing Arts in SF Bay Area",
        "bucket": "Theater",
        "cats": {"theater", "stage"},
        "subtitle": "Broadway tours, regional theater, ballet, opera, and cabaret at Orpheum Theatre, Curran, Golden Gate Theatre, A.C.T., Berkeley Rep, and local stages.",
        "badge": "THEATER",
        "query": "#cat=Theater",
        "group": "vibe",
        "icon": "🎭",
    },
    "art": {
        "title": "Art Exhibitions, Galleries & Museums in SF Bay Area",
        "matcher": "art",
        "subtitle": "Gallery openings, art walks, museum nights, and exhibitions at SFMOMA, de Young, Legion of Honor, Asian Art Museum, Exploratorium, and Oakland Museum.",
        "badge": "ART & MUSEUMS",
        "query": "#cat=Arts+%26+culture",
        "group": "vibe",
        "icon": "🎨",
    },
    "lgbtq": {
        "title": "LGBTQ+, Queer & Drag Events in SF Bay Area",
        "matcher": "lgbtq",
        "subtitle": "Queer nightlife, drag shows, sapphic parties, cabaret, and community events in the Castro, SoMa, Mission, Oakland, and across the Bay Area.",
        "badge": "LGBTQ+ & QUEER",
        "query": "#lgbtq=1",
        "group": "vibe",
        "icon": "🏳️‍🌈",
    },
    "tech": {
        "title": "Tech, AI, Startups & Founder Events in SF Bay Area",
        "matcher": "tech",
        "style": "tech",
        "limit": tech_hub.CARD_LIMIT,
        "subtitle": "AI meetups, hackathons, demo days, founder mixers, developer talks, and startup events across San Francisco and Silicon Valley.",
        "badge": "TECH & AI",
        "query": "#q=tech",
        "group": "vibe",
        "icon": "💻",
    },
    "karaoke": {
        "title": "Karaoke, Open Mics & Spoken Word in SF Bay Area",
        "matcher": "karaoke",
        "subtitle": "Karaoke nights, live-band sing-alongs, music and comedy open mics, and poetry slams across San Francisco and the East Bay.",
        "badge": "KARAOKE & OPEN MICS",
        "query": "#q=karaoke",
        "group": "vibe",
        "icon": "🎙️",
    },
    "outdoors": {
        "title": "Hikes, Run Clubs & Outdoor Events in SF Bay Area",
        "matcher": "outdoors",
        "subtitle": "Group hikes, social run clubs, kayaking, birding walks, bike rides, and outdoor fitness in Golden Gate Park, Presidio, Marin Headlands, and East Bay trails.",
        "badge": "OUTDOORS",
        "query": "#cat=Outdoors+%26+active",
        "group": "vibe",
        "icon": "🌲",
    },
    # Regional hubs
    "sf-city": {
        "title": "San Francisco Events Calendar",
        "region": "sf",
        "subtitle": "Concerts, nightlife, comedy, film, museums, and neighborhood happenings across San Francisco — from the Mission and SoMa to North Beach and Golden Gate Park.",
        "badge": "SAN FRANCISCO",
        "query": "#city=sf",
        "group": "region",
        "icon": "🌉",
    },
    "east-bay": {
        "title": "East Bay Events Calendar (Oakland & Berkeley)",
        "region": "east_bay",
        "subtitle": "Shows, jazz, theater, markets, and community events across Oakland, Berkeley, Alameda, Emeryville, and the wider East Bay.",
        "badge": "EAST BAY",
        "query": "#city=east_bay",
        "group": "region",
        "icon": "🌳",
    },
    "south-bay": {
        "title": "South Bay Events Calendar (San Jose & Silicon Valley)",
        "region": "south_bay",
        "subtitle": "Concerts, comedy, tech meetups, and cultural events across San Jose, Santa Clara, Sunnyvale, Cupertino, Campbell, and Santa Cruz.",
        "badge": "SOUTH BAY",
        "query": "#city=south_bay",
        "group": "region",
        "icon": "☀️",
    },
    "peninsula": {
        "title": "Peninsula Events Calendar (Palo Alto to San Mateo)",
        "region": "peninsula",
        "subtitle": "Live music, talks, outdoor events, and performances across Palo Alto, Stanford, Menlo Park, Redwood City, San Mateo, and Half Moon Bay.",
        "badge": "PENINSULA",
        "query": "#city=peninsula",
        "group": "region",
        "icon": "🌿",
    },
    "north-bay": {
        "title": "North Bay Events Calendar (Marin, Napa & Sonoma)",
        "region": "north_bay",
        "subtitle": "Concerts, wine country jazz, hikes, and cultural events across Mill Valley, Sausalito, San Rafael, Petaluma, Napa, and Sonoma.",
        "badge": "NORTH BAY",
        "query": "#city=north_bay",
        "group": "region",
        "icon": "🍷",
    },
}


# --- SF-specific matchers ---

_SF_EDM_VENUES = (
    "1015 folsom", "the midway", "midway sf", "public works", "audio sf",
    "halcyon", "monarch sf", "monarch", "dna lounge", "great northern",
    "f8 1192 folsom", "cat club", "crybaby", "temple nightclub", "temple sf",
    "19hz", "ra.co", "resident advisor", "bar part time", "madarae",
)

_SF_COMEDY_VENUES = (
    "punch line", "cobb's comedy", "cobbs comedy", "cheaper than therapy",
    "the function", "san jose improv", "alameda comedy", "rooster t. feathers",
    "don't tell comedy", "b.a.t.s.", "endgames improv", "secret improv",
    "sf sketchfest", "comedy oakland", "laughing monk",
)
_COMEDY_RE = re.compile(
    r"\b(?:stand[- ]?up|comedy|comedian|improv|sketch comedy|open mic comedy|roast battle|laugh)\b",
    re.IGNORECASE,
)

_SF_JAZZ_VENUES = (
    "sfjazz", "sf jazz", "black cat", "yoshi's", "yoshis", "blue note napa",
    "kuumbwa jazz", "mr. tipple", "mr tipple", "keys jazz", "club deluxe",
    "sheba piano", "dawn club", "bix", "bird & beckett", "red poppy art house",
)

_SF_FILM_VENUES = (
    "roxie theater", "roxie", "castro theatre", "alamo drafthouse", "new mission",
    "balboa theater", "4 star theater", "4-star theater", "vogue theater",
    "bampfa", "pacific film archive", "grand lake theater", "new parkway",
    "rafael film center", "stanford theatre", "opera plaza", "presidio theatre",
    "embarcadero center cinema", "landmark", "amc metreon", "amc kabuki",
    "cinemark", "century", "rialto cinemas", "cerrito theater",
)

_SF_BOOKSTORES = (
    "city lights", "green apple books", "booksmith", "omnivore books",
    "book passage", "pegasus books", "mrs. dalloway", "kepler's", "keplers",
    "copperfield's", "dog eared books", "foliomark", "medicines & books",
    "sfpl", "san francisco public library", "oakland public library",
    "berkeley public library", "mechanics' institute",
)

_SF_ART_VENUES = (
    "sfmoma", "de young", "legion of honor", "asian art museum",
    "exploratorium", "yerba buena", "ybca", "oakland museum", "omca",
    "contemporary jewish museum", "museum of the african diaspora", "moad",
    "cantor arts", "di rosa", "headlands center", "minnesota street project",
    "institute of contemporary art", "ica sf", "gray area",
)
_ART_RE = re.compile(
    r"\b(?:exhibition|gallery|art walk|art opening|first friday|museum|sculpture|"
    r"photography|printmaking|ceramics|pottery|painting|mural|open studios|drawing|sketching)\b",
    re.IGNORECASE,
)

_SF_QUEER_VENUES = (
    "oasis sf", "sf oasis", "the stud", "el rio", "jolene's", "jolenes",
    "beaux", "midnight sun", "the cafe", "toad hall", "lookout sf",
    "white horse inn", "mother bar", "wild side west", "sf lgbt center",
)

_GAMES_RE = re.compile(
    r"\b(?:trivia|board game|game night|tabletop|chess|d&d|dungeons\s*(?:&|and)\s*dragons|"
    r"mahjong|puzzle|quiz night|pub quiz|bingo|arcade|magic:\s*the gathering|mtg|catan|poker)\b",
    re.IGNORECASE,
)

_TECH_RE = re.compile(
    r"\b(?:ai|artificial intelligence|llm|genai|machine learning|startup|startups|founder|"
    r"founders|hackathon|demo day|developer|developers|engineer|engineering|tech\s+meetup|"
    r"silicon valley|venture capital|vc\b|yc\b|y combinator|robotics|open source|python|"
    r"javascript|typescript|rust\b|kubernetes|cloud|cybersecurity|web3|crypto|saas|b2b|"
    r"vibe\s*cod|agentic|mcp\b)\b",
    re.IGNORECASE,
)

_OUTDOORS_RE = re.compile(
    r"\b(?:hike|hiking|trail|run club|running club|group run|social run|5k|10k|half marathon|"
    r"marathon|bike ride|cycling|kayak|paddleboard|birding|bird walk|nature walk|beach cleanup|"
    r"park cleanup|outdoor yoga|forest bathing|foraging|botanical|climbing|surfing|stroll)\b",
    re.IGNORECASE,
)


def _sf_time(t):
    """Convert a datetime to America/Los_Angeles (PACIFIC)."""
    if not isinstance(t, datetime):
        return None
    if t.tzinfo is None:
        return t.replace(tzinfo=cities.PACIFIC)
    return t.astimezone(cities.PACIFIC)


def _sf_upcoming(dated, include_tba=False):
    now = datetime.now(cities.PACIFIC)
    start = now - timedelta(hours=2)
    out, tba = [], []
    rows = dated if (dated and isinstance(dated[0], dict)) else [e for _day, evs in (dated or []) for e in evs]
    for e in rows:
        t = _sf_time(e.get("_time"))
        if t is not None:
            if t >= start:
                out.append(e)
        elif include_tba:
            tba.append(e)
    out.sort(key=lambda e: _sf_time(e["_time"]))
    return out + tba


def _matches_sf_matcher(matcher, e):
    from template import event_genre

    cat = (e.get("category") or "other").lower()
    title = e.get("name") or e.get("title") or ""
    desc = e.get("description") or e.get("desc") or ""
    venue = f"{e.get('venue') or ''} {e.get('_source_venue') or ''}".lower()
    genre = event_genre(e) or (e.get("music_genre") or e.get("genre") or "").lower()
    kids = cat in ("kids", "family")

    if matcher == "edm":
        if edm_hub.is_edm_event(e):
            return True
        if kids or cat in ("comedy", "theater", "books", "film", "sports", "talks"):
            return False
        if genre == "electronic" or cat == "clubbing":
            return True
        if cat in ("music", "nightlife", "dance", "other") and any(v in venue for v in _SF_EDM_VENUES):
            return True
        return False

    if matcher == "comedy":
        if kids:
            return False
        if cat == "comedy":
            return True
        if any(v in venue for v in _SF_COMEDY_VENUES):
            return True
        return bool(_COMEDY_RE.search(title))

    if matcher == "jazz":
        if kids or cat in ("dance", "services") or re.search(r"(?i)\b(?:candlelight|open mic)\b", title):
            return False
        if cat in ("music", "clubbing", "nightlife") and any(v in venue for v in _SF_JAZZ_VENUES):
            return True
        return bool(seo._JAZZ_RE.search(title)) or (genre == "jazz_blues" and cat in ("music", "clubbing", "nightlife"))

    if matcher == "film":
        if e.get("film_only"):
            return True
        if kids:
            return False
        if cat == "film":
            return True
        if any(v in venue for v in _SF_FILM_VENUES) and cat in ("film", "arts", "art", "other", "community"):
            return True
        return bool(seo._FILM_RE.search(title))

    if matcher == "markets":
        if cat == "markets":
            return True
        return bool(markets_hub.is_market(e) or markets_hub.is_vendor_festival(e))

    if matcher == "dance":
        if kids:
            return False
        return (cat == "dance" and not re.search(r"(?i)\bnutcracker\b", title)) or bool(seo._DANCE_RE.search(title))

    if matcher == "books":
        if re.search(r"(?i)\b(?:trivia|speed[- ]?dating|grades?\s*\d|ages\s*\d|children|kids|elementary|teens?)\b", title):
            return False
        if cat == "books":
            return True
        if bool(seo._BOOK_RE.search(title)):
            return True
        return cat in ("talks", "community", "art", "arts", "other") and any(b in venue for b in _SF_BOOKSTORES)

    if matcher == "games":
        if cat in ("gaming", "games"):
            return True
        return bool(_GAMES_RE.search(title))

    if matcher == "art":
        if kids:
            return False
        if cat in ("art", "arts"):
            return True
        if any(v in venue for v in _SF_ART_VENUES):
            return True
        return bool(_ART_RE.search(title))

    if matcher == "lgbtq":
        if is_lgbtq_event(e):
            return True
        return any(v in venue for v in _SF_QUEER_VENUES)

    if matcher == "tech":
        if cat == "tech":
            return True
        return bool(_TECH_RE.search(title)) or (cat in ("talks", "community", "other") and bool(_TECH_RE.search(desc)))

    if matcher == "karaoke":
        if kids:
            return False
        if cat == "karaoke":
            return True
        return bool(seo._KARAOKE_RE.search(title))

    if matcher == "outdoors":
        if kids or re.search(r"(?i)\b(?:meeting|committee)\b", title):
            return False
        if cat in ("outdoors", "fitness"):
            return True
        return bool(_OUTDOORS_RE.search(title))

    return False


def sf_hub_events(hub, dated, limit=None):
    """Deduplicated upcoming Bay Area events matching an SF hub's filters, in start order."""
    from template import _is_event_free, listing_sold_out

    today = datetime.now(cities.PACIFIC).date()
    time_rule = hub.get("time")
    is_film = hub.get("matcher") == "film"
    is_markets = hub.get("matcher") == "markets"
    out = []

    for e in _sf_upcoming(dated, include_tba=is_markets):
        if e.get("film_only") and not is_film:
            continue
        if listing_sold_out(e):
            continue
        t = _sf_time(e.get("_time"))
        d = t.date() if t else None
        if time_rule == "today" and d != today:
            continue
        if time_rule == "weekend" and d not in seo._weekend_dates(today):
            continue

        cat = (e.get("category") or "other").lower()
        if cat == "dance class" or cat == "services":
            continue
        if cat == "family" and not is_markets and not hub.get("free") and not hub.get("region") and not hub.get("time"):
            continue

        region = cities.sf_infer_city(e.get("venue"), e.get("_source_venue") or "", event=e)
        if region == "other":
            continue

        if hub.get("region") and region != hub["region"]:
            continue

        if hub.get("free") and not _is_event_free(e):
            continue

        if hub.get("matcher"):
            if not _matches_sf_matcher(hub["matcher"], e):
                continue
        elif hub.get("cats") or hub.get("bucket"):
            cat_ok = (cat in (hub.get("cats") or set())) or (
                hub.get("bucket") and category_bucket(cat) == hub["bucket"]
            )
            if not cat_ok:
                continue

        if is_markets:
            e = markets_hub._enrich_market_event(e, city_config=cities.SF_CONFIG)

        out.append(e)
        if limit and len(out) >= limit:
            break
    return out


def _sf_share_across_days(events, limit):
    by_day = {}
    for e in events:
        t = _sf_time(e.get("_time"))
        if t:
            by_day.setdefault(t.date(), []).append(e)
    per_day = limit // max(len(by_day), 1)
    return [e for evs in by_day.values() for e in evs[:per_day]]


def build_sf_meta_tags(title, description, path, site_url=None):
    """<title>, description, canonical, OpenGraph and Twitter card tags for SF Bay Area pages."""
    site_url = (site_url or seo.get_site_url()).rstrip("/")
    canonical = seo.page_url(path, site_url)
    img = seo.page_url("banner-sf.jpg", site_url)
    t = escape(title)
    d = escape(description)
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1">
<link rel="canonical" href="{escape(canonical)}">
<meta property="og:locale" content="en_US">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SF_SITE_NAME}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(img)}">
<meta property="og:image:alt" content="{SF_SITE_NAME} — live San Francisco Bay Area event calendar">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{escape(img)}">
<link rel="icon" href="{escape(seo.page_url('favicon.ico', site_url))}" sizes="48x48">
<link rel="icon" href="{escape(seo.page_url('favicon.svg', site_url))}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{escape(seo.page_url('apple-touch-icon.png', site_url))}">"""


def _sf_event_schema(e, site_url):
    from template import _is_event_free, listing_sold_out

    t = _sf_time(e.get("_time"))
    name = (e.get("name") or "").strip()
    if not t or not name:
        return None
    venue = e.get("venue") or e.get("_source_venue") or "San Francisco Bay Area"
    region = cities.sf_infer_city(venue, e.get("_source_venue") or "", event=e)
    locality = cities.SF_CITY_LABELS.get(region, "San Francisco") if region not in ("other", "citywide") else "San Francisco"
    address = {"@type": "PostalAddress", "addressLocality": locality, "addressRegion": "CA", "addressCountry": "US"}
    if e.get("address"):
        address["streetAddress"] = e["address"]
    place = {"@type": "Place", "name": venue, "address": address}
    if e.get("lat") is not None and e.get("lng") is not None:
        place["geo"] = {"@type": "GeoCoordinates", "latitude": e["lat"], "longitude": e["lng"]}
    url = e.get("url") or seo.page_url(f"{SF_PATH_PREFIX}/", site_url)
    item = {
        "@type": "Event",
        "name": name,
        "startDate": t.date().isoformat() if e.get("_time_unknown") else t.isoformat(),
        "eventStatus": "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": place,
        "image": [seo.page_url("banner-sf.jpg", site_url)],
        "url": url,
        "description": (e.get("description") or f"{name} at {venue}, {locality}.")[:300],
        "organizer": {"@type": "Organization", "name": e.get("_presenter") or venue, "url": url},
    }
    availability = "SoldOut" if listing_sold_out(e) else "InStock"
    offer = {"@type": "Offer", "url": url, "priceCurrency": "USD", "availability": f"https://schema.org/{availability}"}
    if _is_event_free(e):
        offer["price"] = "0"
    elif seo._price_number(e.get("price")):
        offer["price"] = seo._price_number(e.get("price"))
    if "price" in offer:
        item["offers"] = offer
    return item


_SF_CORE_NAV = (
    ("this-weekend", "This Weekend"),
    ("live-music", "Live Music"),
    ("edm", "DJ & EDM"),
    ("comedy", "Comedy"),
    ("free", "Free"),
    ("film", "Film"),
    ("markets", "Markets"),
    ("tech", "Tech"),
)


_SF_STANDARD_FILTER_CSS = """
  .hub-filter-bar { display:flex; flex-wrap:wrap; align-items:center; justify-content:center; gap:8px; margin:0 auto 14px; max-width:760px; }
  .hub-search-input { flex:1 1 220px; max-width:340px; padding:7px 14px; border-radius:999px; border:1px solid var(--border);
    background:var(--card); color:var(--fg); font:inherit; font-size:13.5px; outline:none; transition:border-color 0.15s ease; }
  .hub-search-input::placeholder { color:var(--muted); }
  .hub-search-input:focus { border-color:var(--accent); }
  .hub-free-chip { background:transparent; color:var(--fg); border:1px solid var(--border); border-radius:999px; padding:6px 14px;
    font:inherit; font-size:13px; font-weight:600; cursor:pointer; transition:all 0.15s ease; }
  .hub-free-chip:hover { border-color:var(--green); color:var(--green); }
  .hub-free-chip.active { background:rgba(74,222,128,.16); border-color:var(--green); color:var(--green); }
  .hub-filter-empty { text-align:center; padding:28px 16px; color:var(--muted); background:var(--card); border:1px solid var(--border);
    border-radius:12px; margin:16px 0; }
  .hub-filter-empty button { margin-top:10px; background:var(--accent); color:#0c0e14; border:none; border-radius:999px;
    padding:7px 16px; font:inherit; font-size:13px; font-weight:700; cursor:pointer; }
  [data-theme="light"] .hub-filter-empty button { color:#ffffff; }
"""

_SF_HUB_FILTER_JS = """<script>
(function () {
  var chips = document.querySelectorAll('.hub-city-chip');
  var searchEl = document.getElementById('hub-search');
  var freeBtn = document.getElementById('hub-free-toggle');
  var resetBtn = document.getElementById('hub-filter-reset');
  var emptyEl = document.getElementById('hub-filter-empty');
  var countEl = document.getElementById('hub-count-text');
  var cards = document.querySelectorAll('.card[data-city]');
  var heads = document.querySelectorAll('h2.day');
  if (!cards.length) return;
  var baseCountText = countEl ? countEl.textContent : '';
  var activeCity = 'all';
  var freeOnly = false;

  function apply() {
    var q = searchEl ? searchEl.value.trim().toLowerCase() : '';
    var days = {};
    var visible = 0;
    cards.forEach(function (c) {
      var cityOk = activeCity === 'all' || c.dataset.city === activeCity;
      var freeOk = !freeOnly || c.dataset.free === '1';
      var qOk = !q || (c.dataset.search || '').indexOf(q) !== -1;
      var on = cityOk && freeOk && qOk;
      c.hidden = !on;
      if (on) {
        days[c.dataset.day] = 1;
        visible += 1;
      }
    });
    heads.forEach(function (h) { h.hidden = !days[h.dataset.day]; });
    chips.forEach(function (b) { b.classList.toggle('active', b.dataset.city === activeCity); });
    if (freeBtn) {
      freeBtn.classList.toggle('active', freeOnly);
      freeBtn.setAttribute('aria-pressed', freeOnly ? 'true' : 'false');
    }
    if (emptyEl) emptyEl.hidden = visible > 0;
    if (countEl) {
      var filtered = activeCity !== 'all' || freeOnly || !!q;
      countEl.textContent = filtered ? ('Showing ' + visible.toLocaleString() + ' matching listings.') : baseCountText;
    }
  }

  chips.forEach(function (b) {
    b.addEventListener('click', function () {
      activeCity = b.dataset.city;
      apply();
      history.replaceState(null, '', activeCity === 'all' ? location.pathname : '#city=' + activeCity);
    });
  });
  if (searchEl) searchEl.addEventListener('input', apply);
  if (freeBtn) {
    freeBtn.addEventListener('click', function () {
      freeOnly = !freeOnly;
      apply();
    });
  }
  if (resetBtn) {
    resetBtn.addEventListener('click', function () {
      activeCity = 'all';
      freeOnly = false;
      if (searchEl) searchEl.value = '';
      apply();
      history.replaceState(null, '', location.pathname);
    });
  }
  var m = location.hash.match(/city=(\\w+)/);
  if (m && document.querySelector('.hub-city-chip[data-city="' + m[1] + '"]')) {
    activeCity = m[1];
  }
  apply();
})();
</script>"""


def _sf_hub_nav(active_slug):
    links = [f'<a href="/{SF_PATH_PREFIX}/">All Events</a>']
    seen = set()
    for slug, label in _SF_CORE_NAV:
        seen.add(slug)
        cls = ' class="active"' if slug == active_slug else ""
        links.append(f'<a href="/{SF_PATH_PREFIX}/{slug}/"{cls}>{escape(label)}</a>')
    if active_slug and active_slug not in seen and active_slug in SF_HUBS:
        label = (
            SF_HUBS[active_slug]["title"]
            .replace(" in SF Bay Area", "")
            .replace(" Events Calendar", "")
            .replace("SF Bay Area ", "")
        )
        links.append(f'<a href="/{SF_PATH_PREFIX}/{active_slug}/" class="active">{escape(label)}</a>')
    return "\n    ".join(links)


_SF_MORE_GUIDES_CARDS = (
    ("this-weekend", "🗓️", "This Weekend", "Concerts, comedy, DJ nights & markets this weekend"),
    ("live-music", "🎸", "Live Music", "The Fillmore, Independent, Fox Theater & Bay venues"),
    ("edm", "⚡", "DJ & EDM Nights", "Techno, house & dance parties across the Bay"),
    ("comedy", "🎤", "Comedy", "Punch Line, Cobb's, San Jose Improv & showcases"),
    ("free", "🆓", "Free Events", "Free concerts, museum days, parks & community nights"),
    ("film", "🎬", "Movies & Film", "Roxie, Castro, Alamo Drafthouse, BAMPFA & showtimes"),
    ("markets", "🛍️", "Markets & Festivals", "Farmers markets, fleas, craft fairs & street fests"),
    ("tech", "💻", "Tech & AI", "AI meetups, hackathons, demo days & founder mixers"),
)


def _sf_more_guides_html(active_slug):
    cards = []
    for slug, icon, label, blurb in _SF_MORE_GUIDES_CARDS:
        cls = " active" if slug == active_slug else ""
        cards.append(
            f'<a href="/{SF_PATH_PREFIX}/{slug}/" class="hub-guide-card{cls}">'
            f'<span class="hub-guide-card-icon">{icon}</span>'
            f'<div class="hub-guide-card-info"><strong>{escape(label)}</strong>'
            f'<p>{escape(blurb)}</p></div></a>'
        )
    all_links = " · ".join(
        f'<a href="/{SF_PATH_PREFIX}/{s}/"' + (' style="font-weight:700"' if s == active_slug else "") + f'>{escape(h["badge"].title())}</a>'
        for s, h in SF_HUBS.items()
    )
    return f"""<nav class="hub-more-guides" aria-label="Explore more SF Bay Area guides">
  <h2>Explore More SF Bay Area Guides</h2>
  <div class="hub-more-guides-grid">
    {"".join(cards)}
  </div>
  <p style="margin-top:16px;font-size:12.5px;color:var(--muted);line-height:1.8;">All Bay Area guides: {all_links}</p>
</nav>"""


def render_sf_hub_page(slug, dated, site_url=None, max_events=120):
    """Render one SF Bay Area hub page as complete HTML."""
    from template import _is_event_free

    hub = SF_HUBS[slug]
    site_url = (site_url or seo.get_site_url()).rstrip("/")
    events = sf_hub_events(hub, dated)
    max_events = hub.get("limit", 300 if hub.get("time") == "weekend" else max_events)
    if hub.get("time") == "weekend":
        shown = _sf_share_across_days(events, max_events)
    else:
        shown = events[:max_events]
    total_count = len(events)

    hub_path = f"{SF_PATH_PREFIX}/{slug}/"
    meta = build_sf_meta_tags(
        title=f"{hub['title']} · {SF_SITE_NAME}",
        description=f"{hub['subtitle']} {total_count:,} upcoming listings, updated daily.",
        path=hub_path,
        site_url=site_url,
    )
    items = [s for s in (_sf_event_schema(e, site_url) for e in shown[:50]) if s]
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": hub["title"],
        "url": seo.page_url(hub_path, site_url),
        "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": it} for i, it in enumerate(items)],
    }
    crumbs = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": SF_SITE_NAME, "item": seo.page_url(f"{SF_PATH_PREFIX}/", site_url)},
            {"@type": "ListItem", "position": 2, "name": hub["title"], "item": seo.page_url(hub_path, site_url)},
        ],
    }

    style = hub.get("style")
    city_of = lambda e: cities.sf_infer_city(e.get("venue"), e.get("_source_venue") or "", event=e)
    more = (
        f"Showing {len(shown):,} of {total_count:,} upcoming listings."
        if total_count > len(shown)
        else f"{total_count:,} upcoming listings."
    )
    updated_str = datetime.now(cities.PACIFIC).strftime("%b %-d, %-I:%M %p")

    extra_head, extra_css, body_tag, filters, foot_js = "", "", "<body>", "", ""
    count_html = f'<div class="count"><span id="hub-count-text">{more}</span> Updated {updated_str} PT.</div>'

    if style == "comedy":
        hero, filters, body = comedy_hub.render_body(
            events, city_of, _is_event_free, hub["query"], hub["title"], hub["subtitle"],
            cities.SF_CITY_LABELS, city_config=cities.SF_CONFIG,
        )
        extra_head, extra_css, foot_js = comedy_hub.COMEDY_HEAD, comedy_hub.COMEDY_CSS, comedy_hub.COMEDY_JS
        extra_css += "\nbody.comedy-hub .hub-more-guides { max-width:1260px; margin-left:auto; margin-right:auto; padding-left:20px; padding-right:20px; }\n"
        body_tag = '<body class="comedy-hub">'
        count_html = ""
    elif style == "edm":
        hero, filters, body = edm_hub.render_body(
            events, city_of, _is_event_free, hub["query"], hub["title"], hub["subtitle"],
            cities.SF_CITY_LABELS, city_config=cities.SF_CONFIG,
        )
        extra_head, extra_css, foot_js = edm_hub._EDM_FONTS, edm_hub._EDM_CSS, edm_hub._EDM_FILTER_JS
        body_tag = '<body class="edm-hub">'
    elif style == "film":
        hero, filters, body = film_hub.render_body(
            events, city_of, hub["query"], hub["title"], hub["subtitle"],
            cities.SF_CITY_LABELS, city_config=cities.SF_CONFIG,
        )
        extra_head, extra_css, foot_js = film_hub.FILM_FONTS, film_hub.FILM_CSS, film_hub.FILM_JS
        body_tag = '<body class="film-hub">'
    elif style == "markets":
        hero, filters, body = markets_hub.render_body(
            events, city_of, _is_event_free, hub["query"], hub["title"], hub["subtitle"],
            cities.SF_CITY_LABELS, city_config=cities.SF_CONFIG,
        )
        extra_css, foot_js = markets_hub._MARKETS_CSS, markets_hub._HUB_MARKET_JS
        body_tag = '<body class="markets-hub">'
    elif style == "tech":
        hero, filters, body = tech_hub.render_body(
            events, city_of, _is_event_free, hub["query"], hub["title"], hub["subtitle"],
            cities.SF_CITY_LABELS, city_config=cities.SF_CONFIG,
        )
        extra_head, extra_css, foot_js = tech_hub.TECH_HEAD, tech_hub.TECH_CSS, tech_hub.TECH_JS
        extra_css += "\nbody.tech-hub .hub-more-guides { max-width:1240px; margin-left:auto; margin-right:auto; padding-left:20px; padding-right:20px; }\n"
        body_tag = '<body class="tech-hub">'
        count_html = ""
    else:
        sections = []
        cur_day = None
        cards = []
        has_free = False
        for e in shown:
            t = _sf_time(e.get("_time"))
            if not t:
                continue
            d = t.date()
            if d != cur_day:
                if cards:
                    sections.append(f'<div class="grid">{"".join(cards)}</div>')
                    cards = []
                sections.append(f'<h2 class="day" data-day="{d.isoformat()}">{t.strftime("%A, %B")} {d.day}</h2>')
                cur_day = d
            region = city_of(e)
            where = e.get("venue") or e.get("_source_venue") or ""
            if region not in ("other", "citywide"):
                reg_label = cities.SF_CITY_LABELS.get(region, "")
                if reg_label and reg_label.lower() not in where.lower():
                    where = f"{where} · {reg_label}" if where else reg_label
            is_free = _is_event_free(e)
            if is_free:
                has_free = True
                badge = '<span class="badge free">Free</span>'
            elif e.get("price"):
                badge = f'<span class="badge price">{escape(str(e["price"]))[:24]}</span>'
            else:
                badge = ""
            when = "All day" if (e.get("_time_unknown") or (t.hour == 0 and t.minute == 0)) else t.strftime("%-I:%M %p")
            ev_name = e.get("name") or "Event"
            search_blob = f"{ev_name} {where}".lower()
            also_html = f'<div class="also">{escape(e["_also"])}</div>' if e.get("_also") else ""
            cards.append(
                f'<article class="card" data-city="{region}" data-day="{d.isoformat()}" '
                f'data-free="{"1" if is_free else "0"}" data-search="{escape(search_blob)}"><div class="meta">'
                f'<time datetime="{t.isoformat()}">{when}</time>'
                f'<span>{badge}</span></div><h3><a href="{escape(e.get("url") or f"/{SF_PATH_PREFIX}/")}" target="_blank" rel="noopener">'
                f'{escape(ev_name)}</a></h3><div class="venue">{escape(where)}</div>{also_html}</article>'
            )
        if cards:
            sections.append(f'<div class="grid">{"".join(cards)}</div>')

        empty_filter_box = (
            '<div id="hub-filter-empty" class="hub-filter-empty" hidden>'
            'No events match your current filters.'
            '<div><button type="button" id="hub-filter-reset">Reset filters</button></div>'
            '</div>'
        )
        body = (
            "\n".join(sections) + "\n" + empty_filter_box
            if sections
            else "<p>No upcoming listings match right now — the full SF Bay Area calendar has everything.</p>"
        )

        hero = f"""<div class="hero">
    <h1>{escape(hub['title'])}</h1>
    <p>{escape(hub['subtitle'])}</p>
    <a class="cta" href="/{SF_PATH_PREFIX}/{hub['query']}">Open the interactive SF calendar &amp; map →</a>
  </div>"""

        filter_parts = []
        if sections:
            free_btn = (
                '<button type="button" class="hub-free-chip" id="hub-free-toggle" aria-pressed="false">Free only</button>'
                if (has_free and not hub.get("free"))
                else ""
            )
            filter_parts.append(
                '<div class="hub-filter-bar" role="search" aria-label="Filter events">'
                '<input type="search" id="hub-search" class="hub-search-input" placeholder="Search events or venues..." aria-label="Search events or venues">'
                f'{free_btn}'
                '</div>'
            )
        present = set(re.findall(r'data-city="(\w+)"', "".join(sections)))
        if not hub.get("region") and len(present) > 1:
            chips = "".join(
                f'<button type="button" class="hub-city-chip" data-city="{k}">{lbl}</button>'
                for k, lbl in (("all", "All"),) + _SF_REGIONS
                if k == "all" or k in present
            )
            filter_parts.append(f'<div class="hub-city-chips" role="group" aria-label="Filter by Bay Area region">{chips}</div>')
        filters = "\n  ".join(filter_parts)
        extra_css = _SF_STANDARD_FILTER_CSS
        foot_js = _SF_HUB_FILTER_JS if sections else ""

    more_guides_html = _sf_more_guides_html(slug)
    theme_style_css = hub_theme.STYLE_CSS.get(style, "") if style else ""

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
{extra_head}
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>
<script type="application/ld+json">{json.dumps(crumbs, ensure_ascii=False)}</script>
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{extra_css}{theme_style_css}</style>
</head>
{body_tag}
<header>
  <a href="/{SF_PATH_PREFIX}/" class="logo"><span>SF</span> Bay Area Fun Events</a>
  <nav class="hub-nav">
    {_sf_hub_nav(slug)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
  {hero}
  {filters}
  {count_html}
  {body}
  {more_guides_html}
</main>
<footer><a href="/{SF_PATH_PREFIX}/">{SF_SITE_NAME}</a> · independent, ad-free calendar of San Francisco Bay Area events</footer>
{foot_js}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def write_sf_hub_pages(sf_dir, dated, dated_all, total_events, n_sources, site_url=None):
    """Write <sf_dir>/<slug>/index.html for every hub in SF_HUBS."""
    site_url = (site_url or seo.get_site_url()).rstrip("/")
    written = []
    for slug, hub in SF_HUBS.items():
        source_dated = (dated_all if dated_all is not None else dated) if hub.get("use_dated_all") else dated
        hub_dir = os.path.join(sf_dir, slug)
        os.makedirs(hub_dir, exist_ok=True)
        path = os.path.join(hub_dir, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_sf_hub_page(slug, source_dated, site_url=site_url))
        written.append(path)
    return written


def build_sf_featured_guides_html():
    """Sidebar Featured Guides block for /sanfrancisco/ linking to SF hub subpages."""
    return """<h3>Featured Guides</h3>
          <div class="useful-cat" style="margin-bottom:12px"><div class="useful-cat-head" style="color:#5d9bff"><span class="chip-icon">🗓️ </span>Right Now</div><ul><li><a href="/sanfrancisco/today/">Events today &amp; tonight</a></li><li><a href="/sanfrancisco/this-weekend/">This weekend in the Bay Area</a></li><li><a href="/sanfrancisco/free/">Free events &amp; things to do</a></li></ul></div>
          <div class="useful-cat" style="margin-bottom:12px"><div class="useful-cat-head" style="color:#00d4ff"><span class="chip-icon">⚡ </span>Music &amp; Nightlife</div><ul><li><a href="/sanfrancisco/live-music/">Live music &amp; concerts</a></li><li><a href="/sanfrancisco/edm/">EDM, techno &amp; DJ nights</a></li><li><a href="/sanfrancisco/jazz/">Live jazz &amp; blues</a></li><li><a href="/sanfrancisco/dance/">Social dance (salsa, swing, tango)</a></li></ul></div>
          <div class="useful-cat" style="margin-bottom:12px"><div class="useful-cat-head" style="color:#f59e0b"><span class="chip-icon">🎭 </span>Arts, Comedy &amp; Culture</div><ul><li><a href="/sanfrancisco/comedy/">Stand-up comedy &amp; improv</a></li><li><a href="/sanfrancisco/film/">Movie showtimes &amp; film screenings</a></li><li><a href="/sanfrancisco/theater/">Theater &amp; performing arts</a></li><li><a href="/sanfrancisco/art/">Art exhibitions &amp; museums</a></li><li><a href="/sanfrancisco/books/">Book talks &amp; poetry</a></li></ul></div>
          <div class="useful-cat" style="margin-bottom:12px"><div class="useful-cat-head" style="color:#4ade80"><span class="chip-icon">🛍️ </span>Community &amp; More</div><ul><li><a href="/sanfrancisco/markets/">Markets, fleas &amp; festivals</a></li><li><a href="/sanfrancisco/tech/">Tech, AI &amp; startup events</a></li><li><a href="/sanfrancisco/lgbtq/">LGBTQ+, queer &amp; drag</a></li><li><a href="/sanfrancisco/trivia-board-games/">Trivia &amp; board games</a></li><li><a href="/sanfrancisco/karaoke/">Karaoke &amp; open mics</a></li><li><a href="/sanfrancisco/outdoors/">Hikes, run clubs &amp; outdoors</a></li></ul></div>
          <div class="useful-cat" style="margin-bottom:12px"><div class="useful-cat-head" style="color:#a97af0"><span class="chip-icon">🌉 </span>By Region</div><ul><li><a href="/sanfrancisco/sf-city/">San Francisco</a></li><li><a href="/sanfrancisco/east-bay/">East Bay (Oakland &amp; Berkeley)</a></li><li><a href="/sanfrancisco/peninsula/">Peninsula</a></li><li><a href="/sanfrancisco/south-bay/">South Bay (San Jose)</a></li><li><a href="/sanfrancisco/north-bay/">North Bay (Marin &amp; Wine Country)</a></li></ul></div>"""


def build_sf_hub_directory_html():
    """Crawlable footer directory on /sanfrancisco/ linking to every SF hub page."""
    links = " · ".join(f'<a href="/{SF_PATH_PREFIX}/{slug}/">{escape(h["title"])}</a>' for slug, h in SF_HUBS.items())
    return f"""<nav class="seo-directory" aria-label="SF Bay Area event guides">
  <h2>SF Bay Area event guides</h2>
  <p>{links}</p>
</nav>"""
