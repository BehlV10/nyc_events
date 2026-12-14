"""The Tiny Cupboard's game bar & meetups schedule (tinycupboardgames.com/meetups-groups).

The site has no feed and its HTML is an empty shell: the schedule is a function inside the JavaScript
bundle that builds each day's list from the weekday, one-off nights and many dated exceptions ("every
other Thursday from Sep 24, except Dec 17"). Rather than guess at those rules, this cuts the function out
of the bundle and runs it for each day in a bare V8 isolate (mini-racer), which has no network, files or
host objects, with a time and memory limit. The comedy club next door has its own calendar
(scrape_tiny_cupboard in scrapers.py), so its stand-up shows and nightly comedy open mic are left out here.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
PAGE_URL = "https://tinycupboardgames.com/meetups-groups"
VENUE = "The Tiny Cupboard"
ADDRESS = "10 Cooper St, Brooklyn, NY 11207"
LAT, LNG = 40.6836, -73.9112

_PAGE_TITLE = "Weekly Schedule | The Tiny Cupboard"
_BUNDLE_RE = re.compile(r'<script[^>]+src="(/assets/[^"]+\.js)"')
_ONE_OFFS_RE = re.compile(r'([\w$]+)=\{"20\d\d-\d\d-\d\d":\[\{')

# On the comedy club's own calendar already, with a ticket page per show.
_COMEDY_CLUB_RE = re.compile(r"(?i)^(?:stand[- ]?up comedy|open mic)$|romance is visually impaired")
# The name their Eventbrite page gives the same night, so the two listings merge.
_SAME_AS = {"Bring Your Own Book Club": "Brooklyn Book Club: Bring Your Own Book"}
_NOT_AN_EVENT_RE = re.compile(r"(?i)\bclosed\b|\bprivate event\b")
_EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍\U000E0000-\U000E007F]+")
_FREE_RE = re.compile(r"(?i)\bfree\b(?! (?:drink|parking))")
_PRICE_RE = re.compile(r"\$\d+(?:\.\d\d)?")
_CLOCK_RE = re.compile(r"(?i)^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)")

# Everything the function borrows from the rest of the bundle resolves to one stand-in. Only the date
# formatter matters, and it is recognised by its arguments, as its minified name changes every deploy.
_RUNNER = """
(function () {
  const pad = n => String(n).padStart(2, "0");
  const iso = d => d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
  const helper = (...a) => a[0] instanceof Date && a[1] === "yyyy-MM-dd" ? iso(a[0]) : undefined;
  const outside = new Proxy({}, {
    has: (t, k) => typeof k === "string" && !(k in globalThis),
    get: (t, k) => k === Symbol.unscopables ? undefined : k in t ? t[k] : helper,  // its own vars land in t
  });
  const [oneOffs, day] = new Function("outside", "with (outside) { var %(source)s; return [%(one_offs)s, %(day)s]; }")(outside);
  return JSON.stringify(%(dates)s.map(([y, m, d]) => {
    const when = new Date(y, m - 1, d);
    const special = (oneOffs[iso(when)] || []).map(e => e.title);
    return day(when).map(e => ({date: iso(when), title: e.title, time: e.time, description: e.description,
                                link: e.rsvpLink, one_off: special.includes(e.title)}));
  }).flat());
})()
"""


def schedule_source(bundle):
    """(JavaScript, one-offs name, day function name) of the schedule page's data, cut out of the bundle."""
    title = bundle.find(_PAGE_TITLE)
    end = bundle.rfind("};return ", 0, title) if title > 0 else -1
    starts = list(_ONE_OFFS_RE.finditer(bundle, 0, end)) if end > 0 else []
    if not starts:
        raise ValueError("The Tiny Cupboard: schedule not found in the site's bundle")
    source = bundle[starts[-1].start():end + 1]
    switch = re.search(r"switch\(([\w$]+)\.getDay\(\)\)", source)
    funcs = re.findall(r",([\w$]+)=\(?%s\)?=>\{" % re.escape(switch.group(1)), source[:switch.start()]) if switch else []
    if not funcs:
        raise ValueError("The Tiny Cupboard: schedule function not found in the site's bundle")
    return source, starts[-1].group(1), funcs[-1]


def run_schedule(bundle, days):
    """The site's own list for each date in `days`: [{date, title, time, description, link, one_off}]."""
    from py_mini_racer import MiniRacer  # only this source needs it

    source, one_offs, day = schedule_source(bundle)
    # The source goes in as a JSON string body, so nothing in it can end the string early.
    script = _RUNNER % {"source": json.dumps(source)[1:-1], "one_offs": one_offs, "day": day,
                        "dates": json.dumps([[d.year, d.month, d.day] for d in days])}
    return json.loads(MiniRacer().eval(script, timeout_sec=10, max_memory=200_000_000))


def _clock(text):
    m = _CLOCK_RE.match(text or "")
    if not m:
        return None
    return int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0), int(m.group(2) or 0)


def _link(href):
    """The event's own page. A Discord invite says nothing about the night, so the schedule stands in."""
    if not href or "discord." in href:
        return PAGE_URL
    return urljoin(PAGE_URL, href)


def to_events(rows, cancelled=lambda day, name: False):
    """Event dicts from run_schedule rows. `cancelled` drops weekly nights on holidays, not one-offs."""
    events = []
    for r in rows:
        name = re.sub(r"\s+", " ", _EMOJI_RE.sub(" ", r.get("title") or "")).strip()
        name = _SAME_AS.get(name, name)
        times = re.split(r"\s*[-–]\s*", r.get("time") or "")
        start = _clock(times[0])
        if not name or not start or _COMEDY_CLUB_RE.search(name) or _NOT_AN_EVENT_RE.search(name):
            continue
        day = date.fromisoformat(r["date"])
        if not r.get("one_off") and cancelled(day, name):
            continue
        begins = datetime(day.year, day.month, day.day, *start, tzinfo=EASTERN)
        desc = r.get("description") or ""
        price = _PRICE_RE.search(desc)
        e = {
            "name": name, "date": begins.astimezone(timezone.utc).isoformat(), "url": _link(r.get("link")),
            "venue": VENUE, "address": ADDRESS, "lat": LAT, "lng": LNG, "description": desc,
            "price": price.group(0) if price else "Free" if _FREE_RE.search(f"{name} {desc}") else None,
        }
        stop = _clock(times[1]) if len(times) > 1 else None
        if stop:
            next_day = day + timedelta(days=1) if stop <= start else day
            e["end"] = datetime(next_day.year, next_day.month, next_day.day, *stop,
                                tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
        events.append(e)
    return events


def fetch(get, days, cancelled=lambda day, name: False):
    """`get(url)` returns a page's text. Raises when the site changes shape, so earlier listings are kept."""
    bundle = _BUNDLE_RE.search(get(PAGE_URL))
    if not bundle:
        raise ValueError("The Tiny Cupboard: no script bundle on the schedule page")
    events = to_events(run_schedule(get(urljoin(PAGE_URL, bundle.group(1))), days), cancelled)
    if not events:
        raise ValueError("The Tiny Cupboard: the schedule came back empty")
    return events
