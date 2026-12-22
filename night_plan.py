"""PROTOTYPE, not wired into the site build: the data behind "Make a night of it".

One small file per night, /plan/<night>.json, holding every listing someone could walk into that evening. night_plan.js
chains them: a first stop, a main one and a late one, each a short walk from the last, with time to get there.

    from an event          "Make a night of it" on the details panel and the event page: what's on afterward
    from a neighborhood    pick a place and a start time ("Plan my night")

The event pages already list what's near an event before and after it (event_pages.Around.that_night), closest first and
each on its own. This keeps that class's rows and pins, and adds what a chain needs: when each stop ends (known or a
stated guess), whether you can walk in late, and how good the pick is (event_rank).

Times are minutes after midnight on the night's own date in New York, so 1:30 AM is 1530 and no page needs a time zone.
"""
import json
import os
import re
from datetime import timedelta

from dance_hub import night_of   # a start before 5 AM belongs to the night before

FIRST, LAST = 16 * 60, 28 * 60          # starts from 4 PM to 4 AM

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
                "community": "meet", "lgbtq": "party", "experiences": "art"}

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
    cat, title = (e.get("category") or "").lower(), e.get("name") or ""
    if cat in _NOT_CATEGORIES or e.get("film_only") or e.get("all_day") or e.get("_exhibition") or e.get("venue_unknown") or e.get("_venue_unknown"):
        return False
    return not _NOT_A_STOP.search(title) and not _SECRET_PLACE.search(f"{e.get('venue') or ''} {e.get('address') or ''}")


def minutes(t, night):
    """Minutes after midnight on `night`, as the clock on the wall reads."""
    return (t.date() - night).days * 1440 + t.hour * 60 + t.minute


def end_of(e, kind):
    """(minutes it runs, True when that's a guess)."""
    from template import trusted_end
    import event_pages

    end = trusted_end(e) or event_pages._end_time(e)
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


def side_of(pin, hood):
    """Which side of the water a place is on: a straight line over the East River is not a walk."""
    import nyc_geo

    if hood == "Roosevelt Island":
        return 4
    return {"manhattan": 0, "bronx": 1, "brooklyn": 2, "queens": 2, "staten_island": 3}.get(nyc_geo.borough_at(*pin), 5)


def rows_for(pages, night, around=None):
    """The night's stops, earliest first: one dict per event with a page."""
    import event_pages
    import nyc_geo

    around = around or event_pages.Around(pages)
    out = []
    for day in (night, night + timedelta(days=1)):
        for r in around.by_day.get(day, ()):
            e = r["e"]
            if not r["timed"] or night_of(e["_time"]) != night or not r["pin"] or not is_stop(e):
                continue
            start = minutes(e["_time"], night)
            if not FIRST <= start <= LAST:
                continue
            kind = kind_of(e)
            length, guess = end_of(e, kind)
            venue = re.sub(r"\s*\((?:own calendar|new york|nyc|ny)\)\s*$", "", r["venue"], flags=re.I)
            out.append({"name": r["name"], "venue": venue, "pin": r["pin"], "start": start, "end": start + length, "guess": guess,
                        "kind": kind, "price": price_of(e), "rank": rank_of(e, kind), "slug": r["slug"], "url": e.get("url") or "",
                        "hood": nyc_geo.neighborhood_at(*r["pin"]) or (e.get("neighborhood") or "")})
    out.sort(key=lambda r: (r["start"], r["venue"], r["name"]))
    return out


def payload(rows, night):
    """The night as compact JSON: venues once, then one short list per event."""
    venues, idx, events, kinds = [], {}, [], list(KINDS)
    for r in rows:
        key = (r["venue"].lower(), r["pin"])
        if key not in idx:
            idx[key] = len(venues)
            venues.append([r["venue"], round(r["pin"][0], 5), round(r["pin"][1], 5), r["hood"], side_of(r["pin"], r["hood"])])
        events.append([r["name"], idx[key], r["start"], r["end"], int(r["guess"]), kinds.index(r["kind"]), r["price"], r["rank"], r["slug"], r["url"]])
    return {"night": night.isoformat(), "kinds": [[k, v[0], int(v[2])] for k, v in KINDS.items()], "venues": venues, "events": events}


def dumps(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


# --- Looks ---------------------------------------------------------------------------------------------------
# Uses the site's own colors (--bg, --card, --fg, --muted, --accent, --border), so it fits the panel, the event pages and a page of its own.
CSS = r"""
  .np ol, .np ul { list-style:none; margin:0; padding:0; }
  .np h4 { margin:0; font-size:16px; line-height:1.3; overflow-wrap:anywhere; }
  .np p { margin:2px 0 0; }
  .np h4 a { color:inherit; text-decoration:none; } .np h4 a:hover { color:var(--accent); text-decoration:underline; }
  .np-t { font-weight:700; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .np-stop { display:grid; grid-template-columns:76px minmax(0,1fr); gap:0 12px; padding:14px 14px 14px 0; border-top:1px solid var(--border); }
  .np-stop > .np-t { padding-top:1px; }
  .np-stop p, .np-empty { font-size:14px; color:var(--muted); }
  .np .np-end { font-size:13px; color:var(--muted); }
  li.np-end { padding-bottom:12px; }
  .np-leg { margin-left:88px; padding:8px 0 10px 14px; border-left:2px dotted var(--accent); font-size:13px; font-weight:600; color:var(--fg); }
  .np-leg + .np-stop, .np > ol > .np-stop:first-child { border-top:0; }
  .np-stop:has(+ .np-leg) { padding-bottom:10px; }
  .np-acts { display:flex; gap:8px; margin-top:8px; }
  .np-btn { display:inline-flex; align-items:center; justify-content:center; min-height:44px; padding:0 14px; border:1px solid var(--border); border-radius:10px; background:none;
    color:var(--fg); font:inherit; font-size:14px; font-weight:600; cursor:pointer; text-decoration:none; }
  .np-btn:hover, .np-btn[aria-expanded="true"] { border-color:var(--accent); }
  .np-add { padding:0 0 12px; }
  .np-more { padding-top:14px; border-top:1px solid var(--border); }
  .np-more > h4 { font-size:14px; color:var(--muted); margin-bottom:4px; }
  .np-picks button { display:grid; grid-template-columns:76px minmax(0,1fr); gap:12px; width:100%; min-height:44px; padding:11px 0; border:0; border-top:1px solid var(--border); background:none;
    color:var(--fg); font:inherit; font-size:15px; text-align:left; cursor:pointer; }
  .np-picks li:first-child button { border-top:0; }
  .np-picks button:hover b { color:var(--accent); }
  .np-picks b, .np-picks small { display:block; overflow-wrap:anywhere; } .np-picks small { font-size:13px; color:var(--muted); }
  .np-stop .np-picks { margin-top:8px; } .np-stop .np-picks button { grid-template-columns:70px minmax(0,1fr); }
  .np-foot { display:flex; flex-wrap:wrap; gap:8px; margin-top:16px; }
  .np-main { background:var(--accent); border-color:var(--accent); color:#0c0e14; } [data-theme="light"] .np-main { color:#fff; }
  .np .np-check { font-size:13px; color:var(--muted); margin-top:10px; }
  .np-text { width:100%; margin-top:10px; padding:10px; border:1px solid var(--border); border-radius:10px; background:var(--bg); color:var(--fg); font:13px/1.5 inherit; }
"""


def _read(name):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as f:
        return f.read()


def demo_page(nights):
    """Both ways in, on a few saved nights, as one file with nothing to load."""
    import event_panel

    page = _read("night_plan_demo.html")
    for key, val in (("/*PANEL_CSS*/", event_panel.CSS), ("/*PLAN_CSS*/", CSS), ("/*ENGINE*/", _read("night_plan.js")), ("/*UI*/", _read("night_plan_ui.js")),
                     ("/*PANEL_JS*/", event_panel.script()), ("/*NIGHTS*/[]", dumps(nights))):
        page = page.replace(key, val)
    return page
