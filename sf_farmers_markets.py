"""Bay Area farmers markets, each read from its operator's own pages.

These replaced a hand-typed table of ten markets that repeated every week with no holidays. Checked on
2026-12-21, every market still ran on the listed day, but two opening times and one address were wrong,
six links were dead, and three markets had holiday closures the table did not know about.

The opening hours come from the market's page on each run, and a market whose page no longer states its
day, hours and place is left out. Every operator posts its closures somewhere else than the hours, so
each reader needs that page too: if it cannot be read, the reader raises instead of listing a shut market.
"""

import re
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup

from scrapers import UA_CHROME
from sf_direct_venue_pages import _MONTH_DAY_RE, _MONTHS, _VENUE_CLOSED_RE, scrape_verified_venue_page
from sf_weekly_nights import PACIFIC, _clock, _get, _today

DAYS_AHEAD = 28
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_HOURS = r"\s*(?P<open>\d{1,2}(?::\d\d)?\s*[ap]m)\s*(?:-|–|to)\s*(?P<close>\d{1,2}(?::\d\d)?\s*[ap]m)"
# "Thursday, December 24", "Sun Oct 17, 2027", "Saturday, January 2nd (2027)", "December 26"
_DATE_RE = re.compile(
    r"(?:\b(?P<wd>mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?" + _MONTH_DAY_RE.pattern + r"(?:,?\s*\(?(?P<year>20\d\d)\b)?", re.I)
_DATE = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?[a-z]{3,9}\.?\s+\d{1,2}\b"
_CLOSED_ON_RE = re.compile(r"(?:\bclosed|\bno market)(?:\s+on)?\s+(" + _DATE + ")", re.I)


def _text(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).replace("’", "'")


def dates_in(text, today):
    """The dates named in text. One without a year is the next such date, and one whose weekday does not fit
    (last year's notice, left up) is not taken."""
    out = set()
    for m in _DATE_RE.finditer(text):
        month, day = _MONTHS[m.group(2).lower()], int(m.group(3))   # group 1 is the weekday
        for year in [int(m.group("year"))] if m.group("year") else [today.year, today.year + 1]:
            try:
                d = date(year, month, day)
            except ValueError:
                continue
            if d >= today:
                if not m.group("wd") or _WEEKDAYS[d.weekday()].startswith(m.group("wd").lower()):
                    out.add(d)
                break
    return out


def closed_dates(text, today):
    """Dates in notices such as "will be CLOSED December 26" and "No market on Thursday, December 24"."""
    return {d for m in _CLOSED_ON_RE.finditer(text) for d in dates_in(m.group(1), today)}


def market_events(market, page_text, url, today, closed=(), extra=()):
    """The market's days in the next four weeks: its weekday, without closed dates, plus any extra ones."""
    hours = re.search(market["hours"] + _HOURS, page_text, re.I)
    if not hours or not re.search(market["place"], page_text, re.I) or _VENUE_CLOSED_RE.search(page_text):
        return []
    (h1, m1), (h2, m2) = _clock(hours.group("open")), _clock(hours.group("close"))
    closed = set(closed) | closed_dates(page_text, today)
    events = []
    for n in range(DAYS_AHEAD):
        d = today + timedelta(days=n)
        if d in closed or not (d.weekday() == market["weekday"] or d in extra):
            continue
        start, end = (datetime(d.year, d.month, d.day, h, mi, tzinfo=PACIFIC).astimezone(timezone.utc).isoformat()
                      for h, mi in ((h1, m1), (h2, m2)))
        events.append({"name": market["name"], "date": start, "end": end, "url": url, "venue": market["venue"],
                       "address": market["address"], "lat": market["lat"], "lng": market["lng"],
                       "price": "Free", "category": "markets"})
    return events


def _market(name, weekday, hours, place, venue, address, lat, lng, page, key=None):
    """hours: the page's words right before the opening hours, day included. place: its words for the address.
    key: what the operator's closure notices call the market."""
    return {"name": name, "weekday": weekday, "hours": hours, "place": place, "venue": venue, "address": address,
            "lat": lat, "lng": lng, "page": page, "key": key}


def _need(events, operator):
    if not events:
        raise ValueError(f"{operator}: no market page states its day, hours and place as expected")
    return events


# --- Agricultural Institute of Marin ----------------------------------------------------------

_AIM = "https://www.agriculturalinstitute.org/"
AIM_MARKETS = [
    _market("Clement Street Farmers Market", 6, r"Hours: Every Sunday,", r"244 Clement St", "Clement Street",
            "244 Clement St, San Francisco, CA 94118", 37.7831, -122.4617, _AIM + "clement-st", "Clement St. Farmers Market"),
    _market("Grand Lake Farmers Market (Oakland)", 5, r"Hours: Every Saturday,", r"Location: Splash Pad Park", "Splash Pad Park",
            "746 Grand Ave, Oakland, CA 94610", 37.8112, -122.2479, _AIM + "grand-lake", "Grand Lake Farmers Market"),
    _market("Sunday Marin Farmers Market", 6, r"Hours: Every Sunday,", r"Location: Marin County Civic Center", "Marin Civic Center",
            "3501 Civic Center Dr, San Rafael, CA 94903", 38.0007, -122.5310, _AIM + "sunday-marin", "Sunday Marin Farmers Market"),
    _market("Thursday Marin Farmers Market", 3, r"Hours: Every Thursday,", r"Location: Marin County Civic Center", "Marin Civic Center",
            "10 Avenue of the Flags, San Rafael, CA 94903", 38.0007, -122.5310, _AIM + "thursday-marin", "Thursday Marin Farmers Market"),
]


def parse_aim_holidays(directory_text, today):
    """{market: (closed dates, open dates)} from the directory's "Holiday Hours" box: "Thursday Marin Farmers
    Market: Open Wednesday, December 23 Closed Thursday, December 24". It is only there around holidays."""
    box = re.search(r"\bHoliday Hours (.*?)(?:All other markets|East Bay Farmers Markets|$)", directory_text, re.I)
    out = {}
    for m in re.finditer(r"((?:[A-Z][\w.']*\s){1,3}Farmers Market): (.*?)(?=(?:[A-Z][\w.']*\s){1,3}Farmers Market:|The Rollin' Root:|$)",
                         box.group(1) if box else ""):
        closed, opened = set(), set()
        for part in re.finditer(r"\b(open|closed)\b(.*?)(?=\bopen\b|\bclosed\b|$)", m.group(2), re.I):
            (opened if part.group(1).lower() == "open" else closed).update(dates_in(part.group(2), today))
        out[m.group(1)] = (closed, opened)
    return out


def scrape_aim_markets(url, ua):
    today, directory = _today(), _text(_get(url, ua))
    if "Every Sunday" not in directory:
        raise ValueError("Agricultural Institute of Marin: the market directory has changed")
    holidays, events = parse_aim_holidays(directory, today), []
    for m in AIM_MARKETS:
        # The directory lists every market it runs; a market dropped from it has ended.
        if m["key"] in directory:
            events += market_events(m, _text(_get(m["page"], ua)), m["page"], today, *holidays.get(m["key"], ((), ())))
    return _need(events, "Agricultural Institute of Marin")


# --- California Farmers' Markets Association (Fort Mason) -------------------------------------

FORT_MASON = _market("Fort Mason Center Farmers Market", 6, r"Every Sunday,", r"Location Fort Mason Center, Marina Blvd", "Fort Mason Center",
                     "2 Marina Blvd, San Francisco, CA 94123", 37.8066, -122.4316,
                     "https://www.cafarmersmkts.com/fort-mason-center-farmers-market", "Fort Mason")
CFMA_EVENTS_URL = "https://www.cafarmersmkts.com/events"


def parse_cfma_closures(events_text, key, today):
    """"CLOSED 12/26- Saratoga Farmers' Market Saturday, December 26, 2026", for the market named key."""
    return {d for m in re.finditer(r"\bCLOSED \d{1,2}/\d{1,2}\s*-?\s*([^,]{0,80}?)\s(\w+day, \w+ \d{1,2}, 20\d\d)", events_text)
            if key.lower() in m.group(1).lower() for d in dates_in(m.group(2), today)}


def scrape_fort_mason_market(url, ua):
    today, calendar = _today(), _text(_get(CFMA_EVENTS_URL, ua))
    if "View Event" not in calendar:
        raise ValueError("California Farmers' Markets Association: no events on the events page")
    return _need(market_events(FORT_MASON, _text(_get(url, ua)), url, today, parse_cfma_closures(calendar, FORT_MASON["key"], today)),
                 "California Farmers' Markets Association")


# --- Foodwise (Alemany, Ferry Plaza) ----------------------------------------------------------

ALEMANY = _market("Alemany Farmers Market", 5, r"Alemany Farmers Market: Saturday", r"100 Alemany Boulevard", "Alemany Farmers Market",
                  "100 Alemany Blvd, San Francisco, CA 94110", 37.7369, -122.4089,
                  "https://foodwise.org/markets/alemany-farmers-market/", "Alemany")
FOODWISE_EVENTS_URL = "https://foodwise.org/events/"
FOODWISE_WEEK_URL = "https://foodwise.org/eat-seasonally/this-weeks-picks/"


def parse_foodwise_closures(events_html, week_text, key, today):
    """Closures of the market named key, from the event calendar's "Market Closure" cards and the weekly update
    ("Ferry Plaza Farmers Market: Thursday, 10am-2pm | December 24 CLOSED FOR CHRISTMAS EVE")."""
    closed = set()
    for card in BeautifulSoup(events_html, "html.parser").find_all("article"):
        t = re.sub(r"\s+", " ", card.get_text(" ", strip=True))
        if "Market Closure" in t and re.search(r"\bclosed\b", t, re.I) and key in t:
            closed |= dates_in(t, today)
    for m in re.finditer(re.escape(key) + r" Farmers Market: \w+day, [^|:]{0,20}\| (\w+ \d{1,2}) CLOSED", week_text):
        closed |= dates_in(m.group(1), today)
    return closed


def _foodwise_closures(key, ua):
    calendar, week = _get(FOODWISE_EVENTS_URL, ua), _text(_get(FOODWISE_WEEK_URL, ua))
    if "<article" not in calendar or "Market Updates" not in week:
        raise ValueError("Foodwise: the event calendar or the weekly market update has changed")
    return parse_foodwise_closures(calendar, week, key, _today())


def scrape_alemany_market(url, ua):
    return _need(market_events(ALEMANY, _text(_get(url, ua)), url, _today(), _foodwise_closures(ALEMANY["key"], ua)), "Foodwise")


def scrape_ferry_plaza_market(url, ua):
    """Three days a week, with a time of its own on Saturday. Its own page does not mention closures."""
    events = scrape_verified_venue_page(
        url, ua, event_name="Ferry Plaza Farmers Market", venue="Ferry Building",
        address="1 Ferry Building, San Francisco, CA 94105, USA", lat=37.7954425, lng=-122.3936136,
        weekdays=[1, 3, 5], hour=10, minute=0, hours_by_weekday={5: (8, 0)},
        match_pattern=r"Saturday\s*\(8\s*am.{0,40}?Tuesday\s*&\s*Thursday\s*\(10\s*am", price="Free", category="markets")
    closed = _foodwise_closures("Ferry Plaza", ua)
    return [e for e in events if datetime.fromisoformat(e["date"]).astimezone(PACIFIC).date() not in closed]


# --- Urban Village Farmers' Market Association ------------------------------------------------

_UVFM = "https://uvfm.org/"
UVFM_MARKETS = [
    _market("Temescal Farmers Market (Oakland)", 6, r"SUNDAYS,", r"5300 Claremont Ave", "Temescal DMV Lot",
            "5300 Claremont Ave, Oakland, CA 94618", 37.8390, -122.2610, _UVFM + "temescal-sunday", "Temescal"),
    _market("California Ave Farmers Market (Palo Alto)", 6, r"SUNDAYS,", r"California Avenue, at El Camino", "California Ave",
            "California Ave, Palo Alto, CA 94306", 37.4267, -122.1445, _UVFM + "palo-alto-sundays", "California Ave"),
    _market("Downtown Campbell Farmers Market", 6, r"Campbell Farmers Market", r"Along E\. Campbell Ave", "E Campbell Ave",
            "E Campbell Ave, Campbell, CA 95008", 37.2872, -121.9462, _UVFM + "campbell-sundays", "Campbell"),
]


_UVFM_NAMES = r"(?:Old Oakland|Castro Valley|Santa Clara|Sunnyvale|Willow Glen|California Ave|Palo Alto|Campbell|Montclair|San Carlos|Temescal)"


def parse_uvfm_closures(updates_text, key, today):
    """The market calendar: "Campbell closed: Sun May 16, 2027 : Campbell's Boogie ... Sunnyvale closed: ...", and
    the holiday line "Closed: Old Oakland Fri Dec 25, 2026". A market's dates run up to the next market's name."""
    # Events are named after their town ("Campbell's Oktoberfest"), which is not the next market.
    others = r"(?:,| and| \+| &)? " + _UVFM_NAMES + r"\b(?!')"
    named = r"\b" + re.escape(key) + r"\b(?!')(?:" + others + ")*"
    until = r"(.*?)(?=" + _UVFM_NAMES + r"\b(?!')|20\d\d MARKET CALENDAR|Any date that is not listed|$)"
    closed = set()
    for m in re.finditer(named + r" closed: " + until, updates_text):
        closed |= dates_in(m.group(1), today)
    for line in re.finditer(r"\bClosed: (.*?)(?=20\d\d MARKET CALENDAR|\w+ closed: |$)", updates_text):
        for m in re.finditer(named + " " + until, line.group(1)):
            closed |= dates_in(m.group(1), today)
    return closed


def scrape_uvfm_markets(url, ua):
    today, updates, events = _today(), _text(_get(url, ua)), []
    if "MARKET CALENDAR" not in updates:
        raise ValueError("Urban Village Farmers' Market: no market calendar on the updates page")
    for m in UVFM_MARKETS:
        events += market_events(m, _text(_get(m["page"], ua)), m["page"], today, parse_uvfm_closures(updates, m["key"], today))
    return _need(events, "Urban Village Farmers' Market")


# --- Ecology Center (Downtown Berkeley) -------------------------------------------------------

BERKELEY = _market("Downtown Berkeley Farmers Market", 5, r"Downtown Berkeley Saturday:", r"Center St & Martin Luther King",
                   "Center St & MLK Jr Way", "Center St & Martin Luther King Jr Way, Berkeley, CA 94704", 37.8700, -122.2731,
                   "https://ecologycenter.org/food-farming/berkeley-farmers-markets/")


def parse_berkeley_closures(text, today):
    """"our markets will be closed the following days in 2026: Thursday, November 26th. ... Saturday, January 2nd (2027)."""
    m = re.search(r"closed the following days[^:]*:((?:\s*\w+day, \w+ \d{1,2}(?:st|nd|rd|th)?(?: \(20\d\d\))?\.?)+)", text, re.I)
    if not m:
        raise ValueError("Berkeley Farmers' Markets: no list of holiday closures")
    return dates_in(m.group(1), today)


def scrape_berkeley_market(url, ua):
    today, text = _today(), _text(_get(url, ua))
    return _need(market_events(BERKELEY, text, url, today, parse_berkeley_closures(text, today)), "Berkeley Farmers' Markets")


SF_FARMERS_MARKET_SOURCES = [
    {"name": "Agricultural Institute of Marin Farmers Markets", "url": _AIM + "farmers-markets", "ua": UA_CHROME, "scraper": scrape_aim_markets},
    {"name": "Fort Mason Center Farmers Market", "url": FORT_MASON["page"], "ua": UA_CHROME, "scraper": scrape_fort_mason_market},
    {"name": "Alemany Farmers Market", "url": ALEMANY["page"], "ua": UA_CHROME, "scraper": scrape_alemany_market},
    {"name": "Ferry Plaza Farmers Market", "url": "https://foodwise.org/markets/ferry-plaza-farmers-market/", "ua": UA_CHROME, "scraper": scrape_ferry_plaza_market},
    {"name": "Urban Village Farmers Markets", "url": _UVFM + "updates", "ua": UA_CHROME, "scraper": scrape_uvfm_markets},
    {"name": "Downtown Berkeley Farmers Market", "url": BERKELEY["page"], "ua": UA_CHROME, "scraper": scrape_berkeley_market},
]
