#!/usr/bin/env python3
"""Find venues we only know through aggregators and check whether their own calendars can be scraped.

Aggregators (DoNYC, Ticketmaster, Meetup, Posh, AllEvents...) give thin or wrong details: Posh
reports only the cheapest tier, Meetup calls paid events Free, Ticketmaster has no descriptions.
A venue's own calendar is better, so this works through the venues the aggregators list, busiest
first:

  1. Rank: every venue name in events.json that no direct source covers, by events in the next
     60 days and how many aggregators list it.
  2. Website: a domain the venue's own listings link to (one used by a handful of venues at most,
     so not a ticketing site), else the venue's OpenStreetMap entry (name match within 1.5km).
  3. Probe: the generic engines in order (WordPress Events Calendar, Squarespace, JSON-LD
     events, iCal, and a plain-HTML parser as a last resort) on the site and its /events and
     /calendar pages.
  4. Verify: keep a hit only when it lists the same shows the aggregators do (same day, similar
     title) -- 2+ matches for the plain-HTML parser -- and say what it adds: descriptions,
     prices, events the aggregators missed.

Hits are written to discovered_sources.json under "pending", which the scrape doesn't read.
Move each to "sources" after a look (or to "excluded" so it is never suggested again).
Venues with a website but no working engine are listed in the report for a hand-written scraper.

usage:
  python3 scripts/discover_venues.py --top 300             # rank, find sites, probe, write report + pending
  python3 scripts/discover_venues.py --top 300 --dry-run   # same, but don't touch discovered_sources.json
  python3 scripts/discover_venues.py --rank-only --top 50  # just print the ranked venues

The OpenStreetMap download (one Overpass query) is cached in .cache/osm_nyc_websites.json for a month.
"""
import argparse
import collections
import concurrent.futures
import json
import math
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

EVENTS_FILE = os.path.join(ROOT, "events.json")
DISCOVERED_FILE = os.path.join(ROOT, "discovered_sources.json")
OSM_CACHE = os.path.join(ROOT, ".cache", "osm_nyc_websites.json")
OSM_MAX_AGE = 30 * 86400
NYC_BBOX = "40.49,-74.26,40.92,-73.70"
OVERPASS = "https://overpass-api.de/api/interpreter"
UA_TOOL = "nycfunevents-venue-discovery/1.0"

AGGREGATOR_MIN_VENUES = 15   # a source listing this many different venues is an aggregator
SHARED_DOMAIN_VENUES = 4     # a domain linked from this many venues' events is a ticketing/listing site
WINDOW_DAYS = 60
OSM_MAX_KM = 1.5

# Never the venue's own calendar, however few venues link to them
NOT_A_VENUE_SITE = {
    "google.com", "goo.gl", "bit.ly", "tinyurl.com", "linktr.ee", "linkin.bio", "instagram.com",
    "facebook.com", "fb.me", "x.com", "twitter.com", "tiktok.com", "youtube.com", "youtu.be",
    "eventbrite.com", "meetup.com", "posh.vip", "partiful.com", "lu.ma", "luma.com", "dice.fm",
    "ticketmaster.com", "livenation.com", "seatgeek.com", "axs.com", "ticketweb.com", "etix.com",
    "seetickets.us", "tixr.com", "universe.com", "showclix.com", "eventim.us", "fareharbor.com",
    "feverup.com", "allevents.in", "ra.co", "songkick.com", "bandsintown.com", "kyd.to", "venmo.com",
    "paypal.com", "squareup.com", "square.site", "tockify.com", "wix.com", "forms.gle",
    "donyc.com", "hothousejazz.com", "danceus.org", "nycforfree.co", "tickettailor.com", "humanitix.com",
    "hunttickets.us", "myspace.com", "sofarsounds.com", "dostuffmedia.com", "ticketleap.com", "prekindle.com",
    "opendate.io", "holdmyticket.com", "venuepilot.co", "simpletix.com", "eventcreate.com", "zeffy.com",
    "withfriends.co", "shopify.com", "carrd.co", "spotify.com", "soundcloud.com", "bandcamp.com",
}

_GENERIC_VENUE = re.compile(
    r"(?i)^(?:tba|tbd|online|virtual|various|multiple|see .*|private|secret|undisclosed|new york|nyc|"
    r"brooklyn|manhattan|queens|bronx|staten island|new york,? ny|location .*|address .*|zoom|.*\brsvp\b.*)$")
_SMALL = {"the", "a", "an", "and", "of", "at", "nyc", "ny", "new", "york", "brooklyn", "manhattan",
          "queens", "bronx", "bk", "inc", "llc", "venue", "bar", "club"}


def norm(name):
    """'The Bell House (Brooklyn)' -> 'bell house'; matching key for venue names."""
    t = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    t = t.lower().replace("&", " and ").replace("'", "").replace("\u2019", "")
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"\s+[-–—|,:]\s+.*$", "", t)          # 'Union Pool - Brooklyn', 'Venue, 123 Main St'
    t = re.sub(r"\s*-\s*ny$|\s+nyc?$", "", t.strip())   # 'Ambassador Theatre-NY', 'Palace Theatre New York' stays
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    words = [w for w in t.split() if w not in ("the", "a", "an")]
    return " ".join(words)


def _domain(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _base_domain(dom):
    parts = dom.split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("co", "com", "org") and len(parts[-1]) == 2 \
        else ".".join(parts[-2:])


def _skip_domain(dom):
    b = _base_domain(dom)
    return not dom or b in NOT_A_VENUE_SITE or dom in NOT_A_VENUE_SITE


def _km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
    return 6371 * math.hypot(x, math.radians(la2 - la1))


def _in_nyc(p):
    """Inside the five boroughs, roughly: the bounding box minus New Jersey across the Hudson."""
    s, w, n, e = (float(x) for x in NYC_BBOX.split(","))
    lat, lng = p
    if not (s <= lat <= n and w <= lng <= e):
        return False
    if lat > 40.65:  # north of Staten Island, the Hudson runs ~-74.02 at the Battery to ~-73.95 at Inwood
        return lng > -74.025 + max(0.0, lat - 40.70) * 0.45
    return True


_ZIP = re.compile(r"\b(\d{5})(?:-\d{4})?\b")
_NYC_ZIP = re.compile(r"^(?:10[0-4]\d\d|11[1-46]\d\d|1100[45])$")
_OUT_OF_STATE = re.compile(r",\s*(?:NJ|CT|PA|New Jersey|Connecticut)\b")


def _address_outside_nyc(address):
    """True/False when the address says, None when it doesn't."""
    if not address:
        return None
    if _OUT_OF_STATE.search(address):
        return True
    zips = _ZIP.findall(address)
    return (not _NYC_ZIP.match(zips[-1])) if zips else None


def _when(e):
    try:
        dt = datetime.fromisoformat(str(e.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --- 1. rank ---------------------------------------------------------------------------------

def rank(sources, now=None, days=WINDOW_DAYS, known_domains=()):
    """[candidate] busiest first. candidate = {name, key, events, aggregators, coords, sample, domains}."""
    now = now or datetime.now(timezone.utc)
    until = now + timedelta(days=days)
    venues_per_source = {s["venue"]: {norm(e.get("venue")) for e in s.get("events") or []} for s in sources}
    aggregators = {k for k, v in venues_per_source.items() if len(v) >= AGGREGATOR_MIN_VENUES}

    known_domains = set(known_domains)
    covered = set()
    for s in sources:
        for e in s.get("events") or []:
            # An event that links to a calendar we already scrape came from the venue's own system
            # (NYC Parks, a chain's site), whichever source carried it
            d = _domain(e.get("url"))
            if d in known_domains and not _skip_domain(d):
                covered.add(norm(e.get("venue")))
    for s in sources:
        if s["venue"] not in aggregators:
            covered.add(norm(re.sub(r"(?i)\((?:own )?calendar\)|\(.*?\)", "", s["venue"])))
            covered.update(norm(e.get("venue")) for e in s.get("events") or [])

    # Which domains are shared by many venues (ticketing, listing sites)
    dom_venues = collections.defaultdict(set)
    for s in sources:
        for e in s.get("events") or []:
            for u in (e.get("url"), e.get("ticket_url"), e.get("venue_url")):
                if u:
                    dom_venues[_domain(u)].add(norm(e.get("venue")))

    c = {}
    for s in sources:
        if s["venue"] not in aggregators:
            continue
        for e in s.get("events") or []:
            raw = (e.get("venue") or "").strip()
            key = norm(raw)
            if (e.get("venue_unknown") or len(key) < 3 or _GENERIC_VENUE.match(raw.strip()) or _GENERIC_VENUE.match(key)
                    or key in covered):
                continue
            when = _when(e)
            if not when or not (now <= when <= until):
                continue
            v = c.setdefault(key, {"name": raw, "key": key, "seen": set(), "titles": set(), "aggregators": set(), "coords": [],
                                   "outside": collections.Counter(), "ticketweb_events": set(),
                                   "sample": [], "domains": collections.Counter(), "names": collections.Counter()})
            v["names"][raw] += 1
            v["aggregators"].add(s["venue"].split(":")[0].split(" (")[0])
            v["outside"][_address_outside_nyc(e.get("address"))] += 1
            for u in (e.get("url"), e.get("ticket_url")):
                if u and "ticketweb.com/event/" in u and len(v["ticketweb_events"]) < 3:
                    v["ticketweb_events"].add(u.split("?")[0])
            if e.get("lat") and e.get("lng"):
                v["coords"].append((float(e["lat"]), float(e["lng"])))
            ident = (norm(e.get("name")), when.date())
            if ident in v["seen"]:
                continue
            v["seen"].add(ident)
            v["titles"].add(ident[0])
            v["sample"].append({"name": e.get("name"), "date": when.isoformat(), "price": e.get("price"),
                                "has_description": bool(e.get("description"))})
            for u in (e.get("venue_url"), e.get("url"), e.get("ticket_url")):
                d = _domain(u)
                if d and not _skip_domain(d) and len(dom_venues[d]) < SHARED_DOMAIN_VENUES and d not in known_domains:
                    v["domains"][d] += 1
    out = []
    for v in c.values():
        coords = v.pop("coords")
        outside = v.pop("outside")
        if coords and sum(1 for p in coords if _in_nyc(p)) < len(coords) / 2:
            continue  # New Jersey, Long Island, Westchester
        if outside[True] > outside[False]:
            continue  # the address says so (no coordinates to go on)
        v["coords"] = (sorted(p[0] for p in coords)[len(coords) // 2],
                       sorted(p[1] for p in coords)[len(coords) // 2]) if coords else None
        v["name"] = v.pop("names").most_common(1)[0][0]
        v["events"] = len(v.pop("seen"))
        v["shows"] = len(v.pop("titles"))
        v["aggregators"] = sorted(v["aggregators"])
        v["ticketweb_events"] = sorted(v["ticketweb_events"])
        # Distinct shows, not performances: a Broadway house running one show 8 times a week gains
        # nothing from its own site; a club with 30 different nights does.
        v["score"] = v["shows"] + 3 * len(v["aggregators"])
        out.append(v)
    out.sort(key=lambda v: (-v["score"], v["key"]))
    return out


# --- 2. website ------------------------------------------------------------------------------

def load_osm(path=OSM_CACHE, refresh=False):
    """{norm(name): [(website, (lat, lng))]} from OpenStreetMap, fetched once and cached."""
    if refresh or not os.path.exists(path) or time.time() - os.path.getmtime(path) > OSM_MAX_AGE:
        import requests
        q = (f'[out:json][timeout:170];(nwr["name"]["website"]({NYC_BBOX});'
             f'nwr["name"]["contact:website"]({NYC_BBOX}););out center tags;')
        resp = requests.post(OVERPASS, data={"data": q}, headers={"User-Agent": UA_TOOL}, timeout=200)
        resp.raise_for_status()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(resp.text)
    with open(path, encoding="utf-8") as f:
        elements = json.load(f).get("elements") or []
    idx = collections.defaultdict(list)
    for el in elements:
        tags = el.get("tags") or {}
        site = tags.get("website") or tags.get("contact:website")
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if not site:
            continue
        if not site.startswith("http"):
            site = "https://" + site
        for n in {tags.get("name"), tags.get("alt_name"), tags.get("official_name")} - {None}:
            idx[norm(n)].append((site, (lat, lng) if lat and lng else None))
    return idx


_PARKED = re.compile(r"(?i)domain (?:is|may be) for sale|buy this domain|parked free|godaddy|this domain|hugedomains|sedo")
_NYC_TEXT = re.compile(r"(?i)new york|brooklyn|queens|bronx|staten island|\bnyc\b|\bny\s+1[01]\d{3}")


def _guesses(cand):
    words = [w for w in cand["key"].split() if w not in ("and", "of", "at")]
    if not words or len("".join(words)) < 4:
        return []
    joined = "".join(words)
    stems = [joined] + ([joined[:-len(words[-1])]] if len(words) > 1 and words[-1] in
                        ("bar", "club", "lounge", "theater", "theatre", "hall", "nyc", "brooklyn", "bk") else [])
    out = []
    for tld in (".com", ".nyc"):
        for suf in ("", "nyc", "bk", "brooklyn", "ny"):
            for stem in stems:
                if not (suf and stem.endswith(suf)):
                    out.append(f"https://{stem}{suf}{tld}/")
    return list(dict.fromkeys(out))[:12]


def guess_website(cand, ua):
    """A domain spelled from the name ('Sony Hall' -> sonyhall.com) whose home page names the venue
    and an NYC place, and isn't parked."""
    import scrapers
    need = [w for w in cand["key"].split() if w not in _SMALL and len(w) > 2] or cand["key"].split()
    for url in _guesses(cand):
        r = None
        for u in (url, url.replace("https://", "https://www.")):
            try:
                r = scrapers._SESSION.get(u, headers={"User-Agent": ua}, timeout=8)
                break
            except Exception:
                continue
        if r is None:
            continue
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            continue
        text = r.text[:400_000]
        low = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
        low = re.sub(r"[^a-z0-9 ]+", " ", low.replace("'", "").replace("&#39;", "").replace("&#8217;", ""))
        if _PARKED.search(text[:20000]) or _skip_domain(_domain(r.url)):
            continue
        if all(re.search(rf"\b{re.escape(w)}", low) for w in need) and _NYC_TEXT.search(text):
            return f"https://{_domain(r.url)}/"
    return None


def find_website(cand, osm_idx):
    """(url, how) or (None, None)."""
    if cand["domains"]:
        d = cand["domains"].most_common(1)[0][0]
        return f"https://{d}/", "linked from its listings"
    hits = osm_idx.get(cand["key"]) or []
    if cand["coords"]:
        hits = [h for h in hits if h[1] and _km(h[1], cand["coords"]) <= OSM_MAX_KM]
    elif len({_domain(h[0]) for h in hits}) > 1:
        hits = []  # same name, different places, and nothing to tell them apart
    hits = [h for h in hits if not _skip_domain(_domain(h[0]))]
    if hits:
        return hits[0][0], "OpenStreetMap"
    return None, None


# --- ticket platforms: find a venue's page there from data we already have -------------------

_TW_VENUE = re.compile(r"https?://(?:www\.)?ticketweb\.com/venue/[a-z0-9-]+/\d+")


def ticketweb_venue_page(event_urls, ua):
    """The TicketWeb venue page an event page links to ('venue/night-club-101-new-york-ny/686683')."""
    import scrapers
    for u in event_urls[:2]:
        try:
            r = scrapers._SESSION.get(u, headers={"User-Agent": ua}, timeout=12)
        except Exception:
            continue
        m = re.search(r"ticketweb\.com/venue/([a-z0-9-]+/\d+)", r.text) if r.status_code == 200 else None
        if m:
            return f"https://www.ticketweb.com/venue/{m.group(1)}"
    return None


def dice_venues(ua, gap=1.0):
    """{norm(name): (dice.fm/venue/<id>, name)} for every venue on Dice's NYC browse pages.
    dice.fm/venue/<numeric id> serves the same page as the venue's slug URL."""
    import scrapers
    pages = [scrapers.DICE_NYC_BASE + f for f in scrapers.DICE_NYC_FILTERS]
    try:
        pages += [scrapers.DICE_NYC_BASE + f for f in scrapers._dice_genre_suffixes(ua)]
    except Exception:
        pass
    out = {}
    for page in dict.fromkeys(pages):
        try:
            events = scrapers._dice_events_from_page(page, ua)
        except Exception:
            continue
        for ev in events:
            for v in ev.get("venues") or []:
                if v.get("id") and v.get("name"):
                    out.setdefault(norm(v["name"]), (f"https://dice.fm/venue/{v['id']}", v["name"]))
        time.sleep(gap)
    return out


# --- 3. probe --------------------------------------------------------------------------------

def _engines():
    import scrapers
    return scrapers.GENERIC_SCRAPERS


def _site_root(website):
    p = urlparse(website)
    return f"{p.scheme or 'https'}://{p.netloc}"


def _get(url, ua):
    import scrapers
    try:
        resp = scrapers._SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
    except Exception:
        return None
    if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
        return None
    return resp


_DICE_VENUE = re.compile(r"https?://(?:www\.)?dice\.fm/venue/[a-z0-9-]+")
_EB_ORG = re.compile(r"eventbrite\.com/o/[^\s\"'<>?#]*?-(\d{8,14})\b")
_ELFSIGHT = re.compile(r"elfsight-app-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


_OUTBOUND = [
    ("TicketWeb venue page", re.compile(r"ticketweb\.com/venue/")),
    ("TicketWeb", re.compile(r"ticketweb\.com/event/")),
    ("DICE widget", re.compile(r"dice-event-list-widget|DiceEventListWidget")),
    ("DICE", re.compile(r"dice\.fm/(?:partner/tickets/)?event/")),
    ("Resident Advisor", re.compile(r"ra\.co/(?:events|clubs)/")),
    ("Ticketmaster", re.compile(r"ticketmaster\.com/")),
    ("SeeTickets", re.compile(r"seetickets\.us/")),
    ("Etix", re.compile(r"etix\.com/")),
    ("Tixr", re.compile(r"tixr\.com/")),
    ("AXS", re.compile(r"axs\.com/")),
    ("Eventbrite", re.compile(r"eventbrite\.com/e/")),
    ("OpenDate", re.compile(r"opendate\.io/")),
    ("Prekindle", re.compile(r"prekindle\.com/")),
    ("Ticket Tailor", re.compile(r"tickettailor\.com/")),
    ("Posh", re.compile(r"posh\.vip/")),
]


def outbound(texts):
    """Ticket platforms a site's pages link to, most links first (where a hand-written scraper should look)."""
    c = collections.Counter()
    for t in texts:
        for label, rx in _OUTBOUND:
            n = len(rx.findall(t))
            if n:
                c[label] += n
    return [k for k, _ in c.most_common(3)]


_STATE_ZIP = re.compile(r"\b(NY|NJ|CT|PA|New York|New Jersey|Connecticut)\.?,?\s+(\d{5})\b")


def page_outside_nyc(text):
    """True when the addresses on a page are mostly outside the five boroughs."""
    hits = _STATE_ZIP.findall(text or "")
    if not hits:
        return False
    out = sum(1 for st, z in hits if st not in ("NY", "New York") or not _NYC_ZIP.match(z))
    return out > len(hits) / 2


def platforms(resp):
    """Ticketing/calendar widgets a page embeds that we have readers for: [(engine, url, kwargs)]."""
    t, out = resp.text, []
    for m in dict.fromkeys(_TW_VENUE.findall(t)):
        out.append(("ticketweb_venue", m, {}))
    for m in dict.fromkeys(_DICE_VENUE.findall(t)):
        out.append(("dice_venue", m, {}))
    for org in dict.fromkeys(_EB_ORG.findall(t)):
        out.append(("eventbrite_org", f"https://www.eventbrite.com/api/v3/organizers/{org}/events/", {}))
    if "venuepilot" in t.lower() and re.search(r"accountIds\s*:\s*\[\s*\d+", t):
        out.append(("venuepilot", resp.url, {}))
    if re.search(r'\{\s*"events"\s*:\s*\{\s*"events"\s*:\s*\[', t):
        out.append(("wix", resp.url, {}))
    for wid in dict.fromkeys(_ELFSIGHT.findall(t)):
        out.append(("elfsight", resp.url.split("#")[0], {"widget_id": wid}))
    return out


def _page_calendar_links(url, ua, resp=None):
    """Calendar pages and .ics feeds the venue's home page links to ('Events', 'Calendar', 'Shows')."""
    from bs4 import BeautifulSoup
    resp = resp or _get(url, ua)
    if resp is None:
        return [], []
    soup = BeautifulSoup(resp.text, "html.parser")
    root, pages, feeds = _site_root(resp.url), [], []
    for link in soup.select('link[type="text/calendar"][href]'):
        feeds.append(requests_join(resp.url, link["href"]))
    for a in soup.select("a[href]"):
        text = a.get_text(" ", strip=True).lower()
        href = requests_join(resp.url, a["href"])
        if href.lower().endswith(".ics") or "ical=1" in href.lower():
            feeds.append(href)
        elif _domain(href) == _domain(root) and re.fullmatch(
                r"(?:upcoming |all )?(?:events?|calendar|shows?|schedule|what'?s on|lineup|concerts|performances|programs?)",
                text):
            pages.append(href.split("#")[0])
    return list(dict.fromkeys(pages))[:3], list(dict.fromkeys(feeds))[:2]


def requests_join(base, href):
    from urllib.parse import urljoin
    return urljoin(base, href)


def candidates(website, ua, seen_pages=None):
    """[(engine, url, kwargs)] to try, most specific first: widgets the pages embed, then the
    platform APIs, then structured data, then the plain-HTML parser. seen_pages collects the
    HTML fetched along the way."""
    root = _site_root(website)
    home = _get(website, ua)
    seen_pages = seen_pages if seen_pages is not None else []
    pages, feeds = _page_calendar_links(website, ua, home)
    embedded = []
    if home is not None:
        seen_pages.append(home.text)
        embedded += platforms(home)
    for p in pages:
        r = _get(p, ua)
        if r is not None:
            seen_pages.append(r.text)
            embedded += platforms(r)
    listing_pages = list(dict.fromkeys(pages + [f"{root}/events", f"{root}/calendar", website]))
    out = embedded + [("tribe", f"{root}/wp-json/tribe/events/v1/events", {})]
    out += [("ical", f, {}) for f in feeds]
    out += [("squarespace", u, {}) for u in listing_pages]
    out += [("jsonld", u, {}) for u in listing_pages]
    out += [("html_cards", u, {}) for u in pages]  # only pages the site itself calls its calendar
    seen, uniq = set(), []
    for k, u, kw in out:
        ident = (k, u.rstrip("/"), tuple(sorted(kw.items())))
        if ident not in seen:
            seen.add(ident)
            uniq.append((k, u, kw))
    return uniq


VENUE_KWARG_ENGINES = ("squarespace", "jsonld", "html_cards", "elfsight")


def _kwargs(key, cand, extra):
    kw = dict(extra)
    if key in VENUE_KWARG_ENGINES:
        kw["venue"] = cand["name"]
    return kw


def _upcoming(events, now=None):
    now = now or datetime.now(timezone.utc)
    out = []
    for e in events or []:
        w = _when(e)
        if w and w >= now and e.get("name"):
            out.append(e)
    return out


# --- 4. verify -------------------------------------------------------------------------------

_STOP = {"the", "a", "an", "and", "with", "of", "at", "in", "on", "for", "live", "presents", "nyc",
         "night", "show", "tickets", "w", "feat", "featuring", "tour", "pm", "am"}


def _words(title):
    return {w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if w not in _STOP and len(w) > 1}


def same_show(a, b):
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    common = wa & wb
    return len(common) >= min(2, len(wa), len(wb)) or len(common) / min(len(wa), len(wb)) >= 0.6


def verify(found, cand):
    """{matched, own_events, extra, with_description, with_price} comparing the site's events to the aggregators'."""
    by_day = collections.defaultdict(list)
    for s in cand["sample"]:
        by_day[s["date"][:10]].append(s["name"])
    matched, extra = 0, 0
    for e in found:
        w = _when(e)
        days = {w.astimezone(timezone(timedelta(hours=-5))).date().isoformat(), w.date().isoformat()} if w else set()
        if any(same_show(e.get("name"), n) for d in days for n in by_day.get(d, [])):
            matched += 1
        else:
            extra += 1
    return {"matched": matched, "own_events": len(found), "extra": extra,
            "with_description": sum(1 for e in found if (e.get("description") or "").strip()),
            "with_price": sum(1 for e in found if e.get("price"))}


def probe(cand, ua, now=None):
    engines = _engines()
    tried, pages = [], []
    cands = list(cand.get("direct") or [])
    if cand.get("website"):
        cands += candidates(cand["website"], ua, pages)
        if pages and page_outside_nyc(pages[0]):
            return {"found": False, "outside": True, "tried": ["home page address is outside NYC"]}
    for key, url, extra in cands:
        kw = _kwargs(key, cand, extra)
        try:
            found = _upcoming(engines[key](url, ua, **kw), now)
        except Exception as ex:
            tried.append(f"{key} {url}: {type(ex).__name__}")
            continue
        if not found:
            tried.append(f"{key} {url}: 0")
            continue
        v = verify(found, cand)
        tried.append(f"{key} {url}: {len(found)} upcoming, {v['matched']} match")
        where = collections.Counter(_address_outside_nyc(e.get("address")) for e in found)
        if where[True] > where[False]:
            return {"found": False, "outside": True, "tried": tried + ["its events are outside NYC"]}
        need = 2 if key == "html_cards" else 1
        if v["matched"] >= min(need, cand["events"]) and len(found) <= 400:
            found.sort(key=lambda e: e.get("date") or "")
            return {"found": True, "scraper": key, "url": url, "kwargs": kw, **v,
                    "sample": [{"name": e.get("name"), "date": e.get("date"), "price": e.get("price"),
                                "url": e.get("url")} for e in found[:6]], "tried": tried}
    return {"found": False, "tried": tried, "links_to": outbound(pages)}


# --- output ----------------------------------------------------------------------------------

def load_discovered(path=DISCOVERED_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if isinstance(d, list):
        d = {"sources": d}
    return {"sources": d.get("sources") or [], "pending": d.get("pending") or [], "excluded": d.get("excluded") or []}


def add_pending(results, path=DISCOVERED_FILE, today=None):
    d = load_discovered(path)
    known = {r.get("url") for k in ("sources", "pending", "excluded") for r in d[k]} | \
            {_domain(r.get("from_website")) for k in ("sources", "pending", "excluded") for r in d[k]}
    added = 0
    for c in results:
        p = c.get("probe") or {}
        site = c.get("website") or p["url"]
        if not p.get("found") or p["url"] in known or (c.get("website") and _domain(site) in known) or p.get("outside"):
            continue
        d["pending"].append({
            "name": f"{c['name']} (own calendar)", "venue": c["name"], "url": p["url"], "scraper": p["scraper"],
            "kwargs": p.get("kwargs") or {},
            "default_category": None, "from_website": c.get("website"), "website_from": c.get("website_how"),
            "added": (today or datetime.now(timezone.utc).date()).isoformat(),
            "check": f"{p['own_events']} upcoming, {p['matched']} match aggregator listings, "
                     f"{p['extra']} not on aggregators, {p['with_description']} with descriptions, "
                     f"{p['with_price']} with prices"})
        added += 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return added


def report(results, ranked_total):
    results = [c for c in results if not (c.get("probe") or {}).get("outside")]
    hits = [c for c in results if (c.get("probe") or {}).get("found")]
    nosite = [c for c in results if not c.get("website") and not (c.get("probe") or {}).get("found")]
    manual = [c for c in results if c.get("website") and not (c.get("probe") or {}).get("found")]
    lines = [f"# Venue discovery, {datetime.now().date()}", "",
             f"Ranked {ranked_total} venues listed only by aggregators; checked the top {len(results)}.", "",
             f"- **{len(hits)}** have a calendar a generic engine can read (added to `pending`)",
             f"- **{len(manual)}** have a website but need a hand-written scraper",
             f"- **{len(nosite)}** have no website we could find", "",
             "## Readable calendars", "",
             "| # | Venue | Shows (60d) | Engine | Matches | Not on aggregators | Descriptions | Prices | URL |",
             "|---|---|---|---|---|---|---|---|---|"]
    for c in hits:
        p = c["probe"]
        lines.append(f"| {c['rank']} | {c['name']} | {c['shows']} | {p['scraper']} | {p['matched']}/{p['own_events']} "
                     f"| {p['extra']} | {p['with_description']} | {p['with_price']} | {p['url']} |")
    lines += ["", "## Needs a hand-written scraper (busiest first)", "",
              "| # | Venue | Shows (60d) | Listed by | Website | Tickets via | Found via |", "|---|---|---|---|---|---|---|"]
    for c in manual:
        lines.append(f"| {c['rank']} | {c['name']} | {c['shows']} | {', '.join(c['aggregators'][:3])} "
                     f"| {c['website']} | {', '.join(c['probe'].get('links_to') or []) or '-'} | {c['website_how']} |")
    lines += ["", "## No website found", "",
              "| # | Venue | Shows (60d) | Listed by |", "|---|---|---|---|"]
    for c in nosite:
        lines.append(f"| {c['rank']} | {c['name']} | {c['shows']} | {', '.join(c['aggregators'][:3])} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--events", default=EVENTS_FILE)
    ap.add_argument("--top", type=int, default=300)
    ap.add_argument("--rank-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--report", default=os.path.join(ROOT, ".cache", "venue_discovery.md"))
    ap.add_argument("--json-out", default=os.path.join(ROOT, ".cache", "venue_discovery.json"))
    args = ap.parse_args(argv)

    import scrapers
    with open(args.events, encoding="utf-8") as f:
        data = json.load(f)
    known = {_domain(v.get("url")) for v in scrapers._ALL_VENUES if v.get("url")}
    known |= {_domain(r.get("from_website") or r.get("url")) for k, rows in load_discovered().items() for r in rows}
    ranked = rank(data["venues"], known_domains=known)
    top = ranked[:args.top]
    for i, c in enumerate(top, 1):
        c["rank"] = i
    if args.rank_only:
        for c in top:
            print(f"{c['rank']:4} {c['shows']:4} shows {c['events']:4} ev  {len(c['aggregators'])} agg  {c['name']}"
                  f"  {c['domains'].most_common(1)[0][0] if c['domains'] else ''}")
        return 0

    osm = load_osm()
    for c in top:
        c["website"], c["website_how"] = find_website(c, osm)
        c["already"] = bool(c["website"]) and _domain(c["website"]) in known  # scraped under another name
    top = [c for c in top if not c["already"]]
    for i, c in enumerate(top, 1):
        c["rank"] = i
    missing = [c for c in top if not c["website"]]
    print(f"{len(top)} venues, {len(top) - len(missing)} with a known website; guessing the other {len(missing)}...",
          flush=True)
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        for c, site in zip(missing, pool.map(lambda c: guess_website(c, scrapers.UA_CHROME), missing)):
            if site and _domain(site) not in known:
                c["website"], c["website_how"] = site, "guessed from the name, checked against its home page"
    # Ticket-platform pages, found from our own data rather than the venue's site
    print("Looking up DICE venue ids and TicketWeb venue pages...", flush=True)
    dice = dice_venues(scrapers.UA_CHROME)
    known_urls = {(v.get("url") or "").rstrip("/") for v in scrapers._ALL_VENUES}
    # Platform pages are cheap to find, so every ranked venue gets them, not just the top N
    rest = [c for c in ranked[args.top:] if not (c.get("website") and _domain(c["website"]) in known)]
    for c in rest:
        c.setdefault("website", None)
        c.setdefault("website_how", None)
    for c in top + rest:
        c["direct"] = []
        if c["key"] in dice and dice[c["key"]][0] not in known_urls:
            c["direct"].append(("dice_venue", dice[c["key"]][0], {}))
    tw_todo = [c for c in top + rest if c["ticketweb_events"]]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for c, page in zip(tw_todo, pool.map(lambda c: ticketweb_venue_page(c["ticketweb_events"], scrapers.UA_CHROME),
                                             tw_todo)):
            if page and page.rstrip("/") not in known_urls:
                c["direct"].insert(0, ("ticketweb_venue", page, {}))
    print(f"  DICE pages for {sum(1 for c in top if any(k == 'dice_venue' for k, _, _ in c['direct']))}, "
          f"TicketWeb pages for {sum(1 for c in top if any(k == 'ticketweb_venue' for k, _, _ in c['direct']))}", flush=True)
    extra = [c for c in rest if c["direct"]]
    for i, c in enumerate(extra, len(top) + 1):
        c["rank"] = i
    top = top + extra
    todo = [c for c in top if c["website"] or c["direct"]]
    print(f"{len(todo)} with a website or ticket-platform page; probing...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        futs = {pool.submit(probe, c, scrapers.UA_CHROME): c for c in todo}
        for n, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            c = futs[fut]
            try:
                c["probe"] = fut.result()
            except Exception as ex:
                c["probe"] = {"found": False, "tried": [f"error: {ex}"]}
            if c["probe"]["found"]:
                print(f"  [{n}/{len(todo)}] #{c['rank']} {c['name']}: {c['probe']['scraper']} "
                      f"{c['probe']['matched']}/{c['probe']['own_events']} match", flush=True)

    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report(top, len(ranked)))
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump([{**c, "domains": dict(c["domains"])} for c in top], f, indent=1, default=str)
    print(f"Report: {args.report}")
    if not args.dry_run:
        print(f"Added {add_pending(top)} to discovered_sources.json (pending)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
