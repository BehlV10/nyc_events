"""Small readers for venue calendars none of the shared engines can read.

squarespace_page  A Squarespace events page (squarespace_pages.py) of a presenter without a house, or a room whose
                  calendar needs its closing notices and office address left out.
momath            National Museum of Mathematics: one table, online and in-person rows side by side.
intrepid          Intrepid Museum: cards, six to a page.
qpac              Queensborough Performing Arts Center: one page for the season.
grove34           Grove 34 (Astoria comedy): the home page lists the shows, each show's page has its time.
ourhouse          Our House (Astoria): a hand-built events page, one block of text per night.

Each parse_* function takes the page's HTML, so the tests run on saved pages. Nothing here guesses a place: an event
that names no hall is dropped unless the calendar belongs to one building.
"""
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin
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


