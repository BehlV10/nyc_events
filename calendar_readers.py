"""Small readers for venue calendars none of the shared engines can read.

squarespace_page  A Squarespace events page (squarespace_pages.py) of a presenter without a house, or a room whose
                  calendar needs its closing notices and office address left out.
momath            National Museum of Mathematics: one table, online and in-person rows side by side.
intrepid          Intrepid Museum: cards, six to a page.
qpac              Queensborough Performing Arts Center: one page for the season.
grove34           Grove 34 (Astoria comedy): the home page lists the shows, each show's page has its time.
ourhouse          Our House (Astoria): a hand-built events page, one block of text per night.
peoples_theatre   The People's Theatre (Inwood): each show's page has a Schedule box with its dates and hours.
sculpture_center  SculptureCenter (Long Island City): one page with every event since 2004.
dia_chelsea       Dia Art Foundation's listings for Dia Chelsea.
icp               International Center of Photography: its own events page, two pages of cards.
mad_museum        Museum of Arts and Design: cards that name the day but not the year.
signature_theatre Signature Theatre (42nd Street): one month of performances per page.
chocolate_factory The Chocolate Factory Theater (Long Island City): a season list, then each show's own dates.
graham_studio     Martha Graham Studio Series.
asia_society      Asia Society New York.
new_museum        New Museum (Bowery): the events page carries its list as data.
africa_center     The Africa Center (Harlem).
hudson_river_park Hudson River Park, all piers.
museum_of_the_dog AKC Museum of the Dog: its feed writes New York times as UTC.
modular_society   New York Modular Society: its own calendar, and the page of its monthly Patchbay.

Each parse_* function takes the page's HTML, so the tests run on saved pages. Nothing here guesses a place: an event
that names no hall is dropped unless the calendar belongs to one building.
"""
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import parse_qs, unquote, urljoin, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

import squarespace_pages

EASTERN = ZoneInfo("America/New_York")

_CLOCK_RE = re.compile(r"(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\b", re.I)
_CLOSED_RE = re.compile(r"\b(?:closed|closure|closing notice|holiday hours|private event)\b", re.I)


def _clock(text):
    """(hour, minute) of the first clock time in the text, or None."""
    m = _CLOCK_RE.search(text or "")
    if not m or not 1 <= int(m.group(1)) <= 12:
        return None
    return int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2) or 0)


def _utc(day, clock):
    return datetime(day.year, day.month, day.day, *clock, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()


def _text(node):
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def parse_squarespace_page(page, url, venue=None, address=None, own_location=False, skip_text_re=None):
    """The upcoming events of a Squarespace events page. own_location: a presenter with no house of its own, so each
    event's hall and address are used and an event without one is dropped. skip_text_re: drops events whose printed text
    matches, such as an office address the site fills in when no hall is set."""
    events, skip = [], re.compile(skip_text_re, re.I) if skip_text_re else None
    for item in squarespace_pages.page_items(page, EASTERN):
        if _CLOSED_RE.search(item["title"]) or (skip and skip.search(item["text"])):
            continue
        event = {"name": item["title"], "date": datetime.fromtimestamp(item["startDate"] / 1000, timezone.utc).isoformat(),
                 "url": urljoin(url, item["fullUrl"]), "venue": venue, "price": None}
        if address:
            event["address"] = address
        if own_location:
            place = item["location"]
            street = ", ".join(x for x in (place.get("addressLine1"), place.get("addressLine2")) if x)
            if not place.get("addressTitle") or not re.search(r"\d", street):
                continue
            event["venue"], event["address"] = place["addressTitle"], street
        about = _text(BeautifulSoup(item["excerpt"] or item["body"], "html.parser"))
        if about:
            event["description"] = about[:600]
        if item.get("assetUrl"):
            event["image"] = item["assetUrl"]
        events.append(event)
    return events


MOMATH_VENUE = "National Museum of Mathematics (MoMath)"
MOMATH_ADDRESS = "635 Sixth Avenue, New York, NY 10011"


def parse_momath(page, url, today=None):
    """MoMath's table. Only rows it marks "in person": those are at the museum "unless another location is indicated",
    and a talk elsewhere names its host in that spot instead. Two times in a cell are two sessions; "to" is a range."""
    today = today or datetime.now(EASTERN).date()
    events = []
    for row in BeautifulSoup(page, "html.parser").select("tr.filterTable"):
        cells = row.find_all("td")
        if len(cells) < 3 or "online" in row.get("class", []):
            continue
        when, link = re.search(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2})", _text(cells[0])), cells[2].find("a", href=True)
        text = _text(cells[2])
        place = re.search(r"\(\s*in person\b[^)]*\)", text, re.I)
        if not (when and link and place):
            continue
        try:
            day = datetime.strptime(f"{when.group(1)} {when.group(2)} {today.year}", "%b %d %Y").date()
            if day < today - timedelta(days=60):  # the table prints no year
                day = day.replace(year=today.year + 1)
        except ValueError:
            continue
        name = text[:place.start()].strip(" ,")
        free = re.match(r"free!\s*", name, re.I)
        name = name[free.end():] if free else name
        name = re.sub(r"\s+([,:;.!?”’])", r"\1", re.sub(r"([“‘])\s+", r"\1", name))
        times = _text(cells[1])
        found = [_clock(m.group(0)) for m in _CLOCK_RE.finditer(times)]
        for clock in found[:1] if re.search(r"\bto\b|-|–", times) else found:
            if clock:
                events.append({"name": name, "date": _utc(day, clock), "url": urljoin(url, link["href"]),
                               "venue": MOMATH_VENUE, "address": MOMATH_ADDRESS, "price": "Free" if free else None})
    return events


INTREPID_VENUE = "Intrepid Museum"
INTREPID_ADDRESS = "Pier 86, W 46th St & 12th Ave, New York, NY 10036"
_INTREPID_SKIP_RE = re.compile(r"^virtual\b|\bvirtual (?:access|astro|program|event)|sold out|^save the date|professional development",
                               re.I)


def parse_intrepid(page, url):
    """One page of the Intrepid's calendar: dated cards with a start time. Its standing tours have no date, and
    "Save the date" cards are all-day placeholders for a week."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select("div.card.product-card"):
        link, title, start = card.find("a", href=True), _text(card.select_one(".card--header.h6")), card.select_one("time[datetime]")
        if not (link and title and start) or _INTREPID_SKIP_RE.search(title) or not _clock(_text(start)):
            continue
        event = {"name": title, "date": datetime.fromisoformat(start["datetime"]).astimezone(timezone.utc).isoformat(),
                 "url": urljoin(url, link["href"]), "venue": INTREPID_VENUE, "address": INTREPID_ADDRESS,
                 "price": None}
        about, img = _text(card.select_one(".card--body")), card.select_one("img[src]")
        if about:
            event["description"] = about[:600]
        if img:
            event["image"] = urljoin(url, img["src"])
        events.append(event)
    return events


QPAC_VENUE = "Queensborough Performing Arts Center (QPAC)"
QPAC_ADDRESS = "222-05 56th Ave, Bayside, NY 11364"


_LONG_DAY_RE = re.compile(r"\b([A-Z][a-z]+ \d{1,2}, \d{4})\b")


def parse_grove34_links(page, url):
    """The show pages linked from Grove 34's home page."""
    links = BeautifulSoup(page, "html.parser").select('a[href*="/shows/"]')
    return list(dict.fromkeys(urljoin(url, a["href"]) for a in links))


def parse_grove34_show(page, url):
    """One show page: its title (the <h1> is the club's logo), then "January 2, 2027 7:30 PM". None when either is missing."""
    soup = BeautifulSoup(page, "html.parser")
    title = _text(soup.find("title"))
    for tag in soup(["script", "style", "title"]):
        tag.decompose()
    text = _text(soup)
    when = _LONG_DAY_RE.search(text)
    clock = _clock(text[when.end():when.end() + 20]) if when else None
    if not (title and clock):
        return None
    try:
        day = datetime.strptime(when.group(1), "%B %d, %Y").date()
    except ValueError:
        return None
    title = re.sub(r"\s+in Astoria, Queens\b.*$|\s*\|.*$", "", title)
    return {"name": title, "date": _utc(day, clock), "url": url, "venue": "Grove 34",
            "address": "31-83 34th St, Astoria, NY 11106", "price": None, "category": "comedy"}


_OURHOUSE_WHEN_RE = re.compile(
    r"^(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), "
    r"(\d{1,2})(?::(\d\d))?\s*([ap]m)?(?:\s*-\s*(\d{1,2})(?::\d\d)?\s*([ap]m))?$", re.I)


def parse_ourhouse(page, url, today=None):
    """Our House's events page: "December 3, 6:30pm" (or "7-9pm"), the title, a description, then the price.
    The page prints no year, so each date takes the year that puts it nearest to today."""
    today = today or datetime.now(EASTERN).date()
    soup = BeautifulSoup(page, "html.parser")
    for tag in soup(["script", "style", "svg"]):
        tag.decompose()
    lines = [" ".join(s.split()) for s in soup.stripped_strings]
    starts = [i for i, line in enumerate(lines) if _OURHOUSE_WHEN_RE.match(line)]
    events, seen = [], set()
    for n, i in enumerate(starts):
        block = lines[i + 1:starts[n + 1] if n + 1 < len(starts) else i + 12]
        if not block or re.search(r"private (?:event|rental)|^closed\b", block[0], re.I):
            continue
        month, number, hour, minute, half, end_hour, end_half = _OURHOUSE_WHEN_RE.match(lines[i]).groups()
        if not (half or end_half):
            continue
        if not half:  # "7-9pm" shares the end's am/pm; "11-1pm" starts in the morning
            half = end_half if int(hour) % 12 <= int(end_hour) % 12 else "am"
        try:
            days = [datetime.strptime(f"{month} {number} {year}", "%B %d %Y").date()
                    for year in (today.year - 1, today.year, today.year + 1)]
        except ValueError:
            continue
        day = min(days, key=lambda d: abs((d - today).days))
        when = _utc(day, (int(hour) % 12 + (12 if half.lower() == "pm" else 0), int(minute or 0)))
        if (block[0], when) in seen:  # the page repeats its cards for phones
            continue
        seen.add((block[0], when))
        cost = re.search(r"\bFree event\b|\$\d+(?:\.\d\d)? to attend", " ".join(block))
        price = None if not cost else "Free" if cost.group(0).lower().startswith("free") else cost.group(0).split()[0]
        events.append({"name": block[0], "date": when, "url": url, "venue": "Our House",
                       "address": "23-71 31st Street, Astoria, NY 11103", "price": price})
    return events


def parse_qpac(page, url):
    events = []
    for item in BeautifulSoup(page, "html.parser").select("div.all-events-item"):
        title, day = _text(item.select_one(".all-head")), _text(item.select_one(".bubbleSortDate"))
        clock, link = _clock(_text(item.select_one(".all-event-date p"))), item.select_one(".all-event-link a[href]")
        if not (title and clock and link and re.fullmatch(r"\d{4}-\d\d-\d\d", day) and item.select_one(".categoryInPersonEvent")):
            continue
        event = {"name": title, "date": _utc(date.fromisoformat(day), clock), "url": urljoin(url, link["href"]),
                 "venue": QPAC_VENUE, "address": QPAC_ADDRESS, "price": None}
        about, img = _text(item.select_one(".all-event-desc")), item.select_one("img[src]")
        if about:
            event["description"] = about[:600]
        if img:
            event["image"] = urljoin(url, img["src"])
        events.append(event)
    return events


def fetch_intrepid(get, url, last_day, pages=15):
    """Every page up to last_day; the calendar runs in date order. get(url) returns a page's HTML."""
    events = []
    for n in range(pages):
        page = get(url if n == 0 else f"{url}?page={n}")
        events.extend(parse_intrepid(page, url))
        stamps = [t["datetime"][:10] for t in BeautifulSoup(page, "html.parser").select("div.card.product-card time[datetime]")]
        if not stamps or max(stamps) > last_day.isoformat():
            break
        time.sleep(1)
    return events


# --- Project TCG (Flushing & Queens card shows) -------------------------------------------------
_PTCG_MONTH_RE = re.compile(r"([A-Z][a-z]{2})[a-z]*\s+(20\d\d)", re.I)
_PTCG_DAY_RE = re.compile(r"([A-Z][a-z]{2})[a-z]*\s+(\d{1,2})(?:\s*[–-]\s*(\d{1,2}))?", re.I)
_PTCG_VENUES = {
    "sheraton": ("Sheraton LaGuardia East Hotel", "135-20 39th Ave, Flushing, NY 11354"),
    "queens college": ("Queens College", "65-30 Kissena Blvd, Flushing, NY 11367"),
    "queens center mall": ("Queens Center Mall", "3rd Floor, 90-15 Queens Blvd, Elmhurst, NY 11373"),
}


def parse_project_tcg(page, url, today=None):
    """Project TCG's Flushing & Queens trading card show calendar (.ptcg-cal).

    The page prints dates and show types without clock hours, so events are marked time_unknown."""
    today = today or datetime.now(EASTERN).date()
    soup = BeautifulSoup(page, "html.parser")
    # Read legend venue addresses from the page itself, falling back to known defaults.
    legend = dict(_PTCG_VENUES)
    for box in soup.select(".ptcg-legend .ptcg-venue"):
        label = _text(box.find("b")).lower()
        addr = _text(box.find("span", class_=lambda c: not c or "ptcg-dot" not in c))
        if not label or not addr:
            continue
        if "sheraton" in label:
            legend["sheraton"] = ("Sheraton LaGuardia East Hotel", addr)
        else:
            legend[label] = (_text(box.find("b")), addr)

    events = []
    for month_box in soup.select(".ptcg-month"):
        mh = _PTCG_MONTH_RE.search(_text(month_box.find("h2")))
        if not mh:
            continue
        year = int(mh.group(2))
        for card in month_box.select(".ptcg-card"):
            dm = _PTCG_DAY_RE.search(_text(card.select_one(".ptcg-date")))
            tag = _text(card.select_one(".ptcg-tag"))
            show_type = _text(card.select_one(".ptcg-type")) or "Trading Card Show"
            if not (dm and tag):
                continue
            try:
                month_no = datetime.strptime(dm.group(1)[:3].title(), "%b").month
                first_day = date(year, month_no, int(dm.group(2)))
                last_day = date(year, month_no, int(dm.group(3))) if dm.group(3) else first_day
            except ValueError:
                continue
            if last_day < today:
                continue
            venue_key = "sheraton" if "sheraton" in tag.lower() else tag.lower()
            venue, address = legend.get(venue_key, (tag, None))
            if not address:
                continue
            href = card.get("href")
            ev_url = urljoin(url, href) if href else url
            free = bool(card.select_one(".ptcg-free")) and "free" in _text(card.select_one(".ptcg-free")).lower()
            event = {
                "name": f"Project TCG Card Show: {show_type}",
                "date": _utc(first_day, (0, 0)),
                "time_unknown": True,
                "url": ev_url,
                "venue": venue,
                "address": address,
                "price": "Free" if free else None,
                "description": f"Project TCG Pokémon, One Piece, Yu-Gi-Oh!, Magic & trading card show at {venue}.",
            }
            if last_day > first_day:
                event["end"] = _utc(last_day, (23, 59))
            events.append(event)
    return events


# --- Niantic Campfire (Pokémon GO NYC + Lower Westchester community meetups) --------------------
CAMPFIRE_GRAPHQL_URL = "https://niantic-social-api.nianticlabs.com/graphql"
CAMPFIRE_REALITY_CHANNEL_ID = "8947de81-e387-4e03-89c6-31ce2ca47c3c"
CAMPFIRE_MEETUP_URL = "https://campfire.scopely.com/discover/meetup/{id}"
CAMPFIRE_NYC_LATS = (40.49, 40.60, 40.70, 40.81, 40.92)
CAMPFIRE_NYC_LNGS = (-74.26, -74.12, -73.98, -73.84, -73.70)
# 2x2 tiles north of the Bronx covering Lower Westchester (Yonkers, Mount Vernon, New Rochelle,
# Pelham, Bronxville, Scarsdale, White Plains, Tarrytown, Rye, Mamaroneck, Port Chester).
CAMPFIRE_LOWER_WESTCHESTER_LATS = (40.90, 40.99, 41.08)
CAMPFIRE_LOWER_WESTCHESTER_LNGS = (-73.92, -73.79, -73.66)
CAMPFIRE_YONKERS_BOUNDS = {"sw": {"lat": 40.90, "lng": -73.91}, "ne": {"lat": 40.99, "lng": -73.81}}
# Bronx + Lower Westchester box for official PGO live-event lookup (catches non-CA meetups hidden by clustering).
CAMPFIRE_BRONX_LOWER_WESTCHESTER_BOUNDS = {"sw": {"lat": 40.79, "lng": -73.94}, "ne": {"lat": 41.08, "lng": -73.66}}
CAMPFIRE_BRONX_YONKERS_BOUNDS = CAMPFIRE_BRONX_LOWER_WESTCHESTER_BOUNDS
CAMPFIRE_HORIZON_DAYS = 45

CAMPFIRE_QUERY = """
query DiscoveryMapObjects($input: RealityChannelMapObjectsInLatLngBoundsInput!) {
  realityChannelMapObjectsInLatLngBounds(input: $input) {
    id
    mapObjectType
    event {
      id
      name
      eventTime
      eventEndTime
      address
      details
      coverPhotoUrl
      createdByCommunityAmbassador
      club { id name game }
      members { totalCount }
      mapObjectLocation { latitude longitude }
    }
  }
}
"""
CAMPFIRE_LIVE_EVENTS_QUERY = """
query LiveEvents($input: MarketableCampfireLiveEventsInput!) {
  marketableCampfireLiveEvents(input: $input) {
    id
    eventName
    localStartTime
    localEndTime
  }
}
"""
CAMPFIRE_LIVE_MEETUPS_QUERY = """
query ByLiveEvent($input: MeetupMapObjectsByLiveEventIdInLatLngBoundsInput!) {
  meetupMapObjectsByLiveEventIdInLatLngBounds(input: $input) {
    mapObjects {
      id
      mapObjectType
      event {
        id
        name
        eventTime
        eventEndTime
        address
        details
        coverPhotoUrl
        createdByCommunityAmbassador
        club { id name game }
        members { totalCount }
        mapObjectLocation { latitude longitude }
      }
    }
  }
}
"""
_CAMPFIRE_POGO_RE = re.compile(r"\b(?:pok[eé]mon|pogo)\b", re.I)
_CAMPFIRE_RAW_COORDS_RE = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$")
_CAMPFIRE_LEADING_NON_ALNUM_RE = re.compile(r"^[^A-Za-z0-9]+")
_CAMPFIRE_OUT_OF_STATE_RE = re.compile(r",\s*(?:NJ|New Jersey|CT|Connecticut)\b", re.I)
_CAMPFIRE_LOWER_WESTCHESTER_TOWNS = (
    "Yonkers", "Mount Vernon", "New Rochelle", "Pelham Manor", "Pelham", "Bronxville",
    "Tuckahoe", "Eastchester", "Scarsdale", "Hartsdale", "White Plains", "Larchmont",
    "Mamaroneck", "Harrison", "Rye", "Port Chester", "Hastings-on-Hudson", "Dobbs Ferry",
    "Ardsley", "Irvington", "Tarrytown", "Sleepy Hollow", "Elmsford", "Valhalla",
)
_CAMPFIRE_LW_TOWN_RE = re.compile(
    r"\b(" + "|".join(re.escape(t) for t in _CAMPFIRE_LOWER_WESTCHESTER_TOWNS) + r")\b",
    re.I,
)
_CAMPFIRE_LW_TOWN_CANON = {t.lower(): t for t in _CAMPFIRE_LOWER_WESTCHESTER_TOWNS}


def _campfire_in_lower_westchester(lat, lng, raw_addr=""):
    """True when (lat, lng) sits in Lower Westchester on the NY side of the Hudson (never NJ or CT)."""
    if not (40.90 <= lat <= 41.08 and -73.910 <= lng <= -73.660):
        return False
    # Centerline of the Hudson River from Riverdale/Ludlow (-73.910 at 40.90) to Tarrytown (-73.874 at 41.08).
    hudson_lng = -73.910 + 0.20 * (lat - 40.90)
    if lng < hudson_lng:
        return False
    # Western edge of Connecticut (Byram River at Port Chester -73.660 angling NW past Greenwich).
    ct_lng = -73.660 - 0.50 * max(0.0, lat - 41.00)
    if lng > ct_lng:
        return False
    if raw_addr and _CAMPFIRE_OUT_OF_STATE_RE.search(raw_addr):
        return False
    return True


def _campfire_in_yonkers(lat, lng, raw_addr=""):
    """Backward-compatible helper for Yonkers-bounded Lower Westchester coordinates."""
    return _campfire_in_lower_westchester(lat, lng, raw_addr) and lat <= 40.99 and lng <= -73.815


def _campfire_lower_westchester_neighborhood(lat, lng, raw_addr=""):
    if raw_addr:
        m = _CAMPFIRE_LW_TOWN_RE.search(raw_addr)
        if m:
            return _CAMPFIRE_LW_TOWN_CANON[m.group(1).lower()]
    if lat <= 40.985 and lng <= -73.845:
        return "Yonkers"
    return "Lower Westchester"


def _campfire_clean_title(raw_name, game):
    name = " ".join((raw_name or "").split())
    if not name:
        return ""
    if (game or "").upper() == "PGO" and not _CAMPFIRE_POGO_RE.search(name):
        return f"Pokémon GO: {name}"
    return name


def _campfire_venue_and_address(raw_addr, club_name, neighborhood, in_nyc=True):
    raw = " ".join((raw_addr or "").split())
    if _CAMPFIRE_RAW_COORDS_RE.match(raw):
        raw = ""
    addr = re.sub(r",?\s*(?:United States|USA)$", "", raw, flags=re.I).strip(" ,")
    addr = _CAMPFIRE_LEADING_NON_ALNUM_RE.sub("", addr).strip(" ,")
    if addr:
        first = _CAMPFIRE_LEADING_NON_ALNUM_RE.sub("", addr.split(",")[0].strip()).strip()
        # Short chain names ("Dunkin'") without a street read better with their neighborhood attached.
        if first and len(addr.split(",")) == 1 and not re.search(r"\d", first) and neighborhood:
            venue = first if neighborhood.lower() in first.lower() else f"{first} ({neighborhood})"
        else:
            venue = first or club_name
        return venue, addr
    if club_name and neighborhood:
        city_suffix = f"{neighborhood}, New York, NY" if in_nyc else f"{neighborhood}, NY"
        return f"{club_name} ({neighborhood})", city_suffix
    return club_name or neighborhood or "NYC Meetup", None


def parse_campfire_map_objects(map_objects, min_going=2):
    """Turn Campfire mapObjects into NYC + Lower Westchester events with direct campfire.scopely.com links.

    Filters strictly to the five NYC boroughs (nyc_geo polygons) plus Lower Westchester on the NY side
    of the Hudson River and west of Connecticut (dropping NJ/CT/Long Island). Official Community
    Ambassador events (CA_EVENT) always stay; user events need min_going RSVPs. Double-posted
    identical meetups collapse to the higher-RSVP entry."""
    import nyc_geo

    seen_ids = set()
    by_dedupe_key = {}
    for obj in map_objects or []:
        ev = (obj or {}).get("event") or {}
        eid = ev.get("id")
        if not eid or eid in seen_ids:
            continue
        seen_ids.add(eid)
        loc = ev.get("mapObjectLocation") or {}
        try:
            lat, lng = float(loc["latitude"]), float(loc["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        in_nyc = bool(nyc_geo.borough_at(lat, lng))
        in_lw = (not in_nyc) and _campfire_in_lower_westchester(lat, lng, ev.get("address") or "")
        if not (in_nyc or in_lw):
            continue
        mtype = (obj.get("mapObjectType") or "").upper()
        is_ca = mtype == "CA_EVENT" or bool(ev.get("createdByCommunityAmbassador"))
        going = int(((ev.get("members") or {}).get("totalCount")) or 0)
        if not is_ca and going < min_going:
            continue
        raw_start = ev.get("eventTime")
        if not raw_start:
            continue
        try:
            start_dt = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            continue
        club = ev.get("club") or {}
        club_name = " ".join((club.get("name") or "").split())
        game = (club.get("game") or "").upper()
        name = _campfire_clean_title(ev.get("name"), game)
        if not name:
            continue
        neighborhood = (
            nyc_geo.neighborhood_at(lat, lng)
            if in_nyc
            else _campfire_lower_westchester_neighborhood(lat, lng, ev.get("address") or "")
        )
        venue, address = _campfire_venue_and_address(ev.get("address"), club_name, neighborhood, in_nyc=in_nyc)
        desc_parts = []
        if club_name:
            host_bit = f"Hosted by {club_name} on Niantic Campfire"
            if going:
                host_bit += f" ({going} going)"
            desc_parts.append(host_bit + ".")
        details = " ".join((ev.get("details") or "").split())
        if details:
            desc_parts.append(details)
        entry = {
            "name": name,
            "date": start_dt.isoformat(),
            "url": CAMPFIRE_MEETUP_URL.format(id=eid),
            "venue": venue,
            "price": "Free",
            "lat": lat,
            "lng": lng,
            "category": "gaming",
        }
        if address:
            entry["address"] = address
        if club_name:
            entry["host"] = club_name
        if neighborhood:
            entry["neighborhood"] = neighborhood
        raw_end = ev.get("eventEndTime")
        if raw_end:
            try:
                end_dt = datetime.fromisoformat(str(raw_end).replace("Z", "+00:00")).astimezone(timezone.utc)
                if end_dt > start_dt:
                    entry["end"] = end_dt.isoformat()
            except ValueError:
                pass
        if desc_parts:
            entry["description"] = " ".join(desc_parts)[:600]
        if ev.get("coverPhotoUrl"):
            entry["image"] = ev["coverPhotoUrl"]
        dedupe_key = (club_name.lower(), name.lower(), start_dt.isoformat())
        rank = (1 if is_ca else 0, going, 1 if address else 0)
        prev = by_dedupe_key.get(dedupe_key)
        if prev is None or rank > prev[0]:
            by_dedupe_key[dedupe_key] = (rank, entry)
    return [item[1] for item in by_dedupe_key.values()]


def _campfire_live_in_window(local_start_str, ref_now, horizon_days):
    if not local_start_str:
        return True
    try:
        dt = datetime.strptime(local_start_str.strip(), "%Y/%m/%d %H:%M:%S").replace(tzinfo=EASTERN).astimezone(timezone.utc)
    except ValueError:
        return True
    return (ref_now - timedelta(days=1)) <= dt <= (ref_now + timedelta(days=horizon_days))


def fetch_campfire_nyc(
    post_json,
    channel_id=CAMPFIRE_REALITY_CHANNEL_ID,
    zoom_level=15,
    horizon_days=CAMPFIRE_HORIZON_DAYS,
    now=None,
):
    """Query Campfire across a 4x4 NYC tile grid + 2x2 Lower Westchester tiles, plus upcoming PGO live events
    over the Bronx & Lower Westchester so smaller non-Ambassador clubs hidden by clustering still return."""
    ref_now = now or datetime.now(timezone.utc)
    tiles = [
        {
            "sw": {"lat": CAMPFIRE_NYC_LATS[i], "lng": CAMPFIRE_NYC_LNGS[j]},
            "ne": {"lat": CAMPFIRE_NYC_LATS[i + 1], "lng": CAMPFIRE_NYC_LNGS[j + 1]},
        }
        for i in range(len(CAMPFIRE_NYC_LATS) - 1)
        for j in range(len(CAMPFIRE_NYC_LNGS) - 1)
    ]
    tiles.extend(
        {
            "sw": {"lat": CAMPFIRE_LOWER_WESTCHESTER_LATS[i], "lng": CAMPFIRE_LOWER_WESTCHESTER_LNGS[j]},
            "ne": {"lat": CAMPFIRE_LOWER_WESTCHESTER_LATS[i + 1], "lng": CAMPFIRE_LOWER_WESTCHESTER_LNGS[j + 1]},
        }
        for i in range(len(CAMPFIRE_LOWER_WESTCHESTER_LATS) - 1)
        for j in range(len(CAMPFIRE_LOWER_WESTCHESTER_LNGS) - 1)
    )

    all_objs = []
    for bounds in tiles:
        payload = {
            "query": CAMPFIRE_QUERY,
            "variables": {
                "input": {
                    "bounds": bounds,
                    "zoomLevel": zoom_level,
                    "sources": [],
                    "realityChannelId": channel_id,
                }
            },
        }
        data = post_json(CAMPFIRE_GRAPHQL_URL, payload)
        objs = ((data or {}).get("data") or {}).get("realityChannelMapObjectsInLatLngBounds") or []
        all_objs.extend(objs)

    try:
        le_data = post_json(
            CAMPFIRE_GRAPHQL_URL,
            {"query": CAMPFIRE_LIVE_EVENTS_QUERY, "variables": {"input": {"game": "PGO"}}},
        )
        live_events = ((le_data or {}).get("data") or {}).get("marketableCampfireLiveEvents") or []
        for le in live_events:
            lid = (le or {}).get("id")
            if not lid or not _campfire_live_in_window(le.get("localStartTime"), ref_now, horizon_days):
                continue
            by_le = post_json(
                CAMPFIRE_GRAPHQL_URL,
                {
                    "query": CAMPFIRE_LIVE_MEETUPS_QUERY,
                    "variables": {
                        "input": {
                            "liveEventId": lid,
                            "bounds": CAMPFIRE_BRONX_LOWER_WESTCHESTER_BOUNDS,
                            "zoomLevel": zoom_level,
                        }
                    },
                },
            )
            objs = (((by_le or {}).get("data") or {}).get("meetupMapObjectsByLiveEventIdInLatLngBounds") or {}).get("mapObjects") or []
            all_objs.extend(objs)
    except Exception:
        pass

    return parse_campfire_map_objects(all_objs)


# ---------------------------------------------------------------------------
# Outer-borough readers added 2026-12-24
# ---------------------------------------------------------------------------

_OTHER_HALF_ADDRESSES = {
    "centre street": ("Other Half Brewing Centre Street", "195 Centre St, Brooklyn, NY 11231"),
    "domino park": ("Other Half Brewing Domino Park", "290 Kent Ave, Brooklyn, NY 11249"),
    "rockefeller center": ("Other Half Brewing Rockefeller Center", "30 Rockefeller Plaza, New York, NY 10112"),
}
_OTHER_HALF_SKIP_RE = re.compile(r"(?:closure|closed|private (?:party|event)|taproom hours)", re.I)


def parse_other_half_events(html_text, base_url="https://otherhalfbrewing.com/events/", now=None):
    """Other Half Brewing events page: keep only event_type-nyc cards at named NYC taprooms."""
    ref_now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for a in soup.select("a.excerpt-box[href]"):
        classes = " ".join(a.get("class") or [])
        if "event_type-nyc" not in classes:
            continue
        href = urljoin(base_url, a["href"].strip())
        if href in seen:
            continue
        title_el = a.select_one(".excerpt-box-title")
        if not title_el:
            continue
        title = title_el.get_text(" ", strip=True)
        if not title or _OTHER_HALF_SKIP_RE.search(title):
            continue
        loc_el = a.select_one(".excerpt-box-location")
        loc_name = loc_el.get_text(" ", strip=True) if loc_el else ""
        venue_info = _OTHER_HALF_ADDRESSES.get(loc_name.lower())
        if not venue_info:
            continue
        venue, address = venue_info

        # Year from URL slug (e.g. ...-2026-12-31/), else infer from month/day
        ym = re.search(r"(20\d{2})-(\d{2})-(\d{2})", href)
        ev_date = None
        if ym:
            try:
                ev_date = date(int(ym.group(1)), int(ym.group(2)), int(ym.group(3)))
            except ValueError:
                ev_date = None
        if not ev_date:
            date_el = a.select_one(".excerpt-box-date")
            dm = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2})", date_el.get_text(" ", strip=True) if date_el else "")
            if not dm:
                continue
            try:
                mon = datetime.strptime(dm.group(1)[:3], "%b").month
                yr = today.year + (1 if mon < today.month - 2 else 0)
                ev_date = date(yr, mon, int(dm.group(2)))
            except ValueError:
                continue
        if ev_date < today:
            continue

        img_el = a.select_one("img[src]")
        cat = "gaming" if "trivia" in title.lower() or "event_type-trivia" in classes else "nightlife"
        ev = {
            "name": title,
            "date": datetime(ev_date.year, ev_date.month, ev_date.day, 19, 0, tzinfo=EASTERN).isoformat(),
            "venue": venue,
            "address": address,
            "url": href,
            "category": cat,
            "time_unknown": True,  # the card gives no hour; _fill_missing_times reads the event's page
            "source": "Other Half Brewing",
        }
        if img_el and str(img_el.get("src", "")).startswith("http"):
            ev["image"] = img_el["src"]
        seen.add(href)
        out.append(ev)
    return out


_LIGHT_INDUSTRY_LINE_RE = re.compile(
    r"<strong>\s*([A-Za-z]{3,9})\s+(\d{1,2})\s*</strong>\s*:\s*(.*?)(?=<br\s*/?>|</p>|$)",
    re.I | re.S,
)

# Its programs at other places, some abroad: "An Evening with Light Industry at Ibraaz" (London)
_LIGHT_INDUSTRY_AWAY_RE = re.compile(r"\blight industry at\b", re.I)


def parse_light_industry_calendar(html_text, base_url="https://www.lightindustry.org/calendar/", now=None):
    """Light Industry calendar: '<p><strong>2026</strong></p>' followed by '<strong>Month D</strong>: <a>Title</a>'."""
    ref_now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    container = soup.select_one("#content .container") or soup
    year = today.year
    out = []
    seen = set()
    for p in container.find_all("p"):
        raw = str(p)
        ym = re.fullmatch(r"\s*<p>\s*<strong>\s*(20\d{2})\s*</strong>\s*</p>\s*", raw, re.I)
        if ym:
            year = int(ym.group(1))
            continue
        for m in _LIGHT_INDUSTRY_LINE_RE.finditer(raw):
            mon_s, day_s, body_html = m.group(1), m.group(2), m.group(3)
            try:
                mon = datetime.strptime(mon_s[:3], "%b").month
                ev_date = date(year, mon, int(day_s))
            except ValueError:
                continue
            if ev_date < today:
                continue
            frag = BeautifulSoup(body_html, "html.parser")
            title = re.sub(r"\s+", " ", frag.get_text(" ", strip=True)).strip()
            if not title or _LIGHT_INDUSTRY_AWAY_RE.search(title):
                continue
            a = frag.find("a", href=True)
            link = urljoin(base_url, a["href"]) if a else base_url
            key = (ev_date.isoformat(), title.lower())
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "name": title,
                "date": datetime(ev_date.year, ev_date.month, ev_date.day, 19, 0, tzinfo=EASTERN).isoformat(),
                "venue": "Light Industry",
                "address": "155 Freeman St, Brooklyn, NY 11222",
                "url": link,
                "category": "film",
                "time_unknown": True,  # the calendar lists dates only
                "source": "Light Industry",
            })
    return out


_PBI_NYC_PLACE_RE = re.compile(
    r"\b(?:New York|Manhattan|Brooklyn|Queens|Bronx|Staten Island|Long Island City|LIC|Astoria|Flushing|Williamsburg|Greenpoint|Park Slope|Gowanus|Bushwick|Harlem|Tribeca|SoHo|Chelsea|Forest Hills|Bayside|Jamaica|Ridgewood|Sunnyside)\b",
    re.I,
)
_PBI_LINE_RE = re.compile(
    r"^(?P<title>.+?)\s*[—–-]\s*(?:[A-Za-z]{3},\s*)?(?P<mon>[A-Za-z]{3})\s+(?P<day>\d{1,2}),\s*(?P<year>20\d{2})\s*[·•]\s*(?P<place>.+)$"
)


def parse_pickleball_index_links(html_text, base_url="https://pickleballindex.com/nyc/events", now=None):
    """The Pickleball Index NYC events page: links to upcoming events in the five boroughs (no NJ/CT). The list
    gives only a city and a day; each event's own page names the club and its address."""
    ref_now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for li in soup.select("li"):
        a = li.select_one("a[href*='/events/']")
        if not a:
            continue
        href = urljoin(base_url, (a.get("href") or "").strip())
        if href.rstrip("/") == base_url.rstrip("/") or href in seen:
            continue
        text = re.sub(r"\s+", " ", li.get_text(" ", strip=True)).strip()
        m = _PBI_LINE_RE.match(text)
        if not m:
            continue
        place = m.group("place").strip()
        if not re.search(r",\s*NY\b", place, re.I) or not _PBI_NYC_PLACE_RE.search(place):
            continue
        try:
            mon = datetime.strptime(m.group("mon")[:3], "%b").month
            ev_date = date(int(m.group("year")), mon, int(m.group("day")))
        except ValueError:
            continue
        if ev_date < today:
            continue
        seen.add(href)
        out.append(href)
    return out


def parse_rooftop_films(html_text, base_url="https://rooftopfilms.com/calendar/", now=None):
    """Rooftop Films calendar: div.card elements with .card-title, .event-month/.event-date/.event-time, .card-location."""
    ref_now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for card in soup.select("div.card"):
        title_el = card.select_one(".card-title")
        if not title_el:
            continue
        title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).strip()
        if not title:
            continue
        mon_el = card.select_one(".event-month")
        day_el = card.select_one(".event-date")
        if not (mon_el and day_el):
            continue
        try:
            mon = datetime.strptime(mon_el.get_text(strip=True)[:3], "%b").month
            day = int(re.sub(r"\D", "", day_el.get_text(strip=True)))
            yr = today.year + (1 if mon < today.month - 2 else 0)
            ev_date = date(yr, mon, day)
        except ValueError:
            continue
        if ev_date < today:
            continue
        hr, mn, timed = 20, 0, False
        time_el = card.select_one(".event-time")
        if time_el:
            tm = re.search(r"(\d{1,2}):(\d{2})\s*([AP]M)", time_el.get_text(strip=True), re.I)
            if tm:
                hr = int(tm.group(1)) % 12 + (12 if tm.group(3).upper() == "PM" else 0)
                mn, timed = int(tm.group(2)), True
        loc_el = card.select_one(".card-location")
        loc = re.sub(r"\s+", " ", loc_el.get_text(" ", strip=True)).strip() if loc_el else ""
        if not loc:
            continue
        a = card.select_one("a.card-detail[href]") or card.select_one("a[href]")
        link = urljoin(base_url, a["href"]) if a else base_url
        if link in seen:
            continue
        seen.add(link)
        img_el = card.select_one("img[src]")
        ev = {
            "name": title,
            "date": datetime(ev_date.year, ev_date.month, ev_date.day, hr, mn, tzinfo=EASTERN).isoformat(),
            "venue": loc.split(",")[0].strip(),
            "address": loc,
            "url": link,
            "category": "film",
            "source": "Rooftop Films",
        }
        if not timed:
            ev["time_unknown"] = True
        if img_el and str(img_el.get("src", "")).startswith("http"):
            ev["image"] = img_el["src"]
        out.append(ev)
    return out


_SOCRATES_DATE_RE = re.compile(
    r"(?P<mon>[A-Za-z]{3,9})\s+(?P<day>\d{1,2}),\s*(?P<year>20\d{2})"
    r"(?:.*?(?P<hr>\d{1,2})(?::(?P<mn>\d{2}))?\s*(?P<ampm>[ap]m)?"
    r"(?:\s*[-\u2013\u2014]\s*(?P<endhr>\d{1,2})(?::\d{2})?\s*(?P<endampm>[ap]m))?)?",
    re.I,
)


def parse_socrates_sculpture_park(html_text, base_url="https://www.socratessculpturepark.org/public-programs/", now=None):
    """Socrates Sculpture Park public programs: h3 title + uppercase date/time line."""
    ref_now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for h3 in soup.select("h3"):
        title = re.sub(r"\s+", " ", h3.get_text(" ", strip=True)).strip()
        if not title:
            continue
        p = h3.find_next_sibling("p")
        if not p:
            continue
        dtxt = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
        m = _SOCRATES_DATE_RE.search(dtxt)
        if not m:
            continue
        try:
            mon = datetime.strptime(m.group("mon")[:3], "%b").month
            ev_date = date(int(m.group("year")), mon, int(m.group("day")))
        except ValueError:
            continue
        if ev_date < today:
            continue
        hr, mn, timed = 12, 0, False
        half = (m.group("ampm") or m.group("endampm") or "").lower()
        if m.group("hr") and half:
            hr = int(m.group("hr")) % 12
            if not m.group("ampm") and half == "pm" and hr > int(m.group("endhr")) % 12:
                half = "am"  # "11 - 1pm" starts in the morning
            hr, mn, timed = hr + (12 if half == "pm" else 0), int(m.group("mn") or 0), True
        parent_a = h3.find_parent("a", href=True)
        link = urljoin(base_url, parent_a["href"]) if parent_a else base_url
        key = (ev_date.isoformat(), title.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "name": title,
            "date": datetime(ev_date.year, ev_date.month, ev_date.day, hr, mn, tzinfo=EASTERN).isoformat(),
            "time_unknown": not timed,
            "venue": "Socrates Sculpture Park",
            "address": "32-01 Vernon Blvd, Queens, NY 11106",
            "url": link,
            "category": "art",
            "source": "Socrates Sculpture Park",
        })
    return out


_JAZZ_NYC_AREAS = {
    "MT": "Manhattan",
    "BK": "Brooklyn",
    "QS": "Queens",
    "QN": "Queens",
    "BX": "Bronx",
    "SI": "Staten Island",
}
_JAZZ_NYC_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*([AP]M)", re.I)
_JAZZ_NYC_CLOSED_RE = re.compile(r"(?i)\b(?:closed|merry christmas|happy holidays|no music|private event|tba)\b")


def parse_jazz_nyc(html_text, base_url="https://jazz-nyc.com/", now=None):
    """Parse jazz-nyc.com daily live jazz table, keeping only NYC boroughs."""
    ref_now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for tr in soup.find_all("tr"):
        cols = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)).strip() for c in tr.find_all("td")]
        if len(cols) < 5:
            continue
        date_s, time_s, area_s, venue_s, perf_s = cols[0], cols[1], cols[2].upper(), cols[3], cols[4]
        borough = _JAZZ_NYC_AREAS.get(area_s)
        if not borough or not venue_s or not perf_s:
            continue
        if _JAZZ_NYC_CLOSED_RE.search(perf_s) or perf_s.startswith("http"):
            continue
        m_d = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$", date_s)
        if not m_d:
            continue
        yr = int(m_d.group(3))
        if yr < 100:
            yr += 2000
        try:
            ev_date = date(yr, int(m_d.group(1)), int(m_d.group(2)))
        except ValueError:
            continue
        if ev_date < today:
            continue
        hr, mn = 20, 0
        m_t = _JAZZ_NYC_TIME_RE.search(time_s)
        if m_t:
            hr = int(m_t.group(1)) % 12 + (12 if m_t.group(3).upper() == "PM" else 0)
            mn = int(m_t.group(2) or 0)
        key = (ev_date.isoformat(), venue_s.lower(), perf_s.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "name": perf_s,
            "date": datetime(ev_date.year, ev_date.month, ev_date.day, hr, mn, tzinfo=EASTERN).isoformat(),
            "time_unknown": not m_t,
            "venue": venue_s,
            "borough": borough.lower(),
            "url": base_url,
            "category": "music",
            "source": "jazz-nyc.com",
        })
    return out


_CLUB_ROOM_CLOSED_RE = re.compile(
    r"(?i)\b(?:closed|merry christmas|private event|private party|holiday hours)\b"
)


def parse_club_room_nyc(html_text, base_url="https://www.clubroomnyc.com/events/", now=None):
    """Parse live jazz schedule cards from Club Room NYC (Soho Grand)."""
    ref_now = now or datetime.now(EASTERN)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for card in soup.select("div.event__overlay--container"):
        a_cal = card.select_one("a[href*='calendar/event']")
        if not a_cal:
            continue
        qs = parse_qs(urlparse(a_cal["href"]).query)
        dates_raw = (qs.get("dates") or [""])[0]
        m = re.match(r"^(\d{8}T\d{6})", dates_raw)
        if not m:
            continue
        try:
            dt = datetime.strptime(m.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if dt.date() < today:
            continue
        title_el = card.select_one("h1, h2, h3, h4, .event__title, .title")
        if title_el:
            title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).strip()
        else:
            title = next(iter(card.stripped_strings), "").strip()
        if not title or _CLUB_ROOM_CLOSED_RE.search(title):
            continue
        key = (dt.isoformat(), title.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "name": title,
            "date": dt.isoformat(),
            "venue": "Club Room NYC (Soho Grand)",
            "address": "310 West Broadway, New York, NY 10013",
            "url": base_url,
            "category": "music",
            "source": "Club Room NYC",
        })
    return out


def parse_queens_historical_society(
    html_text, base_url="https://queenshistoricalsociety.org/events/", now=None
):
    """Parse event cards from Queens Historical Society (Kingsland Homestead, Flushing)."""
    ref_now = now or datetime.now(EASTERN)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    seen = set()
    for card in soup.select("div.card.event-card"):
        title_el = card.select_one("p.content-headline")
        date_el = card.select_one("p.date")
        if not title_el or not date_el:
            continue
        title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).strip()
        date_raw = re.sub(r"(\d+)(?:st|nd|rd|th)\b", r"\1", date_el.get_text(" ", strip=True))
        date_raw = re.sub(r"\s+", " ", date_raw).strip()
        time_el = card.select_one("p.time")
        time_raw = re.sub(r"\s+", " ", time_el.get_text(" ", strip=True)).strip() if time_el else ""
        try:
            d = datetime.strptime(date_raw, "%B %d, %Y").date()
        except ValueError:
            try:
                d = datetime.strptime(date_raw, "%b %d, %Y").date()
            except ValueError:
                continue
        if d < today:
            continue
        hr, mn = 12, 0
        m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_raw, re.I)
        if m_time:
            hr = int(m_time.group(1))
            mn = int(m_time.group(2) or 0)
            ap = m_time.group(3).lower()
            if ap == "pm" and hr != 12:
                hr += 12
            elif ap == "am" and hr == 12:
                hr = 0
        dt = datetime(d.year, d.month, d.day, hr, mn, tzinfo=EASTERN)
        a_el = card.select_one("a[href]")
        href = urljoin(base_url, a_el["href"].strip()) if a_el and a_el.get("href") else base_url
        des_el = card.select_one("p.content-des")
        desc = re.sub(r"\s+", " ", des_el.get_text(" ", strip=True)).strip() if des_el else ""
        key = (dt.isoformat(), title.lower())
        if key in seen:
            continue
        seen.add(key)
        item = {
            "name": title,
            "date": dt.isoformat(),
            "time_unknown": not m_time,
            "venue": "Queens Historical Society (Kingsland Homestead)",
            "address": "143-35 37th Avenue, Flushing, NY 11354",
            "url": href,
            "category": "community",
            "source": "Queens Historical Society",
        }
        if desc:
            item["description"] = desc
        out.append(item)
    return out


def parse_bridge_and_tunnel_brewery(
    html_text, base_url="https://www.bridgeandtunnelbrewery.com/events", now=None
):
    """Parse Ridgewood, Queens events from Bridge and Tunnel Brewery's calendar iframe.

    Explicitly scopes to div#ridgewood so Liberty, NY (Catskills) events are never included.
    """
    ref_now = now or datetime.now(EASTERN)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=EASTERN)
    today = ref_now.date()
    soup = BeautifulSoup(html_text, "html.parser")
    section = soup.select_one("div.venue-section#ridgewood")
    if not section:
        return []
    out = []
    seen = set()
    for card in section.select("div.event-card"):
        date_el = card.select_one(".event-date")
        desc_el = card.select_one(".event-description")
        if not date_el or not desc_el:
            continue
        date_raw = re.sub(r"\s+", " ", date_el.get_text(" ", strip=True)).strip()
        m_date = re.search(r"([A-Za-z]+\s+\d{1,2},\s+\d{4})", date_raw)
        if not m_date:
            continue
        try:
            d = datetime.strptime(m_date.group(1), "%B %d, %Y").date()
        except ValueError:
            continue
        if d < today:
            continue
        desc = re.sub(r"\s+", " ", desc_el.get_text(" ", strip=True)).strip()
        # Title sits before "Bridge and Tunnel Brewery" / "Bridge & Tunnel Brewery"
        parts = re.split(r"\.\s+Bridge\s+(?:and|&)\s+Tunnel\s+Brewery\b", desc, maxsplit=1, flags=re.I)
        title = parts[0].strip().rstrip(".")
        if not title:
            continue
        hr, mn = 19, 0
        m_time = (
            re.search(r"\b(?:Music|Show|Noise|Kickoff|Starts?)\s+(\d{1,2})(?::(\d{2}))?\s*(AM|PM)\b", desc, re.I)
            or re.search(r"\bDoors\s+(\d{1,2})(?::(\d{2}))?\s*(AM|PM)\b", desc, re.I)
            or re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(AM|PM)\b", desc, re.I)
        )
        if m_time:
            hr = int(m_time.group(1))
            mn = int(m_time.group(2) or 0)
            ap = m_time.group(3).upper()
            if ap == "PM" and hr != 12:
                hr += 12
            elif ap == "AM" and hr == 12:
                hr = 0
        dt = datetime(d.year, d.month, d.day, hr, mn, tzinfo=EASTERN)
        btn = card.select_one(".card-btn-desktop a.event-btn, a.event-btn")
        href = btn["href"].strip() if btn and btn.get("href") else base_url
        low = desc.lower()
        cat = "gaming" if "trivia" in low else "comedy" if "comedy" in low else "music"
        key = (dt.isoformat(), title.lower())
        if key in seen:
            continue
        seen.add(key)
        item = {
            "name": title,
            "date": dt.isoformat(),
            "time_unknown": not m_time,
            "venue": "Bridge and Tunnel Brewery",
            "address": "15-35 Decatur St, Ridgewood, NY 11385",
            "url": href,
            "category": cat,
            "source": "Bridge and Tunnel Brewery",
            "description": desc,
        }
        m_price = re.search(r"(\$\d+(?:\.\d{2})?)", desc)
        if m_price:
            item["price"] = m_price.group(1)
        elif re.search(r"\bfree\b", desc, re.I):
            item["price"] = "Free"
        out.append(item)
    return out


_LPAC_DAYS_RE = re.compile(
    r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
    r"(\d{1,2}(?!\d)(?:st|nd|rd|th)?(?:\s*(?:,|&|and)\s*\d{1,2}(?:st|nd|rd|th)?(?![\d:]|\s*[ap]\.?m))*)", re.I)
# "2:30pm & 6pm" is two showings; the end of "7pm - 9pm" is not one
_LPAC_TIME_RE = re.compile(r"(?<![\d:])(?P<end>(?:-|\u2013|\bto\b)\s*)?(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\b", re.I)
_LPAC_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_lpac_links(page, url):
    """LaGuardia Performing Arts Center's listing: the page of each show."""
    base = url.rstrip("/") + "/"
    links = [urljoin(url, a["href"]).split("#")[0].split("?")[0] for a in BeautifulSoup(page, "html.parser").find_all("a", href=True)]
    return list(dict.fromkeys(u for u in links if u.startswith(base) and u != base))


def parse_lpac_show(page, url, today=None):
    """One LPAC show page: "Event Date: Wednesday, March 3rd at 2:30pm & 6pm Location: Little Theater Tickets: $20".
    One event per showing. The page prints no year: the weekday picks it, else the year nearest to today.
    Industry showcases (breakfast and networking for presenters) are left out."""
    today = today or datetime.now(EASTERN).date()
    soup = BeautifulSoup(page, "html.parser")
    meta = lambda name: ((soup.find("meta", property=name) or {}).get("content") or "").strip()
    title, about, image = meta("og:title"), meta("og:description"), meta("og:image")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = re.sub(r"[\s\u200b]+", " ", soup.get_text(" ", strip=True))
    m = re.search(r"Event Dates?\s*:\s*(.{4,200}?)\s*Location\s*:\s*(.{3,80}?)\s*Tickets?(?: Prices?)?\s*:\s*(.{0,60})", text, re.I)
    if not (title and m) or re.search(r"\bindustry showcase\b", text[:m.start()], re.I):
        return []
    when, room, cost = m.groups()
    times = [(int(h) % 12 + (12 if half.lower() == "p" else 0), int(mn or 0))
             for end, h, mn, half in _LPAC_TIME_RE.findall(when) if not end]
    weekday = next((i for i, name in enumerate(_LPAC_WEEKDAYS) if name in when.lower()), None)
    paid = re.match(r"\$\d+(?:\.\d\d)?", cost)
    price = paid.group(0) if paid else "Free" if re.match(r"free\b", cost, re.I) else None
    events = []
    first = True
    for month, numbers in _LPAC_DAYS_RE.findall(when):
        for number in re.findall(r"\d+", numbers):
            days = []
            for year in (today.year - 1, today.year, today.year + 1):
                try:
                    days.append(datetime.strptime(f"{month} {number} {year}", "%B %d %Y").date())
                except ValueError:
                    pass
            if first and weekday is not None:
                days = [d for d in days if d.weekday() == weekday] or days
            if not days:
                continue
            day = min(days, key=lambda d: abs((d - today).days))
            first = False
            for clock in times or [None]:
                e = {"name": title, "date": _utc(day, clock or (12, 0)), "url": url,
                     "venue": "LaGuardia Performing Arts Center", "address": "45-50 Van Dam St, Long Island City, NY 11101",
                     "price": price, "time_unknown": clock is None, "description": f"{re.sub(r'^LPAC.s ', '', room)}. {about}".strip()}
                if image:
                    e["image"] = image
                events.append(e)
    return events


_SITE_DATE_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),\s*(20\d\d)\b", re.I)


def _printed_day(text):
    """The first "January 7, 2027" in the text. The year must be printed: a list that keeps its old events would
    otherwise bring them back next year."""
    m = _SITE_DATE_RE.search(text or "")
    try:
        return datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").date() if m else None
    except ValueError:
        return None


def _start_clocks(text):
    """Start times in a line such as "7:00 PM & 9:00 PM", "6-8pm" or "4pm-1am": the end of a range is left out,
    and a start without am/pm takes the end's ("11-1pm" starts in the morning)."""
    clocks = []
    for h, mn, half, h2, half2 in re.findall(
            r"(?<![\d:])(\d{1,2})(?::(\d\d))?\s*([ap]\.?m\b\.?)?(?:\s*(?:-|–|—|to)\s*(\d{1,2})(?::\d\d)?\s*([ap]\.?m\b\.?))?", text or "", flags=re.I):
        if not (half or half2) or not 1 <= int(h) <= 12:
            continue
        pm = (half or half2).lower().startswith("p")
        if not half and pm and int(h) % 12 > int(h2) % 12:
            pm = False
        clocks.append((int(h) % 12 + (12 if pm else 0), int(mn or 0)))
    return list(dict.fromkeys(clocks))


PEOPLES_THEATRE = ("The People's Theatre", "419 W 206th St, New York, NY 10034")


def parse_peoples_theatre_show(page, url):
    """One People's Theatre show page: each date in its Schedule box, then lines such as "Events begin: 7:00 PM &
    9:00 PM" or "Reception: 6:00-8:00 PM". The hour the lobby or bar opens is not a start; a day with no other hour
    is listed without one. A show at another address is left out."""
    soup = BeautifulSoup(page, "html.parser")
    title = _text(soup.find("title")).split(" - The People")[0].strip()
    meta = lambda name: ((soup.find("meta", property=name) or {}).get("content") or "").strip()
    text = _text(soup)
    if not title or "206th" not in text:
        return []
    cost = re.search(r"Tickets(?: from)?:\s*(\$\d+(?:\.\d\d)?)", text)
    price = cost.group(1) if cost else "Free" if re.search(r"\bFree with RSVP\b", text, re.I) else None
    events = []
    for node in soup.select(".domino-highlight-date"):
        day = _printed_day(_text(node))
        if not day:
            continue
        info = node.find_next_sibling()
        lines = []
        if info is not None and "domino-highlight-date" not in (info.get("class") or []):
            for br in info.find_all("br"):
                br.replace_with("\n")
            lines = [ln for ln in info.get_text().split("\n") if not re.search(r"\b(?:open|opens|doors?)\b", ln, re.I)]
        begins = [ln for ln in lines if re.search(r"\bEvents? begins?\b", ln, re.I)]
        clocks = _start_clocks(begins[0]) if begins else sorted(_start_clocks(" ".join(lines)))[:1]
        for clock in clocks or [None]:
            e = {"name": title, "date": _utc(day, clock or (12, 0)), "url": url, "venue": PEOPLES_THEATRE[0],
                 "address": PEOPLES_THEATRE[1], "price": price, "time_unknown": clock is None}
            if meta("og:description"):
                e["description"] = meta("og:description")[:600]
            if meta("og:image"):
                e["image"] = meta("og:image")
            events.append(e)
    return events


def parse_sculpture_center(page, url):
    """SculptureCenter (Long Island City): one page holds every event since 2004, so only a card that prints its year
    is read. "Off-Site Program" events happen elsewhere and the card doesn't say where."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select(".item__wrap"):
        link, when = card.select_one(".item__title a[href]"), _text(card.select_one(".item__subtitle"))
        day = _printed_day(when)
        if not link or not day or re.match(r"(?i)off-?site\b", _text(link)):
            continue
        clock = (_start_clocks(_SITE_DATE_RE.sub(" ", when)) or [None])[0]
        e = {"name": _text(link), "date": _utc(day, clock or (12, 0)), "url": urljoin(url, link["href"]),
             "venue": "SculptureCenter", "address": "44-19 Purves St, Long Island City, NY 11101", "price": None,
             "time_unknown": clock is None}
        image = card.select_one("img[data-original]")
        if image:
            e["image"] = urljoin(url, image["data-original"])
        events.append(e)
    return list({(e["url"], e["date"]): e for e in events}.values())


def parse_dia_chelsea(page, url):
    """Dia Art Foundation's calendar for one of its places (Dia Chelsea): "Friday, January 15, 7 pm, and Saturday,
    January 16, 2027, 2:30 pm". One event per date; a date without a year takes the next one's."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select("article"):
        link, when, body = card.select_one(".col-content h1 a[href]"), _text(card.select_one("time")), _text(card)
        if not link or "Dia Chelsea" not in _text(card.select_one(".col-content p")):
            continue
        found = list(re.finditer(r"\b(" + "|".join(_DIA_MONTHS) + r")\s+(\d{1,2})(?:,\s*(20\d\d))?", when))
        year = None
        for i in range(len(found) - 1, -1, -1):
            m = found[i]
            year = int(m.group(3)) if m.group(3) else year
            if not year:
                continue
            try:
                day = datetime.strptime(f"{m.group(1)} {m.group(2)} {year}", "%B %d %Y").date()
            except ValueError:
                continue
            tail = when[m.end():found[i + 1].start() if i + 1 < len(found) else None]
            clocks = _start_clocks(tail) or _start_clocks(when[m.end():])
            for clock in clocks or [None]:
                e = {"name": _text(link), "date": _utc(day, clock or (12, 0)), "url": urljoin(url, link["href"]),
                     "venue": "Dia Chelsea", "address": "537 W 22nd St, New York, NY 10011",
                     "price": "Free" if re.search(r"New York, New York Free\b", body) else None, "time_unknown": clock is None}
                image = card.select_one(".col-image img[src]")
                if image:
                    e["image"] = urljoin(url, image["src"])
                events.append(e)
    return events


_DIA_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")


_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _weekday_day(text, today):
    """"Thu, Jan 14" or "Friday, Jan 8": the next such date from today, but only if it falls on that weekday. A date
    left over from an earlier year is on another day of the week, so it is not brought back."""
    m = re.search(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b",
                  text or "", re.I)
    if not m:
        return None
    for year in (today.year, today.year + 1):
        try:
            day = datetime.strptime(f"{m.group(2)} {m.group(3)} {year}", "%b %d %Y").date()
        except ValueError:
            continue
        if day >= today:
            return day if _WEEKDAYS[day.weekday()] == m.group(1).lower() else None
    return None


def _listing(name, day, clock, url, venue, address, price=None, image=None, description=None):
    e = {"name": name, "date": _utc(day, clock or (12, 0)), "url": url, "venue": venue, "address": address,
         "price": price, "time_unknown": clock is None}
    if image:
        e["image"] = image
    if description:
        e["description"] = description[:600]
    return e


def _card_image(card, url):
    image = card.select_one("img[src]")
    return urljoin(url, image["src"]) if image and not image["src"].startswith("data:") else None


def parse_icp(page, url):
    """International Center of Photography. Left out: admissions sessions for its school, members' events, and what is
    only online ("ICP's Library & Online" can be attended)."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select(".views-row-extra-cards__container"):
        link, tag = card.select_one(".event-card__title a[href]"), _text(card.select_one(".event-card__tag"))
        where = _text(card.select_one(".event-card__location"))
        date = _text(card.select_one(".event-date-group__date"))
        m = re.match(r"(20\d\d) (\d{1,2}) ([A-Z][a-z]{2})", date)
        if not link or not m or tag in ("School", "Member Events", "Private Event") or where.lower() in ("online", "zoom"):
            continue
        day = datetime.strptime(" ".join(m.groups()), "%Y %d %b").date()
        clock = (_start_clocks(_text(card.select_one(".event-card__date"))) or [None])[0]
        events.append(_listing(_text(link), day, clock, urljoin(url, link["href"]), "International Center of Photography",
                               "84 Ludlow St, New York, NY 10002", image=_card_image(card, url)))
    return events


def parse_mad_museum(page, url, today):
    """Museum of Arts and Design: "Thu, Jan 14 / 6-8 pm". Courses of several weeks and exhibitions print a range
    without a weekday date ("Weds, Jan 20-Feb 17, 2027") and are left out."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select(".views-row"):
        link, when = card.select_one(".grid-title a[href]"), _text(card.select_one(".grid-dates"))
        if not link or "/events/" not in link["href"] or re.search(r"\d\s*[-–—]\s*[A-Z][a-z]", when):
            continue
        day = _weekday_day(when, today)
        if day:
            clock = (_start_clocks(when.partition("/")[2].replace(" –", "–").replace("– ", "–")) or [None])[0]
            events.append(_listing(_text(link), day, clock, urljoin(url, link["href"]), "Museum of Arts and Design",
                                   "2 Columbus Cir, New York, NY 10019", image=_card_image(card, url)))
    return list({(e["url"], e["date"]): e for e in events}.values())


def parse_signature_theatre(page, url):
    """One month of Signature Theatre's calendar: a box per day, a row per performance. A row with seats left links to
    the checkout, so the show's own page is used where the same page names it."""
    soup = BeautifulSoup(page, "html.parser")
    if not soup.select_one('[class*="jixaw-cal"]'):
        raise RuntimeError("Signature Theatre: no calendar on the page (layout changed?)")
    shows = {_text(a).lower(): a["href"] for a in soup.select('.jixaw-cal__name a[href*="/show/"]')}
    events = []
    for box in soup.select(".jixaw-cal__day[id^=cal-20]"):
        day = datetime.strptime(box["id"][4:], "%Y-%m-%d").date()
        for row in box.select(".jixaw-cal__row"):
            link = row.select_one(".jixaw-cal__name a[href]")
            clocks = _start_clocks(_text(row.select_one(".jixaw-cal__time")))
            if not link or not clocks:
                continue
            name = _text(link)
            e = _listing(name, day, clocks[0], urljoin(url, shows.get(name.lower(), link["href"])), "Signature Theatre",
                         "480 W 42nd St, New York, NY 10036")
            if row.select_one(".jixaw-badge--sold_out"):
                e["sold_out"] = True
            events.append(e)
    return events


CHOCOLATE_FACTORY = ("The Chocolate Factory Theater", "38-33 24th St, Long Island City, NY 11101")


def parse_chocolate_factory_list(page, url):
    """[(url, name, price)] of the season's shows with a dated page of their own."""
    rows = []
    for card in BeautifulSoup(page, "html.parser").select(".title-meta-wrapper"):
        link, when = card.select_one(".the-title a[href]"), _text(card.select_one(".event-data"))
        if link and re.search(r"[A-Z][a-z]+ \d{1,2}\b", when) and re.search(r"20\d\d", when):
            title, cost = _text(card.select_one(".second-title")), _text(card.select_one(".event-price"))
            free = re.match(r"free\b", cost, re.I)
            rows.append((urljoin(url, link["href"]), ": ".join(x for x in (_text(link), title) if x),
                         "Free" if free else re.sub(r"\s*[-–]\s*\$?", "–$", cost, count=1) if cost.startswith("$") else None))
    return rows


def parse_chocolate_factory_show(page, url, name, price):
    """A show's dates: "January 10-23, 2027", then a line per performance ("Sunday January 10 at 7pm"), or a single
    date and its hour. The hour the doors open is not the start."""
    box = next((b for b in BeautifulSoup(page, "html.parser").select(".mk-fancy-title") if re.search(r"20\d\d", _text(b))), None)
    if box is None:
        return []
    for br in box.find_all("br"):
        br.replace_with("\n")
    lines = [" ".join(ln.split()) for ln in box.get_text().split("\n") if ln.strip()]
    year = int(re.search(r"20\d\d", " ".join(lines)).group())
    months = "January|February|March|April|May|June|July|August|September|October|November|December"
    made = lambda m, clock: _listing(name, datetime.strptime(f"{m.group(1)} {m.group(2)} {year}", "%B %d %Y").date(), clock, url,
                                     *CHOCOLATE_FACTORY, price=price)
    events = []
    for ln in lines:
        m = re.match(rf"\w+day,? ({months}) (\d{{1,2}})\b(.*)", ln)
        if m:
            events += [made(m, clock) for clock in _start_clocks(m.group(3)) or [None]]
    if events:
        return events
    day = next(filter(None, (re.match(rf"(?:\w+day,? )?({months}) (\d{{1,2}}), 20\d\d", ln) for ln in lines)), None)
    if not day:
        return []
    clocks = _start_clocks(_SITE_DATE_RE.sub(" ", " ".join(ln for ln in lines if not re.search(r"\bdoors?\b", ln, re.I))))
    return [made(day, clocks[0] if clocks else None)]


def parse_graham_studio(page, url):
    """Martha Graham Studio Series, at the company's home since 2026 (it left 55 Bethune Street): headings for the title, then one for the date ("March 29 & 30, 2027 at 6:30pm")."""
    events, title = [], []
    for h in BeautifulSoup(page, "html.parser").select("h2, h3, h4"):
        text = _text(h)
        m = re.match(r"([A-Z][a-z]+) (\d{1,2})(?:\s*[&+]\s*(\d{1,2}))?, (20\d\d)\b(.*)", text)
        if not m:
            title.append(text)
            continue
        name, title = re.sub(r"\s+([:,])", r"\1", " ".join(t for t in title if t)).strip(" :"), []
        for d in filter(None, (m.group(2), m.group(3))):
            try:
                day = datetime.strptime(f"{m.group(1)} {d} {m.group(4)}", "%B %d %Y").date()
            except ValueError:
                continue
            if name:
                events.append(_listing(name, day, (_start_clocks(m.group(5)) or [None])[0], url, "Martha Graham Center",
                                       "1501 Broadway, 11th Floor, New York, NY 10036"))
    return events


def parse_asia_society(page, url):
    """Asia Society New York: "Saturday 16 Jan 2027 / 7:30 - 9 p.m." Webcasts are left out."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select(".node--type-event"):
        link, when = card.select_one(".card-title a[href]"), _text(card.select_one(".datetime"))
        kind = _text(card.select_one(".webcast-label")).lower()
        m = re.search(r"(\d{1,2}) ([A-Z][a-z]{2})[a-z]* (20\d\d)(.*)", when)
        if not link or not m or not link["href"].startswith("/new-york/") or (kind and "in-person" not in kind):
            continue
        day = datetime.strptime(" ".join(m.groups()[:3]), "%d %b %Y").date()
        events.append(_listing(_text(link), day, (_start_clocks(m.group(4)) or [None])[0], urljoin(url, link["href"]),
                               "Asia Society", "725 Park Ave, New York, NY 10021", image=_card_image(card, url),
                               description=_text(card.select_one(".teaser-text"))))
    return list({(e["url"], e["date"]): e for e in events}.values())


def parse_new_museum(page, url):
    """New Museum: the page is drawn in the browser, from a list of its next dozen events that comes with it."""
    data = BeautifulSoup(page, "html.parser").find("script", id="__NEXT_DATA__")
    rows = json.loads(data.string)["props"]["pageProps"]["__TEMPLATE_QUERY_DATA__"]["events"]["nodes"] if data else None
    if rows is None:
        raise RuntimeError("New Museum: no event list in the page (layout changed?)")
    events = []
    for row in rows:
        name = " ".join(BeautifulSoup(row.get("title") or "", "html.parser").get_text().split())
        try:
            start = datetime.strptime(row.get("startDate") or "", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if not name or not row.get("link") or re.search(r"(?i)\b(?:online|virtual|members[- ]only)\b", name):
            continue
        image = ((row.get("featuredImage") or {}).get("node") or {}).get("sourceUrl")
        events.append(_listing(name, start.date(), None if row.get("allDay") else (start.hour, start.minute), row["link"],
                               "New Museum", "235 Bowery, New York, NY 10002", image=image))
    return events


def parse_africa_center(page, url):
    """The Africa Center: the date and hour are attributes of each card."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select("[data-event-start-date]"):
        link = card.select_one(".eventsItemTitle a[href]")
        if not link or "Virtual" in _text(card):
            continue
        try:
            day = datetime.strptime(card["data-event-start-date"], "%Y-%m-%d").date()
        except ValueError:
            continue
        events.append(_listing(_text(link), day, (_start_clocks(card.get("data-event-start-time")) or [None])[0],
                               urljoin(url, link["href"]), "The Africa Center", "1280 5th Ave, New York, NY 10029"))
    return events


def parse_hudson_river_park(page, url, today):
    """Hudson River Park's events at every pier. Board and committee meetings are left out."""
    events = []
    for card in BeautifulSoup(page, "html.parser").select("a.events-listing__card-link[href]"):
        when, kind = _text(card.select_one(".events-listing__date")), _text(card.select_one(".events-listing__format"))
        name, where = _text(card.select_one(".events-listing__title-text")), _text(card.select_one(".events-listing__location"))
        day = _weekday_day(when, today)
        if not name or not day or "Public Meetings" in kind:
            continue
        clock = (_start_clocks(re.sub(r"^.*?[A-Z][a-z]{2} \d{1,2}\b", "", when)) or [None])[0]
        address = "25 11th Ave, New York, NY 10011" if where == "Pier 57" else ", ".join(
            x for x in (where, "Hudson River Park, New York, NY") if x)
        events.append(_listing(name, day, clock, urljoin(url, card["href"]),
                               f"Hudson River Park ({where})" if where else "Hudson River Park", address, image=_card_image(card, url)))
    return list({(e["url"], e["date"]): e for e in events}.values())


def parse_museum_of_the_dog(page, url):
    """AKC Museum of the Dog: event data for one month. Its plugin writes noon in New York as "12:00:00+00:00", so the
    zone is ignored. Trips to dog shows in other cities are left out."""
    events = []
    for script in BeautifulSoup(page, "html.parser").select('script[type="application/ld+json"]'):
        try:
            rows = json.loads(script.string or "", strict=False)
        except ValueError:
            continue
        for row in rows if isinstance(rows, list) else [rows]:
            place = row.get("location") if isinstance(row, dict) else None
            if not isinstance(place, dict) or "101 Park" not in json.dumps(place) or not re.match(r"20\d\d-\d\d-\d\dT", str(row.get("startDate"))):
                continue
            start = datetime.fromisoformat(row["startDate"][:16])
            clock = (start.hour, start.minute) if start.hour else None
            image = row.get("image")
            events.append(_listing(unescape(row.get("name") or ""), start.date(), clock, row.get("url") or url, "AKC Museum of the Dog",
                                   "101 Park Ave, New York, NY 10178", image=image if isinstance(image, str) else None))
    return [e for e in events if e["name"]]


MODULAR_SOCIETY = ("New York Modular Society", "https://nyms.love/")


def parse_modular_society_links(page, url):
    """New York Modular Society's calendar: the pages of the events under "Upcoming Events". The "Past Events" below
    them give a day without a year, so they are not read."""
    links, upcoming = [], None
    for node in BeautifulSoup(page, "html.parser").select("h1, h2, h3, a[href]"):
        if node.name != "a":
            text = _text(node).lower()
            if text == "upcoming events" and upcoming is None:
                upcoming = True
            elif text == "past events" and upcoming:
                break
        elif upcoming and re.search(r"/events/[^/?#]+/?$", node["href"]):
            links.append(urljoin(url, node["href"]))
    if upcoming is None:
        raise RuntimeError("New York Modular Society: no \"Upcoming Events\" on the calendar (layout changed?)")
    return list(dict.fromkeys(links))


def parse_modular_society_event(page, url):
    """One event's page. Its "Add to Calendar" link is a whole calendar entry, with the year, the end and the place
    ("Transmitter Brewing 141 Flushing Ave Brooklyn 11205")."""
    soup = BeautifulSoup(page, "html.parser")
    link = soup.select_one('a[href^="data:text/calendar"]')
    entry = unescape(unquote(link["href"])) if link else ""
    field = lambda name, end=r"\r?\n": next((m.group(1).strip() for m in [re.search(rf"(?s)\n{name}:(.*?){end}", entry)] if m), "")
    try:
        start = datetime.strptime(field("DTSTART"), "%Y%m%dT%H%M%S")
    except ValueError:
        return []
    m = re.match(r"(.+?),?\s+(\d.*)", field("LOCATION"))
    venue, address = m.groups() if m else (field("LOCATION"), "")
    name = field("SUMMARY")
    if not name or not venue:
        return []
    price = next((t for t in soup.stripped_strings if re.fullmatch(r"(?i)free|\$\d+(?:\.\d\d)?(?:\s*[-–]\s*\$?\d+(?:\.\d\d)?)?", t)), None)
    # Midnight is what its form fills in when nobody typed an hour
    clock = (start.hour, start.minute) if (start.hour, start.minute) != (0, 0) else None
    about = " ".join(field("DESCRIPTION", r"\r?\nLOCATION:").split())
    e = _listing(name, start.date(), clock, url, venue, address, "Free" if (price or "").lower() == "free" else price, description=about)
    e["host"], e["host_url"] = MODULAR_SOCIETY
    try:
        end = datetime.strptime(field("DTEND"), "%Y%m%dT%H%M%S")
        if clock and timedelta(minutes=30) <= end - start <= timedelta(hours=14):
            e["ends_at"] = _utc(end.date(), (end.hour, end.minute))
    except ValueError:
        pass
    return [e]


def parse_patchbay(page, url):
    """Patchbay, the society's free monthly show and gear swap: one page that always describes the next one, as a list of
    When, Where and Cost. Its day has the year, so last month's page is dropped as past until the next is announced."""
    soup, facts = BeautifulSoup(page, "html.parser"), {}
    for term in soup.select("dt"):
        value = term.find_next_sibling("dd")
        if value:
            facts.setdefault(_text(term).lower(), list(value.stripped_strings))
    when, where = facts.get("when") or [], facts.get("where") or []
    day = _printed_day(" ".join(when))
    if not day or not where:
        raise RuntimeError("Patchbay: no When or Where on the page (layout changed?)")
    acts = [t for t in (_text(h) for h in soup.select("#lineup h3")) if t and not re.search(r"(?i)\b(?:more performers|soon|tba)\b", t)]
    clocks = _start_clocks(re.sub(r".*?20\d\d", "", " ".join(when), count=1))
    e = _listing("Patchbay: live modular synths and gear swap", day, (clocks or [None])[0], url, where[0], " ".join(where[1:]),
                 "Free" if re.match(r"(?i)free\b", " ".join(facts.get("cost") or [])) else None,
                 description="Live modular synthesis" + (f" from {', '.join(acts)}" if acts else "") + ", with a buy, sell and trade floor for synths, pedals and art.")
    e["host"], e["host_url"] = MODULAR_SOCIETY
    return [e]


_54_BELOW_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_54_below(page, url, year=None):
    """Feinstein's/54 Below monthly calendar (/calendar/?month=January+2027).

    Each day cell carries its month abbreviation and day number, and each <li> under ul.events has
    the canonical /events/... link and showtime(s). Overflow days from adjacent months (adj-month)
    and livestreams (class 'live' or /events/livestream...) are skipped."""
    soup = BeautifulSoup(page, "html.parser")
    if year is None:
        m = re.search(r"month=[A-Za-z]+\+(\d{4})", url or "")
        year = int(m.group(1)) if m else datetime.now(EASTERN).year
    cells = soup.select("div.date.day.has_perfs")
    if not cells:
        raise RuntimeError("54 Below: no calendar day cells found (layout changed?)")
    events = []
    for cell in cells:
        classes = set(cell.get("class") or [])
        if "adj-month" in classes or "day--pad" in classes:
            continue
        m_el = cell.select_one(".day__month")
        d_el = cell.select_one(".day__number")
        if not m_el or not d_el:
            continue
        month_num = _54_BELOW_MONTHS.get(_text(m_el).lower()[:3])
        day_m = re.search(r"\d+", _text(d_el))
        if not month_num or not day_m:
            continue
        try:
            day = date(year, month_num, int(day_m.group(0)))
        except ValueError:
            continue
        for li in cell.select("ul.events > li"):
            li_classes = set(li.get("class") or [])
            if "live" in li_classes:
                continue
            links = [a for a in li.find_all("a", href=True) if "/events/" in a["href"]]
            if not links:
                continue
            chosen = next((a for a in links if _text(a)), links[0])
            href = urljoin(url, chosen["href"].strip())
            if "/events/livestream" in href.lower():
                continue
            title = _text(chosen)
            if not title or title.upper().startswith("LIVESTREAM"):
                continue
            li_text = _text(li)
            times = re.findall(r"\b(\d{1,2}:\d{2}\s*[ap]m)\b", li_text, re.I)
            clocks = [c for c in (_clock(t) for t in dict.fromkeys(t.lower().replace(" ", "") for t in times)) if c]
            for clock in (clocks or [None]):
                e = _listing(
                    title, day, clock, href,
                    "Feinstein's/54 Below", "254 W 54th St, New York, NY 10019",
                )
                e["category"] = "music"
                events.append(e)
    return events


def parse_harbor_nyc(page, url):
    """Harbor NYC Rooftop & The Stafford Room (/events): inline Speakeasy EVENTS JS array."""
    import ast
    m = re.search(r"var\s+EVENTS\s*=\s*\[(.*?)\]\s*;", page, re.S)
    if not m:
        raise RuntimeError("Harbor NYC: EVENTS array not found on page (layout changed?)")
    body = m.group(1)
    events = []
    seen_ts = set()
    for obj_m in re.finditer(r"\{[^{}]*\}", body):
        raw = obj_m.group(0)
        # Quote unquoted JS object keys (e.g. id:, t:, room:, start:, f:, tk:, n:, p:)
        py_src = re.sub(r"([\{,]\s*)([A-Za-z_]\w*)\s*:", r'\1"\2":', raw)
        try:
            item = ast.literal_eval(py_src)
        except (SyntaxError, ValueError):
            continue
        if not isinstance(item, dict):
            continue
        ev_id = str(item.get("id") or "").strip()
        title = str(item.get("t") or "").strip()
        start_str = str(item.get("start") or "").strip()
        if not ev_id or not title or not start_str:
            continue
        try:
            start_dt = datetime.fromisoformat(start_str)
        except ValueError:
            continue
        room = str(item.get("room") or "harbor").lower()
        venue = "The Stafford Room" if room == "stafford" else "Harbor NYC Rooftop"
        ts_key = (title.lower(), start_dt.astimezone(timezone.utc).isoformat())
        if ts_key in seen_ts and venue.lower() not in title.lower():
            title = f"{title} ({venue})"
        seen_ts.add(ts_key)
        tk = str(item.get("tk") or "").strip()
        ev_url = f"https://spkeasy.com/event/{ev_id}?t={tk}" if tk else f"https://speakeasygo.com/event/{ev_id}"
        price = None
        if item.get("p"):
            amounts = [float(x) for x in re.findall(r"\$(\d+(?:\.\d{1,2})?)", str(item["p"]))]
            if amounts:
                lo = min(amounts)
                fmt = f"${int(lo)}" if lo == int(lo) else f"${lo:.2f}"
                price = f"From {fmt}" if len(amounts) > 1 else fmt
        desc = str(item.get("n") or "").strip() or None
        e = {
            "name": title,
            "date": start_dt.astimezone(timezone.utc).isoformat(),
            "url": ev_url,
            "venue": venue,
            "address": "621 W 46th St, New York, NY 10036",
            "category": "nightlife",
            "price": price,
        }
        if desc:
            e["description"] = desc
        if item.get("f"):
            e["image"] = f"https://media.speakeasygo.com/prod/{item['f']}"
        if item.get("end"):
            try:
                e["ends_at"] = datetime.fromisoformat(str(item["end"])).astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
        events.append(e)
    return events


def parse_art_house_jc(raw_json, url):
    """Art House Productions (Jersey City): Shopify /collections/upcomingevents/products.json."""
    data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    products = (data or {}).get("products")
    if not isinstance(products, list):
        raise RuntimeError("Art House Productions: products list not found (layout changed?)")
    events = []
    for p in products:
        raw_title = (p.get("title") or "").strip()
        handle = (p.get("handle") or "").strip()
        if not raw_title or not handle:
            continue
        parts = [s.strip() for s in raw_title.split("|")]
        title = parts[0]
        date_text = parts[1] if len(parts) > 1 else raw_title
        day = _printed_day(date_text)
        if not day:
            continue
        body = _text(BeautifulSoup(p.get("body_html") or "", "html.parser"))
        clocks = _start_clocks(body)
        clock = clocks[0] if clocks else None
        prices = [float(v["price"]) for v in (p.get("variants") or []) if v.get("price") and float(v["price"]) > 0]
        price = None
        if prices:
            lo = min(prices)
            fmt = f"${int(lo)}" if lo == int(lo) else f"${lo:.2f}"
            price = f"From {fmt}" if len(set(prices)) > 1 else fmt
        ev_url = f"https://www.arthouseproductions.org/products/{handle}"
        e = _listing(title, day, clock, ev_url, "Art House Productions", "345 Marin Blvd, Jersey City, NJ 07302", price=price, description=body[:300] or None)
        e["category"] = "theater"
        imgs = p.get("images") or []
        if imgs and imgs[0].get("src"):
            e["image"] = imgs[0]["src"]
        events.append(e)
    return events


def parse_jclibrary_libcal(raw_json, url):
    """Jersey City Free Public Library (jclibrary.libcal.com/ajax/calendar/list)."""
    data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    results = (data or {}).get("results")
    if not isinstance(results, list):
        raise RuntimeError("JC Library LibCal: results list not found (API changed?)")
    events = []
    for item in results:
        title = (item.get("title") or "").strip()
        if not title or title.upper() == "CLOSED" or item.get("online_event"):
            continue
        startdt = (item.get("startdt") or "").strip()
        if not startdt:
            continue
        try:
            dt = datetime.strptime(startdt[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        clock = None if item.get("all_day") else (dt.hour, dt.minute)
        branch = (item.get("location") or item.get("campus") or "Jersey City Free Public Library").strip()
        if "library" not in branch.lower() and "branch" not in branch.lower():
            branch = f"{branch} (JC Library)"
        ev_url = (item.get("url") or url).strip()
        desc = _text(BeautifulSoup(item.get("shortdesc") or "", "html.parser"))[:300] or None
        e = _listing(title, dt.date(), clock, ev_url, branch, f"{branch}, Jersey City, NJ", price="Free", description=desc)
        e["category"] = "community"
        events.append(e)
    return events


def _unescape_js_hex(text):
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text or "")


_TT_OCCURRENCE_RE = re.compile(
    r"sold_out:\s*(true|false).*?occurrence_(\d{4})(?:\\x2D|-)(\d{2})(?:\\x2D|-)(\d{2})(.*?)thisDate\.times\s*=\s*times",
    re.S,
)
_TT_TIME_BLOCK_RE = re.compile(
    r'url:\s*"([^"]*)".*?date_string:\s*"([^"]*)"',
    re.S,
)


def parse_tickettailor_select_date(page, url, title, venue, address, category="comedy"):
    """Ticket Tailor recurring-event /select-date page (e.g. The Laugh Tour Comedy Club).

    The HTML embeds a JS block with one `thisDate` per date (`occurrence_YYYY-MM-DD`) and
    an array of `times` objects holding each showtime's `date_string` and checkout `url`.
    """
    events = []
    for m in _TT_OCCURRENCE_RE.finditer(page or ""):
        if m.group(1) == "true":
            continue
        try:
            day = date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
        except ValueError:
            continue
        body = m.group(5)
        for tm in _TT_TIME_BLOCK_RE.finditer(body):
            rel_url = _unescape_js_hex(tm.group(1)).strip()
            raw_time = _text(BeautifulSoup(_unescape_js_hex(tm.group(2)), "html.parser"))
            clocks = _start_clocks(raw_time)
            clock = clocks[0] if clocks else None
            ev_url = urljoin("https://www.tickettailor.com", rel_url) if rel_url else url
            e = _listing(title, day, clock, ev_url, venue, address)
            e["category"] = category
            events.append(e)
    return events


_SMITH_MONTH_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b"
)
_SMITH_TIME_RANGE_RE = re.compile(
    r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?\s*(?:to|[-–])\s*(\d{1,2})(?::(\d{2}))?\s*(AM|PM)",
    re.I,
)


def parse_smithmade_events(page, url, venue="Porta Jersey City", address="135 Newark Ave, Jersey City, NJ 07302",
                           category="nightlife"):
    """Smith hospitality events page (smithmade.org/events/location/porta-jersey-city)."""
    soup = BeautifulSoup(page or "", "html.parser")
    sec = soup.select_one("section.events-listing") or soup
    sec_text = _text(sec)
    mm = _SMITH_MONTH_RE.search(sec_text)
    if not mm:
        return []
    month_num = _54_BELOW_MONTHS.get(mm.group(1).lower()[:3])
    year_num = int(mm.group(2))
    if not month_num:
        return []
    events = []
    for row in sec.select("div.results > div"):
        day_num = None
        date_box = row.select_one(".date") or row
        for el in date_box.find_all(["p", "span"], limit=10):
            txt = _text(el)
            if re.fullmatch(r"\d{1,2}", txt):
                day_num = int(txt)
                break
        if not day_num:
            continue
        try:
            day = date(year_num, month_num, day_num)
        except ValueError:
            continue
        for blk in row.select(".event-listing-block"):
            h2 = blk.find(["h2", "h3"])
            title = _text(h2) if h2 else ""
            if not title:
                continue
            meta = _text(blk.select_one(".event-meta") or blk)
            clock = None
            tm = _SMITH_TIME_RANGE_RE.search(meta)
            if tm:
                hr, mn = int(tm.group(1)), int(tm.group(2) or 0)
                ampm = (tm.group(3) or "").lower()
                end_ampm = (tm.group(6) or "").lower()
                if not ampm:
                    # "9:00 to 2:00 AM" -> 9:00 PM; "11:00 to 3:00 PM" -> 11:00 AM
                    ampm = "pm" if (end_ampm == "am" and hr >= 6) else end_ampm
                if 1 <= hr <= 12:
                    hr24 = (hr % 12) + (12 if ampm == "pm" else 0)
                    clock = (hr24, mn)
            else:
                clocks = _start_clocks(meta)
                clock = clocks[0] if clocks else None
            img = blk.find("img", src=True)
            e = _listing(title, day, clock, url, venue, address)
            e["category"] = category
            if img and img["src"].startswith("http"):
                e["image"] = img["src"]
            events.append(e)
    return events


_TOCKIFY_VIRTUAL_RE = re.compile(r"^(?:online|virtual|zoom|webinar)\b", re.I)


def _tockify_category(tags, default_category):
    low = " ".join(str(t).lower() for t in (tags or []))
    if "comedy" in low:
        return "comedy"
    if "dance" in low:
        return "dance"
    if "music" in low or "concert" in low or "jazz" in low:
        return "music"
    if "theater" in low or "theatre" in low or "stage" in low:
        return "theater"
    if "film" in low or "cinema" in low or "movie" in low:
        return "film"
    if "literary" in low or "book" in low or "poetry" in low:
        return "books"
    if "art" in low or "exhibition" in low or "gallery" in low:
        return "art"
    return default_category or "community"


def parse_tockify(raw_json, calname, page_url=None, default_venue=None, default_address=None, default_category=None):
    """Tockify public JSON event feed (/api/ngevent?calname=...)."""
    data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    items = (data or {}).get("events")
    if not isinstance(items, list):
        raise RuntimeError(f"Tockify ({calname}): events list not found (API changed?)")
    events = []
    for item in items:
        if not isinstance(item, dict):
            continue
        content = item.get("content") or {}
        when = item.get("when") or {}
        start = when.get("start") or {}
        start_ms = start.get("millis")
        title = ((content.get("summary") or {}).get("text") or "").strip()
        if not title or start_ms is None:
            continue
        place = (content.get("place") or "").strip() or (default_venue or "")
        if _TOCKIFY_VIRTUAL_RE.match(place):
            continue
        address = (content.get("address") or "").strip() or (default_address or "")
        if not place and not address:
            continue
        try:
            start_dt = datetime.fromtimestamp(float(start_ms) / 1000.0, timezone.utc)
        except (TypeError, ValueError, OSError):
            continue
        ev_url = ""
        for cand in (content.get("customButtonLink"), content.get("url")):
            if isinstance(cand, str) and cand.strip().startswith(("http://", "https://")):
                ev_url = cand.strip()
                break
        if not ev_url:
            eid = item.get("eid") or {}
            uid, tid = eid.get("uid"), eid.get("tid")
            if uid is not None and tid is not None and calname:
                ev_url = f"https://tockify.com/{calname}/detail/{uid}/{tid}"
            else:
                ev_url = page_url or f"https://tockify.com/{calname}/pinboard"
        desc = ((content.get("description") or {}).get("text") or "").strip()
        tags = ((content.get("tagset") or {}).get("tags") or {}).get("default") or []
        e = {
            "name": title,
            "date": start_dt.isoformat(),
            "url": ev_url,
            "venue": place or address.split(",")[0].strip(),
            "address": address,
            "price": None,
            "time_unknown": bool(when.get("allDay")),
            "category": _tockify_category(tags, default_category),
        }
        end_ms = (when.get("end") or {}).get("millis")
        if end_ms is not None and float(end_ms) > float(start_ms):
            try:
                e["ends_at"] = datetime.fromtimestamp(float(end_ms) / 1000.0, timezone.utc).isoformat()
            except (TypeError, ValueError, OSError):
                pass
        loc = content.get("location") or {}
        if loc.get("latitude") is not None and loc.get("longitude") is not None:
            try:
                e["lat"] = round(float(loc["latitude"]), 6)
                e["lng"] = round(float(loc["longitude"]), 6)
            except (TypeError, ValueError):
                pass
        if desc:
            e["description"] = desc[:600]
        events.append(e)
    return events


_DB_PRICE_RE = re.compile(r"\b(?:Free|(?:From\s+)?\$\d+(?:\.\d{2})?)\b", re.I)


def parse_dungeon_books(page, url, venue="Dungeon Books", address="115 Brunswick St, Jersey City, NJ 07302"):
    """Dungeon Books (Jersey City) /events page: <li data-day='YYYY-MM-DD'> event cards."""
    soup = BeautifulSoup(page or "", "html.parser")
    cards = soup.select("li[data-day]")
    events = []
    seen = set()
    for card in cards:
        raw_day = (card.get("data-day") or "").strip()
        try:
            day = date.fromisoformat(raw_day)
        except ValueError:
            continue
        heading = card.find(["h3", "h4"])
        title = _text(heading)
        if not title:
            continue
        ps = [_text(p) for p in card.find_all("p")]
        clock = None
        for ptxt in ps:
            clock = _clock(ptxt)
            if clock:
                break
        key = (title.lower(), day, clock)
        if key in seen:
            continue
        seen.add(key)
        link = card.find("a", href=True)
        ev_url = urljoin(url, link["href"].strip()) if link else url
        card_text = _text(card)
        pm = _DB_PRICE_RE.search(card_text)
        price = pm.group(0) if pm else None
        if price and price.lower() == "free":
            price = "Free"
        cat_label = (ps[0] if ps else "").lower()
        category = "games" if ("rpg" in cat_label or "game" in cat_label) else "books"
        img = card.find("img", src=True)
        img_url = img["src"] if img and img["src"].startswith("http") else None
        e = _listing(title, day, clock, ev_url, venue, address, price=price, image=img_url)
        e["category"] = category
        events.append(e)
    return events


_LSC_TICKET_DATE_RE = re.compile(r"/buy-tickets/lsc-after-dark/(\d{4}-\d{2}-\d{2})\b")
_LSC_DATE_PARENS_RE = re.compile(r"\s*\((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}[^)]*\)\s*$", re.I)


def parse_lsc_after_dark(page, url, venue="Liberty Science Center",
                         address="222 Jersey City Blvd, Jersey City, NJ 07305"):
    """Liberty Science Center — LSC After Dark (/explore/lsc-after-dark) 21+ evening events."""
    soup = BeautifulSoup(page or "", "html.parser")
    events = []
    seen = set()
    for a in soup.find_all("a", href=True):
        m = _LSC_TICKET_DATE_RE.search(a["href"])
        if not m:
            continue
        try:
            day = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        ev_url = urljoin(url, a["href"].strip())
        if (day, ev_url) in seen:
            continue
        seen.add((day, ev_url))
        container = a.find_parent("div", class_="wysiwyg") or a.find_parent(["section", "article", "div"])
        heading = container.find(["h3", "h2", "h4"]) if container else None
        raw_title = _LSC_DATE_PARENS_RE.sub("", _text(heading)).strip() if heading else ""
        if not raw_title:
            continue
        title = raw_title if "after dark" in raw_title.lower() else f"LSC After Dark: {raw_title}"
        desc = None
        if container:
            paras = [_text(p) for p in container.find_all("p") if len(_text(p)) >= 40]
            if paras:
                desc = paras[0]
        img = container.find("img", src=True) if container else None
        img_url = urljoin(url, img["src"]) if img and img["src"].startswith(("http", "/")) else None
        e = _listing(title, day, (18, 0), ev_url, venue, address, image=img_url, description=desc)
        e["ends_at"] = _utc(day, (22, 0))
        e["category"] = "nightlife"
        events.append(e)
    return events





