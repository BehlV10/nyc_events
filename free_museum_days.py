"""/free-museum-days/: free and pay-what-you-wish museum hours, by date and by who gets in.
NYC at /free-museum-days/, SF Bay Area at /sanfrancisco/free-museum-days/ (CITIES below).

Rules live in free_museum_days.json / sf_free_museum_days.json (hand-maintained, each checked on the
museum's own page).
The page expands them into dated entries for the rest of this month and all of next month, and
lists the "any day, if you qualify" deals (state residents, kids, students, library card, EBT,
military) underneath. Chips filter both by who the visitor is.
"""
import calendar
import json
import os
from datetime import date, timedelta
from html import escape

import hub_theme

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "free_museum_days.json")
SLUG = "free-museum-days"

# (key, chip label, badge label). Order is the chip order on the page.
NYC_AUDIENCES = (
    ("everyone", "No ID needed", "Everyone"),
    ("nyc", "NYC residents", "NYC residents"),
    ("nys", "NY State residents", "NY State residents"),
    ("students", "Students & under 25", "Students"),
    ("kids", "Kids & teens", "Kids"),
    ("library", "Library card", "Library card"),
    ("bofa", "Bank of America", "Bank of America cardholders"),
    ("ebt", "SNAP / EBT", "SNAP/EBT"),
    ("military", "Military", "Military"),
)
SF_AUDIENCES = (
    ("everyone", "No ID needed", "Everyone"),
    ("sf", "SF residents", "SF residents"),
    ("bay", "Bay Area residents", "Bay Area residents"),
    ("students", "Students & teachers", "Students & teachers"),
    ("kids", "Kids & teens", "Kids"),
    ("library", "Library card", "Library card"),
    ("bofa", "Bank of America", "Bank of America cardholders"),
    ("ebt", "SNAP / EBT / Medi-Cal", "SNAP/EBT"),
    ("military", "Military", "Military"),
)
# Per city: data file, wording, chips, and which wider groups a chip also shows (an NYC resident is a
# New York State resident; an SF resident lives in the Bay Area). Everyone's entries show under every chip.
CITIES = {
    "nyc": {
        "file": DATA_FILE, "place": "NYC", "place_long": "New York", "audiences": NYC_AUDIENCES,
        "includes": {"nyc": ("nyc", "nys")},
        "needs": "a New York address, a student ID, a library card, an EBT card or a Bank of America card",
        "more": 'See <a href="../free/">free events in NYC</a> and our <a href="../things-to-do/#deals">visitor\'s guide to cheap tickets</a>.',
    },
    "sf": {
        "file": os.path.join(HERE, "sf_free_museum_days.json"), "place": "San Francisco & the Bay Area",
        "place_long": "San Francisco and the Bay Area", "audiences": SF_AUDIENCES,
        "includes": {"sf": ("sf", "bay")},
        "needs": "a Bay Area address, a library card, an EBT or Medi-Cal card or a Bank of America card",
        "more": 'See <a href="../free/">free events in the Bay Area</a>.',
    },
}
AUDIENCES = NYC_AUDIENCES            # kept for callers that predate SF
AUDIENCE_LABEL = {k: badge for k, _, badge in AUDIENCES}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ALWAYS_CLOSED = ("12-25",)           # default; a data file's "always_closed" replaces it, a museum's "open_on" overrides
INCLUDES = CITIES["nyc"]["includes"]
STALE_DAYS = 90                      # scripts/check_free_museum_days.py flags rules older than this


def load(path=None, city="nyc"):
    with open(path or CITIES[city]["file"], encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("_city", city)
    return data


def _cfg(data):
    return CITIES[data.get("_city", "nyc")]


def _nth_weekday(year, month, nth, weekday):
    """The nth (1-based) given weekday of a month, or None when the month has fewer; nth -1 is the last."""
    if nth == -1:
        last = date(year, month, calendar.monthrange(year, month)[1])
        return last - timedelta(days=(last.weekday() - weekday) % 7)
    first = date(year, month, 1)
    d = first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))
    return d if d.month == month else None


def _months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def rule_dates(when, start, end):
    """Every date from start to end (inclusive) a 'when' rule falls on."""
    kind = when.get("type")
    out = []
    if kind == "weekly":
        days = {WEEKDAYS.index(d) for d in when["days"]}
        months = set(when.get("months") or range(1, 13))
        d = start
        while d <= end:
            if d.weekday() in days and d.month in months:
                out.append(d)
            d += timedelta(days=1)
    elif kind == "monthly":
        skip = set(when.get("except_months") or ())
        for y, m in _months(start, end):
            if m in skip:
                continue
            nths = when["nth"] if isinstance(when["nth"], list) else [when["nth"]]   # [1, 2]: first two
            out += [d for d in (_nth_weekday(y, m, n, WEEKDAYS.index(when["day"])) for n in nths) if d]
    elif kind == "dates":
        out = [date.fromisoformat(s) for s in when["dates"]]
    elif kind == "first_full_weekend":   # the first Saturday always has its Sunday in the same month
        for y, m in _months(start, end):
            sat = _nth_weekday(y, m, 1, 5)
            out += [sat, sat + timedelta(days=1)]
    return sorted(d for d in out if start <= d <= end)


BOROUGHS = ("Manhattan", "Brooklyn", "Queens", "The Bronx", "Staten Island")


def _closed_check(data, m):
    """A function telling whether museum m is closed on a date (its own closures, closed ranges, always-closed days)."""
    always = set(data.get("always_closed", ALWAYS_CLOSED))
    closed = set(m.get("closed") or ())
    for a, b in m.get("closed_ranges") or ():   # e.g. a garden's annual maintenance weeks
        d = date.fromisoformat(a)
        while d <= date.fromisoformat(b):
            closed.add(d.isoformat())
            d += timedelta(days=1)
    open_on = set(m.get("open_on") or ())
    return lambda d: d.isoformat() in closed or (f"{d:%m-%d}" in always and d.isoformat() not in open_on)


def occurrences(data, start, end):
    """Dated entries, sorted by day then time of day: free nights, monthly free days, Museums on Us."""
    out = []
    for m in data["museums"]:
        is_closed = _closed_check(data, m)
        for p in m["programs"]:
            if p["when"]["type"] == "anytime":
                continue
            for d in rule_dates(p["when"], start, end):
                if is_closed(d):
                    continue
                out.append({"date": d, "museum": m["name"], "area": m.get("area", ""), "borough": m.get("borough", ""),
                            "url": p.get("url") or m["url"], "name": p["name"], "kind": p["kind"],
                            "who": p["who"], "time": (p.get("times") or {}).get(d.isoformat(), p.get("time", "")),
                            "book": p.get("book", ""), "detail": p.get("detail", "")})
    for prog in data.get("programs", []):
        if not prog.get("when"):
            continue
        for d in rule_dates(prog["when"], start, end):
            out.append({"date": d, "museum": prog["name"], "area": "", "borough": "", "url": prog["url"],
                        "name": prog.get("entry_name", "Free with your card"), "kind": "free", "who": prog["who"],
                        "time": prog.get("entry_time", "All day"), "book": "",
                        "detail": prog.get("entry_detail", "Bank of America and Merrill cardholders, at participating museums.")})
    return sorted(out, key=lambda e: (e["date"], _start_minutes(e["time"]), e["museum"]))


def everyday(data, start, end):
    """Museums free (or pay-what-you-wish) for everyone on every day they're open, one entry per open day.
    Only programs with a 'days' map ({"wed": "11 AM–6 PM", ...}) are listed; a program's 'months' still applies."""
    out = []
    for m in data["museums"]:
        is_closed = _closed_check(data, m)
        for p in m["programs"]:
            days = p.get("days")
            if p["when"]["type"] != "anytime" or "everyone" not in p["who"] or not days:
                continue
            months = p["when"].get("months")
            d = start
            while d <= end:
                wd = WEEKDAYS[d.weekday()]
                if wd in days and not (months and d.month not in months) and not is_closed(d):
                    out.append({"date": d, "museum": m["name"], "area": m.get("area", ""), "borough": m.get("borough", ""),
                                "url": p.get("url") or m["url"], "name": p["name"], "kind": p["kind"], "who": ["everyone"],
                                "time": days[wd], "book": "", "detail": "", "every": True})
                d += timedelta(days=1)
    return out


def _start_minutes(text):
    """Sort key for '5:30–8:30 PM', '10 AM–6 PM', 'All day' (all-day first)."""
    import re
    m = re.match(r"(\d{1,2})(?::(\d\d))?\s*(AM|PM)?", text or "")
    if not m:
        return -1
    h, mins = int(m.group(1)), int(m.group(2) or 0)
    ampm = m.group(3) or (re.search(r"\b(AM|PM)\b", text) or [None, None])[1]
    if ampm == "PM" and h != 12:
        h += 12
    return h * 60 + mins


def window(today):
    """The rest of this month and all of next month."""
    nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    return today, date(nxt.year, nxt.month, calendar.monthrange(nxt.year, nxt.month)[1])


def month_title(today):
    start, end = window(today)
    a = start.strftime("%B")
    return f"{a} {start.year} & {end.strftime('%B %Y')}" if start.year != end.year else f"{a} & {end.strftime('%B %Y')}"


def any_day(data, today=None):
    """{audience: [(name, url, text)]}: deals with no fixed date, for the 'any day' section.
    Citywide programs (Culture Pass, Museums for All) first, then museums by name."""
    groups = {k: [] for k, _, _ in _cfg(data)["audiences"]}
    for m in data["museums"]:
        for p in m["programs"]:
            months = p["when"].get("months")
            if p["when"]["type"] == "anytime" and not (today and months and today.month not in months):
                label = "Free" if p["kind"] == "free" else "Pay what you wish"
                for w in p["who"]:
                    groups[w].append((m["name"], p.get("url") or m["url"], f"{label}. {p.get('detail', '')}".strip()))
        for w, text in (m.get("free_for") or {}).items():
            # "$1 for up to four people" is a price, not a "free for" group
            groups[w].append((m["name"], m["url"], f"{text}." if text.startswith("$") else f"Free for {text}."))
    for items in groups.values():
        items.sort(key=lambda i: i[0].removeprefix("The "))
    for prog in reversed(data.get("programs", [])):
        for w in prog["who"]:
            groups[w].insert(0, (prog["name"], prog["url"], prog["detail"]))
    return {k: v for k, v in groups.items() if v}


ICONS = {"everyone": "🎟️", "nyc": "🗽", "nys": "🗺️", "sf": "🌉", "bay": "🗺️", "boston": "🏙️", "ma": "🗺️",
         "cambridge": "🏛️", "bostonkids": "🎒", "students": "🎓", "kids": "🧒", "library": "📚", "bofa": "💳",
         "ebt": "🍎", "military": "🎖️"}


def _hue(name):
    """A stable colour per museum for its monogram."""
    return sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 360


def _monogram(name):
    words = [w for w in name.replace("&", " ").split() if w[0].isalnum() and w.lower() not in ("the", "of", "and", "for")]
    letters = "".join(w[0] for w in words[:2]).upper() if len(words) > 1 else name[:2].title()
    return f'<span class="fm-mono" style="--h:{_hue(name)}" aria-hidden="true">{escape(letters)}</span>'


def _badges(who, kind, labels=None):
    labels = labels or AUDIENCE_LABEL
    tag = '<span class="fm-kind fm-free">Free</span>' if kind == "free" else '<span class="fm-kind fm-pwyw">Pay what you wish</span>'
    return tag + "".join(f'<span class="fm-who fm-who-{w}">{ICONS.get(w, "")} {escape(labels[w])}</span>' for w in who)


def _card(e, labels=None):
    lines = []
    if e["detail"]:
        lines.append(f'<p class="fm-line">{escape(e["detail"])}</p>')
    if e["book"]:
        lines.append(f'<p class="fm-line fm-book">{escape(e["book"])}</p>')
    # "Pay what you wish" as a name would repeat its own badge
    name = "" if e["name"].lower().startswith("pay ") else f'<span class="fm-prog">{escape(e["name"])}</span>'
    area = f'<span class="fm-area">{escape(e["area"])}</span>' if e["area"] else ""
    time = f'<span class="fm-time">{escape(e["time"])}</span>' if e["time"] else ""
    return (f'<li class="fm-card fm-k-{e["kind"]}" data-who="{" ".join(e["who"])}" data-boro="{escape(e.get("borough", ""))}">'
            f'{_monogram(e["museum"])}'
            f'<div class="fm-body"><div class="fm-head"><h4><a href="{escape(e["url"])}" target="_blank" rel="noopener">'
            f'{escape(e["museum"])}</a></h4>{time}</div>{area}'
            f'<div class="fm-tags">{name}{_badges(e["who"], e["kind"], labels)}</div>'
            f'{"".join(lines)}</div></li>')


def _every_card(e):
    """A one-line card for a museum that is free every open day: no detail, it repeats on every day."""
    tag = ('<span class="fm-kind fm-free">Free every day</span>' if e["kind"] == "free"
           else '<span class="fm-kind fm-pwyw">Pay what you wish daily</span>')
    area = f'<span class="fm-area">{escape(e["area"])}</span>' if e["area"] else ""
    return (f'<li class="fm-card fm-every fm-k-{e["kind"]}" data-who="everyone" data-boro="{escape(e.get("borough", ""))}">'
            f'<div class="fm-body"><div class="fm-head"><h4><a href="{escape(e["url"])}" target="_blank" rel="noopener">'
            f'{escape(e["museum"])}</a></h4><span class="fm-time">{escape(e["time"])}</span></div>'
            f'<div class="fm-every-row">{area}{tag}</div></div></li>')


def _boro_order(b):
    return (0, "") if not b else (1, BOROUGHS.index(b)) if b in BOROUGHS else (2, b)


def _day_lists(items, labels):
    """One list per borough (citywide programs first) when the museums carry boroughs, else one list."""
    def card(e):
        return _every_card(e) if e.get("every") else _card(e, labels)
    items = sorted(items, key=lambda e: (bool(e.get("every")), _start_minutes(e["time"]) if not e.get("every") else 0, e["museum"]))
    if not any(e.get("borough") for e in items):
        return f'<ul class="fm-list">{"".join(card(e) for e in items)}</ul>'
    groups = {}
    for e in items:
        groups.setdefault(e.get("borough", ""), []).append(e)
    out = []
    for b in sorted(groups, key=_boro_order):
        head = f'<p class="fm-boro-h">{escape(b or "Citywide")}</p>'
        out.append(f'<div class="fm-boro" data-boro="{escape(b)}">{head}'
                   f'<ul class="fm-list">{"".join(card(e) for e in groups[b])}</ul></div>')
    return "".join(out)


def calendar_html(entries, today, labels=None):
    parts, month = [], None
    by_day = {}
    for e in sorted(entries, key=lambda e: e["date"]):
        by_day.setdefault(e["date"], []).append(e)
    for d, items in by_day.items():
        if (d.year, d.month) != month:
            if month:
                parts.append("</div>")
            month = (d.year, d.month)
            parts.append(f'<div class="fm-month"><h2 class="fm-mhead" id="m-{d:%Y-%m}">{d:%B} <span>{d:%Y}</span></h2>')
        rel = "Today" if d == today else ("Tomorrow" if d == today + timedelta(days=1) else "")
        parts.append(f'<section class="fm-day{" fm-today" if d == today else ""}" id="d-{d.isoformat()}" '
                     f'data-label="{escape(rel or d.strftime("%a %b %-d"))}">'
                     f'<h3 class="fm-date"><span class="fm-dow">{"Today" if d == today else d.strftime("%a")}</span>'
                     f'<span class="fm-dnum">{d.day}</span><span class="fm-mon">{d:%b}</span></h3>'
                     f'<div class="fm-lists">{_day_lists(items, labels)}</div></section>')
    if month:
        parts.append("</div>")
    return "".join(parts)


def grid_html(entries, today):
    """Interactive month calendars with free days marked; tap any day to filter to that specific day."""
    start, end = window(today)
    who_by_day = {}
    count_by_day = {}
    for e in entries:
        who_by_day.setdefault(e["date"], set()).update(e["who"])
        count_by_day[e["date"]] = count_by_day.get(e["date"], 0) + 1
    out = []
    for y, m in _months(start, end):
        cells = ['<span class="fm-g-dow">%s</span>' % w for w in ("S", "M", "T", "W", "T", "F", "S")]
        first = date(y, m, 1)
        cells += ['<span class="fm-g-pad"></span>'] * ((first.weekday() + 1) % 7)
        month_free = 0
        for n in range(1, calendar.monthrange(y, m)[1] + 1):
            d = date(y, m, n)
            iso = d.isoformat()
            cls = "fm-g" + (" fm-g-today" if d == today else "") + (" fm-g-past" if d < today else "")
            if d in who_by_day and d >= today:
                month_free += 1
                cnt = count_by_day[d]
                busy = " fm-g-busy" if cnt >= 5 else ""
                cells.append(f'<a class="{cls} fm-g-on{busy}" href="#d-{iso}" data-who="{" ".join(sorted(who_by_day[d]))}" '
                             f'data-date="{iso}" data-label="{escape(d.strftime("%A, %B %-d"))}" '
                             f'title="{d:%a, %b %-d} · {cnt} free/PWYW museum{"s" if cnt != 1 else ""}" '
                             f'aria-label="{d:%B %-d}: {cnt} free museum{"s" if cnt != 1 else ""}">{n}</a>')
            elif d >= today:
                cells.append(f'<button type="button" class="{cls} fm-g-any" data-date="{iso}" '
                             f'data-label="{escape(d.strftime("%A, %B %-d"))}" '
                             f'title="{d:%a, %b %-d} · Always-free museums open" '
                             f'aria-label="{d:%B %-d}: always-free museums only">{n}</button>')
            else:
                cells.append(f'<span class="{cls}">{n}</span>')
        out.append(f'<div class="fm-gmonth"><div class="fm-gmonth-head"><h3>{first:%B %Y}</h3>'
                   f'<span class="fm-gmonth-cnt">{month_free} days</span></div>'
                   f'<div class="fm-grid">{"".join(cells)}</div></div>')
    date_bar = (f'<div class="fm-datebar">'
                f'<label class="fm-datebar-label" for="fm-date-input">📅 Pick a specific day</label>'
                f'<div class="fm-datebar-controls">'
                f'<input type="date" id="fm-date-input" class="fm-date-input" min="{start.isoformat()}" max="{end.isoformat()}" aria-label="Choose a specific date">'
                f'<button type="button" class="fm-date-clear" hidden>All days</button>'
                f'</div></div>')
    return f'{date_bar}<div class="fm-grids">{"".join(out)}</div>'


def _any_item_html(name, url, text, links=None):
    """Render one item in the any-day section with a Free / PWYW badge and optional action links."""
    badge = ""
    body = text
    if text.startswith("Free. "):
        badge = '<span class="fm-any-tag fm-free">Free</span>'
        body = text[6:]
    elif text == "Free.":
        badge = '<span class="fm-any-tag fm-free">Free</span>'
        body = ""
    elif text.startswith("Free for "):
        badge = '<span class="fm-any-tag fm-free">Free</span>'
        body = text[9:10].upper() + text[10:]
    elif text.startswith("Pay what you wish. "):
        badge = '<span class="fm-any-tag fm-pwyw">PWYW</span>'
        body = text[19:]
    elif text == "Pay what you wish.":
        badge = '<span class="fm-any-tag fm-pwyw">PWYW</span>'
        body = ""
    line = f'<span class="fm-line">{escape(body)}</span>' if body else ""
    link_bar = ""
    if links:
        pills = "".join(
            f'<a class="fm-action{" fm-action-primary" if lk.get("primary") else ""}" '
            f'href="{escape(lk["url"])}" target="_blank" rel="noopener">{escape(lk["label"])}</a>'
            for lk in links
        )
        link_bar = f'<div class="fm-actions">{pills}</div>'
    return (f'<li><div class="fm-any-row"><a href="{escape(url)}" target="_blank" rel="noopener">{escape(name)}</a>'
            f'{badge}</div>{line}{link_bar}</li>')


def any_day_html(groups, audiences=AUDIENCES, links_by_name=None, has_pwyw=True):
    links_by_name = links_by_name or {}
    out = []
    for key, chip, _ in audiences:
        items = groups.get(key)
        if not items:
            continue
        title = ("Always free & PWYW (Everyone)" if has_pwyw else "Always free (Everyone)") if key == "everyone" else chip
        lis = "".join(_any_item_html(n, u, t, links_by_name.get(n)) for n, u, t in items)
        out.append(f'<section class="fm-any{" fm-any-everyone" if key == "everyone" else ""}" data-who="{key}">'
                   f'<h3><span class="fm-any-ico" aria-hidden="true">{ICONS.get(key, "")}</span>'
                   f'{escape(title)} <span class="fm-count">{len(items)}</span></h3>'
                   f'<ul class="fm-anylist">{lis}</ul></section>')
    return f'<div class="fm-anygrid">{"".join(out)}</div>'


def chips_html(audiences=AUDIENCES):
    chips = ['<button type="button" class="fm-chip active" aria-pressed="true" data-ico="✨" data-who="">All</button>']
    chips += [f'<button type="button" class="fm-chip" aria-pressed="false" data-ico="{ICONS.get(k, "")}" data-who="{k}">{escape(label)}</button>'
              for k, label, _ in audiences]
    return (f'<div class="fm-picker"><span class="fm-picker-label">Who\'s going?<small>pick any</small></span>'
            f'<div class="fm-chips" role="group" aria-label="Filter by who gets in free (select one or more)">{"".join(chips)}</div></div>')


def options_html(every, boroughs):
    """The 'free every day' checkbox (on by default) and the borough buttons; '' when the city has neither."""
    parts = []
    if every:
        parts.append('<label class="fm-every-toggle"><input type="checkbox" id="fm-every" checked> '
                     'Include museums that are free every day</label>')
    if boroughs:
        btns = ['<button type="button" class="fm-boro-btn active" aria-pressed="true" data-boro="">All boroughs</button>']
        btns += [f'<button type="button" class="fm-boro-btn" aria-pressed="false" data-boro="{escape(b)}">{escape(b)}</button>'
                 for b in boroughs]
        parts.append(f'<div class="fm-boros" role="group" aria-label="Filter by borough">{"".join(btns)}</div>')
    return f'<div class="fm-opts">{"".join(parts)}</div>' if parts else ""


def _always_top_html(any_groups, has_pwyw=True):
    """Compact collapsible always-free box shown at the top of the schedule when viewing All."""
    items = any_groups.get("everyone") or []
    if not items:
        return ""
    lis = "".join(_any_item_html(n, u, t) for n, u, t in items)
    label = "free or pay-what-you-wish" if has_pwyw else "free"
    return (f'<details class="fm-always-top">'
            f'<summary><span class="fm-always-top-title">🏛️ <strong>{len(items)} museums {label} every day</strong>'
            f' <span class="fm-always-top-hint">No special date needed</span></span>'
            f'<span class="fm-always-top-cta">View list ▾</span></summary>'
            f'<ul class="fm-anylist fm-always-top-list">{lis}</ul></details>')


def body_html(today, data=None, city="nyc"):
    data = data or load(city=city)
    cfg = _cfg(data)
    labels = {k: badge for k, _, badge in cfg["audiences"]}
    has_pwyw = any(p["kind"] == "pwyw" for m in data["museums"] for p in m["programs"])
    kinds = "free and pay-what-you-wish" if has_pwyw else "free"
    start, end = window(today)
    entries = occurrences(data, start, end)
    dated = {(e["date"], e["museum"]) for e in entries}
    every = [e for e in everyday(data, start, end) if (e["date"], e["museum"]) not in dated]  # its own free day says more
    boroughs = sorted({m["borough"] for m in data["museums"] if m.get("borough")}, key=_boro_order)
    any_groups = any_day(data, today)
    program_links = {p["name"]: p["links"] for p in data.get("programs", []) if p.get("links")}
    n_always = len({n for n, _, _ in any_groups.get("everyone", [])})
    checked = max(m["checked"] for m in data["museums"])
    checked_label = date.fromisoformat(checked).strftime("%B %-d, %Y")
    n_days = len({e["date"] for e in entries})
    n_places = len({e["museum"] for e in entries})
    nxt = entries[0] if entries else None
    next_html = (f'{escape("Today" if nxt["date"] == today else "Tomorrow" if nxt["date"] == today + timedelta(days=1) else nxt["date"].strftime("%a %b %-d"))}'
                 f' · {escape(nxt["museum"])}') if nxt else "—"
    always_stat = (f'<a class="fm-stat fm-stat-link" href="#any-day"><b>{n_always}</b><span>{"free / PWYW" if has_pwyw else "always free"} any day ↓</span></a>'
                   if n_always else "")
    return f"""<div class="fm-hero">
  <p class="fm-eyebrow">🏛️ {escape(month_title(today))}</p>
  <h1>Free Museum Days in {escape(cfg["place"])}</h1>
  <p class="fm-lede">Every {kinds} museum day in {escape(cfg["place_long"])}, and who each one is free for.
  Pick a day on the calendar or select one or more groups below — some need no ID at all, others use {escape(cfg["needs"])}.</p>
  <div class="fm-stats">
    <div class="fm-stat"><b class="fm-n-days">{n_days}</b><span>days with free hours</span></div>
    <div class="fm-stat"><b class="fm-n-places">{n_places}</b><span>dated places</span></div>
    {always_stat}
    <div class="fm-stat fm-stat-next"><b class="fm-next">{next_html}</b><span>next up</span></div>
  </div>
  </div>
  {chips_html(cfg["audiences"])}
  {options_html(bool(every), boroughs)}
  <div class="fm-layout">
    <aside class="fm-side">{grid_html(entries, today)}
      <div class="fm-legend">
        <span><i class="fm-dot fm-dot-on"></i> Free hours</span>
        <span><i class="fm-dot fm-dot-busy"></i> 5+ museums</span>
        <span><i class="fm-dot fm-dot-sel"></i> Selected</span>
      </div></aside>
    <div class="fm-calendar">
      {_always_top_html(any_groups, has_pwyw)}
      <div class="fm-spotlight" hidden></div>
      <div class="fm-day-banner" hidden>
        <div class="fm-day-banner-text"><strong class="fm-day-banner-title"></strong> <span class="fm-day-banner-sub"></span></div>
        <button type="button" class="fm-day-banner-clear">Show all days ✕</button>
      </div>
      <p class="fm-empty" hidden>No special free hours on this date for this selection. Check the <a href="#any-day">always-free &amp; any-day museums</a> below.</p>
      {calendar_html(entries + every, today, labels)}
    </div>
  </div>
  <section id="any-day" class="fm-anyday">
    <div class="fm-anyday-head">
      <h2>{"Free or pay-what-you-wish" if has_pwyw else "Free"} year-round, any open day</h2>
      <p class="fm-lede">No special date to wait for — these museums are always {"free or pay-what-you-wish" if has_pwyw else "free"} whenever they're open.</p>
    </div>
    {any_day_html(any_groups, cfg["audiences"], program_links, has_pwyw)}
  </section>
  <p class="fm-checked">Rules checked on each museum's own website on {escape(checked_label)}. Hours change on holidays and
  some free days need tickets booked ahead, so check the museum's page before you go. Looking for more?
  {cfg["more"]}</p>"""


def teaser_html(today, days=7, limit=6, data=None, city="nyc"):
    """A small box for /free/ and /kids-family/: free-for-everyone museum entries in the next week."""
    try:
        data = data or load(city=city)
    except (OSError, ValueError):
        return ""
    entries = [e for e in occurrences(data, today, today + timedelta(days=days - 1)) if "everyone" in e["who"]]
    if not entries:
        return ""
    lis = "".join(f'<li><strong>{"Today" if e["date"] == today else e["date"].strftime("%a")}</strong> '
                  f'<a href="{escape(e["url"])}" target="_blank" rel="noopener">{escape(e["museum"])}</a> '
                  f'<span>{escape(e["name"])}{", " + escape(e["time"]) if e["time"] else ""}</span></li>'
                  for e in entries[:limit])
    return (f'<aside class="fm-teaser" data-foldbox="museums"><div class="fm-teaser-head fold-head"><h2>Free museum days this week</h2>'
            f'{hub_theme.fold_button("free museum days", shut=True)}</div><ul>{lis}</ul>'
            f'<a class="fm-teaser-all" href="../{SLUG}/">All free museum days, by who gets in free →</a></aside>')


CSS = """
  .fm-main { max-width: 1120px; margin: 0 auto; padding: 18px 18px 56px; }
  .fm-hero { margin: 8px 0 10px; padding: 30px 30px 26px; border-radius: 24px; color: #fff; position: relative; overflow: hidden;
             box-shadow: 0 18px 42px -18px rgba(38, 32, 88, .48);
             background: radial-gradient(110% 130% at 100% 0%, rgba(246, 179, 101, .92) 0%, rgba(246, 179, 101, 0) 54%),
                         radial-gradient(90% 120% at 0% 100%, rgba(56, 198, 160, .82) 0%, rgba(56, 198, 160, 0) 58%),
                         linear-gradient(135deg, #1f2259 0%, #4b3286 52%, #6d3a97 100%); }
  .fm-hero::before { content: ""; position: absolute; inset: 0; pointer-events: none;
                     background-image: radial-gradient(rgba(255,255,255,.12) 1px, transparent 1px);
                     background-size: 22px 22px; mask-image: linear-gradient(135deg, rgba(0,0,0,.35), transparent 65%); }
  .fm-hero::after { content: ""; position: absolute; right: -48px; top: -48px; width: 240px; height: 240px; border-radius: 50%;
                    border: 30px solid rgba(255,255,255,.08); pointer-events: none; }
  .fm-eyebrow { margin: 0 0 8px; font-size: 12px; font-weight: 800; letter-spacing: .1em; text-transform: uppercase; opacity: .92;
                display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px;
                background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.2); }
  .fm-hero h1 { font-size: clamp(1.8rem, 4.4vw, 2.75rem); line-height: 1.08; margin: 4px 0 10px; color: #fff; letter-spacing: -.02em; }
  .fm-hero .fm-lede { color: rgba(255,255,255,.92); max-width: 660px; margin: 0; font-size: 1.02rem; }
  .fm-lede { color: var(--muted); font-size: 1.01rem; line-height: 1.55; }
  .fm-stats { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 20px; position: relative; z-index: 1; }
  .fm-stat { background: rgba(16, 18, 48, .28); backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
             border: 1px solid rgba(255,255,255,.26); border-radius: 16px; padding: 10px 15px; min-width: 104px;
             color: #fff; text-decoration: none; transition: transform .15s, background .15s; }
  a.fm-stat-link:hover { transform: translateY(-2px); background: rgba(16, 18, 48, .42); }
  .fm-stat b { display: block; font-size: 22px; line-height: 1.1; font-weight: 800; }
  .fm-stat-next b { font-size: 15px; padding-top: 4px; }
  .fm-stat span { font-size: 12px; opacity: .88; display: block; margin-top: 2px; }
  .fm-picker { position: sticky; top: 0; z-index: 8; background: color-mix(in srgb, var(--bg) 88%, transparent);
               backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
               border-bottom: 1px solid var(--border); padding: 11px 0 10px; margin: 6px 0 0;
               display: flex; align-items: flex-start; gap: 12px; }
  .fm-picker-label { padding-top: 4px; font-weight: 800; font-size: 12px; white-space: nowrap; color: var(--muted);
                     text-transform: uppercase; letter-spacing: .06em; line-height: 1.25; }
  .fm-picker-label small { display: block; font-size: 10.5px; font-weight: 600; text-transform: none; letter-spacing: 0; opacity: .8; }
  .fm-chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .fm-chip { display: inline-flex; align-items: center; gap: 6px; padding: 7px 13px 7px 10px; border-radius: 999px;
             border: 1px solid var(--border); background: var(--card); color: var(--fg); font: inherit; font-size: 13.5px;
             cursor: pointer; transition: transform .12s, background .12s, border-color .12s, box-shadow .12s; }
  .fm-chip::before { content: attr(data-ico); font-size: 15px; }
  .fm-chip:hover { transform: translateY(-1px); border-color: var(--accent); box-shadow: 0 3px 10px rgba(0,0,0,.06); }
  .fm-chip.active { background: var(--fg); color: var(--bg); border-color: var(--fg); font-weight: 700;
                    box-shadow: 0 4px 12px rgba(0,0,0,.14); }
  .fm-opts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; padding: 10px 0 2px; }
  .fm-every-toggle { display: inline-flex; align-items: center; gap: 7px; font-size: 13.5px; font-weight: 600; cursor: pointer; }
  .fm-every-toggle input { width: 17px; height: 17px; accent-color: #1f8a4c; margin: 0; }
  .fm-boros { display: flex; flex-wrap: wrap; gap: 5px; }
  .fm-boro-btn { padding: 5px 11px; border-radius: 999px; border: 1px solid var(--border); background: var(--card); color: var(--fg);
                 font: inherit; font-size: 12.5px; cursor: pointer; }
  .fm-boro-btn:hover { border-color: var(--accent); }
  .fm-boro-btn.active { background: var(--fg); color: var(--bg); border-color: var(--fg); font-weight: 700; }
  .fm-lists { display: grid; gap: 12px; min-width: 0; }
  .fm-boro-h { margin: 0 0 6px 2px; font-size: 11.5px; font-weight: 800; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); }
  .fm-every { padding: 9px 13px; border-left-width: 3px; }
  .fm-every .fm-body h4 { font-size: 14.5px; }
  .fm-every-row { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; margin-top: 3px; }
  .fm-every-row .fm-area { margin: 0; }
  .fm-layout { display: grid; grid-template-columns: 282px minmax(0, 1fr); gap: 30px; align-items: start; margin-top: 18px; }
  .fm-side { position: sticky; top: 68px; }
  .fm-datebar { background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 12px 13px; margin-bottom: 12px;
                box-shadow: 0 4px 16px rgba(0,0,0,.04); }
  .fm-datebar-label { display: block; font-size: 12px; font-weight: 800; text-transform: uppercase; letter-spacing: .05em;
                      color: var(--muted); margin-bottom: 7px; }
  .fm-datebar-controls { display: flex; gap: 6px; align-items: center; }
  .fm-date-input { flex: 1; min-width: 0; font: inherit; font-size: 13.5px; font-weight: 600; padding: 6px 9px;
                   border-radius: 10px; border: 1px solid var(--border); background: var(--bg); color: var(--fg); }
  .fm-date-input:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  .fm-date-clear { flex: 0 0 auto; font: inherit; font-size: 12px; font-weight: 700; padding: 6px 10px; border-radius: 10px;
                   border: 1px solid var(--border); background: var(--bg); color: var(--fg); cursor: pointer; }
  .fm-date-clear:hover { border-color: var(--accent); }
  .fm-grids { display: grid; gap: 12px; }
  .fm-gmonth { background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 13px 13px 11px;
               box-shadow: 0 4px 16px rgba(0,0,0,.04); }
  .fm-gmonth-head { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 9px; }
  .fm-gmonth h3 { margin: 0; font-size: 14.5px; font-weight: 800; letter-spacing: -.01em; }
  .fm-gmonth-cnt { font-size: 11.5px; color: var(--muted); font-weight: 600; }
  .fm-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 4px; text-align: center; font-size: 12.5px; }
  .fm-g-dow { color: var(--muted); font-size: 10.5px; font-weight: 700; padding-bottom: 3px; }
  .fm-g { display: grid; place-items: center; aspect-ratio: 1; border-radius: 9px; color: var(--muted); text-decoration: none;
          border: 0; background: transparent; font: inherit; padding: 0; position: relative; }
  .fm-g-past { opacity: .35; }
  button.fm-g-any { cursor: pointer; color: var(--fg); opacity: .7; transition: background .12s, transform .12s; }
  button.fm-g-any:hover { background: var(--bg); opacity: 1; }
  .fm-g-on { background: #1c8047; color: #fff; font-weight: 800; transition: transform .12s, background .12s, box-shadow .12s; }
  .fm-g-on.fm-g-busy { background: #136f3a; box-shadow: inset 0 -2px 0 rgba(255,255,255,.35); }
  a.fm-g-on:hover { transform: scale(1.1); box-shadow: 0 3px 10px rgba(31,138,76,.35); }
  .fm-g-today { box-shadow: inset 0 0 0 2px var(--accent); color: var(--fg); font-weight: 800; }
  .fm-g-on.fm-g-today { color: #fff; box-shadow: 0 0 0 2px var(--bg), 0 0 0 4px var(--accent); }
  .fm-g-on.fm-g-off { background: transparent; color: var(--muted); font-weight: 400; box-shadow: none; }
  .fm-g-selected, a.fm-g-on.fm-g-selected, button.fm-g-any.fm-g-selected {
    background: var(--accent, #5b46e8) !important; color: #fff !important; opacity: 1 !important; font-weight: 800;
    box-shadow: 0 0 0 2px var(--card), 0 0 0 4px var(--accent, #5b46e8) !important; transform: scale(1.06); }
  .fm-legend { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 11.5px; color: var(--muted); margin: 10px 4px 0; }
  .fm-legend span { display: inline-flex; align-items: center; gap: 5px; }
  .fm-dot { width: 11px; height: 11px; border-radius: 4px; display: inline-block; }
  .fm-dot-on { background: #1f8a4c; }
  .fm-dot-busy { background: #136f3a; box-shadow: inset 0 -2px 0 rgba(255,255,255,.4); }
  .fm-dot-sel { background: var(--accent, #5b46e8); }
  .fm-always-top { margin-bottom: 16px; border-radius: 16px; background: var(--card); border: 1px solid var(--border);
                   border-left: 4px solid #1f8a4c; box-shadow: 0 4px 16px rgba(0,0,0,.04); overflow: hidden; }
  .fm-always-top summary { list-style: none; cursor: pointer; padding: 12px 16px; display: flex; align-items: center;
                           justify-content: space-between; gap: 10px; font-size: 14.5px; }
  .fm-always-top summary::-webkit-details-marker { display: none; }
  .fm-always-top-hint { color: var(--muted); font-size: 13px; margin-left: 6px; }
  .fm-always-top-cta { flex: 0 0 auto; font-size: 12.5px; font-weight: 700; color: #1f8a4c; padding: 3px 10px;
                       border-radius: 999px; background: color-mix(in srgb, #1f8a4c 12%, transparent); }
  .fm-always-top[open] .fm-always-top-cta { opacity: .75; }
  .fm-always-top-list { border-top: 1px solid var(--border); columns: 2 260px; column-gap: 0; }
  .fm-always-top-list li { break-inside: avoid; }
  .fm-spotlight { margin-bottom: 18px; padding: 16px 18px; border-radius: 18px;
                  background: color-mix(in srgb, var(--accent, #5b46e8) 8%, var(--card));
                  border: 1px solid color-mix(in srgb, var(--accent, #5b46e8) 32%, var(--border)); }
  .fm-spot-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
  .fm-spot-title { margin: 0; font-size: 18px; font-weight: 800; display: flex; align-items: center; gap: 7px; }
  .fm-spot-actions { display: flex; flex-wrap: wrap; gap: 6px; }
  .fm-spot-btn { font: inherit; font-size: 12.5px; font-weight: 700; padding: 5px 11px; border-radius: 999px;
                 border: 1px solid var(--border); background: var(--card); color: var(--fg); cursor: pointer; }
  .fm-spot-btn:hover { border-color: var(--accent); }
  .fm-spot-btn.active { background: var(--fg); color: var(--bg); border-color: var(--fg); }
  .fm-spot-cards { display: grid; gap: 12px; }
  .fm-spot-cards .fm-any { margin: 0; }
  .fm-day-banner { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 16px;
                   margin-bottom: 14px; border-radius: 16px; background: color-mix(in srgb, var(--accent, #5b46e8) 12%, var(--card));
                   border: 1px solid color-mix(in srgb, var(--accent, #5b46e8) 38%, var(--border)); }
  .fm-day-banner-title { font-size: 15.5px; color: var(--fg); }
  .fm-day-banner-sub { font-size: 13.5px; color: var(--muted); margin-left: 6px; }
  .fm-day-banner-clear { flex: 0 0 auto; font: inherit; font-size: 13px; font-weight: 700; padding: 6px 12px; border-radius: 999px;
                         border: 1px solid var(--border); background: var(--card); color: var(--fg); cursor: pointer; }
  .fm-day-banner-clear:hover { border-color: var(--accent); }
  .fm-empty { padding: 18px 20px; border-radius: 16px; background: var(--card); border: 1px dashed var(--border);
              color: var(--muted); font-size: 15px; line-height: 1.5; margin: 4px 0 18px; }
  .fm-empty a { font-weight: 700; }
  .fm-mhead { font-size: 27px; margin: 4px 0 8px; letter-spacing: -.015em; }
  .fm-mhead span { color: var(--muted); font-weight: 500; }
  .fm-month + .fm-month .fm-mhead { margin-top: 32px; }
  .fm-day { display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: 14px; padding: 14px 0; scroll-margin-top: 76px;
            border-top: 1px dashed var(--border); }
  .fm-month .fm-day:first-of-type { border-top: 0; }
  .fm-day:target .fm-lists { box-shadow: 0 0 0 3px var(--accent); }
  .fm-date { margin: 0; display: flex; flex-direction: column; align-items: center; padding: 9px 4px; border-radius: 15px;
             background: var(--card); border: 1px solid var(--border); position: sticky; top: 74px; text-align: center; align-self: start;
             box-shadow: 0 3px 10px rgba(0,0,0,.04); }
  .fm-dow { font-size: 10.5px; font-weight: 800; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  .fm-dnum { font-size: 28px; font-weight: 800; line-height: 1.05; }
  .fm-mon { font-size: 12px; color: var(--muted); }
  .fm-today .fm-date { background: var(--fg); border-color: var(--fg); }
  .fm-today .fm-date span { color: var(--bg); }
  .fm-list, .fm-anylist { list-style: none; margin: 0; padding: 0; }
  .fm-list { display: grid; gap: 10px; border-radius: 16px; transition: box-shadow .2s; }
  .fm-card { display: flex; gap: 13px; padding: 13px 15px; background: var(--card); border: 1px solid var(--border);
             border-left: 4px solid var(--green, #1f8a4c); border-radius: 15px;
             transition: transform .14s, box-shadow .14s, border-color .14s; }
  .fm-card:hover { transform: translateY(-1px); box-shadow: 0 8px 22px rgba(0,0,0,.06); }
  .fm-k-pwyw { border-left-color: #e09a24; }
  .fm-mono { flex: 0 0 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; font-weight: 800; font-size: 13.5px;
             color: hsl(var(--h) 58% 26%); background: hsl(var(--h) 72% 89%); letter-spacing: .02em; }
  .fm-body { min-width: 0; flex: 1; }
  .fm-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .fm-body h4 { margin: 0; font-size: 16px; line-height: 1.3; font-weight: 800; }
  .fm-body h4 a { color: var(--fg); text-decoration: none; }
  .fm-body h4 a:hover { text-decoration: underline; }
  .fm-time { flex: 0 0 auto; font-size: 12px; font-weight: 700; padding: 3px 10px; border-radius: 999px; background: var(--bg);
             border: 1px solid var(--border); white-space: nowrap; }
  .fm-area { display: block; color: var(--muted); font-size: 13px; margin-top: 2px; }
  .fm-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 8px; font-size: 14px; }
  .fm-prog { font-weight: 700; margin-right: 2px; }
  .fm-kind, .fm-who, .fm-any-tag { font-size: 11.5px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); white-space: nowrap; }
  .fm-free { background: #1c8047; color: #fff; border-color: transparent; font-weight: 700; }
  .fm-pwyw { background: var(--amber-bg, #fdecc8); color: var(--amber-fg, #7a4b00); border-color: transparent; font-weight: 700; }
  .fm-line { display: block; color: var(--muted); font-size: 13.8px; line-height: 1.48; margin: 5px 0 0; }
  .fm-book::before { content: "🎟️ "; }
  .fm-anyday { margin-top: 48px; padding-top: 28px; border-top: 1px solid var(--border); scroll-margin-top: 72px; }
  .fm-anyday-head h2 { font-size: 28px; margin: 0 0 4px; letter-spacing: -.015em; }
  .fm-anyday-head .fm-lede { margin: 0; }
  .fm-anygrid { columns: 2 340px; column-gap: 18px; margin-top: 18px; }
  .fm-any { break-inside: avoid; margin: 0 0 18px; background: var(--card); border: 1px solid var(--border); border-radius: 18px;
            padding: 8px 0 4px; box-shadow: 0 4px 16px rgba(0,0,0,.04); }
  .fm-any-everyone { border-top: 3px solid #1f8a4c; }
  .fm-any h3 { display: flex; align-items: center; gap: 8px; font-size: 16px; margin: 6px 16px 6px; }
  .fm-any-ico { font-size: 18px; }
  .fm-count { margin-left: auto; font-size: 12px; color: var(--muted); font-weight: 700; background: var(--bg);
              border: 1px solid var(--border); border-radius: 999px; padding: 1px 9px; }
  .fm-anylist li { padding: 10px 16px; border-top: 1px solid var(--border); }
  .fm-anylist li:first-child { border-top: 0; }
  .fm-any-row { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .fm-anylist a { font-weight: 700; color: var(--fg); text-decoration: none; }
  .fm-anylist a:hover { text-decoration: underline; }
  .fm-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
  .fm-action { display: inline-flex; align-items: center; font-size: 12.5px; font-weight: 700; padding: 5px 11px;
               border-radius: 999px; border: 1px solid var(--border); background: var(--bg); color: var(--fg);
               text-decoration: none; transition: transform .12s, border-color .12s; }
  .fm-action:hover { transform: translateY(-1px); border-color: var(--accent); text-decoration: none !important; }
  .fm-action-primary { background: #1c8047; color: #fff !important; border-color: transparent; }
  .fm-action-primary:hover { background: #17723d; }
  .fm-checked { color: var(--muted); font-size: 13.5px; margin-top: 30px; }
  [hidden] { display: none !important; }
  @media (max-width: 820px) {
    .fm-layout { grid-template-columns: minmax(0, 1fr); gap: 10px; }
    .fm-side { position: static; }
    .fm-grids { grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); }
    .fm-legend { margin-bottom: 6px; }
  }
  @media (max-width: 560px) {
    .fm-main { padding: 12px 14px 44px; }
    .fm-hero { padding: 20px 18px 18px; border-radius: 20px; }
    .fm-hero .fm-lede { font-size: .95rem; line-height: 1.45; }
    .fm-stats { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-top: 14px; }
    .fm-stat-next { grid-column: 1 / -1; }
    .fm-stat { padding: 8px 11px; min-width: 0; }
    .fm-stat b { font-size: 18px; }
    .fm-stat-next b { font-size: 14px; padding-top: 2px; }
    .fm-stat span { font-size: 11px; }
    .fm-picker { margin-left: -14px; margin-right: -14px; padding: 9px 14px; }
    .fm-picker-label { display: none; }
    .fm-chips { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
    .fm-chips::-webkit-scrollbar { display: none; }
    .fm-chip { flex: 0 0 auto; }
    .fm-grids { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; gap: 10px; margin: 0 -14px; padding: 0 14px 4px; }
    .fm-gmonth { flex: 0 0 84%; scroll-snap-align: start; }
    .fm-day { grid-template-columns: 54px minmax(0, 1fr); gap: 10px; }
    .fm-dnum { font-size: 22px; }
    .fm-card { padding: 11px 12px; gap: 10px; }
    .fm-mono { flex-basis: 32px; height: 32px; font-size: 12px; border-radius: 10px; }
    .fm-head { flex-direction: column; gap: 4px; align-items: flex-start; }
    .fm-day-banner { flex-direction: column; align-items: flex-start; gap: 8px; }
  }
  .fm-teaser { margin: 18px 0 22px; padding: 14px 16px; border: 1px solid var(--border); border-radius: 14px; background: var(--card); }
  .fm-teaser-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 10px; }
  .fm-teaser.folded .fm-teaser-head { margin: 0; }
  .fm-teaser h2 { margin: 0; font-size: 18px; }
  .fm-teaser ul { list-style: none; margin: 0 0 12px; padding: 0; display: grid; gap: 8px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 270px), 1fr)); }
  .fm-teaser li { padding: 10px 12px; font-size: 14.5px; line-height: 1.4; border: 1px solid var(--border); border-radius: 10px; background: var(--bg); }
  .fm-teaser a { color: var(--accent); }
  .fm-teaser li a { color: var(--fg); font-weight: 700; text-decoration: none; }
  .fm-teaser li a:hover { color: var(--accent); text-decoration: underline; }
  .fm-teaser li strong { margin-right: 6px; color: var(--green); font-size: 13px; }
  .fm-teaser li span { display: block; color: var(--muted); font-size: 13.5px; }
  .fm-teaser-all { font-weight: 700; }
"""


def js(city="nyc"):
    """The chip + calendar date filter script, with this city's 'a wider group too' rules."""
    return _JS_TEMPLATE % json.dumps({k: list(v) for k, v in CITIES[city]["includes"].items()})


_JS_TEMPLATE = r"""<script>
(function () {
  var chips = document.querySelectorAll('.fm-chip');
  var dateInput = document.getElementById('fm-date-input');
  var clearSide = document.querySelector('.fm-date-clear');
  var banner = document.querySelector('.fm-day-banner');
  var bannerTitle = document.querySelector('.fm-day-banner-title');
  var bannerSub = document.querySelector('.fm-day-banner-sub');
  var clearBanner = document.querySelector('.fm-day-banner-clear');
  var spotlight = document.querySelector('.fm-spotlight');
  var alwaysTop = document.querySelector('.fm-always-top');
  var calWrap = document.querySelector('.fm-calendar');
  var everyBox = document.getElementById('fm-every');
  var boroBtns = document.querySelectorAll('.fm-boro-btn');
  var INCLUDES = %s;
  var curWhos = [], curDate = '', includeEveryone = false, curBoro = '';

  function expandedKeys(whos) {
    var out = [];
    whos.forEach(function (w) {
      (INCLUDES[w] || [w]).forEach(function (k) {
        if (out.indexOf(k) < 0) out.push(k);
      });
    });
    return out;
  }

  function fitsDated(list, whos) {
    if (!whos.length) return true;
    var want = expandedKeys(whos);
    if (includeEveryone && want.indexOf('everyone') < 0) want.push('everyone');
    return list.split(' ').some(function (w) { return want.indexOf(w) >= 0; });
  }

  function fitsAny(list, whos) {
    if (!whos.length) return true;
    var want = expandedKeys(whos);
    if (want.indexOf('everyone') < 0) want.push('everyone');
    return list.split(' ').some(function (w) { return want.indexOf(w) >= 0; });
  }

  function syncHash() {
    var parts = [];
    if (curWhos.length) parts.push('who=' + curWhos.join(','));
    if (curDate) parts.push('date=' + curDate);
    if (curBoro) parts.push('boro=' + encodeURIComponent(curBoro));
    if (everyBox && !everyBox.checked) parts.push('every=0');
    history.replaceState(null, '', parts.length ? '#' + parts.join('&') : location.pathname + location.search);
  }

  function formatIso(iso) {
    var cell = document.querySelector('.fm-g[data-date="' + iso + '"]');
    if (cell && cell.dataset.label) return cell.dataset.label;
    var p = iso.split('-');
    if (p.length !== 3) return iso;
    var dt = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    return dt.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' });
  }

  function renderSpotlight(whos) {
    if (alwaysTop) alwaysTop.hidden = whos.length > 0;
    if (!spotlight) return;
    if (!whos.length) {
      spotlight.hidden = true;
      spotlight.innerHTML = '';
      return;
    }
    var labels = whos.map(function (w) {
      var chip = document.querySelector('.fm-chip[data-who="' + w + '"]');
      return chip ? (chip.dataset.ico ? chip.dataset.ico + ' ' : '') + chip.textContent : w;
    });
    var want = expandedKeys(whos);
    var matches = [];
    document.querySelectorAll('#any-day .fm-any').forEach(function (sec) {
      if (want.indexOf(sec.dataset.who) >= 0) matches.push(sec.cloneNode(true));
    });
    spotlight.innerHTML = '';
    var head = document.createElement('div');
    head.className = 'fm-spot-head';
    var h = document.createElement('h2');
    h.className = 'fm-spot-title';
    h.textContent = labels.join(' + ') + ' — free every day';
    head.appendChild(h);
    var actions = document.createElement('div');
    actions.className = 'fm-spot-actions';
    if (whos.indexOf('everyone') < 0) {
      var toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'fm-spot-btn' + (includeEveryone ? ' active' : '');
      toggle.textContent = includeEveryone ? '✓ Including no-ID-needed days' : '+ Also show no-ID-needed days';
      toggle.addEventListener('click', function () {
        includeEveryone = !includeEveryone;
        apply(curWhos, curDate);
      });
      actions.appendChild(toggle);
    }
    var reset = document.createElement('button');
    reset.type = 'button';
    reset.className = 'fm-spot-btn';
    reset.textContent = 'Show all ✕';
    reset.addEventListener('click', function () {
      includeEveryone = false;
      apply([], curDate);
      syncHash();
    });
    actions.appendChild(reset);
    head.appendChild(actions);
    spotlight.appendChild(head);
    if (matches.length) {
      var wrap = document.createElement('div');
      wrap.className = 'fm-spot-cards';
      matches.forEach(function (node) { node.hidden = false; wrap.appendChild(node); });
      spotlight.appendChild(wrap);
    }
    spotlight.hidden = false;
  }

  function scrollToCalendar() {
    if (!calWrap) return;
    var r = calWrap.getBoundingClientRect();
    if (r.top < 50 || r.top > window.innerHeight * 0.75) {
      calWrap.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  function apply(whos, pickedDate) {
    curWhos = (whos || []).filter(Boolean);
    curDate = pickedDate || '';
    if (!curWhos.length || curWhos.indexOf('everyone') >= 0) includeEveryone = false;
    chips.forEach(function (c) {
      var w = c.dataset.who;
      var active = w ? curWhos.indexOf(w) >= 0 : curWhos.length === 0;
      c.classList.toggle('active', active);
      c.setAttribute('aria-pressed', active ? 'true' : 'false');
    });

    renderSpotlight(curWhos);

    var totalDays = 0, visibleDays = 0, first = null, places = {}, pickedCount = 0;
    var showEvery = !everyBox || everyBox.checked;
    boroBtns.forEach(function (b) {
      var on = b.dataset.boro === curBoro;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    document.querySelectorAll('.fm-card').forEach(function (el) {
      var every = el.classList.contains('fm-every');
      el.hidden = !fitsDated(el.dataset.who, curWhos) || (every && !showEvery) || (curBoro && el.dataset.boro !== curBoro);
      if (!el.hidden && !every) places[el.querySelector('h4').textContent] = 1;
    });
    document.querySelectorAll('.fm-boro').forEach(function (g) { g.hidden = !g.querySelector('.fm-card:not([hidden])'); });
    document.querySelectorAll('.fm-day').forEach(function (d) {
      var any = d.querySelector('.fm-card:not([hidden])');
      var dated = d.querySelector('.fm-card:not(.fm-every):not([hidden])');
      if (dated) { totalDays++; first = first || [d, dated]; }
      var matchesDate = !curDate || d.id === 'd-' + curDate;
      d.hidden = !any || !matchesDate;
      if (!d.hidden) {
        visibleDays++;
        pickedCount = d.querySelectorAll('.fm-card:not([hidden])').length;
      }
    });

    document.querySelectorAll('a.fm-g-on').forEach(function (g) {
      g.classList.toggle('fm-g-off', !fitsDated(g.dataset.who, curWhos));
    });
    document.querySelectorAll('.fm-g[data-date]').forEach(function (g) {
      var sel = g.dataset.date === curDate;
      g.classList.toggle('fm-g-selected', sel);
      g.setAttribute('aria-pressed', sel ? 'true' : 'false');
    });

    if (dateInput) dateInput.value = curDate;
    if (clearSide) clearSide.hidden = !curDate;
    if (banner) {
      banner.hidden = !curDate;
      if (curDate) {
        bannerTitle.textContent = '📅 ' + formatIso(curDate);
        bannerSub.textContent = pickedCount
          ? '· ' + pickedCount + ' free / pay-what-you-wish museum' + (pickedCount === 1 ? '' : 's')
          : '· No special free hours (see always-free museums above/below)';
      }
    }

    var set = function (sel, v) { var el = document.querySelector(sel); if (el) el.textContent = v; };
    set('.fm-n-days', totalDays);
    set('.fm-n-places', Object.keys(places).length);
    set('.fm-next', first ? first[0].dataset.label + ' · ' + first[1].querySelector('h4').textContent : '—');
    document.querySelectorAll('.fm-month').forEach(function (m) { m.hidden = !m.querySelector('.fm-day:not([hidden])'); });
    document.querySelectorAll('.fm-any').forEach(function (s) { s.hidden = !fitsAny(s.dataset.who, curWhos); });
    var emptyEl = document.querySelector('.fm-empty');
    if (emptyEl) emptyEl.hidden = visibleDays > 0 || (spotlight && !spotlight.hidden && !curDate);
  }

  chips.forEach(function (c) {
    c.addEventListener('click', function () {
      var w = c.dataset.who;
      var next;
      if (!w) {
        next = [];
      } else {
        var idx = curWhos.indexOf(w);
        next = curWhos.slice();
        if (idx >= 0) next.splice(idx, 1);
        else next.push(w);
      }
      apply(next, curDate);
      syncHash();
      scrollToCalendar();
    });
  });

  document.querySelectorAll('.fm-g[data-date]').forEach(function (cell) {
    cell.addEventListener('click', function (ev) {
      ev.preventDefault();
      var d = cell.dataset.date;
      apply(curWhos, curDate === d ? '' : d);
      syncHash();
      if (curDate) scrollToCalendar();
    });
  });

  if (dateInput) {
    dateInput.addEventListener('change', function () {
      apply(curWhos, dateInput.value);
      syncHash();
      if (curDate) scrollToCalendar();
    });
  }
  if (everyBox) everyBox.addEventListener('change', function () { apply(curWhos, curDate); syncHash(); });
  boroBtns.forEach(function (b) {
    b.addEventListener('click', function () {
      curBoro = curBoro === b.dataset.boro ? '' : b.dataset.boro;
      apply(curWhos, curDate);
      syncHash();
    });
  });

  [clearSide, clearBanner].forEach(function (btn) {
    if (btn) btn.addEventListener('click', function () { apply(curWhos, ''); syncHash(); });
  });

  function fromHash() {
    var h = location.hash || '';
    var dLink = h.match(/^#d-(\d{4}-\d{2}-\d{2})$/);
    if (dLink) { apply(curWhos, dLink[1]); return; }
    var wm = h.match(/who=([a-z,]+)/);
    var dm = h.match(/date=(\d{4}-\d{2}-\d{2})/);
    var bm = h.match(/boro=([^&]+)/);
    curBoro = bm ? decodeURIComponent(bm[1]) : '';
    if (everyBox) everyBox.checked = !/every=0/.test(h);
    apply(wm ? wm[1].split(',') : [], dm ? dm[1] : '');
  }
  window.addEventListener('hashchange', fromHash);
  if (/who=|date=|boro=|every=|^#d-/.test(location.hash)) fromHash();
})();
</script>"""
JS = js("nyc")
