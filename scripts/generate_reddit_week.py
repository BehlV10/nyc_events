#!/usr/bin/env python3
"""Draft a weekly NYC post: things to do Monday–Sunday across the five boroughs, or the
Monday–Thursday and Friday–Sunday editions (each day broken down by borough, like Boston's).

Day-by-day headliners as "Title @ Venue @ Time", a one-line blurb on the notable ones, an "all
week" section for runs, plus free picks, kids & family, ways to meet people, prices and
neighborhoods. Ported from boston_events. scripts/generate_reddit_roundup.py is the weekend version.

Built from the site's merged, deduplicated events, so times and prices match the site.

    python3 scripts/generate_reddit_week.py              # next Monday–Sunday
    python3 scripts/generate_reddit_week.py 2026-11-09   # the week starting that Monday
    python3 scripts/generate_reddit_week.py --weekday    # Mon–Thu (from Friday on, next week's)
    python3 scripts/generate_reddit_week.py --weekend    # the coming Fri–Sun
    python3 scripts/generate_reddit_week.py --weekend 2026-11-27

Writes reddit/week-of-YYYY-MM-DD.md (or weekday-/weekend-roundup-YYYY-MM-DD.md) (title in the first line) and lists the headliners that
have no blurb yet; write a blurb for each by hand, then read the post through and check
the subreddit's self-promotion rules before posting. Picks are automatic.
"""
import copy
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from html import unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from seo import page_url  # noqa: E402
from template import (  # noqa: E402
    CITY_LABELS, EASTERN, _event_city, _get_event_highlight, _is_event_free, _load_highlights,
    compute_recurring, group_by_date, recurring_key, sold_out_state,
)
from scrapers import TECH_EVENT_RE, category_bucket  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

BOROUGHS = ("manhattan", "brooklyn", "queens", "bronx", "staten_island")
PER_DAY = 12
RUN_PICKS = 10
FREE_PICKS = 12
KIDS_PICKS = 10
SOCIAL_PICKS = 8
PER_VENUE_WEEK = 2
# Weekday and weekend editions: each day broken down by borough, like Boston's city sections
EDITION_DAYS = {"week": 7, "weekday": 4, "weekend": 3}
BOROUGH_CAPS = {"manhattan": 7, "brooklyn": 5, "queens": 3, "bronx": 2, "staten_island": 2}
BOROUGH_HEADINGS = {"manhattan": "🗽 MANHATTAN", "brooklyn": "🌉 BROOKLYN", "queens": "🚇 QUEENS",
                    "bronx": "⚾ THE BRONX", "staten_island": "⛴️ STATEN ISLAND"}
SKIP_BUCKETS = {"Classes & Services", "Deals & Specials", "Tech & Startups"}
STAGE = "Theater"

# The places that weekly list leans on: arenas, theaters, the big rock clubs, comedy clubs,
# museums. Their shows are what most readers are scanning for.
MAJOR_VENUES = (
    "madison square garden", "barclays center", "radio city", "beacon theatre", "kings theatre", "apollo theater",
    "carnegie hall", "lincoln center", "david geffen hall", "metropolitan opera", "brooklyn academy", "bam ",
    "terminal 5", "webster hall", "brooklyn steel", "brooklyn paramount", "irving plaza", "bowery ballroom",
    "music hall of williamsburg", "knockdown center", "elsewhere", "forest hills stadium", "the town hall", "sony hall",
    "le poisson rouge", "blue note", "village vanguard", "birdland", "city winery", "joe's pub", "bell house",
    "comedy cellar", "gotham comedy", "new york comedy club", "the stand", "caroline's",
    "yankee stadium", "citi field", "ubs arena", "prudential center", "the shed", "park avenue armory",
    "whitney museum", "guggenheim", "museum of the moving image", "film forum", "metrograph", "bryant park",
)
# Big-name signal for the list's top slots
MUSEUM_NIGHT_RE = re.compile(r"(?i)\b(?:after dark|late nites?|at night|third thursday|first friday|night at the)\b")

SOCIAL_SOURCES = ("luma", "partiful", "meetup", "heylo", "skip the small talk", "make friends")
# Keyword feeds find plenty of day trips and hikes well outside the city
OUT_OF_TOWN_RE = re.compile(r"(?i)\b(?:day trip|bus trip|weekend trip|getaway|upstate)\b")
SKIP_TITLE_RE = re.compile(
    r"(?i)\b(?:class|classes|course|workshop|intro to|bootcamp|training|certification|summit|"
    r"conference|strategy|leadership|founders?|investors?|webinar|yoga|early bird|field trips?|"
    r"pre-?show|q&a ticket|vip|parking|upgrade|recital|seminar|prep|students?|member morning|"
    r"members? only|camp|courtyard & historic|general admission|vision board(?:ing)?|"
    r"preliminary round|contest round|semifinal|figure drawing)\b")
# Listings that aren't an outing: store sales, stadium and arena tours, open mics and open decks,
# restaurant promos, door times, and campus-only or clinic sessions
NOT_AN_OUTING_RE = re.compile(
    r"(?i)\b(?:sale|open mics?|open decks|check[- ]in|bottle (?:packages|specials)|hookah|ayce|bar vibe|classic tour|"
    r"glimpse of greatness|(?:stadium|center|arena) tours?|alumni|finals week|study sessions|resed|"
    r"senior|grisly pear|min\.? to perform|show up,? go up|sign-?up list|midnight breakfast|monday mania|"
    r"scene presentations|scene study|\d-day ticket|\d+% discount|teen parents|in-person only|"
    r"zumba|fitness|interval walking|cardio|body in motion|ballet programming|info session|blood drive)\b")
# A club's standing nightly show with no performers named ("New York Comedy Club Presents",
# "Stand Up Comedy In The Heart Of NYC", "Comedy Cellar Showcase")
GENERIC_SHOW_RE = re.compile(
    r"(?i)^[^:,&]*\b(?:presents|showcase|comedy club|comedy(?: show tickets)?(?: in [\w .]+)?|comedy)[.!]?$")
NAMED_ACTS_RE = re.compile(r"(?i)\b(?:w/|with|ft\.?|feat\.?|featuring|starring)\b")
# Meetup and Eventbrite pins land suburbs in a borough; these are outside the five boroughs
OUTSIDE_NYC_RE = re.compile(
    r"(?i)\b(?:long island|new hyde park|seaford|hicksville|jericho|garden city|mineola|great neck|"
    r"yonkers|white plains|hoboken|jersey city|montclair|westchester|nassau)\b|,\s*NJ\b")
NOT_PUBLIC_VENUE_RE = re.compile(r"(?i)neighborhood health action center")


def _week_start(arg):
    if arg:
        d = date.fromisoformat(arg)
        return d - timedelta(days=d.weekday())
    today = datetime.now(EASTERN).date()
    return today + timedelta(days=(7 - today.weekday()) or 7)  # next Monday


def _edition_start(edition, arg=None, today=None):
    """First day of the edition: Monday for week/weekday, Friday for weekend. The weekday edition
    is this week's Mon–Thu until Thursday, then next week's; the weekend one is the coming Fri–Sun
    (this one while it's still on)."""
    if edition == "week":
        return _week_start(arg)
    d = date.fromisoformat(arg) if arg else (today or datetime.now(EASTERN).date())
    monday = d - timedelta(days=d.weekday())
    if edition == "weekday":
        return monday + timedelta(days=7) if not arg and d.weekday() >= 4 else monday
    return monday + timedelta(days=4)


def _clean_title(name):
    t = re.sub(r"\s+", " ", unescape(name or "")).strip()
    t = re.sub(r"^(?:The )?Bowery Presents:?\s+", "", t)
    t = re.sub(r"\s+[-–]\s+(?:New York|Brooklyn)\b.*$", "", t)
    return t if len(t) <= 80 else t[:77].rstrip() + "…"


def _link(text, url):
    text = text.replace("[", "(").replace("]", ")")
    if not url or not url.startswith("http"):
        return f"**{text}**"
    return f"**[{text}]({url.replace(')', '%29').replace(' ', '%20')})**"


def _price(e):
    if _is_event_free(e):
        return "Free"
    p = str(e.get("price") or "").strip()
    if not p or re.fullmatch(r"\$?0(?:\.00)?", p) or len(p) > 20 or not re.search(r"\d", p):
        return ""  # "Check link", "Tickets", "TBA"
    return re.sub(r"\.00\b", "", p)


def _time(e):
    t = e["_time"]
    return "" if (t.hour, t.minute) == (0, 0) else t.strftime("%-I:%M%p").replace(":00", "")


def _venue(e):
    v = re.sub(r"\s+", " ", e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s+presented by .*$", "", v, flags=re.I)
    v = re.sub(r"\s*\((?:New York|Brooklyn|Queens|Bronx|Manhattan|Staten Island)(?:, NY)?(?:[, ]+\d{5})?\)$", "", v, flags=re.I)
    v = re.sub(r",\s*(?:New York|Brooklyn|Queens),? NY.*$", "", v)
    return v


def _area(e):
    """Neighborhood from this venue's own pin, else the borough."""
    venue = _venue(e)
    g = resolve_event_geo(e)
    city = _event_city(e.get("venue"), e.get("_source_venue"), geo=g, event=e)
    area = (g or {}).get("neighborhood") or CITY_LABELS.get(city, "")
    return "" if not area or area in ("Citywide / Location TBA", "Outside NYC") or area.lower() in venue.lower() else area


def _line(e, day_prefix=False, when=None):
    """* **[Title](url)** @ Venue @ 7PM · $25 · Harvard Sq
         Blurb."""
    head = f"{e['_time'].strftime('%a')} · " if day_prefix else ""
    parts = [f"{head}{_link(_clean_title(e['name']), e.get('url'))} @ {_venue(e)}"]
    t = when if when is not None else _time(e)
    if t:
        parts[0] += f" @ {t}"
    extra = [x for x in (_price(e), _area(e)) if x]
    s = "* " + parts[0] + (" · " + " · ".join(extra) if extra else "")
    note = (e.get("_highlight") or {}).get("note")
    if note:
        s += f"  \n  {note}"
    return s


def _borough(e):
    return _event_city(e.get("venue"), e.get("_source_venue"), geo=resolve_event_geo(e), event=e)


def _in_area(e):
    return _borough(e) in BOROUGHS


def _is_kids(e):
    """The site's own classification. Matching on words here picks up "Big Ass Kids" and "Baby
    Shoes Comedy Show"."""
    return e.get("category") == "family" and not re.search(r"(?i)\badults?\b", e.get("name") or "")


def _is_library(e):
    return "library" in f"{e.get('venue')} {e.get('_source_venue')}".lower()


def _is_social(e):
    src = (e.get("_source_venue") or "").lower()
    return any(k in src for k in SOCIAL_SOURCES)


def _is_major(e):
    blob = f"{e.get('venue')} {e.get('_source_venue')}".lower()
    return any(v in blob for v in MAJOR_VENUES)


def build(week_start, edition="week"):
    """(title, body, needs_blurb) for the week from week_start, or the "weekday" (Mon–Thu) or
    "weekend" (Fri–Sun, week_start = the Friday) edition."""
    with open(os.path.join(ROOT, "events.json"), encoding="utf-8") as f:
        venues = json.load(f)["venues"]
    dated, _, _ = group_by_date(copy.deepcopy(venues))
    dated = [(d.date() if isinstance(d, datetime) else d, evs) for d, evs in dated]
    recurring = compute_recurring(dated)
    highlights = _load_highlights()
    short = edition != "week"
    week = [week_start + timedelta(days=i) for i in range(EDITION_DAYS[edition])]
    by_day = {d: evs for d, evs in dated if d in week}
    total = sum(len(v) for v in by_day.values())

    def is_recurring(e):
        return recurring_key(e) in recurring

    # Sold-out shows and full RSVPs aren't worth recommending.
    by_day = {d: [e for e in evs if not sold_out_state(e, is_recurring(e))] for d, evs in by_day.items()}

    # Group each show's nights: 3+ nights is a run ("All week"), otherwise list it on its first night
    runs = defaultdict(list)
    for d in week:
        for e in by_day.get(d, []):
            key = re.sub(r"\s+[-–]\s+new york\b.*$", "", e["name"].lower())   # "Hadestown - New York"
            runs[(re.sub(r"\W+", " ", key).strip(), _venue(e).lower())].append(e)

    def base_title(e):
        t = re.sub(r"\s*\((?:moved|rescheduled)[^)]*\)", "", _clean_title(e["name"]), flags=re.I)
        return re.sub(r"\W+", " ", t.lower().strip(' "“”')).strip()

    moved = {base_title(e) for evs in runs.values() for e in evs if re.search(r"(?i)\((?:moved|rescheduled)", e["name"])}
    seen_titles = set()
    pool, run_pool = [], []
    for evs in sorted(runs.values(), key=lambda evs: not re.search(r"(?i)\(moved|\(rescheduled", evs[0]["name"])):
        bt = (base_title(evs[0]), evs[0]["_time"].date())
        if bt in seen_titles or (bt[0] in moved and not re.search(r"(?i)\((?:moved|rescheduled)", evs[0]["name"])):
            continue
        seen_titles.add(bt)
        e = evs[0]
        nights = sorted({x["_time"].date() for x in evs})
        e["_nights"] = nights
        bucket = category_bucket(e.get("category"))
        if bucket in SKIP_BUCKETS:
            continue
        e["_bucket"] = bucket
        # Automatic picks' notes are scoring reasons ("listed on 4 calendars"), not blurbs
        hl = _get_event_highlight(e, highlights)
        e["_highlight"] = None if (hl or {}).get("auto") else hl
        t = e["_time"]
        blob = f"{e['name']} {e.get('venue') or ''} {e.get('_source_venue') or ''} {e.get('address') or ''}"
        if (OUTSIDE_NYC_RE.search(blob) or NOT_AN_OUTING_RE.search(e["name"]) or NOT_PUBLIC_VENUE_RE.search(blob)
                or NOT_AN_OUTING_RE.search((e.get("description") or "")[:300])
                or (GENERIC_SHOW_RE.search(_clean_title(e["name"])) and not NAMED_ACTS_RE.search(e["name"]))
                or _clean_title(e["name"]).lower() == _venue(e).lower()):   # "Q.E.D. Astoria" @ Q.E.D. Astoria
            continue
        if not e["_highlight"]:
            if SKIP_TITLE_RE.search(e["name"]) or TECH_EVENT_RE.search(e["name"]) or OUT_OF_TOWN_RE.search(e["name"]):
                continue
            if "rsvp for address" in (e.get("venue") or "").lower() or e.get("_venue_unknown"):
                continue
            if (t.hour, t.minute) != (0, 0) and t.hour < 7:
                continue
            m = re.search(r"\$(\d+)", str(e.get("price") or ""))
            if m and int(m.group(1)) > 100 and bucket not in ("Music & nightlife", STAGE):
                continue
        e["_kids"] = _is_kids(e)
        if not _in_area(e):
            continue
        if len(nights) >= 3 and bucket in (STAGE, "Arts & culture") and not is_recurring(e):
            run_pool.append(e)
        else:
            pool.append(e)

    def score(e):
        s = 0
        if e.get("_highlight"):
            s += 60
        if _is_major(e):
            s += 40
        if MUSEUM_NIGHT_RE.search(e["name"]):
            s += 25
        if not is_recurring(e):
            s += 20
        if _is_social(e):
            s -= 30          # meetups get their own section
        src = (e.get("_source_venue") or "").lower()
        if src not in ("ticketmaster nyc", "seatgeek nyc", "donyc citywide") and not src.startswith(("eventbrite", "allevents")):
            s += 5
        s += 2 * min(len(e.get("_alt_sources") or []), 3)   # listed by several sources: more notable
        if not _time(e):
            s -= 15
        return s

    pool.sort(key=lambda e: (-score(e), e["_time"]))
    run_pool.sort(key=lambda e: (-score(e), e["_time"]))
    used, venue_count = set(), Counter()

    def take(e):
        used.add(id(e))
        venue_count[_venue(e).lower()] += 1

    def ok_venue(e, cap=PER_VENUE_WEEK):
        return venue_count[_venue(e).lower()] < cap

    runs_pick = []
    for e in run_pool:
        if len(runs_pick) < RUN_PICKS and ok_venue(e):
            runs_pick.append(e); take(e)

    kids = sorted((e for e in pool if e["_kids"]), key=lambda e: (_is_library(e), -score(e), e["_time"]))
    kids_pick, n_lib = [], 0
    for e in kids:
        if len(kids_pick) < KIDS_PICKS and ok_venue(e) and not (_is_library(e) and n_lib >= 3):
            kids_pick.append(e); take(e); n_lib += _is_library(e)

    social_pick = []
    for e in pool:
        if len(social_pick) >= SOCIAL_PICKS:
            break
        if id(e) not in used and _is_social(e) and not e["_kids"] and ok_venue(e, 1):
            social_pick.append(e); take(e)

    days = {}
    for d in week:
        picks, per_bucket, per_borough = [], Counter(), Counter()
        for e in pool:
            if len(picks) >= (sum(BOROUGH_CAPS.values()) if short else PER_DAY):
                break
            if e["_time"].date() != d or id(e) in used or _is_library(e) or e["_kids"] or _is_social(e):
                continue
            cap = (7 if short else 5) if e["_bucket"] == "Music & nightlife" else (4 if short else 3)
            if per_bucket[e["_bucket"]] >= cap or not ok_venue(e):
                continue
            if short and per_borough[_borough(e)] >= BOROUGH_CAPS.get(_borough(e), 0):
                continue
            picks.append(e); take(e); per_bucket[e["_bucket"]] += 1; per_borough[_borough(e)] += 1
        days[d] = sorted(picks, key=lambda e: e["_time"])

    free_pick, free_kind = [], Counter()
    for e in pool:
        if len(free_pick) >= FREE_PICKS:
            break
        if id(e) in used or not _is_event_free(e) or _is_library(e) or e["_kids"] or is_recurring(e):
            continue
        kind = "trivia" if re.search(r"(?i)trivia|bingo", e["name"]) else e["_bucket"]
        if ok_venue(e) and free_kind[kind] < (1 if kind == "trivia" else 4):
            free_pick.append(e); take(e); free_kind[kind] += 1

    end = week[-1]
    span = f"{week_start.strftime('%b %-d')}–{end.strftime('%-d') if end.month == week_start.month else end.strftime('%b %-d')}"
    when = {"week": "this week", "weekday": "Monday to Thursday", "weekend": "this weekend"}[edition]
    period = "weekend" if edition == "weekend" else "week"
    title = f"Things to do in NYC {when} ({span}): concerts, comedy, free stuff, kids & more"

    def nights_label(e):
        ds = e["_nights"]
        return f"{ds[0].strftime('%a')}–{ds[-1].strftime('%a')}" if len(ds) > 1 else ds[0].strftime("%a")

    span_words = f"{week_start.strftime('%A %b %-d')} through {end.strftime('%A %b %-d')}"
    out = [
        f"Hi New York! Here's what's on **{span_words}** across the five boroughs"
        + (", day by day and broken down by borough" if short else "")
        + ": the big shows, plus free stuff, kids' events and ways to meet people. Please add anything I missed below!",
        "",
    ]
    for d in week:
        if not days[d]:
            continue
        if short:
            out += [f"## 📅 {d.strftime('%A').upper()}, {d.strftime('%b %-d').upper()}", ""]
            for b in BOROUGHS:
                here = [e for e in days[d] if _borough(e) == b]
                if here:
                    out += [f"### {BOROUGH_HEADINGS[b]}"] + [_line(e) for e in here] + [""]
        else:
            out += [f"**{d.strftime('%A').upper()}, {d.strftime('%b %-d').upper()}**", ""]
            out += [_line(e) for e in days[d]]
            out.append("")
    if runs_pick:
        out += [f"**🎭 RUNNING ALL {period.upper()}**", ""]
        out += [_line(e, when=nights_label(e)) for e in sorted(runs_pick, key=lambda e: e["_time"])]
        out.append("")
    if free_pick:
        out += [f"**🆓 FREE THIS {period.upper()}**", ""]
        out += [_line(e, day_prefix=True) for e in sorted(free_pick, key=lambda e: e["_time"])]
        out.append("")
    if kids_pick:
        out += ["**👶 KIDS & FAMILIES**", ""]
        out += [_line(e, day_prefix=True) for e in sorted(kids_pick, key=lambda e: e["_time"])]
        out += ["", f"Story times, playgroups & more: [kids & family calendar]({page_url('kids-family-events-nyc/')})", ""]
    if social_pick:
        out += ["**🤝 MEET PEOPLE**", ""]
        out += [_line(e, day_prefix=True) for e in sorted(social_pick, key=lambda e: e["_time"])]
        out.append("")
    shown = len(used)
    out += [
        "---",
        "",
        f"That's {shown} of the {total:,} events on this {period}. Everything else is searchable by "
        f"borough, neighborhood, free or kids at **[NYC Fun Events]({page_url('')})** "
        f"(independent and ad-free; it pulls from 1,000 venue and community calendars and is updated twice a day).",
    ]
    body = "\n".join(out) + "\n"
    needs_blurb = [e for d in week for e in days[d] if _is_major(e) and not e.get("_highlight")]
    return title, body, needs_blurb


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    edition = "weekday" if "--weekday" in sys.argv else "weekend" if "--weekend" in sys.argv else "week"
    week_start = _edition_start(edition, args[0] if args else None)
    title, body, needs_blurb = build(week_start, edition)
    out_dir = os.path.join(ROOT, "reddit")
    os.makedirs(out_dir, exist_ok=True)
    name = f"week-of-{week_start.isoformat()}" if edition == "week" else f"{edition}-roundup-{week_start.isoformat()}"
    path = os.path.join(out_dir, f"{name}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"<!-- Title: {title} -->\n\n{body}")
    print(f"Title: {title}")
    print(f"Body:  {path} ({len(body):,} characters; Reddit allows 40,000)")

    # The same post, as the body of the weekly email (email/<name>.html)
    from reddit_to_email import report as write_email_version
    write_email_version(path)
    if needs_blurb:
        print(f"\n{len(needs_blurb)} headliners have no blurb yet (add to highlights.json and rerun):")
        for e in needs_blurb:
            print(f"  {e['_time'].strftime('%a %m-%d')}  {_clean_title(e['name'])} @ {_venue(e)}")


if __name__ == "__main__":
    main()
