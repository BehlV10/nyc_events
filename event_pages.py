"""One page per event, for Google's event results: /e/<slug>/.

Google's event search experience only uses pages about a single event (a "leaf page" with its own
URL and Event markup); it ignores Event markup on list pages like the calendar and the guides. These
pages exist mainly for search: the calendar's cards still link straight to each event's own listing,
so a click on the site never gains a step. Someone who finds an event on Google lands here, sees the
date, place and price, and goes on to the organizer's page with one button.

- One page per series: a show that repeats at the same venue ("New York Comedy Club Presents" at the
  same club) is one page listing its upcoming dates, with one Event item per date. The URL comes from
  the name and venue only, so it stays the same from day to day and keeps what it has earned in search.
- Built from the same deduplicated events as the cards, so a page never says more than a card does,
  and each one tells the reader to check the organizer's page before going.
- Past dates drop off at the next build, and a series with no dates left in the window loses its page
  (and its sitemap entry), so Google stops showing it.
- What the organizer's page doesn't have: the nearest subway stations, a map, and what else is on around it that
  night (class Around), the closest Michelin-listed restaurants (michelin.py), plus the act's other dates. A page without a photo opens with the map, and one without a
  description with what we know about the venue (venue_info.json).
- Share sends the organizer's own link: it has the tickets and stays right when a time changes. Only when that link
  isn't about this one event (a venue's calendar, a search) does it send this page (own_link).
- Size: Cloudflare Pages takes up to 20,000 files per deploy and the site already ships about 2,600,
  so pages are made for the next WINDOW_DAYS days, nearest first, at most MAX_PAGES. The pages carry
  nothing that changes by the hour, so a deploy only uploads the pages whose event, or evening, changed.

Day pages (/e/ and /e/<date>/) list every event page by date, so crawlers can reach each one by links as
well as through the sitemap. They are noindex: the calendar and the guides are the pages meant to rank
for "events today" searches.
"""
import calendar
import collections
import hashlib
import json
import math
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote, quote_plus, urlparse

import hub_theme
import seo
import sitemaps
from newsletter import newsletter_signup_html
from scrapers import EASTERN

SLUG = "e"
WINDOW_DAYS = 30
MAX_PAGES = 8000
MAX_DATES = 12          # dates listed (and marked up) on one page
_SKIP_CATEGORIES = ("services", "dance class")
NEARBY_MILES = 0.6           # about a 15 minute walk
SUBWAY_MILES = 0.75
# MTA Subway Stations, data.ny.gov/resource/39hk-dx4f: [name, daytime routes, complex id, lat, lng] per platform group
SUBWAY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nyc_subway.json")
NEW_URLS_FILE = os.path.join(".cache", "indexnow_new_urls.txt")


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _slugify(text, limit):
    s = (text or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limit].rstrip("-")


def series_key(e):
    return (_norm(e.get("name")), _norm(e.get("venue") or e.get("_source_venue")))


def event_slug(e):
    """Stable URL slug from the event's name and venue, with a short hash so two series never collide."""
    from venue_pages import display_venue

    name, venue = series_key(e)
    digest = hashlib.sha1(f"{name}|{venue}".encode("utf-8")).hexdigest()[:6]
    parts = [_slugify(e.get("name"), 60) or "event"]
    vslug = _slugify(display_venue(e.get("venue") or ""), 30)
    if vslug and vslug not in parts[0]:
        parts.append(vslug)
    parts.append(digest)
    return "-".join(parts)


def tag_pages(events, pages):
    """Mark each event with its page's slug, so the guides' details panel can fetch its picture and description."""
    slugs, links = {series_key(p["events"][0]): slug for slug, p in pages.items()}, link_counts(pages)
    for e in events:
        slug = slugs.get(series_key(e))
        if slug:
            e["_page_slug"] = slug
            e["_share_page"] = not own_link(e.get("url"), links)


def event_page_index(dated, now=None, window_days=WINDOW_DAYS, max_pages=MAX_PAGES):
    """{slug: {"slug", "events": [...]}} for events in the next window_days, nearest series first.
    Skips movie showtimes, classes and services, sold-out listings and places outside the five boroughs."""
    from template import _event_city, listing_sold_out
    from venues_geo import resolve_event_geo

    now = now or datetime.now(EASTERN)
    end = now + timedelta(days=window_days)
    out, by_key, outside = {}, {}, set()
    for e in seo._upcoming(dated, live=True, now=now):
        t = e.get("_time")
        if not t or t > end:
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or listing_sold_out(e):
            continue
        if not (e.get("name") or "").strip() or not e.get("url"):
            continue
        key = series_key(e)
        if key in outside:
            continue
        page = by_key.get(key)
        if page is None:
            if len(out) >= max_pages:
                continue
            venue = e.get("venue") or e.get("_source_venue") or ""
            if _event_city(venue, e.get("_source_venue"), geo=resolve_event_geo(e), event=e) in ("other",):
                outside.add(key)
                continue
            slug = event_slug(e)
            page = by_key[key] = out[slug] = {"slug": slug, "events": []}
        if len(page["events"]) < MAX_DATES:
            page["events"].append(e)
    return out


def event_href(slug, prefix="../../"):
    return f"{prefix}{SLUG}/{slug}/"


def _when(e):
    t = e["_time"]
    if e.get("_time_unknown") or not (t.hour or t.minute):
        return t.strftime("%a, %b %-d") + (" · all day" if e.get("all_day") else " · time TBA")
    return t.strftime("%a, %b %-d · %-I:%M %p").replace(":00 ", " ")


def _end_time(e):
    """When it ends, if the source says and it fits one evening."""
    from scrapers import plausible_end

    if e.get("_time_unknown") or e.get("all_day"):
        return None
    end = plausible_end(e["_time"], e.get("end") or e.get("ends_at"))
    end = datetime.fromisoformat(end).astimezone(EASTERN) if end else None
    # 11:55 PM is a calendar's way of staying on one day: Terra Blues' own text says "Band plays until 2 AM"
    return None if end and end.hour == 23 and end.minute >= 50 else end


def _clock(t):
    return t.strftime("%-I:%M %p").replace(":00 ", " ")


def _when_to_end(e):
    """"Mon, Dec 21 · 10 PM – 11:55 PM", or as _when when there is no end time."""
    end = _end_time(e)
    return _when(e) + (f" – {_clock(end)}" if end else "")


def _timed(e):
    return not e.get("_time_unknown") and bool(e["_time"].hour or e["_time"].minute)


def _miles(a, b):
    r = math.pi / 180
    x = (b[1] - a[1]) * r * math.cos((a[0] + b[0]) / 2 * r)
    return math.hypot(x, (b[0] - a[0]) * r) * 3959


def _walk_min(miles):
    """Minutes on foot: streets run about a quarter longer than the straight line, at 3 mph."""
    return max(1, round(miles * 1.25 * 20))


def _pin(e):
    """(lat, lng) good enough to measure walks from, or None."""
    import nyc_geo
    from venues_geo import resolve_event_geo

    geo = resolve_event_geo(e)
    if not geo or nyc_geo.is_rounded(geo["lat"], geo["lng"]) or nyc_geo.is_placeholder(geo["lat"], geo["lng"]):
        return None
    return geo["lat"], geo["lng"]


_stations = None


def subway_near(pin, limit=2):
    """[(station, [routes], minutes on foot)] for the closest stations, one row per station complex."""
    global _stations
    if _stations is None:
        try:
            with open(SUBWAY_FILE, encoding="utf-8") as f:
                _stations = json.load(f)
        except (OSError, ValueError):
            _stations = []
    if not pin:
        return []
    near, routes = {}, collections.defaultdict(list)
    for name, lines, cid, lat, lng in _stations:
        routes[cid] += [x for x in lines.split() if x not in routes[cid]]
        d = _miles(pin, (lat, lng))
        if d <= SUBWAY_MILES and d < near.get(cid, (9,))[0]:
            near[cid] = (d, name)
    return [(name, sorted(routes[cid]), _walk_min(d)) for cid, (d, name) in sorted(near.items(), key=lambda x: x[1])[:limit]]


def link_counts(pages):
    """How many different series each outgoing link serves: a link two series share is a calendar."""
    return collections.Counter(u for p in pages.values() for u in {e.get("url") for e in p["events"]})


def own_link(url, links=None):
    """True when an organizer's link is about this one event, so it's the one to share."""
    from template import _is_generic_link

    if not url or (links and links[url] > 1):
        return False
    u = urlparse(url)
    if re.search(r"(?:id|event|showing)[=-]\w*\d{3}", f"{u.query}#{u.fragment}", re.I):
        return True  # one event inside a calendar page: sonyhall.com/shows/?eid=TWL1484845
    if _is_generic_link(url) or u.path.startswith("/calendar/ical/"):
        return False
    return not ("google." in u.netloc and "/search" in u.path) and not re.search(
        r"^/(?:[\w-]+/)?(?:events?|calendar|shows?|schedule|whats-on|tickets|programs?)/?$", u.path, re.I)


# Words that make a night, not an act: a title of only these is on in every other bar.
_FORMAT_WORDS = set("""a an and at the of in on for to with by live music show shows night nights nite open mic stage jam session
    sessions karaoke trivia quiz bingo comedy standup stand up improv jazz blues rock pop latin salsa dj djs dance dancing party
    brunch happy hour concert band bands trio quartet quintet duo group orchestra ensemble late early set sets weekly monthly
    monday tuesday wednesday thursday friday saturday sunday mondays tuesdays wednesdays thursdays fridays saturdays sundays
    new year years eve nye day holiday christmas special free nyc york city brooklyn queens bronx harlem manhattan presents
    all star stars best mixer social showcase irish trad traditional acoustic musical evening disco burlesque drag guestlist merry xmas""".split())


def act_name(e):
    """Who is playing, from the start of a music, comedy or theater title ("Jr Mack Band" from "Jr Mack Band | Late
    Set"), or "" when the title only names a kind of night."""
    if e.get("category") not in ("music", "clubbing", "classical", "comedy", "theater", "stage"):
        return ""
    head = re.split(r"\s*[|:–—(\[]\s*|\s+-\s+|\s+(?:w/|with|feat\.?|ft\.?|featuring|at|live at|presents)\s+", (e.get("name") or "").strip(), maxsplit=1, flags=re.I)[0]
    words = _norm(head).split()
    own = [w for w in words if w not in _FORMAT_WORDS and not w.isdigit()]
    return head if len(words) >= 2 and sum(map(len, own)) >= 5 else ""


class Around:
    """What else is on around each event, from the events that have pages."""

    def __init__(self, pages, now=None):
        from scrapers import category_bucket
        from venue_pages import display_venue, street_line
        from venues_geo import resolve_event_geo

        self.links = link_counts(pages)
        self.by_day, self.by_venue, self.by_act = (collections.defaultdict(list) for _ in range(3))
        streets = collections.defaultdict(collections.Counter)
        for slug, p in pages.items():
            for e in p["events"]:
                venue = display_venue(e.get("venue") or e.get("_source_venue") or "")
                street = street_line(e) or street_line({"venue": e.get("venue"), "address": (resolve_event_geo(e) or {}).get("address")})
                if street:
                    streets[_norm(venue)][street] += 1
                if not venue:
                    continue
                row = {"e": e, "slug": slug, "t": e["_time"], "pin": _pin(e), "venue": venue, "vkey": _norm(venue),
                       "name": (e.get("name") or "").strip(), "bucket": category_bucket(e.get("category")),
                       "kids": e.get("category") in ("family", "kids"), "timed": _timed(e)}
                self.by_day[e["_time"].date()].append(row)
                self.by_venue[row["vkey"]].append(row)
                act = act_name(e)
                if act:
                    self.by_act[_norm(act)].append(row)
        self.streets = {v: c.most_common(1)[0][0] for v, c in streets.items() if len(c) == 1 or c.most_common(1)[0][1] >= 2}
        for rows in [r for d in (self.by_day, self.by_venue, self.by_act) for r in d.values()]:
            rows.sort(key=lambda r: (r["t"], r["name"].lower(), r["slug"]))

    def street(self, venue):
        return self.streets.get(_norm(venue), "")

    def at_venue(self, page, venue, limit=5):
        """The next other shows there, one row per show."""
        out, seen = [], {page["slug"]}
        for r in self.by_venue.get(_norm(venue), ()):
            if r["slug"] not in seen and r["t"] >= page["events"][0]["_time"] - timedelta(hours=12):
                seen.add(r["slug"])
                out.append(r)
        return out[:limit]

    def more_dates(self, page, venue, limit=4):
        """The same act's next shows in other rooms. A name on at many venues ("Open Stage") is a format, not an act."""
        rows = self.by_act.get(_norm(act_name(page["events"][0]) or ""), ())
        if len({r["vkey"] for r in rows}) > 4:
            return []
        pin, here = _pin(page["events"][0]), set(_norm(venue).split())

        def same_place(r):  # one house under two names: "Beacon Theatre - New York", "Stern Auditorium" at Carnegie Hall
            there = set(r["vkey"].split())
            return here <= there or there <= here or (pin and r["pin"] and _miles(pin, r["pin"]) < 0.06)

        out, seen = [], {page["slug"]}
        for r in rows:
            if r["slug"] not in seen and not same_place(r):
                seen.add(r["slug"])
                out.append(r)
        return out[:limit]

    def that_night(self, page, venue):
        """(before, after, similar): what's a short walk away an hour or more either side, and the same kind of
        event starting around the same time. At most one row per venue in each."""
        e, timed = page["events"][0], _timed(page["events"][0])
        from scrapers import category_bucket
        from template import event_genre

        t, pin, vkey = e["_time"], _pin(e), _norm(venue)
        bucket, genre, kids = category_bucket(e.get("category")), event_genre(e), e.get("category") in ("family", "kids")
        rows = [dict(r, gap=(r["t"] - t).total_seconds() / 3600, mi=_miles(pin, r["pin"]) if pin and r["pin"] else None)
                for r in self.by_day.get(t.date(), ())
                if r["timed"] and r["slug"] != page["slug"] and r["vkey"] != vkey and r["kids"] == kids]
        end = _end_time(e)
        done = max(1.0, (end - t).total_seconds() / 3600 - 0.25) if end else 1.5
        used, names = set(), {_norm(e.get("name"))}

        def pick(cands, limit):
            out, venues = [], set()
            for r in cands:
                n = _norm(r["name"])
                if r["slug"] in used or r["vkey"] in venues or n in names:
                    continue
                used.add(r["slug"])
                names.add(n)
                venues.add(r["vkey"])
                out.append(r)
                if len(out) == limit:
                    break
            return out

        close = sorted((r for r in rows if r["mi"] is not None and r["mi"] <= NEARBY_MILES), key=lambda r: (round(r["mi"], 2), r["t"], r["slug"]))
        before = pick([r for r in close if -4 <= r["gap"] <= -1], 3) if timed else []
        after = pick([r for r in close if done <= r["gap"] <= done + 3], 3) if timed else []
        alike = [r for r in rows if r["bucket"] == bucket and (abs(r["gap"]) <= 2 or not timed)]
        same = lambda r: 0 if (genre and event_genre(r["e"]) == genre) or (not genre and r["e"].get("category") == e.get("category")) else 1
        similar = pick(sorted(alike, key=lambda r: (same(r), round(r["mi"], 2) if r["mi"] is not None else 99, r["t"], r["slug"])), 4)
        return tuple(sorted(x, key=lambda r: (r["t"], r["slug"])) for x in (before, after, similar))


def _source_name(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _price_line(e):
    from template import _is_event_free

    if _is_event_free(e):
        return "Free"
    return str(e.get("price") or "").strip()[:60]


def _ld_events(page, site_url, path):
    items = []
    canonical = seo.page_url(path, site_url)
    for e in page["events"]:
        item = seo.event_schema(e, site_url)
        if not item:
            continue
        item["@context"] = "https://schema.org"
        item["url"] = canonical
        img = seo.schema_url(e.get("image") or e.get("page_image"))
        if img:
            item["image"] = [img]
        if _end_time(e):
            item["endDate"] = _end_time(e).isoformat()
        if not e.get("description") and e.get("about"):
            item["description"] = e["about"][:300]
        src = seo.schema_url(e.get("url") or e.get("link"))
        if "offers" not in item:  # still say where tickets and details are, without inventing a price
            item["offers"] = seo.event_offer(e, src or canonical)
        elif not src:
            item["offers"]["url"] = canonical
        items.append(item)
    return items


_PAGE_CSS = """
  .ev-star { display:inline-flex; align-items:center; gap:8px; min-height:44px; padding:0 18px; margin-left:8px; border:1px solid var(--border);
    border-radius:999px; background:var(--card); font-weight:700; font-size:15px; vertical-align:middle; } .ev-star-i { font-size:18px; }
  main { max-width:760px; margin:0 auto; padding:24px 20px 40px; }
  .crumbs { font-size:13px; color:var(--muted); margin:0 0 14px; }
  .crumbs a { color:var(--muted); }
  main h1 { margin:0 0 8px; }
  .where { color:var(--muted); margin:0 0 18px; }
  .where a { color:var(--accent); }
  .ev-hero { width:auto; max-width:100%; max-height:420px; border-radius:12px; margin:0 0 18px; display:block; }
  @media (max-width:640px) { .ev-hero { margin-inline:auto; } }   /* a tall poster sits in the middle, with no blank strip on one side */
  .facts { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 16px; margin:0 0 18px; }
  .facts dt { font-size:14px; color:var(--muted); margin-top:10px; }
  .facts dt:first-child { margin-top:0; }
  .facts dd { margin:2px 0 0; }
  .dates { list-style:none; margin:0; padding:0; }
  .dates li { padding:2px 0; }
  .go { display:inline-block; background:var(--accent); color:#0c0e14; font-weight:700; text-decoration:none;
        padding:12px 20px; border-radius:10px; margin:4px 0 8px; }
  [data-theme="light"] .go { color:#fff; }
  .go:hover { filter:brightness(1.08); }
  .acts { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 20px; }
  .acts .go { margin:0; } .acts .ev-star { margin-left:0; }
  .act { display:inline-flex; align-items:center; min-height:44px; padding:0 18px; border:1px solid var(--border); border-radius:999px;
    background:var(--card); color:var(--fg); font:inherit; font-weight:700; font-size:15px; cursor:pointer; text-decoration:none; }
  .act:hover { border-color:var(--accent); }
  .cal .y { display:none; }
  .cal { position:relative; } .cal summary { list-style:none; } .cal summary::-webkit-details-marker { display:none; }
  .cal div { position:absolute; z-index:5; top:50px; left:0; min-width:190px; background:var(--card); border:1px solid var(--border);
    border-radius:12px; padding:6px; box-shadow:0 12px 34px rgba(0,0,0,.35); }
  .cal div a, .cal div button { display:block; width:100%; box-sizing:border-box; text-align:left; padding:11px 12px; border:0; background:none; color:var(--fg);
    font:inherit; font-size:15px; text-decoration:none; cursor:pointer; border-radius:8px; }
  .cal div a:hover, .cal div button:hover { background:var(--card-hover); }
  .act[hidden], .night[hidden] { display:none; }
  .when1 { font-size:17px; font-weight:600; margin:0 0 14px; }
  @media (max-width:520px) { .acts .go { width:100%; box-sizing:border-box; text-align:center; padding:12px; } .acts .act, .acts .ev-star { padding:0 14px; } .cal .x { display:none; } .cal .y { display:inline; } }
  .dates a { color:var(--accent); font-size:14px; margin-left:8px; }
  main h2 { font-size:19px; margin:28px 0 10px; }
  .facts a { color:var(--accent); }
  .sub { display:block; margin-top:4px; } .rt { display:inline-block; min-width:20px; padding:0 5px; box-sizing:border-box; text-align:center; border-radius:10px;
    background:#4d5357; color:#fff; font-size:12px; font-weight:700; line-height:20px; margin-right:3px; }
  .r1 { background:#d82233; } .r4 { background:#009952; } .r7 { background:#9a38a1; } .rA { background:#0062cf; } .rB { background:#eb6800; color:#000; }
  .rG { background:#799534; color:#000; } .rJ { background:#8e5c33; } .rL { background:#7c858c; color:#000; } .rN { background:#f6bc26; color:#000; } .rSIR { background:#08179c; }
  .ev-map.top { margin:0 0 18px; }
  .ev-map { position:relative; height:240px; max-width:720px; overflow:hidden; border:1px solid var(--border); border-radius:12px; background:var(--card); }
  .ev-map img { position:absolute; max-width:none; } .ev-map > a, .tiles { position:absolute; inset:0; }
  [data-theme="dark"] .tiles, :root:not([data-theme]) .tiles { filter:invert(.92) hue-rotate(180deg) saturate(.6); }
  .ev-map .dot { position:absolute; left:50%; top:50%; width:18px; height:18px; margin:-11px 0 0 -11px; border:3px solid #fff; border-radius:50%; background:#e5383b; box-shadow:0 1px 6px rgba(0,0,0,.6); }
  .ev-map small { position:absolute; right:0; bottom:0; padding:2px 6px; font-size:12px; background:rgba(255,255,255,.85); color:#222; } .ev-map small a { color:#222; }
  .rows { list-style:none; margin:0; padding:0; }
  .rows a { display:flex; gap:12px; align-items:center; padding:10px 0; border-top:1px solid var(--border); color:var(--fg); text-decoration:none; overflow-wrap:anywhere; }
  .rows a > div { min-width:0; }
  .pic { position:relative; flex:none; width:52px; height:52px; border-radius:10px; overflow:hidden; display:flex; align-items:center; justify-content:center;
    background:hsl(var(--h) 55% 55% / .16); color:hsl(var(--h) 70% 72%); }
  [data-theme="light"] .pic { background:hsl(var(--h) 60% 50% / .12); color:hsl(var(--h) 55% 34%); }
  .pic svg { width:22px; height:22px; } .pic img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .chips { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 16px; padding:0; list-style:none; }
  .chips a, .chips span { display:inline-block; padding:5px 12px; border:1px solid var(--border); border-radius:999px; background:var(--card); color:var(--fg); font-size:14px; text-decoration:none; }
  .chips a:hover { border-color:var(--accent); }
  .v-about { margin:0 0 6px; } .v-links { margin:0 0 22px; font-size:14px; color:var(--muted); } .v-links a { color:var(--accent); }
  .rows li:first-child a { border-top:0; } .rows a:hover b { color:var(--accent); }
  .rows div span { display:block; font-size:14px; color:var(--muted); }
  .eat li { display:flex; align-items:center; gap:12px; border-top:1px solid var(--border); } .eat li:first-child { border-top:0; }
  .eat li > a:first-child { flex:1; min-width:0; border-top:0; } .eat .act { flex:none; font-size:14px; padding:0 14px; }
  .rows-t { font-size:14px; color:var(--muted); margin:14px 0 0; }
  .check { font-size:14px; color:var(--muted); margin:0 0 22px; }
  .about { white-space:pre-line; margin:0 0 22px; }
  .more { font-size:14px; }
  .more a { color:var(--accent); }
  footer { max-width:760px; margin:0 auto; padding:20px; font-size:13px; color:var(--muted); }
  footer a { color:var(--muted); }
"""


def _meta(title, description, path, site_url, image=None, noindex=False):
    """Head tags without the hourly OG image version seo.build_seo_meta_tags adds, so an unchanged
    page is byte-for-byte the same from build to build and isn't uploaded again."""
    canonical = seo.page_url(path, site_url)
    img = image or seo.page_url("og-image.jpg", site_url)
    robots = "noindex, follow" if noindex else "index, follow, max-snippet:-1, max-image-preview:large"
    t, d = escape(title), escape(description)
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{escape(canonical)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{seo.SITE_NAME}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(img)}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{escape(seo.page_url('favicon.ico', site_url))}" sizes="48x48">
<link rel="icon" href="{escape(seo.page_url('favicon.svg', site_url))}" type="image/svg+xml">"""


def _shell(meta, ld_blocks, main_html, prefix, css=""):
    ld = "\n".join(f'<script type="application/ld+json">{json.dumps(b, ensure_ascii=False)}</script>'
                   for b in ld_blocks)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
{ld}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{_PAGE_CSS}{css}</style>
</head>
<body>
<header>
  <a href="{prefix}" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {seo._hub_nav(None, prefix)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
{main_html}
</main>
{newsletter_signup_html(prefix)}
<footer>{seo.site_footer_links(prefix)}</footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def _crumbs(site_url, *trail):
    items = [(seo.SITE_NAME, "")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n,
                                 "item": seo.page_url(p, site_url)} for i, (n, p) in enumerate(items)]}


# /e/ (a calendar of days) and /e/<date>/ (everything on one day)
_DAY_CSS = """
  main { max-width:1100px; }
  .lead { color:var(--muted); margin:0 0 18px; max-width:640px; }
  .day-nav { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 18px; }
  .day-nav a { display:inline-flex; align-items:center; min-height:44px; box-sizing:border-box; padding:0 16px; border:1px solid var(--border); border-radius:999px;
    background:var(--card); color:var(--fg); font-size:14.5px; font-weight:600; text-decoration:none; }
  .day-nav a:hover { border-color:var(--accent); }
  .jump { position:sticky; top:0; z-index:4; display:flex; gap:8px; margin:0 -20px 8px; padding:10px 20px; overflow-x:auto; scrollbar-width:none;
    background:var(--bg); border-bottom:1px solid var(--border); }
  .jump::-webkit-scrollbar { display:none; }
  .jump a { flex:none; padding:8px 14px; border-radius:999px; background:var(--card); border:1px solid var(--border); color:var(--fg);
    font-size:14px; font-weight:600; text-decoration:none; }
  .jump a:hover { border-color:var(--accent); } .jump small, .part h2 small { color:var(--muted); font-weight:500; font-size:13px; margin-left:4px; }
  .part { scroll-margin-top:64px; } .part h2 { font-size:21px; margin:26px 0 12px; }
  .part .rows { display:grid; gap:10px; grid-template-columns:repeat(auto-fill, minmax(min(100%, 320px), 1fr)); }
  .part .rows li { min-width:0; content-visibility:auto; contain-intrinsic-size:auto 84px; }
  .part .rows a, .part .rows li:first-child a { height:100%; box-sizing:border-box; padding:10px 12px; border:1px solid var(--border); border-radius:12px; background:var(--card); }
  .part .rows a:hover { border-color:var(--accent); background:var(--card-hover); }
  .part .pic { width:64px; height:64px; }
  .part .rows b { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; font-size:15.5px; line-height:1.3; }
  .part .rows div .at { color:var(--accent); font-size:13px; font-weight:700; }
  .part .rows div span:last-child { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .part details { margin-top:10px; } .part summary { list-style:none; }
  .part summary::-webkit-details-marker { display:none; }
  .part details[open] summary { display:none; }
  @media (max-width:520px) { .day-nav { gap:6px; } .day-nav a { padding:0 12px; font-size:14px; } .part .pic { width:52px; height:52px; } .part .rows { gap:8px; } }
  .months { display:grid; gap:20px; grid-template-columns:repeat(auto-fill, minmax(min(100%, 440px), 1fr)); align-items:start; }
  .month { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:16px; }
  .month h2 { margin:0 0 12px; font-size:19px; }
  .grid { display:grid; grid-template-columns:repeat(7, minmax(0, 1fr)); gap:4px; list-style:none; margin:0; padding:0; text-align:center; }
  .grid .wd { font-size:12px; font-weight:600; color:var(--muted); padding-bottom:4px; }
  .grid a, .grid .off { display:flex; flex-direction:column; justify-content:center; min-height:52px; border-radius:10px; }
  .grid a { background:color-mix(in srgb, var(--accent) var(--v), var(--card)); color:var(--fg); text-decoration:none; font-weight:700; font-size:16px; line-height:1.2; }
  .grid a:hover, .grid a:focus-visible { outline:2px solid var(--accent); }
  .grid small { font-size:12px; font-weight:500; opacity:.85; }
  .grid .off { color:var(--muted); opacity:.55; }
  @media (max-width:520px) { .month { padding:12px 8px; } }
"""

_ROUTE_CLASS = {r: "r" + g[0] for g in ("123", "456", "7", "ACE", "BDFM", "G", "JZ", "L", "NQRW") for r in g} | {"SIR": "rSIR"}


def _routes_html(routes):
    return "".join(f'<span class="rt {_ROUTE_CLASS.get(r, "")}">{escape(r)}</span>' for r in routes)


def _pic_html(e):
    """The event's picture, small, over a tile in its category's color and icon."""
    from neighborhood_pages import _ICONS, _kind

    icon, hue = _kind(e)
    src = e.get("image") or e.get("page_image")
    img = (f'<img src="{escape(src)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">' if src else "")
    return (f'<span class="pic" style="--h:{hue}" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round">{_ICONS[icon]}</svg>{img}</span>')


# The guide for a kind of event: music genre or category -> page slug
_GUIDES = {"rock_indie": "rock", "folk_trad": "folk", "jazz_blues": "jazz", "electronic": "edm", "classical": "classical", "latin_global": "latin", "music": "music", "comedy": "comedy",
           "theater": "theater", "film": "film", "art": "art", "books": "books", "talks": "talks", "tech": "tech", "outdoors": "outdoors",
           "family": "kids-family", "kids": "kids-family", "markets": "markets-festivals", "food": "food-drink", "dance": "dance"}


def _chips_html(e, prefix, hoods=None):
    """What it is and where, each linking to that guide or neighborhood page. hoods: the neighborhoods that
    have a page in this build (None: all). A quiet one without a page is named, not linked."""
    import neighborhood_pages as NP
    from scrapers import MUSIC_GENRES
    from template import event_genre

    cat, genre = (e.get("category") or "").lower(), event_genre(e)
    chips = []
    if genre in MUSIC_GENRES:
        guide = _GUIDES.get(genre) or ("music" if cat == "music" else "")
        chips.append((MUSIC_GENRES[genre]["label"], guide and f"{guide}/"))
    elif cat and cat not in ("other", "community"):
        chips.append((NP._cat_label(cat), _GUIDES.get(cat, "") and f"{_GUIDES[cat]}/"))
    hood = next((s for s in NP.areas_of(e) if NP.area_info(s)), None)
    if hood:
        chips.append((NP.area_info(hood)["name"], f"neighborhoods/{hood}/" if hoods is None or hood in hoods else ""))
    return ('<ul class="chips">' + "".join(
        "<li>" + (f'<a href="{prefix}{href}">{escape(label)}</a>' if href else f"<span>{escape(label)}</span>") + "</li>"
        for label, href in chips) + "</ul>") if chips else ""


def _venue_html(venue, info):
    """What we know about the place: a line of our own, its site and phone, and wheelchair access."""
    if not info.get("about"):
        return ""
    links = []
    if info.get("website"):
        links.append(f'<a href="{escape(info["website"])}" target="_blank" rel="noopener">Venue website</a>')
    if info.get("phone"):
        links.append(f'<a href="tel:{escape(re.sub(r"[^0-9+]", "", info["phone"]))}">{escape(info["phone"])}</a>')
    access = {"yes": "Wheelchair accessible", "limited": "Limited wheelchair access", "no": "No wheelchair access"}.get(info.get("wheelchair"))
    if access:
        links.append(access)
    return (f'<h2>About {escape(venue)}</h2><p class="v-about">{escape(info["about"])}</p>'
            + (f'<p class="v-links">{" · ".join(links)}</p>' if links else ""))


def _rows_html(rows, day=False, where=False):
    """Other events, each linking to its page here. day: with the date (rows on other days); where: and the venue too."""
    out = []
    for r in rows:
        bits = [_when(r["e"]) if day else _clock(r["t"])]
        if where:
            bits.append(r["venue"])
        if not day:
            bits.append(r["venue"])
            if r.get("mi") is not None and r["mi"] <= 1.2:
                bits.append(f"{_walk_min(r['mi'])} min walk")
        bits.append(_price_line(r["e"]))
        out.append(f'<li><a href="../{r["slug"]}/">{_pic_html(r["e"])}<div><b>{escape(r["name"])}</b>'
                   f'<span>{escape(" · ".join(b for b in bits if b))}</span></div></a></li>')
    return f'<ul class="rows">{"".join(out)}</ul>'


def _calendar_html(e, name, place, url):
    """Google Calendar link and an .ics file (built in the page) for the next date."""
    t = e["_time"]
    if _timed(e):
        end = _end_time(e) or t + timedelta(hours=2)
        dates = [x.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") for x in (t, end)]
    else:
        dates = [x.strftime("%Y%m%d") for x in (t, t + timedelta(days=1))]
    google = ("https://calendar.google.com/calendar/render?action=TEMPLATE&text=" + quote_plus(name) + "&dates=" + "/".join(dates)
              + "&details=" + quote_plus(url) + "&location=" + quote_plus(place))
    data = json.dumps([name, *dates, place, url], ensure_ascii=False)
    return (f'<details class="cal"><summary class="act" aria-label="Add to calendar"><span class="x">Add to calendar</span><span class="y">Calendar</span></summary><div><a href="{escape(google)}" target="_blank" rel="noopener">Google Calendar</a>'
            f'<button type="button" data-ics="{escape(data)}">Apple or Outlook</button></div></details>')


_PAGE_JS = r"""<script>
(function () {
  // "Make a night of it" (night_plan.js): there only while something after this event has yet to start
  var after = document.querySelector('[data-night]'), root = new URL('../../', location.href).href;
  if (after && +after.dataset.night > Date.now() / 1000) after.hidden = false;
  function night(b) {
    var list = document.querySelector('.night'), show = list.hidden;
    var go = function () { window.nightAfter(list, { root: root, slug: b.dataset.slug, epoch: +b.dataset.at }); };
    list.hidden = !show;
    document.querySelectorAll('[data-after]').forEach(function (x) { x.hidden = show; });
    b.setAttribute('aria-expanded', show ? 'true' : 'false');
    if (!show) return;
    if (window.nightAfter) return go();
    var s = document.createElement('script');
    s.src = root + 'night/night.js'; s.onload = go;
    s.onerror = function () { s.remove(); list.textContent = 'This didn\u2019t load. Close it and try again.'; };
    document.head.appendChild(s);
  }
  document.addEventListener('click', function (ev) {
    var cal = document.querySelector('.cal'), ics = ev.target.closest('[data-ics]'), sh = ev.target.closest('[data-share]');
    var nb = ev.target.closest('[data-night]');
    if (nb) night(nb);
    if (cal && cal.open && !ev.target.closest('.cal summary')) cal.open = false;
    if (ics) {
      var d = JSON.parse(ics.dataset.ics), day = d[1].length === 8 ? ';VALUE=DATE' : '';
      var x = function (s) { return s.replace(/([\\;,])/g, '\\$1').replace(/\r?\n/g, ' '); };
      var stamp = new Date().toISOString().replace(/[-:]|\.\d+/g, '');
      var text = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//NYC Fun Events//EN', 'BEGIN:VEVENT', 'UID:' + location.pathname.split('/').filter(Boolean).pop() + '-' + d[1] + '@nycfunevents.com',
        'DTSTAMP:' + stamp, 'DTSTART' + day + ':' + d[1], 'DTEND' + day + ':' + d[2], 'SUMMARY:' + x(d[0]), 'LOCATION:' + x(d[3]), 'URL:' + d[4], 'DESCRIPTION:' + x(d[4]),
        'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
      var a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/calendar' }));
      a.download = 'event.ics';
      document.body.appendChild(a); a.click(); a.remove();
    }
    if (sh) {
      var u = sh.dataset.share || location.href.split(/[?#]/)[0], done = function () { sh.textContent = 'Copied'; setTimeout(function () { sh.textContent = 'Share'; }, 1800); };
      if (navigator.share && matchMedia('(pointer: coarse)').matches) navigator.share({ title: sh.dataset.title, url: u }).catch(function () {});
      else if (navigator.clipboard) navigator.clipboard.writeText(u).then(done, function () { prompt('Copy this link:', u); });
      else prompt('Copy this link:', u);
    }
  });
})();
</script>"""


def _map_html(pin, venue, link, top=False):
    """A still map centered on the place, from OpenStreetMap's tiles: plain pictures, so nothing to load or run.
    (OpenStreetMap's own embed needs WebGL and stays blank without it.) Opens directions."""
    z, half_w, half_h = 16, 360, 120  # the box is at most 720 x 240
    n = 2 ** z
    lat, lng = pin
    x = (lng + 180) / 360 * n * 256
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n * 256
    tiles = "".join(
        f'<img src="https://tile.openstreetmap.org/{z}/{tx}/{ty}.png" alt="" width="256" height="256" loading="lazy" decoding="async" '
        f'style="left:calc(50% + {tx * 256 - x:.0f}px);top:{ty * 256 - y + half_h:.0f}px">'
        for ty in range(int((y - half_h) // 256), int((y + half_h) // 256) + 1)
        for tx in range(int((x - half_w) // 256), int((x + half_w) // 256) + 1))
    return (f'{"" if top else "<h2>Getting there</h2>"}<div class="ev-map{" top" if top else ""}"><a href="{link}" target="_blank" rel="noopener" '
            f'aria-label="Directions to {escape(venue or "the event")}"><span class="tiles">{tiles}</span><span class="dot"></span></a>'
            '<small>© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors</small></div>')


def _eat_html(pin):
    """The closest Bib Gourmands and starred restaurants (michelin.py). A bad edit in that list mustn't stop every event's page."""
    try:
        import michelin
        return michelin.eat_near_html(pin, NEARBY_MILES)
    except Exception as e:  # noqa: BLE001
        print(f"Warning: no restaurants near an event: {e}")
        return ""


def render_event_page(page, site_url=None, around=None, hoods=None):
    import comedy_hub
    import venue_info
    from venue_pages import display_venue, street_line, venue_href

    around = around or Around({page["slug"]: page})

    site_url = site_url or seo.get_site_url()
    prefix = "../../"
    path = f"{SLUG}/{page['slug']}/"
    events = page["events"]
    first = events[0]
    name = (first.get("name") or "Event").strip()
    venue = display_venue(first.get("venue") or first.get("_source_venue") or "")
    street = street_line(first) or around.street(venue)
    if _norm(street) == _norm(venue):
        street = ""
    hood = (first.get("neighborhood") or "").strip()
    url = first.get("url")
    source = _source_name(url) or "the organizer's site"
    price = _price_line(first)
    # Each date has its own ticket page on most sites; the main button only opens the next one's.
    date_items = "".join(
        f'<li><time datetime="{e["_time"].isoformat()}">{escape(_when_to_end(e))}</time>'
        + (f'<a href="{escape(e["url"])}" target="_blank" rel="noopener" aria-label="Details for {escape(_when(e))}">Details</a>'
           if len({x.get("url") for x in events}) > 1 and own_link(e.get("url")) else "") + "</li>"
        for e in events)
    vhref = venue_href(first, prefix)
    venue_html = (f'<a href="{escape(vhref)}">{escape(venue)}</a>' if vhref else escape(venue))
    where_bits = [b for b in (venue_html, escape(street), escape(hood)) if b]
    day_slug = first["_time"].date().isoformat()
    desc_text = max((re.sub(r"\s+", " ", first.get(k) or "").strip() for k in ("description", "about")), key=len)
    image = first.get("image") or first.get("page_image")
    pin = _pin(first)
    shows_pin = pin and not first.get("venue_unknown") and not first.get("_venue_unknown")
    about = f'<p class="about">{escape(desc_text[:700])}{"…" if len(desc_text) > 700 else ""}</p>' if desc_text else ""
    hero = (f'<img class="ev-hero" src="{escape(image)}" alt="" loading="lazy" decoding="async" '
            f'referrerpolicy="no-referrer" onerror="this.remove()" onload="if(this.naturalWidth&lt;400)this.remove()">' if image else "")
    facts = [f'<dt>{"Dates" if len(events) > 1 else "When"}</dt><dd><ul class="dates">{date_items}</ul></dd>']
    dest = quote(f"{venue}, {street or hood}, New York, NY" if street or hood else f"{venue}, New York, NY")
    maps_link = f"https://www.google.com/maps/dir/?api=1&amp;destination={dest}"
    if venue:
        directions = f' · <a href="{maps_link}" target="_blank" rel="noopener">Directions</a>' if shows_pin or street else ""
        facts.append(f"<dt>Where</dt><dd>{' · '.join(where_bits)}{directions}</dd>")
    stations = subway_near(pin) if shows_pin else []
    if stations:
        facts.append("<dt>Subway</dt><dd>" + "".join(
            f'<span class="sub">{_routes_html(routes)} {escape(station)} · {mins} min walk</span>' for station, routes, mins in stations) + "</dd>")
    if price:
        facts.append(f"<dt>Price</dt><dd>{escape(price)}</dd>")
    ep = 0 if first.get("_time_unknown") else int(first["_time"].timestamp())
    star = (comedy_hub.star_html(name, ep, venue, url or "", day_slug)
            .replace(">☆</button>", '><span class="ev-star-i">☆</span><span class="ev-star-t">Save</span></button>'))
    share = url if own_link(url, around.links) else ""
    place = ", ".join(x for x in (venue, street, "New York, NY") if x)
    night_btn = night_box = ""
    if first.get("_night"):   # night_plan.py found something to go on to
        night_btn = (f'\n<button type="button" class="act" data-night="{first["_night"]}" data-slug="{page["slug"]}" data-at="{ep}" '
                     'aria-expanded="false" hidden>Make a night of it</button>')
        night_box = '\n<div class="night" role="status" hidden></div>'
    before, after, similar = around.that_night(page, venue)
    more_here = around.at_venue(page, venue)
    more_act = around.more_dates(page, venue)
    about_venue = _venue_html(venue, venue_info.info_for(first.get("_venue_slug") or ""))
    extra = about_venue if about else ""
    if shows_pin and image:
        extra += _map_html(pin, venue, maps_link)
    if before or after:
        # data-after: the button's list says the same and more, so it takes this one's place while it's open
        rest = f'<div data-after><p class="rows-t">After, close by</p>{_rows_html(after)}</div>' if after else ""
        extra += (f'<h2>Make a night of it</h2><p class="rows-t">Before, close by</p>{_rows_html(before)}{rest}' if before
                  else f'<div data-after><h2>Make a night of it</h2>{rest}</div>')
    if shows_pin:
        extra += _eat_html(pin)
    if more_act:
        extra += f"<h2>More dates for {escape(act_name(first))}</h2>{_rows_html(more_act, day=True, where=True)}"
    if more_here:
        extra += f"<h2>Also at {escape(venue)}</h2>{_rows_html(more_here, day=True)}"
    if similar:
        extra += f"<h2>Similar that {'night' if first['_time'].hour >= 17 else 'day'}</h2>{_rows_html(similar)}"
    main = f"""<p class="crumbs"><a href="{prefix}">All events</a> › <a href="{prefix}{SLUG}/{day_slug}/">{escape(first['_time'].strftime('%A, %B %-d'))}</a></p>
<h1>{escape(name)}</h1>
<p class="when1">{escape(_when(first))}{f" · {escape(venue)}" if venue else ""}{f" · {escape(price)}" if price else ""}</p>
{_chips_html(first, prefix, hoods)}
<div class="acts"><a class="go" href="{escape(url)}" target="_blank" rel="noopener">Tickets &amp; details on {escape(source)}</a>
{star}
{_calendar_html(first, name, place, url)}
<button type="button" class="act" data-share="{escape(share)}" data-title="{escape(name)}">Share</button>{night_btn}</div>{night_box}
{hero or (_map_html(pin, venue, maps_link, top=True) if shows_pin else "")}
{about or about_venue}
<dl class="facts">{''.join(facts)}</dl>
<p class="check">We list this event from {escape(source)}. Times, prices and tickets can change, so check there before you go.</p>
{extra}
<p class="more">More: <a href="{prefix}today/">Today in NYC</a> · <a href="{prefix}this-weekend/">This weekend</a> · <a href="{prefix}free/">Free events</a>{f' · <a href="{escape(vhref)}">All events at {escape(venue)}</a>' if vhref else ''}</p>
{_PAGE_JS}"""
    when_short = _when(first).replace(" · ", ", ")
    title = f"{name} at {venue} · {when_short}" if venue else f"{name} · {when_short}"
    description = (f"{name}{f' at {venue}' if venue else ''}{f', {hood}' if hood else ''}. "
                   f"{'Next: ' if len(events) > 1 else ''}{when_short}."
                   f"{f' {price}.' if price else ''} Tickets and details from {source}.")
    ld = _ld_events(page, site_url, path) + [
        _crumbs(site_url, (first["_time"].strftime("%A, %B %-d"), f"{SLUG}/{day_slug}/"), (name, path))]
    return _shell(_meta(f"{title} | {seo.SITE_NAME}", description[:300], path, site_url, image),
                  ld, main, prefix)


def _days(pages):
    by_day = {}
    for p in pages.values():
        for e in p["events"]:
            by_day.setdefault(e["_time"].date(), []).append((e, p["slug"]))
    return dict(sorted(by_day.items()))


# Parts of a day, by the hour an event starts (untimed listings go last)
_PARTS = (("after-midnight", "After midnight", 0, 5), ("morning", "Morning", 5, 12), ("afternoon", "Afternoon", 12, 17),
          ("evening", "Evening", 17, 21), ("late", "Late night", 21, 24))


_PART_SHOWN = 24   # listings of a part shown before "Show more" (the rest are in the page, folded)


def _part(e):
    if not _timed(e):
        return "any-time"
    return next(key for key, _label, lo, hi in _PARTS if lo <= e["_time"].hour < hi)


def _day_row(e, slug):
    from venue_pages import display_venue

    time = _clock(e["_time"]) if _timed(e) else ("All day" if e.get("all_day") else "Time TBA")
    price = _price_line(e)
    bits = [display_venue(e.get("venue") or ""), price if len(price) <= 24 else ""]
    return (f'<li><a href="../{slug}/">{_pic_html(e)}<div><span class="at">{escape(time)}</span><b>{escape(e.get("name") or "Event")}</b>'
            f'<span>{escape(" · ".join(b for b in bits if b))}</span></div></a></li>')


def _part_html(key, label, items):
    head, rest = items[:_PART_SHOWN], items[_PART_SHOWN:]
    more = (f'<details><summary>{len(rest):,} more</summary><ul class="rows">{"".join(rest)}</ul></details>' if rest else "")
    return f'<section class="part" id="{key}"><h2>{label} <small>{len(items):,}</small></h2><ul class="rows">{"".join(head)}</ul>{more}</section>'


def render_day_page(day, rows, site_url=None, before=None, after=None):
    """Everything on one day, by part of the day. before, after: the nearest days that have a page."""
    site_url = site_url or seo.get_site_url()
    prefix = "../../"
    rows = sorted(rows, key=lambda r: (r[0]["_time"], (r[0].get("name") or "").lower()))
    parts = {}
    for e, slug in rows:
        parts.setdefault(_part(e), []).append(_day_row(e, slug))
    shown = [(key, label, parts[key]) for key, label in [p[:2] for p in _PARTS] + [("any-time", "All day or time to be announced")] if key in parts]
    jump = "".join(f'<a href="#{key}">{"Any time" if key == "any-time" else label}<small>{len(items):,}</small></a>' for key, label, items in shown)
    body = "".join(_part_html(*part) for part in shown)
    nav = "".join(f'<a href="../{d.isoformat()}/">{text}</a>' for d, text in (
        (before, before and f"← {before.strftime('%a, %b %-d')}"), (after, after and f"{after.strftime('%a, %b %-d')} →")) if d)
    label = day.strftime("%A, %B %-d")
    main = (f'<p class="crumbs"><a href="{prefix}">All events</a> › <a href="../">Events by date</a></p>'
            f"<h1>NYC events on {escape(label)}</h1>"
            f'<p class="lead">{len(rows):,} {"event" if len(rows) == 1 else "events"}, by the time they start.</p>'
            f'<nav class="day-nav" aria-label="Other days">{nav}<a href="../">Pick a date</a></nav>'
            f'<nav class="jump" aria-label="Time of day">{jump}</nav>{body}')
    path = f"{SLUG}/{day.isoformat()}/"
    return _shell(_meta(f"NYC events on {label} | {seo.SITE_NAME}", f"Every event on {label} in New York City.",
                        path, site_url, noindex=True), [], main, prefix, _DAY_CSS)


def render_day_directory(days, site_url=None):
    """/e/: a calendar for each month that has events, each day with its count. Busier days are drawn stronger."""
    site_url = site_url or seo.get_site_url()
    most = max((len(rows) for rows in days.values()), default=1)
    months = []
    for year, month in sorted({(d.year, d.month) for d in days}):
        cells = [f'<li class="wd">{w}</li>' for w in ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")]
        for d in calendar.Calendar(firstweekday=6).itermonthdates(year, month):
            if d.month != month:
                cells.append("<li></li>" if d.day > 20 else "")   # the days before the 1st hold their place
            elif d in days:
                n = len(days[d])
                cells.append(f'<li><a href="{d.isoformat()}/" style="--v:{8 + round(math.sqrt(n / most) * 26)}%" '
                             f'aria-label="{escape(d.strftime("%A, %B %-d"))}, {n:,} {"event" if n == 1 else "events"}">{d.day}<small>{n:,}</small></a></li>')
            else:
                cells.append(f'<li><span class="off">{d.day}</span></li>')
        name = datetime(year, month, 1).strftime("%B %Y")
        months.append(f'<section class="month"><h2>{name}</h2><ul class="grid">{"".join(cells)}</ul></section>')
    main = ('<p class="crumbs"><a href="../">All events</a></p><h1>NYC events by date</h1>'
            '<p class="lead">Pick a day to see everything on. The small number is how many events we list.</p>'
            '<nav class="day-nav" aria-label="Shortcuts"><a href="../today/">Today</a><a href="../this-weekend/">This weekend</a>'
            f'<a href="../picks/">Our picks</a></nav><div class="months">{"".join(months)}</div>')
    return _shell(_meta(f"NYC events by date | {seo.SITE_NAME}", "Every upcoming event in New York City, by date.",
                        f"{SLUG}/", site_url, noindex=True), [], main, "../", _DAY_CSS)


def _live_urls(site_url):
    """Page URLs in the sitemaps that are live now (before this deploy), or None. Only in CI."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return None
    try:
        return sitemaps.live_urls(site_url)
    except Exception as exc:  # noqa: BLE001 - only decides which URLs IndexNow hears about first
        print(f"Warning: couldn't read the live sitemap for IndexNow: {exc}")
        return None


def write_event_pages(base_dir, dated, site_url=None, now=None, pages=None):
    """Write /e/, its day pages and every event page. Returns (files written, sitemap rows).
    Event folders from an earlier build that aren't in this one are removed. pages: event_page_index, if already made."""
    site_url = site_url or seo.get_site_url()
    pages = event_page_index(dated, now=now) if pages is None else pages
    root = os.path.join(base_dir, SLUG)
    os.makedirs(root, exist_ok=True)
    days = _days(pages)
    around = Around(pages, now)
    # Neighborhood pages are written first, and only for areas with something on in the next week or so
    hood_root = os.path.join(base_dir, "neighborhoods")
    hoods = set(os.listdir(hood_root)) if os.path.isdir(hood_root) else None
    keep = set(pages) | {d.isoformat() for d in days}
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in keep:
            shutil.rmtree(os.path.join(root, name))
    written, sitemap = [], []

    def put(rel, html):
        d = os.path.join(root, rel)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8", errors="replace") as f:  # one bad character mustn't stop every later page
            f.write(html)
        written.append(path)

    put("", render_day_directory(days, site_url))
    order = list(days)
    for i, (day, rows) in enumerate(days.items()):
        put(day.isoformat(), render_day_page(day, rows, site_url, order[i - 1] if i else None, order[i + 1] if i + 1 < len(order) else None))
    for slug, page in pages.items():
        put(slug, render_event_page(page, site_url, around, hoods))
        sitemap.append((f"{SLUG}/{slug}/", "daily", "0.5"))
    live = _live_urls(site_url)
    if live is not None:
        new = [seo.page_url(p, site_url) for p, _cf, _pr in sitemap if seo.page_url(p, site_url) not in live]
        os.makedirs(os.path.dirname(NEW_URLS_FILE), exist_ok=True)
        with open(NEW_URLS_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(new))
    print(f"Event pages: {len(pages)} pages over {len(days)} days")
    return written, sitemap
