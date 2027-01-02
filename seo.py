"""NYC Events — search, social, and answer-engine metadata.

Everything URL-shaped flows from get_site_url(), so moving to a custom domain is one step:
put the bare domain (e.g. "nycevents.example") in a CNAME file at the repo root. GitHub
Pages serves the domain from that file, and canonical tags, OpenGraph images, JSON-LD,
sitemap.xml, robots.txt, llms.txt, feeds, and IndexNow pings all switch over with it.

Outputs written by write_seo_files() during `python server.py export html`:
  <hub>/index.html   landing pages for high-intent searches (HUBS)
  sitemap*.xml       every page, with the date it last changed (sitemaps.py)
  robots.txt         allow-all incl. AI crawlers, pointing at the sitemap
  llms.txt           summary for AI answer engines (llmstxt.org)
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote, urlsplit, urlunsplit

import camps
import camps_hub
import comedy_hub
import dance_hub
import genre_hubs
import guide_hubs
import guide_look
import film_hub
import follow_pages
import holiday_hub
import hub_theme
import kids_hub
import markets_hub
import alerts_signup
import newsletter
import policy_pages
import sitemaps
from newsletter import newsletter_signup_html
from scrapers import EASTERN, category_bucket

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE_NAME = "NYC Fun Events"
GITHUB_PAGES_URL = "https://behlv10.github.io/nyc_events"
DEFAULT_TITLE = "NYC Fun Events · Concerts, DJ Nights, Comedy, Theater, Run Clubs & Free Things to Do in New York"
_OG_IMAGE_VERSION = datetime.now(EASTERN).strftime("%Y%m%d%H")
DEFAULT_DESCRIPTION = (
    "Live calendar of {count} concerts, DJ nights, comedy, theater, run clubs, hikes, meetups, and free "
    "events across Manhattan, Brooklyn, Queens, the Bronx, and Staten Island. Updated twice a day."
)


def get_site_url():
    """Canonical base URL with no trailing slash: CNAME file > SITE_URL env > GitHub Pages."""
    try:
        with open(os.path.join(ROOT, "CNAME"), encoding="utf-8") as f:
            domain = f.read().strip()
        if domain:
            domain = re.sub(r"^https?://", "", domain).strip("/")
            return f"https://{domain}"
    except OSError:
        pass
    return (os.environ.get("SITE_URL") or GITHUB_PAGES_URL).rstrip("/")


def page_url(path="", site_url=None):
    base = (site_url or get_site_url()).rstrip("/")
    path = path.lstrip("/")
    return f"{base}/{path}" if path else f"{base}/"


def _rounded_count(n):
    """'10,000+' style counts so descriptions and OG cards don't churn every refresh."""
    if n >= 1000:
        return f"{(n // 1000) * 1000:,}+"
    if n >= 100:
        return f"{(n // 100) * 100:,}+"
    return str(n)


def default_description(total_events):
    return DEFAULT_DESCRIPTION.format(count=_rounded_count(total_events) if total_events else "thousands of")


def build_seo_meta_tags(title=None, description=None, path="", image_path="og-image.jpg", site_url=None,
                        noindex=False, feed_path="feed.xml", feed_title=None):
    """<title>, description, canonical, OpenGraph and Twitter card tags. noindex keeps a page out of
    search (see is_thin) while still letting crawlers follow its links."""
    site_url = site_url or get_site_url()
    canonical = page_url(path, site_url)
    img = f"{page_url(image_path, site_url)}?v={_OG_IMAGE_VERSION}"
    t = escape(title or DEFAULT_TITLE)
    d = escape(description or default_description(0))
    robots = "noindex, follow" if noindex else "index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1"
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{escape(canonical)}">
<link rel="alternate" type="application/rss+xml" title="{escape(feed_title or f'{SITE_NAME}: upcoming events')}" href="{escape(page_url(feed_path, site_url))}">
<meta property="og:locale" content="en_US">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(img)}">
<meta property="og:image:secure_url" content="{escape(img)}">
<meta property="og:image:type" content="image/jpeg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{SITE_NAME}: live New York City event calendar">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{escape(img)}">
<link rel="icon" href="{escape(page_url('favicon.ico', site_url))}" sizes="48x48">
<link rel="icon" href="{escape(page_url('favicon.svg', site_url))}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{escape(page_url('apple-touch-icon.png', site_url))}">
<link rel="manifest" href="{escape(page_url('site.webmanifest', site_url))}">"""


# --- schema.org ---

# "$25", "$1,250" or "EUR 71.26" (scrapers._format_price_range), but not "$20 minimum" or "$5 off"
_AMOUNT_RE = re.compile(
    r"(?:\$|\b(?P<cur>EUR|GBP|CAD)\b)\s?(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?![\d,]*\d)"
    r"(?!\s*(?:(?:food|drink|bar|item|table|spend)\s+)?min(?:imum|\.|\b)|\s*(?:off|discount)\b)")
_NEXT_AMOUNT_RE = re.compile(r"\s*(?:-|–|—|/|,|to|or)\s*(?=\$)")
# What people are asked for, not what a ticket costs
_DONATION_RE = re.compile(r"donat|suggested|pay[- ]what|sliding scale", re.I)
# A free tier next to a paid one ("Free / $10"), or a cover that only starts later ("$15 after 10 pm"): the amount
# isn't the cheapest way in, and we can't say who gets in for nothing
_PART_FREE_RE = re.compile(r"^\s*(?:free|no cover)\s*(?:-|–|—|/|or|to)\s*\$|^\s*\$[\d.,]+\s+after\b", re.I)


def price_and_currency(price):
    """The cheapest ticket in a listing's price text as ("25", "USD"), or None when it names no ticket price.
    Of several amounts the first counts ("$15 admission; $10 skate rental"), or the one right after it if lower."""
    text = str(price or "")
    m = None if _DONATION_RE.search(text) or _PART_FREE_RE.search(text) else _AMOUNT_RE.search(text)
    if not m:
        return None
    low = m.group("n").replace(",", "")
    sep = _NEXT_AMOUNT_RE.match(text, m.end())
    second = _AMOUNT_RE.match(text, sep.end()) if sep and not m.group("cur") else None
    if second:
        low = min(low, second.group("n").replace(",", ""), key=float)
    return low, m.group("cur") or "USD"


_BAD_PCT_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")


def schema_url(url, fallback=None):
    """RFC 3986 ASCII http(s) URL for JSON-LD (`Event.url`, `Offer.url`, etc.), or `fallback`.
    Percent-encodes non-ASCII, space and unsafe characters without double-encoding valid %XX escapes,
    and punycode-encodes internationalized hostnames."""
    if not isinstance(url, str):
        return fallback
    raw = url.strip()
    if not raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        return fallback
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return fallback
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return fallback
    try:
        host = parts.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        return fallback
    if not _HOST_RE.match(host):
        return fallback
    netloc = f"{host}:{port}" if port else host
    path = quote(_BAD_PCT_RE.sub("%25", parts.path), safe="/:@!$&'()*+,;=-._~%")
    query = quote(_BAD_PCT_RE.sub("%25", parts.query), safe="=/?:@!$&'()*+,;=-._~%")
    fragment = quote(_BAD_PCT_RE.sub("%25", parts.fragment), safe="/?:@!$&'()*+,;=-._~%")
    return urlunsplit((scheme, netloc, path, query, fragment))


def event_offer(e, url):
    """schema.org Offer. price and priceCurrency always go together: "0" for a free event, the cheapest ticket
    when the listing gives a price, and neither when it doesn't."""
    from template import _is_event_free, listing_sold_out

    availability = "SoldOut" if listing_sold_out(e) else "InStock"
    offer = {"@type": "Offer", "availability": f"https://schema.org/{availability}"}
    clean = schema_url(url)
    if clean:
        offer["url"] = clean
    known = ("0", "USD") if _is_event_free(e) else price_and_currency(e.get("price"))
    if known:
        offer["price"], offer["priceCurrency"] = known
    return offer


def event_schema(e, site_url=None):
    """schema.org Event for one deduplicated event (needs _time from group_by_date)."""
    from template import CITY_LABELS, _event_city
    from venues_geo import resolve_event_geo

    t = e.get("_time")
    name = (e.get("name") or "").strip()
    if not t or not name:
        return None
    site_url = site_url or get_site_url()
    venue = e.get("venue") or e.get("_source_venue") or "New York City"
    geo = resolve_event_geo(e)
    city = _event_city(venue, e.get("_source_venue"), geo=geo, event=e)
    locality = CITY_LABELS.get(city, "New York") if city not in ("other", "citywide") else "New York"
    address = {"@type": "PostalAddress", "addressLocality": locality, "addressRegion": "NY", "addressCountry": "US"}
    street = (geo or {}).get("address") or e.get("address")
    if street:
        address["streetAddress"] = street
    place = {"@type": "Place", "name": venue, "address": address}
    if geo:
        place["geo"] = {"@type": "GeoCoordinates", "latitude": geo["lat"], "longitude": geo["lng"]}
    url = schema_url(e.get("url") or e.get("link"), page_url("", site_url))
    item = {
        "@type": "Event",
        "name": name,
        "startDate": t.date().isoformat() if e.get("_time_unknown") else t.replace(microsecond=0).isoformat(),
        "eventStatus": "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": place,
        "image": [page_url("og-image.jpg", site_url)],
        "url": url,
        "description": (e.get("description") or f"{name} at {venue}, {locality}.")[:300],
        "organizer": {"@type": "Organization", "name": e.get("_presenter") or venue, "url": url},
    }
    offer = event_offer(e, url)
    if "price" in offer:
        item["offers"] = offer
    return item


def _upcoming(dated, days=None, start=None, include_tba=False, live=False, now=None):
    """Events from `start` on (two hours ago by default), in start order. With live=True, everything that isn't
    over yet instead, however long ago it started (template.over_at): what venue, neighborhood and event pages list."""
    from template import over_at

    now = now or datetime.now(EASTERN)
    start = start or now - timedelta(hours=2)
    end = now + timedelta(days=days) if days else None
    out, tba = [], []
    rows = dated if (dated and isinstance(dated[0], dict)) else [e for _day, evs in (dated or []) for e in evs]
    for e in rows:
        e = film_hub.with_times_left(e, start)
        t = e.get("_time")
        on = t and (over_at(e) > now if live and not e.get("film_only") else t >= start)
        if on and (end is None or t <= end):
            out.append(e)
        elif include_tba and t is None:
            tba.append(e)
    out.sort(key=lambda e: e["_time"])
    return out + tba


def build_json_ld(dated, total_events, site_url=None, limit=60):
    """WebSite (+ sitelinks search box) and an ItemList of the next notable events."""
    site_url = site_url or get_site_url()
    website = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_NAME,
        "url": page_url("", site_url),
        "description": default_description(total_events),
        "inLanguage": "en-US",
        "potentialAction": {
            "@type": "SearchAction",
            "target": page_url("", site_url) + "#q={search_term_string}",
            "query-input": "required name=search_term_string",
        },
    }
    items = []
    for e in _upcoming(dated, days=7):
        sch = event_schema(e, site_url)
        if sch:
            items.append(sch)
        if len(items) >= limit:
            break
    item_list = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "Upcoming events in New York City",
        "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": it} for i, it in enumerate(items)],
    }
    blocks = [website, item_list]
    return "\n".join(
        f'<script type="application/ld+json">{json.dumps(b, ensure_ascii=False)}</script>' for b in blocks
    )


# --- Landing pages ("hubs") for high-intent searches ---

# Hubs that show travel_notes' "Before you go" box (rain on these days; subway work on weekend hubs).
TRAVEL_NOTE_HUBS = {"this-weekend", "free-this-weekend", "outdoors", "markets-festivals"}

def _weekend_dates(today):
    wd = today.weekday()
    fri = today + timedelta(days=(4 - wd) % 7) if wd <= 4 else today - timedelta(days=wd - 4)
    return {fri, fri + timedelta(days=1), fri + timedelta(days=2)}


def _weekday_dates(today):
    wd = today.weekday()
    mon = today - timedelta(days=wd) if wd <= 3 else today + timedelta(days=7 - wd)
    return {mon + timedelta(days=i) for i in range(4)}


HUBS = {
    # High-intent time + intent pages
    "this-weekend": {
        "title": "Things to Do in NYC This Weekend", "time": "weekend",
        "subtitle": "Concerts, comedy, DJ nights, markets, run clubs, and free events across all five boroughs this weekend.",
        "badge": "THIS WEEKEND", "query": "#t=weekend",
    },
    "free-this-weekend": {
        "title": "Free Events in NYC This Weekend", "time": "weekend", "free": True,
        "subtitle": "Free concerts, park programs, gallery openings, guestlists, and community events this weekend.",
        "badge": "FREE THIS WEEKEND", "query": "#t=weekend&free=1",
    },
    "today": {
        "title": "NYC Events Today & Tonight", "time": "today",
        "subtitle": "What's happening in New York City today and tonight: shows, parties, comedy, and free things to do.",
        "badge": "TODAY IN NYC", "query": "",
    },
    "brooklyn-events-tonight": {
        "title": "Brooklyn Events Tonight", "time": "today", "city": "brooklyn",
        "subtitle": "Tonight in Brooklyn: live music, DJ sets, comedy, and parties from Williamsburg to Bushwick to Park Slope.",
        "badge": "BROOKLYN TONIGHT", "query": "#city=brooklyn",
    },
    "free": {
        "title": "Free Events & Things to Do in NYC", "free": True,
        "subtitle": "Free concerts, NYC Parks programs, museum nights, library talks, open mics, and club guestlists.",
        "badge": "FREE EVENTS", "query": "#free=1",
    },
    "kids-family": {
        "title": "Kids & Family Events in NYC", "bucket": "Kids & Family", "style": "kids", "limit": kids_hub.CARD_LIMIT,
        "subtitle": "Storytimes, puppet shows, museum days, nature walks, music classes and free family programs. Filter by age and activity.",
        "badge": "KIDS & FAMILY", "query": "#cat=Kids+%26+Family",
    },
    "summer-camps": {
        "title": "Summer Camps in NYC", "style": "camps", "limit": 200,
        "subtitle": "NYC day and sleepaway camps across Manhattan, Brooklyn, Queens, the Bronx, Staten Island, and the Hudson Valley, with ages, prices, financial aid, and 2027 sign-up dates.",
        "badge": "SUMMER CAMPS", "query": "#cat=Kids+%26+Family",
    },
    "markets-festivals": {
        "title": "Markets, Fairs & Festivals in NYC", "bucket": "Markets & Festivals", "style": "markets", "limit": markets_hub.CARD_LIMIT,
        "subtitle": "Flea markets, night markets, greenmarkets, holiday markets and bazaars, craft and vintage fairs, food fests and street fairs.",
        "badge": "MARKETS & FESTIVALS", "query": "#cat=Markets+%26+Festivals",
    },
    # Christmas, Hanukkah, Kwanzaa and New Year's: the markets layout with holiday kinds (holiday_hub.py).
    # Holiday markets are also a kind on markets-festivals; /christmas-markets-nyc/ redirects there.
    "holiday": {
        "title": "NYC Holiday Events: Christmas Markets, Lights, Shows & New Year's Eve", "style": "holiday", "holiday": True,
        "limit": holiday_hub.CARD_LIMIT,
        "subtitle": "Holiday markets and winter villages, tree lightings and Dyker Heights lights, the Nutcracker, Christmas Spectacular and holiday concerts, Santa visits, menorah lightings, Kwanzaa and solstice celebrations, pop-up holiday bars and New Year's Eve parties across the five boroughs.",
        "badge": "HOLIDAY SEASON", "query": "#q=holiday",
    },
    # Editor's picks and top listings on the shared hub layout (comedy_hub "highlights"), as on Boston's
    # /highlights/. The old /event-highlights/ day list redirects here.
    "highlights": {
        "title": "NYC Event Highlights: The Best Things to Do", "style": "highlights", "limit": 1000,
        "subtitle": "Hand-picked concerts, theater, comedy, film, markets, and standout events across Manhattan, Brooklyn, Queens, the Bronx and Staten Island.",
        "badge": "EVENT HIGHLIGHTS", "query": "#picks=1&t=all",
    },
    # Activity guides
    "music": {
        "title": "Live Music & Concerts in NYC", "bucket": "Music & nightlife", "cats": {"music"}, "style": "music",
        "limit": 3000,  # ~10 days of concerts; the page ships the first 35 and loads the rest after
        "subtitle": "Concerts at Brooklyn Steel, Webster Hall, Terminal 5, jazz clubs, and indie rooms across the city.",
        "badge": "LIVE MUSIC", "query": "#cat=Music+%26+nightlife",
    },
    dance_hub.SLUG: {   # was /edm/: every dance party, not only electronic (dance_hub.py)
        "title": "NYC Dance Parties, Club Nights & DJ Sets", "style": dance_hub.SLUG, "limit": dance_hub.CARD_LIMIT,
        "subtitle": "House, techno, disco, reggaeton, soca, K-pop, emo nights and day parties on one list and one map, with times, prices and phone rules.",
        "badge": "DANCE PARTIES", "query": "#cat=Music+%26+nightlife",
    },
    "edm": {
        "title": "NYC EDM, House & Techno Parties", "style": dance_hub.SLUG, "scene": "edm", "limit": dance_hub.CARD_LIMIT,
        "subtitle": "Raves, club nights and DJ sets in New York City: house, techno, trance, drum & bass and more, with times, prices and a map.",
        "badge": "EDM", "query": "#cat=Music+%26+nightlife",
    },
    "bollywood": {
        "title": "Bollywood & Desi Parties in NYC", "style": dance_hub.SLUG, "scene": "bollywood", "limit": dance_hub.CARD_LIMIT,
        "subtitle": "Bollywood nights, bhangra and desi parties in New York City, with times, prices and a map.",
        "badge": "BOLLYWOOD", "query": "#cat=Music+%26+nightlife&q=bollywood",
    },
    "afrobeats": {
        "title": "Afrobeats & Amapiano Parties in NYC", "style": dance_hub.SLUG, "scene": "afrobeats", "limit": dance_hub.CARD_LIMIT,
        "subtitle": "Afrobeats, amapiano and afro-fusion nights and day parties in New York City, with times, prices and a map.",
        "badge": "AFROBEATS", "query": "#cat=Music+%26+nightlife&q=afrobeats",
    },
    "comedy": {
        "title": "Stand-Up Comedy Shows in NYC", "cats": {"comedy"}, "style": "comedy",
        "limit": comedy_hub.CARD_LIMIT,
        "subtitle": "Stand-up, improv, and open mics at the Comedy Cellar, The Stand, Caveat, The Bell House, and more.",
        "badge": "COMEDY", "query": "#cat=Stage&q=comedy",
    },
    "tech": {
        "title": "NYC Tech, AI & Startup Events", "cats": {"tech"},
        "subtitle": "AI meetups, startup founder mixers, hackathons, demos, and tech conferences across New York City.",
        "badge": "TECH & AI", "query": "#cat=Tech+%26+Startups",
    },
    "theater": {
        "title": "Broadway, Off-Broadway & Theater in NYC", "cats": {"theater"}, "style": "theater",
        "limit": 2000,
        "subtitle": "Broadway and off-Broadway performances, cabaret, drag, and dance across New York City.",
        "badge": "THEATER", "query": "#cat=Stage",
    },
    "run-clubs": {
        "title": "Run Clubs & Group Runs in NYC",
        "keywords": ("run club", "running club", "group run", "social run", "5k", "10k", "half marathon", "runners", "track club"),
        "subtitle": "Free social run clubs, track nights, and races in Central Park, Prospect Park, and along the waterfront.",
        "badge": "RUN CLUBS", "query": "#q=run",
    },
    "outdoors": {
        "title": "Hikes, Nature Walks & Outdoor Events in NYC", "cats": {"outdoors"},
        "keywords": ("hike", "hiking", "nature walk", "birding", "kayak", "urban park ranger", "trail"),
        "subtitle": "Urban Park Ranger hikes, birding walks, kayaking, and outdoor adventures across the five boroughs.",
        "badge": "OUTDOORS", "query": "#cat=Outdoors+%26+active",
    },
    "board-games": {
        "title": "Board Game Nights & Bar Trivia in NYC", "cats": {"gaming"},
        "keywords": ("trivia", "board game", "game night", "tabletop", "chess", "d&d"),
        "subtitle": "Weekly bar trivia, board game cafés, tabletop meetups, and arcade nights.",
        "badge": "GAMES & TRIVIA", "query": "#q=trivia",
    },
    # Borough directories
    "manhattan": {"title": "Manhattan Events Calendar", "city": "manhattan",
                  "subtitle": "Shows, parties, and things to do from the Village to Harlem.", "badge": "MANHATTAN", "query": "#city=manhattan"},
    "brooklyn": {"title": "Brooklyn Events Calendar", "city": "brooklyn",
                 "subtitle": "Williamsburg, Bushwick, Greenpoint, Park Slope, DUMBO, and beyond.", "badge": "BROOKLYN", "query": "#city=brooklyn"},
    "queens": {"title": "Queens Events Calendar", "city": "queens",
               "subtitle": "Astoria, Long Island City, Ridgewood, Jackson Heights, Flushing, and the Rockaways.", "badge": "QUEENS", "query": "#city=queens"},
    "bronx": {"title": "Bronx Events Calendar", "city": "bronx",
              "subtitle": "Concerts, parks, and culture across the Bronx.", "badge": "THE BRONX", "query": "#city=bronx"},
    "staten-island": {"title": "Staten Island Events Calendar", "city": "staten_island",
                      "subtitle": "Greenbelt hikes, Snug Harbor, and local events on Staten Island.", "badge": "STATEN ISLAND", "query": "#city=staten_island"},
    # Niche subpages (strict title/category/genre matching — no venue-name false positives)
    "goth": {
        "title": "Goth, Industrial & Darkwave Nights in NYC", "niche": "goth",
        "subtitle": "Goth, darkwave, post-punk, EBM, coldwave, and industrial club nights across Brooklyn and Manhattan.",
        "badge": "GOTH & DARKWAVE", "query": "#cat=Music+%26+nightlife&q=goth",
    },
    "lgbtq": {
        "title": "LGBTQ+, Queer & Drag Events in NYC", "niche": "lgbtq",
        "subtitle": "Queer parties, drag shows, sapphic nights, cabaret, and community events across all five boroughs.",
        "badge": "LGBTQ+ & QUEER", "query": "#lgbtq=1",
    },
    "jazz": {
        "title": "Live Jazz & Blues in NYC", "niche": "jazz",
        "subtitle": "Live jazz and blues sets at Village Vanguard, Blue Note, Smalls, Mezzrow, Birdland, Smoke, Ornithology, and more.",
        "badge": "JAZZ & BLUES", "query": "#cat=Music+%26+nightlife&q=jazz",
    },
    "rock": {
        "title": "Rock & Indie Shows in NYC", "niche": "rock", "limit": 1000,
        "subtitle": "Indie, punk, metal, jam bands, and tributes, from Pianos, Gold Sounds, and Union Pool to Brooklyn Steel, Irving Plaza, and Madison Square Garden.",
        "badge": "ROCK & INDIE", "query": "#cat=Music+%26+nightlife&q=rock",
    },
    "folk": {
        "title": "Folk, Country & Irish Music in NYC", "niche": "folk", "limit": 1000,
        "subtitle": "Bluegrass jams, honky-tonk, songwriters, and Irish sessions, at the Jalopy Theatre, Skinny Dennis, Sunny's Bar, and pubs across the city.",
        "badge": "FOLK & COUNTRY", "query": "#cat=Music+%26+nightlife&q=folk",
    },
    "film": {
        "title": "NYC Movie Showtimes & Film Screenings", "niche": "film", "style": "film",
        "limit": film_hub.CARD_LIMIT,
        "subtitle": "Every showtime we can find across the five boroughs: new releases, indie and foreign films, "
                    "35mm/70mm revivals, Q&As and festivals at Film Forum, IFC Center, Metrograph, Quad, Anthology, "
                    "Nitehawk, Alamo Drafthouse, Museum of the Moving Image and neighborhood cinemas.",
        "badge": "MOVIES & FILM", "query": "#cat=Arts+%26+culture&q=film",
    },
    "dance": {
        "title": "Social Dance in NYC: Salsa, Bachata, Swing & Tango", "niche": "dance",
        "subtitle": "Salsa, bachata, swing, lindy hop, tango, contra, and social dance nights across New York City.",
        "badge": "SOCIAL DANCE", "query": "#cat=Music+%26+nightlife&q=dance",
    },
    "books": {
        "title": "Book Talks, Author Readings & Poetry in NYC", "niche": "book",
        "subtitle": "Author talks, book launches, and poetry readings at The Strand, McNally Jackson, Greenlight, Books Are Magic, and NYPL.",
        "badge": "BOOKS & LITERARY", "query": "#cat=Arts+%26+culture",
    },
    "classical": {
        "title": "Classical Music, Symphony & Opera in NYC", "niche": "classical",
        "subtitle": "Orchestras, chamber music, recitals, and opera at Carnegie Hall, Lincoln Center, Juilliard, and historic NYC churches.",
        "badge": "CLASSICAL & OPERA", "query": "#cat=Music+%26+nightlife",
    },
    "metal": {
        "title": "Metal, Punk, Hardcore & Shoegaze Shows in NYC", "niche": "metal",
        "subtitle": "Heavy metal, punk, hardcore, doom, and shoegaze shows at Saint Vitus, TV Eye, Brooklyn Monarch, The Meadows, and Le Poisson Rouge.",
        "badge": "METAL & PUNK", "query": "#cat=Music+%26+nightlife",
    },
    "crafts": {
        "title": "Crafts, Pottery, Knitting & Maker Workshops in NYC", "niche": "crafts",
        "subtitle": "Pottery, knitting, embroidery, printmaking, paint & sip, and hands-on craft workshops across the five boroughs.",
        "badge": "CRAFTS & WORKSHOPS", "query": "#cat=Arts+%26+culture",
    },
    "karaoke": {
        "title": "Karaoke, Open Mics & Spoken Word in NYC", "niche": "karaoke",
        "subtitle": "Live band karaoke, music and comedy open mics, poetry slams, and sing-alongs across NYC.",
        "badge": "KARAOKE & OPEN MICS", "query": "#q=karaoke",
    },
    "fitness": {
        "title": "Run Clubs, Yoga, Hikes & Group Fitness in NYC", "niche": "fitness",
        "subtitle": "Free run clubs, outdoor yoga, park hikes, group bike rides, kayaking, and fitness meetups across NYC.",
        "badge": "FITNESS & OUTDOORS", "query": "#cat=Outdoors+%26+active",
    },
    "latin": {
        "title": "Latin Nightlife, Reggaeton, Salsa & Bachata in NYC", "niche": "latin",
        "subtitle": "Reggaeton, perreo, salsa, bachata, cumbia, and Latin jazz nights across Manhattan, Brooklyn, Queens, and the Bronx.",
        "badge": "LATIN NIGHTLIFE", "query": "#cat=Music+%26+nightlife&q=latin",
    },
    "art": {
        "title": "Art Exhibitions, Gallery Openings & Museum Events in NYC", "niche": "art",
        "collapse_series": True, "window_days": 45, "limit": 200,
        "subtitle": "Exhibition openings, gallery talks, museum late nights and free days, open studios and figure drawing at MoMA, the Met, the Whitney, the Guggenheim, the Brooklyn Museum and galleries across the five boroughs.",
        "badge": "ART & MUSEUMS", "query": "#cat=Arts+%26+culture",
        "also": ("exhibitions/", "Every exhibition on view now"),
    },
    "food-drink": {
        "title": "Food & Drink Events in NYC: Tastings, Wine Classes & Chef Dinners", "niche": "food",
        "collapse_series": True, "window_days": 45, "limit": 200,
        "subtitle": "Wine and beer tastings, cooking classes, supper clubs and chef dinners, distillery and brewery tours, food tours and festivals across New York City.",
        "badge": "FOOD & DRINK", "query": "#q=tasting",
    },
    "trivia": {
        "title": "Trivia Nights in NYC", "niche": "trivia", "window_days": 14, "limit": 300,
        "subtitle": "Bar trivia every night of the week: Geeks Who Drink, themed movie and TV trivia, music bingo and Name That Tune at bars and breweries across the five boroughs.",
        "badge": "TRIVIA NIGHTS", "query": "#q=trivia",
    },
    "talks": {
        "title": "Lectures, Talks & Panels in NYC", "niche": "talks",
        "collapse_series": True, "window_days": 45, "limit": 200,
        "subtitle": "Public lectures, gallery talks, panels, speaker series and conversations at NYPL, the 92nd Street Y, museums, universities and bars. Author events at bookstores are on the books page.",
        "badge": "TALKS & LECTURES", "query": "#q=lecture",
    },
}


# The guides that were plain lists use the shared layout, each with its own profile (guide_hubs.py)
for _slug in guide_hubs.SPECS:
    HUBS[_slug]["style"] = _slug
    # A borough lists its next seven days; the calendar has the rest. The others stop at their first 1,500.
    if HUBS[_slug].get("city") and not HUBS[_slug].get("time"):
        HUBS[_slug]["window_days"] = 6
    HUBS[_slug]["limit"] = {"free": 1000}.get(_slug, 2500 if HUBS[_slug].get("time") or HUBS[_slug].get("city") else 1000)
comedy_hub.PROFILES.update(guide_hubs.profiles_for(HUBS))


# --- Strict niche matching (title, category, genre, and dedicated venues only) ---

_GOTH_RE = re.compile(
    r"\b(?:goth|gothic|goth-folk|darkwave|coldwave|ebm|post[- ]?punk|deathrock|dark rave|witch house|"
    r"minimal synth|horrorpunk|batcave|goth/industrial|industrial (?:night|dance|music|club))\b",
    re.IGNORECASE,
)
_GOTH_NIGHTS_RE = re.compile(
    r"(?i)^(?:synthicide|svengali|defcon\b|black planet|red party|stimulate\b|vampire\s*freaks|"
    r"karaoke noir|dark meet|nokturnal|resurrection:)"
)
_GOTH_CATS = {"music", "clubbing", "dance", "community", "other", "markets"}
_GOTH_EXCLUDE_RE = re.compile(
    r"\b(?:sawstop|table saw|woodworking|cabinet saw|industrial design|industrial arts|"
    r"remembrance ceremony|graduation|award ceremony|tea ceremony|citizenship|"
    r"real estate|manufacturing|safety training|architecture tour)\b",
    re.IGNORECASE,
)
_JAZZ_RE = re.compile(
    r"\b(?:jazz|blues|bebop|big band|swing band|ragtime|gypsy jazz|bossa nova)\b",
    re.IGNORECASE,
)
_FILM_RE = re.compile(
    r"\b(?:35mm|70mm|film festival|movie screening|film screening|short films?|silent film)\b",
    re.IGNORECASE,
)
_DANCE_RE = re.compile(
    r"\b(?:salsa|bachata|swing danc|lindy hop|contra danc|west coast swing|westie|"
    r"tango|kizomba|zouk|ballroom danc|line danc|social danc|ceili|ceilidh|"
    r"square danc|scottish country danc|folk danc)\b",
    re.IGNORECASE,
)
_BOOK_RE = re.compile(
    r"\b(?:author talk|book launch|book signing|book club|book reading|poetry reading|"
    r"literary|storyteller|storytelling|in conversation with)\b",
    re.IGNORECASE,
)
_CLASSICAL_RE = re.compile(
    r"\b(?:symphon(?:y|ies|ic)|orchestras?|philharmonic|chamber music|string quartet|recital|"
    r"concerto|sonata|choral|choir|opera|baroque|early music)\b",
    re.IGNORECASE,
)
_METAL_RE = re.compile(
    r"\b(?:metal|punk|hardcore|doom metal|thrash|deathcore|shoegaze|emo night|post[- ]?hardcore|"
    r"sludge|grindcore|screamo|black metal|death metal|heavy metal|pop[- ]?punk|ska[- ]?punk|"
    r"crust punk|noise rock|stoner rock)\b",
    re.IGNORECASE,
)
# In a description only the plain genre names count ("punk energy" and "metal detector" don't)
_METAL_DESC_RE = re.compile(
    r"\b(?:(?:heavy|black|death|doom|thrash|nu|sludge|metalcore|power) ?metal|metalcore|hardcore (?:band|punk|show)|punk (?:rock|band|show|trio|quartet)|"
    r"shoegaze|post-?hardcore|screamo|grindcore|pop[- ]punk|noise rock|stoner rock)\b", re.IGNORECASE)
_METAL_EXCLUDE_RE = re.compile(
    r"\b(?:metalworking|sheet metal|welding|blacksmith|metalsmith|jewelry|foundry class|"
    r"cnc|machining|fabrication|lathe)\b",
    re.IGNORECASE,
)
_CRAFTS_RE = re.compile(
    r"\b(?:pottery|ceramic|ceramics|knitting|knit night|crochet|sewing|embroidery|"
    r"printmaking|glassblowing|stained glass|paint\s*(?:&|and)\s*sip|watercolor|"
    r"weaving|woodworking|bookbinding|craft night|craft nite|craft workshop|"
    r"maker workshop|quilting|macrame|calligraphy|linocut|terracotta|"
    r"origami|wreath making|candle making|soap making|"
    r"flower arranging|terrarium|floral workshop)\b",
    re.IGNORECASE,
)
_KARAOKE_RE = re.compile(
    r"\b(?:karaoke|open mic|poetry slam|poetry jam|spoken word|sing[- ]?along)\b",
    re.IGNORECASE,
)
_FITNESS_RE = re.compile(
    r"\b(?:run club|running club|5k|10k|half marathon|hike|hiking|trail walk|yoga|"
    r"pilates|zumba|bike ride|cycling|bird walk|birding|kayak|"
    r"paddleboard|(?:fitness|workout|outdoor)\s+boot\s*camp|group run|fun run|fitness|workout|stretch)\b",
    re.IGNORECASE,
)
_LATIN_RE = re.compile(
    r"\b(?:reggaeton|perreo|salsa|bachata|cumbia|merengue|latin night|bad bunny|"
    r"dembow|noche latina|fiesta latina|latin jazz|afro[- ]?latin)\b",
    re.IGNORECASE,
)

_JAZZ_VENUES = (
    "village vanguard", "blue note", "smalls", "mezzrow", "birdland", "smoke jazz",
    "dizzy's", "jazz at lincoln center", "zinc bar", "terra blues", "ornithology",
    "bar lunatico", "tomi jazz", "the django", "nublu", "arthur's tavern", "iridium",
)
_FILM_VENUES = (
    "ifc center", "film forum", "metrograph", "anthology film archives", "nitehawk",
    "paris theater", "roxy cinema", "bam rose", "film at lincoln center",
    "museum of the moving image", "alamo drafthouse", "quad cinema", "angelika",
    "spectacle theater", "syndicated", "cinemart", "kew gardens cinemas", "williamsburg cinemas",
    "cobble hill cinemas", "cinema village", "village east",
)
_BOOKSTORES = (
    "strand book", "mcnally jackson", "greenlight bookstore", "books are magic",
    "word bookstore", "powerhouse arena", "yu & me books", "bluestockings",
    "book club bar", "center for fiction", "poetry project", "rizzoli bookstore",
)
_CRAFT_STUDIOS = ("brooklyn brainery", "textile arts center", "muse paintbar", "brooklyn clay")

# /art/: exhibitions, openings, gallery and museum talks, figure drawing. Hands-on craft classes
# are /crafts/, paint-and-sips too. Kept in step with boston_events/template.py.
_ART_RE = re.compile(
    r"\b(?:exhibitions?|exhibits?|galler(?:y|ies)|opening\s+reception|artists?'?\s+(?:talk|reception|lecture)|"
    r"on\s+view|open\s+studios?|figure\s+drawing|life\s+drawing|figure\s+(?:session|sketch)|sketch(?:ing)?\s+(?:night|session|in)|"
    r"drawing\s+(?:session|night|group|in\s+the)|art\s+(?:walk|opening|crawl|night|show|fair|talk|tour)|vernissage|"
    r"spotlight\s+tour|curator|retrospective|installation|biennial|sculpture|photography\s+show|museum\s+of\s+fine\s+arts)\b",
    re.IGNORECASE,
)
_ART_VENUES = ("moma", "museum of modern art", "metropolitan museum", "the met ", "met fifth", "met cloisters",
               "whitney museum", "guggenheim", "brooklyn museum", "new museum", "the frick", "frick collection",
               "neue galerie", "noguchi museum", "drawing center", "studio museum", "bronx museum",
               "queens museum", "the shed", "dia chelsea", "society of illustrators", "art students league",
               "spring studios", "socrates sculpture", "storm king", "jewish museum", "rubin museum",
               "asia society", "morgan library", "cooper hewitt", "museum of arts and design", "el museo del barrio",
               "international center of photography", "poster house", "fotografiska", "moma ps1", "ps1")
_NOT_ART_RE = re.compile(
    r"\b(?:closed|closure|closing\s+early|museums?\s+closed|member\s+hours|members?\s+only|paint\s*(?:&|and|n'?)\s*sip|"
    r"paint\s+night|sip\s+(?:&|and)\s+paint|storytime|story\s+time|toddler|ages?\s+\d|camp|vacation\s+week|"
    r"field\s+trip|homeschool|volunteer|job|career|hiring|art\s+play|story\s+hour|discovery\s+cart|family|families|"
    r"kids?|online|virtual|rave|concert|piano|(?<!drawing\s)(?<!figure\s)workshop|collage|art\s+making|maker\s+night)\b",
    re.IGNORECASE,
)
# /food-drink/: tastings, wine classes, beer and food festivals, chef dinners, cooking classes.
_FOOD_RE = re.compile(
    r"\b(?:tastings?|tasting\s+menu|wine\s+(?:class|dinner|pairing|tasting|101|night|flight|school|fest\w*)|wines?|"
    r"sommelier|beer\s+(?:dinner|tasting|fest\w*|garden|release|pairing|school|class)|brewfest|brew\s*fest|"
    r"tap\s+takeover|can\s+release|bottle\s+release|cider\s+(?:tasting|fest\w*)|whiske?y|bourbon|tequila|mezcal|"
    r"sake|cocktail\s+(?:class|workshop|making)|mixology|distillery\s+tour|brewery\s+tour|spirits\s+tasting|"
    r"(?:chef'?s?|supper|wine|beer|pop[- ]?up|tasting|harvest|holiday)\s+(?:dinner|table|club|brunch)|supper\s+club|"
    r"chef|cooking\s+(?:class|demo|workshop|lesson)|baking\s+(?:class|workshop)|pasta\s+(?:class|making)|"
    r"dumpling\s+(?:class|making|workshop)|sushi\s+(?:class|making)|food\s+(?:festival|fest|tour|crawl|truck\s+festival|hall)|"
    r"food\s+(?:and|&)\s+(?:wine|drink)|restaurant\s+week|oysters?|dim\s+sum|high\s+tea|afternoon\s+tea|tea\s+(?:tasting|service|party)|"
    r"chocolate\s+(?:tasting|making|class)|cheese\s+(?:tasting|class|pairing)|charcuterie|pairings?|"
    r"brunch|bottomless|crawfish|clambake|lobster\s+bake|pig\s+roast|bbq\s+(?:fest\w*|class)|chili\s+cook[- ]?off|"
    r"bake[- ]?off|cook[- ]?off|taco\s+(?:fest\w*|tuesday)|pizza\s+(?:class|making|fest\w*)|food\s+tour)\b",
    re.IGNORECASE,
)
_NOT_FOOD_RE = re.compile(
    r"\b(?:trivia|quiz|karaoke|bingo|open\s+mic|run\s+club|yoga|pilates|paint|vinyl|dj|comedy|improv|drag\s+(?:show|brunch)|"
    r"food\s+(?:drive|pantry|bank|distribution|rescue)|donation|volunteer|closed|closing\s+early|job\s+fair|"
    r"storytime|toddler|ages?\s+\d|kids?|knit\w*|crochet|craft|game\s+night|board\s+games?|book\s+club|"
    r"networking|meetup\s+for|decoupage|card\s+making|charm|painting|glass\s+etching|candle|terrarium|"
    r"wreath|ornament|cmo|eoy|whiteboards|founders?|startup)\b",
    re.IGNORECASE,
)
# /trivia/: pub trivia, quiz nights, music bingo and Name That Tune
_TRIVIA_RE = re.compile(
    r"\b(?:trivia|pub\s+quiz|quiz(?:zo|\s+night)?|music\s+bingo|name\s+that\s+tune|jeopardy|geeks\s+who\s+drink|"
    r"stump\s+trivia|bingo\s+night|drag\s+bingo|bar\s+bingo)\b",
    re.IGNORECASE,
)
# /talks/: public lectures, panels and conversations. Department seminars and thesis defenses
# are left out: they're open but meant for the department.
_TALKS_RE = re.compile(
    r"\b(?:lectures?|lectures\s+on\s+tap|talks?|in\s+conversation|conversation\s+with|a\s+conversation|panel(?:\s+discussion)?|"
    r"symposium|fireside\s+chat|keynote|speaker\s+series|speakers?|forum|colloquium|tedx?\w*|science\s+on\s+tap|"
    r"nerd\s+nite|pub\s+science|salon|debate|discussion|q\s*&\s*a\s+with|presentation|author\s+event|book\s+talk|"
    r"gallery\s+talk|artist\s+talk|history\s+talk|walking\s+talk|lunch\s*(?:&|and)\s*learn|teach[- ]?in)\b",
    re.IGNORECASE,
)
_NOT_TALKS_RE = re.compile(
    r"\b(?:dissertation|thesis|defen[cs]e|graduate\s+student\s+talk|grad\s+student|office\s+hours|drop[- ]?in|"
    r"seminar\s+series|lab\s+meeting|journal\s+club|small\s+talk|pillow\s+talk|talk\s+show|talkback|talk[- ]?back|"
    r"comedy|stand[- ]?up|improv|open\s+mic|networking|speed\s+dating|singles|storytime|toddler|ages?\s+\d|"
    r"info(?:rmation)?\s+session|orientation|webinar|virtual|online|zoom|closed|cancel+ed|"
    r"conversation\s+(?:circle|club|group|table|hour|cafe|café)|language\s+exchange|esl|english\s+conversation|"
    r"book\s+(?:discussion|club|group|signing)|club\s+de\s+lecture|release\s+party|meet\s*(?:&|and)\s*greet|coffee\s+talk)\b",
    re.IGNORECASE,
)
# "Professor Yang Xu, University College, London": a department's visiting-speaker seminar
_SEMINAR_TITLE_RE = re.compile(r"^(?:professor|prof\.|dr\.)\s+[^,]+,\s+[^,]*(?:university|college|institute|school)", re.IGNORECASE)



# What each topic's words catch by accident (checked title by title, December 2026)
_NOT_CLASSICAL_RE = re.compile(
    r"\b(?:salsa|latin|gospel|love choir|globetrotters|dark star|trans-siberian|dance party|disco|mirror ball|nye|dj|festival:|"
    r"hey arnold|hit summer|indeterminate|cab ellis|big band|swing|vocal energy|reading party|soap opera)\b", re.IGNORECASE)
_NOT_BOOKS_RE = re.compile(
    r"\b(?:reiki|resume|dating apps|smart recovery|verification|energy healing|mamas who walk(?!: book)|singles night)\b", re.IGNORECASE)
_NOT_TOPIC_ART_RE = re.compile(
    r"\b(?:yoga|trivia|mixer|rpg|clocktower|makers? market|singles|matchmaking|creative jam|member morning)\b", re.IGNORECASE)
_NOT_TOPIC_TALKS_RE = re.compile(
    r"\b(?:figure drawing|coloring|mixer|piano|meditation|reading party|toastmasters|regular meeting|competition|training panel)\b", re.IGNORECASE)
_NOT_OUTDOORS_RE = re.compile(
    r"\b(?:vs?\.|sexual health|medical unit|happy hour|christmas carol|after school|dating|portrait photography|barclays center|"
    r"seven fishes|nonna|bryant park shop|continuing education|tot time|board games?)(?:\b|\s|$)", re.IGNORECASE)
_NOT_RUN_RE = re.compile(r"\b(?:holiday party|steps|cash|drawing|prices now rise|training plan|runners up)\b", re.IGNORECASE)
_NOT_GAMES_RE = re.compile(r"\b(?:poker|hold'?em|nlh)\b", re.IGNORECASE)
_HUB_EXCLUDE = {"run-clubs": _NOT_RUN_RE, "outdoors": _NOT_OUTDOORS_RE, "board-games": _NOT_GAMES_RE}


def _word_match(keywords, name):
    """A hub's keywords as whole words: "5k" isn't in "$25K", "chess" isn't in "Chessington"."""
    return any(re.search(r"(?<![\w$])" + re.escape(k) + (r"(?:s|es|ing)?(?!\w)" if k[-1].isalpha() else ""), name) for k in keywords)


def matches_niche(niche, e):
    """Title, category and genre decide; a venue counts only where it's all about the niche
    (Village Vanguard for jazz), never because its name has a keyword ('Crystal Ballroom')."""
    from lgbtq import is_lgbtq_event

    cat = (e.get("category") or "other").lower()
    genre = (e.get("music_genre") or e.get("genre") or "").lower()
    title = e.get("title") or e.get("name") or ""
    venue = f"{e.get('venue') or ''} {e.get('_source_venue') or ''}".lower()
    kids = cat in ("kids", "family")

    if niche == "goth":
        if cat not in _GOTH_CATS:
            return False
        desc = e.get("desc") or e.get("description") or ""
        if _GOTH_EXCLUDE_RE.search(f"{title} {desc}") or re.search(r"(?i)\b(?:tribute|britpop)\b", title):
            return False
        # A description only counts for a music or club night: a gothic revival building isn't a goth night
        return bool(_GOTH_NIGHTS_RE.search(title.strip()) or _GOTH_RE.search(title)
                    or (cat in ("music", "clubbing") and _GOTH_RE.search(desc)))
    if niche == "lgbtq":
        return bool(is_lgbtq_event(e))
    if niche == "run-clubs" and "run clubs (heylo)" in venue:  # every club on that list runs; most titles don't say so
        return not _NOT_RUN_RE.search(title)
    if niche == "jazz":
        if kids or cat in ("dance", "services") or re.search(r"(?i)\b(?:candlelight|open mic)\b", title):
            return False
        if cat in ("music", "clubbing") and any(v in venue for v in _JAZZ_VENUES):
            return True
        return bool(_JAZZ_RE.search(title)) or (genre == "jazz_blues" and cat in ("music", "clubbing"))
    if niche in ("rock", "folk"):
        return genre_hubs.belongs(niche, e)
    if niche == "film":
        if kids:
            return False
        return (cat == "film" and any(v in venue for v in _FILM_VENUES + ("cinema", "film", "theatre", "theater"))) \
            or bool(_FILM_RE.search(title))
    if niche == "dance":
        if kids:
            return False
        return (cat == "dance" and not re.search(r"(?i)\bnutcracker\b", title)) or bool(_DANCE_RE.search(title))
    if niche == "book":
        if re.search(r"(?i)\b(?:trivia|speed[- ]?dating|anniversary party|grades?\s*\d|ages\s*\d|children|kids|elementary|teens?)\b", title):
            return False
        if _NOT_BOOKS_RE.search(title):
            return False
        return cat == "books" or bool(_BOOK_RE.search(title)) or (cat in ("talks", "community") and any(b in venue for b in _BOOKSTORES))
    if niche == "classical":
        if kids or cat in ("theater", "stage", "comedy", "talks", "dance", "film") or re.search(r"(?i)\bjazz\b", title):
            return False
        if cat != "classical" and (cat in ("clubbing", "markets") or _NOT_CLASSICAL_RE.search(title)):
            return False
        return genre == "classical" or cat == "classical" or bool(_CLASSICAL_RE.search(title))
    if niche == "metal":
        if kids or cat not in ("music", "clubbing") or _METAL_EXCLUDE_RE.search(title):
            return False
        if re.search(r"(?i)\b(?:broadway|tribute|drag|britpop|new wave|talk|bronze)\b", title):
            return False
        desc = e.get("desc") or e.get("description") or ""
        return bool(_METAL_RE.search(title) or (cat == "music" and _METAL_DESC_RE.search(desc)))
    if niche == "crafts":
        return bool(_CRAFTS_RE.search(title)) or (cat in ("services", "art", "arts") and any(v in venue for v in _CRAFT_STUDIOS))
    if niche == "karaoke":
        return not kids and bool(_KARAOKE_RE.search(title))
    if niche == "fitness":
        if kids or re.search(r"(?i)\b(?:meeting|committee|carousel)\b", title):
            return False
        if _NOT_RUN_RE.search(title):
            return False
        if cat == "outdoors":   # /outdoors/ has the garden tours and skating rinks
            return bool(_FITNESS_RE.search(title)) or bool(re.search(r"(?i)\bwalk(?:ing)?\b(?! tour)", title))
        return cat == "fitness" or bool(_FITNESS_RE.search(title))
    if niche == "latin":
        return cat in ("music", "clubbing", "dance") and bool(_LATIN_RE.search(f"{title} {venue}"))
    if niche == "art":
        if kids or cat in ("music", "clubbing", "comedy", "film", "theater", "stage", "dance", "sports", "services", "tech"):
            return False
        if _NOT_TOPIC_ART_RE.search(title) or _NOT_ART_RE.search(title) or _CRAFTS_RE.search(title) or _KARAOKE_RE.search(title):
            return False
        if _ART_RE.search(title):
            return True
        return cat in ("art", "arts") and any(v in venue for v in _ART_VENUES)
    if niche == "food":
        if kids or cat in ("music", "clubbing", "comedy", "theater", "stage", "dance", "sports", "tech", "film"):
            return False
        if _NOT_FOOD_RE.search(title) or markets_hub.is_market(e):
            return False
        return bool(_FOOD_RE.search(title))
    if niche == "trivia":
        return not kids and bool(_TRIVIA_RE.search(title)) and not re.search(r"(?i)\b(?:kids?|teens?|family|ages?\s*\d)\b", title)
    if niche == "talks":
        if kids or cat in ("music", "clubbing", "comedy", "theater", "stage", "dance", "sports", "film", "tech", "gaming"):
            return False
        if _NOT_TOPIC_TALKS_RE.search(title) or _NOT_TALKS_RE.search(title) or _SEMINAR_TITLE_RE.search(title):
            return False
        if any(b in venue for b in _BOOKSTORES):  # bookstore author events are /books/'s
            return False
        return cat == "talks" or bool(_TALKS_RE.search(title))
    return False


def hub_events(hub, dated, limit=None):
    """Deduplicated upcoming events matching a hub's filters, in start order."""
    if hub.get("style") == "camps":
        return camps.load_camps()
    from template import (_event_city, _get_event_highlight, _is_event_free, _load_highlights, compute_runs,
                          is_dropped_run_pick, listing_sold_out)
    from venues_geo import resolve_event_geo

    highlights = _load_highlights() if hub.get("style") == "highlights" else None
    runs = compute_runs(dated) if highlights else set()
    headliner = dance_hub.headliner_test(_upcoming(dated)) if hub.get("style") == "music" else None
    today = datetime.now(EASTERN).date()
    time_rule = hub.get("time")
    keywords = tuple(k.lower() for k in hub.get("keywords") or ())
    exclude = _HUB_EXCLUDE.get(hub.get("style"))
    is_markets = hub.get("style") == "markets"
    is_holiday = bool(hub.get("holiday"))
    out = []
    is_film = hub.get("style") == "film"
    # A party stays until it ends: at 1 AM most of the night's started over two hours ago
    for e in _upcoming(dated, include_tba=is_markets or is_holiday, live=hub.get("style") == dance_hub.SLUG):
        if e.get("film_only") and not is_film:  # regular movie showtimes live on /film/ only
            continue
        if listing_sold_out(e):  # guide pages list what you can still go to
            continue
        t = e.get("_time")
        d = t.date() if isinstance(t, datetime) else None
        if time_rule == "today" and d != today:
            continue
        if time_rule == "weekend" and d not in _weekend_dates(today):
            continue
        if time_rule == "weekdays" and d not in _weekday_dates(today):
            continue
        cat = e.get("category") or "other"
        if cat == "dance class" or (cat == "services" and hub.get("niche") != "crafts"):
            continue
        if hub.get("style") == "highlights":   # every pick, whatever its category
            hl = _get_event_highlight(e, highlights)
            # ...except a show that runs every day which a roundup post picked (2:22 on Broadway): it isn't
            # a highlight of that day or weekend. Hand-written picks and seasonal runs (Lightscape) stay.
            if hl and not is_dropped_run_pick(e, hl, runs):
                out.append(e)
                if limit and len(out) >= limit:
                    break
            continue
        if cat == "family" and hub.get("bucket") != "Kids & Family" and not (is_markets or is_holiday):
            continue
        if hub.get("window_days") and d and d > today + timedelta(days=hub["window_days"]):
            continue
        if hub.get("holiday"):
            if not (holiday_hub.is_holiday_event(e) and holiday_hub.in_season(e, today)):
                continue
            e = markets_hub._enrich_market_event(e)
        elif is_markets:
            if not (markets_hub.is_market(e) or markets_hub.is_vendor_festival(e)):
                continue
            e = markets_hub._enrich_market_event(e)
        elif hub.get("niche"):
            if not ((is_film and e.get("film_only")) or matches_niche(hub["niche"], e)):
                continue
        else:
            if hub.get("style") == dance_hub.SLUG and not (dance_hub.is_dance_party(e) and (not hub.get("scene") or dance_hub.in_scene(e, hub["scene"]))):
                continue
            if hub.get("style") == "music" and dance_hub.only_a_dj_party(e) and not headliner(e):
                continue   # it's on /dance-parties/
            cat_ok = True
            if hub.get("cats") or hub.get("bucket"):
                cat_ok = cat in (hub.get("cats") or set()) or (hub.get("bucket") and category_bucket(cat) == hub["bucket"])
            kw_ok = bool(keywords) and _word_match(keywords, (e.get("name") or "").lower())
            if exclude and exclude.search(e.get("name") or ""):
                continue
            if (hub.get("cats") or hub.get("bucket")) and keywords:
                if not (cat_ok or kw_ok):
                    continue
            elif keywords and not kw_ok:
                continue
            elif not cat_ok:
                continue
        if hub.get("free") and not _is_event_free(e):
            continue
        if hub.get("city"):
            city = _event_city(e.get("venue"), e.get("_source_venue"), geo=resolve_event_geo(e), event=e)
            if city != hub["city"]:
                continue
        out.append(e)
        if limit and len(out) >= limit:
            break
    return out


_HUB_CSS = """
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); line-height:1.5;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }
  header { background:var(--card); border-bottom:1px solid var(--border); padding:14px 20px;
           display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px 16px; }
  .logo { font-weight:800; color:var(--fg); text-decoration:none; font-size:17px; white-space:nowrap; margin-right:auto; }
  .logo span { color:var(--accent); }
  .hub-nav { display:flex; align-items:center; gap:6px; flex-wrap:wrap; font-size:13.5px; margin:0; }
  .hub-nav a { color:var(--muted); text-decoration:none; padding:5px 12px; border-radius:999px; font-weight:600;
               white-space:nowrap; transition:all 0.15s ease; }
  .hub-nav a:hover, .hub-nav a.active { color:var(--accent); font-weight:700; }
  @media (min-width:761px) {
    /* One row on desktop: a long active hub label ("Crafts, Pottery, Knitting & Maker Workshops")
       used to push the theme toggle onto a second line of its own. */
    header { flex-wrap:nowrap; }
    .logo { flex-shrink:0; }
    .hub-nav { min-width:0; flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
    .hub-nav::-webkit-scrollbar { display:none; }
    .hub-nav a { flex-shrink:0; }
    header .hub-theme-toggle { flex-shrink:0; }
  }
  @media (max-width:760px) {
    header { padding:10px 14px; gap:8px 12px; }
    .logo { order:1; }
    header .hub-theme-toggle { order:2; margin-left:0; flex-shrink:0; }
    .hub-nav { order:3; flex:1 0 100%; max-width:100%; flex-wrap:nowrap; overflow-x:auto;
               -webkit-overflow-scrolling:touch; scrollbar-width:none; gap:6px; padding:2px 0; font-size:13px; }
    .hub-nav::-webkit-scrollbar { display:none; }
    .hub-nav a { flex-shrink:0; padding:5px 11px; border:1px solid var(--border); background:var(--bg); }
    .hub-nav a.active { border-color:var(--accent); }
  }
  main { max-width:980px; margin:0 auto; padding:28px 16px 56px; }
  .hero { text-align:center; padding-bottom:22px; margin-bottom:22px; border-bottom:1px solid var(--border); }
  .hero h1 { font-size:clamp(24px,5vw,32px); margin:0 0 8px; }
  .hero p { color:var(--muted); margin:0 auto 16px; max-width:640px; }
  .count { color:var(--muted); font-size:13px; margin-bottom:14px; }
  .cta { display:inline-block; background:var(--accent); color:#0c0e14; padding:10px 20px; border-radius:999px;
         font-weight:700; font-size:14px; text-decoration:none; }
  .grid { display:flex; flex-direction:column; gap:8px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:10px 14px; min-width:0;
          display:grid; grid-template-columns:78px minmax(0,1fr); column-gap:12px; align-items:start; }
  .card > .meta { grid-row:1 / span 3; flex-direction:column; justify-content:flex-start; align-items:flex-start; gap:6px; padding-top:2px; }
  .card > :not(.meta) { grid-column:2; }
  .card > .meta .badge { white-space:normal; max-width:100%; overflow-wrap:break-word; line-height:1.3; padding:1px 6px; }
  @media (max-width:520px) { .card { grid-template-columns:64px minmax(0,1fr); column-gap:10px; } }
  .card:hover { background:var(--card-hover); }
  .meta { display:flex; justify-content:space-between; gap:8px; font-size:12px; color:var(--muted); }
  .badge { font-size:12px; padding:1px 8px; border-radius:999px; font-weight:600; white-space:nowrap; }
  .free { background:rgba(74,222,128,.16); color:var(--green); border:1.5px solid var(--green); }
  .price { background:rgba(255,255,255,.08); }
  .card h3 { font-size:15px; margin:0 0 3px; line-height:1.35; overflow-wrap:anywhere; }
  .card h3 a { color:var(--fg); text-decoration:none; }
  .card h3 a:hover { color:var(--accent); text-decoration:underline; }
  .venue { font-size:12.5px; color:var(--muted); overflow-wrap:anywhere; }
  .also { font-size:12px; color:var(--accent); margin-top:4px; }
  .card[hidden], h2.day[hidden] { display:none; }
  .hub-city-chips { display:flex; flex-wrap:wrap; gap:6px; justify-content:center; margin-bottom:16px; }
  .hub-city-chip { background:transparent; color:var(--fg); border:1px solid var(--border); border-radius:999px; padding:5px 14px;
                   font:inherit; font-size:13px; cursor:pointer; }
  .hub-city-chip:hover { border-color:var(--accent); }
  .hub-city-chip.active { background:var(--accent); border-color:var(--accent); color:#0c0e14; font-weight:700; }
  .hub-more-guides { margin-top:40px; padding-top:24px; border-top:1px solid var(--border); }
  .hub-more-guides h2 { font-size:18px; margin:0 0 14px; }
  .hub-more-guides-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:12px; }
  .hub-guide-card { display:flex; align-items:flex-start; gap:10px; padding:12px 14px; border-radius:12px;
                    border:1px solid var(--border); background:var(--card); color:var(--fg); text-decoration:none; transition:all 0.15s ease; }
  .hub-guide-card:hover { transform:translateY(-1px); border-color:var(--accent); }
  .hub-guide-card.active { border-color:var(--accent); }
  .hub-guide-card-icon { font-size:22px; line-height:1; }
  .hub-guide-card-info strong { display:block; font-size:14px; margin-bottom:2px; }
  .hub-guide-card-info p { margin:0; font-size:12px; color:var(--muted); line-height:1.35; }
  footer { border-top:1px solid var(--border); padding:22px 16px; text-align:center; font-size:12px; color:var(--muted); }
  footer .hub-subscribe { font-size:13px; margin:0 0 10px; }
  .card .venue a { color:inherit; text-decoration:underline; text-decoration-color:var(--border); text-underline-offset:2px; }
  footer a { color:var(--accent); text-decoration:none; display:inline-block; padding:5px 2px; }
"""

def site_footer_links(prefix="../"):
    """The one link set every sub-page footer ends with (hubs, venues, guides, highlights, newsletter)."""
    return (f'<a href="{prefix}">{SITE_NAME}</a> · independent, ad-free calendar of New York City events ·\n'
            f'  <a href="{prefix}things-to-do/">Things to Do in NYC: Visitor\'s Guide</a> · '
            f'<a href="{prefix}free-museum-days/">Free Museum Days</a> · '
            f'<a href="{prefix}exhibitions/">Art Exhibitions</a> · '
            f'<a href="{prefix}venues/">Venues</a> · <a href="{prefix}neighborhoods/">Neighborhoods</a> · '
            f'<a href="{prefix}e/">Events by date</a> · '
            f'<a href="{prefix}newsletter/">Newsletter</a> · <a href="{prefix}widget/">Phone widget</a> · '
            f'<a href="{prefix}feed.xml">All events RSS</a> · <a href="{prefix}events.ics">All events (iCal)</a> · '
            f'{policy_pages.footer_links_html(prefix)}')


# The same bar, in the same order, on every subpage. My Feed comes before these, and Neighborhoods (a menu) after them, by More.
# Kids & Family and Summer Camps are in the More menu.
_CORE_NAV_SLUGS = (
    ("things-to-do", "Things to Do"),
    ("highlights", "Highlights"),
    ("music", "Music"),
    (dance_hub.SLUG, "Dance Parties"),
    ("comedy", "Comedy"),
    ("theater", "Theater"),
    ("film", "Film"),
    ("exhibitions", "Exhibitions"),
    ("free-museum-days", "Free Museum Days"),
    ("markets-festivals", "Markets & Festivals"),
)

# Short names for other pages when they are the one open (the bar stays one row).
_NAV_CURRENT_LABELS = {"tech": "Tech", "free": "Free", "today": "Today", "this-weekend": "This Weekend",
                       "free-this-weekend": "Free This Weekend", "privacy": "Privacy", "terms": "Terms",
                       "support": "Help", "free-museum-days": "Free Museum Days", "new-years-eve": "New Year's Eve", "exhibitions": "Exhibitions", "rock": "Rock & Indie", "folk": "Folk & Country",
                       "venues": "Venues", "kids-family": "Kids & Family", "summer-camps": "Summer Camps",
                       "art": "Art", "board-games": "Board Games", "books": "Books & Poetry", "classical": "Classical",
                       "crafts": "Crafts", "dance": "Social Dance", "fitness": "Fitness", "food-drink": "Food & Drink",
                       "goth": "Goth & Darkwave", "holiday": "Holiday", "jazz": "Jazz & Blues", "karaoke": "Karaoke & Open Mics",
                       "latin": "Latin Nights", "lgbtq": "LGBTQ+", "metal": "Metal & Punk", "outdoors": "Outdoors",
                       "run-clubs": "Run Clubs", "talks": "Talks", "trivia": "Trivia",
                       "edm": "EDM", "bollywood": "Bollywood", "afrobeats": "Afrobeats", "classes": "Classes"}


def _hub_nav(active_slug, prefix="../"):
    links = [f'<a href="{prefix}">All Events</a>', guide_hubs.my_feed_link_html(prefix, active_slug == follow_pages.SLUG)]
    seen = {"neighborhoods", follow_pages.SLUG}
    new_years = guide_hubs.new_years_link_html(prefix, active_slug == "new-years-eve")
    if new_years:
        links.append(new_years)
        seen.add("new-years-eve")
    for slug, label in _CORE_NAV_SLUGS:
        seen.add(slug)
        cls = ' class="active" aria-current="page"' if slug == active_slug else ""
        links.append(f'<a href="{prefix}{slug}/"{cls}>{escape(label)}</a>')
    if active_slug and active_slug not in seen and (active_slug in HUBS or active_slug in _NAV_CURRENT_LABELS):
        label = _NAV_CURRENT_LABELS.get(active_slug) or HUBS[active_slug]["title"].replace(" in NYC", "").replace(" Calendar", "")
        links.append(f'<a href="{prefix}{active_slug}/" class="active" aria-current="page">{escape(label)}</a>')
    # Only the links scroll sideways; More sits beside them, so it never covers one
    in_hoods = active_slug == "neighborhoods"
    links.append(guide_hubs.neighborhoods_link_html(prefix, in_hoods, "strip"))
    return ('<div class="hub-nav-links">' + "\n    ".join(links) + "</div>" + guide_hubs.neighborhoods_link_html(prefix, in_hoods)
            + guide_hubs.more_menu_html(prefix, active_slug))


def _series_key(e):
    name = re.sub(r"\b20\d\d\b|[^a-z0-9 ]+", " ", (e.get("name") or "").lower())
    # First word of the venue: listings of one series spell it "Grand Bazaar" / "Grand Bazaar NYC"
    venue = re.sub(r"^the |[^a-z0-9 ]+", " ", (e.get("venue") or e.get("_source_venue") or "").lower())
    return " ".join(name.split()), (venue.split() or [""])[0]


def _collapse_series(events, show_dates=3, split_weekends=False):
    """One card per repeating series (a weekly greenmarket, a month-long holiday market) at its next
    date, its later dates in the card: "Also Sat, Nov 28 · Sun, Nov 29 and 11 more dates." Events
    must be date-sorted. split_weekends keeps a run of two or three days as a card on each of its days."""
    groups = {}
    for e in events:
        key, span = _series_key(e), e.get("_multiday_span")
        if split_weekends and span and (span[1] - span[0]).days <= 2:
            key = (key, e["_time"].date())
        groups.setdefault(key, []).append(e)
    out = []
    for first, *rest in groups.values():
        days = []
        for r in rest:
            label = r["_time"].strftime("%a, %b %-d")
            if label not in days and r["_time"].date() != first["_time"].date():
                days.append(label)
        if days:
            more = f" and {len(days) - show_dates} more date{'s' if len(days) - show_dates != 1 else ''}" if len(days) > show_dates else ""
            first = {**first, "_also": f"Also {' · '.join(days[:show_dates])}{more}."}
        out.append(first)
    return out


def _share_across_days(events, limit):
    """A weekend's slots split across its days, so a busy Friday doesn't crowd out Saturday."""
    by_day = {}
    for e in events:
        by_day.setdefault(e["_time"].date(), []).append(e)
    per_day = limit // max(len(by_day), 1)
    return [e for evs in by_day.values() for e in evs[:per_day]]


_HUB_BOROUGHS = (("manhattan", "Manhattan"), ("brooklyn", "Brooklyn"), ("queens", "Queens"), ("bronx", "The Bronx"),
                 ("staten_island", "Staten Island"), ("citywide", "Citywide"), ("other", "Outside NYC"))

_HUB_CITY_JS = """<script>
(function () {
  var chips = document.querySelectorAll('.hub-city-chip');
  if (!chips.length) return;
  var cards = document.querySelectorAll('.card[data-city]');
  var heads = document.querySelectorAll('h2.day');
  function show(city) {
    var days = {};
    cards.forEach(function (c) {
      var on = city === 'all' || c.dataset.city === city;
      c.hidden = !on;
      if (on) days[c.dataset.day] = 1;
    });
    heads.forEach(function (h) { h.hidden = !days[h.dataset.day]; });
    chips.forEach(function (b) { b.classList.toggle('active', b.dataset.city === city); });
  }
  chips.forEach(function (b) {
    b.addEventListener('click', function () {
      show(b.dataset.city);
      history.replaceState(null, '', b.dataset.city === 'all' ? location.pathname : '#city=' + b.dataset.city);
    });
  });
  var m = location.hash.match(/city=(\\w+)/);
  show(m && document.querySelector('.hub-city-chip[data-city="' + m[1] + '"]') ? m[1] : 'all');
})();
</script>"""


# A generated page has to earn its place in search. Pages with next to nothing on them (a
# Christmas-markets page in July, a niche hub with one listing) are what search engines treat as
# thin, auto-generated content, and enough of them drags down the whole domain. Such a page still
# renders, so links and bookmarks keep working, but it is marked noindex and left out of the
# sitemap and llms.txt until it fills up again.
THIN_MIN_EVENTS = 3
THIN_MIN_VENUES = 2


def _place_key(e):
    return " ".join((e.get("venue") or e.get("_source_venue") or e.get("name") or "").lower().split())


def is_thin(events, min_events=THIN_MIN_EVENTS, min_venues=THIN_MIN_VENUES):
    """True when a page has fewer than min_events listings or they come from fewer than min_venues places."""
    return len(events) < min_events or len({_place_key(e) for e in events}) < min_venues


def subscribe_links_html(path, site_url, label="this page"):
    """Footer links to a page's own RSS and iCal feeds (path is the page's folder, e.g. "comedy/").
    webcal:// makes Apple Calendar and Outlook subscribe rather than import once; Google Calendar
    takes the same address through its add-by-URL link."""
    ics = page_url(f"{path}events.ics", site_url)
    webcal = "webcal://" + ics.split("://", 1)[-1]
    google = "https://calendar.google.com/calendar/render?cid=" + quote(webcal, safe="")
    return (f'Follow {escape(label)}: <a href="{escape(webcal)}">Subscribe in your calendar</a> · '
            f'<a href="{escape(google)}" target="_blank" rel="noopener">Google Calendar</a> · '
            f'<a href="feed.xml">RSS</a>')


# Plain hubs with a "big shows" carousel above the listings: slug -> (big-room venue name fragments,
# eyebrow, placeholder icon, keep multi-night runs as one card)
BROADWAY_HOUSES = ("gershwin theatre", "neil simon", "minskoff", "lena horne", "eugene o'neill", "richard rodgers",
                   "broadhurst", "winter garden theatre", "gerald schoenfeld", "james earl jones", "new amsterdam",
                   "lunt-fontanne", "imperial theatre", "walter kerr", "circle in the square", "al hirschfeld",
                   "lyceum theatre", "bernard b. jacobs", "john golden", "st. james theatre", "ambassador theatre",
                   "lyric theatre", "august wilson", "marquis theatre", "studio 54", "barrymore theatre",
                   "booth theatre", "music box theatre", "broadway theatre", "nederlander theatre", "belasco",
                   "palace theatre", "hudson theatre", "shubert theatre", "vivian beaumont", "hayes theater",
                   "samuel j. friedman", "stephen sondheim", "longacre", "majestic theatre", "todd haimes",
                   "david h. koch", "metropolitan opera", "new york city center", "radio city music hall",
                   "perelman performing arts", "beacon theatre", "kings theatre", "apollo theater")
NYC_MUSIC_BIG_ROOMS = ("madison square garden", "barclays center", "ubs arena", "forest hills stadium", "brooklyn steel",
                       "brooklyn paramount", "webster hall", "terminal 5", "bowery ballroom", "irving plaza",
                       "kings theatre", "beacon theatre", "radio city music hall", "the town hall", "carnegie hall",
                       "hammerstein", "apollo theater", "sony hall", "le poisson rouge", "brooklyn bowl",
                       "music hall of williamsburg", "warsaw", "racket", "brooklyn made", "blue note", "village vanguard",
                       "jazz at lincoln center", "united palace", "pier 17", "summerstage")
LIST_HUB_CAROUSELS = {
    "theater": (BROADWAY_HOUSES, "On stage · next three weeks", "ticket", True),
    "music": (NYC_MUSIC_BIG_ROOMS, "Big concerts · next three weeks", "music", False),
}


_BOROUGH_HUBS = ("manhattan", "brooklyn", "queens", "bronx", "staten-island")


_hood_cache = {}


def _borough_hoods(city, dated, limit=24):
    """[(slug, name, events this week)]: a borough's busiest neighbourhoods, by name, for its Keep exploring links."""
    try:
        import neighborhood_pages as np
        if _hood_cache.get("for") is not dated:   # five boroughs, one build
            _hood_cache.update({"for": dated, "hoods": np.neighborhood_index(dated)})
        hoods = _hood_cache["hoods"]
        rows = [(s, np.area_info(s)["name"], np.event_count(h)) for s, h in hoods.items()
                if np.area_info(s) and np.area_info(s)["borough"] == city and np._listed(s, hoods)]
    except Exception as e:  # noqa: BLE001 - the page still works without the links
        print(f"Warning: neighborhood links failed: {e}")
        return []
    return sorted(sorted(rows, key=lambda r: -r[2])[:limit], key=lambda r: r[1])


def render_hub_page(slug, dated, site_url=None, max_events=120, info_out=None):
    """A hub's landing page. info_out, when given, is filled with {"thin": bool, "feed_events": list or
    None} for write_seo_files. Venue names link to their venue page when venue_pages.venue_index has
    tagged the event (write_seo_files runs it first)."""
    import venue_pages
    from template import CITY_LABELS, _event_city, _is_event_free
    from venues_geo import resolve_event_geo

    hub = HUBS[slug]
    site_url = site_url or get_site_url()
    is_camps = hub.get("style") == "camps"
    events = hub_events(hub, dated)
    city_of = lambda e: _event_city(e.get("venue"), e.get("_source_venue"), geo=resolve_event_geo(e), event=e)
    if hub.get("style") in ("music", "comedy", "kids", dance_hub.SLUG, "markets", "holiday", "film", "theater", "highlights", *guide_hubs.SPECS):
        events = [e for e in events if city_of(e) != "other"]  # the page is laid out by borough
    if is_camps:
        thin = is_thin(events["camps"])
        feed_events = None  # camps are sign-ups, not dated events
    else:
        thin = is_thin(events)  # before series collapse: one market's 10 dates are still one venue
        feed_events = [e for e in events if e.get("_time")]
    if info_out is not None:
        info_out.update({"thin": thin, "feed_events": feed_events})
    if hub.get("collapse_series"):
        events = _collapse_series(events)
    max_events = hub.get("limit", 300 if hub.get("time") == "weekend" else max_events)
    if is_camps:
        shown = events["camps"][:max_events]
        total_count = len(events["camps"])
    else:
        shown = _share_across_days(events, max_events) if hub.get("time") == "weekend" else events[:max_events]
        total_count = len(events)
    meta = build_seo_meta_tags(
        title=f"{hub['title']} · {SITE_NAME}",
        description=f"{hub['subtitle']} {total_count:,} upcoming listings, updated twice a day.",
        path=f"{hub.get('canonical', slug)}/",
        image_path=f"og-{hub.get('canonical', slug)}.jpg",
        site_url=site_url,
        noindex=thin,
        **({} if is_camps else {"feed_path": f"{slug}/feed.xml", "feed_title": f"{hub['title']} · {SITE_NAME}"}),
    )
    if is_camps:
        items = [
            {
                "@type": "EducationalOrganization",
                "name": c["name"],
                "url": c["url"],
                "description": f"{c['name']} in {c['town']}",
                "address": {"@type": "PostalAddress", "addressLocality": c["town"], "addressRegion": "NY", "addressCountry": "US"},
            }
            for c in shown[:50]
        ]
    else:
        items = [s for s in (event_schema(e, site_url) for e in shown[:50]) if s]
    ld = {
        "@context": "https://schema.org", "@type": "ItemList", "name": hub["title"],
        "url": page_url(f"{slug}/", site_url),
        "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": it} for i, it in enumerate(items)],
    }
    crumbs = {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": page_url("", site_url)},
            {"@type": "ListItem", "position": 2, "name": hub["title"], "item": page_url(f"{slug}/", site_url)},
        ],
    }

    sections = []
    cur_day = None
    cards = []
    if not hub.get("style"):
        for e in shown:
            d = e["_time"].date()
            if d != cur_day:
                if cards:
                    sections.append(f'<div class="grid">{"".join(cards)}</div>')
                    cards = []
                sections.append(f'<h2 class="day" data-day="{d.isoformat()}">{e["_time"].strftime("%A, %B")} {d.day}</h2>')
                cur_day = d
            geo = resolve_event_geo(e)
            city = _event_city(e.get("venue"), e.get("_source_venue"), geo=geo, event=e)
            where = escape(venue_pages.display_venue(e.get("venue") or e.get("_source_venue") or ""))
            vhref = venue_pages.venue_href(e)
            if vhref:
                where = f'<a href="{vhref}">{where}</a>'
            if city not in ("other", "citywide"):
                where = f"{where} · {escape(CITY_LABELS.get(city, ''))}"
            if _is_event_free(e):
                badge = '<span class="badge free">Free</span>'
            elif e.get("price"):
                badge = f'<span class="badge price">{escape(str(e["price"]))[:24]}</span>'
            else:
                badge = ""
            when = e["_time"].strftime("%-I:%M %p") if (e["_time"].hour or e["_time"].minute) else "All day"
            cards.append(
                f'<article class="card" data-city="{city}" data-day="{d.isoformat()}"><div class="meta"><time datetime="{e["_time"].isoformat()}">{when}</time>'
                f'<span>{badge}</span></div><h3><a href="{escape(e.get("url") or "../")}" target="_blank" rel="noopener">'
                f'{escape(e.get("name") or "Event")}</a></h3><div class="venue">{where}</div>'
                + (f'<div class="also">{escape(e["_also"])}</div>' if e.get("_also") else "") + "</article>"
            )
        if cards:
            sections.append(f'<div class="grid">{"".join(cards)}</div>')
    body = "\n".join(sections) or "<p>No upcoming listings match right now. The full calendar has everything.</p>"
    more = f"Showing {len(shown):,} of {total_count:,} upcoming listings." if total_count > len(shown) else f"{total_count:,} upcoming listings."

    hero = f"""<div class="hero">
    <h1>{escape(hub['title'])}</h1>
    <p>{escape(hub['subtitle'])}</p>
    <a class="cta" href="../{hub['query']}">Open the interactive calendar &amp; map</a>
    {f'<a class="cta" href="../{hub["also"][0]}">{escape(hub["also"][1])}</a>' if hub.get("also") else ""}
  </div>"""
    extra_head, extra_css, body_tag, filters, foot_js = "", "", "<body>", "", ""
    present = set(re.findall(r'data-city="(\w+)"', "".join(sections)))
    if not hub.get("city") and len(present) > 1:
        chips = "".join(f'<button type="button" class="hub-city-chip" data-city="{k}">{lbl}</button>'
                        for k, lbl in (("all", "All"),) + _HUB_BOROUGHS if k == "all" or k in present)
        filters, foot_js = f'<div class="hub-city-chips" role="group" aria-label="Filter by borough">{chips}</div>', _HUB_CITY_JS
    if hub.get("style") == "camps":
        hero, filters, body = camps_hub.render_body()
        extra_head, extra_css, foot_js = kids_hub._KIDS_FONTS, camps_hub._CAMPS_CSS, camps_hub._CAMPS_FILTER_JS
        body_tag = '<body class="camps-hub">'
    elif hub.get("style") == dance_hub.SLUG:
        files_out = info_out.setdefault("files", {}) if info_out is not None else None
        hero, filters, body = dance_hub.render_body(events, city_of, _is_event_free, files_out=files_out, limit=max_events, scene=hub.get("scene"))
        extra_head, extra_css, foot_js = dance_hub.head(hub.get("scene")), dance_hub.CSS, dance_hub.JS
        body_tag = f'<body class="comedy-hub ch-{dance_hub.SLUG} look">'
    elif hub.get("style") in comedy_hub.PROFILES:  # comedy, music, edm, markets, kids, theater: one layout (comedy_hub.py)
        files_out = info_out.setdefault("files", {}) if info_out is not None else None
        kind = hub["style"]
        big_rooms = {"music": NYC_MUSIC_BIG_ROOMS, "theater": BROADWAY_HOUSES,
                     # No Broadway houses here: a nightly show there isn't a highlight for being in a big room.
                     "highlights": NYC_MUSIC_BIG_ROOMS + comedy_hub.MAJOR_THEATERS}.get(kind)
        if kind in guide_hubs.SPECS and not guide_hubs.SPECS[kind].get("rooms") and guide_hubs.SPECS[kind]["styles"] is guide_hubs._KINDS:
            big_rooms = NYC_MUSIC_BIG_ROOMS + comedy_hub.MAJOR_THEATERS   # today, the weekend, a borough
        hero, filters, body = comedy_hub.render_body(
            events, city_of, _is_event_free, hub["query"], hub["title"], hub["subtitle"], CITY_LABELS,
            files_out=files_out, kind=kind, big_rooms=big_rooms, limit=max_events)
        extra_head, extra_css, foot_js = comedy_hub.COMEDY_HEAD, comedy_hub.COMEDY_CSS, comedy_hub.COMEDY_JS
        body_tag = f'<body class="comedy-hub ch-{kind}{" look" if slug in guide_look.LOOKS else ""}">'
    elif hub.get("style") == "film":
        import film_posters
        try:
            film_posters.refresh(events)   # look up posters for new picture-less titles (cached in film_posters.json)
        except Exception as err:
            print(f"  Film posters skipped: {err}")
        hero, filters, body = film_hub.render_body(events, city_of, hub["query"], "Film, Indie Movies & 35mm", "", CITY_LABELS)
        extra_head, extra_css, foot_js = film_hub.FILM_FONTS, film_hub.FILM_CSS, film_hub.FILM_JS
        body_tag = '<body class="film-hub look">'
    elif hub.get("style") == "holiday":
        hero, filters, body = markets_hub.render_body(events, city_of, _is_event_free, hub["query"], hub["title"], hub["subtitle"], CITY_LABELS,
                                                      holiday=True)
        extra_css, foot_js = markets_hub._MARKETS_CSS, markets_hub._HUB_MARKET_JS
        body_tag = '<body class="markets-hub">'
    extra_css += guide_look.css(slug, *((".film-hero", ("film-gold", "film-gold-ink", "muted")) if slug == "film" else ()))
    if slug == "theater":
        # Broadway schedules + rush / lottery / SRO / TodayTix (theater_deals.json, refreshed by the build)
        try:
            import theater_deals
            board = theater_deals.render("nyc", datetime.now(EASTERN).date(), events=events)
        except Exception as e:  # noqa: BLE001 - the page still works without the board
            print(f"Warning: theater deals board failed: {e}")
            board = ""
        if board:
            hero += board
            extra_css += theater_deals.CSS
    if slug in ("free", "kids-family"):
        try:
            import free_museum_days as _fmd
            box = _fmd.teaser_html(datetime.now(EASTERN).date())
        except Exception as e:  # noqa: BLE001 - the hub still works without the box
            print(f"Warning: free museum days box failed: {e}")
            box = ""
        if box:
            hero += box
            extra_css += _fmd.CSS
    if slug in LIST_HUB_CAROUSELS and not hub.get("style"):
        import feature_carousel as _fc
        rooms, eyebrow, icon, runs = LIST_HUB_CAROUSELS[slug]
        _today = datetime.now(EASTERN).date()
        carousel = _fc.render(
            _fc.pick(events, lambda e: e["_time"].astimezone(EASTERN) if isinstance(e.get("_time"), datetime) else None,
                     lambda v: any(k in v.lower() for k in rooms), _today, runs=runs, big_tag="", limit=18),
            eyebrow, _today, variant="list", icon=icon)
        if carousel:
            hero += carousel
            extra_css += _fc.FC_CSS
    if slug in TRAVEL_NOTE_HUBS:
        import travel_notes
        _today = datetime.now(EASTERN).date()
        weekend = hub.get("time") == "weekend"
        days = _weekend_dates(_today) if weekend else {_today + timedelta(days=i) for i in range(7)}
        box = travel_notes.box_html(travel_notes.load(), days, subway=weekend, today=_today)
        if box:
            hero += box
            extra_css += travel_notes.CSS
    if hub.get("style"):
        # Styled hubs draw their own list and count ("Showing 35 of 1,496 upcoming comedy shows");
        # the generic "Showing 1,500 of 2,476 upcoming listings" above it contradicted that.
        more = ""

    ld_json = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")   # a title can't close the script tag
    subscribe_html = "" if is_camps else f'<p class="hub-subscribe">{subscribe_links_html(slug + "/", site_url, hub["title"])}</p>'
    more_guides_html = guide_hubs.related_html(slug, hoods=_borough_hoods(hub.get("city"), dated) if slug in _BOROUGH_HUBS else ())

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
{extra_head}
<script type="application/ld+json">{ld_json}</script>
<script type="application/ld+json">{json.dumps(crumbs, ensure_ascii=False)}</script>
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{extra_css}{hub_theme.STYLE_CSS.get(hub.get("style"), "")}</style>
</head>
{body_tag}
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(slug)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
  {hero}
  {filters}
  {f'<div class="count">{more}</div>' if more else ''}
  {body}
  {more_guides_html}
</main>
{newsletter_signup_html("../")}
<footer>{subscribe_html}
  {site_footer_links("../")}</footer>
{foot_js}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def render_newsletter_page(site_url=None):
    """The /newsletter/ sign-up page, in the same shell as the hub pages."""
    site_url = site_url or get_site_url()
    meta = build_seo_meta_tags(newsletter.PAGE_TITLE, newsletter.PAGE_DESCRIPTION,
                               f"{newsletter.PAGE_SLUG}/", site_url=site_url)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{newsletter.PAGE_CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(None)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
  {newsletter.newsletter_page_main()}
</main>
<footer>{site_footer_links("../")}</footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def render_alerts_page(site_url=None):
    """The /alerts/ custom & per-post signup page, in the same shell as /newsletter/."""
    site_url = site_url or get_site_url()
    meta = build_seo_meta_tags(alerts_signup.PAGE_TITLE, alerts_signup.PAGE_DESCRIPTION,
                               f"{alerts_signup.PAGE_SLUG}/", site_url=site_url)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{alerts_signup.PAGE_CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(None)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
  {alerts_signup.alerts_page_main()}
</main>
<footer>{site_footer_links("../")}</footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


GUIDE_SLUG = "things-to-do"
GUIDE_TITLE = "Things to Do in NYC: A Visitor's Guide"
GUIDE_DESCRIPTION = ("A thorough guide to New York City: what to see in each neighborhood, the big museums, "
                     "Broadway and live music, cheap tickets (TKTS, lotteries, rush), museum deals, where to eat, "
                     "getting around, and tips from locals.")


def render_visitor_guide_page(site_url=None, dated=None, hoods=None, now=None):
    """The /things-to-do/ visitor's guide, in the hub-page shell. dated and hoods (neighborhood_index) add what's on."""
    import visitor_guide as vg
    site_url = site_url or get_site_url()
    meta = build_seo_meta_tags(GUIDE_TITLE, GUIDE_DESCRIPTION, f"{GUIDE_SLUG}/", site_url=site_url)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{vg.json_ld(site_url)}
{hub_theme.THEME_HEAD_JS}
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{vg.CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(GUIDE_SLUG)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main class="vg-page">
{vg.body_html(vg.live_data(dated, hoods, now))}
</main>
{newsletter.newsletter_signup_html("../")}
<footer>{site_footer_links("../")}</footer>
{vg.JS}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


FREE_MUSEUM_TITLE = "Free Museum Days in NYC"


def render_free_museum_days_page(site_url=None, today=None):
    """/free-museum-days/: free and pay-what-you-wish museum hours by date, filtered by who gets in."""
    import free_museum_days as fmd
    site_url = site_url or get_site_url()
    today = today or datetime.now(EASTERN).date()
    title = f"{FREE_MUSEUM_TITLE}: {fmd.month_title(today)}"
    description = ("Every free and pay-what-you-wish museum day in New York City this month and next: free nights "
                   "for everyone, plus deals for NYC and NY State residents, students, kids, library cardholders, "
                   "Bank of America cardholders, SNAP/EBT and military.")
    meta = build_seo_meta_tags(title, description, f"{fmd.SLUG}/", site_url=site_url)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{fmd.CSS}{guide_look.css(fmd.SLUG, ".fm-hero", ("accent", "on-accent", "muted"))}</style>
</head>
<body class="look">
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(fmd.SLUG)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main class="fm-main">
  {fmd.body_html(today)}
</main>
<footer>{site_footer_links("../")}</footer>
{fmd.JS}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def new_years_data(dated, today=None):
    """What /new-years-eve/ shows (new_years.py), from the same day-by-day events the guides use."""
    import new_years
    from template import _event_city, _get_event_highlight, _is_event_free, _load_highlights, listing_sold_out
    from venues_geo import resolve_event_geo
    import comedy_hub
    picks = _load_highlights("highlights.json")
    return new_years.build(
        dated, "nyc", today or datetime.now(EASTERN).date(), highlight_of=lambda e: _get_event_highlight(e, picks), is_free=_is_event_free,
        area_of=lambda e: _event_city(e.get("venue"), e.get("_source_venue"), geo=resolve_event_geo(e), event=e), sold_out=listing_sold_out,
        star=lambda e: comedy_hub.star_html(e.get("name") or "Event", 0 if new_years.clock(e["_time"]) == "Time TBA" else int(e["_time"].timestamp()),
                                            e.get("venue"), e.get("url"), e["_time"].date().isoformat()))


def render_new_years_page(site_url=None, data=None):
    """/new-years-eve/: picks, listings by kind of night, and how to get home."""
    import event_panel
    import new_years as ny
    site_url = site_url or get_site_url()
    meta = build_seo_meta_tags(f"{ny.title('nyc', data['eve'])} · {SITE_NAME}", ny.description(data), f"{ny.SLUG}/", "static/holidays/newyearseve.jpg", site_url=site_url, noindex=ny.thin(data))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{ny.json_ld(data, page_url(f"{ny.SLUG}/", site_url))}
{hub_theme.THEME_HEAD_JS}
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{event_panel.CSS}{ny.CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(ny.SLUG)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main class="ny-main">
{ny.body_html(data, newsletter.newsletter_signup_html("../"))}
</main>
<footer>{site_footer_links("../")}</footer>
{ny.script_tags()}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


EXHIBITIONS_TITLE = "Art Exhibitions in NYC: Museum & Gallery Shows On View Now"


def render_exhibitions_page(site_url=None, dated=None, today=None, shows=None):
    """/exhibitions/: every museum and gallery show on view, read from the venues' own pages (exhibitions.py)."""
    import exhibitions as ex
    site_url = site_url or get_site_url()
    today = today or datetime.now(EASTERN).date()
    shows = shows if shows is not None else ex.build(dated, today)
    c = ex.counts(shows, today)
    description = (f"{c['on']} art exhibitions on view in New York City now at museums and galleries in Chelsea, the "
                   "Lower East Side, Tribeca, Uptown and Brooklyn: what's closing soon, what just opened, opening "
                   "receptions, hours and free shows.")
    meta = build_seo_meta_tags(EXHIBITIONS_TITLE, description, f"{ex.SLUG}/", site_url=site_url)
    more = ('More art: <a href="../art/">gallery openings, talks and museum nights</a> by date, and '
            '<a href="../free-museum-days/">free museum days</a>.')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{ex.json_ld(shows, site_url)}
{hub_theme.THEME_HEAD_JS}
<style>{_HUB_CSS}{hub_theme.BASE_CSS}{ex.CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {_hub_nav(ex.SLUG)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main class="ex-main">
  {ex.body_html(shows, today, "NYC", more)}
</main>
<footer>{site_footer_links("../")}</footer>
{ex.JS}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def build_seo_directory_html():
    """Crawlable footer links to every landing page (internal linking for search engines)."""
    links = " · ".join(f'<a href="{slug}/">{escape(h["title"])}</a>' for slug, h in HUBS.items())
    return f"""<nav class="seo-directory" aria-label="NYC event guides">
  <h2>NYC event guides</h2>
  <p>{links}</p>
  <p><a href="venues/">Every NYC venue we list</a> · <a href="neighborhoods/">This week by neighborhood</a></p>
  <p class="seo-feeds"><a href="feed.xml">RSS feed</a> · <a href="events.ics">Subscribe in your calendar (iCal)</a></p>
</nav>"""


# --- Crawler files ---

def guide_paths(exclude=()):
    """The home page, every guide and the site's own pages, for the sitemap. exclude: hub slugs left out
    (thin pages, see is_thin). Venue, neighborhood and event pages are added by write_seo_files."""
    paths = [""] + [f"{s}/" for s in HUBS if s not in exclude and not HUBS[s].get("canonical")]
    paths += [f"{newsletter.PAGE_SLUG}/", f"{GUIDE_SLUG}/", "free-museum-days/", "exhibitions/", "michelin/"]
    if "new-years-eve" not in exclude:
        paths.append("new-years-eve/")
    return paths + [f"{p}/" for p in policy_pages.PAGES]


# Search & AI answer crawlers index pages to cite and link them: allowed.
SEARCH_CRAWLERS = ("Googlebot", "Google-Extended", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "PerplexityBot",
                   "Perplexity-User", "Claude-SearchBot", "Claude-User", "Applebot")
# Model-training crawlers: event listings are stale long before a model ships, so opt out. These are
# also blocked at the Cloudflare firewall; Applebot-Extended is a robots.txt-only opt-out that
# doesn't affect Apple search. (Google-Extended is allowed above because Gemini uses it for live
# grounding and URL reading as well as training.)
TRAINING_CRAWLERS = ("GPTBot", "ClaudeBot", "anthropic-ai", "Applebot-Extended", "CCBot",
                     "Bytespider", "meta-externalagent", "cohere-ai", "cohere-training-data-crawler")
# Allowed, but asked to wait this many seconds between pages. ShapBot (Parallel's search index for AI tools)
# made about 18,800 requests on Dec 25, 2026; its operator says it honors Crawl-delay in its own group.
SLOWED_CRAWLERS = {"ShapBot": 30}


def build_robots(site_url=None):
    """Note: crawlers only read robots.txt at a host's root, so this takes effect once the site
    is on its own domain (on github.io the sitemap is submitted via Search Console instead)."""
    site_url = site_url or get_site_url()
    allowed = "\n\n".join(f"User-agent: {a}\nAllow: /" for a in SEARCH_CRAWLERS)
    blocked = "\n\n".join(f"User-agent: {a}\nDisallow: /" for a in TRAINING_CRAWLERS)
    slowed = "\n\n".join(f"User-agent: {a}\nAllow: /\nCrawl-delay: {d}" for a, d in SLOWED_CRAWLERS.items())
    # Blocked groups first: parsers that take the first group whose name is contained in the bot's
    # name (Python's urllib.robotparser) would otherwise read Applebot-Extended as Applebot.
    # Google and Apple pick the most specific group, so the order doesn't change what they do.
    return (f"User-agent: *\nAllow: /\n\n{blocked}\n\n{allowed}\n\n{slowed}\n\n"
            f"Sitemap: {page_url('sitemap.xml', site_url)}\n")


def build_llms_txt(total_events, n_sources, site_url=None, exclude=()):
    site_url = site_url or get_site_url()
    hubs = "\n".join(f"- [{h['title']}]({page_url(s + '/', site_url)}): {h['subtitle']}"
                     for s, h in HUBS.items() if s not in exclude)
    return f"""# {SITE_NAME}

> Independent, ad-free live calendar of {_rounded_count(total_events)} upcoming New York City events: concerts, DJ nights, comedy, theater, run clubs, hikes, meetups, and free events across all five boroughs — aggregated from {n_sources}+ venue calendars and community feeds and refreshed twice a day. Listings link to the venue's or organizer's own page.

## Data
- [Interactive calendar]({page_url('', site_url)}): filter by borough, neighborhood, category, price, and time; map and "near me" views.
- [Events connector for AI assistants](https://mcp.nycfunevents.com/mcp): an MCP server (search_events, events_near) with every listing, the same data the site shows. Use it instead of crawling pages.
- [RSS feed]({page_url('feed.xml', site_url)}): the next week of upcoming events.
- [iCalendar feed]({page_url('events.ics', site_url)}): subscribe in Apple, Google, or Outlook calendar.
- Every guide below and every venue page has its own feed.xml and events.ics in its folder.
- [Venues]({page_url('venues/', site_url)}): a page per NYC venue with its upcoming events, address, and feeds.

## Guides
{hubs}
- [Art Exhibitions in NYC]({page_url('exhibitions/', site_url)}): every museum and gallery show on view now and opening soon, with dates, neighborhoods, hours and opening receptions.
- [Free Museum Days in NYC]({page_url('free-museum-days/', site_url)}): every free and pay-what-you-wish museum day this month and next, and who each is free for (NYC/NY State residents, students, kids, library card, Bank of America, SNAP/EBT, military).
"""


# Old hub URLs that moved; each gets a stub page that forwards to the new one.
# old slug -> new slug, optionally with a #fragment the page opens at (used when the old URL had none)
HUB_REDIRECTS = {"dj-techno-nights-nyc": "edm", "comedy-nyc": "comedy",
                 # Christmas markets are the "Holiday & Winter" kind on the markets page now
                 "christmas-markets-nyc": "markets-festivals#type=holiday",
                 # The weekend/weekday hubs and guides were date slices of the same picks as Highlights.
                 # Their URLs stay alive for the weekly email and old Reddit posts. Entries that also have
                 # a `/old/*` line in _redirects get a real 301 there and no stub page (fragment ones stay stubs).
                 "weekend": "highlights", "weekdays": "highlights",
                 "weekend-guide": "highlights", "weekday-guide": "highlights",
                 "things-to-do-nyc": "things-to-do",
                 "event-highlights": "highlights"}   # the old day-by-day list; the hub replaced it  # the visitor's guide's first address


def render_redirect_page(new_slug, site_url=None):
    new_slug, _, frag = new_slug.partition("#")
    frag_js = f' || "#{frag}"' if frag else ""
    url = page_url(f"{new_slug}/", site_url or get_site_url())
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<title>Moved</title><link rel="canonical" href="{escape(url)}">'
            f'<meta name="robots" content="noindex">'
            f'<script>location.replace("../{new_slug}/" + location.search + (location.hash{frag_js}))</script>'
            f'<meta http-equiv="refresh" content="0; url=../{new_slug}/{"#" + frag if frag else ""}">'
            f'</head><body><a href="../{new_slug}/">This page moved here.</a></body></html>\n')


def redirected_slugs():
    """Top-level folders _redirects sends elsewhere with a real 301 (its `/old/* /new/:splat` lines)."""
    import re as _re
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_redirects")
    if not os.path.exists(path):
        return []
    slugs = []
    for line in open(path, encoding="utf-8"):
        m = _re.match(r"/([a-z0-9-]+)/\*\s", line)
        if m:
            slugs.append(m.group(1))
    return slugs


def remove_redirected_folders(base_dir):
    """Delete leftover output folders for addresses _redirects now sends elsewhere (/live-music-nyc/ ->
    /music/), so an old local build can't publish a stale copy next to the redirect."""
    import shutil
    removed = []
    for slug in redirected_slugs():
        d = os.path.join(base_dir, slug)
        if os.path.isdir(d):
            shutil.rmtree(d)
            removed.append(slug)
    return removed


def write_new_years_page(base_dir, site_url=None, dated=(), today=None):
    """Writes /new-years-eve/, or out of season a page that sends visitors home. (path, whether it belongs in the sitemap)."""
    import comedy_hub
    import new_years
    today = today or datetime.now(EASTERN).date()
    path = os.path.join(base_dir, new_years.SLUG, "index.html")
    if new_years.in_season(today):
        data = new_years_data(dated, today)
        if comedy_hub.FETCH_FEATURED_IMAGES:   # real builds only (tests never fetch)
            new_years.fill_pictures(data)
        html, listed = render_new_years_page(site_url, data), not new_years.thin(data)
    else:
        html, listed = new_years.away_html(site_url or get_site_url()), False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path, listed


def write_seo_files(base_dir, dated, total_events, n_sources, site_url=None, venues=None, nights=None, sources=None):
    """Write hub pages, sitemap.xml, robots.txt, and llms.txt into base_dir. `sources`: the scraped sources, for the groups that
    have nothing coming up (tests, with made-up events, leave it out)."""
    import venue_pages
    from export_feeds import write_page_feeds

    site_url = site_url or get_site_url()
    written, thin, place_sitemap, event_sitemap = [], set(), [], []
    remove_redirected_folders(base_dir)
    try:  # theater deals snapshot for /theater/ (keeps the last good copy when a source can't be reached)
        import theater_deals
        theater_deals.refresh("nyc")
    except Exception as e:  # noqa: BLE001
        print(f"Warning: theater deals refresh failed: {e}")
    studios = {}
    try:
        if venues is None:  # render_page usually built it already (context_out["venue_index"])
            venues = venue_pages.venue_index(dated)
        try:   # workout studios (studio_classes.py): their own pages, followed in My Feed, and nowhere else
            import studio_classes
            import studio_pages
            # A studio we already have as a venue would write over its page
            studios = {slug: v for slug, v in studio_pages.index(studio_classes.load()).items() if slug not in venues}
        except Exception as e:  # noqa: BLE001
            studio_pages = None
            print(f"Warning: failed to read the workout studios: {e}")
        vw, place_sitemap = venue_pages.write_venue_pages(base_dir, venues, site_url, keep=studios)
        written.extend(vw)
        if studio_pages:   # with no schedules yet it still lists the studios we only link to
            place_sitemap = list(place_sitemap) + studio_pages.write(base_dir, studios, site_url, dated)
            print(f"wrote workout studios: {len(studios)}, {sum(len(v['events']) for v in studios.values()):,} classes")
    except Exception as e:  # noqa: BLE001 - venue pages are extra; never block the hubs
        print(f"Warning: failed to write venue pages: {e}")
    try:  # /night/: what starts after each event, for the "Make a night of it" button (render_page chose it)
        import night_plan
        written.extend(night_plan.write(base_dir, nights or {}))
    except Exception as e:  # noqa: BLE001 - the button is extra; never block the hubs
        print(f"Warning: failed to write the nights: {e}")
    event_index = hoods = None
    try:  # after the venue index, so neighbourhood cards link venue pages
        import event_pages
        import neighborhood_pages
        event_index = event_pages.event_page_index(dated)   # one index, so the details panels only name pages that get written
        event_pages.tag_pages([e for _d, evs in dated for e in evs], event_index)
        hoods = neighborhood_pages.neighborhood_index(dated)
        hw, hood_sitemap = neighborhood_pages.write_neighborhood_pages(base_dir, hoods, site_url, event_index)
        written.extend(hw)
        place_sitemap = list(place_sitemap) + hood_sitemap
    except Exception as e:  # noqa: BLE001 - neighbourhood pages are extra; never block the hubs
        print(f"Warning: failed to write neighborhood pages: {e}")
    try:  # /feed/ and the follow buttons' files, from the two sets of pages above
        import follow_pages
        import hosts
        groups = hosts.group_index(dated, venues)
        if sources is not None:
            groups = hosts.with_quiet(groups, venues, sources, datetime.now(EASTERN).date().isoformat())
        written.extend(follow_pages.write_follow_pages(base_dir, {**venues, **studios}, hoods, site_url, groups, follow_pages.genre_index(dated)))
    except Exception as e:  # noqa: BLE001 - following is extra too
        print(f"Warning: failed to write the follow pages: {e}")
    try:  # one page per event for Google's event results (the cards still link to each source)
        import event_pages
        ew, event_sitemap = event_pages.write_event_pages(base_dir, dated, site_url, pages=event_index)
        written.extend(ew)
    except Exception as e:  # noqa: BLE001 - event pages are extra; never block the hubs
        print(f"Warning: failed to write event pages: {e}")
    try:  # /picks/: tonight's and the weekend's picks (after the event pages, so picks link to them)
        import picks
        written.append(picks.write_page(base_dir, dated, site_url))
        place_sitemap = list(place_sitemap) + [(f"{picks.SLUG}/", "daily", "0.8")]
    except Exception as e:  # noqa: BLE001 - the picks page is extra; never block the hubs
        print(f"Warning: failed to write the picks page: {e}")
    try:  # /widget/ and the lists phone widgets read: the same picks
        import phone_widget
        written.extend(phone_widget.write(base_dir, dated, site_url))
        place_sitemap = list(place_sitemap) + [(f"{phone_widget.SLUG}/", "weekly", "0.5")]
    except Exception as e:  # noqa: BLE001 - extra too
        print(f"Warning: failed to write the phone widget files: {e}")
    for slug in HUBS:
        os.makedirs(os.path.join(base_dir, slug), exist_ok=True)
        path = os.path.join(base_dir, slug, "index.html")
        info = {}
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_hub_page(slug, dated, site_url, info_out=info))
        written.append(path)
        for name, content in info.get("files", {}).items():  # e.g. /comedy/shows.json, loaded after the page
            fpath = os.path.join(base_dir, slug, name)
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(content)
            written.append(fpath)
        if info.get("thin"):
            thin.add(slug)
        if info.get("feed_events") is not None:
            written.extend(write_page_feeds(os.path.join(base_dir, slug), info["feed_events"], f"{slug}/",
                                            HUBS[slug]["title"], HUBS[slug]["subtitle"], site_url))
    if thin:
        print(f"Thin hubs (noindex, out of the sitemap): {', '.join(sorted(thin))}")
    real_301s = set(redirected_slugs())
    for old, new in HUB_REDIRECTS.items():
        if old in real_301s:  # a server 301 beats a noindex stub page (Search Console counted those as "noindex")
            continue
        os.makedirs(os.path.join(base_dir, old), exist_ok=True)
        path = os.path.join(base_dir, old, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_redirect_page(new, site_url))
        written.append(path)
    os.makedirs(os.path.join(base_dir, newsletter.PAGE_SLUG), exist_ok=True)
    path = os.path.join(base_dir, newsletter.PAGE_SLUG, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_newsletter_page(site_url))
    written.append(path)
    os.makedirs(os.path.join(base_dir, alerts_signup.PAGE_SLUG), exist_ok=True)
    path = os.path.join(base_dir, alerts_signup.PAGE_SLUG, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_alerts_page(site_url))
    written.append(path)
    written.extend(policy_pages.write_policy_pages(base_dir, site_url, nav_for=lambda page: _hub_nav(page)))
    os.makedirs(os.path.join(base_dir, GUIDE_SLUG), exist_ok=True)
    path = os.path.join(base_dir, GUIDE_SLUG, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_visitor_guide_page(site_url, dated, hoods))
    written.append(path)
    try:  # hand-kept rules (free_museum_days.json); a bad edit there must not block the build
        os.makedirs(os.path.join(base_dir, "free-museum-days"), exist_ok=True)
        path = os.path.join(base_dir, "free-museum-days", "index.html")
        html = render_free_museum_days_page(site_url)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        written.append(path)
    except Exception as e:  # noqa: BLE001
        print(f"Warning: failed to write the free museum days page: {e}")
    try:  # New Year's Eve (new_years.py); one address every year, sent to the home page out of season
        path, listed = write_new_years_page(base_dir, site_url, dated)
        written.append(path)
        if not listed:
            thin.add("new-years-eve")
    except Exception as e:  # noqa: BLE001
        thin.add("new-years-eve")   # not written, so not in the sitemap
        print(f"Warning: failed to write the New Year's Eve page: {e}")
    try:  # hand-kept list (michelin.json); a bad edit there must not block the build
        import michelin
        os.makedirs(os.path.join(base_dir, michelin.SLUG), exist_ok=True)
        path = os.path.join(base_dir, michelin.SLUG, "index.html")
        html = michelin.render(site_url)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        written.append(path)
    except Exception as e:  # noqa: BLE001
        print(f"Warning: failed to write the michelin page: {e}")
    try:  # what's on near each restaurant, which the page reads
        import michelin
        written.append(michelin.write_near(base_dir, event_index or {}))
    except Exception as e:  # noqa: BLE001
        print(f"Warning: failed to write the events near restaurants: {e}")
    try:  # "Nearby events": a night out around one of them
        import plan_page
        written.append(plan_page.write(base_dir, site_url, event_index or {}))
    except Exception as e:  # noqa: BLE001
        print(f"Warning: failed to write the plan page: {e}")
    try:  # museum and gallery pages, read at most every 20 hours (exhibitions.json keeps each venue's last good list)
        import exhibitions
        exhibitions.refresh()
        os.makedirs(os.path.join(base_dir, exhibitions.SLUG), exist_ok=True)
        path = os.path.join(base_dir, exhibitions.SLUG, "index.html")
        html = render_exhibitions_page(site_url, dated)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        written.append(path)
    except Exception as e:  # noqa: BLE001
        print(f"Warning: failed to write the exhibitions page: {e}")
    # /highlights/ is a hub above; /event-highlights/ and the old guide URLs forward to it (HUB_REDIRECTS).
    for name, content in (
        ("robots.txt", build_robots(site_url)),
        ("llms.txt", build_llms_txt(total_events, n_sources, site_url, exclude=thin)),
    ):
        path = os.path.join(base_dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(path)
    written.extend(sitemaps.write_sitemaps(base_dir, site_url, {
        "guides": guide_paths(exclude=thin),
        "places": [row[0] for row in place_sitemap],   # venues and neighborhoods
        "events": [row[0] for row in event_sitemap],
    }))
    return written
