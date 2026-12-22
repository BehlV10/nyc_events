"""Live-verified direct venue-page scrapers for recurring San Francisco Bay Area events.

Each entry in SF_DIRECT_VENUE_PAGE_SOURCES points directly at the venue's or organizer's own
official webpage (never an aggregator like orangewalrus.com, funcheap.com, or dothebay.com).
At scrape time, `scrape_verified_venue_page` fetches the live URL and verifies:
  1. HTTP status is 200.
  2. The visible page text still matches `match_pattern` (case-insensitive regex).
  3. The venue is not permanently closed, and no cancellation/ended notice sits next to the
     event's own text. A notice that names a date drops only that date.

If a check fails, it returns `[]` so stale or removed events automatically disappear.
"""

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from scrapers import UA_CHROME, _SESSION

PACIFIC = ZoneInfo("America/Los_Angeles")
OCCURRENCE_HORIZON_DAYS = 28

# Venue-level closure: anywhere on the page, it ends every occurrence.
_VENUE_CLOSED_RE = re.compile(
    r"\b(?:has\s+)?permanently\s+closed\b|\bthis\s+venue\s+is\s+closed\b",
    re.I,
)

# Series-level cancellation or end. Only counts when it sits near the event's own text
# (CANCEL_CONTEXT_CHARS of `match_pattern`), so a full calendar page that cancels some
# other show doesn't drop this series. With a date in that window, only that date is skipped.
_SERIES_CANCELLED_RE = re.compile(
    r"\b(?:"
    r"(?:event\s+|is\s+|was\s+|has\s+been\s+)cancell?ed|"
    r"no\s+longer\s+(?:held|hosted|happening|running|taking\s+place)|"
    r"on\s+indefinite\s+hiatus|"
    r"event\s+discontinued|"
    r"(?:this\s+)?event\s+(?:has\s+)?ended|"
    r"sales\s+(?:have\s+)?ended"
    r")\b",
    re.I,
)
CANCEL_CONTEXT_CHARS = 160

_MONTHS = {
    m: i for i, names in enumerate((
        (), ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
        ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
        ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"), ("dec", "december"),
    )) for m in names
}
_MONTH_DAY_RE = re.compile(
    r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b",
    re.I,
)
_NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")


def _month_day(m):
    """(month, day) of a _MONTH_DAY_RE match."""
    return _MONTHS[m.group(1).lower()], int(m.group(2))


def _dates_in(snippet, today):
    """Calendar dates (within the occurrence horizon) mentioned in `snippet`."""
    found = set()
    pairs = [(*_month_day(m), None) for m in _MONTH_DAY_RE.finditer(snippet)]
    pairs += [(int(m.group(1)), int(m.group(2)), m.group(3)) for m in _NUMERIC_DATE_RE.finditer(snippet)]
    for month, day, year in pairs:
        if year:
            years = [int(year) + (2000 if len(year) == 2 else 0)]
        else:
            years = [today.year, today.year + 1]
        for y in years:
            try:
                d = datetime(y, month, day).date()
            except ValueError:
                continue
            if 0 <= (d - today).days < OCCURRENCE_HORIZON_DAYS:
                found.add(d)
    return found


def _cancellations(text, match_pattern, today):
    """(series_cancelled, skip_dates) from cancellation notices near the event's own text."""
    hits = [m.start() for m in re.finditer(match_pattern, text, re.I)]
    skip = set()
    for c in _SERIES_CANCELLED_RE.finditer(text):
        if not any(abs(h - c.start()) <= CANCEL_CONTEXT_CHARS for h in hits):
            continue  # about some other event on the page
        window = text[max(0, c.start() - CANCEL_CONTEXT_CHARS):c.end() + CANCEL_CONTEXT_CHARS]
        dates = _dates_in(window, today)
        if not dates:
            return True, set()
        skip |= dates
    return False, skip


def _extract_visible_text(html_body):
    """Extract normalized visible text from HTML, excluding scripts and styles."""
    if not html_body:
        return ""
    soup = BeautifulSoup(html_body, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(" ", strip=True)


def scrape_verified_venue_page(
    url,
    ua,
    event_name,
    venue,
    address,
    lat,
    lng,
    weekdays,
    hour,
    minute,
    match_pattern,
    price=None,
    category="community",
    hours_by_weekday=None,
):
    """Fetch `url` live, verify `match_pattern` and active status, and emit 28-day occurrences."""
    if not url or not match_pattern or not weekdays:
        return []
    default_hour, default_minute = hour, minute

    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
    if resp.status_code != 200:
        return []

    text = _extract_visible_text(resp.text)
    if not text:
        return []
    if _VENUE_CLOSED_RE.search(text):
        return []
    if not re.search(match_pattern, text, re.I):
        return []

    day_set = {int(w) % 7 for w in weekdays}
    now_utc = datetime.now(timezone.utc)
    today_pt = datetime.now(PACIFIC).date()
    series_cancelled, skip_dates = _cancellations(text, match_pattern, today_pt)
    if series_cancelled:
        return []
    # Per-weekday start times, e.g. {5: (8, 0)} when Saturday starts earlier than the other days.
    hour_overrides = {int(k) % 7: v for k, v in (hours_by_weekday or {}).items()}

    events = []
    for offset in range(OCCURRENCE_HORIZON_DAYS):
        cand_date = today_pt + timedelta(days=offset)
        if cand_date.weekday() not in day_set or cand_date in skip_dates:
            continue
        hour, minute = hour_overrides.get(cand_date.weekday(), (default_hour, default_minute))
        dt_utc = datetime(
            cand_date.year,
            cand_date.month,
            cand_date.day,
            int(hour),
            int(minute),
            tzinfo=PACIFIC,
        ).astimezone(timezone.utc)
        if dt_utc < now_utc - timedelta(hours=4):
            continue
        events.append({
            "name": event_name[:120],
            "date": dt_utc.isoformat(),
            "url": url,
            "venue": venue,
            "address": address,
            "lat": lat,
            "lng": lng,
            "price": price,
            "category": category or "community",
        })
    return events


def _venue_source(
    source_name,
    url,
    event_name,
    venue,
    address,
    lat,
    lng,
    weekdays,
    hour,
    minute,
    match_pattern,
    price=None,
    category="community",
    hours_by_weekday=None,
):
    return {
        "name": source_name,
        "url": url,
        "ua": UA_CHROME,
        "scraper": scrape_verified_venue_page,
        "kwargs": {
            "event_name": event_name,
            "venue": venue,
            "address": address,
            "lat": lat,
            "lng": lng,
            "weekdays": list(weekdays),
            "hour": hour,
            "minute": minute,
            "match_pattern": match_pattern,
            "price": price,
            "category": category,
            "hours_by_weekday": dict(hours_by_weekday or {}),
        },
    }


SF_DIRECT_VENUE_PAGE_SOURCES = [
    _venue_source(
        source_name="New Parkway Beer & Bingo",
        url="https://thenewparkway.com/movie/on-the-mezz-beer-bingo/",
        event_name="Bingo & Beer",
        venue="The New Parkway Theater",
        address="474 24th St, Oakland, CA 94612, USA",
        lat=37.813967,
        lng=-122.267471,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Beer & Bingo Every Tuesday",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Connecticut Yankee Bar Bingo",
        url="https://pourguys.com/yankee",
        event_name="Bingo - Connecticut Yankee",
        venue="Connecticut Yankee",
        address="100 Connecticut St, San Francisco, CA 94107, USA",
        lat=37.764953,
        lng=-122.39807,
        weekdays=[1],
        hour=18,
        minute=0,
        match_pattern=r"Tue\s+Bar Bingo!?\s*6\s*pm",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Harry's Bar SF Bar Bingo",
        url="https://www.harrysbarsf.com/events",
        event_name="Bingo - Harry's Bar",
        venue="Harry's Bar SF",
        address="2020 Fillmore St, San Francisco, CA 94115, USA",
        lat=37.7883758,
        lng=-122.4335403,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"BAR BINGO!?\s*-\s*TUESDAY",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Tupelo DJ Purple Karaoke",
        url="https://djpurple.com/shows/",
        event_name="DJ Purple Karaoke",
        venue="Tupelo",
        address="1337 Grant Ave, San Francisco, CA 94133, USA",
        lat=37.7992817,
        lng=-122.4074927,
        weekdays=[1],
        hour=21,
        minute=0,
        match_pattern=r"Tupelo Tuesdays.{0,30}?9\s*pm",
        price="Free",
        category="karaoke",
    ),
    _venue_source(
        source_name="Ferry Plaza Farmers Market",
        url="https://foodwise.org/markets/ferry-plaza-farmers-market/",
        event_name="Ferry Plaza Farmers Market",
        venue="Ferry Building",
        address="1 Ferry Building, San Francisco, CA 94105, USA",
        lat=37.7954425,
        lng=-122.3936136,
        weekdays=[1, 3, 5],
        hour=10,
        minute=0,
        hours_by_weekday={5: (8, 0)},  # Saturday 8 am; Tuesday & Thursday 10 am
        match_pattern=r"Saturday\s*\(8\s*am.{0,40}?Tuesday\s*&\s*Thursday\s*\(10\s*am",
        price="Free",
        category="markets",
    ),
    _venue_source(
        source_name="The Bitter End General Trivia",
        url="https://www.thebitterendsf.com/",
        event_name="General Trivia - The Bitter End",
        venue="The Bitter End",
        address="441 Clement St, San Francisco, CA 94118, USA",
        lat=37.7828495,
        lng=-122.4640645,
        weekdays=[1],
        hour=20,
        minute=0,
        match_pattern=r"Tuesdays\s+General Trivia",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Three Sisters Jeopardy! Bar League",
        url="https://www.sanpedrosquaremarket.com/calendar",
        event_name="Jeopardy! Bar League",
        venue="Three Sisters Whiskey Bar",
        address="170 Sharks Wy, San Jose, CA 95110, USA",
        lat=37.336673,
        lng=-121.8945757,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Jeopardy Bar League\s+Tuesday,",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Rumpus Room Karaoke Night",
        url="https://www.therumpusroomsf.com/calendar/events/",
        event_name="Karaoke Night",
        venue="The Rumpus Room",
        address="10 6th St, San Francisco, CA 94103, USA",
        lat=37.7818221,
        lng=-122.4100075,
        weekdays=[1],
        hour=21,
        minute=0,
        match_pattern=r"KARAOKE NIGHT.{0,200}?Every Tuesday",
        price="Free",
        category="karaoke",
    ),
    _venue_source(
        source_name="The BreakRoom Live Comedy Open Mic",
        url="https://www.breakroomberkeley.com/",
        event_name="Live Comedy Open Mic",
        venue="The BreakRoom",
        address="2021 Shattuck Ave. Ste A, Berkeley, CA 94704, USA",
        lat=37.8716587,
        lng=-122.26816,
        weekdays=[1],
        hour=20,
        minute=0,
        match_pattern=r"Tuesday\s+Live Comedy Open Mic\s+8\s*pm",
        price="Free",
        category="comedy",
    ),
    _venue_source(
        source_name="The Hub RWC Open Mic & Band Jam",
        url="https://www.thehubrwc.com/openmic",
        event_name="Open Mic & Band Jam Night",
        venue="The Hub RWC",
        address="2650 Broadway, Redwood City, CA 94063, USA",
        lat=37.4863545,
        lng=-122.2344049,
        weekdays=[1],
        hour=18,
        minute=30,
        match_pattern=r"MUSIC OPEN MIC\s+Every Tuesday",
        price="Free",
        category="music",
    ),
    _venue_source(
        source_name="East Brother Beer Rec Room Trivia",
        url="https://www.eastbrotherbeer.com/rec-room-events",
        event_name="SF Trivia - East Brother Beer",
        venue="East Brother Beer Co. | Rec Room",
        address="135 4th St, San Francisco, CA 94103, USA",
        lat=37.7843502,
        lng=-122.4029943,
        weekdays=[1],
        hour=18,
        minute=0,
        match_pattern=r"TRIVIA TUESDAY at Rec Room.{0,10}?Every Tuesday",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Teeth Bar SF",
        url="https://www.teethbarsf.com/",
        event_name="Tacos + Trivia at Teeth",
        venue="Teeth Bar SF",
        address="2323 Mission St, San Francisco, CA 94110",
        lat=37.7598456,
        lng=-122.4189341,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"TRIVIA\s+TUESDAY.{0,40}?TRIVIA\s*@\s*7:30",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Barebottle Brewing (Head Games Trivia)",
        url="https://headgamestrivia.com/find-a-game%3A-california",
        event_name="Trivia at Barebottle Brewing",
        venue="Barebottle Brewing Company",
        address="1525 Cortland Ave, San Francisco, CA 94110",
        lat=37.7398597,
        lng=-122.4091179,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Bernal Heights, San Francisco Taproom, Tuesdays\s*@\s*7\s*pm",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Drake's Dealership",
        url="https://drinkdrakes.com/series/trivia-night-at-drakes-dealership/",
        event_name="Trivia Night at Drake's Dealership",
        venue="Drake's Dealership",
        address="2325 Broadway, Oakland, CA 94612",
        lat=37.8127449,
        lng=-122.2667536,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Tue\s+\d{1,2}\s+7:00\s*pm\s*-\s*9:00\s*pm\s+Trivia Night at Drake",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Fly Bar",
        url="https://www.flybardivis.com/",
        event_name="Trivia at Fly Bar",
        venue="Fly",
        address="762 Divisadero St, San Francisco, CA 94117",
        lat=37.7767941,
        lng=-122.4380429,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Tuesday-?\s*Trivia",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Green Heron",
        url="https://www.greenheronsf.com/",
        event_name="Trivia Tuesdays at The Green Heron",
        venue="The Green Heron",
        address="1601 Haight St, San Francisco, CA 94117",
        lat=37.7696786,
        lng=-122.4487334,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Trivia Tuesdays.{0,30}?7:30",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Hi Tops San Francisco",
        url="https://hitopsbar.com/san-francisco/",
        event_name="Trivia Night at Hi Tops",
        venue="Hi Tops San Francisco",
        address="2247 Market St, San Francisco, CA 94114",
        lat=37.7649009,
        lng=-122.4317092,
        weekdays=[1],
        hour=20,
        minute=0,
        match_pattern=r"TUESDAYS\s+TRIVIA NIGHT\s*//\s*8\s*PM",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Laughing Monk Brewing (Sporcle Events)",
        url="https://www.sporcle.com/events/venue/47340/laughing-monk-brewing",
        event_name="Trivia at Laughing Monk Brewing",
        venue="Laughing Monk Brewing",
        address="1439 Egbert Ave Unit a/b, San Francisco, CA 94124",
        lat=37.7229805,
        lng=-122.3934245,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Laughing Monk Brewing\s+Tuesdays,\s*7:30",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Mayes Oyster House (SFTrivia)",
        url="https://www.eventbrite.com/e/trivia-tuesdays-at-mayes-oyster-house-tickets-1963269270237",
        event_name="Trivia Tuesdays at Mayes Oyster House",
        venue="Mayes Oyster House",
        address="1233 Polk St, San Francisco, CA 94109",
        lat=37.7883035,
        lng=-122.4204437,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Trivia Tuesdays At Mayes Oyster House",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Out of the Barrel",
        url="https://www.outofthebarrelbeer.com/",
        event_name="Trivia Tuesday at Out of the Barrel",
        venue="Out of the Barrel",
        address="555 El Camino Real Suite 150, San Carlos, CA 94070",
        lat=37.5076903,
        lng=-122.2604257,
        weekdays=[1],
        hour=18,
        minute=30,
        match_pattern=r"Trivia Tuesday",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Pitt's Pub (Sunset Trivia)",
        url="https://sunsettrivia.com/locations/pitts-pub-outer-sunset-san-francisco-tuesday",
        event_name="Trivia at Pitt's Pub",
        venue="Pitt's Pub",
        address="4207 Judah St, San Francisco, CA 94122",
        lat=37.7602633,
        lng=-122.5071693,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Every Tuesday Starts at 7:00 PM.{0,80}?Trivia at Pitt's Pub",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Red Tail Beer & Wine Bar",
        url="https://www.redtailsf.com/",
        event_name="Trivia Tuesday at The Red Tail",
        venue="The Red Tail Beer & Wine Bar",
        address="545 Irving St, San Francisco, CA 94122",
        lat=37.7639776,
        lng=-122.4638786,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Trivia Tuesday 7:30",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Temple Bar",
        url="https://templebarsf.com/events/",
        event_name="Tuesday Trivia at The Temple Bar",
        venue="The Temple Bar",
        address="834 Irving St, San Francisco, CA 94122",
        lat=37.7642177,
        lng=-122.4670534,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Tuesday Trivia at The Temple bar 7\s*pm",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Alley Oakland",
        url="https://www.thealleyoakland.com/",
        event_name="Trivia Night at The Alley",
        venue="The Alley",
        address="3325 Grand Ave, Oakland, CA 94610",
        lat=37.81316,
        lng=-122.2471376,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Trivia!.{0,40}?Tues\s*-\s*7",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Boardroom",
        url="https://boardroomsf.com/taco-tequila-trivia-tuesdays/",
        event_name="Tequila Trivia Tuesdays at The Boardroom",
        venue="The Boardroom",
        address="1600 Powell St, San Francisco, CA 94133",
        lat=37.799443,
        lng=-122.4105436,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Tequila Trivia Tuesdays\s+Every Tuesday\s*@\s*7:30\s*PM",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="TimeOut Tavern",
        url="https://www.timeouttavernsf.com/",
        event_name="Trivia Night at TimeOut Tavern",
        venue="TimeOut Tavern",
        address="1750 Divisadero St, San Francisco, CA 94115",
        lat=37.7860476,
        lng=-122.439779,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Trivia Night - Every Tuesday at 7:00 PM",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Temescal Brewing",
        url="https://www.temescalbrewing.com/events",
        event_name="Trivia Night at Temescal Brewing",
        venue="Temescal Brewing",
        address="4115 Telegraph Ave, Oakland, CA 94609",
        lat=37.8302,
        lng=-122.2644,
        weekdays=[2],
        hour=19,
        minute=0,
        match_pattern=r"Weekly trivia.{0,40}?every Wednesday.{0,40}?starting at 7PM",
        category="games",
    ),
    # The page's own list of dates carries the time: 6-9 PM. It is closed on Dec 25 and open the Mondays around it.
    _venue_source(
        source_name="Pond Farm Brewing",
        url="https://www.pondfarmbrewing.com/music-events",
        event_name="Trivia Night at Pond Farm Brewing",
        venue="Pond Farm Brewing Co.",
        address="1848 4th St, San Rafael, CA 94901",
        lat=37.9743,
        lng=-122.54,
        weekdays=[0],
        hour=18,
        minute=0,
        match_pattern=r"Trivia Night Every Monday",
        category="games",
    ),
    _venue_source(
        source_name="Public Market Emeryville",
        url="https://publicmarketemeryville.com/brainstormer-trivia-tuesday/",
        event_name="Brainstormer Trivia Tuesday at Public Market Emeryville",
        venue="Public Market Emeryville",
        address="5959 Shellmound St, Emeryville, CA 94608",
        lat=37.8413164,
        lng=-122.2937355,
        weekdays=[1],
        hour=18,
        minute=0,
        match_pattern=r"Brainstormer Trivia Tuesday.{0,10}?Every Tuesday",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="Mad Oak Bar 'N' Yard",
        url="https://madoakbar.com/oakland-mad-oak-bar-n-yard-happenings",
        event_name="Trivia Tuesdays at Mad Oak Bar 'N' Yard",
        venue="Mad Oak Bar ‘N’ Yard",
        address="135 12th St, Oakland, CA 94607",
        lat=37.799759,
        lng=-122.2647241,
        weekdays=[1],
        hour=19,
        minute=0,
        match_pattern=r"Every Tuesday we host Trivia",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Detour",
        url="https://www.detoursf.com/",
        event_name="Tuesday Board Game Night at The Detour",
        venue="The Detour",
        address="2200A Market St, San Francisco, CA 94114",
        lat=37.7658439,
        lng=-122.4314434,
        weekdays=[1],
        hour=19,
        minute=30,
        match_pattern=r"Tuesdays Board Game Night 7:30",
        price="Free",
        category="games",
    ),
    _venue_source(
        source_name="The Detour Thursday Trivia",
        url="https://www.detoursf.com/",
        event_name="Thursday Trivia Night at The Detour",
        venue="The Detour",
        address="2200A Market St, San Francisco, CA 94114",
        lat=37.7658439,
        lng=-122.4314434,
        weekdays=[3],
        hour=19,
        minute=30,
        match_pattern=r"Thursdays Trivia Night 7:30",
        price="Free",
        category="games",
    ),
]
