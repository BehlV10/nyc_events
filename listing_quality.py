"""Listings that are real but don't belong in the day's list: ads, museum shows repeated as daily events, and one
night posted under many titles. Applied when the page is built (template.group_by_date), so saved listings are
covered as well as new ones. Added after a read of every Jan 2, 2027 listing."""

import re
from datetime import timedelta, timezone

# ---- Listings to leave out -------------------------------------------------------------------------------------

_PAINT_BAR_RE = re.compile(r"\bmuse paintbar\b", re.I)   # franchise paint-and-sip; its feed has no times or links
_PRESS_RELEASE_RE = re.compile(r"\b(?:announces|launches)\b", re.I)
_MUSEUM_RE = re.compile(r"\bmuseum\b|\bnew[- ]york historical\b", re.I)
_LIBRARY_RE = re.compile(r"\blibrary\b", re.I)
_EXHIBITION_TEXT_RE = re.compile(r"\bthis (?:\w+ )?exhibition\b", re.I)
# Something with a start time that a museum holds, as opposed to what hangs on its walls
_ACTIVITY_RE = re.compile(
    r"\b(?:tours?|talks?|lectures?|workshops?|class(?:es)?|concerts?|performances?|screenings?|films?|conversation|"
    r"panel|reading|party|gala|opening|reception|famil(?:y|ies)|kids|storytime|studio|hunt|walk|festival|celebration|"
    r"free (?:admission|friday|night|day)|open house|live|meetup|book club|symposium|demonstration|trivia|dance)\b", re.I)


def is_bid_exhibit(e, source):
    """A museum show the Lincoln Square calendar repeats every open day. /exhibitions/ lists them with their dates."""
    if not (source or "").startswith("Lincoln Square BID"):
        return False
    name, venue = e.get("name") or "", e.get("venue") or ""
    if _MUSEUM_RE.search(venue):
        # "Martha Graham: The Mother of Psychological Dance" is a show too, so what it says of itself comes first
        return bool(_EXHIBITION_TEXT_RE.search(e.get("about") or "")) or not _ACTIVITY_RE.search(name)
    return bool(_LIBRARY_RE.search(venue) and _EXHIBITION_TEXT_RE.search(e.get("about") or ""))


def is_unwanted(e, source):
    if _PAINT_BAR_RE.search(e.get("venue") or ""):
        return True
    if (source or "").startswith("Dance/NYC") and _PRESS_RELEASE_RE.search(e.get("name") or ""):
        return True
    return is_bid_exhibit(e, source)


# ---- Paid classes, by who sells them ---------------------------------------------------------------------------

_CLASS_SELLER_RE = re.compile(r"^(?:coursehorse|cozymeal|cocusocial|public arts and culture alliance)\b", re.I)
_EATALY_CLASS_RE = re.compile(r"^(?:hands[- ]on|make and take|demo (?:&|and) dine|flash class)\b", re.I)


def is_class_seller(e, source):
    """CourseHorse, CozyMeal and the like sell classes only; Eataly's dinners stay and its classes go."""
    return bool(_CLASS_SELLER_RE.search(source or "")
                or (re.search(r"\beataly\b", e.get("venue") or "", re.I) and _EATALY_CLASS_RE.search(e.get("name") or "")))


# ---- One night, many titles ------------------------------------------------------------------------------------

_MIXER_RE = re.compile(r"\b(?:mixers?|networking|singles|social)\b", re.I)
_NOT_MIXER_RE = re.compile(r"\bspeed[- ]dating\b", re.I)   # the age groups are separate events
_STREET_RE = re.compile(
    r"(\d+)\s+((?:(?:west|east|north|south|w|e|n|s)\.?\s+)?[a-z0-9]+)\s+(?:street|st|avenue|ave|road|rd|blvd|boulevard|broadway)\b", re.I)
_FREE_TICKETS_RE = re.compile(r"\bfree\b.*\b(?:tickets?|stand[- ]?up|comedy)\b", re.I)
_HOUSE_SHOW_RE = re.compile(r"\bcomedy shows?\b|\bstand[- ]?up comedy\b|\ba good laugh\b|\bbar vibe\b", re.I)
_LEADING_TIME_RE = re.compile(r"^(?:(?:\d{1,2}(?::\d\d)?\s*[ap]m|midnight|primetime)\s+)+", re.I)
_MERGED_CLUBS = ("grisly pear",)   # clubs that list each hour of the same showcase as its own event


def _place(e):
    """"218 west 35th" from the address, else from the venue: promoters write one room's name several ways."""
    for text in (e.get("address"), e.get("venue")):
        m = _STREET_RE.search(text or "")
        if m:
            street = re.sub(r"^(w|e|n|s)\.?\s", lambda d: {"w": "west ", "e": "east ", "n": "north ", "s": "south "}[d[1]],
                            m[2].lower())
            return f"{m[1]} {street}"
    return ""


def _timed(e):
    return bool(e.get("_time")) and not e.get("_time_unknown")


def _promoted(e):
    return "/organizers/" in (e.get("venue_url") or "")


def _club(e):
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\(.*", "", (e.get("venue") or "").lower())).replace("the ", "").strip()


def _link_also(card, other):
    alts = card.setdefault("_alt_sources", [])
    url = other.get("url")
    if url and url != card.get("url") and not any(a.get("url") == url for a in alts):
        src = other.get("_source_venue") or other.get("venue") or "source"
        alts.append({"venue": src, "source": src, "url": url, "price": other.get("price"),
                     "name": other.get("name"), "event_venue": other.get("venue")})


def one_per_mixer(events):
    """A rooftop's one networking night is posted once per audience ("Finance & Tech", "AI x Wellness", "Singles"):
    one card per address and start time, where a promoter has two or more there that night."""
    groups = {}
    for e in events:
        name = e.get("name") or ""
        if _timed(e) and e.get("category") == "community" and _MIXER_RE.search(name) and not _NOT_MIXER_RE.search(name) and _place(e):
            groups.setdefault(_place(e), []).append(e)
    drop = set()
    for group in groups.values():
        by_promoter = {}
        for e in group:
            if _promoted(e):
                by_promoter[e.get("_source_venue")] = by_promoter.get(e.get("_source_venue"), 0) + 1
        if max(by_promoter.values(), default=0) < 2:
            continue   # two different groups meeting at one bar
        kept = {}
        for e in sorted(group, key=lambda x: (x["_time"], not _promoted(x), len(x.get("name") or ""))):
            if e["_time"] in kept:
                drop.add(id(e))
            else:
                kept[e["_time"]] = e
    return [e for e in events if id(e) not in drop]


def one_translated_show(events):
    """One show posted in eight languages: the English listing stays. Needs an English title and two or more others
    from the same promoter, at the same address, within an hour."""
    groups = {}
    for e in events:
        if _timed(e) and _promoted(e) and _place(e):
            groups.setdefault((e.get("_source_venue"), _place(e)), []).append(e)
    drop = set()
    for group in groups.values():
        # "¡Gran espectáculo" and "《喜剧法庭》" both have letters English doesn't
        foreign = [e for e in group if re.search(r"[^\W\d_a-zA-Z]", e.get("name") or "")]
        english = sorted((e for e in group if e not in foreign), key=lambda e: len(e.get("name") or ""))
        if len(foreign) < 2 or not english:
            continue
        keep = english[0]
        near = [e for e in group if e is not keep and abs(e["_time"] - keep["_time"]) <= timedelta(hours=1)]
        if sum(e in foreign for e in near) >= 2:
            drop |= {id(e) for e in near}
    return [e for e in events if id(e) not in drop]


def _price_range(events):
    amounts = [float(m) for e in events for m in re.findall(r"\$(\d+(?:\.\d+)?)", e.get("price") or "")]
    if not amounts:
        return None
    lo, hi = min(amounts), max(amounts)
    return f"${lo:g}" if lo == hi else f"${lo:g} - ${hi:g}"


def merge_club_shows(events):
    """A club's hourly showcases become one card with its other start times; its ticket promos ("FREE STAND UP
    COMEDY", $7.18) are linked from that card."""
    drop = set()
    groups = {}
    for e in events:
        if _is_house_show(e):
            groups.setdefault(_club(e), []).append(e)
    for group in groups.values():
        own = sorted((e for e in group if not _promoted(e)), key=lambda e: e["_time"])
        if not own or len(group) < 2:
            continue
        card = own[0]
        times = sorted({e["_time"] for e in own})
        card["name"] = _LEADING_TIME_RE.sub("", card.get("name") or "")   # its own, not a later show's "Midnight ..."
        card["price"] = _price_range(own) or card.get("price")
        card["_set_times"] = times[1:]
        if times[1:]:   # on the page until the last show is over, not the first
            card["end"] = (times[-1] + timedelta(minutes=90)).astimezone(timezone.utc).isoformat()
        for e in group:
            if e is not card:
                drop.add(id(e))
                if _promoted(e):
                    _link_also(card, e)
    return [e for e in events if id(e) not in drop]


def _is_house_show(e):
    name = e.get("name") or ""
    return (_timed(e) and e.get("category") == "comedy" and any(c in _club(e) for c in _MERGED_CLUBS)
            and bool(_HOUSE_SHOW_RE.search(name) or _FREE_TICKETS_RE.search(name)))


def merge_free_ticket_promos(events):
    """"Free Comedy Show Tickets!" from a club that lists the same show itself: one card, linking both."""
    comedy = [e for e in events if _timed(e) and e.get("category") == "comedy"]
    drop = set()
    for e in comedy:
        if not (_promoted(e) and _FREE_TICKETS_RE.search(e.get("name") or "")):
            continue
        same = [o for o in comedy if o is not e and id(o) not in drop and _club(o) == _club(e)
                and not (_promoted(o) and _FREE_TICKETS_RE.search(o.get("name") or ""))
                and abs(o["_time"] - e["_time"]) <= timedelta(minutes=15)]
        if same:
            _link_also(min(same, key=_promoted), e)
            drop.add(id(e))
    return [e for e in events if id(e) not in drop]


def tidy_day(events):
    for step in (one_per_mixer, one_translated_show, merge_club_shows, merge_free_ticket_promos):
        events = step(events)
    return events
