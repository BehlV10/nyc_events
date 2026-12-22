"""'Before you go' notes for the weekend and outdoor pages: rain in the forecast and weekend subway work.

refresh() runs during the scrape (scrapers.get_all_events) and saves .cache/travel_notes.json:
- the daily rain chance for the next week (Open-Meteo, Central Park), and
- planned subway work this weekend from the MTA's public alerts feed (suspensions and reroutes:
  the changes that send someone to a different line, not skipped stops).
Pages only read that file (box_html), so building a page never touches the network, and a page
built without the file simply has no box.
"""
import html
import json
import os
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

EASTERN = ZoneInfo("America/New_York")
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "travel_notes.json")
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MTA_ALERTS_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fsubway-alerts.json"
MTA_LINK = "https://www.mta.info/alerts"
RAIN_LIKELY = 60          # % chance of rain that earns a warning
MAJOR_TYPES = ("Planned - Suspended", "Planned - Part Suspended", "Planned - Reroute")
MAX_CHANGES = 10
_ROUTE_TOKEN = re.compile(r"\[([A-Z0-9]{1,2})\]")


def weekend_window(today):
    """(start, end) of the coming (or current) weekend: Friday 9 PM to Monday 5 AM, Eastern."""
    wd = today.weekday()   # Mon 0 .. Sun 6: Mon-Fri look ahead to Friday, Sat/Sun back to it
    friday = today + timedelta(days=4 - wd) if wd <= 4 else today - timedelta(days=wd - 4)
    start = datetime.combine(friday, dtime(21, 0), tzinfo=EASTERN)
    end = datetime.combine(friday + timedelta(days=3), dtime(5, 0), tzinfo=EASTERN)
    return start, end


def fetch_rain(session=None, days=7):
    """{date iso: max % chance of rain} for the next `days` days."""
    s = session or requests
    r = s.get(FORECAST_URL, params={"latitude": 40.78, "longitude": -73.96, "timezone": "America/New_York",
                                    "daily": "precipitation_probability_max", "forecast_days": days}, timeout=15)
    r.raise_for_status()
    daily = r.json().get("daily") or {}
    return {d: p for d, p in zip(daily.get("time") or [], daily.get("precipitation_probability_max") or [])
            if p is not None}


def _text(alert, key):
    for t in (alert.get(key) or {}).get("translation") or []:
        if t.get("language") in (None, "en") and t.get("text"):
            return t["text"].strip()
    return ""


def subway_changes(feed, start, end):
    """Major planned work active at any point in [start, end): [{"routes": [...], "text": ...}]."""
    lo, hi = start.timestamp(), end.timestamp()
    out, seen = [], set()
    for ent in feed.get("entity") or []:
        alert = ent.get("alert") or {}
        kind = (alert.get("transit_realtime.mercury_alert") or {}).get("alert_type") or ""
        if kind not in MAJOR_TYPES:
            continue
        if not any(int(p.get("start") or 0) < hi and int(p.get("end") or hi) > lo
                   for p in alert.get("active_period") or []):
            continue
        text = _text(alert, "header_text")
        if not text or text in seen:
            continue
        seen.add(text)
        routes = []
        for ie in alert.get("informed_entity") or []:
            rid = ie.get("route_id")
            if rid and rid not in routes:
                routes.append(rid)
        out.append({"routes": routes, "text": text, "type": kind})
    out.sort(key=lambda c: (MAJOR_TYPES.index(c["type"]), c["routes"][:1], c["text"]))
    return out[:MAX_CHANGES]


def refresh(path=CACHE_PATH, session=None, now=None):
    """Fetch both and save them. Each half is kept from the last save when its fetch fails."""
    now = now or datetime.now(EASTERN)
    old = load(path) or {}
    notes = {"saved_at": now.isoformat()}
    try:
        notes["rain"] = fetch_rain(session)
    except Exception as e:
        print(f"travel notes: forecast unavailable ({e})")
        notes["rain"] = old.get("rain") or {}
    start, end = weekend_window(now.date())
    try:
        s = session or requests
        r = s.get(MTA_ALERTS_URL, timeout=30)
        r.raise_for_status()
        notes["subway"] = {"weekend_of": start.date().isoformat(), "changes": subway_changes(r.json(), start, end)}
    except Exception as e:
        print(f"travel notes: MTA alerts unavailable ({e})")
        notes["subway"] = old.get("subway") or {}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(notes, f, indent=1)
    return notes


def load(path=CACHE_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _day_label(d, today):
    return "Today" if d == today else ("Tomorrow" if d == today + timedelta(days=1) else d.strftime("%A"))


CSS = """
.before-you-go { border:1px solid var(--border, #d0d7de); border-radius:12px; padding:12px 16px; margin:12px 0 18px;
  background:var(--card, transparent); font-size:.95rem; line-height:1.5; }
.before-you-go summary { cursor:pointer; min-height:28px; line-height:28px; }
.before-you-go[open] summary { margin-bottom:6px; }
.before-you-go ul { margin:4px 0 0; padding-left:18px; }
.before-you-go .byg-route { display:inline-block; min-width:1.4em; text-align:center; font-weight:700;
  border-radius:999px; padding:0 .35em; margin-right:2px; border:1px solid currentColor; font-size:.85em; }
.before-you-go .byg-more { color:var(--muted, #57606a); font-size:.9rem; margin:6px 0 0; }
"""


def box_html(notes, days, subway=False, today=None, now=None):
    """The 'Before you go' box for a page covering `days` (dates), or "" when there's nothing to say.

    Lists days in `days` with a likely chance of rain, and (subway=True) the weekend's planned work
    when the saved notes are for this weekend."""
    if not notes:
        return ""
    now = now or datetime.now(EASTERN)
    today = today or now.date()
    first = today + timedelta(days=1) if (now.date() == today and now.hour >= 18) else today  # evening: today is done
    rain = notes.get("rain") or {}
    wet = [(d, rain[d.isoformat()]) for d in sorted(days)
           if d >= first and (rain.get(d.isoformat()) or 0) >= RAIN_LIKELY]
    items = [f"☔ {_day_label(d, today)}: {p}% chance of rain, so check outdoor events before heading out."
             for d, p in wet]
    changes = []
    if subway:
        sub = notes.get("subway") or {}
        start, _ = weekend_window(today)
        if sub.get("weekend_of") == start.date().isoformat():
            changes = sub.get("changes") or []
    if not items and not changes:
        return ""
    short = []
    if wet:
        names = [_day_label(d, today) for d, _ in wet]
        short.append("☔ Rain likely " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]))
    if changes:
        short.append(f"🚇 {len(changes)} subway change{'s' if len(changes) != 1 else ''}")
    parts = ['<details class="before-you-go"><summary><strong>Before you go</strong> ' + html.escape(" · ".join(short)) + "</summary>"]
    if items:
        parts.append("<ul>" + "".join(f"<li>{html.escape(t)}</li>" for t in items) + "</ul>")
    if changes:
        parts.append("<p><strong>🚇 Subway changes this weekend</strong></p><ul>")
        for c in changes:
            text = html.escape(c["text"])
            if _ROUTE_TOKEN.search(text):   # "[C] is suspended - take [A][F]": the tokens become badges
                text = _ROUTE_TOKEN.sub(lambda m: f'<span class="byg-route">{m.group(1)}</span>', text)
            else:
                text = "".join(f'<span class="byg-route">{html.escape(r)}</span>' for r in c["routes"][:4]) + " " + text
            parts.append(f"<li>{text}</li>")
        parts.append(f'</ul><p class="byg-more">Times and details: <a href="{MTA_LINK}" rel="noopener">MTA service alerts</a>.</p>')
    parts.append("</details>")
    return "".join(parts)
