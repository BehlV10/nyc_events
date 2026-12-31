"""Weekly Bay Area dance nights and pub quizzes, each read from the organizer's own page.

These replaced two hand-typed tables that repeated 24 nights every week, with no holidays and no check that
the night still ran. Of the 24, checked on 2026-12-21, one was right. So nothing here is
typed as "every Wednesday" unless the page still says so when it is read, and a reader lists only
the dates its page announces. A date the organizer marks closed is left out.
"""

import base64
import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from dateutil.easter import easter
from dateutil.rrule import rrulestr

from scrapers import HORIZON_DAYS, UA_CHROME, _SESSION, _ical_events, _ical_parse_dt, _ical_text, guess_category, scrape_signature_theatre
from sf_direct_venue_pages import _month_day, _MONTH_DAY_RE, scrape_verified_venue_page

PACIFIC = ZoneInfo("America/Los_Angeles")
_CLOSED_RE = re.compile(r"\bclosed\b|\bcancell?ed\b|\bno (?:dance|class|trivia|quiz)\b", re.I)
_LONG_DATE_RE = re.compile(_MONTH_DAY_RE.pattern + r",?\s+(20\d\d)", re.I)


def _get(url, ua):
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    resp.raise_for_status()
    return resp.text


def _today():
    return datetime.now(PACIFIC).date()


def _clock(text):
    """'8:30 pm' -> (20, 30)."""
    m = re.match(r"\s*(\d{1,2})(?::(\d\d))?\s*([ap])", text, re.I)
    return int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2) or 0)


def _long_date(m):
    """The date in a _LONG_DATE_RE match, or None for one that does not exist."""
    month, day = _month_day(m)
    try:
        return date(int(m.group(3)), month, day)
    except ValueError:
        return None


def _event(name, day, clock, url, venue, address, lat=None, lng=None, price=None, category="dance"):
    """clock: (hour, minute), or None when the page gives no time."""
    h, mi = clock or (20, 0)
    e = {
        "name": html.unescape(name).strip()[:120],
        "date": datetime(day.year, day.month, day.day, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc).isoformat(),
        "url": url, "venue": venue, "address": address, "lat": lat, "lng": lng,
        "price": price, "category": category,
    }
    if clock is None:
        e["_time_unknown"] = True
    return e


# --- Lindy in the Park ------------------------------------------------------------------------

LINDY_NEWS_URL = "https://lindyinthepark.com/general-info/"


def parse_lindy_cancellations(html_text):
    """Sundays called off in the news page's headlines ("Sunday, November 29,2026: Lindy in the Park is
    CANCELED due to rain"). They are posted the same morning."""
    off = set()
    for h in BeautifulSoup(html_text, "html.parser").find_all(["h1", "h2", "h3"]):
        t = h.get_text(" ", strip=True)
        m = _LONG_DATE_RE.search(re.sub(r",(?=\d)", ", ", t))
        if m and _CLOSED_RE.search(t):
            off.add(_long_date(m))
    return off - {None}


def scrape_lindy_in_the_park(url, ua):
    events = scrape_verified_venue_page(
        url, ua, event_name="Lindy in the Park (Free Swing Dancing)", venue="Golden Gate Park (JFK Dr near de Young)",
        address="John F Kennedy Dr between 8th & 10th Ave, San Francisco, CA 94118", lat=37.7715, lng=-122.4687,
        weekdays=[6], hour=11, minute=0, match_pattern=r"free social swing dancing every Sunday.{0,60}?from 11:00 AM",
        price="Free", category="dance")
    off = parse_lindy_cancellations(_get(LINDY_NEWS_URL, ua)) if events else set()
    return [e for e in events if datetime.fromisoformat(e["date"]).astimezone(PACIFIC).date() not in off]


# --- Woodchopper's Ball (Tuesdays, Verdi Club) ------------------------------------------------

def parse_woodchoppers(html_text, url, today=None):
    """Band schedule headlines: "January 5, 2026 – Clint Baker's Golden Gate Swing Band". The page keeps
    last year's number into January, so the year is the one that puts the date on a Tuesday ahead."""
    today = today or _today()
    soup = BeautifulSoup(html_text, "html.parser")
    pm = re.search(r"\$(\d+) admission", soup.get_text(" ", strip=True))
    events, seen = [], set()
    for h in soup.find_all(["h1", "h2", "h3"]):
        t = re.sub(r"\s+", " ", h.get_text(" ", strip=True))
        m = _LONG_DATE_RE.search(t)
        if not m or _CLOSED_RE.search(t):
            continue
        month, day_no = _month_day(m)
        day = next((d for y in (today.year, today.year + 1) for d in [_safe_date(y, month, day_no)]
                    if d and d >= today and d.weekday() == 1), None)
        band = re.split(r"\s*:?\s*\d{1,2}:\d\d\s*[-–]|\s[-–]\s", t[m.end():].strip(" –-:"))[0].strip(" –-:")
        if not day or not band or day in seen or (day - today).days > HORIZON_DAYS:
            continue
        seen.add(day)
        events.append(_event(f"Woodchopper's Ball: {band}", day, (21, 0), url, "Verdi Club",
                             "2424 Mariposa St, San Francisco, CA 94110", 37.7634, -122.4063,
                             f"${pm.group(1)}" if pm else None))
    return events


def _safe_date(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def scrape_woodchoppers(url, ua):
    return parse_woodchoppers(_get(url, ua), url)


# --- Cat's Corner (Wednesdays, North Beach) ---------------------------------------------------

def parse_cats_corner(html_text, url):
    """The home page's calendar of bands. Only Wednesdays: other days are visits to other halls, with no
    time or address given."""
    soup = BeautifulSoup(html_text, "html.parser")
    text = soup.get_text(" ", strip=True)
    if "435 Broadway" not in text:
        return []   # it has moved house six times; don't send people to the old one
    pm = re.search(r"\$(\d+) general admission", text)
    tm = re.search(r"\b(\d{1,2})\s*-\s*\d{1,2}(?::\d\d)?\s*([AP])M\s*-?\s*Live Music Dance Party", text, re.I)
    clock = _clock(f"{tm.group(1)} {tm.group(2)}m") if tm else None
    events = []
    for dt in soup.select("dt.simcal-day-label"):
        m = _LONG_DATE_RE.search(dt.get_text(" ", strip=True))
        day = m and _long_date(m)
        dd = dt.find_next_sibling("dd")
        if not day or day.weekday() != 2 or not dd:
            continue
        for title in dd.select(".simcal-event-title"):
            band = title.get_text(" ", strip=True)
            if band and not _CLOSED_RE.search(band):
                events.append(_event(f"Cat's Corner Swing Dance: {band}", day, clock, url, "Cat's Corner (Mabuhay Gardens)",
                                     "435 Broadway, San Francisco, CA 94133", 37.7981, -122.4044,
                                     f"${pm.group(1)}" if pm else None))
    return events


def scrape_cats_corner(url, ua):
    return parse_cats_corner(_get(url, ua), url)


# --- Mission City Swing (Wednesdays, Russian Center) ------------------------------------------

_MCS_HALLS = {"russian center": (37.7852, -122.4409), "polish club": (37.7557, -122.4152)}


def parse_mission_city_swing(html_text, url):
    """The schedule tables: a date, then the evening's plan. Weeks with no dance have a "Venue closed" row or
    no row at all. $10 (dance) and $15 (Sunday practice) are the site's posted prices."""
    events = []
    for tr in BeautifulSoup(html_text, "html.parser").find_all("tr"):
        t = re.sub(r"\s+", " ", tr.get_text(" ", strip=True))
        m = _LONG_DATE_RE.match(t)   # at the start: "(To be confirmed) March 21, 2027" is left out
        day = m and _long_date(m)
        place = re.search(r"Location: ([^,]+), (\d.*?CA \d{5})", t)
        dance = re.search(r"\bDance from (\d{1,2}(?::\d\d)?\s*[ap]m)", t, re.I)
        practice = re.search(r"Open dancing from (\d{1,2})\s*-\s*\d{1,2}\s*([ap])m", t, re.I)
        if not day or not place or not (dance or practice):
            continue
        lat, lng = next((c for k, c in _MCS_HALLS.items() if k in place.group(1).lower()), (None, None))
        if dance:
            name, clock, price = "Mission City Swing: West Coast Swing Dance Party", _clock(dance.group(1)), "$10"
        else:
            name, clock, price = ("Mission City Swing: Sunday Practice (West Coast Swing)",
                                  _clock(f"{practice.group(1)} {practice.group(2)}m"), "$15")
        events.append(_event(name, day, clock, url, place.group(1).strip(), place.group(2), lat, lng, price))
    return events


def scrape_mission_city_swing(url, ua):
    return parse_mission_city_swing(_get(url, ua), url)


# --- Mission Fusion (first and third Saturdays) -----------------------------------------------

def parse_mission_fusion_list(text):
    """{month: ({days at the home hall}, {days elsewhere})} from the home page's list of dates
    ("January 3, 17 February 7, 21 ... June 20 @ The Grove")."""
    out = {}
    for m in re.finditer(_MONTH_DAY_RE.pattern + r"((?:,\s*\d{1,2})*)(\s*@)?", text, re.I):
        days = {int(m.group(2))} | {int(d) for d in re.findall(r"\d+", m.group(3))}
        home, away = out.setdefault(_month_day(m)[0], (set(), set()))
        (away if m.group(4) else home).update(days)
    return out


def mission_fusion_dates(listed, today, days=HORIZON_DAYS):
    """Saturdays with a dance. The posted rule is the first and third Saturday, except the week before
    Easter and the campout (third weekend of May). The site's list of dates has no year; where a month's
    dates are all Saturdays this year, the list wins."""
    out = []
    for n in range(days):
        d = today + timedelta(days=n)
        if d.weekday() != 5:
            continue
        home, away = listed.get(d.month, (set(), set()))
        every = home | away
        if every and all((_safe_date(d.year, d.month, x) or d + timedelta(days=1)).weekday() == 5 for x in every):
            if d.day in home:
                out.append(d)
            continue
        nth = (d.day - 1) // 7 + 1
        if nth in (1, 3) and d != easter(d.year) - timedelta(days=1) and (d.month, nth) != (5, 3):
            out.append(d)
    return out


def scrape_mission_fusion(url, ua):
    text = re.sub(r"\s+", " ", BeautifulSoup(_get(url, ua), "html.parser").get_text(" ", strip=True))
    if not re.search(r"First (?:and|&) Third Saturdays", text, re.I) or "500 De Haro" not in text:
        return []
    tm = re.search(r"All levels lesson (\d{1,2}:\d\d)", text, re.I)
    # Only the list itself: other pages of the site and event notes name dates too.
    block = re.search(r"Group Classes(.{0,60}?January \d.*?)First (?:and|&) Third Saturdays", text, re.I)
    listed = parse_mission_fusion_list(block.group(1)) if block else {}
    return [_event("Mission Fusion: Lesson & Social Dance", d, _clock(f"{tm.group(1)} pm") if tm else None, url,
                   "St. Gregory of Nyssa Church", "500 De Haro St, San Francisco, CA 94107", 37.7635, -122.4015, "$10–$25")
            for d in mission_fusion_dates(listed, _today())]


# --- Cigar Bar & Grill ------------------------------------------------------------------------

def parse_cigar_bar_calendar(html_text, base):
    """[(title, date, url)] from the entertainment page. Titles end in their own date."""
    out, seen = [], set()
    for a in BeautifulSoup(html_text, "html.parser").find_all("a", href=re.compile(r"/monthly-calendar/cigar-bar-grill/")):
        t = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        m = _LONG_DATE_RE.search(t)
        day = m and _long_date(m)
        name = re.sub(r"[\s–-]*(?:\w+day,?\s*)?$", "", t[:m.start()]) if m else ""
        # A plain dinner service is on the calendar too.
        if not day or not name or (name, day) in seen or re.match(r"cigar bar\b", name, re.I) or _CLOSED_RE.search(name):
            continue
        seen.add((name, day))
        out.append((name, day, urljoin(base, a["href"])))
    return out


def parse_cigar_bar_event(html_text):
    """(clock, price) from an event's own page."""
    text = re.sub(r"\s+", " ", BeautifulSoup(html_text, "html.parser").get_text(" ", strip=True))
    tm = re.search(r"Event Date \d\d-\d\d-\d{4} (\d{1,2}:\d\d [ap]m)", text, re.I)
    pm = re.search(r"Individual Price \$(\d+(?:\.\d\d)?)", text)
    return _clock(tm.group(1)) if tm else None, f"${pm.group(1).removesuffix('.00')}" if pm else None


def scrape_cigar_bar(url, ua):
    today = _today()
    rows = [r for r in parse_cigar_bar_calendar(_get(url, ua), url) if 0 <= (r[1] - today).days <= HORIZON_DAYS]

    def detail(row):
        try:
            return parse_cigar_bar_event(_get(row[2], ua))
        except Exception:
            return None, None

    with ThreadPoolExecutor(max_workers=3) as ex:
        details = list(ex.map(detail, rows))
    return [_event(name, day, clock, link, "Cigar Bar & Grill", "850 Montgomery St, San Francisco, CA 94133",
                   37.7971, -122.4036, price, guess_category(name, "dance"))
            for (name, day, link), (clock, price) in zip(rows, details)]


# --- Alberto's Nightclub (Mountain View) ------------------------------------------------------

# weekday -> (name, pattern on the home page that ends in the first class or dance time)
_ALBERTOS_NIGHTS = {
    1: ("Salsa Tuesdays", r"Tuesdays & Thursdays Doors Open \S+ (\d+:\d+ ?pm) Beginner"),
    2: ("Bachata Wednesdays", r"Bachata Wednesdays .{0,60}?Doors Open \S+ (\d+:\d+ ?pm) Lesson"),
    3: ("Salsa & Bachata Thursdays", r"Salsa Thursdays .{0,60}?Doors Open \S+ (\d+:\d+ ?pm) Salsa Lesson"),
    4: ("Salsa Fridays", r"Salsa Fridays Lessons .{0,30}?Doors Open \S+ (\d+:\d+ ?pm) Salsa Lesson"),
    5: ("Salsa Saturdays", r"Salsa Saturdays Lessons .{0,30}?Doors Open \S+ (\d+:\d+ ?pm) Salsa Lesson"),
    6: ("Tango Sundays", r"Argentine Tango Sundays .{0,40}?From (\d+:\d+ ?pm)"),
}


def _calendar_ids(html_text):
    """The Google calendars a page embeds, without Google's own holiday calendar."""
    out = []
    for f in BeautifulSoup(html_text, "html.parser").find_all("iframe", src=re.compile(r"calendar\.google\.com/calendar/embed")):
        for src in parse_qs(urlparse(html.unescape(f["src"])).query).get("src", []):
            if "@" not in src:
                try:
                    src = base64.b64decode(src + "=" * (-len(src) % 4)).decode()
                except ValueError:
                    continue
            if "@" in src and "#holiday" not in src:
                out.append(src)
    return out


def ics_dates(ics_text, first, last):
    """[(date, title)] of a calendar's all-day and timed entries from first to last, repeats included."""
    out, moved = [], {}
    vevents = [ev for ev in _ical_events(ics_text) if "DTSTART" in ev]
    for ev in vevents:
        if "RECURRENCE-ID" in ev:
            moved.setdefault(_ical_text(ev, "UID"), set()).add(
                _ical_parse_dt(*ev["RECURRENCE-ID"][0], default_tz=PACIFIC).astimezone(PACIFIC).date())
    for ev in vevents:
        title = _ical_text(ev, "SUMMARY")
        if not title or _ical_text(ev, "STATUS").upper() == "CANCELLED":
            continue
        start = _ical_parse_dt(*ev["DTSTART"][0], default_tz=PACIFIC).astimezone(PACIFIC)
        days = {start.date()}
        if "RRULE" in ev and "RECURRENCE-ID" not in ev:
            naive = start.replace(tzinfo=None)
            rule = re.sub(r"(UNTIL=\d{8})(T\d{6}Z?)?", r"\1T235959", ev["RRULE"][0][1])
            days = {d.date() for d in rrulestr(rule, dtstart=naive).between(
                datetime.combine(first, datetime.min.time()), datetime.combine(last, datetime.max.time()), inc=True)}
            for head, val in ev.get("EXDATE", []):
                days -= {_ical_parse_dt(head, v, default_tz=PACIFIC).astimezone(PACIFIC).date() for v in val.split(",")}
            days -= moved.get(_ical_text(ev, "UID"), set())
        out += [(d, title) for d in days if first <= d <= last]
    return out


def build_albertos(home_html, entries, url):
    """One card a night the club's calendars have something on. A "Closed" entry wins over a repeating one."""
    text = re.sub(r"\s+", " ", BeautifulSoup(home_html, "html.parser").get_text(" ", strip=True))
    closed = {d for d, t in entries if _CLOSED_RE.search(t)}
    events = []
    for day in sorted({d for d, _ in entries} - closed):
        name, time_re = _ALBERTOS_NIGHTS.get(day.weekday(), (None, None))
        if not name:
            continue
        tm = re.search(time_re, text, re.I)
        events.append(_event(f"{name} at Alberto's", day, _clock(tm.group(1)) if tm else None, url, "Alberto's Nightclub",
                             "736 W Dana St, Mountain View, CA 94041", 37.3924, -122.0789))
    return events


def scrape_albertos(url, ua):
    home = _get(url, ua)
    first, entries = _today(), []
    for cal in _calendar_ids(home):
        # A calendar that fails raises: without the one that holds "Closed", a closed night would be listed.
        ics = _get(f"https://calendar.google.com/calendar/ical/{cal.replace('@', '%40')}/public/basic.ics", ua)
        entries += ics_dates(ics, first, first + timedelta(days=HORIZON_DAYS))
    return build_albertos(home, entries, url)


# --- Brainstormer pub quizzes -----------------------------------------------------------------

_BAY_ZIP_RE = re.compile(r"\bCA (?:94\d|95[014])\d\d\b")


def parse_brainstormer(html_text, base):
    """Each venue's next quiz. The site moves a venue's date past the holidays itself, so only that date is
    listed, not a guess at the weeks after it. "To be confirmed" venues are left out."""
    events = []
    for a in BeautifulSoup(html_text, "html.parser").find_all("a", string=re.compile(r"Quiz Info")):
        box = a
        while box.parent and len(box.parent.find_all("a", string=re.compile(r"Quiz Info"))) == 1:
            box = box.parent
        t = re.sub(r"\s+", " ", box.get_text(" ", strip=True))
        m = _LONG_DATE_RE.search(t)
        day = m and _long_date(m)
        tm = m and re.match(r"\s*(\d{1,2}:\d\d [AP]M)", t[m.end():])
        z = _BAY_ZIP_RE.search(t)
        parts = list(box.stripped_strings)
        if not day or not tm or not z or not parts:
            continue
        venue = parts[0].replace(" - ", " ")   # "Hapa's - San Jose": the site merges same-night titles that share the part before a dash
        street = [re.sub(r"\s+", " ", p).strip(" ,") for p in parts[1:]]
        last = next((i for i, p in enumerate(street) if _BAY_ZIP_RE.search(p)), None)
        address = ", ".join(street[:last + 1]) if last is not None else t[len(parts[0]):z.end()].strip()
        if re.search(r"public market", venue, re.I):
            continue   # read from the market's own page (sf_direct_venue_pages)
        events.append(_event(f"Brainstormer Trivia at {venue}", day, _clock(tm.group(1)), urljoin(base, a["href"]),
                             venue, address, category="games"))
    return events


def scrape_brainstormer(url, ua):
    return parse_brainstormer(_get(url, ua), url)


# These answer GitHub's servers with a 403 but open normally on a home connection, so CI reads a copy
# taken on the Mac by scripts/snapshot_sf_home.py (every 3 days, run by scripts/home_job.py). name -> (page, reader).
HOME_READ_SOURCES = {
    "Mission City Swing": ("https://missioncityswing.com/classes/upcoming-class-and-event-schedule/", scrape_mission_city_swing),
    "Cigar Bar & Grill": ("https://www.cigarbarandgrill.com/index.php/entertainment", scrape_cigar_bar),
    "Signature Theatre": ("https://signaturetheatre.org/calendar/", scrape_signature_theatre),  # New York
}
# NYC sources in scrapers.VENUES that answer GitHub Actions (datacenter IPs) with 403/405/406
# but can be fetched from a home connection. scripts/snapshot_sf_home.py snapshots these alongside
# HOME_READ_SOURCES into sf_home_snapshot.json, and scrapers._scrape_one uses the fresh home copy
# before falling back to a live fetch.
NYC_HOME_SNAPSHOT_NAMES = (
    "The Pocket Jazz Club (own calendar)",
    "Anime NYC",
    "NYC Parks Hikes, Rangers & Outdoor Programs",
    "Juilliard Performance Calendar",
    "Brooklyn Public Library (own calendar)",
    "Printed Matter",
    "Songkick NYC Concerts",
    "Noguchi Museum (own calendar)",
    "Yu & Me Books (own events page)",
)
SF_HOME_SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sf_home_snapshot.json")
SF_HOME_SNAPSHOT_MAX_AGE_DAYS = 7


def scrape_home_snapshot(url, ua, source=None, path=None):
    """One source's events from the committed copy. A copy older than a week is an error, so the source
    health summary shows that the Mac job has stopped or that the site no longer opens there either."""
    with open(path or SF_HOME_SNAPSHOT_FILE, encoding="utf-8") as fh:
        snap = json.load(fh).get(source)
    if not snap:
        raise RuntimeError(f"no home copy of {source} (scripts/snapshot_sf_home.py)")
    age = datetime.now(timezone.utc) - datetime.fromisoformat(snap["fetched_at"])
    if age > timedelta(days=SF_HOME_SNAPSHOT_MAX_AGE_DAYS):
        raise RuntimeError(f"home copy of {source} is {age.days} days old (scripts/snapshot_sf_home.py hasn't read it)")
    return [dict(e) for e in snap["events"]]


SF_WEEKLY_NIGHT_SOURCES = [
    {"name": "Lindy in the Park", "url": "https://lindyinthepark.com/about/", "ua": UA_CHROME, "scraper": scrape_lindy_in_the_park},
    {"name": "Woodchopper's Ball", "url": "https://www.woodchoppersball.com/band-schedule/", "ua": UA_CHROME, "scraper": scrape_woodchoppers},
    {"name": "Cat's Corner", "url": "https://www.catscornersf.com/", "ua": UA_CHROME, "scraper": scrape_cats_corner},
    {"name": "Mission City Swing", "url": HOME_READ_SOURCES["Mission City Swing"][0], "ua": UA_CHROME,
     "scraper": scrape_home_snapshot, "kwargs": {"source": "Mission City Swing"}},
    {"name": "Mission Fusion", "url": "https://www.missionfusion.com/", "ua": UA_CHROME, "scraper": scrape_mission_fusion},
    {"name": "Cigar Bar & Grill", "url": HOME_READ_SOURCES["Cigar Bar & Grill"][0], "ua": UA_CHROME,
     "scraper": scrape_home_snapshot, "kwargs": {"source": "Cigar Bar & Grill"}},
    {"name": "Alberto's Nightclub", "url": "https://www.albertos.com/", "ua": UA_CHROME, "scraper": scrape_albertos},
    {"name": "Brainstormer Trivia", "url": "https://www.brainstormer.com/Venues/Upcoming_Quizzes?State=CA", "ua": UA_CHROME, "scraper": scrape_brainstormer},
]
