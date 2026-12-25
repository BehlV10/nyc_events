"""Readers for the queer bars and dance clubs that post their nights on their own pages.

Nothing here is typed in: the night, its day, hour and cover charge all come from the page on every scrape, so a night goes
when the bar takes it down. What a page does not state is left out (no hour: the site shows the night without a time).
Weekly nights are listed WEEKS ahead. Each parse_* function takes the page, so the tests run on saved copies.
"""
import json
import re
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from calendar_readers import EASTERN, _clock, _text
from venue_night_readers import WEEKDAYS, _event, _today, _weekly_days

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*"
_TIME = r"(?:\d{1,2}(?::\d\d)? ?[ap]\.?m\.?|midnight)"
_DANCE_RE = re.compile(r"(?i)\b(?:djs?|dj.s|danc\w+|disco|latin party|pop (?:night|party)|house[- ]pop|perreo|dirty pop|spor-tea|disrobe|undies)\b")
_SHOW_RE = re.compile(r"(?i)\b(?:drag|show|karaoke|bingo|trivia|piano|musical|broadway|showtunes|viewing|premiere|star search|queen)\b")


def _weekday(word):
    w = (word or "").strip().lower()[:3]
    return next((i for i, d in enumerate(WEEKDAYS) if d[:3] == w), None) if len(w) == 3 else None


def _dated(month, day, today):
    """'Jan 8' with no year: the next one, or one just gone by (dropped later as past)."""
    m = _MONTHS.index(month.lower()[:3]) + 1
    for year in (today.year, today.year + 1):
        try:
            d = date(year, m, int(day))
        except ValueError:
            continue
        if d >= today - timedelta(days=60):
            return d
    return None


def _hour(text):
    """When it starts. "Free before 10 PM" is about the cover, not the start."""
    text = re.sub(rf"(?i)\b(?:before|after|till?|until)\W+{_TIME}", " ", text or "")
    m = re.search(_TIME, text, re.I)
    if not m:
        return None
    return (0, 0) if m.group(0).lower() == "midnight" else _clock(m.group(0).replace(".", ""))


def _cover(text):
    """'Free' or the cover as printed; None when the text names no price."""
    text = " ".join((text or "").split())
    paid = re.search(r"(?i)\$\d+(?:\.\d\d)?(?: (?:cash )?cover)?(?: (?:after|at|before) \d{1,2}(?::\d\d)? ?[ap]m)?", text)
    free = re.search(r"(?i)\bno cover(?: (?:till?|until|before) \d{1,2}(?::\d\d)? ?[ap]m)?|\bfree admission(?: before \d{1,2} ?[ap]m)?", text)
    if free and re.search(r"(?i)till?|until|before", free.group(0)):
        when = re.search(r"(?i)\d{1,2}(?::\d\d)? ?[ap]m", free.group(0)).group(0)
        amount = paid and re.search(r"\$\d+(?:\.\d\d)?", paid.group(0)).group(0)
        return f"Free before {when}" + (f", then {amount}" if amount else "")
    if free:
        return "Free"
    return re.sub(r"(?i) (?:cash )?cover", "", paid.group(0)) if paid else None


def _kind(name, about=""):
    """A dance night is clubbing; a show is theater; bingo and pong are games; anything else at these bars is nightlife."""
    if re.search(r"(?i)\b(?:bingo|trivia|pong)\b", name):
        return "gaming"
    if re.search(r"(?i)karaoke|queeraoke", name):
        return "party"
    if _DANCE_RE.search(name) or not _SHOW_RE.search(name) and (_DANCE_RE.search(about) or not _SHOW_RE.search(about)):
        return "clubbing"
    return "theater" if re.search(r"(?i)drag|show|queen|broadway|musical", f"{name} {about}") else "party"


def _night(name, day, clock, url, venue, address, about="", price=None, **extra):
    return _event(name, day, clock, url, venue, address, price=price, description=about[:600], category=_kind(name, about), **extra)


def _lines(page):
    soup = BeautifulSoup(page, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return [x for x in (" ".join(l.split()).replace("’", "'") for l in soup.get_text("\n").split("\n")) if x]


# --- Animal: schema.org data with the cover in each offer ------------------------------------------
def parse_animal(page, url):
    start = page.find('{"@context":"https://schema.org","@type":"ItemList"')
    if start < 0:
        return []
    events = []
    for it in json.JSONDecoder().raw_decode(page[start:])[0].get("itemListElement") or []:
        when = datetime.fromisoformat(it["startDate"]).astimezone(EASTERN)
        cover = (it.get("offers") or {}).get("description")
        e = _night(it["name"], when.date(), (when.hour, when.minute), url, "Animal", "307 Meeker Ave, Brooklyn, NY 11211",
                   ". ".join(x for x in ("DJs at Animal, the queer bar in Williamsburg", it.get("description")) if x) + ".",
                   "Free" if it.get("isAccessibleForFree") else _cover(cover))
        if it.get("endDate"):
            e["end"] = it["endDate"]
        events.append(e)
    return events


# --- The Eagle: titles carry the cover -------------------------------------------------------------
_EAGLE_SKIP = re.compile(r"(?i)\bclosed\b|happy hour|free pool|locker ?room|back ?room")


def clean_eagle(events):
    out = []
    for e in events:
        title = e.get("name") or ""
        if _EAGLE_SKIP.search(title):
            continue
        name = re.split(r"\s*(?:\||[–—-])\s*(?=(?:\$|no cover))", title, maxsplit=1, flags=re.I)[0]
        name = " ".join(re.sub(r"[^\w\s&+'’.,!?:/()#|-]", " ", name).split()).strip(" |-")
        if not name:
            continue
        name = name.title() if name.isupper() else name
        out.append({**e, "name": f"{name} @ The Eagle", "price": e.get("price") or _cover(title), "category": "clubbing",
                    "venue": "The Eagle NYC", "address": "554 W 28th St, New York, NY 10001"})
    return out


# --- Good Room: two rooms a night, no hours on the page --------------------------------------------
def parse_good_room(page, url):
    events = []
    for a in BeautifulSoup(page, "html.parser").select("article.type-events"):
        day = a.select_one(".event-date [title]")
        rooms = [_text(a.select_one(f".lineup.{r}")) for r in ("goodroom", "badroom")]
        if not day or not any(rooms):
            continue
        when = datetime.strptime(day["title"], "%A, %B %d, %Y").date()
        ticket = a.select_one(".event-ticket-link a[href^=http]")
        img = a.select_one("img[src]")
        events.append(_night(rooms[0] or rooms[1], when, None, ticket["href"] if ticket else url, "Good Room", "98 Meserole Ave, Brooklyn, NY 11222",
                             " ".join(f"{label}: {r}." for label, r in zip(("Good Room", "Bad Room"), rooms) if r),
                             image=urljoin(url, img["src"]) if img else None))
        events[-1]["category"] = "clubbing"
    return events


# --- Eavesdrop: Greenpoint listening bar, Sanity/Next.js RSC calendar payload ----------------------
_EAVESDROP_EVENT_RE = re.compile(
    r'\{\s*"_key"\s*:\s*"[^"]+"\s*,\s*"_type"\s*:\s*"event"\s*,\s*"endTime"\s*:\s*"([^"]+)"\s*,'
    r'\s*"lineup"\s*:\s*\[([^\]]*)\]\s*,\s*"startTime"\s*:\s*"([^"]+)"\s*\}'
)
_EAVESDROP_NAME_RE = re.compile(r'"name"\s*:\s*"([^"]+)"')
_EAVESDROP_SKIP_RE = re.compile(r"(?i)\b(?:closed|private event|holiday)\b")


def parse_eavesdrop(page, url):
    unescaped = page.replace('\\"', '"')
    events, seen = [], set()
    for end_s, lineup_raw, start_s in _EAVESDROP_EVENT_RE.findall(unescaped):
        names = []
        for raw_name in _EAVESDROP_NAME_RE.findall(lineup_raw):
            try:
                raw_name = json.loads(f'"{raw_name}"')
            except ValueError:
                pass
            if raw_name.strip():
                names.append(raw_name.strip())
        if not names:
            continue
        title = " & ".join(names)
        if _EAVESDROP_SKIP_RE.search(title):
            continue
        try:
            start_dt = datetime.fromisoformat(start_s.replace("Z", "+00:00")).astimezone(EASTERN)
        except ValueError:
            continue
        key = (title.lower(), start_dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        ev = _night(
            f"{title} at Eavesdrop",
            start_dt.date(),
            (start_dt.hour, start_dt.minute),
            url,
            "Eavesdrop",
            "674 Manhattan Ave, Brooklyn, NY 11222",
            f"Vinyl/DJ set by {title} at Eavesdrop listening bar in Greenpoint.",
        )
        ev["category"] = "music"
        try:
            end_dt = datetime.fromisoformat(end_s.replace("Z", "+00:00")).astimezone(EASTERN)
            if timedelta(0) < end_dt - start_dt <= timedelta(hours=12):
                ev["end"] = end_dt.isoformat()
        except ValueError:
            pass
        events.append(ev)
    return events


# --- Playhouse and Hardware: one flyer per weekly night --------------------------------------------
_FLYER_RE = re.compile(r"^(?:a )?flyer for (.+?)\s+(" + "|".join(WEEKDAYS) + r")s?$", re.I)


def parse_flyers(page, url, venue, address, today=None, cancelled=None):
    today, events = today or _today(), []
    for img in BeautifulSoup(page, "html.parser").find_all("img", alt=True):
        m = _FLYER_RE.match(" ".join(img["alt"].split()))
        if not m:
            continue
        about = f"{m.group(2).capitalize()}s at {venue}."
        for day in _weekly_days(_weekday(m.group(2)), today, cancelled):
            events.append(_night(f"{m.group(1)} @ {venue}", day, None, url, venue, address, about, image=urljoin(url, img.get("src") or "")))
    return events


# --- Hush: weekly parties with the date of the next one --------------------------------------------
def parse_hush(page, url, today=None, cancelled=None):
    today, events = today or _today(), []
    for a in BeautifulSoup(page, "html.parser").select("article.mec-event-article"):
        name, label = _text(a.select_one(".mec-event-title")), _text(a.select_one(".mec-start-date-label"))
        about = _text(a.select_one(".mec-single-event-description"))
        weekday = _weekday(label.rsplit("-", 1)[-1])
        if not name or weekday is None:
            continue
        for day in _weekly_days(weekday, today, cancelled):
            events.append(_night(f"{name.title() if name.isupper() else name} @ Hush", day, _hour(about), url, "HUSH HK", "348 W 52nd St, New York, NY 10019",
                                 about, _cover(about)))
            events[-1]["category"] = "clubbing"
    best = {}   # a party the page lists twice: keep the one with its hour
    for e in events:
        k = e["name"].lower(), e["date"][:10] if e.get("time_unknown") else datetime.fromisoformat(e["date"]).astimezone(EASTERN).date().isoformat()
        if k not in best or best[k].get("time_unknown") and not e.get("time_unknown"):
            best[k] = e
    return list(best.values())


# --- VERS: a title, then a line with its day and hour ----------------------------------------------
_NTH = {"1st": 1, "2nd": 2, "3rd": 3, "4th": 4}
_VERS_WEEKLY = re.compile(rf"^(?:every )?((?:(?:1st|2nd|3rd|4th)(?: and )?)*) ?({_DAY}) at ({_TIME})$", re.I)
_VERS_DATED = re.compile(rf"^{_DAY},? ([A-Z][a-z]{{2}})[a-z]* (\d{{1,2}})(?:st|nd|rd|th)? (?:at|from) ({_TIME})", re.I)


def parse_vers(page, url, today=None, cancelled=None):
    today, events, lines = today or _today(), [], _lines(page)
    for i in range(1, len(lines)):
        name, about = lines[i - 1], lines[i + 1] if i + 1 < len(lines) else ""
        weekly, dated = _VERS_WEEKLY.match(lines[i]), _VERS_DATED.match(lines[i])
        if weekly:
            nth = {_NTH[n] for n in re.findall(r"1st|2nd|3rd|4th", weekly.group(1).lower())}
            days = [d for d in _weekly_days(_weekday(weekly.group(2)), today, cancelled) if not nth or (d.day - 1) // 7 + 1 in nth]
            clock = _hour(weekly.group(3))
        elif dated:
            day = _dated(dated.group(1), dated.group(2), today)
            days, clock = [day] if day else [], _hour(dated.group(3))
        else:
            continue
        name = name if re.search(r"(?i)\bvers\b", name) else f"{name[:1].upper()}{name[1:]} @ VERS"
        events += [_night(name, d, clock, url, "VERS", "714 9th Ave, New York, NY 10019", about, _cover(about)) for d in days]
    return events


# --- The Stonewall Inn: cards headed by a weekday or a date ----------------------------------------
_STONE_DATE = re.compile(rf"^{_DAY} ([A-Z]{{3}})[A-Z]* (\d{{1,2}})\b", re.I)
_STONE_NOT_A_TITLE = re.compile(r"(?i)^(?:hosted by|with|see our|\d(?:st|nd|rd) fl|danielle presents|the stonewall inn presents|second floor|she's back|show ?time|\d.*show|dj'?s?$|\.)")


def parse_stonewall(page, url, today=None, cancelled=None):
    today, events = today or _today(), []
    for card in BeautifulSoup(page, "html.parser").select(".summary-item"):
        parts = [" ".join(x.split()).replace("’", "'") for x in card.get_text("\n").split("\n") if x.strip()]
        parts = [p for p in parts if p.lower() != "read more →"]
        at = next((i for i, p in enumerate(parts) if _STONE_DATE.match(p) or re.match(rf"(?i)^{_DAY}s?(?: nights?)?(?: {_TIME})?$", p) and _weekday(p) is not None), None)
        if at is None or re.search(r"(?i)we're open|closed", " ".join(parts)):
            continue
        after = parts[at + 1:]
        clock = _hour(parts[at]) or next((_hour(p) for p in after if _hour(p)), None)
        name = next((p for p in after if not re.match(rf"(?i)^{_TIME}\W*$|^{_DAY}s?$", p) and not _STONE_NOT_A_TITLE.match(p)), None)
        if not name:
            continue
        about = " ".join(after)
        link = card.find("a", href=True)
        dated = _STONE_DATE.match(parts[at])
        if dated:
            day = _dated(dated.group(1), dated.group(2), today)
            days = [day] if day else []
        else:
            days = _weekly_days(_weekday(parts[at]), today, cancelled)
        if clock == (0, 0):
            days = [d + timedelta(days=1) for d in days]   # "SAT DEC 19, MIDNIGHT" is the end of Saturday
        name = name.title().replace("'S", "'s") if name.isupper() else name
        events += [_night(f"{name} @ Stonewall", d, clock, urljoin(url, link["href"]) if link else url, "The Stonewall Inn",
                          "53 Christopher St, New York, NY 10014", about, _cover(about)) for d in days]
    return events


# --- Industry Bar: a line per weekday, then what is on -----------------------------------------------
def parse_industry(page, url, today=None, cancelled=None):
    today, events, lines = today or _today(), [], _lines(page)
    venue, address = "Industry Bar", "355 W 52nd St, New York, NY 10019"
    heads = [i for i, l in enumerate(lines) if re.match(r"^(?:Mon|Tues?|Wed|Thurs?|Fri|Sat|Sun)$", l)]
    end = next((i for i, l in enumerate(lines) if re.match(r"(?i)upcoming events", l)), len(lines))
    for n, i in enumerate(heads):
        body = lines[i + 1:min(heads[n + 1] if n + 1 < len(heads) else end, end)]
        clock = _hour(body[0]) if body else None
        body = body[1:] if clock else body
        if not body:
            continue
        name = body[0].title().replace("'S", "'s") if body[0].isupper() and not body[0].startswith("DJ") else re.sub(r"^DJ (.+)$", lambda m: f"DJ {m.group(1).title()}", body[0])
        for day in _weekly_days(_weekday(lines[i]), today, cancelled):
            events.append(_night(f"{name} @ Industry", day, clock, url, venue, address, " ".join(body)))
    for i in range(end, len(lines)):
        m = re.match(r"(?i)^new year'?s eve (20\d\d)$", lines[i])
        if m:
            about = " ".join(lines[i + 1:i + 4])
            events.append(_night("New Year's Eve @ Industry", date(int(m.group(1)) - 1, 12, 31), None, url, venue, address, about, _cover(about)))
    return events


# --- Rise: the weekend DJ nights ---------------------------------------------------------------------
def parse_rise(page, url, today=None, cancelled=None):
    today, events, lines = today or _today(), [], _lines(page)
    for i, l in enumerate(lines[:-1]):
        head = re.match(rf"(?i)^({_DAY})(?: (?:afternoon|night))?$", l)
        about = lines[i + 1]
        if not head or _weekday(l) is None or not re.search(r"\bDJ\b", about) or re.search(r"(?i)karaoke|bingo|showtime|show starts", about):
            continue
        named = re.search(r"(?i)\bhosts? the ([A-Z][\w-]+)", about)
        weekday = _weekday(l)
        name = f"{named.group(1)} @ Rise" if named else f"{WEEKDAYS[weekday].capitalize()} DJ Night @ Rise"
        clock = _hour((re.search(rf"(?i)at rise ({_TIME}) until", about) or [None, ""])[1])
        events += [_night(name, d, clock, url, "Rise Bar", "859 9th Ave, New York, NY 10019", about) for d in _weekly_days(weekday, today, cancelled)]
    return events


# --- Phoenix Bar: a card per night, with its rule in words ("First Friday of each month, 10:30 PM-late") ------
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5}


def parse_phoenix(page, url, today=None, cancelled=None):
    today, events = today or _today(), []
    for card in BeautifulSoup(page, "html.parser").select("article.event-card"):
        name, about = _text(card.find("h3")), _text(card.find("p"))
        m = re.match(rf"(?i)^(?:every )?((?:(?:{'|'.join(_ORDINALS)})[ ,&]*)*)({_DAY})\b", about)
        # A card that names no weekly or monthly rule ("Friday rotation") doesn't say which nights it is on. Trivia comes from the leagues.
        if not name or not m or not (m.group(1) or m.group(2).lower().endswith("days")) or name.lower() == "trivia":
            continue
        nth = {_ORDINALS[w] for w in re.findall("|".join(_ORDINALS), m.group(1).lower())}
        days = [d for d in _weekly_days(_weekday(m.group(2)), today, cancelled) if not nth or (d.day - 1) // 7 + 1 in nth]
        season = re.search(r"\b(\d{1,2})/(\d{1,2}) ?[-–] ?(\d{1,2})/(\d{1,2})\b", about)
        if season:
            a, b, c, e = map(int, season.groups())
            days = [d for d in days if (a, b) <= (d.month, d.day) <= (c, e)]
        img = card.find("img", src=True)
        events += [_night(f"{name} @ Phoenix Bar", d, _hour(about), url, "Phoenix Bar", "447 E 13th St, New York, NY 10009", about,
                          "Free before 10 PM, then $" + g.group(1) if (g := re.search(r"(?i)free before 10 PM, \$(\d+) after", about)) else _cover(about),
                          image=urljoin(url, img["src"]) if img else None) for d in days]
    return events


# --- Bars with no calendar of their own: listing sites that carry their dated nights ----------------------------
# ma.to (one page per event), Gathry (one page per series, with every date) and Discotech (all of a club's nights on its page).
def _ld_nodes(page):
    """Every schema.org object on a page, nested ones included."""
    def walk(x):
        if isinstance(x, list):
            for y in x:
                yield from walk(y)
        elif isinstance(x, dict):
            yield x
            for y in x.values():
                if isinstance(y, (list, dict)):
                    yield from walk(y)
    for tag in BeautifulSoup(page or "", "html.parser").find_all("script", type="application/ld+json"):
        try:
            yield from walk(json.loads(tag.string or ""))
        except ValueError:
            continue


def mato_links(page, url):
    return list(dict.fromkeys(n["url"] for n in _ld_nodes(page) if n.get("@type") == "ListItem" and "/event/" in str(n.get("url"))))


def gathry_links(page, url):
    """One page per night's name: each carries all of its dates."""
    slug, first = url.rstrip("/").rsplit("/", 1)[-1], {}
    for path, name in re.findall(rf"(/new-york-city/{re.escape(slug)}/\d\d-\d\d-\d\d/([\w-]+))", page or ""):
        first[name] = max(first.get(name, ""), path)
    return [urljoin(url, p) for p in first.values()]


_FREE_BEFORE = re.compile(r"(?i)\bfree (?:entry |admission )?(?:before|until|till) (\d{1,2}(?::\d\d)? ?[ap]\.?m)")
_HAPPY = re.compile(r"(?i)^(?:happy hour|happier hour|closed|opening hours|free pool)\b")


def _wrong_day(name, when):
    """'Red Light Fridays' dated on a Saturday: the site has the wrong date, so we can't say which night it is."""
    night = (when - timedelta(hours=6)).weekday()
    named = {i for i, d in enumerate(WEEKDAYS) if re.search(rf"(?i)\b{d}s?\b", name)}
    return bool(named) and night not in named


def parse_listed(page, url, venue, address=None):
    """The scheduled events a page's own data gives for one bar."""
    from scrapers import admission_price, mentions_free
    events, seen = [], set()
    for n in _ld_nodes(page):
        kind = n.get("@type")
        if not str(kind).endswith("Event") or not n.get("name") or not re.match(r"\d{4}-\d\d-\d\dT", str(n.get("startDate"))) \
                or re.search(r"Cancel|Postpone", str(n.get("eventStatus"))) or _HAPPY.search(n["name"].strip()):
            continue
        when = datetime.fromisoformat(n["startDate"].replace("Z", "+00:00"))
        when = (when if when.tzinfo else when.replace(tzinfo=EASTERN)).astimezone(EASTERN)
        name, about = " ".join(n["name"].split()), " ".join(str(n.get("description") or "").split())
        if (name.lower(), when) in seen or _wrong_day(name, when):
            continue
        seen.add((name.lower(), when))
        offers = n.get("offers") or []
        paid = [float(o["price"]) for o in (offers if isinstance(offers, list) else [offers]) if isinstance(o, dict) and re.match(r"\d+(?:\.\d+)?$", str(o.get("price"))) and float(o["price"])]
        free = _FREE_BEFORE.search(about)
        price = f"${min(paid):g}" + ("+" if len(set(paid)) > 1 else "") if paid else f"Free before {free.group(1)}" if free \
            else admission_price(re.sub(r"(?i)[^.!?;,]*\b(?:prizes?|win|wins|jackpot|gift card)\b[^.!?;,]*", " ", about)) or ("Free" if re.search(r"(?i)\b(?:no cover|free (?:entry|admission)|admission is free)\b", about) and mentions_free(about) else None)
        place = n.get("location") if isinstance(n.get("location"), dict) else {}
        street = str((place.get("address") or {}).get("streetAddress") or "") if isinstance(place.get("address"), dict) else ""
        img = n.get("image")
        img = img[0] if isinstance(img, list) and img else img
        link = str(n.get("url") or url).split("#")[0]
        e = _night(name, when.date(), (when.hour, when.minute), link if link.startswith("http") else url, venue, address or street or None, about, price,
                   image=img if isinstance(img, str) and "X-Amz-" not in img else None)
        if e["category"] == "clubbing" and "discotech" not in url and not _DANCE_RE.search(f"{name} {about}") and not re.search(r"(?i)party|club", f"{name} {about}"):
            e["category"] = "party"   # nothing on the page says there is dancing
        events.append(e)
    return events


# --- Thotyssey: a hand-kept calendar of queer nightlife all over the city -------------------------------------------------
# It only fills gaps: template._drop_filled_gaps drops a night of its that another source already lists.
# Its robots.txt closes the /api/ feed but not the public calendar pages, which carry every night as schema.org data.
# bar name in our listings: (its names there, address; None = as it says). Other places keep the name it gives.
# Its own address for The Ritz is wrong.
THOTYSSEY_BARS = {
    "The Ritz": (r"(?:the )?ritz", "369 W 46th St, New York, NY 10036"),
    "The Cock": (r"(?:the )?cock", "93 2nd Ave, New York, NY 10003"),
    "Lambda Lounge": (r"lambda lounge", "2256 Adam Clayton Powell Jr Blvd, New York, NY 10027"),
    "Friend's Tavern": (r"friend'?s tavern", "78-11 Roosevelt Ave, Jackson Heights, NY 11372"),
    "True Colors": (r"true colors", "79-15 Roosevelt Ave, Jackson Heights, NY 11372"),
    "Hombres Lounge": (r"hombres(?: lounge)?", "85-28 37th Ave, Jackson Heights, NY 11372"),
    "Viva La Heights": (r"viva la heights", "78-13 Roosevelt Ave, Jackson Heights, NY 11372"),
    "The Exley": (r"(?:the )?exley", "1 Jackson St, Brooklyn, NY 11211"),
    "Good Judy": (r"good judy", "563 5th Ave, Brooklyn, NY 11215"),
    "Loafers": (r"loafers(?: cocktail bar)?", "517 Court St, Brooklyn, NY 11231"),
    "The Toolbox": (r"(?:the )?toolbox(?: nyc| bar)?", "1742 2nd Ave, New York, NY 10128"),
    "Wiggle Room": (r"wiggle room", "9 Avenue A, New York, NY 10009"),
    "Julius'": (r"julius'?(?: bar)?", "159 W 10th St, New York, NY 10014"),
    "Cubbyhole": (r"(?:the )?cubbyhole", "281 W 12th St, New York, NY 10014"),
    "The Boiler Room": (r"(?:the )?boiler room", "45 2nd Ave, New York, NY 10003"),
    "Flaming Saddles": (r"flaming saddles(?: saloon)?", "793 9th Ave, New York, NY 10019"),
    "Marie's Crisis": (r"marie's crisis(?: caf[eé])?", "59 Grove St, New York, NY 10014"),
    "The Duplex": (r"(?:the )?duplex", "61 Christopher St, New York, NY 10014"),
    "Lips": (r"lips(?: drag queen show palace.*)?", "227 E 56th St, New York, NY 10022"),
    "Uncle Charlie's": (r"uncle charlie'?s(?: piano lounge)?", "139 E 45th St, New York, NY 10017"),
    "Townhouse": (r"(?:the )?townhouse(?: piano bar of new york)?", "236 E 58th St, New York, NY 10022"),
    "Atlas Social Club": (r"atlas(?: social club)?", "753 9th Ave, New York, NY 10019"),
    "Ty's": (r"ty's(?: bar nyc)?", "114 Christopher St, New York, NY 10014"),
    "Gym Sportsbar": (r"gym (?:bar|sportsbar)", "167 8th Ave, New York, NY 10011"),
    "Nowhere": (r"nowhere(?: bar)?", "322 E 14th St, New York, NY 10003"),
    "G Lounge": (r"g lounge", "225 W 19th St, New York, NY 10011"),
    "Suite": (r"suite", "992 Amsterdam Ave, New York, NY 10025"),
    "Someday Bar": (r"someday(?: bar)?(?: nyc)?", "364 Atlantic Ave, Brooklyn, NY 11217"),
    "Sandy Jack's": (r"sandy jack'?s", "683 5th Ave, Brooklyn, NY 11215"),
    "Albatross": (r"albatross(?: bar)?", "36-19 24th Ave, Astoria, NY 11103"),
    "Henrietta Hudson": (r"henrietta hudson", "438 Hudson St, New York, NY 10014"),
    "The Dickens": (r"(?:the )?dickens", "783 8th Ave, New York, NY 10036"),
    "KWEEN Astoria": (r"kween(?: astoria)?", None),
    "Oberon": (r"oberon", "196 N 10th St, Brooklyn, NY 11211"),
    "Icon Astoria": (r"icon(?: bar| astoria)?", "31-84 33rd St, Astoria, NY 11106"),
    "The Eagle NYC": (r"(?:the )?eagle(?: nyc)?", None),
    "Playhouse Bar": (r"playhouse(?: bar)?", None),
    "Hardware Bar": (r"hardware(?: bar)?", None),
    "HUSH HK": (r"hush(?: hk)?", None),
    "The Stonewall Inn": (r"(?:the )?stonewall(?: inn)?", None),
    "Industry Bar": (r"industry(?: bar)?", None),
    "Phoenix Bar": (r"phoenix(?: bar)?", None),
    "Rise Bar": (r"rise(?: bar| new york)?", None),
    "Rockbar NYC": (r"rockbar(?: nyc)?", None),
    "Club Rawhide": (r"(?:club )?rawhide", "250 W 26th St, New York, NY 10001"),
    "Balcon Salon": (r"balcon(?: salon)?", "674 9th Ave, New York, NY 10036"),
    "Boxers NYC": (r"boxers(?: nyc| chelsea)?", "37 W 20th St, New York, NY 10011"),
    "Boxers HK": (r"boxers hk", "735 9th Ave, New York, NY 10019"),
    "Metropolitan": (r"metro(?:politan)?(?: bar)?", "559 Lorimer St, Brooklyn, NY 11211"),
    "T Lounge": (r"t lounge|134 9th ave", "134 9th Ave, New York, NY 10011"),
}
_JUST_OPEN = re.compile(r"(?i)^(?:drink specials at\b(?!.*\bdj)|.*\bserves drinks\b|a beer blast\b|(?:enjoy|have) drinks\b|drinks at\b|.*\bneighborhood bar\b|"
                        r".*-centric bar\b|.*\bis served nightly\b|.*\bopen for business\b|watch bartenders\b)")
_NYC_ZIP = re.compile(r"1(?:0[0-4]|1[1-46])\d\d|1100[45]")


def _thotyssey_bar(name):
    return next((b for b, (rx, _) in THOTYSSEY_BARS.items() if name and re.fullmatch(rx, name.strip(), re.I)), None)


def _thotyssey_kind(name, about):
    """Its one-line notes say what a night is: 'X hosts a show', 'DJ Y spins', 'Latin party'."""
    both = re.sub(r"(?i)atlas social cl?ub", "", f"{name} {about}")   # the bar's name isn't a social
    if re.search(r"(?i)stand-?up|comedy", both):
        return "comedy"
    if re.search(r"(?i)\b(?:dinner shows?|drag brunch|drag revue|variety show|divas night)\b", both) and "karaoke" not in both.lower():
        return "theater"
    if re.search(r"(?i)\bjazz\b|\bat (?:54 Below|Palladium|Birdland|The Cutting Room|Beacon Theatre)|^pianist .* performs", about) and "karaoke" not in both.lower():
        return "music"
    if re.search(r"(?i)karaoke|viewing|pianist|piano|crafting|movie|\bgames?\b|music video|draw\b|social\b|early evening", both):
        return "party"
    if re.search(r"(?i)\bhosts? an? (?:\w+ )?show|\bperforms?\b|drag (?:competition|tribute|show)|\bcabaret\b", about) and not re.search(r"(?i)\bspins?\b|\bparty\b", about):
        return "theater"
    return "clubbing" if re.search(r"(?i)\bDJs?\b|\bspins?\b|party|dance|decks|throwback|gogo|nights? at", both) else "party"


def parse_thotyssey(page, url):
    events, seen = [], set()
    for n in _ld_nodes(page):
        if n.get("@type") != "Event" or re.search(r"Cancel|Postpone", str(n.get("eventStatus"))):
            continue
        place = n.get("location") or {}
        at = place.get("address") or {}
        there = str(place.get("name") or "").replace("’", "'").strip()
        name = " ".join(str(n.get("name") or "").replace("’", "'").replace("Karoake", "Karaoke").split())
        about = " ".join(str(n.get("description") or "").split())
        # the title says where it is; a few nights are filed under another bar ("Open Call at Balcon" at The Ritz)
        said = re.split(r"(?i) at (?:the )?(?!.* at )", name)[-1] if re.search(r"(?i) at ", name) else ""
        titled, filed = _thotyssey_bar(said), _thotyssey_bar(there)
        bar = titled or filed or there
        if not bar or at.get("addressRegion") != "NY" or not _NYC_ZIP.fullmatch(str(at.get("postalCode") or "")) or _JUST_OPEN.search(about) or \
                re.match(r"(?i)(?:tonight|evening) at ", name) and not re.search(r"(?i)\bDJs?\b|party|perform|\bhosts?\b|sing\b|shows?\b", about):
            continue
        address = THOTYSSEY_BARS.get(bar, (None, None))[1] or ", ".join(
            str(x) for x in (at.get("streetAddress"), at.get("addressLocality"), f"NY {at.get('postalCode')}") if x)
        when = datetime.fromisoformat(n["startDate"]).astimezone(EASTERN)
        if (bar, name, when) in seen or _wrong_day(name, when):
            continue
        seen.add((bar, name, when))
        if about.lower().startswith("latin party") and re.match(r"(?i)(?:tonight|\w+days?) at ", name):
            name = "Latin Party" + name[name.index(" at "):]   # "Tuesdays at Viva La Heights" says nothing on a card
        if bar == "Marie's Crisis" and name.lower().startswith("tonight at"):
            name = "Piano Sing-Along at Marie's Crisis"
        e = _night(name, when.date(), (when.hour, when.minute), n.get("url") or url, bar, address, about)
        if e["category"] != "gaming":
            e["category"] = _thotyssey_kind(name, about)
        end = datetime.fromisoformat(n["endDate"]) if n.get("endDate") else None
        if end and timedelta(0) < end - when <= timedelta(hours=12):
            e["end"] = n["endDate"]
        events.append(e)
    return events
