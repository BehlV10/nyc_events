"""Small readers for venue calendars none of the shared engines can read.

squarespace_page  A Squarespace calendar read from the page people see. The JSON copy the "squarespace" engine uses
                  is closed by many sites' robots.txt ("Disallow: /*?format=json"); the page is open, and it prints
                  the time and hall (some sites have the wrong time zone set, which only shows in the JSON).
momath            National Museum of Mathematics: one table, online and in-person rows side by side.
intrepid          Intrepid Museum: cards, six to a page.
qpac              Queensborough Performing Arts Center: one page for the season.

Each parse_* function takes the page's HTML, so the tests run on saved pages. Nothing here guesses a place: an event
that names no hall is dropped unless the calendar belongs to one building.
"""
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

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
    for art in BeautifulSoup(page, "html.parser").select("article.eventlist-event--upcoming"):
        link, day_tag = art.select_one("a.eventlist-title-link"), art.select_one("time.event-date[datetime]")
        clock = _clock(_text(art.select_one("time.event-time-localized-start, time.event-time-localized")))
        title = _text(link)
        if not (title and day_tag and clock) or _CLOSED_RE.search(title) or (skip and skip.search(_text(art))):
            continue
        event = {"name": title, "date": _utc(date.fromisoformat(day_tag["datetime"][:10]), clock),
                 "url": urljoin(url, link["href"]), "venue": venue, "price": None}
        if address:
            event["address"] = address
        if own_location:
            place, pin = art.select_one(".eventlist-meta-address"), art.select_one("a.eventlist-meta-address-maplink")
            hall = next(iter(place.stripped_strings), "") if place else ""
            street = (parse_qs(urlparse(pin["href"]).query).get("q") or [""])[0] if pin else ""
            if not hall or not re.search(r"\d", street):
                continue
            event["venue"], event["address"] = hall, re.sub(r",?\s*United States$", "", street).strip()
        about = _text(art.select_one(".eventlist-excerpt") or art.select_one(".eventlist-description"))
        if about:
            event["description"] = about[:600]
        img = art.select_one("img[data-src], img[src]")
        src = (img.get("data-src") or img.get("src") or "") if img else ""
        if src.startswith("http"):
            event["image"] = src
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
