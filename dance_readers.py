"""Readers for social-dance calendars: This Week in Swing NYC, NYC Swings, Brooklyn Contra and Country Dance New York.

swing_week    This Week in Swing NYC's posts: a bold date, a heading with the dance's name, then free text.
nyc_swings    NYC Swings: its home page's cards, one per upcoming class or social.
contra        Brooklyn Contra's Squarespace calendar, with each dance's own admission.

Each parse_* function takes the page, so the tests run on saved text. Rules for the swing posts, learned from listings
that went wrong in December 2026:
- only a bold date on its own line starts a new listing; a date inside a dance's text never does
- "free" means admission is said to be free, not that a lesson is; prices past or for some people only are left out
- a night called off is passed on as a "_cancelled" note, so other sites' copies of it go too
- a listing with no place we can name is left out, never filed under the blog's own name
- a page that no longer reads this way raises, so the last good list is kept and source health reports it
"""
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

import calendar_readers
from dance_text import door_price, is_off, start_clock, swing_clock

EASTERN = ZoneInfo("America/New_York")
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")

_DATE_RE = re.compile(rf"^({'|'.join(_DAYS)}),?\s+({'|'.join(_MONTHS)})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\W*$", re.I)

# (words in the dance's name or text, the room). Weekly nights are often posted with no address.
_PLACES = [(re.compile(rf"\b(?:{words})\b", re.I), venue) for words, venue in (
    (r"frim fram|ysbd|you should be dancing|white heat", "You Should Be Dancing (YSBD)"),
    (r"midtown swings|danznik", "Danznik Studios"),
    (r"back room speakeasy|the back room|back room 102", "The Back Room"),
    (r"gotham jazz(?! festival)|somewhere nowhere", "Somewhere Nowhere NYC"),
    (r"at the press ?room", "The Press Room"),
    (r"terra blues", "Terra Blues"),
    (r"friday night blues|hungarian house", "Hungarian House (Blues Dance NY)"),
    (r"swing remix|good shepherd", "Good Shepherd Church"),
    (r"the keep|positively swingin'?", "The Keep (Bushwick)"),
    (r"young ethel'?s?", "Young Ethel's (South Brooklyn)"),
    (r"box house", "The Box House Hotel (Greenpoint)"),
    (r"the last word|astoria swing", "The Last Word (Astoria)"),
    (r"harlem swing dance", "Harlem Swing Dance Society"),
    (r"connolly'?s|sock hop sundays?", "Connolly's Pub (Times Square)"),
    (r"kilowatt|lindy lab", "Kilowatt Dance Studio"),
    (r"mehanata|jazz on ludlow", "Mehanata (Lower East Side)"),
    (r"pangea", "Pangea (East Village)"),
    (r"estonian house|shanghai mermaid", "Estonian House (Murray Hill)"),
    (r"mona'?s", "Mona's (East Village)"),
    (r"ripley-grier|queer jazz", "Ripley-Grier Studios"),
    (r"prince george ballroom", "Prince George Ballroom"),
    (r"the dl", "The DL Rooftop"),
    (r"transit museum|subway swing", "New York Transit Museum"),
    (r"sara d\.? roosevelt|chinatown swing", "Sara D. Roosevelt Park"),
    (r"java street", "Java Street Community Garden"),
    (r"central park swings", "Central Park (King Jagiello Plaza)"),
    (r"red pavilion", "The Red Pavilion"),
    (r"sony hall", "Sony Hall"),
    (r"st\.? paul'?s? (?:and |& )?st\.? andrew'?s?", "St Paul St Andrew United Methodist Church"),
)]

_ADDRESS_RE = re.compile(
    r"\b\d{1,5}\s+(?:(?:[NSEW]\.?|North|South|East|West)\s+)?(?:\d{1,3}(?:st|nd|rd|th)?\b|[A-Z][\w'.]+(?:\s+[A-Z][\w'.]+){0,2})"
    r"(?:\s+(?:St(?:reet)?|Ave(?:nue)?|R(?:oa)?d|Blvd|Boulevard|Pl(?:ace)?|Broadway|Pkwy|Parkway|Dr(?:ive)?|Lane|Ln)\b\.?)?")
_STREET_RE = re.compile(r"\b(?:St|Street|Ave|Avenue|Road|Rd|Blvd|Boulevard|Pl|Place|Broadway|Parkway|Pkwy|Drive|Lane)\b|\b\d{1,3}(?:st|nd|rd|th)\b", re.I)

_TBA_RE = re.compile(r"^\W*(?:tbd|tba|details tba)\W*$", re.I)


def find_place(title, lines):
    """(venue, address or None), or (None, None) when the text names no place."""
    text = " \n ".join(line.replace("\u2019", "'") for line in lines)
    name = title.replace("\u2019", "'")
    for rx, venue in _PLACES:
        if rx.search(name):
            return venue, None
    for i, line in enumerate(lines):
        m = _ADDRESS_RE.search(line)
        if not m or not _STREET_RE.search(m.group(0)):
            continue
        before = re.sub(r"^\W*(?:location|where|venue|at)\s*:?\s+", "", line[:m.start()], flags=re.I).strip(" ,.(–—-:|")
        if not before and i:
            before = re.sub(r"^\W*(?:location|where|venue|at)\s*:?\s+", "", lines[i - 1], flags=re.I).strip(" ,.–—-:|")
        if not re.search(r"[A-Za-z]{3}", before) or len(before) > 60 or "$" in before or swing_clock(before):
            continue
        for rx, venue in _PLACES:
            if rx.search(before.replace("\u2019", "'")):
                return venue, None
        borough = next((b for b in ("Brooklyn", "Queens", "Bronx") if re.search(rf"\b{b}\b", " ".join(lines[i:i + 3]))), "New York")
        return (before.title() if before.isupper() else before), f"{m.group(0).strip(' .')}, {borough}, NY"
    for rx, venue in _PLACES:
        if rx.search(text):
            return venue, None
    return None, None


def _name(title, lines):
    """The dance's name: "Swing Remix presents" takes the band on the next line."""
    title = re.sub(r"/?\s*(?:span|strong|em|h4)>\s*$", "", title).strip()
    m = re.match(r"^(.*?)\s+presents\W*$", title, re.I)
    if m:
        act = lines[0] if lines else ""
        title = m.group(1) if not act or _TBA_RE.match(act) or len(act) > 80 or "$" in act else f"{m.group(1)}: {act}"
    return title


def _series(title):
    """"Frim Fram Jam – Happy New Year!" -> "Frim Fram Jam"."""
    return re.split(r"\s+[–—-]\s+|\s*[|:]\s", title)[0].strip()


def _day(match, now):
    """The date a heading means: its year is the one where the weekday fits (this week's or a later one: a weekday copied
    from last year's calendar fits last year), else the nearest."""
    month, num = _MONTHS.index(match.group(2).lower()) + 1, int(match.group(3))
    days = []
    for year in ([int(match.group(4))] if match.group(4) else [now.year - 1, now.year, now.year + 1]):
        try:
            days.append(date(year, month, num))
        except ValueError:
            continue
    fits = [d for d in days if d.weekday() == _DAYS.index(match.group(1).lower()) and (now - d).days < 14]
    return min(fits or days, key=lambda d: abs((d - now).days), default=None)


def _entries(markup, now):
    """[(day, the weekday typed, title, lines, links)] of one post."""
    out, current, day = [], None, None
    for node in BeautifulSoup(markup, "html.parser").find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "hr"]):
        if node.name == "hr":
            current = day = None
            continue
        if node.name == "li" and node.find("p"):
            continue
        text = " ".join(node.get_text(" ", strip=True).split())
        m = _DATE_RE.match(text)
        if m and (node.name != "p" or node.find(["strong", "b"])):
            day, current = (_day(m, now), _DAYS.index(m.group(1).lower())), None
        elif node.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            current = (day[0], day[1], text, [], []) if day and day[0] and text else None
            if current:
                out.append(current)
        elif current:
            current[3].extend(x for x in (" ".join(s.split()) for s in _broken_lines(node)) if x)
            current[4].extend(a["href"] for a in node.find_all("a", href=True))
    return out


def _broken_lines(node):
    """The node's text, one string for each <br>-separated line."""
    line, lines = [], []
    for child in node.descendants:
        if getattr(child, "name", None) == "br":
            lines.append("".join(line))
            line = []
        elif isinstance(child, str):
            line.append(child.replace("\n", " "))
    return lines + ["".join(line)]


def _ticket_link(links):
    for href in links:
        parts = urlsplit(href)
        if re.search(r"(?:^|\.)(?:eventbrite\.com|viewcy\.com|dice\.fm|ticketweb\.com|tickettailor\.com|ticketmaster\.com)$", parts.netloc.lower()) and len(parts.path) > 3:
            return f"{parts.scheme}://{parts.netloc}{parts.path}"
    return None


def parse_swing_week(posts, now=None):
    """Dances in This Week in Swing NYC's posts, newest edit first: what the latest-edited post says of a night stands."""
    now = now or datetime.now(EASTERN)
    recent = (now - timedelta(days=60)).strftime("%Y-%m-%d")   # an old post's "January 9" is last January's
    posts = sorted((p for p in posts if (p.get("modified") or "9") >= recent), key=lambda p: p.get("modified") or "", reverse=True)
    rows = [(p.get("link") or "https://thisweekinswingnyc.com/", e)
            for p in posts for e in _entries((p.get("content") or {}).get("rendered") or "", now.date())]
    if not rows:
        raise ValueError("This Week in Swing NYC: no dated dances found, the posts' layout may have changed")
    # A weekly night whose date and weekday disagree ("Thursday, January 29" is a Friday) was typed from last year's
    # calendar: the weekday is right if that night is on the same weekday elsewhere.
    regular = {(_series(t).lower(), d.weekday()) for _, (d, wd, t, _, _) in rows if d.weekday() == wd}
    # A night called off often says no more than "Cancelled": its room is the one its other dates name
    rooms = {}
    for _, (_, _, t, lines, _) in rows:
        rooms.setdefault(_series(t).lower(), set()).add(find_place(t, lines)[0])
    events, seen = [], set()
    for link, (day, weekday, title, lines, links) in rows:
        if day.weekday() != weekday and (_series(title).lower(), weekday) in regular:
            day += timedelta(days=(weekday - day.weekday() + 3) % 7 - 3)
        name = _name(title, lines)
        key = (_series(title).lower(), day)
        if day < now.date() or key in seen:
            continue
        seen.add(key)
        text = " \n ".join(lines)
        venue, address = find_place(name, lines)
        clock = start_clock(text)
        when = datetime(day.year, day.month, day.day, *(clock or (19, 0)), tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
        if is_off(title, lines):
            known = rooms[key[0]] - {None}
            events.append({"name": _series(name), "date": when, "url": "", "venue": venue or (known.pop() if len(known) == 1 else "Unknown room"), "price": None, "category": "dance", "_cancelled": True})
            continue
        if not venue or not name or len(name) > 120:
            continue   # nowhere to send anyone: a fundraiser, or "Details TBA"
        event = {"name": name, "date": when, "url": _ticket_link(links) or link, "venue": venue, "price": door_price(lines),
                 "description": " ".join(x for x in lines[:5])[:250], "category": "dance",
                 "time_unknown": not clock}  # 7PM is a guess when the post gives no time
        if address:
            event["address"] = address
        events.append(event)
    if not any(not e.get("_cancelled") for e in events) and len(rows) > 5:
        raise ValueError("This Week in Swing NYC: none of its dances could be read")
    return events


# --- NYC Swings ------------------------------------------------------------------------------------

NYC_SWINGS_ROOMS = {"danznik studios": "240 W 37th St, New York, NY 10018"}
_CARD_DATE_RE = re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,\s+([A-Z][a-z]{2})[a-z]*\s+(\d{1,2})\s*[•·|,]\s*(\d{1,2}):(\d{2})\s*([AP])M")


def parse_nyc_swings(page, url, now=None):
    """The cards on NYC Swings' home page: [(event, its own page)]. A card names the kind (Class, Social Dance), the
    dance, its next date and the studio. One with no hour, or at a studio we don't know, is left out."""
    now = now or datetime.now(EASTERN)
    events, seen, cards = [], set(), 0
    for link in BeautifulSoup(page, "html.parser").find_all("a", href=re.compile(r"/e/[\w-]+/?$")):
        card = link
        while card.parent is not None and not _CARD_DATE_RE.search(card.get_text(" ", strip=True)):
            card = card.parent
            if len({a["href"] for a in card.find_all("a", href=re.compile(r"/e/[\w-]+/?$"))}) > 1:
                card = None
                break
        if card is None or card.parent is None:
            continue
        strings = [" ".join(s.split()) for s in card.stripped_strings]
        at = next((i for i, s in enumerate(strings) if _CARD_DATE_RE.search(s)), None)
        if at is None:
            continue
        cards += 1
        m = _CARD_DATE_RE.search(strings[at])
        kind = strings[0] if strings[0].lower() in ("class", "social dance", "convention", "workshop", "event") else ""
        name = strings[1 if kind else 0]
        venue = strings[at + 1] if len(strings) > at + 1 else ""
        address = NYC_SWINGS_ROOMS.get(venue.lower())
        month = [x[:3] for x in _MONTHS].index(m.group(2).lower()) + 1
        weekday = [x[:3] for x in _DAYS].index(m.group(1).lower())
        day = next((d for d in (date(y, month, int(m.group(3))) for y in (now.year, now.year + 1)) if d.weekday() == weekday), None)
        if not address or not day or day < now.date() or (name, day) in seen:
            continue
        seen.add((name, day))
        party = kind.lower() != "class" or re.search(r"\b(?:party|social)\b", name, re.I)
        clock = int(m.group(4)) % 12 + (12 if m.group(6) == "P" else 0), int(m.group(5))
        about = strings[2] if at > 2 else ""
        events.append({"name": name, "date": datetime(day.year, day.month, day.day, *clock, tzinfo=EASTERN).astimezone(timezone.utc).isoformat(),
                       "url": urljoin(url, link["href"]), "venue": venue, "address": address, "price": None,
                       "category": "dance" if party else "dance class", **({"description": about} if about else {})})
    if not cards:
        raise ValueError("NYC Swings: no dated cards on its home page, the layout may have changed")
    return events


def nyc_swings_price(page):
    """'$25' from an NYC Swings event page's structured data."""
    m = re.search(r'"offers":\{[^{}]*?"price":"(\d+(?:\.\d+)?)"', page or "")
    return f"${float(m.group(1)):.2f}".removesuffix(".00") if m and float(m.group(1)) else None


# --- Contra ----------------------------------------------------------------------------------------

def contra_price(text):
    """'$15' from "Admission $15 for Regular Admission, $9 For Students, Free for Children under 12"."""
    m = re.search(r"\bAdmission\W{0,3}\$(\d+(?:\.\d{2})?)|\$(\d+(?:\.\d{2})?) for Regular Admission", text or "", re.I)
    return f"${m.group(1) or m.group(2)}".replace(".00", "") if m else None


def parse_brooklyn_contra(page, url, texts=None):
    """Brooklyn Contra's calendar: each event's own hall. texts: {event page: its text}, where the admission is."""
    events = calendar_readers.parse_squarespace_page(page, url, own_location=True)
    if not events and "eventlist" not in page:
        raise ValueError("Brooklyn Contra: no event list on its page, the layout may have changed")
    for e in events:
        e["name"] = " ".join(e["name"].split()).rstrip("!")
        dance = re.search(r"\b(?:dance|contra)\b", e["name"], re.I)
        e["category"] = "dance" if dance else "music"
        if dance and "contra" not in e["name"].lower():
            e["name"] = f"{e['name']} (Contra)"
        e["price"] = contra_price((texts or {}).get(e["url"]))
    return events


def tidy_cdny(events):
    """Country Dance New York's calendar: "*Boxing Day* Contra Dance " -> "Boxing Day Contra Dance", and a waltz day or
    "Winter Meltdown" says what it is."""
    out = []
    for e in events:
        name = " ".join(re.sub(r"\*", "", e["name"]).split())
        if re.search(r"\b(?:board|meeting|no dance|hall closed)\b", name, re.I):
            continue
        if not re.search(r"\b(?:contra|english|country|square|waltz)\b", name, re.I):
            name += " (Country Dance New York)"
        out.append({**e, "name": name, "category": "dance"})
    return out


_COMMON_TITLE_WORDS = frozenset("""swing dance dances dancing night nights party parties class classes beginner lindy weekly monthly annual social
practice session sessions year years ending spectacular spirit music concert quartet orchestra saturday sunday monday tuesday wednesday
thursday friday january december holiday workshop lesson lessons""".split())
_CLASS_TITLE_RE = re.compile(r"\b(?:class(?:es)?|lessons?|intro|beginners?|practice|workshop|training)\b", re.I)


def drop_guide_copies(results, source="This Week in Swing NYC"):
    """The guide's copy of a night its room or organizer lists too, under a longer title or with the band's hour for the
    doors: "Lindyland's Year Ending Swing Spectacular" 8:45pm is Jumpin's "Lindyland Spirit of the Savoy" 7pm. Same room (one
    pin on our map), starts within three hours, one telling word shared. The other listing takes the guide's price if it has
    none. Returns how many were dropped."""
    from venues_geo import known_pin

    def when(e):
        try:
            d = datetime.fromisoformat(str(e.get("date") or "").replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=EASTERN)

    words = lambda name: {w for w in re.findall(r"[a-z]{5,}", (name or "").lower()) if w not in _COMMON_TITLE_WORDS}
    guide = next((r for r in results if r.get("venue") == source), None)
    mine = [(e, when(e), known_pin(e.get("venue"))) for e in (guide or {}).get("events") or []]
    mine = [(e, at, pin) for e, at, pin in mine if at and pin]
    if not mine:
        return 0
    gone, days = set(), {at.astimezone(timezone.utc).date() + timedelta(days=n) for _, at, _ in mine for n in (-1, 0, 1)}
    days = {d.isoformat() for d in days}
    for r in results:
        if r is guide:
            continue
        for e in r.get("events") or []:
            if e.get("_cancelled") or str(e.get("date") or "")[:10] not in days:
                continue
            at, said = when(e), words(e.get("name"))
            a_class = e.get("category") == "dance class" or _CLASS_TITLE_RE.search(e.get("name") or "")
            for g, g_at, g_pin in mine if at and said else ():
                if a_class and not _CLASS_TITLE_RE.search(g["name"]):
                    continue   # "Intro to Lindy Hop: Beginner Class at Midtown Swings" isn't the party after it
                if abs(at - g_at) <= timedelta(hours=3) and words(g["name"]) & said and known_pin(e.get("venue")) == g_pin:
                    gone.add(id(g))
                    e["price"] = e.get("price") or g.get("price")
                    if g.get("category") == "dance" and e.get("category") in (None, "community", "other"):
                        e["category"] = "dance"
    guide["events"] = [e for e in guide["events"] if id(e) not in gone]
    return len(gone)
