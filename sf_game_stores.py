"""Bay Area board game shops and cafes, each read from the store's own calendar.

These replaced a hand-typed table of five weekly nights. Checked on 2026-12-21, none of the five was
right: one linked to a video game news site, one shop had moved, and the others had the wrong day or a
night the store does not run. The stores post their holiday closures in different places, so each
reader also looks for those and lists nothing while the store is shut.
"""

import html
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from scrapers import HORIZON_DAYS, UA_CHROME, _SESSION, _ical_events, _ical_text, admission_price, guess_category, mentions_free, scrape_ical
from sf_weekly_nights import _calendar_ids, _clock, _get, _today, ics_dates

PACIFIC = ZoneInfo("America/Los_Angeles")

# An all-day note that the whole store is shut, or shuts before its evening games.
_SHUT_RE = re.compile(r"^\s*(?:closed\b|closing early\b|vpc closed\b)", re.I)
# Not something to turn up for: opening hours, card buying, season sign-ups, and private campaigns.
_SKIP_RE = re.compile(
    r"^\s*(?:closed\b|closing early\b|vpc closed\b|closure\b|adjusted hours\b|(?:special|holiday) hours\b)"
    r"|\bbuyer table\b|\bboard game league\b|\bkill team league\b|\bsession \d+\b|^PF\d\b|\bcancell?ed\b", re.I)


_ENTRY_RE = re.compile(r"\$(\d+)(?:/person\b| entry\b)|\bentry(?: fee)?(?: is)?:? \$(\d+)", re.I)


def _store(venue, address, lat, lng):
    return {"venue": venue, "address": address, "lat": lat, "lng": lng}


def _price(text):
    """What it costs to play. Read before the general rule, which can take a prize ("$12 store credit") for the fee."""
    m = _ENTRY_RE.search(text)
    return f"${m.group(1) or m.group(2)}" if m else admission_price(text) or ("Free" if mentions_free(text) else None)


GAME_POST = _store("Game Post of San Francisco", "689 3rd St, San Francisco, CA 94107", 37.7791642, -122.3950056)
DOGPATCH = _store("Dogpatch Games", "1095 Tennessee St, San Francisco, CA 94107", 37.7581437, -122.38905)
GAMESCAPE = _store("Gamescape SF", "333 Divisadero St, San Francisco, CA 94117", 37.7726, -122.4372)
VICTORY_POINT = _store("Victory Point Cafe", "1797 Shattuck Ave, Suite A, Berkeley, CA 94709", 37.8750, -122.2686)
GUILDHOUSE = _store("Guildhouse", "420 S 1st St, San Jose, CA 95113", 37.3298259, -121.8854961)


def _event(title, start, url, place, price=None, category="games"):
    """The store goes in the name: several of these stores run a "Friday Night Magic" at the same hour."""
    title = re.sub(r"\s+", " ", html.unescape(title)).strip(" !")
    short = place["venue"].removesuffix(" of San Francisco").removesuffix(" SF")
    name = title if short.lower() in title.lower() else f"{title} at {short}"
    return {"name": name[:120], "date": start.astimezone(timezone.utc).isoformat(), "url": url,
            "price": price, "category": category, **place}


def _anchor(url, title):
    """The calendar page with the night's name after "#". One store runs several games at the same hour, and the
    site folds together same-hour listings of one venue unless each has a link of its own."""
    return url + "#" + re.sub(r"[^a-z0-9]+", "-", html.unescape(title).lower()).strip("-")


def _in_horizon(day):
    return 0 <= (day - _today()).days <= HORIZON_DAYS


# --- Game Post of San Francisco ---------------------------------------------------------------

def parse_game_post(calendar_html, url):
    """The month grid of the store's calendar plugin: <li class="event d20261223 t180000">."""
    timed, shut = [], set()
    for li in BeautifulSoup(calendar_html, "html.parser").select("li.event"):
        cls = " ".join(li.get("class", []))
        d, t, title = re.search(r"\bd(\d{8})", cls), re.search(r"\bt(\d{6})", cls), li.select_one(".title")
        if not d or not title:
            continue
        day, name = datetime.strptime(d.group(1), "%Y%m%d").date(), title.get_text(" ", strip=True)
        if _SHUT_RE.search(name):
            shut.add(day)
        elif t and not _SKIP_RE.search(name):
            timed.append((name, datetime.strptime(d.group(1) + t.group(1), "%Y%m%d%H%M%S").replace(tzinfo=PACIFIC)))
    return [_event(name.replace("Adventurere's", "Adventurers"), start, _anchor(url, name), GAME_POST)
            for name, start in dict.fromkeys(timed) if start.date() not in shut and _in_horizon(start.date())]


def scrape_game_post(url, ua):
    """The page loads its calendar with a second request, using the two values printed in the page."""
    page = _get(url, ua)
    box = BeautifulSoup(page, "html.parser").select_one(".r34ics-ajax-container")
    nonce = re.search(r'"r34ics_nonce":"(\w+)"', page)
    if not box or not nonce:
        raise ValueError("Game Post: no calendar on the game nights page")
    resp = _SESSION.post("https://sfgamepost.com/wp-admin/admin-ajax.php", headers={"User-Agent": ua or UA_CHROME}, timeout=30,
                         data={"action": "r34ics_ajax", "r34ics_nonce": nonce.group(1), "subaction": "display_calendar",
                               "args": box.get("data-args", ""), "js_args[debug]": "false"})
    resp.raise_for_status()
    return parse_game_post(resp.text, url)


# --- Dogpatch Games ---------------------------------------------------------------------------

def parse_dogpatch(data, base="https://www.dogpatch.games"):
    timed, shut = [], set()
    for item in data.get("upcoming") or []:
        title = html.unescape(item.get("title") or "").strip()
        if not title or not item.get("startDate"):
            continue
        start = datetime.fromtimestamp(item["startDate"] / 1000, PACIFIC)
        if _SHUT_RE.search(title):
            shut.add(start.date())
        elif not _SKIP_RE.search(title):
            timed.append((title, start, item))
    events = []
    for title, start, item in timed:
        if start.date() in shut or not _in_horizon(start.date()):
            continue
        # "$20 for non-members, $10 Basic Members, Premier Members Free": the first is what a visitor pays.
        blurb = re.sub(r"<[^>]+>", " ", item.get("excerpt") or "")
        pm = re.search(r"\$(\d+)", blurb)
        price = "Free" if re.match(r"free\b", title, re.I) else f"${pm.group(1)}" if pm else None
        loc, place = item.get("location") or {}, DOGPATCH
        if loc.get("addressTitle") and loc["addressTitle"].strip() != DOGPATCH["venue"]:
            place = _store(loc["addressTitle"].strip(),
                           ", ".join(x.strip() for x in (loc.get("addressLine1"), loc.get("addressLine2")) if x),
                           loc.get("markerLat"), loc.get("markerLng"))
        events.append(_event(title, start, base + item["fullUrl"], place, price))
    return events


def scrape_dogpatch(url, ua):
    resp = _SESSION.get(url + "?format=json", headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    resp.raise_for_status()
    return parse_dogpatch(resp.json())


# --- Stores with a public Google calendar -----------------------------------------------------

def _google_calendar_events(cal_id, url, ua, store):
    """A store's Google calendar, without the days it marks closed."""
    ics_url = f"https://calendar.google.com/calendar/ical/{cal_id.replace('@', '%40')}/public/basic.ics"
    today = _today()
    # Closures are read by date: today's all-day "CLOSED" began at midnight, so scrape_ical has dropped it.
    ics = _get(ics_url, ua)
    shut = {d for d, t in ics_dates(ics, today, today + timedelta(days=HORIZON_DAYS)) if _SHUT_RE.search(t)}
    # scrape_ical shortens descriptions, often before the price.
    full = {_ical_text(ev, "SUMMARY"): re.sub(r"<[^>]+>|\s", " ", _ical_text(ev, "DESCRIPTION"))
            for ev in sorted((ev for ev in _ical_events(ics) if "DTSTART" in ev), key=lambda ev: ev["DTSTART"][0][1])}
    street_no = re.match(r"\d+", store["address"]).group()
    events = []
    for e in scrape_ical(ics_url, ua, tz=PACIFIC, venue=store["venue"], address=store["address"]):
        start = datetime.fromisoformat(e["date"]).astimezone(PACIFIC)
        if e.get("time_unknown") or start.date() in shut or _SKIP_RE.search(e["name"]):
            continue
        place = store
        if not re.search(rf"\b{street_no}\b", e["address"]):   # a night the store runs somewhere else
            place = _store(e["address"].split(",")[0].strip(), e["address"].removesuffix(", USA"), None, None)
        events.append(_event(e["name"], start, _anchor(url, e["name"]), place, _price(f"{e['name']}. {full.get(e['name'], '')}")))
    return events


GAMESCAPE_SHOP_API = "https://cdn5.editmysite.com/app/store/api/v28/editor/users/132549983/sites/567514589743550139/products"


def _ticket_key(title, day):
    """"Board Game Night - 12/23/26" and the calendar's "Board Game Night": the first two words and the date."""
    return " ".join(re.findall(r"\w+", title.lower())[:2]), day


def apply_tickets(events, products):
    """A dated ticket in the shop is newer than the calendar's repeating entry: its start time, price and link win."""
    tickets = {}
    for p in products:
        info = p.get("product_type_details") or {}
        if info.get("start_date") and info.get("start_time"):
            tickets[_ticket_key(p["name"], date.fromisoformat(info["start_date"]))] = (p, _clock(info["start_time"]))
    for e in events:
        start = datetime.fromisoformat(e["date"]).astimezone(PACIFIC)
        p, clock = tickets.get(_ticket_key(e["name"], start.date()), (None, None))
        if p:
            e["date"] = datetime.combine(start.date(), time(*clock), tzinfo=PACIFIC).astimezone(timezone.utc).isoformat()
            e["url"] = p.get("absolute_site_link") or e["url"]
            e["price"] = ((p.get("price") or {}).get("low_formatted") or "").removesuffix(".00") or e["price"]
    return events


def _gamescape_tickets(page, ua):
    m = re.search(r'\[((?:"\w+",?)+)\],"actionButtonConfig"', page)
    if not m:
        return []
    params = [("page", 1), ("per_page", 50), ("product_type", "event")] + [("ids[]", i) for i in re.findall(r"\w+", m.group(1))]
    resp = _SESSION.get(GAMESCAPE_SHOP_API, params=params, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    resp.raise_for_status()
    return resp.json().get("data") or []


def scrape_gamescape(url, ua):
    page = _get(url, ua)
    m = re.search(r"calendar/embed\?src=([\w.-]+)%40group\.calendar\.google\.com", page.replace("\\/", "/"))
    if not m:
        raise ValueError("Gamescape: no calendar on the events page")
    events = _google_calendar_events(m.group(1) + "@group.calendar.google.com", url, ua, GAMESCAPE)
    return apply_tickets(events, _gamescape_tickets(page, ua))


_HOLIDAY_HOURS_RE = re.compile(
    r"\b(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s+(\d{1,2})/(\d{1,2})\s*:\s*"
    r"(?:(closed)|(\d{1,2}(?::\d\d)?\s*[ap]m)\s*[-–]\s*(\d{1,2}(?::\d\d)?\s*[ap]m))", re.I)


def parse_holiday_hours(text, today):
    """{date: (open, close)}, or {date: None} for a day it is closed, from "THURS 12/24 : 12pm-6pm FRI 12/25 : CLOSED"."""
    out = {}
    for m in _HOLIDAY_HOURS_RE.finditer(text):
        for year in (today.year, today.year + 1):
            try:
                day = date(year, int(m.group(1)), int(m.group(2)))
            except ValueError:
                continue
            if day >= today:
                out[day] = None if m.group(3) else (time(*_clock(m.group(4))), time(*_clock(m.group(5))))
                break
    return out


def _open_at(start, hours):
    if start.date() not in hours:
        return True
    span = hours[start.date()]
    # A closing time after midnight ("10am-1am") is no limit on a start time that evening.
    return bool(span) and span[0] <= start.time() and (span[1] <= span[0] or start.time() < span[1])


def scrape_victory_point(url, ua):
    """The calendar repeats straight through the holidays; the closures are only on the home page."""
    home = BeautifulSoup(_get("https://www.victorypointcafe.com/", ua), "html.parser").get_text(" ", strip=True)
    hours = parse_holiday_hours(re.sub(r"\s+", " ", home), _today())
    page = _get(url, ua)
    ids = _calendar_ids(page) or [
        m.replace("%40", "@") for m in re.findall(r"calendar/embed\?src=([\w.-]+%40group\.calendar\.google\.com)", page)]
    if not ids:
        raise ValueError("Victory Point Cafe: no calendar on the events page")
    return [e for e in _google_calendar_events(ids[0], url, ua, VICTORY_POINT)
            if _open_at(datetime.fromisoformat(e["date"]).astimezone(PACIFIC), hours)]


# --- Guildhouse (San Jose) --------------------------------------------------------------------

_GAME_TAGS = {"Tabletop", "TCG", "MTG", "Freeplay", "Tournaments"}


def parse_guildhouse(data, url):
    timed, shut = [], set()
    for ev in data.get("events") or []:
        content, when = ev.get("content") or {}, ev.get("when") or {}
        title = ((content.get("summary") or {}).get("text") or "").strip()
        millis = (when.get("start") or {}).get("millis")
        if not title or not millis:
            continue
        start = datetime.fromtimestamp(millis / 1000, PACIFIC)
        if when.get("allDay"):
            if _SHUT_RE.search(title):
                shut.add(start.date())
        elif not _SKIP_RE.search(title):
            timed.append((title, start, content))
    events = []
    for title, start, content in timed:
        desc = (content.get("description") or {}).get("text") or ""
        # "Any Friday we're open" does not say the house is open on Christmas or New Year's Day.
        if (start.month, start.day) in ((12, 25), (1, 1)) and re.search(r"we.?re open", desc, re.I):
            continue
        if start.date() in shut or not _in_horizon(start.date()):
            continue
        tags = set(((content.get("tagset") or {}).get("tags") or {}).get("default") or [])
        price = _price(desc) or ("Free" if "Free" in tags else None)
        events.append(_event(title, start, _anchor(url, title), GUILDHOUSE, price,
                             "games" if tags & _GAME_TAGS else guess_category(title, "community")))
    return events


def scrape_guildhouse(url, ua):
    m = re.search(r'data-tockify-calendar="(\w+)"', _get(url, ua).replace("&quot;", '"').replace('\\"', '"'))
    if not m:
        raise ValueError("Guildhouse: no calendar on the calendar page")
    midnight = datetime.combine(_today(), time(), tzinfo=PACIFIC)
    resp = _SESSION.get(f"https://tockify.com/api/ngevent?calname={m.group(1)}&startms={int(midnight.timestamp() * 1000)}&max=100",
                        headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=20)
    resp.raise_for_status()
    return parse_guildhouse(resp.json(), url)


SF_GAME_STORE_SOURCES = [
    {"name": "Game Post of San Francisco", "url": "https://sfgamepost.com/gamenights/", "ua": UA_CHROME, "scraper": scrape_game_post},
    {"name": "Dogpatch Games", "url": "https://www.dogpatch.games/events1", "ua": UA_CHROME, "scraper": scrape_dogpatch},
    {"name": "Gamescape SF", "url": "https://www.gamescapesf.store/events", "ua": UA_CHROME, "scraper": scrape_gamescape},
    {"name": "Victory Point Cafe", "url": "https://www.victorypointcafe.com/pages/events", "ua": UA_CHROME, "scraper": scrape_victory_point},
    {"name": "Guildhouse San Jose", "url": "https://www.guildhouse.gg/calendar", "ua": UA_CHROME, "scraper": scrape_guildhouse},
]
