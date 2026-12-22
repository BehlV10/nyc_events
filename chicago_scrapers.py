"""Chicago Events — Chicagoland sources for the /chicago/ subpage.

Built the way the SF Bay Area page was: a few city-wide feeds (Ticketmaster, Resident Advisor,
DICE, Luma, Meetup, the public library) plus Do312 used only as a list of leads, each resolved to
the event's own ticket or venue page. Venues' own calendars found by
scripts/discover_venues.py --city chicago (aggregator venues and OpenStreetMap places) live in
chi_discovered_sources.json; Eventbrite organizers and Meetup groups in their own files.
Floating times are read as Central.
"""

import functools
import json
import os
import re
import urllib.parse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import cities
import scrapers as nyc_scrapers
import sf_scrapers
from scrapers import (
    HORIZON_DAYS,
    UA_CHROME,
    _SESSION,
    _WMO_ICON,
    guess_category,
    scrape_dice_venue,
    scrape_eventbrite_organizer,
    scrape_meetup,
    scrape_seasonal_nights,
    scrape_squarespace_calendar,
    scrape_tribe_events_api,
)
from sf_direct_enrichment import is_blocked_aggregator_url

CENTRAL = cities.CENTRAL
CHI_CENTER = (41.8781, -87.6298)
ROOT = os.path.dirname(os.path.abspath(__file__))
CHI_CACHE_DIR = os.path.join(ROOT, ".cache", "venues_chicago")
os.makedirs(CHI_CACHE_DIR, exist_ok=True)

_weather_cache = {"data": None, "ts": 0}


def fetch_chicago_weather():
    """Current Chicago temperature and conditions via Open-Meteo."""
    if _weather_cache["data"] is not None and time.time() - _weather_cache["ts"] < 30 * 60:
        return _weather_cache["data"]
    out = None
    try:
        r = _SESSION.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": CHI_CENTER[0], "longitude": CHI_CENTER[1],
                    "current": "temperature_2m,weather_code", "temperature_unit": "fahrenheit",
                    "timezone": "America/Chicago"},
            timeout=8,
        )
        r.raise_for_status()
        cur = r.json().get("current") or {}
        icon, label = _WMO_ICON.get(cur.get("weather_code"), ("🌡️", "—"))
        if cur.get("temperature_2m") is not None:
            out = {"temp": round(cur["temperature_2m"]), "icon": icon, "label": label}
    except Exception:
        out = None
    _weather_cache.update(data=out, ts=time.time())
    return out


def _within_horizon(e, max_days=HORIZON_DAYS):
    raw = e.get("date")
    if not raw:
        return True
    try:
        day = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(CENTRAL).date()
    except ValueError:
        return True
    today = datetime.now(CENTRAL).date()
    return today <= day <= today + timedelta(days=max_days)


def near_chicago(ev):
    lat, lng = ev.get("lat"), ev.get("lng")
    if lat is not None and lng is not None:
        return not cities.chi_outside_area(lat=lat, lng=lng)
    blob = f"{ev.get('venue') or ''} {ev.get('address') or ''} {ev.get('name') or ''}"
    return not cities.chi_outside_area(text=blob)


# --- Do312 (DoStuff) as leads ------------------------------------------------------------------

DO312_DETAILS_PATH = os.path.join(ROOT, ".cache", "_do312_details.json")
DO312_DAYS = 21
DO312_PAGES_PER_DAY = 6
DO312_DETAILS_PER_RUN = 500
DO312_DETAIL_TTL = 5 * 86400


# Do312 lists some Tessitura (TNEW) ticket links on the theatre's main domain ("goodmantheatre.org/18055/18087"),
# which 404s: the ticketing site is a subdomain. Known hosts are fixed; other bare numeric paths are dropped.
_DO312_TNEW_HOSTS = {"goodmantheatre.org": "my.goodmantheatre.org"}
_TNEW_PATH_RE = re.compile(r"^/\d+/\d+/?$")


def _fix_do312_link(url):
    if not url:
        return url
    parts = urllib.parse.urlsplit(url)
    if not _TNEW_PATH_RE.match(parts.path):
        return url
    host = parts.netloc.lower().removeprefix("www.")
    fixed = _DO312_TNEW_HOSTS.get(host)
    return urllib.parse.urlunsplit(parts._replace(netloc=fixed)) if fixed else None


def scrape_do312_leads(_url, ua, days=DO312_DAYS, pages=DO312_PAGES_PER_DAY, max_details=DO312_DETAILS_PER_RUN):
    """Do312's day-by-day calendar, kept only where the event's own data file names its ticket
    or venue page (Do312's own pages are never linked). Answers are cached for days, so each
    run fetches only what is new."""
    ua = ua or UA_CHROME
    today = datetime.now(CENTRAL).date()

    def day(i):
        d = today + timedelta(days=i)
        base = f"https://do312.com/events/{d.year}/{d.month:02d}/{d.day:02d}"
        out = []
        for page in range(1, pages + 1):
            got = nyc_scrapers.scrape_donyc(base if page == 1 else f"{base}?page={page}", ua)
            if not got:
                break
            out += got
            time.sleep(0.3)
        return out

    leads, seen = [], set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for evs in ex.map(day, range(days)):
            for e in evs:
                key = ((e.get("name") or "").lower(), (e.get("date") or "")[:10], (e.get("venue") or "").lower())
                if e.get("_donyc_path") and key not in seen:
                    seen.add(key)
                    leads.append(e)

    try:
        with open(DO312_DETAILS_PATH, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    wanted = sorted({e["_donyc_path"] for e in leads
                     if now - (cache.get(e["_donyc_path"]) or {}).get("ts", 0) >= DO312_DETAIL_TTL})
    wanted = wanted[:max_details]

    def detail(path):
        try:
            return path, nyc_scrapers._donyc_detail(path, ua, host="do312.com") or {}
        except Exception:
            return path, None

    with ThreadPoolExecutor(max_workers=4) as ex:
        for path, info in ex.map(detail, wanted):
            if info is not None:
                cache[path] = dict(info, ts=now)
    try:
        cache = {p: d for p, d in cache.items() if now - d.get("ts", 0) < 3 * DO312_DETAIL_TTL}
        with open(DO312_DETAILS_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass

    events = []
    for e in leads:
        info = cache.get(e.pop("_donyc_path"))
        url = _fix_do312_link((info or {}).get("url"))
        if not url or is_blocked_aggregator_url(url) or nyc_scrapers._slug_contradicts_title(url, e.get("name")):
            continue
        e["url"] = e["ticket_url"] = url
        if not e.get("price"):
            m = nyc_scrapers._DONYC_PRICE_RE.search(info.get("info") or "")
            e["price"] = "Free" if info.get("free") else (m.group(0).replace(" ", "") if m else None)
        if info.get("sold_out"):
            e["sold_out"] = True
        e["category"] = guess_category(e.get("name") or "", e.get("category") or "other", venue=e.get("venue") or "")
        events.append(e)
    print(f"  [CHI] Do312: {len(leads)} leads, {len(wanted)} looked up, {len(events)} with their own link")
    return events


# --- City-wide feeds ----------------------------------------------------------------------------

scrape_ticketmaster_chicago = functools.partial(
    sf_scrapers.scrape_ticketmaster_sf, center=CHI_CENTER, state="IL", tz=CENTRAL,
    outside=cities.chi_outside_area, area_label="Chicago")
scrape_resident_advisor_chicago = functools.partial(
    sf_scrapers.scrape_resident_advisor_sf, area_id=17, area_path="us/chicago", tz=CENTRAL, area_label="Chicago")
scrape_dice_chicago = functools.partial(sf_scrapers.scrape_dice_sf, base="https://dice.fm/browse/chicago")
scrape_luma_chicago = functools.partial(
    sf_scrapers.scrape_luma_sf, place_id="discplace-NdGm35qFD0vaXNF", center=CHI_CENTER, near=near_chicago)
scrape_bibliocommons_chicago = functools.partial(sf_scrapers.scrape_bibliocommons_sf, tz=CENTRAL)
scrape_jsonld_chicago = functools.partial(sf_scrapers.scrape_jsonld_sf, tz=CENTRAL)
scrape_ics_chicago = functools.partial(sf_scrapers.scrape_ics_sf, tz=CENTRAL)


# Engines for venues found by scripts/discover_venues.py --city chicago, reading floating times as Central.
CHI_GENERIC_SCRAPERS = {
    "tribe": functools.partial(scrape_tribe_events_api, tz=CENTRAL),
    "squarespace": scrape_squarespace_calendar,
    "jsonld": scrape_jsonld_chicago,
    "ical": functools.partial(nyc_scrapers.scrape_ical, tz=CENTRAL),
    "html_cards": functools.partial(nyc_scrapers.scrape_html_cards, tz=CENTRAL),
    "dice_venue": scrape_dice_venue,
    "eventbrite_org": scrape_eventbrite_organizer,
    "wix": nyc_scrapers.scrape_wix_events,
}
CHI_DISCOVERED_SOURCES_FILE = os.path.join(ROOT, "chi_discovered_sources.json")
CHI_EVENTBRITE_ORGANIZERS_FILE = os.path.join(ROOT, "chi_eventbrite_organizers.json")
CHI_MEETUP_GROUPS_FILE = os.path.join(ROOT, "chi_meetup_groups.json")


def load_chi_discovered_sources(path=CHI_DISCOVERED_SOURCES_FILE):
    """Chicago venues' own calendars, found by scripts/discover_venues.py --city chicago."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for r in (data.get("sources") if isinstance(data, dict) else data) or []:
        engine = CHI_GENERIC_SCRAPERS.get(r.get("scraper"))
        if not (engine and r.get("name") and str(r.get("url", "")).startswith(("http://", "https://"))):
            continue
        try:
            scraper = nyc_scrapers._discovered_scraper(engine, r.get("venue_name"), r.get("drop_re"), r.get("links"))
        except re.error:
            continue
        entry = {"name": r["name"], "url": r["url"], "ua": UA_CHROME, "scraper": scraper,
                 "default_category": r.get("default_category"), "_discovered": True}
        kwargs = {k: v for k, v in (r.get("kwargs") or {}).items() if k in nyc_scrapers._DISCOVERED_KWARGS | {"require_time"}}
        if kwargs:
            entry["kwargs"] = kwargs
        out.append(entry)
    return out


def load_chi_eventbrite_sources(path=CHI_EVENTBRITE_ORGANIZERS_FILE):
    """Chicago Eventbrite organizers found by scripts/discover_eventbrite.py --city chicago."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for r in data.get("sources") or []:
        oid = str(r.get("id") or "")
        if not oid.isdigit() or not r.get("name"):
            continue
        kind = "venues" if r.get("kind") == "venue" else "organizers"
        out.append({
            "name": f"Eventbrite: {r['name']}",
            "url": f"https://www.eventbrite.com/api/v3/{kind}/{oid}/events/",
            "ua": UA_CHROME,
            "scraper": sf_scrapers.scrape_eventbrite_organizer_sf if kind == "organizers" else scrape_eventbrite_organizer,
            "kwargs": {"category": r.get("category") or "community"} if kind == "organizers" else {},
            "default_category": r.get("category") or "community",
        })
    return out


def load_chi_meetup_group_sources(path=CHI_MEETUP_GROUPS_FILE):
    """Chicago Meetup groups read from their own event pages (a search shows only a few per group)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out, seen = [], set()
    for g in data.get("groups") or []:
        slug = str(g.get("slug") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", slug) or slug.lower() in seen:
            continue
        seen.add(slug.lower())
        out.append({"name": f"Meetup group: {slug}", "url": f"https://www.meetup.com/{slug}/events/",
                    "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": g.get("category") or "community"})
    return out


_MEETUP_FIND = "https://www.meetup.com/find/?location=us--il--{place}&source=EVENTS"

# Big multi-week holiday displays that no feed lists night by night. Dates, hours and closed
# nights checked on each venue's own page on 2026-12-10; update them each November.
CHI_SEASONAL_DISPLAYS = [
    {"name": "Lincoln Park Zoo ZooLights", "url": "https://www.lpzoo.org/event/zoolights/", "ua": UA_CHROME, "scraper": scrape_seasonal_nights,
     "kwargs": {"name": "ZooLights at Lincoln Park Zoo", "venue": "Lincoln Park Zoo", "address": "2001 N Clark St, Chicago, IL 60614",
                "start": "2026-11-20", "end": "2027-01-03", "open_time": "16:30", "close_time": "21:00",
                # Thanksgiving, three Tuesdays, Christmas Eve and Day; Dec 10 is a 21+ ticketed party only.
                "closed": ("2026-11-26", "2026-12-01", "2026-12-08", "2026-12-10", "2026-12-15", "2026-12-24", "2026-12-25"),
                "price": "$7–$20", "category": "outdoors", "lat": 41.9211, "lng": -87.6340, "tz": "America/Chicago",
                "description": "Millions of lights across the zoo, with rides, Santa (through Dec 23) and carolers on Sundays. "
                               "Last entry 8:30 PM. Free with a timed ticket on Mondays except Dec 21 and 28."}},
    {"name": "Chicago Botanic Garden Lightscape", "url": "https://www.chicagobotanic.org/lightscape", "ua": UA_CHROME, "scraper": scrape_seasonal_nights,
     "kwargs": {"name": "Lightscape at the Chicago Botanic Garden", "venue": "Chicago Botanic Garden", "address": "1000 Lake Cook Rd, Glencoe, IL 60022",
                "start": "2026-11-13", "end": "2027-01-03", "open_time": "16:30",
                "closed": ("2026-11-26", "2026-12-25"),
                "price": "Timed tickets, price varies by date", "category": "outdoors", "lat": 42.1497, "lng": -87.7900, "tz": "America/Chicago",
                "description": "An illuminated trail through the Garden with 24 light installations, 20 of them new this year. "
                               "Open until 10:30 PM most nights (9:30 PM on some); nonmember parking extra."}},
    {"name": "Morton Arboretum Illumination", "url": "https://mortonarb.org/explore/activities/exhibitions/illumination/", "ua": UA_CHROME, "scraper": scrape_seasonal_nights,
     "kwargs": {"name": "Illumination at The Morton Arboretum", "venue": "The Morton Arboretum", "address": "4100 Illinois Route 53, Lisle, IL 60532",
                "start": "2026-11-14", "end": "2027-01-02", "open_time": "16:30",
                "closed": ("2026-12-24", "2026-12-25"),
                "price": "Timed tickets", "category": "outdoors", "lat": 41.8164, "lng": -88.0690, "tz": "America/Chicago",
                "description": "The Arboretum's lit-up woodland trail, with a 400-foot aurora-inspired canopy among four new installations "
                               "and the Pine Whistle Railroad model-train add-on."}},
    # christkindlmarket.com currently serves casino spam, so the listing links Choose Chicago's guide.
    {"name": "Christkindlmarket Chicago (Daley Plaza)", "url": "https://www.choosechicago.com/articles/holidays/christkindlmarket-guide/", "ua": UA_CHROME,
     "scraper": scrape_seasonal_nights,
     "kwargs": {"name": "Christkindlmarket Chicago", "venue": "Daley Plaza", "address": "50 W Washington St, Chicago, IL 60602",
                "start": "2026-11-20", "end": "2026-12-24",
                "price": "Free", "category": "markets", "lat": 41.8840, "lng": -87.6302, "tz": "America/Chicago",
                "description": "The German-style holiday market's 30th year in the Loop: Glühwein in the souvenir mug, "
                               "roasted nuts, ornaments and gifts. Open daily through Christmas Eve."}},
]

CHI_VENUES = [
    # --- City-wide ticketing and listing feeds (each event links its own page) ---
    {"name": "Ticketmaster (Chicago)", "url": "https://www.ticketmaster.com/discover/chicago", "ua": UA_CHROME, "scraper": scrape_ticketmaster_chicago},
    {"name": "Chicago Direct Events (via Do312 leads)", "url": "https://do312.com/", "ua": UA_CHROME, "scraper": scrape_do312_leads},
    {"name": "Resident Advisor (Chicago)", "url": "https://ra.co/events/us/chicago", "ua": UA_CHROME, "scraper": scrape_resident_advisor_chicago},
    {"name": "Dice.fm (Chicago)", "url": "https://dice.fm/browse/chicago", "ua": UA_CHROME, "scraper": scrape_dice_chicago},
    {"name": "Luma (Chicago)", "url": "https://lu.ma/chicago", "ua": UA_CHROME, "scraper": scrape_luma_chicago},
    # --- Meetup searches (groups found here go to chi_meetup_groups.json) ---
    {"name": "Meetup: Chicago Social & Events", "url": _MEETUP_FIND.format(place="Chicago"), "ua": UA_CHROME, "scraper": scrape_meetup},
    *({"name": f"Meetup: Chicago {label}", "url": _MEETUP_FIND.format(place="Chicago") + f"&keywords={kw}", "ua": UA_CHROME, "scraper": scrape_meetup}
      for label, kw in (("Dancing", "dancing"), ("Hiking & Outdoors", "hiking"), ("Board Games & Trivia", "board%20games"),
                        ("Book Clubs", "book%20club"), ("Run Clubs", "running"), ("Comedy", "comedy"), ("Tech & AI", "ai"))),
    {"name": "Meetup: Evanston & North Shore", "url": _MEETUP_FIND.format(place="Evanston"), "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: Oak Park & West Suburbs", "url": _MEETUP_FIND.format(place="Oak%20Park"), "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: Naperville & DuPage", "url": _MEETUP_FIND.format(place="Naperville"), "ua": UA_CHROME, "scraper": scrape_meetup},
    # --- Public libraries ---
    {"name": "Chicago Public Library", "url": "https://chipublib.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_chicago,
     "kwargs": {"lib_id": "chipublib", "city_suffix": "Chicago, IL", "max_pages": 4}},
    # --- Hand-maintained holiday displays (one listing per open night; update the dates each season) ---
    *CHI_SEASONAL_DISPLAYS,
    *load_chi_eventbrite_sources(),
    *load_chi_discovered_sources(),
    *load_chi_meetup_group_sources(),
]


def _cache_path(name):
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:80]
    return os.path.join(CHI_CACHE_DIR, f"{slug}.json")


# Placeholder venue names the shared NYC scrapers fall back to when a listing has none.
_NYC_PLACEHOLDER_VENUES = (
    (re.compile(r"^NYC Meetup \((.+)\)$"), r"Meetup (\1)"),
    (re.compile(r"^NYC Community Location$"), "Chicago Community Location"),
    (re.compile(r"^NYC Venue( \(.+\))?$"), r"Chicago Venue\1"),
)


CHI_VENUE_PINS_FILE = os.path.join(ROOT, "chi_venue_pins.json")


def _load_pins(path=CHI_VENUE_PINS_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("pins") or {}
    except (OSError, ValueError):
        return {}


CHI_VENUE_PINS = _load_pins()


def _pin(ev, pins=None):
    """Give an event without coordinates its venue's OpenStreetMap pin (chi_venue_pins.json)."""
    pins = CHI_VENUE_PINS if pins is None else pins
    if ev.get("lat") is None and ev.get("venue") in pins:
        ev["lat"], ev["lng"] = pins[ev["venue"]]
    return ev


def _debrand_nyc(ev):
    venue = ev.get("venue") or ""
    for pat, repl in _NYC_PLACEHOLDER_VENUES:
        if pat.match(venue):
            ev["venue"] = pat.sub(repl, venue)
            break
    return ev


def _scrape_one(v, force=False, ttl=3 * 3600):
    name = v["name"]
    cpath = _cache_path(name)
    cached = None
    if not force and os.path.exists(cpath):
        try:
            with open(cpath, encoding="utf-8") as f:
                blob = json.load(f)
            if time.time() - blob.get("ts", 0) < ttl:
                return {"venue": name, "venue_url": v["url"], "events": [_pin(e) for e in blob.get("events") or []], "error": None}
            cached = blob.get("events")
        except Exception:
            pass
    t0 = time.time()
    try:
        raw = v["scraper"](v["url"], v.get("ua") or UA_CHROME, **(v.get("kwargs") or {}))
        evs = [_pin(_debrand_nyc(e)) for e in (raw or [])
               if _within_horizon(e) and near_chicago(e) and not is_blocked_aggregator_url(e.get("url"))]
        default_cat = v.get("default_category")
        if default_cat:
            for e in evs:
                if (e.get("category") or "community") == "community":
                    e["category"] = default_cat
        try:
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump({"ts": time.time(), "events": evs}, f)
        except OSError:
            pass
        print(f"  [CHI] {name}: {len(evs)} events ({time.time() - t0:.1f}s)")
        return {"venue": name, "venue_url": v["url"], "events": evs, "error": None}
    except Exception as exc:
        print(f"  [CHI] {name} ERROR: {nyc_scrapers.hide_keys(exc)}")
        if cached:
            return {"venue": name, "venue_url": v["url"], "events": cached, "error": f"stale cache ({nyc_scrapers.hide_keys(exc)})"}
        return {"venue": name, "venue_url": v["url"], "events": [], "error": nyc_scrapers.hide_keys(exc)}


def get_all_chicago_events(force=False, workers=6):
    """Scrape every Chicago source in parallel and return the standard site payload."""
    print(f"Scraping {len(CHI_VENUES)} Chicago sources...")
    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_scrape_one, v, force) for v in CHI_VENUES]
        for fut in as_completed(futs):
            results.append(fut.result())
    order = {v["name"]: i for i, v in enumerate(CHI_VENUES)}
    results.sort(key=lambda r: order.get(r["venue"], 999))
    return {
        "city": "chicago",
        "venues": results,
        "weather": fetch_chicago_weather(),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }
