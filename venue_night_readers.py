"""Readers for the nights small venues and clubs announce on their own pages.

pieces          Pieces Bar: the events page is one flyer per weekly night. The night's name and day are in the page; the
                hour is only printed on the flyer, so it is kept here per flyer file. A new flyer has no hour until
                someone reads it, and the night is listed without one.
weekly_notice   One sentence on a venue's or host's page ("Live traditional Irish music every Monday at 8pm"). The day
                and the hour come from the sentence, so the night goes when the sentence does.
yu_and_me       Yu & Me Books: the events page, and the book club dates.
comedy_cellar   The Comedy Cellar's line-ups, one answer per day: every room's shows and who is on them.
snug_harbor     Snug Harbor's calendar data, at most ten rows a request.

Each parse_* function takes the page (or its data), so the tests run on saved copies. Hours and prices nobody states
are left out, never guessed.
"""
import html
import re
from datetime import date, datetime, timedelta

from bs4 import BeautifulSoup

from calendar_readers import EASTERN, _clock, _text, _utc

WEEKS = 8
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _today():
    return datetime.now(EASTERN).date()


def _event(name, day, clock, url, venue, address=None, **extra):
    """clock None: the page gives no hour. The event is stored at midnight and marked so the site prints no time."""
    event = {"name": name, "date": _utc(day, clock or (0, 0)), "url": url, "venue": venue, "price": None}
    if clock is None:
        event["time_unknown"] = True
    if address:
        event["address"] = address
    event.update({k: v for k, v in extra.items() if v})
    return event


def _weekly_days(weekday, today, cancelled=None):
    first = today + timedelta(days=(weekday - today.weekday()) % 7)
    days = [first + timedelta(weeks=w) for w in range(WEEKS)]
    return [d for d in days if not (cancelled and cancelled(d))]


# --- Pieces Bar ---------------------------------------------------------------------------------
PIECES_VENUE = "Pieces Bar"
PIECES_ADDRESS = "8 Christopher St, New York, NY 10014"
# Read off each flyer on 2026-12-22, by the upload number in its address: the hour, and "Free" where it prints "no cover".
PIECES_FLYERS = {
    "22607015": ((21, 0), None),    # Queen 4 Queen
    "13325731": ((22, 0), "Free"),  # Drag Wars
    "23343502": ((21, 0), None),    # 2 Stupid Queens
    "13325780": ((22, 0), None),    # Hi-Drag
    "13325791": ((20, 0), None),    # Busted
    "13325797": ((22, 0), None),    # Snatched
    "13325808": ((20, 0), None),    # Jasmine Live
    "13325843": ((22, 0), None),    # Thursdate
    "17770241": ((20, 0), "Free"),  # Trading Spaces
    "29842712": ((22, 0), None),    # Frisky
    "14098505": ((16, 0), None),    # Get Happy Hour
    "13325884": ((23, 0), None),    # Sinful
    "20125187": ((16, 0), None),    # Drag Bingo
    "13325894": ((20, 0), None),    # Caramel Kiss'd
    "18875298": ((22, 0), None),    # Spunk
}
_PIECES_ALT_RE = re.compile(r"^Flyer for (.+?)\s+(" + "|".join(WEEKDAYS) + r")s?$", re.I)


def _flyer_key(src):
    """'/images/582/22607015/Q4Q2026-DFo5.JPG' -> '22607015'. A replaced flyer gets a new number."""
    m = re.search(r"/images/\d+/(\d+)/", src or "")
    return m.group(1) if m else None


def parse_pieces(page, url, today=None, cancelled=None):
    today, events = today or _today(), []
    for img in BeautifulSoup(page, "html.parser").find_all("img", alt=True):
        m = _PIECES_ALT_RE.match(" ".join(img["alt"].split()))
        if not m:
            continue
        clock, price = PIECES_FLYERS.get(_flyer_key(img.get("src")), (None, None))
        day_name = m.group(2).capitalize()
        for day in _weekly_days(WEEKDAYS.index(m.group(2).lower()), today, cancelled):
            events.append(_event(f"{m.group(1)} @ Pieces", day, clock, url, PIECES_VENUE, PIECES_ADDRESS, price=price,
                                 description=f"{day_name}s at Pieces, the West Village drag bar."))
    return events


# --- Comedy Cellar ------------------------------------------------------------------------------
CELLAR_VENUE = "Comedy Cellar"
CELLAR_ADDRESS = "117 MacDougal St, New York, NY 10012"
CELLAR_PAGE = "https://www.comedycellar.com/new-york-line-up/"
# The rooms around the corner are billed under their own names. Any other heading is the show's title.
_CELLAR_ROOMS = (
    (re.compile(r"^macdougal\b", re.I), CELLAR_VENUE, CELLAR_ADDRESS),   # also typed "MacDougal Stree"
    (re.compile(r"^village underground$", re.I), "Comedy Cellar at the Village Underground", "130 W 3rd St, New York, NY 10012"),
    (re.compile(r"^fat black pussycat\b.*\bbar\b", re.I), "Comedy Cellar at Fat Black Pussycat (Bar)", "130 W 3rd St, New York, NY 10012"),
    (re.compile(r"^fat black pussycat\b", re.I), "Comedy Cellar at Fat Black Pussycat (Lounge)", "130 W 3rd St, New York, NY 10012"),
)
_CELLAR_NAMED = 3


def _cellar_day(text):
    try:
        return datetime.strptime(" ".join((text or "").split()), "%A %B %d, %Y").date()
    except ValueError:
        return None


def parse_comedy_cellar(data, day):
    """One day's answer: {"show": {"html", "date": "Saturday January 2, 2027"}}. An answer for another day is dropped.
    A 12:30 am show belongs to the night before it, so it is dated the next morning. Two rooms that start together are
    entered a minute apart ("8:00", "8:01"): the odd minute is the club's bookkeeping, not a start time."""
    show = (data or {}).get("show") or {}
    if _cellar_day(show.get("date")) != day:
        return []
    events = []
    for head in BeautifulSoup(show.get("html") or "", "html.parser").select(".set-header"):
        clock, title = _clock(_text(head.select_one(".bold"))), _text(head.select_one(".title"))
        if not clock or not title:
            continue
        hour, minute = clock
        minute -= minute % 5 == 1
        lineup = head.find_next_sibling(class_="lineup")
        acts = [_text(n) for n in lineup.select(".name")] if lineup else []
        acts = [a for a in acts if a]
        room = next(((venue, address) for pattern, venue, address in _CELLAR_ROOMS if pattern.search(title)), None)
        if room:
            if not acts:
                name = "Comedy Cellar Showcase"
            else:
                more = len(acts) - _CELLAR_NAMED
                name = ", ".join(acts[:_CELLAR_NAMED]) + (f" + {more} more" if more > 0 else "")
        else:
            name = title
        venue, address = room or (CELLAR_VENUE, CELLAR_ADDRESS)
        # Each show gets its own link: rooms start together, and shows sharing one link would be merged as duplicates
        toggle = head.select_one("[data-lineup-id]")
        link = f"{CELLAR_PAGE}?event_id={toggle['data-lineup-id']}" if toggle else CELLAR_PAGE
        events.append(_event(name, day + timedelta(days=hour < 5), (hour, minute), link, venue, address,
                             description=f"On the line-up: {', '.join(acts)}." if acts else None))
    return events


# --- One sentence on a page ---------------------------------------------------------------------
def parse_weekly_notice(page, url, name, notice_re, venue, address=None, today=None, cancelled=None):
    """notice_re finds the sentence and names its weekday "day" and, if it states one, its hour "time"."""
    m = re.search(notice_re, _text(BeautifulSoup(page, "html.parser")), re.I)
    weekday = m and re.sub(r"s$", "", m.group("day").lower())
    if weekday not in WEEKDAYS:
        return []
    clock = _clock(m.groupdict().get("time"))
    return [_event(name, day, clock, url, venue, address)
            for day in _weekly_days(WEEKDAYS.index(weekday), today or _today(), cancelled)]


# --- Yu & Me Books ------------------------------------------------------------------------------
YUME_VENUE = "Yu & Me Books"
YUME_ADDRESS = "44 Mulberry St, New York, NY 10013"
_YUME_WHEN_RE = re.compile(r"([A-Z][a-z]+) (\d{1,2}), (20\d\d)(?: at (.+))?", re.I)
_YUME_ELSEWHERE_RE = re.compile(r"^@\s*([^,.]+),\s*(\d+ [^.]*?)\.")
_YUME_CLUB_RE = re.compile(r"discussion of (.+?) \(([A-Z][a-z]{2})[a-z]* (\d\d), (.+? Book Club)\), held on \w+day, ([A-Z][a-z]+) (\d{1,2})"
                           r"(?:, from (\d{1,2}(?::\d\d)?)(?:\s*[–-]\s*\d{1,2}(?::\d\d)?)?\s*([AP]M))?")


def parse_yu_and_me(page, url, today=None):
    """Each event is a dated caption, a heading and a paragraph. One held elsewhere opens with "@ <place>, <street>."."""
    today, events = today or _today(), []
    for box in BeautifulSoup(page, "html.parser").select(".image-with-text__content"):
        when = _YUME_WHEN_RE.search(_text(box.select_one(".image-with-text__text--caption")))
        name = _text(box.select_one(".image-with-text__heading"))
        if not when or not name or when.group(1)[:3].lower() not in _MONTHS:
            continue
        try:
            day = date(int(when.group(3)), _MONTHS.index(when.group(1)[:3].lower()) + 1, int(when.group(2)))
        except ValueError:
            continue
        if day < today:
            continue
        about = _text(box.select_one(".image-with-text__text.body"))
        venue, address = YUME_VENUE, YUME_ADDRESS
        if about.startswith("@"):
            place = _YUME_ELSEWHERE_RE.match(about)
            if not place:
                continue  # not at the shop, and no address to give instead
            venue, address = place.group(1).strip(), place.group(2).strip()
        link = box.find("a", href=re.compile(r"^https?://"))
        events.append(_event(name, day, _clock(when.group(4)), link["href"] if link else url, venue, address,
                             description=about[:600]))
    return events


def parse_yu_and_me_book_clubs(page, url, today=None):
    """The flyer's description: "... discussion of Go Tell It on the Mountain (Jan 27, Yu Up? Book Club), held on Friday,
    January 8, from 7–9 PM." "Jan 27" is the pick's month and year, not its day."""
    today, events, seen = today or _today(), [], set()
    for img in BeautifulSoup(page, "html.parser").find_all("img", alt=True):
        m = _YUME_CLUB_RE.search(" ".join(img["alt"].split()))
        if not m or m.group(0) in seen or m.group(5)[:3].lower() not in _MONTHS:
            continue
        seen.add(m.group(0))
        try:
            day = date(2000 + int(m.group(3)), _MONTHS.index(m.group(5)[:3].lower()) + 1, int(m.group(6)))
        except ValueError:
            continue
        if day >= today:
            clock = _clock(f"{m.group(7)} {m.group(8)}") if m.group(7) else None
            events.append(_event(f"{m.group(4)}: {m.group(1)}", day, clock, url, YUME_VENUE, YUME_ADDRESS))
    return events


# --- Snug Harbor --------------------------------------------------------------------------------
SNUG_VENUE = "Snug Harbor Cultural Center"
SNUG_ADDRESS = "1000 Richmond Terrace, Staten Island, NY 10301"
SNUG_PAGE = 10
_SNUG_TENANT_RE = re.compile(r"^(Staten Island Children.s Museum):\s*(.+)$", re.I)


def parse_snug_harbor(data):
    events = []
    for row in (data or {}).get("data") or []:
        name = " ".join(html.unescape(row.get("name") or "").split())
        # The composting course is a term of classes people apply for, not something to turn up to.
        if not name or row.get("status") != "Active" or re.search(r"\bcertificat", name, re.I):
            continue
        try:
            day = date.fromisoformat(row.get("date") or "")
            clock = tuple(int(x) for x in row["time_start"].split(":")[:2]) if row.get("time_start") else None
        except ValueError:
            continue
        tenant, venue = _SNUG_TENANT_RE.match(name), SNUG_VENUE
        if tenant:
            venue, name = "Staten Island Children's Museum", tenant.group(2)
        # Other costs are bands ("$25 & Under"), not prices.
        price = "Free" if (row.get("cost") or "").strip().lower() == "free" else None
        events.append(_event(name, day, clock, row.get("post_permalink"), venue, SNUG_ADDRESS, price=price, image=row.get("image_url")))
    return events


def fetch_snug_harbor(get_json, first, last):
    """get_json(from, to) -> the calendar's answer, which stops at ten rows: a full answer is asked again in halves."""
    data = get_json(first, last)
    if len((data or {}).get("data") or []) < SNUG_PAGE or first == last:
        return parse_snug_harbor(data)
    middle = first + (last - first) // 2
    return fetch_snug_harbor(get_json, first, middle) + fetch_snug_harbor(get_json, middle + timedelta(days=1), last)


# --- Card Quest Inc. (Corona / Flushing) --------------------------------------------------------
CARD_QUEST_VENUE = "Card Quest Inc."
CARD_QUEST_ADDRESS = "112-02 Roosevelt Ave, Corona, NY 11368"
_CQ_WHEN_RE = re.compile(r"^(" + "|".join(WEEKDAYS) + r")\s+(\d{1,2}(?::\d\d)?\s*[ap]\.?m)\b", re.I)
_CQ_PRICE_RE = re.compile(r"entry\s+fee\s*:\s*(\$\d+(?:\.\d{2})?)", re.I)


def parse_card_quest(page, url, today=None, cancelled=None):
    """Card Quest's Weekly Event Schedule: weekday + clock line, title, description and entry fee.

    Stops at "Monthly Event Schedule" because monthly events give no week-of-month."""
    lines = [" ".join(line.split()) for line in BeautifulSoup(page, "html.parser").get_text("\n").splitlines()]
    lines = [line for line in lines if line]
    start = next((i + 1 for i, l in enumerate(lines) if "weekly event schedule" in l.lower()), None)
    if start is None:
        return []
    section = []
    for line in lines[start:]:
        low = line.lower()
        if "monthly event schedule" in low or "special events" in low:
            break
        section.append(line)

    blocks = []
    for line in section:
        m = _CQ_WHEN_RE.match(line)
        if m:
            blocks.append((m.group(1).lower(), _clock(m.group(2)), []))
        elif blocks:
            blocks[-1][2].append(line)

    today, events = today or _today(), []
    for weekday_name, clock, body in blocks:
        if not body or clock is None:
            continue
        title = body[0]
        price_m = _CQ_PRICE_RE.search(" ".join(body[1:]))
        price = price_m.group(1) if price_m else None
        desc = " · ".join(body[1:])[:600] if len(body) > 1 else None
        for day in _weekly_days(WEEKDAYS.index(weekday_name), today, cancelled):
            events.append(_event(title, day, clock, url, CARD_QUEST_VENUE, CARD_QUEST_ADDRESS,
                                 price=price, description=desc, category="gaming"))
    return events


# --- Painting with a Twist studio calendar ------------------------------------------------------
_PWAT_TIME_RE = re.compile(r"(\d{1,2}(?::\d{2})?\s*[ap]m)", re.I)


def parse_painting_with_a_twist(page, url, venue, address=None, today=None):
    """Parse event cards (.event-article) on a Painting with a Twist studio calendar page."""
    from urllib.parse import urljoin
    today, events, seen = today or _today(), [], set()
    for card in BeautifulSoup(page, "html.parser").select("div.event-article"):
        link = card.select_one("div.event-title a[href]") or card.find("a", href=re.compile(r"/event/\d+/"))
        title = _text(link) if link else ""
        dt_el = card.select_one("time.event-datetime")
        if not (link and title and dt_el):
            continue
        raw_date = (dt_el.get("datetime") or "")[:10]
        try:
            day = date.fromisoformat(raw_date)
        except ValueError:
            continue
        if day < today:
            continue
        event_url = urljoin(url, link["href"])
        if event_url in seen:
            continue
        seen.add(event_url)
        # The datetime attribute uses 12-hour clock without AM/PM, so read the hour from the visible text.
        tm = _PWAT_TIME_RE.search(_text(dt_el))
        clock = _clock(tm.group(1)) if tm else None
        price = _text(card.select_one("strong.event-price")) or None
        events.append(_event(title, day, clock, event_url, venue, address, price=price, category="art"))
    return events


