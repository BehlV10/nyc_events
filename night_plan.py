"""The "Make a night of it" button: from an event, what starts afterward within a ten-minute walk.

The choosing happens here, in the build. The page only draws it (night_plan.js), so there is one set of rules.

- tag() picks the follow-ups for every event with a page and marks the event with `_night`: when the last of them
  starts. A page shows the button only while that is still ahead, so it never opens on nothing.
- write() puts one small file per night in /night/, fetched when somebody uses the button.

What is published: only events that follow another one, with name, place, time, kind, price and page address. The
organizers' links, the pins, the descriptions and our ranking stay out, as does everything nothing leads to (the whole
dataset is private, see scripts/prepare_deploy.py).

Times in a night's file are minutes after midnight in New York on the night's date (1:30 AM is 1530).
"""
import json
import os
import re
import shutil
from collections import defaultdict
from datetime import datetime

from dance_hub import night_of   # a start before 5 AM belongs to the night before

FOLDER = "night"
FIRST, LAST = 16 * 60, 28 * 60   # starts from 4 PM to 4 AM
MAX_WALK = 10        # minutes
SETTLE = 5           # coat, tab, out of the door
SHORTEST = 75        # how long you give a place you can leave when you like
MAX_WAIT = 90        # more dead time than this isn't one night any more
TIGHT = 15           # a guessed end this close to the next start could miss it
GOOD = 25            # don't suggest something weaker than this just to fill the list
KEEP = 8             # the page shows five; the others take over from those that have started
PER_KIND = 2
SAME_PLACE = 0.06    # miles: one house under two names, or by its name and by its address

# key: (label, minutes it runs when the listing doesn't say, can you walk in late?)
# The minutes are the middle value of the evening listings that do give an end time (data branch, Dec 22 2026), except
# where the note says otherwise.
KINDS = {
    "comedy":  ("Comedy", 90, False),
    "theater": ("Theater", 120, False),       # listings say 90, but those are the small rooms: Broadway hardly ever says
    "music":   ("Live music", 150, False),    # listings say 180, counted from doors
    "jazz":    ("Jazz & blues", 90, False),   # one set; the clubs clear the room between sets
    "classical": ("Classical", 105, False),
    "dj":      ("DJs & dancing", 300, True),
    "social":  ("Social dancing", 180, True),
    "party":   ("Party", 240, True),
    "karaoke": ("Karaoke", 180, True),
    "openmic": ("Open mic", 120, True),
    "jam":     ("Jam session", 180, True),
    "trivia":  ("Trivia & bingo", 120, False),
    "drag":    ("Drag", 90, False),
    "film":    ("Film", 120, False),
    "art":     ("Art", 120, True),
    "outing":  ("Experience", 120, False),
    "books":   ("Books & talks", 90, False),
    "games":   ("Games", 180, True),
    "food":    ("Food & drink", 120, False),
    "market":  ("Market", 180, True),
    "meet":    ("Meetup", 120, False),
}

# A set at one of these is a set: the house is cleared for the next one.
_JAZZ_ROOMS = re.compile(r"(?i)\b(?:blue note|smalls|mezzrow|village vanguard|birdland|dizzy'?s|smoke jazz|jazz (?:club|forum|gallery)|minton'?s|zinc bar|the django|iridium)\b")
_BY_TITLE = (
    ("karaoke", re.compile(r"(?i)\bkaraoke\b")),
    ("trivia", re.compile(r"(?i)\b(?:trivia|bingo|quiz(?:zo)?|pub quiz)\b")),
    ("openmic", re.compile(r"(?i)\bopen[- ]?mic\b|\bopen stage\b")),
    ("jam", re.compile(r"(?i)\bjam\b(?! (?:band|packed))|\bseisi[uú]n\b|\birish session\b")),
    ("drag", re.compile(r"(?i)\bdrag\b|\bburlesque\b")),
)
_SOCIAL = re.compile(r"(?i)\b(?:salsa|bachata|kizomba|swing|lindy|tango|milonga|contra|line danc\w+|two[- ]?step|zouk|social danc\w*)\b")
_BY_CATEGORY = {"comedy": "comedy", "theater": "theater", "stage": "theater", "music": "music", "classical": "classical",
                "clubbing": "dj", "party": "party", "nightlife": "party", "dance": "social", "film": "film", "art": "art",
                "books": "books", "talks": "books", "gaming": "games", "food": "food", "markets": "market",
                "community": "meet", "lgbtq": "party", "experiences": "outing"}

# Not a stop on a night out: errands, courses, workouts, standing groups, things for children, boats that leave the pier.
_NOT_A_STOP = re.compile(
    r"(?i)\b(?:class(?:es)?|lessons?|workshop|course|training|certification|bootcamp|support group|recovery|(?:aa|na|al-anon) meeting|counsel(?:l)?ing|"
    r"info(?:rmation)? session|office hours|homework|tutoring|esl|english conversation|citizenship|resume|job (?:fair|search)|career|webinar|"
    r"volunteer\w*|blood drive|testing|clinic|vaccin\w+|(?:run|running|walking) (?:club|group)|group run|social run|night run|bike ride|yoga|pilates|zumba|meditation|sound bath|"
    r"fitness|workout|pick-?up (?:soccer|basketball|volleyball|game)|(?:soccer|basketball|volleyball|badminton|pickleball|tennis|dodgeball|futsal|kickball)|open gym|ping pong league|"
    r"kids?|children'?s?|toddlers?|teens?|tweens?|family|storytime|story time|baby|"
    r"speed[- ]?dating|blind (?:date|dinner)|singles|networking|co-?working|hackathon|meet ?up group|bible|worship|mass|prayer|church service|board meeting|community board|town hall meeting|"
    r"parking|gift card|season pass|private (?:event|party)|closed|holiday hours|bottle service|guest ?list only|cruise|crawl|happy hour)\b")
_NOT_CATEGORIES = {"family", "kids", "services", "dance class", "fitness", "outdoors", "cruises", "sports", "deals", "tech"}


# A pin in the middle of a neighborhood because the address comes later is no use for measuring a walk.
_SECRET_PLACE = re.compile(r"(?i)\brsvp for\b|\baddress (?:after|upon|on|with|sent|provided)\b|\bsecret (?:location|venue)\b|\btba\b|\blocation (?:after|upon|shared|sent)\b")


def kind_of(e):
    from template import event_genre

    title, cat = e.get("name") or "", (e.get("category") or "").lower()
    for key, rx in _BY_TITLE:
        if rx.search(title) and not (key == "jam" and cat == "comedy"):   # an improv jam is a show
            return key
    genre = event_genre(e)
    if cat in ("music", "clubbing", "classical"):
        if genre == "jazz_blues":
            return "jazz"
        if cat == "music" and _SOCIAL.search(title) and re.search(r"(?i)\b(?:social|party|danc\w+|night)\b", title):
            return "social"
        if cat == "music" and genre == "electronic" and e["_time"].hour not in range(5, 21):
            return "dj"
        if genre == "classical":
            return "classical"
    if cat == "dance" and not _SOCIAL.search(title):
        return "dj" if re.search(r"(?i)\b(?:party|rave|disco|dj)\b", title) else "theater"   # a dance company on a stage
    return _BY_CATEGORY.get(cat, "meet")


def is_stop(e):
    """Something to go to on a night out, at a time and place we know."""
    from event_pages import _timed

    cat, title = (e.get("category") or "").lower(), e.get("name") or ""
    if cat in _NOT_CATEGORIES or e.get("film_only") or e.get("all_day") or e.get("_exhibition") or e.get("venue_unknown") or e.get("_venue_unknown"):
        return False
    return _timed(e) and not _NOT_A_STOP.search(title) and not _SECRET_PLACE.search(f"{e.get('venue') or ''} {e.get('address') or ''}")


def end_of(e, kind):
    """(minutes it runs, True when that's a guess)."""
    from event_pages import _end_time
    from template import trusted_end

    end = trusted_end(e) or _end_time(e)
    if end:
        mins = (end - e["_time"]).total_seconds() / 60
        # One hour exactly is what several calendars fill in by themselves, and half a day is opening hours
        if 45 <= mins <= 11 * 60 and not (mins == 60 and kind in ("theater", "music", "film", "dj", "party")):
            return round(mins), False
    guess = KINDS[kind][1]
    if kind == "jazz" and not _JAZZ_ROOMS.search(e.get("venue") or ""):
        guess = 120   # a bar with a band: nobody clears the room
    return guess, True


def price_of(e):
    """"Free", a price with a number in it, or "" (feeds also put "Live Band" and "Dance Class" there)."""
    from template import _is_event_free

    if _is_event_free(e):
        return "Free"
    p = re.sub(r"(\$\d+)\.00\b", r"\1", re.sub(r"\s+", " ", str(e.get("price") or "")).strip())
    return p if len(p) <= 24 and re.search(r"\d", p) else (re.findall(r"\$\d+(?:\.\d\d)?", p) or [""])[0]


def rank_of(e, kind):
    """event_rank's 0-100, with stand-in listings (a club's front page) and vague meetups marked down."""
    from dance_hub import _placeholder

    return max(0, min(100, e.get("_rank", 50) - (15 if _placeholder(e) else 0) - (15 if kind == "meet" else 0)))


def _on_roosevelt_island(lat, lng):
    """The map's areas put the island in with Lenox Hill: it is the strip along this line, about 1,000 feet wide."""
    return 40.7495 <= lat <= 40.773 and abs(lng + 73.9612 - (lat - 40.7497) * 0.883) < 0.002


_places = {}


def _place(pin):
    """(which side of the water, neighborhood): a straight line over the East River is not a walk."""
    import nyc_geo

    if pin not in _places:
        hood = nyc_geo.neighborhood_at(*pin) or ""
        side = 4 if _on_roosevelt_island(*pin) else {"manhattan": 0, "bronx": 1, "brooklyn": 2, "queens": 2, "staten_island": 3}.get(nyc_geo.borough_at(*pin), 5)
        _places[pin] = side, hood
    return _places[pin]


def midnight(night):
    from scrapers import EASTERN

    return datetime(night.year, night.month, night.day, tzinfo=EASTERN)


def row_of(e, slug):
    """What choosing needs to know about one event, or None when it isn't a stop on a night out."""
    from event_pages import _norm, _pin, act_name
    from template import sold_out_state
    from venue_pages import display_venue

    pin = _pin(e) if is_stop(e) else None
    if not pin:
        return None
    night = night_of(e["_time"])
    start = round((e["_time"].timestamp() - midnight(night).timestamp()) / 60)
    if not FIRST <= start <= LAST:
        return None
    kind = kind_of(e)
    length, guess = end_of(e, kind)
    venue = re.sub(r"\s*\((?:own calendar|new york|nyc|ny)\)\s*$", "", display_venue(e.get("venue") or e.get("_source_venue") or ""), flags=re.I)
    side, hood = _place(pin)
    name = (e.get("name") or "").strip()
    return {"e": e, "name": name, "venue": venue, "pin": pin, "side": side, "hood": hood, "start": start, "end": start + length, "guess": guess,
            "kind": kind, "open": KINDS[kind][2], "price": price_of(e), "rank": rank_of(e, kind), "slug": slug, "night": night,
            "soldout": bool(sold_out_state(e)), "nkey": _norm(name), "vkey": re.sub(r"^the ", "", _norm(venue)), "act": _norm(act_name(e))}


def walk(a, b):
    """Minutes on foot, or None across the water. Brooklyn and Queens meet on land, but Greenpoint to Long Island City
    is over the Pulaski Bridge, about twice the straight line."""
    from event_pages import _miles, _walk_min

    if a["side"] != b["side"]:
        return None
    hoods = sorted((a["hood"], b["hood"]))
    bridge = hoods[0].startswith("Greenpoint") and hoods[1].startswith("Long Island City")
    return _walk_min(_miles(a["pin"], b["pin"]) * (2 if bridge else 1))


def same(a, b):
    """One event listed twice, or two events in one place: neither is somewhere to go next."""
    from event_pages import _miles

    if a["slug"] == b["slug"] or a["nkey"] == b["nkey"] or a["vkey"] == b["vkey"] or a["pin"] == b["pin"] or (a["act"] and a["act"] == b["act"]):
        return True
    if _miles(a["pin"], b["pin"]) > SAME_PLACE:
        return False
    va, vb, na, nb = (set(x[k].split()) for k in ("vkey", "nkey") for x in (a, b))
    shared = len(na & nb)
    return va <= vb or vb <= va or (abs(a["start"] - b["start"]) <= 30 and shared >= 2 and shared >= 0.75 * min(len(na), len(nb)))


# What a kind of event is like after 9:30 PM, and before 7:30 PM
_LATE = {"dj": 10, "jazz": 12, "music": 8, "jam": 10, "party": 6, "karaoke": 6, "drag": 6, "comedy": 4, "social": 4, "trivia": -10, "film": -6,
         "theater": -6, "art": -8, "outing": -8, "food": -8, "games": -14, "market": -20, "meet": -20, "books": -20}
_EARLY = {"comedy": 4, "theater": 2, "art": 6, "books": 6, "food": 6, "trivia": 2, "jazz": 4, "music": 2, "film": 2, "classical": 6, "market": 4,
          "social": 2, "openmic": -2, "games": -6, "meet": -8, "dj": -10, "party": -8, "karaoke": -6}
_FAMILY = {"dj": "dance", "party": "dance", "social": "dance", "music": "band", "jazz": "band", "jam": "band", "classical": "band",
           "openmic": "mic", "karaoke": "mic", "comedy": "mic"}


def _step(a, b):
    """(walk, tight, score) for going from a to b, or None when b starts too soon, too late or too far away."""
    # You can leave a party when you like, but give it a while; a show you sit through to the end
    free = min(a["end"], a["start"] + SHORTEST) if a["open"] else a["end"]
    if not free + SETTLE < b["start"] <= a["end"] + SETTLE + MAX_WALK + MAX_WAIT:
        return None
    w = walk(a, b)
    if w is None or w > MAX_WALK or same(a, b):
        return None
    leave = max(free, min(a["end"], b["start"] - w - SETTLE)) if a["open"] else free
    wait = b["start"] - (leave + SETTLE + w)
    if not 0 <= wait <= MAX_WAIT:
        return None
    tight = a["guess"] and not a["open"] and not b["open"] and wait < TIGHT
    at, dinner = b["start"], wait >= 40 and 17.5 * 60 <= leave <= 21.5 * 60
    s = b["rank"] + (_LATE.get(b["kind"], 0) if at >= 21.5 * 60 else _EARLY.get(b["kind"], 0) if at < 19.5 * 60 else 0) + (0 if b["guess"] else 3)
    s -= 0.9 * w + max(0, at - 23.25 * 60) * 0.2 + max(0, wait - 45) * (0.15 if dinner else 0.4)
    s -= 12 if tight else 5 if wait < 10 and not a["open"] and not b["open"] else 0
    s -= 18 if a["kind"] == b["kind"] else 8 if _FAMILY.get(a["kind"], a["kind"]) == _FAMILY.get(b["kind"], b["kind"]) else 0
    return w, tight, s


def after(a, rows, keep=KEEP):
    """What starts after `a` a short walk away, best first: [(row, walk, tight)]. At most PER_KIND of a kind, one per place."""
    found = []
    for b in rows:
        step = None if b["soldout"] else _step(a, b)
        if step and step[2] >= GOOD:
            found.append((b, *step))
    found.sort(key=lambda x: (-x[3], x[0]["start"], x[0]["slug"]))
    out, kinds = [], defaultdict(int)
    for b, w, tight, _score in found:
        if kinds[b["kind"]] < PER_KIND and not any(same(b, x[0]) for x in out):
            kinds[b["kind"]] += 1
            out.append((b, w, tight))
            if len(out) == keep:
                break
    return out


def payload(night, follow):
    """The night as compact JSON. follow: [(row, after(row))]. Only events that follow another are listed."""
    events, index, chains = [], {}, defaultdict(list)
    for a, found in follow:
        steps = []
        for b, w, tight in found:
            key = b["slug"], b["start"]
            if key not in index:
                index[key] = len(events)
                events.append([b["name"], b["venue"], b["start"], KINDS[b["kind"]][0], b["price"], b["slug"]])
            steps.append([index[key], w, int(tight)])
        chains[a["slug"]].append([a["start"], a["end"], int(a["guess"]), int(a["open"]), steps])
    return {"midnight": int(midnight(night).timestamp()), "events": events, "after": chains}


def tag(dated, pages):
    """{night: payload}, with `_night` (when the last follow-up starts) set on every event that has one.
    pages: event_pages.event_page_index."""
    import event_rank

    if any("_rank" not in e for p in pages.values() for e in p["events"]):
        event_rank.tag(dated)
    nights = defaultdict(list)
    for slug, p in pages.items():
        for e in p["events"]:
            e.pop("_night", None)
            row = row_of(e, slug)
            if row:
                nights[row["night"]].append(row)
    out = {}
    for night, rows in sorted(nights.items()):
        rows.sort(key=lambda r: (r["start"], r["slug"]))
        follow = [(a, found) for a in rows if (found := after(a, rows))]
        for a, found in follow:
            a["e"]["_night"] = int(midnight(night).timestamp()) + 60 * max(b["start"] for b, _w, _t in found)
        if follow:
            out[night] = payload(night, follow)
    return out


def script():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "night_plan.js"), encoding="utf-8") as f:
        return f.read()


def write(base_dir, nights):
    """/night/: the script and a file per night. Files from an earlier build go."""
    root = os.path.join(base_dir, FOLDER)
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)
    files = {"night.js": script()}
    files.update((f"{night.isoformat()}.json", json.dumps(data, ensure_ascii=False, separators=(",", ":"))) for night, data in nights.items())
    for name, text in files.items():
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            f.write(text)
    return [os.path.join(root, name) for name in files]
