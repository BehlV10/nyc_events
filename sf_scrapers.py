"""SF Bay Area Events — direct location scrapers for the wider San Francisco Bay Area."""

import functools
import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

import cities
import scrapers as nyc_scrapers
from sf_direct_enrichment import is_blocked_aggregator_url, resolve_lead_events
from sf_direct_venue_pages import SF_DIRECT_VENUE_PAGE_SOURCES
from sf_campus_calendars import scrape_livewhale, scrape_localist
from scrapers import (
    ALLEVENTS_CATEGORY_PAGES,
    COMEDY_VENUES,
    DICE_NYC_FILTERS,
    HORIZON_DAYS,
    LUMA_LOCAL_CATEGORIES,
    UA_CHROME,
    _FEVER_ATTRACTION_RE,
    _FEVER_HEADERS,
    _FEVER_MID_RE,
    _LUMA_CATEGORY_DEFAULTS,
    _SESSION,
    _TM_NON_EVENT_RE,
    _WMO_ICON,
    _cinema_listings,
    _dice_entry,
    _dice_events_from_page,
    _fever_plan_event,
    _format_price_range,
    _luma_entry_to_event,
    _secret_direct_link,
    fetch_soup,
    fetch_text,
    guess_category,
    is_closed_show,
    map_native_genre,
    scrape_allevents_categories,
    scrape_dice_venue,
    scrape_donyc,
    scrape_eventbrite_organizer,
    scrape_fever_plan,
    scrape_jsonld,
    scrape_meetup,
    scrape_songkick_metro,
    scrape_squarespace_calendar,
    scrape_tribe_events_api,
)

PACIFIC = ZoneInfo("America/Los_Angeles")
SF_CENTER = (37.7749, -122.4194)
# Last good result per source, the fallback when a source errors. Under .cache/venues (the folder CI
# keeps between runs), so one refused request no longer empties a venue for half a day.
SF_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "venues", "sf")
os.makedirs(SF_CACHE_DIR, exist_ok=True)
SF_FEVER_PLANS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "fever_plans_sf.json")

SF_COMEDY_VENUES = (
    "punch line", "cobb's comedy", "cobbs comedy", "san jose improv", "cheaper than therapy",
    "the function", "don't tell comedy", "rooster t. feathers", "alameda comedy", "tommy t's",
    "setup comedy", "sf comedy", "comedysportz",
)

_sf_weather_cache = {"data": None, "ts": 0}


def fetch_sf_weather():
    """Current San Francisco temp + condition via Open-Meteo."""
    if _sf_weather_cache["data"] is not None and time.time() - _sf_weather_cache["ts"] < 30 * 60:
        return _sf_weather_cache["data"]
    out = None
    try:
        r = _SESSION.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": SF_CENTER[0],
                "longitude": SF_CENTER[1],
                "current": "temperature_2m,weather_code",
                "temperature_unit": "fahrenheit",
                "timezone": "America/Los_Angeles",
            },
            timeout=8,
        )
        r.raise_for_status()
        cur = r.json().get("current") or {}
        temp = cur.get("temperature_2m")
        code = cur.get("weather_code")
        icon, label = _WMO_ICON.get(code, ("🌡️", "—"))
        if temp is not None:
            out = {"temp": round(temp), "icon": icon, "label": label}
    except Exception:
        out = None
    _sf_weather_cache["data"] = out
    _sf_weather_cache["ts"] = time.time()
    return out


def _is_within_sf_horizon(e, max_days=HORIZON_DAYS):
    raw = e.get("date")
    if not raw:
        return True
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(PACIFIC)
        today = datetime.now(PACIFIC).date()
        return today <= dt.date() <= today + timedelta(days=max_days)
    except Exception:
        return True


def _near_bay_area(ev):
    lat, lng = ev.get("lat"), ev.get("lng")
    if lat is not None and lng is not None:
        return not cities.sf_outside_area(lat=lat, lng=lng)
    blob = f"{ev.get('venue') or ''} {ev.get('address') or ''} {ev.get('name') or ''}"
    return not cities.sf_outside_area(text=blob)


def _tm_best_image(imgs):
    """A Ticketmaster event's picture: a wide one at least 500px across, else the first (NYC scraper's rule)."""
    imgs = [im for im in (imgs or []) if isinstance(im, dict) and str(im.get("url") or "").startswith("http")]
    wide = next((im["url"] for im in imgs if im.get("ratio") in ("16_9", "4_3", "3_2") and (im.get("width") or 0) >= 500), None)
    return wide or (imgs[0]["url"] if imgs else None)


def _ra_flyer(imgs):
    """Resident Advisor's front flyer, else any image it lists."""
    imgs = [im for im in (imgs or []) if isinstance(im, dict) and str(im.get("filename") or "").startswith("http")]
    front = next((im["filename"] for im in imgs if (im.get("type") or "").upper() == "FLYERFRONT"), None)
    return front or (imgs[0]["filename"] if imgs else None)


def scrape_ticketmaster_sf(_url, _ua, center=SF_CENTER, state="CA", tz=None, outside=None, area_label="Bay Area"):
    """Ticketmaster Discovery API for wider SF Bay Area (45 mi radius around SF). Other cities pass
    their own center, state, timezone and outside-area test (Chicago)."""
    PACIFIC = tz or globals()["PACIFIC"]
    outside = outside or cities.sf_outside_area
    api_key = os.environ.get("TICKETMASTER_API_KEY") or "oo1qd0wzLe7WJpm61ALQuUCTMXGK7U5z"
    events = []
    seen = set()
    today = datetime.now(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
    windows = []
    for i in range(HORIZON_DAYS):
        start = max(today + timedelta(days=i), datetime.now(PACIFIC))
        end = today + timedelta(days=i + 1)
        windows.append((
            start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ))
    failures = 0
    for win_start, win_end in windows:
        try:
            batch, page = [], 0
            while True:
                resp = _SESSION.get(
                    "https://app.ticketmaster.com/discovery/v2/events.json",
                    params={
                        "apikey": api_key,
                        "latlong": f"{center[0]},{center[1]}",
                        "radius": 45,
                        "unit": "miles",
                        "size": 200,
                        "page": page,
                        "sort": "date,asc",
                        "startDateTime": win_start,
                        "endDateTime": win_end,
                    },
                    timeout=15,
                )
                if resp.status_code == 429:
                    time.sleep(1.5)
                    resp = _SESSION.get(resp.url, timeout=15)
                resp.raise_for_status()
                body = resp.json()
                batch += body.get("_embedded", {}).get("events", [])
                time.sleep(0.25)
                total = (body.get("page") or {}).get("totalElements") or 0
                page += 1
                if page * 200 >= min(total, 1000):
                    break
            for ev in batch:
                name = ev.get("name")
                if not name or is_closed_show(name) or _TM_NON_EVENT_RE.search(name):
                    continue
                status_code = (ev.get("dates", {}).get("status", {}) or {}).get("code", "").lower()
                if status_code in ("cancelled", "canceled", "postponed"):
                    continue
                start = ev.get("dates", {}).get("start", {})
                iso = start.get("dateTime")
                if not iso and start.get("localDate"):
                    try:
                        iso = datetime.fromisoformat(f"{start['localDate']}T19:00:00").replace(
                            tzinfo=PACIFIC,
                        ).astimezone(timezone.utc).isoformat()
                    except ValueError:
                        iso = None
                if not iso:
                    continue
                venues = ev.get("_embedded", {}).get("venues") or []
                vobj = venues[0] if venues else {}
                vname = vobj.get("name") or f"{area_label} Venue"
                city_name = (vobj.get("city") or {}).get("name") or ""
                state_code = (vobj.get("state") or {}).get("stateCode") or ""
                if state_code and state_code != state:
                    continue
                loc = vobj.get("location") or {}
                lat = float(loc["latitude"]) if loc.get("latitude") else None
                lng = float(loc["longitude"]) if loc.get("longitude") else None
                if lat is not None and lng is not None and outside(lat, lng):
                    continue
                venue = f"{vname} ({city_name}, {state})" if city_name and city_name.lower() not in vname.lower() else vname
                addr_line = (vobj.get("address") or {}).get("line1") or ""
                postal = vobj.get("postalCode") or ""
                address = ", ".join(p for p in (addr_line, city_name, f"{state} {postal}".strip()) if p)

                # Category & genre
                cls = (ev.get("classifications") or [{}])[0]
                seg = ((cls.get("segment") or {}).get("name") or "").lower()
                gen = ((cls.get("genre") or {}).get("name") or "").lower()
                sub = ((cls.get("subGenre") or {}).get("name") or "").lower()
                v_low = venue.lower()
                cat = "music"
                if any(cv in v_low for cv in SF_COMEDY_VENUES) or "comedy" in gen or "comedy" in sub:
                    cat = "comedy"
                elif seg == "sports":
                    cat = "sports"
                elif seg in ("arts & theatre", "arts & theater"):
                    cat = "theater"
                elif seg == "film":
                    cat = "film"
                elif seg == "miscellaneous":
                    cat = "other"

                pr = (ev.get("priceRanges") or [{}])[0]
                price = _format_price_range(pr.get("min"), pr.get("max")) if pr.get("min") else None

                key = (name.lower(), iso[:10], vname.lower())
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": name,
                    "date": iso,
                    "url": ev.get("url"),
                    "venue": venue,
                    "address": address or None,
                    "lat": lat,
                    "lng": lng,
                    "price": price,
                    "category": guess_category(name, cat, venue=venue),
                    "genre": map_native_genre(gen) or map_native_genre(sub),
                    "image": _tm_best_image(ev.get("images")),
                })
        except Exception as exc:
            failures += 1
            print(f"  [SF] Ticketmaster window {win_start} failed: {exc}")
            if failures >= 3:
                if not events:
                    raise
                break
    return events


def scrape_seatgeek_sf(_url, _ua):
    """SeatGeek Discovery API for wider SF Bay Area (45 mi radius)."""
    cid = os.environ.get("SEATGEEK_CLIENT_ID") or "MTg5NjE5MzZ8MTc3NjcwMTYxNS4yODM3MDE3"
    events = []
    seen = set()
    today = datetime.now(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
    windows = []
    for i in range(HORIZON_DAYS):
        start = max(today + timedelta(days=i), datetime.now(PACIFIC))
        windows.append((
            start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
            (today + timedelta(days=i + 1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
        ))
    failures = 0
    for win_start, win_end in windows:
        try:
            resp = _SESSION.get(
                "https://api.seatgeek.com/2/events",
                params={
                    "client_id": cid,
                    "lat": SF_CENTER[0],
                    "lon": SF_CENTER[1],
                    "range": "45mi",
                    "per_page": 200,
                    "sort": "datetime_local.asc",
                    "datetime_utc.gte": win_start,
                    "datetime_utc.lt": win_end,
                },
                timeout=15,
            )
            resp.raise_for_status()
            batch = resp.json().get("events", [])
            time.sleep(0.2)
            for ev in batch:
                title = ev.get("title")
                iso = ev.get("datetime_utc")
                if not title or not iso or is_closed_show(title):
                    continue
                status = (ev.get("status") or "").lower()
                if status in ("cancelled", "canceled", "postponed"):
                    continue
                if not iso.endswith("Z") and "+" not in iso:
                    iso = iso + "Z"
                v_obj = ev.get("venue") or {}
                vname = v_obj.get("name") or "Bay Area Venue"
                city = v_obj.get("city") or ""
                state = v_obj.get("state") or ""
                if state and state != "CA":
                    continue
                v_loc = v_obj.get("location") or {}
                lat, lng = v_loc.get("lat"), v_loc.get("lon")
                if lat is not None and lng is not None and cities.sf_outside_area(lat, lng):
                    continue
                venue = f"{vname} ({city}, {state})" if city and city.lower() not in vname.lower() else vname
                stats = ev.get("stats") or {}
                price = _format_price_range(stats.get("lowest_price"), stats.get("highest_price")) if stats.get("lowest_price") else None

                tax_names = [t.get("name", "").lower() for t in ev.get("taxonomies", [])]
                ev_type = (ev.get("type") or "").lower()
                all_tags = set(tax_names + [ev_type])
                cat = "music"
                v_low = venue.lower()
                if any(cv in v_low for cv in SF_COMEDY_VENUES) or any(cv in v_low for cv in COMEDY_VENUES):
                    cat = "comedy"
                elif any(s in all_tags for s in ["comedy", "comedy_club"]):
                    cat = "comedy"
                elif any(s in all_tags for s in ["theater", "broadway", "musical", "play"]):
                    cat = "theater"
                elif any(s in all_tags for s in ["sports", "nba", "mlb", "nhl", "nfl", "soccer", "basketball", "baseball", "hockey"]):
                    cat = "sports"

                key = (title.lower(), iso[:10])
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title,
                    "date": iso,
                    "url": ev.get("url"),
                    "venue": venue,
                    "address": v_obj.get("address") or None,
                    "lat": lat,
                    "lng": lng,
                    "price": price,
                    "category": guess_category(title, cat, venue=venue),
                    "genre": next((g for p in ev.get("performers") or [] for gn in (p.get("genres") or []) for g in [map_native_genre(gn.get("name"))] if g), None),
                })
        except Exception as exc:
            failures += 1
            print(f"  [SF] SeatGeek window {win_start} failed: {exc}")
            if failures >= 3:
                if not events:
                    raise
                break
    return events


def scrape_resident_advisor_sf(_url, ua, area_id=218, area_path="us/sanfrancisco", tz=None, area_label="SF Bay Area"):
    """Resident Advisor GraphQL API — SF Bay Area (area 218); Chicago is area 17."""
    PACIFIC = tz or globals()["PACIFIC"]
    now = datetime.now(timezone.utc)
    today_str = now.strftime("%Y-%m-%dT00:00:00.000Z")
    month_str = (now + timedelta(days=HORIZON_DAYS)).strftime("%Y-%m-%dT23:59:59.999Z")

    query = """
    query GetEvents($pageSize: Int, $page: Int, $filters: FilterInputDtoInput) {
      eventListings(pageSize: $pageSize, page: $page, filters: $filters) {
        totalResults
        data {
          event {
            id
            title
            startTime
            cost
            contentUrl
            images {
              filename
              type
            }
            venue {
              id
              name
              address
              website
              contentUrl
              location {
                latitude
                longitude
              }
            }
          }
        }
      }
    }
    """
    headers = {
        "User-Agent": ua or UA_CHROME,
        "Content-Type": "application/json",
        "Referer": f"https://ra.co/events/{area_path}",
    }
    events = []
    seen = set()
    for page in range(1, 8):
        try:
            r = _SESSION.post(
                "https://ra.co/graphql",
                json={
                    "query": query,
                    "variables": {
                        "pageSize": 100,
                        "page": page,
                        "filters": {
                            "areas": {"eq": area_id},
                            "listingDate": {"gte": today_str, "lte": month_str},
                        },
                    },
                },
                headers=headers,
                timeout=15,
            )
            r.raise_for_status()
            items = (r.json().get("data", {}).get("eventListings") or {}).get("data") or []
            if not items:
                break
            for item in items:
                ev = item.get("event") or {}
                title = (ev.get("title") or "").strip()
                raw_dt = ev.get("startTime")
                if not title or not raw_dt:
                    continue
                try:
                    dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=PACIFIC)
                    dt_utc = dt.astimezone(timezone.utc)
                except ValueError:
                    continue
                if dt_utc < now - timedelta(hours=4):
                    continue
                v = ev.get("venue") or {}
                vname = (v.get("name") or f"TBA ({area_label})").strip()
                vaddr = (v.get("address") or "").strip()
                vloc = v.get("location") or {}
                lat, lng = vloc.get("latitude"), vloc.get("longitude")
                ev_url = f"https://ra.co{ev['contentUrl']}" if ev.get("contentUrl") else f"https://ra.co/events/{area_path}"
                cost = (ev.get("cost") or "").strip()
                price = f"${cost}" if cost and cost.replace(".", "", 1).isdigit() else (cost or None)
                key = (title.lower(), dt_utc.date().isoformat(), vname.lower())
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title,
                    "date": dt_utc.isoformat(),
                    "image": _ra_flyer(ev.get("images")),
                    "url": ev_url,
                    "venue": vname,
                    "address": vaddr or None,
                    "lat": lat,
                    "lng": lng,
                    "price": price,
                    "category": guess_category(title, "nightlife", venue=vname),
                    "genre": "electronic",
                })
            if len(items) < 100:
                break
        except Exception:
            break
    return events


DICE_SF_BASE = "https://dice.fm/browse/san-francisco"


def scrape_dice_sf(_url, ua, base=None):
    """Dice.fm — San Francisco Bay Area gigs, DJ sets, parties, comedy, film, talks (base: another
    city's browse page, e.g. https://dice.fm/browse/chicago)."""
    DICE_SF_BASE = base or globals()["DICE_SF_BASE"]
    events = []
    seen = set()
    suffixes = list(DICE_NYC_FILTERS) + nyc_scrapers._dice_genre_suffixes(ua, DICE_SF_BASE)

    def _fetch(suffix):
        try:
            return suffix, _dice_events_from_page(DICE_SF_BASE + suffix, ua)
        except Exception:
            return suffix, []

    with ThreadPoolExecutor(max_workers=4) as ex:
        pages = list(ex.map(_fetch, suffixes))
    for suffix, raw_events in pages:
        for ev in raw_events:
            default_cat = "comedy" if "comedy" in suffix else "film" if "film" in suffix else "theater" if "theatre" in suffix else "music"
            entry = _dice_entry(ev, default_cat, DICE_SF_BASE + suffix)
            if not entry:
                continue
            key = (entry["name"].lower(), entry["date"][:10])
            if key in seen:
                continue
            seen.add(key)
            events.append(entry)
    return events


def scrape_dothebay_calendar(_url, ua):
    """DoTheBay (DoStuff Media) day-by-day Bay Area calendar."""
    now = datetime.now(PACIFIC)
    jobs = []
    for i in range(min(HORIZON_DAYS, 30)):
        d = now.date() + timedelta(days=i)
        jobs.append((f"https://dothebay.com/events/{d.year}/{d.month:02d}/{d.day:02d}", 12 if i < 10 else 6))

    def day(job):
        base, max_pages = job
        out = []
        for page in range(1, max_pages + 1):
            time.sleep(0.25)
            try:
                got = scrape_donyc(base if page == 1 else f"{base}?page={page}", ua)
            except Exception:
                break
            if not got:
                break
            for e in got:
                # Replace NYC google search fallback if present
                if e.get("url") and "google.com/search" in e["url"] and "+NYC" in e["url"]:
                    e["url"] = e["url"].replace("+NYC", "+San+Francisco+Bay+Area")
                e["category"] = guess_category(e.get("name") or "", e.get("category") or "other", venue=e.get("venue") or "")
            out.extend(got)
        return out

    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for day_events in ex.map(day, jobs):
            for e in day_events:
                if is_blocked_aggregator_url(e.get("url")):
                    continue  # drop dothebay.com and google.com/search fallbacks
                key = (e["name"].lower(), (e.get("date") or "")[:10], (e.get("venue") or "").lower())
                if key not in seen:
                    seen.add(key)
                    events.append(e)
    return resolve_lead_events(events, ua=ua, max_fetches=120)


# Bay Area Luma calendars to follow in full (the discover feeds show only a few events from each).
# Seeded from the calendars behind the SF discover feeds; each run adds the ones it sees (cached).
SF_LUMA_CALENDAR_SEEDS = {
    "cal-7e3UHJX4UgCZaoW": "Local Economy",
    "cal-BIfGjPFqLuLbZvX": "the MADE (museum of art and digital entertainment)",
    "cal-ahTi4ptrN9WCYkg": "The Commons",
    "cal-CYgpstO2UA4ovjU": "The BEAM Oakland | Community Build Shop",
    "cal-LdMpZ7SFIO6K53P": "Big Wonder Makerspace",
    "cal-GxGNsMwfrZt4srK": "Unbound Events",
    "cal-zru4MrFN9EIpQYa": "Events at sansaar books",
    "cal-K90gabJgEaDAtD0": "Book Society",
    "cal-gb38HjVUndfwrwb": "HD Calendar",
    "cal-nEadwydI4iA6HWj": "HeartLab Public Event Calendar",
    "cal-PTQHoOpRUQ67d7U": "Interact Studio",
    "cal-szaIBImT4eqAL9x": "SF Dharma Collective",
    "cal-6dedYvKU7wCSXJH": "Victory Hall & Parlor",
    "cal-iAWXxOdAElq6gBV": "Early Burdz",
    "cal-VXo0DPYimqi2ZJb": "Knitters in the Wild",
    "cal-tmZVAT6bkyIXJMn": "The Downbeat",
    "cal-rxsxtgx1YJeF4tV": "Trellis Hosted Events",
    "cal-grB1VLiXTiTmcF7": "The Social House Calendar",
    "cal-UIMZwzLquNDI2DB": "Open Circuit SF",
    "cal-bqAGiRcc3VT4oYW": "SudoRoom",
    "cal-X2lD0GmFtSn9cSU": "Shor Community",
    "cal-XcIP6a0xjvfCbe2": "Vibe House",
    "cal-9xlm8rlcNcsBdxW": "The Love Potion Library",  # Castro bookstore/wine bar; its site embeds this calendar
}
SF_LUMA_CALENDARS_CACHE_PATH = os.path.join(nyc_scrapers.CACHE_DIR, "luma_calendars_sf.json")  # kept between CI runs
SF_LUMA_MAX_CALENDARS = 120
_SF_LUMA_SEEN = {}


def _remember_sf_luma_calendar(cal):
    cal = cal or {}
    api_id, name = cal.get("api_id") or "", (cal.get("name") or "").strip()
    if api_id.startswith("cal-") and name and name.lower() != "personal":
        _SF_LUMA_SEEN[api_id] = name


def _load_sf_luma_calendars():
    cals = dict(SF_LUMA_CALENDAR_SEEDS)
    try:
        with open(SF_LUMA_CALENDARS_CACHE_PATH, encoding="utf-8") as f:
            cals.update(json.load(f).get("calendars") or {})
    except (OSError, ValueError):
        pass
    return cals


def _save_sf_luma_calendars(cals):
    try:
        os.makedirs(os.path.dirname(SF_LUMA_CALENDARS_CACHE_PATH), exist_ok=True)
        with open(SF_LUMA_CALENDARS_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"calendars": cals}, f)
    except OSError:
        pass


def scrape_luma_calendars_sf(_url, ua):
    """Every upcoming Bay Area event of the Luma calendars we follow: the seeds plus calendars the
    discover feeds showed this run or earlier ones (cached), the most recently seen first."""
    headers = {"User-Agent": ua or UA_CHROME, "Accept": "application/json"}
    cals = _load_sf_luma_calendars()
    cals.update(_SF_LUMA_SEEN)
    order = list(SF_LUMA_CALENDAR_SEEDS) + [c for c in reversed(list(cals)) if c not in SF_LUMA_CALENDAR_SEEDS]
    now = datetime.now(timezone.utc)

    def fetch(cal_id):
        try:
            r = _SESSION.get("https://api.lu.ma/calendar/get-items",
                             params={"calendar_api_id": cal_id, "period": "future", "pagination_limit": 50},
                             headers=headers, timeout=15)
            r.raise_for_status()
            return r.json().get("entries") or []
        except Exception:
            return []

    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for entries in ex.map(fetch, order[:SF_LUMA_MAX_CALENDARS]):
            cal_events = []
            for entry in entries:
                ev = _luma_entry_to_event(entry, now)
                # Only events with a Bay Area pin: a calendar's online or out-of-town events stay out
                if (not ev or ev.get("lat") is None or not _near_bay_area(ev) or not _is_within_sf_horizon(ev)
                        or re.match(r"\s*private event\b", ev["name"], re.I)):
                    continue
                key = (ev["name"].lower(), ev["date"][:16])
                if key not in seen:
                    seen.add(key)
                    cal_events.append(ev)
            if cal_events and sum(e["category"] == "tech" for e in cal_events) * 2 >= len(cal_events):
                for e in cal_events:
                    if e["category"] in ("community", "other"):
                        e["category"] = "tech"
            events.extend(cal_events)
    # keep the cache bounded: seeds + the most recent calendars
    keep = dict(list(cals.items())[-400:])
    _save_sf_luma_calendars(keep)
    return events


def scrape_luma_sf(_url, ua, place_id="discplace-BDj7GNbGlsF7Cka", center=SF_CENTER, near=None):
    """Luma curated SF Discover place + coordinate-based Bay Area category feeds (other cities pass
    their own Luma place, center and in-area test)."""
    _near_bay_area = near or globals()["_near_bay_area"]
    SF_CENTER = center
    # only the SF feed feeds the followed Bay Area calendars
    _remember_sf_luma_calendar = globals()["_remember_sf_luma_calendar"] if near is None else (lambda _cal: None)
    api_url = f"https://api.lu.ma/discover/get-paginated-events?discover_place_api_id={place_id}"
    headers = {"User-Agent": ua or UA_CHROME, "Accept": "application/json"}
    events = []
    seen = set()
    tech_urls = set()
    now = datetime.now(timezone.utc)

    cursor = None
    for _ in range(10):
        req_url = api_url + (f"&pagination_cursor={cursor}" if cursor else "")
        try:
            resp = _SESSION.get(req_url, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            break
        for entry in data.get("entries") or []:
            ev = _luma_entry_to_event(entry, now)
            if not ev or not _near_bay_area(ev):
                continue
            key = (ev["name"].lower(), ev["date"][:10])
            if key in seen:
                continue
            seen.add(key)
            _remember_sf_luma_calendar(entry.get("calendar"))
            events.append(ev)
        if not data.get("has_more") or not data.get("next_cursor"):
            break
        cursor = data.get("next_cursor")

    for cat_id in LUMA_LOCAL_CATEGORIES:
        cursor = None
        for _ in range(5):
            q = (f"https://api.lu.ma/discover/get-paginated-events?latitude={SF_CENTER[0]}"
                 f"&longitude={SF_CENTER[1]}&pagination_limit=50&discover_category_api_id={cat_id}")
            if cursor:
                q += f"&pagination_cursor={cursor}"
            try:
                data = _SESSION.get(q, headers=headers, timeout=15).json()
            except Exception:
                break
            for entry in data.get("entries") or []:
                ev = _luma_entry_to_event(entry, now, _LUMA_CATEGORY_DEFAULTS.get(cat_id, "community"))
                if ev and cat_id in ("cat-tech", "cat-ai", "cat-crypto"):
                    tech_urls.add(ev["url"])
                if not ev or not _near_bay_area(ev) or re.match(r"\s*private event\b", ev["name"], re.I):
                    continue
                key = (ev["name"].lower(), ev["date"][:10])
                if key in seen:
                    continue
                seen.add(key)
                _remember_sf_luma_calendar(entry.get("calendar"))
                events.append(ev)
            if not data.get("has_more") or not data.get("next_cursor"):
                break
            cursor = data.get("next_cursor")

    for ev in events:
        if ev.get("category") in ("community", "other") and ev.get("url") in tech_urls:
            ev["category"] = "tech"
    return events


def scrape_19hz_bay_area(url, ua):
    """19hz.info Bay Area electronic music, rave, house, techno, and club calendar."""
    resp = _SESSION.get(url or "https://19hz.info/eventlisting_BayArea.php", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    events = []
    seen = set()

    for tr in soup.select("table tr"):
        tds = tr.find_all("td")
        if len(tds) < 4:
            continue
        date_cell = tds[-1].get_text(strip=True)
        m_date = re.match(r"(\d{4})/(\d{2})/(\d{2})", date_cell)
        if not m_date:
            continue
        yr, mo, dy = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))

        # Parse start time from td[0], e.g. "Tue: Dec 8 (8pm-12am)" or "(9:30pm)"
        t0 = tds[0].get_text(" ", strip=True)
        hour, minute = 21, 0
        m_time = re.search(r"\((\d{1,2})(?::(\d{2}))?\s*(am|pm)", t0, re.I)
        if m_time:
            h = int(m_time.group(1))
            minute = int(m_time.group(2) or 0)
            ampm = m_time.group(3).lower()
            if ampm == "pm" and h != 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0
            hour = h
        try:
            dt = datetime(yr, mo, dy, hour, minute, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6) or dt > horizon:
            continue

        # td[1]: "Event Name @ Venue (City)" with link
        ev_td = tds[1]
        a = ev_td.find("a", href=True)
        if not a:
            continue
        ev_url = a["href"].strip()
        if is_blocked_aggregator_url(ev_url):
            continue
        full_text = ev_td.get_text(" ", strip=True)
        if " @ " in full_text:
            title, venue_part = full_text.split(" @ ", 1)
        else:
            title, venue_part = full_text, "SF Bay Area"
        title = title.strip()
        # Keep only "Venue Name (City)" — drop any trailing genre/price text if present
        m_vp = re.match(r"^([^(\n]+(?:\([^)]*\))?)", venue_part.strip())
        venue = (m_vp.group(1) if m_vp else venue_part).strip()
        if not title:
            continue

        # Price from td[3]
        raw_price = tds[3].get_text(" | ", strip=True)
        price = None
        if raw_price:
            p0 = raw_price.split("|")[0].strip()
            if p0 and p0.lower() not in ("21+", "18+", "all ages", "tba", "tbd"):
                price = p0[:32]

        key = (title.lower(), dt.date().isoformat(), venue.lower())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue[:100],
            "price": price,
            "category": "nightlife",
            "genre": "electronic",
        })
    return resolve_lead_events(events, ua=ua, max_fetches=80)


def scrape_funcheap_sf(_url, ua):
    """Funcheap SF (sf.funcheap.com) — free & cheap events across the Bay Area (next 14 days)."""
    now = datetime.now(PACIFIC)
    events = []
    seen = set()

    def fetch_day(offset):
        d = now.date() + timedelta(days=offset)
        page_url = f"https://sf.funcheap.com/{d.year}/{d.month:02d}/{d.day:02d}/"
        try:
            r = _SESSION.get(page_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if r.status_code != 200:
                return []
        except Exception:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        day_out = []
        for box in soup.select("div.tanbox"):
            title_a = box.select_one("span.title a, .title a, a")
            if not title_a or not title_a.get("href"):
                continue
            title = title_a.get_text(" ", strip=True)
            href = title_a["href"].strip()
            if not title or len(title) < 4 or "funcheap.com/city-guide" in href:
                continue
            text = box.get_text(" ", strip=True)

            # Parse start time like "7:00 pm" or "11:30 am"
            hour, minute = 12, 0
            time_unknown = True
            m_t = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)\b", text, re.I)
            if m_t:
                h = int(m_t.group(1))
                minute = int(m_t.group(2))
                ampm = m_t.group(3).lower()
                if ampm == "pm" and h != 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                hour = h
                time_unknown = False
            dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=PACIFIC).astimezone(timezone.utc)

            # Parse cost
            price = None
            m_cost = re.search(r"Cost:\s*([^\n|]+?)(?:\s*\*|\s{2,}|$)", text, re.I)
            if m_cost:
                c = m_cost.group(1).strip()
                if c.lower().startswith("free"):
                    price = "Free"
                elif "$" in c:
                    price = c[:24]
            elif "free" in title.lower():
                price = "Free"

            # Venue / area hint (stop cleanly before sentence prose)
            venue = ""
            m_loc = re.search(r"\|\s*([A-Z][A-Za-z0-9 '&.\-]{2,36}(?:SF|San Francisco|Oakland|Berkeley|San Jose|Marin|Alameda|Palo Alto))", text)
            if m_loc:
                venue = m_loc.group(1).strip()
            if not venue:
                m_at = re.search(r"\bat\s+([A-Z][A-Za-z0-9 '&.\-]{2,36}?)(?:\s+(?:in|on|for|with|every|this|free|the\s+san|get\s+ready)\b|[.,!|]|$)", title, re.I)
                venue = m_at.group(1).strip() if m_at else "SF Bay Area"

            entry = {
                "name": title[:120],
                "date": dt.isoformat(),
                "url": href,
                "venue": venue,
                "price": price,
                "category": guess_category(title, "community", venue=venue),
            }
            if time_unknown:
                entry["_time_unknown"] = True
            day_out.append(entry)
        return day_out

    with ThreadPoolExecutor(max_workers=4) as ex:
        for batch in ex.map(fetch_day, range(21)):
            for e in batch:
                key = (e["name"].lower(), e["date"][:10])
                if key not in seen:
                    seen.add(key)
                    events.append(e)
    # Follow each Funcheap post to its actual event/venue URL and verify/enrich directly (0 funcheap.com links).
    return resolve_lead_events(events, ua=ua, max_fetches=650)


def scrape_alamo_sf(url, ua):
    """Alamo Drafthouse SF (New Mission) — Movie Parties, Q&As, special events & repertory cinema."""
    u = url or "https://drafthouse.com/s/mother/v2/schedule/market/sf"
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    try:
        resp = _SESSION.get(u, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return []
        data = resp.json().get("data") or {}
        p_map = {}
        for p in data.get("presentations", []):
            slug = p.get("slug")
            title = p.get("show", {}).get("title") if isinstance(p.get("show"), dict) else p.get("title")
            if not slug or not title:
                continue
            attrs = p.get("presentationAttributeSlugs") or []
            et = p.get("eventType")
            et_title = et.get("title") if isinstance(et, dict) else ""
            is_special = bool(et or p.get("event") or ("alamo-exclusive" in attrs) or ("first-run" not in attrs))
            if is_special and et_title and et_title.lower() not in title.lower() and et_title.lower() != "special event":
                title = f"{title} ({et_title})"
            show = p.get("show") if isinstance(p.get("show"), dict) else {}
            image = ((show.get("landscapeHeroImage") or {}).get("uri")
                     or (show.get("portraitHeroImage") or {}).get("uri") or "")
            p_map[slug] = (title, is_special, image if image.startswith("http") else "")
        c_map = {}
        for m in (data.get("market") or []):
            for c in m.get("cinemas", []):
                c_id = c.get("id")
                c_name = f"Alamo Drafthouse ({c.get('name')})"
                c_addr = f"{c.get('street1', '')}, {c.get('city', '')}, {c.get('state', '')} {c.get('postalCode', '')}".strip(", ")
                c_map[c_id] = (c_name, c_addr)
        regular_rows = {}
        for s in data.get("sessions", []):
            p_slug = s.get("presentationSlug")
            c_id = s.get("cinemaId")
            show_time = s.get("showTimeClt")
            if not p_slug or not c_id or not show_time or p_slug not in p_map:
                continue
            title, is_special, image = p_map[p_slug]
            c_info = c_map.get(c_id) or ("Alamo Drafthouse New Mission", "2550 Mission St, San Francisco, CA 94110")
            try:
                local = datetime.fromisoformat(show_time).replace(tzinfo=PACIFIC)
            except ValueError:
                continue
            if not is_special:
                regular_rows.setdefault(c_info, []).append({
                    "title": title, "dt": local, "regular": True, "image": image,
                    "url": f"https://drafthouse.com/sf/show/{p_slug}?cinemaId={c_id}",
                })
                continue
            dt = local.astimezone(timezone.utc)
            if dt < now:
                continue
            k = (title.lower(), dt.isoformat(), c_id)
            if k not in seen:
                seen.add(k)
                events.append({
                    "name": title[:90],
                    "date": dt.isoformat(),
                    "url": f"https://drafthouse.com/sf/show/{p_slug}?cinemaId={c_id}",
                    "venue": c_info[0],
                    "address": c_info[1],
                    "price": None,
                    "category": "film",
                    **({"image": image} if image else {}),
                })
        for (c_name, c_addr), rows in regular_rows.items():
            events.extend(_cinema_listings(rows, c_name, c_addr))
    except Exception:
        pass
    return events


def scrape_secret_sf(url, ua):
    """Secret San Francisco lead scraper -> Fever & schema.org Event pages."""
    links, fever, articles = [], {}, []
    try:
        resp = _SESSION.get("https://secretsanfrancisco.com/feed/", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        resp.raise_for_status()
        for item in BeautifulSoup(resp.content, "html.parser").find_all("item")[:10]:
            enc = item.find("content:encoded")
            if enc:
                links.extend(a["href"] for a in BeautifulSoup(enc.text, "html.parser").find_all("a", href=True))
            guid = item.find("guid")
            post = guid.get_text(strip=True) if guid else ""
            if post.startswith("https://secretsanfrancisco.com/"):
                articles.append(post)
    except Exception:
        pass
    for article in list(dict.fromkeys(articles))[:6]:
        try:
            links.extend(a["href"] for a in fetch_soup(article, ua).find_all("a", href=True))
        except Exception:
            continue
    others = []
    for href in links:
        href = (href or "").split("#")[0]
        hit = _FEVER_MID_RE.match(href)
        if hit:
            fever.setdefault(hit.group(1), f"https://feverup.com/m/{hit.group(1)}")
        elif "feverup.com" not in href:
            direct = _secret_direct_link([href])
            if direct and direct not in others:
                others.append(direct)
    events = []
    for plan_url in list(fever.values())[:25]:
        try:
            events.extend([e for e in scrape_fever_plan(plan_url, ua) if _near_bay_area(e)])
        except Exception:
            continue
    for page in others[:15]:
        try:
            events.extend([e for e in scrape_jsonld(page, ua)[:5] if _near_bay_area(e)])
        except Exception:
            continue
    return events


# AllEvents' Bay Area topic pages. Not a feed of the page (AllEvents links are blocked here and its
# dates are often wrong): scripts/discover_venues.py --allevents reads it to find venues whose own
# calendars we don't scrape yet.
ALLEVENTS_SF_CITIES = ("san%20francisco", "oakland", "san%20jose", "berkeley")
ALLEVENTS_SF_TOPICS = (("all", "community"), ("music", "music"), ("comedy", "comedy"), ("parties", "clubbing"),
                       ("art", "art"), ("theatre", "theater"), ("food-drinks", "food"), ("workshops", "community"),
                       ("books", "books"), ("film", "film"), ("gaming", "gaming"), ("community", "community"),
                       ("kids", "family"), ("dance", "dance"), ("festivals", "community"), ("free", "community"))
ALLEVENTS_SF_PAGES = tuple((f"{c}/{t}", cat) for c in ALLEVENTS_SF_CITIES for t, cat in ALLEVENTS_SF_TOPICS)


def scrape_allevents_sf(url, ua, pages=2):
    """AllEvents.in Bay Area topic pages (San Francisco, Oakland, San Jose, Berkeley), for venue discovery."""
    return scrape_allevents_categories(url, ua, pages=pages, category_pages=ALLEVENTS_SF_PAGES)


# ---------------------------------------------------------------------------
# Direct Bay Area venue scrapers (TicketWeb WP, SeeTickets WP, Rockhouse,
# AEG/AXS, flexible Pacific JSON-LD, Bottom of the Hill RSS, Roxie Calendar)
# ---------------------------------------------------------------------------

def _parse_pacific_time(text, default_hour=20, default_min=0):
    """Extract a show time (preferring 'Show:' over 'Doors:') from venue card text."""
    if not text:
        return default_hour, default_min, True
    m = re.search(r"show(?:\s+at)?[:\s]+(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text, re.I)
    if not m:
        m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.I)
    if not m:
        return default_hour, default_min, True
    h = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = m.group(3).lower()
    if ampm == "pm" and h != 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    return h, minute, False


def _time_element_start(card, day):
    """(hour, minute) from a card's own <time datetime="2026-12-17T18:00:00-08:00">, or None. The Exploratorium
    prints "6 - 10pm" across two such elements, so the text alone only offers the 10pm end. Counts only with a
    clock time, a real UTC offset, and the same date as the card's text."""
    for el in card.select("time[datetime]"):
        stamp = (el.get("datetime") or "").strip()
        if not re.match(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d.*[+-]\d\d:?\d\d$", stamp):
            continue
        try:
            local = datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", stamp)).astimezone(PACIFIC)
        except ValueError:
            continue
        if local.date() == day and (local.hour or local.minute):
            return local.hour, local.minute
    return None


def _infer_year(month, day, ref_date=None):
    ref = ref_date or datetime.now(PACIFIC).date()
    yr = ref.year
    try:
        cand = datetime(yr, month, day).date()
    except ValueError:
        return yr
    if cand < ref - timedelta(days=30):
        yr += 1
    return yr


def _extract_price(text):
    if not text:
        return None
    if re.search(r"\bfree\b", text, re.I):
        return "Free"
    m = re.search(r"\$\d+(?:\.\d{2})?(?:\s*[-–to]+\s*\$\d+(?:\.\d{2})?)?", text)
    return m.group(0).strip() if m else None


def scrape_tw_plugin_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music"):
    """WordPress TicketWeb plugin (.tw-section): Brick & Mortar, August Hall, Neck of the Woods, Bimbo's, New Parish, Crybaby."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".tw-section"):
        text = card.get_text(" ", strip=True)
        # Date like "12.8" or "Dec 8" or "December 13" or "12/08/2026"
        date_el = card.select_one(".tw-date-time, .tw-event-date")
        dtxt = date_el.get_text(" ", strip=True) if date_el else text
        yr = mo = dy = None
        for cand_txt in (dtxt, text):
            m_num = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", cand_txt)
            if m_num:
                mo, dy = int(m_num.group(1)), int(m_num.group(2))
                yr = int(m_num.group(3)) if m_num.group(3) else _infer_year(mo, dy)
                if yr < 100:
                    yr += 2000
                break
            m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?\b", cand_txt, re.I)
            if m_mon:
                mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
                dy = int(m_mon.group(2))
                yr = int(m_mon.group(3)) if m_mon.group(3) else _infer_year(mo, dy)
                break
        if not (yr and mo and dy):
            continue
        h, mi, _ = _parse_pacific_time(text)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue

        name_el = card.select_one(".tw-name a, .tw-name, .tw-event-name-container a")
        title = name_el.get_text(" ", strip=True) if name_el else ""
        if not title:
            continue
        href = None
        if name_el and name_el.name == "a" and name_el.get("href"):
            href = name_el["href"]
        else:
            a = card.select_one("a[href*='ticketweb'], .tw-name a, a[href]")
            href = a["href"] if a else url
        ev_url = urljoin(url, href)
        price = _extract_price(text)

        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": price,
            "category": guess_category(title, category, venue=venue or ""),
        })
    return events


def scrape_seetickets_wp_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music"):
    """WordPress SeeTickets plugin (.seetickets-list-event-container): The Chapel, Great American Music Hall."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".seetickets-list-event-container"):
        text = card.get_text(" ", strip=True)
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = int(m_mon.group(3)) if m_mon.group(3) else _infer_year(mo, dy)
        h, mi, _ = _parse_pacific_time(text)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        title_el = card.select_one(".event-title a, .event-title, p.fs-18 a, a[href*='seetickets']")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            for a in card.find_all("a", href=True):
                t = a.get_text(" ", strip=True)
                if t and len(t) > 2 and t.lower() not in ("buy tickets", "more info", "share event", "tickets"):
                    title = t
                    title_el = a
                    break
        if not title:
            continue
        href = title_el.get("href") if (title_el and title_el.name == "a") else None
        if not href:
            a = card.find("a", href=True)
            href = a["href"] if a else url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": urljoin(url, href),
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": _extract_price(text),
            "category": guess_category(title, category, venue=venue or ""),
        })
    return events


def scrape_rhp_events_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music"):
    """Rockhouse Partners WordPress plugin (.rhpSingleEvent): The Catalyst, Sweetwater Music Hall."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".rhpSingleEvent"):
        text = card.get_text(" ", strip=True)
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = int(m_mon.group(3)) if m_mon.group(3) else _infer_year(mo, dy)
        h, mi, _ = _parse_pacific_time(text)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        a = card.select_one("a.url, h2 a, .eventTitle a")
        title = (a.get("title") or a.get_text(" ", strip=True)) if a else ""
        if not title:
            continue
        ev_url = urljoin(url, a["href"]) if (a and a.get("href")) else url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": _extract_price(text),
            "category": guess_category(title, category, venue=venue or ""),
        })
    return events


def scrape_aeg_axs_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music"):
    """AEG / AXS venue listing (.entry.clearfix): The Warfield."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".entry.clearfix"):
        text = card.get_text(" ", strip=True)
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s*(\d{4})\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = int(m_mon.group(3))
        h, mi, _ = _parse_pacific_time(text)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        a = card.select_one("h3 a, .title a")
        title = a.get_text(" ", strip=True) if a else ""
        if not title:
            continue
        ev_url = urljoin(url, a["href"]) if (a and a.get("href")) else url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": _extract_price(text),
            "category": guess_category(title, category, venue=venue or ""),
        })
    return events


def scrape_jsonld_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music", tz=None):
    """Flexible JSON-LD Event scraper supporting Pacific naive dates and human formats ('Dec 12, 2026'): Cornerstone, Felton.
    tz: zone for times without an offset (Pacific by default)."""
    PACIFIC = tz or globals()["PACIFIC"]
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            raw = json.loads(sc.string or "")
        except Exception:
            continue
        items = raw if isinstance(raw, list) else raw.get("@graph", [raw])
        # An ItemList of events (a Humanitix collection page) holds each event under itemListElement[].item
        items = [el.get("item") if isinstance(el, dict) and isinstance(el.get("item"), dict) else el
                 for it in items
                 for el in ((it.get("itemListElement") or []) if isinstance(it, dict) and it.get("@type") == "ItemList" else [it])]
        for it in items:
            if not isinstance(it, dict):
                continue
            t = str(it.get("@type") or "")
            if "Event" not in t:
                continue
            if re.search(r"(?:Cancell?ed|Postponed)$", str(it.get("eventStatus") or "")):
                continue
            name = html.unescape((it.get("name") or "").strip())
            sd = (it.get("startDate") or "").strip()
            if not name or not sd:
                continue
            dt = None
            time_unknown = False
            try:
                parsed = datetime.fromisoformat(sd.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=PACIFIC)
                dt = parsed.astimezone(timezone.utc)
                if len(sd) <= 10:
                    time_unknown = True
            except ValueError:
                for fmt in ("%b %d, %Y", "%B %d, %Y", "%m/%d/%Y"):
                    try:
                        parsed = datetime.strptime(sd, fmt).replace(hour=20, tzinfo=PACIFIC)
                        dt = parsed.astimezone(timezone.utc)
                        time_unknown = True
                        break
                    except ValueError:
                        continue
            if not dt or dt < now - timedelta(hours=6):
                continue
            ev_url = urljoin(url, it.get("url") or url)
            offers = it.get("offers")
            price = None
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if isinstance(offers, dict) and offers.get("price") is not None:
                p = str(offers["price"]).strip()
                price = "Free" if p in ("0", "0.00") else (f"${p}" if p.replace(".", "", 1).isdigit() else p)
            key = (name.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            entry = {
                "name": name[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue or "",
                "address": address,
                "lat": lat,
                "lng": lng,
                "price": price,
                "category": guess_category(name, category, venue=venue or ""),
            }
            if time_unknown:
                entry["_time_unknown"] = True
            events.append(entry)
    return events


def scrape_bottom_of_the_hill(url, ua):
    """Bottom of the Hill direct RSS feed (bottomofthehill.com/RSS.xml)."""
    resp = _SESSION.get(url or "https://www.bottomofthehill.com/RSS.xml", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for item in root.findall(".//item"):
        raw_title = (item.findtext("title") or "").strip()
        desc = (item.findtext("description") or "").strip()
        link = (item.findtext("link") or "https://www.bottomofthehill.com/calendar.html").strip()
        blob = f"{raw_title} {desc}"
        yr = mo = dy = None
        # Title format: "2026  12/27  :  Local band showcase ..."
        m_ymd = re.search(r"\b(20\d{2})\s+(\d{1,2})/(\d{1,2})\b", raw_title)
        if m_ymd:
            yr, mo, dy = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        else:
            m_date = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s*(\d{4})\b", blob, re.I)
            if m_date:
                mo = datetime.strptime(m_date.group(1)[:3].title(), "%b").month
                dy = int(m_date.group(2))
                yr = int(m_date.group(3))
        if not (yr and mo and dy):
            continue
        h, mi, _ = _parse_pacific_time(blob, default_hour=20, default_min=30)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        title = re.sub(r"^\s*20\d{2}\s+\d{1,2}/\d{1,2}\s*:\s*", "", raw_title).strip() or raw_title
        title = re.sub(r"\s*-----.*$", "", title).strip() or title
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": link,
            "venue": "Bottom of the Hill",
            "address": "1233 17th St, San Francisco, CA 94107",
            "lat": 37.7650,
            "lng": -122.3964,
            "price": _extract_price(blob),
            "category": "music",
        })
    return events


def scrape_roxie_theater(url, ua):
    """Roxie Theater (Mission District indie/repertory cinema) direct calendar."""
    resp = _SESSION.get(url or "https://roxie.com/calendar/", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now_pt = datetime.now(PACIFIC)
    now_utc = datetime.now(timezone.utc)
    # Detect displayed month/year from calendar heading
    mo, yr = now_pt.month, now_pt.year
    hdr = soup.select_one("h1, h2, .calendar-month, .month-title")
    if hdr:
        m = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})\b", hdr.get_text(" ", strip=True), re.I)
        if m:
            mo = datetime.strptime(m.group(1), "%B").month
            yr = int(m.group(2))
    events, seen = [], set()
    for td in soup.select("td"):
        films = td.select(".film")
        if not films:
            continue
        # Day number is the first integer in the cell
        first_txt = td.get_text(" ", strip=True)
        m_day = re.match(r"(\d{1,2})\b", first_txt)
        if not m_day:
            continue
        dy = int(m_day.group(1))
        for film in films:
            a = film.find("a", href=True)
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            if not title:
                continue
            ftxt = film.get_text(" ", strip=True)
            h, mi, _ = _parse_pacific_time(ftxt, default_hour=19, default_min=0)
            try:
                dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now_utc - timedelta(hours=4):
                continue
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": urljoin(url or "https://roxie.com/calendar/", a["href"]),
                "venue": "Roxie Theater",
                "address": "3117 16th St, San Francisco, CA 94103",
                "lat": 37.7648,
                "lng": -122.4218,
                "price": None,
                "category": "film",
            })
    return events


def scrape_yoshis_oakland(url, ua):
    """Yoshi's Oakland (Jack London Square jazz & live music) direct calendar."""
    resp = _SESSION.get(url or "https://yoshis.com/events", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for a in soup.select('a[href*="/detail"]'):
        li = a.find_parent("li") or a.parent
        text = li.get_text(" | ", strip=True)
        m_date = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s*(\d{4})\b", text, re.I)
        if not m_date:
            continue
        mo = datetime.strptime(m_date.group(1), "%B").month
        dy = int(m_date.group(2))
        yr = int(m_date.group(3))
        h, mi, time_unk = _parse_pacific_time(text, default_hour=20, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        # Title is usually the text after the date
        parts = [p.strip() for p in text.split("|") if p.strip()]
        title = ""
        for p in parts:
            if not re.match(r"^(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s*\d{4}$", p, re.I) and p.lower() not in ("sold out", "buy tickets", "details"):
                title = p
                break
        if not title:
            title = a.get_text(" ", strip=True)
        if not title:
            continue
        if title.isupper() and len(title) > 4:
            title = title.title()
        ev_url = urljoin("https://yoshis.com", a["href"])
        sold_out = "/sold-out/" in ev_url.lower()
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        entry = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": "Yoshi's Oakland",
            "address": "510 Embarcadero West, Oakland, CA 94607",
            "lat": 37.7959,
            "lng": -122.2784,
            "price": "Sold Out" if sold_out else _extract_price(text),
            "category": guess_category(title, "music", venue="Yoshi's Oakland"),
            "genre": "jazz",
        }
        if time_unk:
            entry["_time_unknown"] = True
        events.append(entry)
    return events


def scrape_cafe_du_nord(url, ua):
    """Cafe Du Nord & Swedish American Hall direct calendar (cafedunord.com/shows)."""
    resp = _SESSION.get(url or "https://www.cafedunord.com/shows", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for a in soup.select('a[href^="/shows/20"]'):
        href = a.get("href") or ""
        m_dt = re.match(r"/shows/(\d{4})-(\d{2})-(\d{2})-", href)
        if not m_dt:
            continue
        yr, mo, dy = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
        card = a.find_parent("article") or a.find_parent("li") or a.parent.parent
        text = card.get_text(" ", strip=True) if card else a.get_text(" ", strip=True)
        h, mi, _ = _parse_pacific_time(text, default_hour=20, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        title = a.get_text(" ", strip=True)
        if not title or title.lower().startswith("tickets"):
            continue
        is_sah = "swedish american hall" in text.lower() and "downstairs" not in text.lower()
        vname = "Swedish American Hall" if is_sah else "Cafe Du Nord"
        ev_url = urljoin("https://www.cafedunord.com", href)
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": vname,
            "address": "2174 Market St, San Francisco, CA 94114",
            "lat": 37.7666,
            "lng": -122.4304,
            "price": _extract_price(text),
            "category": guess_category(title, "music", venue=vname),
        })
    return events


def scrape_1015_folsom(url, ua):
    """1015 Folsom (SoMa nightclub) direct calendar (1015.com/calendar/)."""
    resp = _SESSION.get(url or "https://1015.com/calendar/", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".event, .event-card, article"):
        text = card.get_text(" | ", strip=True)
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = _infer_year(mo, dy)
        h, mi, _ = _parse_pacific_time(text, default_hour=22, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        a = card.find("a", href=True)
        title_el = card.select_one("h2, h3, h4, .event-title, .title")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            parts = [p.strip() for p in text.split("|") if p.strip()]
            title = parts[1] if len(parts) > 1 else ""
        if not title:
            continue
        ev_url = urljoin("https://1015.com", a["href"]) if a else "https://1015.com/calendar/"
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": "1015 Folsom",
            "address": "1015 Folsom St, San Francisco, CA 94103",
            "lat": 37.7781,
            "lng": -122.4058,
            "price": _extract_price(text),
            "category": "nightlife",
            "genre": "electronic",
        })
    return events


def scrape_public_works(url, ua):
    """Public Works SF (Mission/SoMa club & event space) direct calendar (publicsf.com)."""
    base_url = url or "https://publicsf.com/"
    resp = _SESSION.get(base_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".event-item, .event, .event-card, article"):
        text = card.get_text(" | ", strip=True)
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = _infer_year(mo, dy)
        # Public Works formats time like "7 | PM" -> normalize whitespace
        norm_time_text = re.sub(r"\s*\|\s*(am|pm)\b", r" \1", text, flags=re.I)
        h, mi, _ = _parse_pacific_time(norm_time_text, default_hour=21, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        title_el = card.select_one("h2, h3, h4, .event-title, .title")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            parts = [
                p.strip() for p in text.split("|")
                if len(p.strip()) > 6
                and p.strip().lower() not in ("tickets", "buy tickets", "more info", "rsvp")
                and not re.match(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+[A-Z][a-z]+\s+\d+$", p.strip(), re.I)
            ]
            title = parts[-1] if parts else ""
        if not title:
            continue
        a = card.select_one('a[href*="tixr.com"], a[href]')
        ev_url = urljoin("https://publicsf.com", a["href"]) if a else base_url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": "Public Works",
            "address": "161 Erie St, San Francisco, CA 94103",
            "lat": 37.7689,
            "lng": -122.4193,
            "price": _extract_price(text),
            "category": guess_category(title, "nightlife", venue="Public Works"),
            "genre": "electronic",
        })
    return events


def scrape_tockify_sf(url, ua, calname=None, venue="", address=None, lat=None, lng=None, category="music", max_events=60):
    """Tockify JSON calendar API (used by El Rio, KALW Live, and other Bay Area venues)."""
    if not calname:
        return []
    now = datetime.now(timezone.utc)
    now_ms = int((now - timedelta(hours=6)).timestamp() * 1000)
    api_url = f"https://tockify.com/api/ngevent?calname={calname}&startms={now_ms}&max={max_events}"
    resp = _SESSION.get(api_url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    events, seen = [], set()
    for ev in data.get("events") or []:
        content = ev.get("content") or {}
        when = ev.get("when") or {}
        start = when.get("start") or {}
        millis = start.get("millis")
        title = html.unescape(((content.get("summary") or {}).get("text") or "").strip())
        if not title or not millis:
            continue
        try:
            dt = datetime.fromtimestamp(int(millis) / 1000.0, tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            continue
        if dt < now - timedelta(hours=6):
            continue
        desc = ((content.get("description") or {}).get("text") or "").strip()
        ev_url = (content.get("customButtonLink") or "").strip()
        if not ev_url or not ev_url.startswith(("http://", "https://")) or is_blocked_aggregator_url(ev_url):
            ev_url = url
        price = _extract_price(f"{title} {desc}")
        if not price and re.search(r"\bfree\b|\bno cover\b", f"{title} {desc}", re.I):
            price = "Free"
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": price,
            "category": guess_category(title, category, venue=venue or ""),
        })
    return events


_CANCELLED_TITLE_RE = re.compile(r"\b(cancell?ed|postponed)\b", re.I)


def _ics_location(raw_loc):
    """Split an iCal LOCATION ("Palega Recreation Center - 500 Felton Street  San Francisco CA") into
    (venue, address). Returns (None, None) for empty placeholders like " - "."""
    loc = re.sub(r"\s+", " ", (raw_loc or "").replace(r"\,", ",").replace(r"\;", ";")).strip(" -")
    if len(loc) < 3:
        return None, None
    name, sep, rest = loc.partition(" - ")
    if sep and re.search(r"\d", rest):
        return name.strip(), rest.strip()
    return loc.split(",")[0].strip(), loc


def scrape_ics_sf(url, ua, venue="", address=None, lat=None, lng=None, category="music", event_url=None, use_location=False, skip_pattern=None, tz=None):
    """Direct iCalendar (.ics) calendar feed (Keys Jazz Bistro, BAMPFA, Salesforce Park, SF Rec & Park).

    Cancelled/postponed entries are dropped. With use_location, each event's own LOCATION
    names its venue and address (multi-site calendars such as SF Rec & Park); the fixed
    venue is the fallback. skip_pattern: regex of titles to drop (holidays, drop-in carts)."""
    PACIFIC = tz or globals()["PACIFIC"]
    skip_re = re.compile(skip_pattern, re.I) if skip_pattern else None
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    raw = re.sub(r"\r?\n[ \t]", "", resp.text or "")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", raw, re.S):
        fields = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            k_part, val = line.split(":", 1)
            k = k_part.split(";", 1)[0].strip().upper()
            fields[k] = val.strip()
        title = html.unescape(
            fields.get("SUMMARY", "").replace(r"\,", ",").replace(r"\;", ";").replace(r"\n", " ")
        ).strip()
        dt_raw = fields.get("DTSTART", "")
        if not title or not dt_raw or _CANCELLED_TITLE_RE.search(title) or (skip_re and skip_re.search(title)):
            continue
        dt = None
        for fmt, is_utc in (("%Y%m%dT%H%M%SZ", True), ("%Y%m%dT%H%M%S", False), ("%Y%m%d", False)):
            try:
                parsed = datetime.strptime(dt_raw, fmt)
                if is_utc:
                    dt = parsed.replace(tzinfo=timezone.utc)
                else:
                    if fmt == "%Y%m%d":
                        parsed = parsed.replace(hour=19)
                    dt = parsed.replace(tzinfo=PACIFIC).astimezone(timezone.utc)
                break
            except ValueError:
                continue
        if not dt or dt < now - timedelta(hours=6):
            continue
        desc = fields.get("DESCRIPTION", "").replace(r"\n", " ").replace(r"\,", ",")
        ev_url = fields.get("URL") or event_url or url
        if not ev_url.startswith(("http://", "https://")) or is_blocked_aggregator_url(ev_url):
            ev_url = event_url or url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        ev_venue, ev_address, ev_lat, ev_lng = venue or "", address, lat, lng
        if use_location:
            loc_venue, loc_address = _ics_location(fields.get("LOCATION"))
            if loc_venue:
                ev_venue, ev_address, ev_lat, ev_lng = loc_venue, loc_address, None, None
        entry = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": ev_venue,
            "address": ev_address,
            "lat": ev_lat,
            "lng": ev_lng,
            "price": _extract_price(f"{title} {desc}"),
            "category": guess_category(title, category, venue=ev_venue),
        }
        if len(dt_raw) == 8:
            entry["_time_unknown"] = True
        events.append(entry)
    return events


def scrape_eventbrite_organizer_sf(
    url, ua, venue=None, address=None, lat=None, lng=None, category="community", max_pages=2
):
    """Bay Area Eventbrite organizer feed via Eventbrite's public v3 JSON API.

    Accepts organizer URLs like https://www.eventbrite.com/o/endgames-improv-1465732808
    or https://www.eventbrite.com/api/v3/organizers/{id}/events/.
    """
    m = re.search(r"(?:organizers/|/o/(?:[a-z0-9-]+-)?)(\d+)", url or "", re.I)
    if not m:
        return []
    org_id = m.group(1)
    now = datetime.now(timezone.utc)
    today_pt = datetime.now(PACIFIC).date()
    end_pt = today_pt + timedelta(days=HORIZON_DAYS + 1)
    api_url = (
        f"https://www.eventbrite.com/api/v3/organizers/{org_id}/events/"
        "?order_by=start_asc&status=live&expand=venue,ticket_availability"
        f"&start_date.range_start={today_pt.isoformat()}T00:00:00"
        f"&start_date.range_end={end_pt.isoformat()}T00:00:00"
    )
    headers = {"User-Agent": ua or UA_CHROME, "Accept": "application/json"}
    events, seen = [], set()
    continuation = None
    for page_no in range(max_pages):
        if page_no:
            time.sleep(0.6)
        target = api_url + (f"&continuation={continuation}" if continuation else "")
        resp = _SESSION.get(target, headers=headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        for ev in data.get("events") or []:
            if ev.get("online_event"):
                continue
            name = html.unescape(((ev.get("name") or {}).get("text") or "").strip())
            start_utc = (ev.get("start") or {}).get("utc")
            if not name or not start_utc:
                continue
            try:
                dt = datetime.fromisoformat(start_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now - timedelta(hours=6):
                continue
            vobj = ev.get("venue") if isinstance(ev.get("venue"), dict) else None
            ev_venue = venue
            ev_addr = address
            ev_lat = lat
            ev_lng = lng
            if vobj:
                if vobj.get("name"):
                    ev_venue = vobj["name"].strip()
                aobj = vobj.get("address") or {}
                if aobj.get("localized_address_display"):
                    ev_addr = aobj["localized_address_display"].strip()
                try:
                    ev_lat = float(vobj.get("latitude") or aobj.get("latitude"))
                    ev_lng = float(vobj.get("longitude") or aobj.get("longitude"))
                except (TypeError, ValueError):
                    pass
            price = None
            ta = ev.get("ticket_availability") if isinstance(ev.get("ticket_availability"), dict) else {}
            if ev.get("is_free"):
                price = "Free"
            else:
                min_p = (ta.get("minimum_ticket_price") or {}).get("major_value")
                if min_p is not None:
                    try:
                        val = float(min_p)
                        price = "Free" if val == 0 else f"${val:.0f}" if val.is_integer() else f"${val:.2f}"
                    except (TypeError, ValueError):
                        pass
            ev_url = ev.get("url") or url
            img = ((ev.get("logo") or {}).get("original") or {}).get("url")
            key = (name.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            entry = {
                "name": name[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": ev_venue or "",
                "address": ev_addr,
                "lat": ev_lat,
                "lng": ev_lng,
                "price": price,
                "category": guess_category(name, category, venue=ev_venue or ""),
            }
            if img:
                entry["image"] = img
            events.append(entry)
        pag = data.get("pagination") or {}
        if not pag.get("has_more_items") or not pag.get("continuation"):
            break
        continuation = pag["continuation"]
    return events


def scrape_make_out_room(url, ua):
    """Make-Out Room (Mission District SF live music & DJ bar) direct calendar."""
    base_url = url or "https://www.makeoutroom.com/events"
    resp = _SESSION.get(base_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for post in soup.select(".blog-post"):
        full_text = post.get_text(" ", strip=True)
        m_date = re.search(r"\b(\d{1,2})/(\d{1,2})/(202\d)\b", full_text)
        if not m_date:
            continue
        mo, dy, yr = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        # Each post can list 1-2 shows separated by paragraphs
        paras = [p.get_text(" ", strip=True) for p in post.select("p, .paragraph") if p.get_text(" ", strip=True)]
        blocks = [p for p in paras if re.search(r"\d{1,2}:\d{2}\s*(?:am|pm)|\$|\bfree\b", p, re.I)]
        if not blocks:
            blocks = [full_text]
        eb_links = [
            a["href"] for a in post.find_all("a", href=True)
            if "eventbrite.com/e/" in a["href"].lower()
        ]
        for idx, blk in enumerate(blocks):
            clean_blk = re.sub(r"\u200b", "", blk).strip()
            # Extract title before first ~ or $ or time
            title = re.split(r"\s*[~$]\s*|\b\d{1,2}:\d{2}\s*(?:am|pm)", clean_blk, maxsplit=1, flags=re.I)[0].strip(" -|:,")
            if not title or len(title) < 3 or re.match(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)", title, re.I):
                continue
            h, mi, _ = _parse_pacific_time(clean_blk, default_hour=20, default_min=0)
            try:
                dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now - timedelta(hours=6):
                continue
            price = _extract_price(clean_blk)
            if not price and re.search(r"\bfree\b|\bno cover\b", clean_blk, re.I):
                price = "Free"
            ev_url = eb_links[idx] if idx < len(eb_links) else base_url
            key = (title.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": "Make-Out Room",
                "address": "3225 22nd St, San Francisco, CA 94110",
                "lat": 37.7553,
                "lng": -122.4193,
                "price": price,
                "category": guess_category(title, "music", venue="Make-Out Room"),
            })
    return events


def scrape_fox_theater_oakland(url, ua):
    """Fox Theater Oakland direct concert listing (thefoxoakland.com/listing/)."""
    base_url = url or "https://thefoxoakland.com/listing/"
    resp = _SESSION.get(base_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for a in soup.select('a[href*="ticketmaster.com"]'):
        card = a.parent
        for _ in range(4):
            if card and card.parent and not re.search(r"\b202\d\b", card.get_text(" ", strip=True)):
                card = card.parent
            else:
                break
        if not card:
            continue
        text = card.get_text(" | ", strip=True)
        m_date = re.search(
            r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s*(202\d)\b",
            text,
            re.I,
        )
        if not m_date:
            continue
        mo = datetime.strptime(m_date.group(1)[:3].title(), "%b").month
        dy, yr = int(m_date.group(2)), int(m_date.group(3))
        m_show = re.search(r"Show:\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm))", text, re.I)
        h, mi, _ = _parse_pacific_time(m_show.group(1) if m_show else text, default_hour=20, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        title_el = card.select_one("h1, h2, h3, h4, .headliner, .event-title, a[href*='/events/']")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            parts = [p.strip() for p in text.split("|") if len(p.strip()) > 3]
            for p in parts:
                if not re.match(r"^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{1,2}|Mon|Tue|Wed|Thu|Fri|Sat|Sun|Doors|Show|Buy|Sold|More)", p, re.I):
                    title = p
                    break
        if not title:
            continue
        ev_url = a["href"]
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": "Fox Theater Oakland",
            "address": "1807 Telegraph Ave, Oakland, CA 94612",
            "lat": 37.8080,
            "lng": -122.2704,
            "price": _extract_price(text),
            "category": guess_category(title, "music", venue="Fox Theater Oakland"),
        })
    return events


def scrape_uc_theatre(url, ua):
    """The UC Theatre (Berkeley) direct concert calendar (theuctheatre.org/events)."""
    base_url = url or "https://theuctheatre.org/events"
    resp = _SESSION.get(base_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".shows-grid"):
        text = card.get_text(" | ", strip=True)
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s*\|\s*(\d{1,2})\b", text, re.I)
        if not m_mon:
            m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = _infer_year(mo, dy)
        m_show = re.search(r"Show:\s*\|\s*(\d{1,2}:\d{2}\s*(?:am|pm))", text, re.I)
        h, mi, _ = _parse_pacific_time(m_show.group(1) if m_show else text, default_hour=20, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        a = card.select_one('a[href^="/shows/"]')
        title_el = card.select_one(".name-listing, .show-title, .event-title")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            # Pick longest non-metadata segment
            skip_re = re.compile(r"^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Mon|Tue|Wed|Thu|Fri|Sat|Sun|\d+|BUY TICKETS|Doors:|Show:|Co-Presented|\$)", re.I)
            cands = [p.strip() for p in text.split("|") if len(p.strip()) >= 4 and not skip_re.match(p.strip())]
            title = max(cands, key=len) if cands else ""
        if not title:
            continue
        ev_url = urljoin("https://theuctheatre.org", a["href"]) if a else base_url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": "The UC Theatre",
            "address": "2036 University Ave, Berkeley, CA 94704",
            "lat": 37.8719,
            "lng": -122.2704,
            "price": _extract_price(text),
            "category": guess_category(title, "music", venue="The UC Theatre"),
        })
    return events


# SFPL titles start with the program type ("Book Club: ...", "Performance: ...")
_SFPL_SKIP_PREFIX_RE = re.compile(r"(?i)^(?:services|tutorial|early learning|class visit|outreach|meeting)\s*:")
_SFPL_PREFIX_CATEGORY = (
    (re.compile(r"(?i)^(?:book club|author|reading|poetry|literary|book talk|writing)"), "books"),
    (re.compile(r"(?i)^(?:film|screening|movie)"), "film"),
    (re.compile(r"(?i)^(?:exhibit|exhibition|art)"), "art"),
    (re.compile(r"(?i)^(?:lecture|talk|presentation|panel|conversation)"), "talks"),
    (re.compile(r"(?i)^performance:.*\b(?:dance|ballet|folklorico)\b"), "dance"),
    (re.compile(r"(?i)^performance:.*\b(?:play|theat(?:er|re)|puppet|magic)\b"), "theater"),
    (re.compile(r"(?i)^(?:performance|concert)"), "music"),
)


def _sfpl_category(title, venue):
    for rx, cat in _SFPL_PREFIX_CATEGORY:
        if rx.match(title):
            return cat
    rest = re.sub(r"^[A-Za-z ]{3,20}:\s*", "", title)
    return guess_category(rest, "community", venue=venue)


def scrape_sfpl_events(url, ua, max_pages=30):
    """San Francisco Public Library direct events calendar (sfpl.org/events), ~30 a page in date
    order across all branches; read until the horizon. Storytimes and services are left out as for
    the other libraries (_BIBLIO_SKIP_RE)."""
    base_url = url or "https://sfpl.org/events"
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    events, seen = [], set()
    past_horizon = False
    for page in range(max_pages):
        if past_horizon:
            break
        target = base_url if page == 0 else f"{base_url}?page={page}"
        resp = _SESSION.get(target, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            break
        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select(".event__details")
        if not cards:
            break
        for card in cards:
            a = card.select_one('a[href^="/events/202"]')
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            if not title:
                continue
            text = card.get_text(" | ", strip=True)
            m_date = re.search(r"\b(\d{1,2})/(\d{1,2})/(202\d)\b", text)
            if not m_date:
                continue
            mo, dy, yr = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
            m_t = re.search(r"202\d,\s*(\d{1,2}):(\d{2})", text)
            if m_t:
                h, mi = int(m_t.group(1)), int(m_t.group(2))
                # SFPL lists 12-hour times without am/pm; library hours are 10am-8pm
                if 1 <= h <= 8:
                    h += 12
            else:
                h, mi = 14, 0
            try:
                dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now - timedelta(hours=6):
                continue
            if dt > horizon:
                past_horizon = True
                continue
            if re.match(r"(?i)(?:postponed|cancell?ed)\b", title):
                continue
            full = bool(re.match(r"(?i)full\b:?", title))
            title = re.sub(r"(?i)^full\b:?\s*", "", title)
            if _BIBLIO_SKIP_RE.search(title) or _SFPL_SKIP_PREFIX_RE.match(title):
                continue
            # Last pipe segment is typically the branch name (e.g. "North Beach", "Main Library")
            parts = [p.strip() for p in text.split("|") if p.strip()]
            branch = parts[-1] if parts and parts[-1] not in ("Quick View", title) else "Main Library"
            if re.search(r"(?i)virtual|online", branch):
                continue
            venue_name = f"SF Public Library - {branch}" if "library" not in branch.lower() else f"SFPL {branch}"
            ev_url = urljoin("https://sfpl.org", a["href"])
            key = (title.lower(), dt.date().isoformat(), branch.lower())
            if key in seen:
                continue
            seen.add(key)
            entry = {
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue_name,
                "price": "Free",
                "category": _sfpl_category(title, venue_name),
            }
            if full:
                entry["sold_out"] = True
            if re.search(r"(?i)\bmain\b", branch):  # only the Main Library has a known address here
                entry.update({"address": "100 Larkin St, San Francisco, CA 94102", "lat": 37.7790, "lng": -122.4158})
            else:
                entry["address"] = f"{branch} Branch Library, San Francisco, CA"
            events.append(entry)
    return events


def scrape_sqsp_eventlist_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music"):
    """Squarespace HTML eventlist (.eventlist-event): The Knockout."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(".eventlist-event"):
        title_el = card.select_one(".eventlist-title-link, .eventlist-title")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            continue
        time_el = card.select_one("time.event-date")
        dt_attr = time_el.get("datetime") if time_el else None
        text = card.get_text(" ", strip=True)
        yr = mo = dy = None
        if dt_attr and re.match(r"\d{4}-\d{2}-\d{2}", dt_attr):
            yr, mo, dy = int(dt_attr[:4]), int(dt_attr[5:7]), int(dt_attr[8:10])
        else:
            m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s*(\d{4})?\b", text, re.I)
            if m_mon:
                mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
                dy = int(m_mon.group(2))
                yr = int(m_mon.group(3)) if m_mon.group(3) else _infer_year(mo, dy)
        if not (yr and mo and dy):
            continue
        h, mi, _ = _parse_pacific_time(text, default_hour=21, default_min=0)
        try:
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        href = title_el.get("href") if (title_el and title_el.name == "a") else url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": urljoin(url, href),
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": _extract_price(text),
            "category": guess_category(title, category, venue=venue or ""),
        })
    return events


_SJ_IMPROV_BASE = "https://improv.com"
_SJ_IMPROV_VENUE = {
    "venue": "San Jose Improv",
    "address": "62 S 2nd St, San Jose, CA 95113",
    "lat": 37.3350,
    "lng": -121.8888,
    "category": "comedy",
}
_SJ_CLOCK_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*([ap])\.?m\b", re.I)


def _sj_improv_card_dates(card, today):
    """Dates covered by one improv.com calendar card.

    The `.maindate` block holds one <dl> per endpoint: <dt>Dec</dt><dd>11-12 <i>Fri-Sat</i></dd>
    for a same-month run, or two <dl>s (Apr 30 ... May 1) when a run crosses months.
    """
    ends = []
    for dl in card.select(".dates .maindate dl"):
        dt_el, dd_el = dl.find("dt"), dl.find("dd")
        if not dt_el or not dd_el:
            continue
        try:
            mo = datetime.strptime(dt_el.get_text(strip=True)[:3].title(), "%b").month
        except ValueError:
            continue
        for i in dd_el.find_all("i"):
            i.extract()
        days = [int(d) for d in re.findall(r"\d{1,2}", dd_el.get_text(" ", strip=True))]
        ends.extend((mo, d) for d in days)
    if not ends:
        return []
    (m0, d0), (m1, d1) = ends[0], ends[-1]
    try:
        start = datetime(_infer_year(m0, d0, today), m0, d0).date()
        end = datetime(start.year + (1 if m1 < m0 else 0), m1, d1).date()
    except ValueError:
        return []
    if end < start or (end - start).days > 14:
        return [start]
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def parse_sj_improv_calendar(html_text, today=None):
    """Parse improv.com/sanjose/calendar/ into one record per calendar card.

    Each card is an `<a class="item">` with the date block, an <h3> title, the
    showtimes ("7:30pm", "3:00pm 7:00pm", or "4 shows" for multi-night runs) and
    a status badge (buynow / soldout-almost / soldout = "Wait List").
    """
    today = today or datetime.now(PACIFIC).date()
    soup = BeautifulSoup(html_text, "html.parser")
    cards = []
    for a in soup.select("a.item[href]"):
        href = a.get("href", "")
        if "/sanjose/" not in href:
            continue
        h3 = a.find("h3")
        title = re.sub(r"\s+", " ", h3.get_text(" ", strip=True)).strip() if h3 else ""
        if not title:
            continue
        dates = _sj_improv_card_dates(a, today)
        if not dates:
            continue
        times_el = a.select_one(".times")
        times = []
        for h, mi, ap in _SJ_CLOCK_RE.findall(times_el.get_text(" ", strip=True) if times_el else ""):
            h, mi = int(h) % 12 + (12 if ap.lower() == "p" else 0), int(mi)
            times.append((h, mi))
        status = a.select_one(".status")
        status_cls = set(status.get("class") or []) if status else set()
        cards.append({
            "title": title,
            "url": urljoin(_SJ_IMPROV_BASE, href),
            "dates": dates,
            "times": sorted(set(times)),
            "sold_out": "soldout" in status_cls,
        })
    return cards


def parse_sj_improv_showtimes(html_text):
    """Showtimes from an improv.com event/comic page's JSON-LD Event blocks.

    Returns {date: [(datetime_pacific, sold_out), ...]}.
    """
    soup = BeautifulSoup(html_text, "html.parser")
    out = {}
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or "")
        except (ValueError, TypeError):
            continue
        for obj in data if isinstance(data, list) else [data]:
            if not isinstance(obj, dict) or obj.get("@type") != "Event" or not obj.get("startDate"):
                continue
            try:
                start = datetime.fromisoformat(obj["startDate"])
            except ValueError:
                continue
            start = start.replace(tzinfo=PACIFIC) if start.tzinfo is None else start.astimezone(PACIFIC)
            offers = obj.get("offers")
            offers = offers if isinstance(offers, list) else [offers] if isinstance(offers, dict) else []
            avail = " ".join(str(o.get("availability", "")) for o in offers if isinstance(o, dict))
            out.setdefault(start.date(), []).append((start, bool(offers) and "InStock" not in avail and "SoldOut" in avail))
    return out


def scrape_sj_improv(url, ua, today=None):
    """San Jose Improv direct calendar (improv.com/sanjose/calendar/).

    One event per show date, titled with just the show/comic name. Cards with
    clock times use them; multi-night runs ("4 shows") take each night's times
    from the show page's JSON-LD and are dropped when that isn't available.
    """
    headers = {"User-Agent": ua or UA_CHROME}
    resp = _SESSION.get(url or "https://improv.com/sanjose/calendar/", headers=headers, timeout=15)
    resp.raise_for_status()
    today = today or datetime.now(PACIFIC).date()
    now = datetime.now(timezone.utc)
    events, seen, detail_cache = [], set(), {}

    def emit(title, ev_url, start_pt, sold_out):
        dt = start_pt.astimezone(timezone.utc)
        if dt < now - timedelta(hours=6):
            return
        key = (title.lower(), dt.isoformat()[:16])
        if key in seen:
            return
        seen.add(key)
        events.append(dict(_SJ_IMPROV_VENUE, name=title[:120], date=dt.isoformat(), url=ev_url,
                           price="Sold Out" if sold_out else None))

    for card in parse_sj_improv_calendar(resp.text, today=today):
        if card["times"] and len(card["dates"]) == 1:
            d = card["dates"][0]
            h, mi = card["times"][0]
            emit(card["title"], card["url"], datetime(d.year, d.month, d.day, h, mi, tzinfo=PACIFIC), card["sold_out"])
            continue
        if card["url"] not in detail_cache:
            try:
                r = _SESSION.get(card["url"], headers=headers, timeout=15)
                detail_cache[card["url"]] = parse_sj_improv_showtimes(r.text) if r.status_code == 200 else {}
            except Exception:
                detail_cache[card["url"]] = {}
        shows = detail_cache[card["url"]]
        for d in card["dates"]:
            nightly = sorted(shows.get(d, []))
            if not nightly:
                continue
            emit(card["title"], card["url"], nightly[0][0],
                 card["sold_out"] or all(so for _, so in nightly))
    return events


def scrape_generic_cards_sf(url, ua, selector="article", venue=None, address=None, lat=None, lng=None, category="community", default_hour=19, skip_pattern=None):
    """Generic server-rendered HTML event card scraper (SFMOMA, Exploratorium, City Arts & Lectures, Presidio, etc.).

    skip_pattern: regex; a card whose text matches it is dropped (e.g. virtual-only or cancelled)."""
    skip_re = re.compile(skip_pattern, re.I) if skip_pattern else None
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select(selector):
        text = card.get_text(" | ", strip=True)
        if skip_re and skip_re.search(text):
            continue
        # Match month + day (+ optional year), e.g. "Dec 10, 2026" or "Wed, Dec 9"
        m_mon = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s*(\d{4}))?\b", text, re.I)
        if not m_mon:
            continue
        mo = datetime.strptime(m_mon.group(1)[:3].title(), "%b").month
        dy = int(m_mon.group(2))
        yr = int(m_mon.group(3)) if m_mon.group(3) else _infer_year(mo, dy)
        # Normalize "6–8 p.m." -> "6 pm"
        norm_t = re.sub(r"p\.m\.", "pm", re.sub(r"a\.m\.", "am", text, flags=re.I), flags=re.I)
        norm_t = re.sub(r"(\d{1,2})\s*[–-]\s*\d{1,2}(?::\d{2})?\s*(am|pm)", r"\1 \2", norm_t, flags=re.I)
        h, mi, time_unk = _parse_pacific_time(norm_t, default_hour=default_hour, default_min=0)
        try:
            start = _time_element_start(card, datetime(yr, mo, dy).date())
            if start:
                (h, mi), time_unk = start, False
            dt = datetime(yr, mo, dy, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now - timedelta(hours=6):
            continue
        title_el = card.select_one("h1, h2, h3, h4, .title, .event-title, .card-title")
        if title_el:
            title = title_el.get_text(" ", strip=True)
        else:
            parts = [p.strip() for p in text.split("|") if len(p.strip()) > 3]
            title = parts[0] if parts else ""
        if not title or len(title) < 3:
            continue
        a = card if card.name == "a" and card.get("href") else card.find("a", href=True)
        ev_url = urljoin(url, a["href"]) if a else url
        key = (title.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        entry = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue or "",
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": _extract_price(text),
            "category": guess_category(title, category, venue=venue or ""),
        }
        if time_unk:
            entry["_time_unknown"] = True
        events.append(entry)
    return events


_CWC_BASE = "https://www.commonwealthclub.org"
_CWC_LINK_RE = re.compile(r"^(?:https://www\.commonwealthclub\.org)?(/events/(\d{4})-(\d{2})-(\d{2})/[a-z0-9-]+)$")
_CWC_DROP_LABELS = {"postponed", "canceled", "cancelled", "sold out", "virtual"}


def _jsonld_events(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            raw = json.loads(sc.string or "")
        except Exception:
            continue
        items = raw if isinstance(raw, list) else raw.get("@graph", [raw])
        for it in items:
            if isinstance(it, dict) and "Event" in str(it.get("@type") or ""):
                yield it


def scrape_commonwealth_club(url, ua, max_events=25):
    """Commonwealth Club World Affairs (SF) talks and forums.

    The list page gives each event's date in its URL and flags postponed/cancelled ones; each
    event page's JSON-LD gives the start time (naive, but UTC) and the venue (some forums meet
    at Bay Area libraries)."""
    headers = {"User-Agent": ua or UA_CHROME}
    resp = _SESSION.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    today = datetime.now(PACIFIC).date()
    last_day = today + timedelta(days=HORIZON_DAYS)
    labels = {}
    for a in soup.find_all("a", href=True):
        m = _CWC_LINK_RE.match(a["href"].strip())
        if not m:
            continue
        try:
            day = datetime(int(m.group(2)), int(m.group(3)), int(m.group(4))).date()
        except ValueError:
            continue
        if not (today <= day <= last_day):
            continue
        labels.setdefault(m.group(1), set()).add(a.get_text(" ", strip=True).lower())
    now = datetime.now(timezone.utc)
    events = []
    for path, texts in list(labels.items())[:max_events]:
        if texts & _CWC_DROP_LABELS:
            continue
        ev_url = _CWC_BASE + path
        try:
            page = _SESSION.get(ev_url, headers=headers, timeout=20)
            page.raise_for_status()
        except Exception:
            continue
        for it in _jsonld_events(page.text):
            name = html.unescape((it.get("name") or "").strip())
            sd = (it.get("startDate") or "").strip()
            if not name or len(sd) < 16:
                continue
            try:
                dt = datetime.fromisoformat(sd.replace("Z", "+00:00"))
            except ValueError:
                continue
            dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
            if dt < now - timedelta(hours=6):
                continue
            loc = it.get("location") if isinstance(it.get("location"), dict) else {}
            addr = loc.get("address") if isinstance(loc.get("address"), dict) else {}
            street = ", ".join(x for x in (addr.get("streetAddress"), addr.get("addressLocality"), addr.get("addressRegion")) if x)
            venue = (loc.get("name") or "Commonwealth Club World Affairs").strip()
            events.append({
                "name": name[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue,
                "address": street or "110 The Embarcadero, San Francisco, CA",
                "lat": 37.7931 if "Embarcadero" in (street or "110 The Embarcadero") else None,
                "lng": -122.3925 if "Embarcadero" in (street or "110 The Embarcadero") else None,
                "price": None,
                "category": guess_category(name, "books", venue=venue),
            })
            break
    return events


_BAY_AREA_FARMERS_MARKETS = [
    # (name, weekday 0=Mon..6=Sun, start_hour, venue, address, lat, lng, url)
    ("Clement Street Farmers Market", 6, 9, "Clement Street (2nd–4th Ave)", "Clement St & 2nd Ave, San Francisco, CA 94118", 37.7830, -122.4601, "https://www.agriculturalinstitute.org/clement-st-farmers-market"),
    ("Fort Mason Center Farmers Market", 6, 9, "Fort Mason Center", "2 Marina Blvd, San Francisco, CA 94123", 37.8066, -122.4316, "https://www.cafarmersmkts.com/fort-mason-farmers-market"),
    ("Alemany Farmers Market", 5, 6, "Alemany Farmers Market", "100 Alemany Blvd, San Francisco, CA 94110", 37.7347, -122.4090, "https://sf.gov/location/alemany-farmers-market"),
    ("Grand Lake Farmers Market (Oakland)", 5, 9, "Splash Pad Park", "746 Grand Ave, Oakland, CA 94610", 37.8112, -122.2479, "https://www.agriculturalinstitute.org/grand-lake-farmers-market"),
    ("Temescal Farmers Market (Oakland)", 6, 9, "Temescal DMV Lot", "5300 Claremont Ave, Oakland, CA 94618", 37.8390, -122.2610, "https://www.uvfm.org/temescal-sundays"),
    ("Downtown Berkeley Farmers Market", 5, 10, "Center St & MLK Jr Way", "Center St & Martin Luther King Jr Way, Berkeley, CA 94704", 37.8700, -122.2731, "https://ecologycenter.org/fm/"),
    ("California Ave Farmers Market (Palo Alto)", 6, 9, "California Ave", "California Ave, Palo Alto, CA 94306", 37.4267, -122.1445, "https://www.uvfm.org/palo-alto-sundays"),
    ("Downtown Campbell Farmers Market", 6, 9, "E Campbell Ave", "E Campbell Ave, Campbell, CA 95008", 37.2872, -121.9462, "https://www.uvfm.org/campbell-sundays"),
    ("Marin Civic Center Farmers Market (Sunday)", 6, 8, "Marin Civic Center", "3501 Civic Center Dr, San Rafael, CA 94903", 38.0007, -122.5310, "https://www.agriculturalinstitute.org/marin-sunday"),
    ("Marin Civic Center Farmers Market (Thursday)", 3, 8, "Marin Civic Center", "3501 Civic Center Dr, San Rafael, CA 94903", 38.0007, -122.5310, "https://www.agriculturalinstitute.org/marin-thursday"),
]


def scrape_bay_area_farmers_markets(_url, _ua):
    """Year-round weekly Bay Area farmers markets across SF, East Bay, Peninsula, South Bay & North Bay."""
    today = datetime.now(PACIFIC).date()
    events = []
    for offset in range(min(HORIZON_DAYS, 28)):
        d = today + timedelta(days=offset)
        wd = d.weekday()
        for name, target_wd, hour, venue, address, lat, lng, url in _BAY_AREA_FARMERS_MARKETS:
            if wd != target_wd:
                continue
            dt = datetime(d.year, d.month, d.day, hour, 0, tzinfo=PACIFIC).astimezone(timezone.utc)
            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": url,
                "venue": venue,
                "address": address,
                "lat": lat,
                "lng": lng,
                "price": "Free",
                "category": "markets",
            })
    return events


def scrape_sfstation_calendar(_url, ua):
    """SF Station (sfstation.com/calendar/MM-DD-YYYY) — Schema.org Event microdata across 21 days."""
    now_pt = datetime.now(PACIFIC)
    now_utc = datetime.now(timezone.utc)

    def fetch_day(offset):
        d = now_pt.date() + timedelta(days=offset)
        page_url = f"https://www.sfstation.com/calendar/{d.month:02d}-{d.day:02d}-{d.year}"
        try:
            r = _SESSION.get(page_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if r.status_code != 200:
                return []
        except Exception:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        out = []
        for card in soup.select('[itemtype*="Event"]'):
            name_el = card.find(attrs={"itemprop": "name"})
            if not name_el:
                continue
            title = name_el.get_text(" ", strip=True)
            if not title or len(title) < 3:
                continue
            full_text = card.get_text(" ", strip=True)
            h, mi, time_unk = _parse_pacific_time(full_text, default_hour=19, default_min=0)
            try:
                dt = datetime(d.year, d.month, d.day, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now_utc - timedelta(hours=6):
                continue
            # Venue from itemprop=location
            loc_el = card.find(attrs={"itemprop": "location"})
            venue = ""
            if loc_el:
                loc_name = loc_el.find(attrs={"itemprop": "name"})
                venue = loc_name.get_text(" ", strip=True) if loc_name else loc_el.get_text(" ", strip=True)
                venue = re.sub(r"^at\s+", "", venue, flags=re.I)
                venue = re.split(r"https?://|\(\d", venue)[0].strip()
            venue = venue or "San Francisco"
            # Event link
            a_ev = card.select_one('a[href*="-e"]') or card.find("a", href=True)
            ev_url = urljoin("https://www.sfstation.com", a_ev["href"]) if a_ev else page_url
            entry = {
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue[:90],
                "price": _extract_price(full_text),
                "category": guess_category(title, "community", venue=venue),
            }
            if time_unk:
                entry["_time_unknown"] = True
            out.append(entry)
        return out

    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for batch in ex.map(fetch_day, range(21)):
            for e in batch:
                key = (e["name"].lower(), e["date"][:10], e["venue"].lower())
                if key not in seen:
                    seen.add(key)
                    events.append(e)
    return events


_BIBLIO_SKIP_RE = re.compile(
    r"\b(storytime|story time|toddler|baby|babies|preschool|kindergarten|homework|tutoring|esl|english conversation|citizenship|tax help|tech help|computer help|job search|resume|read to a dog|paws to read|lunch at the library|free meal|food distribution|diaper|early closure|library closed|closed for|holiday hours)\b",
    re.I,
)


def scrape_bibliocommons_sf(url, ua, lib_id="oaklandlibrary", city_suffix="Oakland, CA", max_pages=10, tz=None):
    """BiblioCommons v2 Events API for Bay Area public libraries (book clubs, author talks, film, crafts, games)."""
    PACIFIC = tz or globals()["PACIFIC"]
    today = datetime.now(PACIFIC).date()
    end_d = today + timedelta(days=HORIZON_DAYS)
    now_utc = datetime.now(timezone.utc)
    events, seen = [], set()
    for page in range(1, max_pages + 1):
        try:
            r = _SESSION.get(
                f"https://gateway.bibliocommons.com/v2/libraries/{lib_id}/events",
                params={
                    "startDate": today.isoformat(),
                    "endDate": end_d.isoformat(),
                    "limit": 100,
                    "page": page,
                },
                headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"},
                timeout=15,
            )
            if r.status_code != 200:
                break
            data = r.json()
        except Exception:
            break
        entities = data.get("entities") or {}
        ev_map = entities.get("events") or {}
        loc_map = entities.get("locations") or {}
        if not ev_map:
            break
        for ev_id, ev in ev_map.items():
            defn = ev.get("definition") or {}
            title = (defn.get("title") or "").strip()
            raw_start = defn.get("start") or ""
            if not title or not raw_start or _BIBLIO_SKIP_RE.search(title):
                continue
            if defn.get("isCancelled"):
                continue
            try:
                parsed = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=PACIFIC)
                dt = parsed.astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now_utc - timedelta(hours=2) or dt > now_utc + timedelta(days=HORIZON_DAYS + 1):
                continue
            loc_id = defn.get("branchLocationId")
            loc_obj = loc_map.get(loc_id) or {}
            branch = (loc_obj.get("name") or f"{city_suffix.split(',')[0]} Public Library").strip()
            venue = f"{branch} ({city_suffix})" if city_suffix.split(",")[0].lower() not in branch.lower() else branch
            # Classify library events nicely (books, film, games, art, music, community)
            low = title.lower()
            if any(k in low for k in ("book club", "book group", "author", "poetry", "writing", "reading", "literary")):
                cat = "books"
            elif any(k in low for k in ("chess", "mahjong", "board game", "dungeons", "d&d", "trivia", "puzzle", "game night")):
                cat = "games"
            elif any(k in low for k in ("film", "movie", "cinema", "documentary", "screening")):
                cat = "film"
            elif any(k in low for k in ("knit", "crochet", "craft", "origami", "sewing", "watercolor", "drawing", "art ", "collage")):
                cat = "art"
            elif any(k in low for k in ("concert", "jazz", "ukulele", "music", "choir", "guitar")):
                cat = "music"
            else:
                cat = guess_category(title, "community", venue=venue)
            ev_url = f"https://{lib_id}.bibliocommons.com/events/{ev_id}"
            key = (title.lower(), dt.date().isoformat(), branch.lower())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue[:100],
                "price": "Free",
                "category": cat,
            })
        if len(ev_map) < 100:
            break
    return events


_BAY_AREA_SWING_AND_DANCE = [
    # (name, weekday 0=Mon..6=Sun, hour, minute, venue, address, lat, lng, price, url)
    ("Lindy in the Park (Free Swing Dancing)", 6, 11, 0, "Golden Gate Park (JFK Dr near de Young)", "50 Hagiwara Tea Garden Dr, San Francisco, CA 94118", 37.7715, -122.4687, "Free", "https://www.lindyinthepark.com/"),
    ("Woodchopper's Ball (Live Swing Dance)", 1, 21, 0, "Verdi Club", "2424 Mariposa St, San Francisco, CA 94110", 37.7634, -122.4063, "$15", "https://www.woodchoppersball.com/"),
    ("Cat's Corner Swing Dance Party", 2, 21, 0, "Cat's Corner (SF)", "2565 Mission St, San Francisco, CA 94110", 37.7560, -122.4188, "$15", "https://www.catscornersf.com/"),
    ("The 9:20 Special (Swing & Lindy Hop)", 3, 21, 0, "Russian Center of San Francisco", "2450 Sutter St, San Francisco, CA 94115", 37.7854, -122.4408, "$15", "https://www.920special.com/"),
    ("Wednesday Night Hop (Live Swing Dance)", 2, 20, 30, "Wednesday Night Hop (Palo Alto)", "4000 Middlefield Rd, Palo Alto, CA 94303", 37.4193, -122.1132, "$15", "https://wednesdaynighthop.com/"),
    ("Mission City Swing (West Coast Swing)", 2, 20, 0, "Mission City Swing (SF)", "3435 Cesar Chavez St, San Francisco, CA 94110", 37.7484, -122.4184, "$15", "https://www.missioncityswing.com/"),
    ("Mission Fusion Social Dance", 4, 21, 0, "Mission Fusion (SF)", "3435 Cesar Chavez St, San Francisco, CA 94110", 37.7484, -122.4184, "$15", "https://missionfusion.com/"),
    ("Cigar Bar & Grill Live Salsa Night (Fri)", 4, 21, 30, "Cigar Bar & Grill", "850 Montgomery St, San Francisco, CA 94133", 37.7971, -122.4036, "$15", "https://www.cigarbarandgrill.com/"),
    ("Cigar Bar & Grill Live Salsa Night (Sat)", 5, 21, 30, "Cigar Bar & Grill", "850 Montgomery St, San Francisco, CA 94133", 37.7971, -122.4036, "$15", "https://www.cigarbarandgrill.com/"),
    ("Space 550 Salsa & Bachata Night (Fri)", 4, 21, 30, "Space 550", "550 Barneveld Ave, San Francisco, CA 94124", 37.7438, -122.4018, "$15", "https://space550.com/"),
    ("Space 550 Salsa & Bachata Night (Sat)", 5, 21, 30, "Space 550", "550 Barneveld Ave, San Francisco, CA 94124", 37.7438, -122.4018, "$15", "https://space550.com/"),
    ("Bissap Baobab Afrobeat & Salsa Social (Fri)", 4, 22, 0, "Bissap Baobab", "2243 Mission St, San Francisco, CA 94110", 37.7610, -122.4191, "$10", "https://www.bissapbaobab.com/"),
    ("Alberto's Nightclub Salsa & Bachata (Thu)", 3, 20, 30, "Alberto's Nightclub", "736 W Dana St, Mountain View, CA 94041", 37.3924, -122.0789, "$15", "https://www.albertos.com/"),
    ("Alberto's Nightclub Salsa & Bachata (Fri)", 4, 21, 0, "Alberto's Nightclub", "736 W Dana St, Mountain View, CA 94041", 37.3924, -122.0789, "$15", "https://www.albertos.com/"),
]


def scrape_bacds(url, ua):
    """Bay Area Country Dance Society: its own feed of contra and English dances. Halls, towns and
    times differ every week. Titles read "Berkeley English: <caller>", so "Dance" is added."""
    events = scrape_ics_sf(url, ua, venue="Bay Area Country Dance Society", category="dance",
                           event_url="https://bacds.org/", use_location=True, skip_pattern=r"\bcamp\b")
    for e in events:
        series, sep, caller = e["name"].partition(":")
        if not re.search(r"\b(?:dance|ball)\b", series, re.I):
            e["name"] = f"{series} Dance{sep}{caller}"
        e["category"] = "dance"
    return events


def scrape_bay_area_swing_and_dance(_url, _ua):
    """Weekly Bay Area swing dancing, Lindy Hop, West Coast Swing, salsa, bachata, fusion & contra nights."""
    today = datetime.now(PACIFIC).date()
    events = []
    for offset in range(min(HORIZON_DAYS, 28)):
        d = today + timedelta(days=offset)
        wd = d.weekday()
        for name, target_wd, h, mi, venue, address, lat, lng, price, url in _BAY_AREA_SWING_AND_DANCE:
            if wd != target_wd:
                continue
            dt = datetime(d.year, d.month, d.day, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": url,
                "venue": venue,
                "address": address,
                "lat": lat,
                "lng": lng,
                "price": price,
                "category": "dance",
            })
    return events


_BAY_AREA_TRIVIA = [
    # (name, weekday 0=Mon..6=Sun, hour, minute, venue, address, lat, lng, url)
    ("Brainstormer Pub Quiz at Standard Deviant Brewing", 1, 19, 0, "Standard Deviant Brewing", "280 14th St, San Francisco, CA 94103", 37.7684, -122.4196, "https://www.brainstormer.com/"),
    ("Brainstormer Pub Quiz at Black Hammer Brewing", 2, 19, 0, "Black Hammer Brewing", "544 Bryant St, San Francisco, CA 94107", 37.7807, -122.3968, "https://www.brainstormer.com/"),
    ("Geeks Who Drink Trivia at Fort Point Valencia", 2, 19, 0, "Fort Point Beer Co. (Valencia)", "742 Valencia St, San Francisco, CA 94110", 37.7611, -122.4218, "https://www.geekswhodrink.com/"),
    ("Trivia Night at Woods Lowside", 2, 19, 30, "Woods Lowside", "530 Haight St, San Francisco, CA 94117", 37.7720, -122.4311, "https://www.woodsbeer.com/"),
    ("Trivia Night at Temescal Brewing (Oakland)", 1, 19, 0, "Temescal Brewing", "4115 Telegraph Ave, Oakland, CA 94609", 37.8299, -122.2647, "https://www.temescalbrewing.com/"),
    ("Brainstormer Trivia at Gilman Brewing (Berkeley)", 2, 19, 0, "Gilman Brewing Company", "912 Gilman St, Berkeley, CA 94710", 37.8797, -122.2994, "https://www.brainstormer.com/"),
    ("Geeks Who Drink Trivia at Freewheel Brewing (Redwood City)", 1, 19, 0, "Freewheel Brewing Company", "3736 Florence St, Redwood City, CA 94063", 37.4757, -122.2121, "https://www.geekswhodrink.com/"),
    ("Trivia Night at Guildhouse (San Jose)", 2, 19, 0, "Guildhouse", "420 S 1st St, San Jose, CA 95113", 37.3301, -121.8855, "https://www.guildhouse.gg/"),
    ("King Trivia at San Pedro Social (San Jose)", 1, 19, 0, "San Pedro Social", "163 W Santa Clara St, San Jose, CA 95113", 37.3357, -121.8942, "https://kingtrivia.com/"),
    ("Trivia Night at Pond Farm Brewing (San Rafael)", 2, 18, 30, "Pond Farm Brewing Co.", "1848 4th St, San Rafael, CA 94901", 37.9739, -122.5364, "https://www.pondfarmbrewing.com/"),
]


def scrape_bay_area_trivia(_url, _ua):
    """Weekly Bay Area pub trivia nights across SF, Oakland, Berkeley, Peninsula, South Bay & Marin."""
    today = datetime.now(PACIFIC).date()
    events = []
    for offset in range(min(HORIZON_DAYS, 28)):
        d = today + timedelta(days=offset)
        wd = d.weekday()
        for name, target_wd, h, mi, venue, address, lat, lng, url in _BAY_AREA_TRIVIA:
            if wd != target_wd:
                continue
            dt = datetime(d.year, d.month, d.day, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": url,
                "venue": venue,
                "address": address,
                "lat": lat,
                "lng": lng,
                "price": "Free",
                "category": "games",
            })
    return events


_BAY_AREA_BOARD_GAMES = [
    ("Open Board Game Night at The Game Post", 2, 18, 0, "The Game Post SF", "1050 Brannan St, San Francisco, CA 94103", 37.7706, -122.4083, "https://thegamepost.com/"),
    ("Board Game Social at Dogpatch Games", 3, 18, 30, "Dogpatch Games", "2490 3rd St, San Francisco, CA 94107", 37.7577, -122.3883, "https://www.dogpatch.games/"),
    ("Friday Night Magic & Tabletop at Gamescape SF", 4, 18, 30, "Gamescape SF", "333 Divisadero St, San Francisco, CA 94117", 37.7726, -122.4372, "https://www.gamescapesf.store/"),
    ("Board Game Meetup at Victory Point Cafe (Berkeley)", 1, 18, 0, "Victory Point Cafe", "1797A Shattuck Ave, Berkeley, CA 94709", 37.8750, -122.2686, "https://www.victorypointcafe.com/"),
    ("Open Tabletop & Board Games at Guildhouse (San Jose)", 3, 18, 0, "Guildhouse", "420 S 1st St, San Jose, CA 95113", 37.3301, -121.8855, "https://www.guildhouse.gg/"),
]


def scrape_bay_area_board_games(_url, _ua):
    """Weekly Bay Area board game nights & tabletop socials."""
    today = datetime.now(PACIFIC).date()
    events = []
    for offset in range(min(HORIZON_DAYS, 28)):
        d = today + timedelta(days=offset)
        wd = d.weekday()
        for name, target_wd, h, mi, venue, address, lat, lng, url in _BAY_AREA_BOARD_GAMES:
            if wd != target_wd:
                continue
            dt = datetime(d.year, d.month, d.day, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc)
            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": url,
                "venue": venue,
                "address": address,
                "lat": lat,
                "lng": lng,
                "price": "Free",
                "category": "games",
            })
    return events


_OW_DAY_MAP = {
    "MONDAY": 0, "TUESDAY": 1, "WEDNESDAY": 2, "THURSDAY": 3,
    "FRIDAY": 4, "SATURDAY": 5, "SUNDAY": 6,
}

_OW_TYPE_CAT = {
    "TRIVIA": "games",
    "KARAOKE": "karaoke",
    "COMEDY": "comedy",
    "MUSIC": "music",
    "LIVE_MUSIC": "music",
    "DANCING": "dance",
    "DANCE": "dance",
    "MARKET": "markets",
    "FARMERS_MARKET": "markets",
    "OPEN_MIC": "music",
    "GAMES": "games",
    "BOARD_GAMES": "games",
    "ART": "art",
    "FILM": "film",
}


def scrape_orange_walrus(url, ua):
    """Orange Walrus (orangewalrus.com) — curated, admin-verified SF trivia, karaoke, music, comedy & markets.
    Parses the full embedded events + venues dictionaries and expands weekly/one-time schedules."""
    resp = _SESSION.get(url or "https://www.orangewalrus.com/", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', resp.text, re.S)
    if not chunks:
        return []
    unesc = "".join(chunks).encode("utf-8").decode("unicode_escape", errors="ignore")

    # Decode balanced JSON objects keyed by UUID inside the RSC stream
    dec = json.JSONDecoder()
    venues_by_id = {}
    events_raw = []
    pos = 0
    while True:
        idx = unesc.find('{"id":"', pos)
        if idx == -1:
            break
        try:
            obj, end = dec.raw_decode(unesc, idx)
            pos = end
        except ValueError:
            pos = idx + 7
            continue
        if isinstance(obj, dict) and obj.get("id"):
            if "schedules" in obj and "venueId" in obj:
                events_raw.append(obj)
            elif "address" in obj and "name" in obj and isinstance(obj.get("address"), dict):
                venues_by_id[obj["id"]] = obj

    today = datetime.now(PACIFIC).date()
    now_utc = datetime.now(timezone.utc)
    horizon_end = today + timedelta(days=28)
    out, seen = [], set()

    for ev in events_raw:
        title = (ev.get("name") or "").strip()
        if not title:
            continue
        vobj = venues_by_id.get(ev.get("venueId")) or {}
        vname = (vobj.get("name") or "San Francisco").strip()
        addr_obj = vobj.get("address") or {}
        address = addr_obj.get("fullAddress") or addr_obj.get("shortAddress")
        coords = addr_obj.get("coordinates") or {}
        lat, lng = coords.get("lat"), coords.get("lng")

        desc = (ev.get("description") or "").strip()
        m_url = re.search(r"https?://[^\s\"'<>\\]+", desc)
        if not m_url:
            continue  # never link to orangewalrus.com; only include events with a direct venue/organizer URL
        ev_url = m_url.group(0).rstrip(".,);")
        if "orangewalrus.com" in ev_url.lower():
            continue
        ev_type = str(ev.get("type") or "").upper()
        cat = _OW_TYPE_CAT.get(ev_type) or guess_category(title, "community", venue=vname)
        price = _extract_price(desc) or ("Free" if ev_type in ("TRIVIA", "KARAOKE", "FARMERS_MARKET") else None)

        for sched in ev.get("schedules") or []:
            raw_start = sched.get("utcStartTime")
            if not raw_start:
                continue
            try:
                base_dt = datetime.fromisoformat(raw_start.replace("Z", "+00:00")).astimezone(PACIFIC)
            except ValueError:
                continue
            recs = sched.get("recurrence") or []
            occ_dates = []
            if recs:
                for rec in recs:
                    if str(rec.get("frequency") or "").upper() == "WEEKLY":
                        days = [_OW_DAY_MAP[d.upper()] for d in (rec.get("byDay") or []) if d.upper() in _OW_DAY_MAP]
                        if not days:
                            days = [base_dt.weekday()]
                        for offset in range(28):
                            cand = today + timedelta(days=offset)
                            if cand.weekday() in days:
                                occ_dates.append(cand)
            else:
                if today <= base_dt.date() <= horizon_end:
                    occ_dates.append(base_dt.date())

            for d in occ_dates:
                dt = datetime(d.year, d.month, d.day, base_dt.hour, base_dt.minute, tzinfo=PACIFIC).astimezone(timezone.utc)
                if dt < now_utc - timedelta(hours=4):
                    continue
                key = (title.lower(), dt.date().isoformat(), vname.lower())
                if key in seen:
                    continue
                seen.add(key)
                out.append({
                    "name": title[:120],
                    "date": dt.isoformat(),
                    "url": ev_url,
                    "venue": vname,
                    "address": address,
                    "lat": lat,
                    "lng": lng,
                    "price": price,
                    "category": cat,
                })
    return out


def scrape_tnew_sf(url, ua, venue=None, address=None, lat=None, lng=None, category="music", days=HORIZON_DAYS + 5):
    """Tessitura TNEW box office (secure.<venue>/events): the calendar page fills itself from a public
    POST to /api/products/productionseasons, one production per show with its performances. Used by
    Freight & Salvage. Each performance links to its own TNEW purchase page.

    The feed keeps calling a cancelled show on sale; only its purchase page says otherwise, and those pages
    answer automated reads with a bot challenge. Add a show found to be off to scrapers.CANCELLED_EVENTS."""
    base = url.split("/events")[0].rstrip("/")
    today = datetime.now(PACIFIC).date()
    body = {"productionSeasonIdFilter": [], "keywordIds": None, "keywords": [],
            "startDate": f"{today.isoformat()}T00:00", "endDate": f"{(today + timedelta(days=days)).isoformat()}T23:59"}
    resp = _SESSION.post(f"{base}/api/products/productionseasons", json=body, timeout=20,
                         headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json", "Referer": url})
    resp.raise_for_status()
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for prod in resp.json().get("productions") or []:
        for perf in prod.get("performances") or []:
            if perf.get("isPerformanceVisible") is False:
                continue
            raw_title = perf.get("performanceTitle") or prod.get("productionTitle") or ""
            # "The Fretliners<br><font ...>When The Kettle Sings Tour</font>": the act, then the tour name
            title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.split(r"<br\s*/?>", raw_title, 1)[0])).split())
            stamp = perf.get("iso8601DateString") or perf.get("performanceDate") or ""
            try:
                dt = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", stamp).replace("Z", "+00:00"))
            except ValueError:
                continue
            if not title or dt.tzinfo is None or dt < now or _CANCELLED_TITLE_RE.search(title):
                continue
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            link = perf.get("actionUrl") or prod.get("productionSeasonActionUrl") or url
            entry = {
                "name": title[:120],
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": link if str(link).startswith("http") else urljoin(base + "/", str(link)),
                "venue": venue or "",
                "address": address,
                "lat": lat,
                "lng": lng,
                "price": None,
                "category": guess_category(title, category, venue=venue or ""),
            }
            if prod.get("listingImageUrl"):
                entry["image"] = prod["listingImageUrl"]
            if perf.get("isOnSale") is False and re.search(r"sold\s*out", perf.get("performanceStatusMessage") or "", re.I):
                entry["sold_out"] = True
            events.append(entry)
    return events


_SF_PERFORMANCES_BASE = "https://sfperformances.org"
_SF_PERFORMANCES_VENUES = {
    # venue name on a show page -> (our name, address, lat, lng)
    "herbst theatre": ("Herbst Theatre", "401 Van Ness Ave, San Francisco, CA 94102", 37.7795, -122.4210),
    "presidio theatre": ("Presidio Theatre", "99 Moraga Ave, San Francisco, CA 94129", 37.7998, -122.4596),
}
_SF_PERF_DATE_RE = re.compile(r"([A-Z][a-z]{2})\s+(\d{1,2})\s*(?:\|\s*)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m", re.I)


def parse_sf_performances_calendar(html_text, today=None):
    """SF Performances' upcoming calendar: month headings (<h2>December 2026</h2>) followed by one
    listing per performance (data-link="2627/angel-blue", performers in <h3>, "Fri Dec 11 | 7:30pm").
    Returns (title, naive local datetime, show page path) in page order."""
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for month in soup.select("div.calendar-content-month"):
        head = month.find("h2")
        m = re.match(r"\s*([A-Za-z]+)\s+(\d{4})", head.get_text(" ") if head else "")
        year = int(m.group(2)) if m else None
        for card in month.select("div.listing-container-new[data-link]"):
            names = []
            for blk in card.select("h3 .performance-listing-block"):
                inst = blk.find(class_="performance-listing-instrument")
                if inst:
                    inst.extract()
                txt = " ".join(blk.get_text(" ").split())
                if txt:
                    names.append(txt)
            title = " & ".join(names) if len(names) <= 2 else ", ".join(names[:-1]) + " & " + names[-1]
            sub = card.select_one(".listing-container-performance-subhead")
            when = card.select_one(".listing-container-performance-date")
            dm = _SF_PERF_DATE_RE.search(html.unescape(when.get_text(" ")) if when else "")
            if not (title and dm and year):
                continue
            try:
                month_no = datetime.strptime(dm.group(1)[:3].title(), "%b").month
            except ValueError:
                continue
            hour = int(dm.group(3)) % 12 + (12 if dm.group(5).lower() == "p" else 0)
            local = datetime(year, month_no, int(dm.group(2)), hour, int(dm.group(4) or 0))
            sub_txt = " ".join(sub.get_text(" ").split()) if sub else ""
            if sub_txt and sub_txt.lower() not in title.lower():
                title = f"{sub_txt}: {title}"
            out.append((title, local, card["data-link"].strip("/")))
    return out


def _sf_performances_show_place(path, ua):
    """Venue, address and price printed on a show page (its JSON-LD location, then the venue line)."""
    try:
        text = fetch_text(f"{_SF_PERFORMANCES_BASE}/performances/{path}.html", headers={"User-Agent": ua})[1]
    except Exception:
        return None, None
    place = None
    m = re.search(r'"location"\s*:\s*\{[^{}]*"name"\s*:\s*"([^"]+)"', text or "")
    if m:
        place = _SF_PERFORMANCES_VENUES.get(m.group(1).strip().lower())
    if not place:
        m = re.search(r'perfinfo-venue[^>]*>\s*([^<]+)<', text or "")
        if m:
            place = _SF_PERFORMANCES_VENUES.get(" ".join(m.group(1).split()).lower())
    pm = re.search(r'perfinfo-price[^>]*>\s*([^<]+)<', text or "")
    price = None
    if pm:
        nums = [int(x) for x in re.findall(r"\$(\d+)", pm.group(1))]
        price = f"${min(nums)}+" if len(set(nums)) > 1 else (f"${nums[0]}" if nums else None)
    return place, price


def scrape_sf_performances(url, ua, today=None):
    """San Francisco Performances (chamber music, recitals, dance; mostly at Herbst Theatre): its
    performance calendar, with each show page read for the hall and price (a handful per run)."""
    _status, text = fetch_text(url, headers={"User-Agent": ua or UA_CHROME})
    today = today or datetime.now(PACIFIC).date()
    horizon = today + timedelta(days=HORIZON_DAYS)
    shows = [(t, d, p) for t, d, p in parse_sf_performances_calendar(text or "") if today <= d.date() <= horizon]
    places = {}
    for path in {p for _t, _d, p in shows}:
        places[path] = _sf_performances_show_place(path, ua or UA_CHROME)
    events = []
    for title, local, path in shows:
        place, price = places.get(path) or (None, None)
        name, address, lat, lng = place or _SF_PERFORMANCES_VENUES["herbst theatre"]
        dt = local.replace(tzinfo=PACIFIC)
        events.append({
            "name": title[:120],
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": f"{_SF_PERFORMANCES_BASE}/performances/{path}.html",
            "venue": name,
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": price,
            "category": guess_category(title, "music", venue=name),
        })
    return events


# Generic calendar engines for venues found by scripts/discover_venues.py --city sf, each set to
# read times without an offset as Pacific. (TicketWeb and the plain-HTML NYC readers that assume
# Eastern are left out.)
SF_GENERIC_SCRAPERS = {
    "tribe": functools.partial(scrape_tribe_events_api, tz=PACIFIC),
    "squarespace": scrape_squarespace_calendar,
    "jsonld": scrape_jsonld_sf,
    "ical": functools.partial(nyc_scrapers.scrape_ical, tz=PACIFIC),
    "html_cards": functools.partial(nyc_scrapers.scrape_html_cards, tz=PACIFIC),
    "dice_venue": scrape_dice_venue,
    "eventbrite_org": scrape_eventbrite_organizer,
    "wix": nyc_scrapers.scrape_wix_events,
    "withfriends": functools.partial(nyc_scrapers.scrape_withfriends, tz=PACIFIC),
    "venuepilot": functools.partial(nyc_scrapers.scrape_venuepilot, tz=PACIFIC),
    "elfsight": functools.partial(nyc_scrapers.scrape_elfsight_calendar, tz=PACIFIC),
    # One reader per ticketing platform (SF Playhouse, Z Space, Bazaar Cafe, Bankhead, The Lost Church)
    "vbo": functools.partial(nyc_scrapers.scrape_vbo_calendar, tz=PACIFIC),
    "ovationtix": functools.partial(nyc_scrapers.scrape_ovationtix_calendar, tz=PACIFIC),
    "eventon": functools.partial(nyc_scrapers.scrape_eventon, tz=PACIFIC),
    "xdgp": functools.partial(nyc_scrapers.scrape_xdgp_calendar, tz=PACIFIC),
    "patronticket_wp": functools.partial(nyc_scrapers.scrape_patronticket_wp, tz=PACIFIC),
}
SF_DISCOVERED_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sf_discovered_sources.json")


def _with_place(scraper, address=None, title_strip_re=None):
    """For engines that can't be told the venue's street address (iCal, Wix): give every event the
    address the entry names (a feed's LOCATION is often just the room's name). title_strip_re removes
    text a calendar adds to its titles (" (recurring)"); entries that then repeat are dropped."""
    strip = re.compile(title_strip_re) if title_strip_re else None

    def run(url, ua, **kwargs):
        out, seen = [], set()
        for e in scraper(url, ua, **kwargs) or []:
            if address:
                e["address"] = address
            if strip:
                e["name"] = " ".join(strip.sub(" ", e.get("name") or "").split())
                key = (e["name"].lower(), e.get("date"))
                if not e["name"] or key in seen:
                    continue
                seen.add(key)
            out.append(e)
        return out
    run.__name__ = getattr(scraper, "__name__", "discovered")
    return run


def load_sf_discovered_sources(path=SF_DISCOVERED_SOURCES_FILE):
    """Bay Area venues' own calendars, found by scripts/discover_venues.py --city sf and moved
    from "pending" to "sources" after a look."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for r in (data.get("sources") if isinstance(data, dict) else data) or []:
        engine = SF_GENERIC_SCRAPERS.get(r.get("scraper"))
        if not (engine and r.get("name") and str(r.get("url", "")).startswith(("http://", "https://"))):
            continue
        try:
            scraper = nyc_scrapers._discovered_scraper(engine, r.get("venue_name"), r.get("drop_re"), r.get("links"))
        except re.error:
            continue
        if r.get("address") or r.get("title_strip_re"):
            try:
                scraper = _with_place(scraper, r.get("address"), r.get("title_strip_re"))
            except re.error:
                continue
        entry = {"name": r["name"], "url": r["url"], "ua": UA_CHROME, "scraper": scraper,
                 "default_category": r.get("default_category"), "_discovered": True}
        kwargs = {k: v for k, v in (r.get("kwargs") or {}).items() if k in nyc_scrapers._DISCOVERED_KWARGS | {"require_time"}}
        if kwargs:
            entry["kwargs"] = kwargs
        out.append(entry)
    return out


SF_EVENTBRITE_ORGANIZERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sf_eventbrite_organizers.json")


def load_sf_eventbrite_sources(path=SF_EVENTBRITE_ORGANIZERS_FILE):
    """Bay Area Eventbrite organizers found by scripts/discover_eventbrite.py --city sf (2+ upcoming
    in-person Bay Area events when added); each is read through its own organizer feed."""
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
            "scraper": scrape_eventbrite_organizer_sf if kind == "organizers" else scrape_eventbrite_organizer,
            "kwargs": {"category": r.get("category") or "community"} if kind == "organizers" else {},
            "default_category": r.get("category") or "community",
        })
    return out


SF_MEETUP_GROUPS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sf_meetup_groups.json")


def _load_sf_meetup_group_sources(path=SF_MEETUP_GROUPS_FILE):
    """Bay Area Meetup groups read from their own event pages, so each group's full upcoming
    list is included (the keyword searches only surface a few events per group)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out, seen = [], set()
    for g in data.get("groups") or []:
        slug = str(g.get("slug") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", slug) or slug.lower() in seen:
            continue
        seen.add(slug.lower())
        out.append({
            "name": f"Meetup group: {slug}",
            "url": f"https://www.meetup.com/{slug}/events/",
            "ua": UA_CHROME,
            "scraper": scrape_meetup,
            "default_category": g.get("category") or "community",
        })
    return out


SF_MEETUP_GROUP_SOURCES = _load_sf_meetup_group_sources()

# Big multi-week holiday displays that no feed lists day by day. Dates and hours checked on the
# event's own site on 2026-12-10; update them each November.
SF_SEASONAL_DISPLAYS = [
    {"name": "The Great Dickens Christmas Fair", "url": "https://dickensfair.com/", "ua": UA_CHROME, "scraper": nyc_scrapers.scrape_seasonal_nights,
     "kwargs": {"name": "The Great Dickens Christmas Fair", "venue": "Cow Palace", "address": "2600 Geneva Ave, Daly City, CA 94014",
                "start": "2026-11-21", "end": "2026-12-20", "open_time": "10:00", "close_time": "18:00", "weekdays": (5, 6),
                "category": "experiences", "lat": 37.7068, "lng": -122.4194, "tz": "America/Los_Angeles",
                "description": "Four acres of the Cow Palace turned into lamp-lit Victorian London: theatres, pubs, "
                               "dance parties, carolers and hundreds of costumed characters and shops. Weekends through Dec 20."}},
]

SF_VENUES = [
    # --- Bay Area Primary Ticketing & Direct-Link Lead Feeds ---
    *SF_SEASONAL_DISPLAYS,
    {"name": "Ticketmaster (Bay Area)", "url": "https://www.ticketmaster.com/discover/san-francisco", "ua": UA_CHROME, "scraper": scrape_ticketmaster_sf},
    {"name": "Bay Area Direct Venues (via DoTheBay leads)", "url": "https://dothebay.com/events/today", "ua": UA_CHROME, "scraper": scrape_dothebay_calendar},
    {"name": "Resident Advisor (SF Bay Area)", "url": "https://ra.co/events/us/sanfrancisco", "ua": UA_CHROME, "scraper": scrape_resident_advisor_sf},
    {"name": "Dice.fm (San Francisco)", "url": "https://dice.fm/browse/san-francisco", "ua": UA_CHROME, "scraper": scrape_dice_sf},
    {"name": "Luma (SF Bay Area)", "url": "https://lu.ma/sf", "ua": UA_CHROME, "scraper": scrape_luma_sf},
    {"name": "Luma calendars (SF Bay Area)", "url": "https://lu.ma/sf", "ua": UA_CHROME, "scraper": scrape_luma_calendars_sf},
    {"name": "Bay Area Electronic Tickets (via 19hz leads)", "url": "https://19hz.info/eventlisting_BayArea.php", "ua": UA_CHROME, "scraper": scrape_19hz_bay_area},
    {"name": "Bay Area Direct Events (via Funcheap leads)", "url": "https://sf.funcheap.com/today/", "ua": UA_CHROME, "scraper": scrape_funcheap_sf},
    # --- Live-Verified Direct SF Bay Area Venue Pages (replaces Orange Walrus) ---
    *SF_DIRECT_VENUE_PAGE_SOURCES,
    # Note: scrape_sfstation_calendar is kept in this module as an optional backup only;
    # primary venues (SFMOMA, Grace Cathedral, Balboa, SF Heritage, etc.) are scraped directly below.
    # --- Bay Area Meetup Groups (Dancing, Hiking, Board Games, Book Clubs, Run Clubs, Comedy, Tech) ---
    {"name": "Meetup: SF Social & Events", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Dancing", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=dancing", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Hiking & Outdoors", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=hiking", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Board Games & Trivia", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=board%20games", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Book Clubs", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=book%20club", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Run Clubs", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=running", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Comedy", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=comedy", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: SF Tech & AI", "url": "https://www.meetup.com/find/?location=us--ca--San%20Francisco&source=EVENTS&keywords=ai", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: Oakland & East Bay", "url": "https://www.meetup.com/find/?location=us--ca--Oakland&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup},
    {"name": "Meetup: San Jose & South Bay", "url": "https://www.meetup.com/find/?location=us--ca--San%20Jose&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup},
    # --- Bay Area Public Libraries (Book Clubs, Author Talks, Film, Crafts, Games) ---
    {"name": "Oakland Public Library", "url": "https://oaklandlibrary.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "oaklandlibrary", "city_suffix": "Oakland, CA", "max_pages": 10}},
    {"name": "San Jose Public Library", "url": "https://sjpl.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "sjpl", "city_suffix": "San Jose, CA", "max_pages": 10}},
    {"name": "San Mateo County Libraries", "url": "https://smcl.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "smcl", "city_suffix": "San Mateo County, CA", "max_pages": 10}},
    {"name": "Santa Clara County Library", "url": "https://sccl.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "sccl", "city_suffix": "Santa Clara County, CA", "max_pages": 10}},
    {"name": "Marin County Free Library", "url": "https://marinlibrary.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "marinlibrary", "city_suffix": "Marin County, CA", "max_pages": 10}},
    # --- Bay Area Social Dancing, Swing, Trivia & Board Games ---
    {"name": "Bay Area Swing & Social Dancing", "url": "https://www.lindyinthepark.com/", "ua": UA_CHROME, "scraper": scrape_bay_area_swing_and_dance},
    {"name": "Bay Area Country Dance Society", "url": "https://bacds.org/ical", "ua": UA_CHROME, "scraper": scrape_bacds},
    {"name": "Bay Area Pub Trivia", "url": "https://www.brainstormer.com/", "ua": UA_CHROME, "scraper": scrape_bay_area_trivia},
    {"name": "Bay Area Board Games", "url": "https://thegamepost.com/", "ua": UA_CHROME, "scraper": scrape_bay_area_board_games},
    # --- Direct Bay Area Venue Scrapers ---
    {"name": "Alamo Drafthouse SF", "url": "https://drafthouse.com/s/mother/v2/schedule/market/sf", "ua": UA_CHROME, "scraper": scrape_alamo_sf},
    {"name": "The Chapel", "url": "https://thechapelsf.com/music/", "ua": UA_CHROME, "scraper": scrape_seetickets_wp_sf, "kwargs": {"venue": "The Chapel", "address": "777 Valencia St, San Francisco, CA 94110", "lat": 37.7605, "lng": -122.4214}},
    {"name": "Great American Music Hall", "url": "https://gamh.com/calendar/", "ua": UA_CHROME, "scraper": scrape_seetickets_wp_sf, "kwargs": {"venue": "Great American Music Hall", "address": "859 O'Farrell St, San Francisco, CA 94109", "lat": 37.7850, "lng": -122.4188}},
    {"name": "Brick & Mortar Music Hall", "url": "https://www.brickandmortarmusic.com/calendar/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "Brick & Mortar Music Hall", "address": "1710 Mission St, San Francisco, CA 94103", "lat": 37.7697, "lng": -122.4202}},
    {"name": "August Hall", "url": "https://www.augusthallsf.com/calendar/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "August Hall", "address": "420 Mason St, San Francisco, CA 94102", "lat": 37.7875, "lng": -122.4099}},
    {"name": "Neck of the Woods", "url": "https://www.neckofthewoodssf.com/calendar/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "Neck of the Woods", "address": "406 Clement St, San Francisco, CA 94118", "lat": 37.7831, "lng": -122.4637}},
    {"name": "Bimbo's 365 Club", "url": "https://www.bimbos365club.com/shows/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "Bimbo's 365 Club", "address": "1025 Columbus Ave, San Francisco, CA 94133", "lat": 37.8037, "lng": -122.4158}},
    {"name": "The New Parish (Oakland)", "url": "https://thenewparish.com/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "The New Parish", "address": "1743 San Pablo Ave, Oakland, CA 94612", "lat": 37.8080, "lng": -122.2738}},
    {"name": "Crybaby (Oakland)", "url": "https://crybaby.live/events", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "Crybaby", "address": "1928 Telegraph Ave, Oakland, CA 94612", "lat": 37.8087, "lng": -122.2699}},
    {"name": "The Warfield", "url": "https://www.thewarfieldtheatre.com/events", "ua": UA_CHROME, "scraper": scrape_aeg_axs_sf, "kwargs": {"venue": "The Warfield", "address": "982 Market St, San Francisco, CA 94102", "lat": 37.7827, "lng": -122.4102}},
    {"name": "Bottom of the Hill", "url": "https://www.bottomofthehill.com/RSS.xml", "ua": UA_CHROME, "scraper": scrape_bottom_of_the_hill},
    {"name": "Roxie Theater", "url": "https://roxie.com/calendar/", "ua": UA_CHROME, "scraper": scrape_roxie_theater},
    {"name": "Balboa Theater", "url": "https://www.balboamovies.com/calendar-of-events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "Balboa Theater", "address": "3630 Balboa St, San Francisco, CA 94121"}},
    {"name": "4 Star Theater", "url": "https://www.4-star-movies.com/calendar-of-events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "4 Star Theater", "address": "2200 Clement St, San Francisco, CA 94121"}},
    {"name": "Cornerstone Berkeley", "url": "https://cornerstoneberkeley.com/events/", "ua": UA_CHROME, "scraper": scrape_jsonld_sf, "kwargs": {"venue": "Cornerstone Berkeley", "address": "2367 Shattuck Ave, Berkeley, CA 94704", "lat": 37.8662, "lng": -122.2675}},
    {"name": "Felton Music Hall", "url": "https://feltonmusichall.com/events/", "ua": UA_CHROME, "scraper": scrape_jsonld_sf, "kwargs": {"venue": "Felton Music Hall", "address": "6275 Hwy 9, Felton, CA 95018", "lat": 37.0513, "lng": -122.0734}},
    {"name": "The Catalyst (Santa Cruz)", "url": "https://catalystclub.com/events/", "ua": UA_CHROME, "scraper": scrape_rhp_events_sf, "kwargs": {"venue": "The Catalyst", "address": "1101 Pacific Ave, Santa Cruz, CA 95060", "lat": 36.9718, "lng": -122.0258}},
    {"name": "Sweetwater Music Hall", "url": "https://sweetwatermusichall.org/", "ua": UA_CHROME, "scraper": scrape_rhp_events_sf, "kwargs": {"venue": "Sweetwater Music Hall", "address": "19 Corte Madera Ave, Mill Valley, CA 94941", "lat": 37.9056, "lng": -122.5484}},
    # --- Wave 2 Direct Bay Area Venues ---
    {"name": "The Independent", "url": "https://www.theindependentsf.com/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "The Independent", "address": "628 Divisadero St, San Francisco, CA 94117", "lat": 37.7755, "lng": -122.4376}},
    {"name": "Uptown Theatre Napa", "url": "https://uptowntheatrenapa.com/events/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "Uptown Theatre Napa", "address": "1350 3rd St, Napa, CA 94559", "lat": 38.2975, "lng": -122.2886}},
    {"name": "Thee Stork Club (Oakland)", "url": "https://www.theestorkclub.com/", "ua": UA_CHROME, "scraper": scrape_seetickets_wp_sf, "kwargs": {"venue": "Thee Stork Club", "address": "2330 Telegraph Ave, Oakland, CA 94612", "lat": 37.8127, "lng": -122.2683}},
    {"name": "Yoshi's Oakland", "url": "https://yoshis.com/events", "ua": UA_CHROME, "scraper": scrape_yoshis_oakland},
    {"name": "Cafe Du Nord & Swedish American Hall", "url": "https://www.cafedunord.com/shows", "ua": UA_CHROME, "scraper": scrape_cafe_du_nord},
    {"name": "1015 Folsom", "url": "https://1015.com/calendar/", "ua": UA_CHROME, "scraper": scrape_1015_folsom},
    {"name": "The Knockout", "url": "https://dice.fm/venue/the-knockout-3neg", "ua": UA_CHROME, "scraper": scrape_dice_venue},
    {"name": "Kilowatt SF", "url": "https://dice.fm/venue/kilowatt-v9v6", "ua": UA_CHROME, "scraper": scrape_dice_venue},
    {"name": "Halcyon SF", "url": "https://dice.fm/venue/halcyon-sf-mabv", "ua": UA_CHROME, "scraper": scrape_dice_venue},
    {"name": "The Lab SF", "url": "https://dice.fm/venue/the-lab-bogk", "ua": UA_CHROME, "scraper": scrape_dice_venue},
    {"name": "Cat Club SF", "url": "https://www.sfcatclub.com/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "Cat Club", "address": "1190 Folsom St, San Francisco, CA 94103"}},
    # --- Wave 3 Direct Bay Area Cultural, Comedy & Regional Venues ---
    {"name": "Fort Mason Center", "url": "https://fortmason.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 3}},
    {"name": "JCCSF", "url": "https://www.jccsf.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 3}},
    {"name": "Kuumbwa Jazz (Santa Cruz)", "url": "https://www.kuumbwajazz.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Luther Burbank Center (Santa Rosa)", "url": "https://lutherburbankcenter.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "SF Heritage", "url": "https://www.sfheritage.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 1}},
    # --- Wave 4/5/6 Direct Comedy, Performing Arts, Museums & Talks ---
    {"name": "San Jose Improv", "url": "https://improv.com/sanjose/calendar/", "ua": UA_CHROME, "scraper": scrape_sj_improv},
    {"name": "SFMOMA", "url": "https://www.sfmoma.org/events/", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": 'a[href*="/event/"]', "venue": "SFMOMA", "address": "151 3rd St, San Francisco, CA 94103", "lat": 37.7857, "lng": -122.4011, "category": "art", "default_hour": 14}},
    {"name": "Exploratorium", "url": "https://www.exploratorium.edu/visit/calendar", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": ".card", "venue": "Exploratorium", "address": "Pier 15, San Francisco, CA 94111", "lat": 37.8017, "lng": -122.3973, "category": "art", "default_hour": 13}},
    {"name": "City Arts & Lectures", "url": "https://www.cityarts.net/events/", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": ".event", "venue": "Sydney Goldstein Theater", "address": "275 Hayes St, San Francisco, CA 94102", "lat": 37.7770, "lng": -122.4209, "category": "books", "default_hour": 19}},
    # --- Wave 7/8/9/10 Direct SF Nightlife, East/South/North Bay & Markets ---
    {"name": "Beaux SF", "url": "https://www.beauxsf.com/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "Beaux SF", "address": "2344 Market St, San Francisco, CA 94114"}},
    {"name": "Boom Boom Room", "url": "https://boomboomroom.com/", "ua": UA_CHROME, "scraper": scrape_rhp_events_sf, "kwargs": {"venue": "Boom Boom Room", "address": "1601 Fillmore St, San Francisco, CA 94115", "lat": 37.7844, "lng": -122.4331}},
    {"name": "Madrone Art Bar", "url": "https://www.madroneartbar.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Hawthorn SF", "url": "https://hawthornsf.com/events/", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": "article, .event, .card, .tribe-events-calendar-list__event", "venue": "Hawthorn SF", "address": "46 Geary St, San Francisco, CA 94108", "lat": 37.7879, "lng": -122.4043, "category": "nightlife", "default_hour": 22}},
    {"name": "Feinstein's at the Nikko", "url": "https://www.feinsteinssf.com/", "ua": UA_CHROME, "scraper": scrape_tw_plugin_sf, "kwargs": {"venue": "Feinstein's at the Nikko", "address": "222 Mason St, San Francisco, CA 94102", "lat": 37.7859, "lng": -122.4093}},
    {"name": "The Starry Plough (Berkeley)", "url": "https://www.thestarryplough.com/", "ua": UA_CHROME, "scraper": scrape_rhp_events_sf, "kwargs": {"venue": "The Starry Plough", "address": "3101 Shattuck Ave, Berkeley, CA 94705", "lat": 37.8529, "lng": -122.2660}},
    {"name": "Chabot Space & Science Center", "url": "https://chabotspace.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Rio Theatre (Santa Cruz)", "url": "https://www.riotheatre.com/events-2", "ua": UA_CHROME, "scraper": scrape_sqsp_eventlist_sf, "kwargs": {"venue": "Rio Theatre", "address": "1205 Soquel Ave, Santa Cruz, CA 95062", "lat": 36.9795, "lng": -122.0080}},
    {"name": "Yerba Buena Gardens Festival", "url": "https://ybgfestival.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Sonoma Community Center", "url": "https://sonomacommunitycenter.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Grace Cathedral (SF)", "url": "https://gracecathedral.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 3}},
    {"name": "Mayes Oyster House (SF)", "url": "https://www.mayessf.com/upcoming-events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "Mayes Oyster House", "address": "1233 Polk St, San Francisco, CA 94109"}},
    {"name": "Bay Area Farmers Markets", "url": "https://foodwise.org/markets/ferry-plaza-farmers-market/", "ua": UA_CHROME, "scraper": scrape_bay_area_farmers_markets},
    # --- Wave 11: Direct Individual Bay Area Venues Extracted from DoTheBay & Funcheap ---
    {"name": "Make-Out Room", "url": "https://www.makeoutroom.com/events", "ua": UA_CHROME, "scraper": scrape_make_out_room},
    {"name": "El Rio", "url": "https://www.elriosf.com/", "ua": UA_CHROME, "scraper": scrape_tockify_sf, "kwargs": {"calname": "elriosf2", "venue": "El Rio", "address": "3158 Mission St, San Francisco, CA 94110", "lat": 37.7467, "lng": -122.4193, "category": "nightlife"}},
    {"name": "Mothership", "url": "https://www.mothershipbar.com/calendar", "ua": UA_CHROME, "scraper": scrape_tockify_sf, "kwargs": {"calname": "mothership", "venue": "Mothership", "address": "3152 Mission St, San Francisco, CA 94110", "lat": 37.7469, "lng": -122.4191, "category": "nightlife"}},
    {"name": "Freight & Salvage", "url": "https://secure.thefreight.org/events", "ua": UA_CHROME, "scraper": scrape_tnew_sf, "kwargs": {"venue": "Freight & Salvage", "address": "2020 Addison St, Berkeley, CA 94704", "lat": 37.8710, "lng": -122.2694, "category": "music"}},
    {"name": "San Francisco Performances", "url": "https://sfperformances.org/performances/performance-calendar.html", "ua": UA_CHROME, "scraper": scrape_sf_performances},
    {"name": "Public Works", "url": "https://publicsf.com/", "ua": UA_CHROME, "scraper": scrape_public_works},
    {"name": "The Midway", "url": "https://themidwaysf.com/events/", "ua": UA_CHROME, "scraper": scrape_jsonld_sf, "kwargs": {"venue": "The Midway", "address": "900 Marin St, San Francisco, CA 94124", "lat": 37.7489, "lng": -122.3858, "category": "nightlife"}},
    {"name": "Fox Theater Oakland", "url": "https://thefoxoakland.com/listing/", "ua": UA_CHROME, "scraper": scrape_fox_theater_oakland},
    {"name": "The UC Theatre (Berkeley)", "url": "https://theuctheatre.org/events", "ua": UA_CHROME, "scraper": scrape_uc_theatre},
    {"name": "SF Public Library", "url": "https://sfpl.org/events", "ua": UA_CHROME, "scraper": scrape_sfpl_events},
    {"name": "Great Star Theater", "url": "https://www.greatstartheater.org/events", "ua": UA_CHROME, "scraper": scrape_jsonld_sf, "kwargs": {"venue": "Great Star Theater", "address": "636 Jackson St, San Francisco, CA 94133", "lat": 37.7960, "lng": -122.4060, "category": "theater"}},
    {"name": "Verdi Club", "url": "https://verdiclub.net/calendar/", "ua": UA_CHROME, "scraper": scrape_jsonld_sf, "kwargs": {"venue": "Verdi Club", "address": "2424 Mariposa St, San Francisco, CA 94110", "lat": 37.7634, "lng": -122.4050, "category": "dance"}},
    {"name": "Mr. Tipple's Jazz Club", "url": "https://mrtipplessf.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Keys Jazz Bistro", "url": "https://keysjazzbistro.com/calendar/", "ua": UA_CHROME, "scraper": scrape_ics_sf, "kwargs": {"venue": "Keys Jazz Bistro", "address": "498 Broadway, San Francisco, CA 94133", "lat": 37.7980, "lng": -122.4054, "category": "music", "event_url": "https://keysjazzbistro.com/"}},
    {"name": "Bird & Beckett Books & Records", "url": "https://birdbeckett.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Ace Makerspace (Oakland)", "url": "https://www.acemakerspace.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 2}},
    {"name": "Hotel Utah Saloon", "url": "https://www.hotelutah.com/calendar", "ua": UA_CHROME, "scraper": scrape_seetickets_wp_sf, "kwargs": {"venue": "Hotel Utah Saloon", "address": "500 4th St, San Francisco, CA 94107", "lat": 37.7796, "lng": -122.3980, "category": "music"}},
    {"name": "The Stud", "url": "https://www.studsf.com/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "The Stud", "address": "1123 Folsom St, San Francisco, CA 94103"}},
    {"name": "Church of Clown", "url": "https://www.churchofclown.org/events", "ua": UA_CHROME, "scraper": scrape_sqsp_eventlist_sf, "kwargs": {"venue": "Church of Clown", "address": "2400 Bayshore Blvd, San Francisco, CA 94134", "lat": 37.7105, "lng": -122.4017, "category": "comedy"}},
    {"name": "All Out Comedy Theater (Oakland)", "url": "https://www.alloutcomedytheater.com/calendarcomedyshowsandimprovclasses", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "kwargs": {"venue": "All Out Comedy Theater", "address": "2550 Telegraph Ave, Oakland, CA 94612"}},
    {"name": "Endgames Improv", "url": "https://www.eventbrite.com/o/endgames-improv-1465732808", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Endgames Improv", "address": "2965 Mission St, San Francisco, CA 94110", "lat": 37.7497, "lng": -122.4184, "category": "comedy"}},
    {"name": "BATS Improv", "url": "https://www.eventbrite.com/o/bats-improv-shows-120768857464", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "BATS Improv (Fort Mason)", "address": "2 Marina Blvd, Building B, San Francisco, CA 94123", "lat": 37.8066, "lng": -122.4316, "category": "comedy"}},
    {"name": "The Function SF & HellaFunny", "url": "https://www.eventbrite.com/o/funcheap-474182202", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "The Function SF", "address": "1414 Market St, San Francisco, CA 94102", "lat": 37.7764, "lng": -122.4176, "category": "comedy"}},
    {"name": "Manny's SF", "url": "https://www.eventbrite.com/o/mannys-15114280512", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Manny's", "address": "3092 16th St, San Francisco, CA 94103", "lat": 37.7649, "lng": -122.4214, "category": "community"}},
    {"name": "Montalvo Arts Center (Saratoga)", "url": "https://montalvoarts.org/events/", "ua": UA_CHROME, "scraper": scrape_jsonld_sf, "kwargs": {"venue": "Montalvo Arts Center", "address": "15400 Montalvo Rd, Saratoga, CA 95070", "lat": 37.2452, "lng": -122.0297, "category": "art"}},
    {"name": "KALW Live", "url": "https://www.kalw.org/events", "ua": UA_CHROME, "scraper": scrape_tockify_sf, "kwargs": {"calname": "kalwevents", "venue": "KALW @ 220 Montgomery", "address": "220 Montgomery St, San Francisco, CA 94104", "lat": 37.7913, "lng": -122.4021, "category": "community"}},
    # --- Bookstores & literary series (several bookstore sites sit behind bot challenges, so their
    # own Eventbrite organizer pages are read instead) ---
    {"name": "City Lights Booksellers", "url": "https://citylights.com/events/", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": ".list-item-block", "venue": "City Lights Booksellers", "address": "261 Columbus Ave, San Francisco, CA 94133", "lat": 37.7976, "lng": -122.4065, "category": "books", "default_hour": 19, "skip_pattern": r"\bvirtual\b|\bonline\b|cancell?ed|postponed"}},
    {"name": "Commonwealth Club World Affairs", "url": "https://www.commonwealthclub.org/events", "ua": UA_CHROME, "scraper": scrape_commonwealth_club},
    {"name": "Green Apple Books", "url": "https://www.eventbrite.com/o/green-apple-books-11074726194", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Green Apple Books", "address": "506 Clement St, San Francisco, CA 94118", "lat": 37.7830, "lng": -122.4646, "category": "books"}},
    {"name": "Kepler's Books (Menlo Park)", "url": "https://www.eventbrite.com/o/keplers-literary-foundation-14991305672", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Kepler's Books", "address": "1010 El Camino Real, Menlo Park, CA 94025", "lat": 37.4532, "lng": -122.1823, "category": "books"}},
    {"name": "Mrs. Dalloway's (Berkeley)", "url": "https://www.eventbrite.com/o/mrs-dalloways-bookstore-13030840813", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Mrs. Dalloway's", "address": "2904 College Ave, Berkeley, CA 94705", "lat": 37.8579, "lng": -122.2529, "category": "books"}},
    {"name": "Books Inc.", "url": "https://www.eventbrite.com/o/books-inc-3949156935", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Books Inc.", "category": "books"}},
    {"name": "BookShop West Portal", "url": "https://www.eventbrite.com/o/bookshop-west-portal-32731255103", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "BookShop West Portal", "address": "80 W Portal Ave, San Francisco, CA 94127", "lat": 37.7405, "lng": -122.4664, "category": "books"}},
    {"name": "Mechanics' Institute", "url": "https://www.eventbrite.com/o/mechanics-institute-2495482952", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Mechanics' Institute", "address": "57 Post St, San Francisco, CA 94104", "lat": 37.7888, "lng": -122.4029, "category": "books"}},
    {"name": "Litquake", "url": "https://www.eventbrite.com/o/litquake-san-franciscos-literary-festival-30198999532", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer_sf, "kwargs": {"venue": "Litquake", "category": "books"}},
    # --- Public city, parks & museum calendars ---
    {"name": "Salesforce Park", "url": "https://www.tjpa.org/calendar/ical", "ua": UA_CHROME, "scraper": scrape_ics_sf, "kwargs": {"venue": "Salesforce Park", "address": "425 Mission St, San Francisco, CA 94105", "lat": 37.7897, "lng": -122.3966, "category": "community", "event_url": "https://www.tjpa.org/salesforce-transit-center/activities", "skip_pattern": r"recess cart|^(christmas|new year'?s|thanksgiving|memorial|labor|independence|veterans) day\b"}},
    {"name": "SF Rec & Park: Mobile Rec", "url": "https://recpark.sf.gov/common/modules/iCalendar/iCalendar.aspx?catID=30&feed=calendar", "ua": UA_CHROME, "scraper": scrape_ics_sf, "kwargs": {"venue": "SF Rec & Park", "category": "family", "event_url": "https://recpark.sf.gov/Calendar.aspx?CID=30", "use_location": True}},
    {"name": "SF Rec & Park: Volunteer Days", "url": "https://recpark.sf.gov/common/modules/iCalendar/iCalendar.aspx?catID=29&feed=calendar", "ua": UA_CHROME, "scraper": scrape_ics_sf, "kwargs": {"venue": "SF Rec & Park", "category": "outdoors", "event_url": "https://recpark.sf.gov/Calendar.aspx?CID=29", "use_location": True}},
    {"name": "Gardens of Golden Gate Park", "url": "https://gggp.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "kwargs": {"only_nyc": False, "tz": PACIFIC, "max_pages": 3}},
    {"name": "BAMPFA (Berkeley)", "url": "https://bampfa.org/events/upcoming.ics", "ua": UA_CHROME, "scraper": scrape_ics_sf, "kwargs": {"venue": "BAMPFA", "address": "2155 Center St, Berkeley, CA 94704", "lat": 37.8705, "lng": -122.2662, "category": "film", "event_url": "https://bampfa.org/visit/calendar"}},
    {"name": "City of Berkeley Events", "url": "https://berkeleyca.gov/community-recreation/events", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": ".featured-event-item, .views-row", "venue": "City of Berkeley", "address": "Berkeley, CA", "category": "community", "default_hour": 12, "skip_pattern": r"\bvirtual\b|\bzoom\b|commission|council|hearing|budget"}},
    {"name": "Computer History Museum", "url": "https://computerhistory.org/events/", "ua": UA_CHROME, "scraper": scrape_generic_cards_sf, "kwargs": {"selector": "ul.events-list li", "venue": "Computer History Museum", "address": "1401 N Shoreline Blvd, Mountain View, CA 94043", "lat": 37.4143, "lng": -122.0775, "category": "community", "default_hour": 19}},
    {"name": "Contra Costa County Library", "url": "https://ccclib.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "ccclib", "city_suffix": "Contra Costa County, CA", "max_pages": 10}},
    {"name": "Alameda County Library", "url": "https://aclibrary.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "aclibrary", "city_suffix": "Alameda County, CA", "max_pages": 10}},
    {"name": "Palo Alto City Library", "url": "https://paloalto.bibliocommons.com/v2/events", "ua": UA_CHROME, "scraper": scrape_bibliocommons_sf, "kwargs": {"lib_id": "paloalto", "city_suffix": "Palo Alto, CA", "max_pages": 10}},
    # --- University calendars (public programs only; see sf_campus_calendars) ---
    {"name": "Stanford Events", "url": "https://events.stanford.edu/api/2/events", "ua": UA_CHROME, "scraper": scrape_localist, "kwargs": {"school": "Stanford", "default_venue": "Stanford University", "city": "Stanford, CA"}, "default_category": "talks"},
    {"name": "San Jose State Events", "url": "https://events.sjsu.edu/api/2/events", "ua": UA_CHROME, "scraper": scrape_localist, "kwargs": {"school": "SJSU", "default_venue": "San Jose State University", "city": "San Jose, CA"}, "default_category": "music"},
    {"name": "UCSF Events", "url": "https://calendar.ucsf.edu/api/2/events", "ua": UA_CHROME, "scraper": scrape_localist, "kwargs": {"school": "UCSF", "default_venue": "UCSF", "city": "San Francisco, CA"}},
    {"name": "UC Berkeley Events", "url": "https://events.berkeley.edu/live/json/events", "ua": UA_CHROME, "scraper": scrape_livewhale, "kwargs": {"school": "UC Berkeley", "default_venue": "UC Berkeley", "address": "Berkeley, CA 94720", "lat": 37.8719, "lng": -122.2585}},
    *SF_MEETUP_GROUP_SOURCES,
]
_SF_SOURCE_NAMES = {v["name"].lower() for v in SF_VENUES}
SF_VENUES += [v for v in load_sf_discovered_sources() if v["name"].lower() not in _SF_SOURCE_NAMES]
_SF_EB_IDS = {m.group(1) for v in SF_VENUES
              for m in [re.search(r"eventbrite\.com/(?:o/(?:[a-z0-9-]+-)?|api/v3/organizers/)(\d{6,})", v.get("url") or "")] if m}
SF_VENUES += [v for v in load_sf_eventbrite_sources()
              if v["name"].lower() not in _SF_SOURCE_NAMES and re.search(r"/(\d+)/events/$", v["url"]).group(1) not in _SF_EB_IDS]


def _sf_cache_path(vname):
    slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", vname).strip("_").lower()
    return os.path.join(SF_CACHE_DIR, f"{slug}.json")


# Placeholder venue names the shared NYC scrapers (Meetup, Dice, DoNYC-style feeds) fall back to
# when a listing has no venue. On the Bay Area page they would read as NYC listings.
_NYC_PLACEHOLDER_VENUES = (
    (re.compile(r"^NYC Meetup \((.+)\)$"), r"Meetup (\1)"),
    (re.compile(r"^NYC Community Location$"), "Bay Area Community Location"),
    (re.compile(r"^NYC Venue( \(.+\))?$"), r"Bay Area Venue\1"),
)


def _debrand_nyc(ev):
    """Rewrite NYC placeholder venue names and NYC Google-search fallback links for the SF page."""
    venue = ev.get("venue") or ""
    for pat, repl in _NYC_PLACEHOLDER_VENUES:
        if pat.match(venue):
            ev["venue"] = pat.sub(repl, venue)
            break
    url = ev.get("url") or ""
    if "google.com/search" in url and "+NYC" in url:
        ev["url"] = url.replace("+NYC", "+San+Francisco+Bay+Area")
    return ev


def _scrape_sf_one(v, force=False, ttl=3 * 3600):
    vname = v["name"]
    cpath = _sf_cache_path(vname)
    cached_events = None
    if not force and os.path.exists(cpath):
        try:
            with open(cpath, "r", encoding="utf-8") as f:
                blob = json.load(f)
            if time.time() - blob.get("ts", 0) < ttl:
                return {"venue": vname, "venue_url": v["url"], "events": [_debrand_nyc(e) for e in blob.get("events") or []], "error": None}
            cached_events = blob.get("events")
        except Exception:
            pass

    t0 = time.time()
    try:
        kw = v.get("kwargs") or {}
        raw = v["scraper"](v["url"], v.get("ua") or UA_CHROME, **kw)
        evs = [
            _debrand_nyc(e) for e in (raw or [])
            if _is_within_sf_horizon(e) and _near_bay_area(e) and not is_blocked_aggregator_url(e.get("url"))
        ]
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
        print(f"  [SF] {vname}: {len(evs)} events ({time.time() - t0:.1f}s)")
        return {"venue": vname, "venue_url": v["url"], "events": evs, "error": None}
    except Exception as exc:
        print(f"  [SF] {vname} ERROR: {exc}")
        if cached_events:
            return {"venue": vname, "venue_url": v["url"], "events": cached_events, "error": f"stale cache ({exc})"}
        return {"venue": vname, "venue_url": v["url"], "events": [], "error": str(exc)}


def get_all_sf_events(force=False):
    """Scrape all SF Bay Area sources in parallel and return the standard site payload."""
    print(f"Scraping {len(SF_VENUES)} SF Bay Area sources...")
    results = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(_scrape_sf_one, v, force): v for v in SF_VENUES}
        for fut in as_completed(futs):
            results.append(fut.result())
    # Preserve deterministic order matching SF_VENUES
    order = {v["name"]: i for i, v in enumerate(SF_VENUES)}
    results.sort(key=lambda r: order.get(r["venue"], 999))
    nyc_scrapers.drop_cancelled_events(results, tz=PACIFIC)
    try:
        nyc_scrapers.drop_online_only(results, lambda url: nyc_scrapers.fetch_text(url, headers={"User-Agent": UA_CHROME})[1],
                                      os.path.join(SF_CACHE_DIR, "_online_pages.json"))
    except Exception as exc:
        print(f"  [SF] online check failed: {exc}")
    return {
        "city": "sf",
        "venues": results,
        "weather": fetch_sf_weather(),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }
