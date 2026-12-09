"""The /comedy/ hub: ComedyRadar-inspired live comedy guide for New York City.

- Dark comedy-club brick-wall hero with a Featured Shows carousel for major theaters, touring
  headliners, and advance-booking shows (filtering out generic daily club showcases)
- Clean left sidebar filters (search, date, borough, style, club, time, free/available) +
  embedded interactive Leaflet club map
- Main feed grouped chronologically by Date -> Borough, with crisp cards and red ticket CTAs
"""
import json
import re
from datetime import datetime
from html import escape

from scrapers import EASTERN
from venues_geo import resolve_event_geo

CARD_LIMIT = 1500
INITIAL_PAGE_SIZE = 35

# Major theaters & marquee rooms where touring headliners book in advance
MAJOR_THEATERS = (
    "madison square garden", "radio city", "beacon theatre", "town hall",
    "carnegie hall", "kings theatre", "brooklyn paramount", "the bell house",
    "bell house", "irving plaza", "gramercy theatre", "symphony space",
    "apollo theater", "bam ", "brooklyn academy of music", "city winery",
    "carolines", "webster hall", "terminal 5", "lincoln center",
    "united palace", "st. george theatre", "lehman center", "copper union",
)

SF_MAJOR_THEATERS = (
    "the masonic", "nob hill masonic", "the warfield", "the fillmore",
    "chase center", "sap center", "fox theater", "paramount theatre",
    "greek theatre", "orpheum theatre", "golden gate theatre", "curran theatre",
    "palace of fine arts", "sydney goldstein", "herbst theatre", "castro theatre",
    "san jose civic", "mountain winery", "regency ballroom", "bimbo's 365",
    "great american music hall", "guild theatre", "luther burbank", "uptown theatre",
    "cobb's comedy", "cobbs comedy", "punch line", "san jose improv",
)

_REGION_ICONS = {
    "sf": "🌉",
    "east_bay": "🌳",
    "peninsula": "🌿",
    "south_bay": "☀️",
    "north_bay": "🍷",
    "citywide": "📍",
}

# Generic recurring club showcases excluded from the Featured carousel
_GENERIC_SHOWCASE_RE = re.compile(
    r"\b(showcase|open mic|open-mic|every night|late night|early show|late show|"
    r"happy hour|new talent|pro-am|bring your|bucket pull|free comedy|comedy night|"
    r"stand-?up comedy at|comedy cellar|macdougal|village underground|fat black pussycat)\b",
    re.I,
)

_IMPROV_RE = re.compile(r"\b(improv|sketch|asssscat|harold|ucb|magnet|second city|musical improv|crowd work)\b", re.I)
_OPENMIC_RE = re.compile(r"\b(open mic|open-mic|mic night|bucket pull|sign[- ]?up mic)\b", re.I)
_PRICE_NUM_RE = re.compile(r"\$\s*(\d+(?:\.\d{2})?)")

BOROUGH_ORDER = ("manhattan", "brooklyn", "queens", "bronx", "staten_island", "citywide")
BOROUGH_DISPLAY = {
    "manhattan": "🗽 Manhattan",
    "brooklyn": "🌉 Brooklyn",
    "queens": "🚇 Queens",
    "bronx": "🏙️ The Bronx",
    "staten_island": "⛴️ Staten Island",
    "citywide": "📍 NYC",
}

COMEDY_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Fredoka:wght@600;700&display=swap" rel="stylesheet">\n'
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>'
)

_BRICK_SVG = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='80' height='40' viewBox='0 0 80 40'%3E"
    "%3Crect width='80' height='40' fill='%23120b0c'/%3E"
    "%3Cpath d='M0 20h80M0 40h80M40 0v20M0 20v20M80 20v20' stroke='%23251618' stroke-width='2'/%3E"
    "%3C/svg%3E"
)

COMEDY_CSS = f"""
body.comedy-hub {{
  --c-red: #E72C21;
  --c-red-hover: #C91F1A;
  --c-amber: #F59E0B;
  --c-amber-text: #F59E0B;
  --c-bg: #0f1117;
  --c-surface: #171a24;
  --c-surface-2: #1f2433;
  --c-border: rgba(255,255,255,0.09);
  --c-fg: #f3f5fa;
  --c-muted: #98a2b3;
  background: var(--c-bg);
  color: var(--c-fg);
}}
[data-theme="light"] body.comedy-hub,
html[data-theme="light"] body.comedy-hub {{
  --c-bg: #f8fafc;
  --c-surface: #ffffff;
  --c-surface-2: #f1f5f9;
  --c-border: #e2e8f0;
  --c-fg: #111827;
  --c-muted: #64748b;
  --c-amber-text: #b45309;
}}
body.comedy-hub main {{ max-width: none; padding: 0 0 56px; }}

/* Brick-Wall Hero */
.ch-hero {{
  background-color: #120b0c;
  background-image:
    radial-gradient(ellipse 65% 80% at 50% 0%, rgba(231,44,33,0.28) 0%, rgba(245,158,11,0.09) 42%, rgba(12,8,9,0.92) 100%),
    url("{_BRICK_SVG}");
  color: #fff;
  padding: 28px 20px 28px;
  border-bottom: 1px solid rgba(255,255,255,0.08);
}}
.ch-hero-inner {{ max-width: 1260px; margin: 0 auto; }}
.ch-hero-top {{ text-align: center; margin-bottom: 20px; }}
.ch-hero h1 {{
  font-family: 'Fredoka', system-ui, -apple-system, sans-serif;
  font-size: clamp(26px, 4vw, 38px); font-weight: 700; margin: 0 0 6px; color: #fff;
}}
.ch-stats {{ font-size: 14px; color: rgba(255,255,255,0.78); margin: 0; }}
.ch-carousel-head {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }}
.ch-eyebrow {{ font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: rgba(255,255,255,0.75); }}
.ch-arrows {{ display: flex; gap: 6px; }}
.ch-arrow {{
  width: 32px; height: 32px; border-radius: 50%;
  border: 1px solid rgba(255,255,255,0.24); background: rgba(0,0,0,0.5);
  color: #fff; font-size: 18px; line-height: 1; cursor: pointer; display: grid; place-items: center;
}}
.ch-arrow:hover {{ background: var(--c-red); border-color: var(--c-red); }}
.ch-carousel {{
  display: flex; gap: 12px; overflow-x: auto; scroll-behavior: smooth;
  scroll-snap-type: x mandatory; scrollbar-width: none; padding-bottom: 4px;
}}
.ch-carousel::-webkit-scrollbar {{ display: none; }}
.ch-feat {{
  flex: 0 0 245px; scroll-snap-align: start;
  background: rgba(18,18,24,0.88); backdrop-filter: blur(8px);
  border: 1px solid rgba(255,255,255,0.13); border-radius: 12px; overflow: hidden;
  display: flex; flex-direction: column;
  transition: transform .15s ease, border-color .15s ease;
}}
.ch-feat:hover {{ transform: translateY(-2px); border-color: rgba(245,158,11,0.55); }}
.ch-feat-media {{
  position: relative; width: 100%; aspect-ratio: 16 / 10;
  background: radial-gradient(circle at 50% 25%, rgba(231,44,33,0.42), rgba(245,158,11,0.16) 45%, #16131a 100%);
  display: flex; align-items: center; justify-content: center; overflow: hidden;
}}
.ch-feat-media img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.ch-feat-mic {{ font-size: 36px; opacity: .78; filter: drop-shadow(0 4px 12px rgba(0,0,0,0.6)); }}
.ch-feat-top {{
  position: absolute; top: 8px; left: 8px; right: 8px;
  display: flex; justify-content: space-between; align-items: center; gap: 6px;
}}
.ch-feat-body {{ padding: 12px 13px 13px; display: flex; flex-direction: column; gap: 5px; flex: 1; }}
.ch-date-pill {{
  font-size: 11px; font-weight: 700; background: rgba(0,0,0,0.65); color: #fff;
  border: 1px solid rgba(255,255,255,0.16); border-radius: 999px; padding: 2px 8px;
}}
.ch-pick-pill {{
  font-size: 10.5px; font-weight: 700; color: #F59E0B;
  background: rgba(245,158,11,0.15); border: 1px solid rgba(245,158,11,0.35);
  border-radius: 999px; padding: 2px 7px;
}}
.ch-feat-title {{
  font-weight: 700; font-size: 15px; line-height: 1.25; color: #fff;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 38px;
}}
.ch-feat-venue {{ font-size: 12.5px; color: rgba(255,255,255,0.7); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ch-feat-times {{ margin-top: auto; padding-top: 6px; display: flex; flex-direction: column; gap: 4px; }}
.ch-feat-time {{ font-size: 12.5px; font-weight: 700; color: #F59E0B; text-decoration: none; }}
.ch-feat-time:hover {{ color: #fbbf24; text-decoration: underline; }}

/* Sidebar + Feed Layout */
.ch-layout {{
  max-width: 1260px; margin: 22px auto 0; padding: 0 20px;
  display: grid; grid-template-columns: 270px minmax(0, 1fr);
  gap: 24px; align-items: start;
}}
.ch-mob-bar {{ display: none; padding: 12px 14px 0; max-width: 1260px; margin: 0 auto; }}
.ch-mob-btn {{
  width: 100%; padding: 10px 14px; border-radius: 10px;
  border: 1px solid var(--c-border); background: var(--c-surface); color: var(--c-fg);
  font: inherit; font-size: 14px; font-weight: 700; cursor: pointer;
  display: flex; justify-content: space-between; align-items: center;
}}
.ch-sidebar {{
  position: sticky; top: 16px;
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 14px;
  padding: 16px; display: flex; flex-direction: column; gap: 16px;
  max-height: calc(100vh - 32px); overflow-y: auto;
}}
.ch-fg {{ display: flex; flex-direction: column; gap: 7px; }}
.ch-fg-title {{
  font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: var(--c-muted); margin: 0;
}}
.ch-input, .ch-select {{
  width: 100%; padding: 8px 10px; border-radius: 8px;
  border: 1px solid var(--c-border); background: var(--c-surface-2); color: var(--c-fg);
  font: inherit; font-size: 13.5px; outline: none;
}}
.ch-input:focus, .ch-select:focus {{ border-color: var(--c-red); }}
.ch-chk {{
  display: flex; align-items: center; gap: 8px; font-size: 13.5px; color: var(--c-fg); cursor: pointer;
}}
.ch-chk input {{ accent-color: var(--c-red); width: 15px; height: 15px; }}
.ch-reset {{
  width: 100%; padding: 7px 10px; border-radius: 8px;
  border: 1px solid var(--c-border); background: transparent; color: var(--c-muted);
  font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer;
}}
.ch-reset:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-map-wrap {{ border-radius: 10px; overflow: hidden; border: 1px solid var(--c-border); height: 220px; background: var(--c-surface-2); }}
#ch-map {{ width: 100%; height: 100%; }}
.ch-pin {{
  background: #E72C21; color: #fff; font-weight: 800; font-size: 11px;
  border: 2px solid #fff; border-radius: 50%; box-shadow: 0 2px 6px rgba(0,0,0,0.35);
  display: flex; align-items: center; justify-content: center;
}}

/* Grouped Feed */
.ch-feed-head {{
  display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px;
  margin-bottom: 10px;
}}
.ch-feed-count {{ font-size: 13.5px; color: var(--c-muted); font-weight: 600; }}
.ch-day-hdr {{
  font-family: 'Fredoka', system-ui, sans-serif;
  font-size: 20px; font-weight: 700; margin: 24px 0 10px; padding-bottom: 6px;
  border-bottom: 2px solid var(--c-border); color: var(--c-fg);
}}
.ch-day-hdr:first-child {{ margin-top: 0; }}
.ch-boro-hdr {{
  font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: var(--c-muted); margin: 14px 0 8px;
}}
.ch-cards {{ display: flex; flex-direction: column; gap: 10px; }}
.ch-card {{
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 12px;
  padding: 14px 16px; transition: border-color .14s ease;
}}
.ch-card:hover {{ border-color: rgba(231,44,33,0.45); }}
.ch-card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; }}
.ch-card-main {{ min-width: 0; flex: 1; }}
.ch-card-title {{ font-size: 16px; font-weight: 700; line-height: 1.25; margin: 0 0 4px; }}
.ch-card-title a {{ color: var(--c-fg); text-decoration: none; }}
.ch-card-title a:hover {{ color: var(--c-red); }}
.ch-card-meta {{ font-size: 13px; color: var(--c-muted); margin: 0; }}
.ch-card-time {{ font-weight: 700; color: var(--c-amber-text); }}
.ch-venue-btn {{
  background: none; border: 0; padding: 0; font: inherit; color: var(--c-fg); font-weight: 600; cursor: pointer;
}}
.ch-venue-btn:hover {{ color: var(--c-red); text-decoration: underline; }}
.ch-card-actions {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
.ch-cta {{
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 148px; padding: 8px 13px; border-radius: 8px;
  background: var(--c-red); color: #fff !important; font-size: 13px; font-weight: 700;
  text-decoration: none !important; white-space: nowrap;
}}
.ch-cta:hover {{ background: var(--c-red-hover); }}
.ch-cta.soldout {{ background: var(--c-surface-2); color: var(--c-muted) !important; border: 1px solid var(--c-border); pointer-events: none; }}
.ch-share {{
  width: 34px; height: 34px; border-radius: 8px; border: 1px solid var(--c-border);
  background: var(--c-surface); color: var(--c-muted); cursor: pointer; display: grid; place-items: center;
}}
.ch-share:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
.ch-tag {{
  font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
  background: var(--c-surface-2); color: var(--c-muted); border: 1px solid var(--c-border);
}}
.ch-tag.pick {{ background: rgba(245,158,11,0.14); color: var(--c-amber-text); border-color: rgba(245,158,11,0.35); }}
.ch-tag.free {{ background: rgba(16,185,129,0.14); color: #10b981; border-color: rgba(16,185,129,0.35); }}
.ch-desc {{
  margin: 7px 0 0; font-size: 13px; line-height: 1.45; color: var(--c-muted);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}}
.ch-more-wrap {{ text-align: center; margin-top: 20px; }}
.ch-more-btn {{
  padding: 10px 26px; border-radius: 999px; border: 0;
  background: var(--c-red); color: #fff; font: inherit; font-size: 14px; font-weight: 700; cursor: pointer;
}}
.ch-more-btn:hover {{ background: var(--c-red-hover); }}
.ch-empty {{
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 12px;
  padding: 28px 18px; text-align: center; color: var(--c-muted);
}}
.ch-disclaimer {{ text-align: center; font-size: 12px; color: var(--c-muted); font-style: italic; margin-top: 12px; }}

@media (max-width: 900px) {{
  .ch-mob-bar {{ display: block; }}
  .ch-layout {{ grid-template-columns: 1fr; padding: 0 14px; margin-top: 12px; }}
  .ch-sidebar {{ display: none; position: static; max-height: none; }}
  .ch-sidebar.open {{ display: flex; }}
  .ch-card-top {{ flex-direction: column; }}
  .ch-card-actions {{ width: 100%; }}
  .ch-cta {{ flex: 1; }}
}}
"""


def _clean_venue(e, default_venue="NYC Comedy Club"):
    v = (e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s*\((?=[^)]*\d)[^)]*\)\s*$", "", v)
    v = re.sub(r"(?i)\s*\(own calendar\)$", "", v)
    return v or default_venue


def _classify_style(e):
    blob = f"{e.get('name') or ''} {e.get('venue') or ''} {(e.get('description') or '')[:160]}"
    if _OPENMIC_RE.search(blob):
        return "openmic"
    if _IMPROV_RE.search(blob):
        return "improv"
    return "standup"


def _price_num(price):
    m = _PRICE_NUM_RE.search(price or "")
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _cta_label(price, is_free, soldout):
    if soldout:
        return "Sold Out"
    if is_free:
        return "Free · Info →"
    num = _price_num(price)
    if num is not None:
        s = f"{num:.0f}" if num.is_integer() else f"{num:.2f}"
        return f"Tickets from ${s} →"
    return "Get Tickets →"


def _is_major_theater(venue, theaters=MAJOR_THEATERS):
    low = (venue or "").lower()
    return any(k in low for k in theaters)


def _fmt_time(t):
    if not t or (t.hour == 0 and t.minute == 0):
        return "TBA", 19
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return (f"{h}:{t.minute:02d} {ampm}" if t.minute else f"{h}:00 {ampm}"), t.hour


def _build_featured_cards(rows):
    """Select only major theater headliners, Editor's Picks, or higher-ticket advance-booking shows."""
    candidates = []
    for r in rows:
        if r["soldout"] or r["style"] == "openmic":
            continue
        if _GENERIC_SHOWCASE_RE.search(r["title"]):
            continue
        pnum = r["price_num"] or 0
        is_big = r["major"] or r["pick"] or pnum >= 35
        if is_big:
            score = (3 if r["major"] else 0) + (2 if r["pick"] else 0) + (1 if pnum >= 35 else 0)
            candidates.append((score, r))
    candidates.sort(key=lambda x: (-x[0], x[1]["date"], x[1]["hour"], x[1]["title"]))
    grouped, order = {}, []
    for _score, r in candidates:
        key = (r["title"].lower(), r["venue"].lower())
        if key not in grouped:
            if len(order) >= 12:
                continue
            grouped[key] = {
                "date_lbl": r["date_short"],
                "title": r["title"],
                "venue": r["venue"],
                "image": r.get("image") or "",
                "tag": "✨ Editor's Pick" if r["pick"] else ("Theater" if r["major"] else (f"${int(r['price_num'])}+" if r["price_num"] else "")),
                "times": [],
            }
            order.append(key)
        elif not grouped[key]["image"] and r.get("image"):
            grouped[key]["image"] = r["image"]
        slot = (f"{r['date_short']} · {r['time_lbl']}", r["url"])
        if slot not in grouped[key]["times"] and len(grouped[key]["times"]) < 2:
            grouped[key]["times"].append(slot)
    cards = []
    for k in order:
        c = grouped[k]
        badge = f'<span class="ch-pick-pill">{escape(c["tag"])}</span>' if c["tag"] else ""
        media = (
            f'<img src="{escape(c["image"])}" alt="" loading="lazy">'
            if c["image"] else '<span class="ch-feat-mic" aria-hidden="true">🎤</span>'
        )
        t_links = "".join(
            f'<a class="ch-feat-time" href="{escape(u)}" target="_blank" rel="noopener">{escape(tl)} →</a>'
            if u else f'<span class="ch-feat-time">{escape(tl)}</span>'
            for tl, u in c["times"]
        )
        cards.append(
            '<article class="ch-feat">'
            f'<div class="ch-feat-media">{media}<div class="ch-feat-top"><span class="ch-date-pill">{escape(c["date_lbl"])}</span>{badge}</div></div>'
            f'<div class="ch-feat-body"><div class="ch-feat-title">{escape(c["title"])}</div>'
            f'<div class="ch-feat-venue">{escape(c["venue"])}</div>'
            f'<div class="ch-feat-times">{t_links}</div></div>'
            '</article>'
        )
    return "".join(cards), len(order)


def render_body(events, city_of, is_free_fn, query, title, subtitle, city_labels, city_config=None):
    """Return (hero_html, filters_html, body_html) for seo.render_hub_page() / sf_hubs."""
    from template import _get_event_highlight, _load_highlights, sold_out_state

    tz = city_config.tz if city_config else EASTERN
    if city_config is not None:
        city_labels = city_labels or city_config.city_labels
        if city_of is None:
            city_of = lambda ev: city_config.infer_city(ev.get("venue"), ev.get("_source_venue") or "", event=ev)
        borough_order = tuple(city_config.default_cities)
        borough_display = {
            b: f"{_REGION_ICONS.get(b, '📍')} {city_labels.get(b, b.replace('_', ' ').title())}"
            for b in borough_order
        }
        default_borough = borough_order[0] if borough_order else "citywide"
        default_venue = f"{city_config.short_name} Comedy Club"
        major_theaters = SF_MAJOR_THEATERS if city_config.key == "sf" else MAJOR_THEATERS
        highlights = _load_highlights() if city_config.include_highlights else {}
    else:
        borough_order = BOROUGH_ORDER
        borough_display = BOROUGH_DISPLAY
        default_borough = "manhattan"
        default_venue = "NYC Comedy Club"
        major_theaters = MAJOR_THEATERS
        highlights = _load_highlights()

    today = datetime.now(tz).date()
    rows = []
    venue_groups = {}
    borough_counts = {}
    for e in events[:CARD_LIMIT]:
        t = e.get("_time")
        if not t:
            continue
        if isinstance(t, datetime) and t.tzinfo is not None:
            t = t.astimezone(tz)
        d = t.date()
        venue = _clean_venue(e, default_venue=default_venue)
        geo = {} if city_config is not None else (resolve_event_geo(e) or {})
        borough = city_of(e) or default_borough
        b_label = city_labels.get(borough, borough.replace("_", " ").title())
        time_lbl, hour = _fmt_time(t)
        is_free = bool(is_free_fn(e))
        soldout = bool(sold_out_state(e))
        hl = _get_event_highlight(e, highlights) if highlights else None
        style = _classify_style(e)
        desc = (hl.get("note") if hl and hl.get("note") else (e.get("description") or "")).strip()
        desc = re.sub(r"\s+", " ", desc)[:220]
        price = (e.get("price") or "").strip()
        lat = geo.get("lat") if geo.get("lat") is not None else e.get("lat")
        lng = geo.get("lng") if geo.get("lng") is not None else e.get("lng")
        raw_area = (geo.get("neighborhood") or e.get("neighborhood") or b_label).strip()
        clean_area = "" if raw_area.lower().startswith("citywide") or raw_area.lower() == "bay area" else raw_area
        img_url = e.get("image") if isinstance(e.get("image"), str) and e.get("image").startswith("http") else ""
        rows.append({
            "title": (e.get("name") or "").strip(),
            "url": (e.get("url") or "").strip(),
            "venue": venue,
            "area": clean_area,
            "image": img_url,
            "borough": borough,
            "date": d.isoformat(),
            "date_hdr": d.strftime("%A, %B %-d"),
            "date_short": d.strftime("%a, %b %-d"),
            "time_lbl": time_lbl,
            "hour": hour,
            "price": price,
            "price_num": _price_num(price),
            "free": is_free,
            "soldout": soldout,
            "cta": _cta_label(price, is_free, soldout),
            "style": style,
            "pick": bool(hl and not hl.get("auto")),
            "major": _is_major_theater(venue, theaters=major_theaters),
            "desc": desc,
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        })
        venue_groups.setdefault(b_label, {})[venue] = venue_groups.get(b_label, {}).get(venue, 0) + 1
        borough_counts[borough] = borough_counts.get(borough, 0) + 1

    unique_venues = sum(len(v) for v in venue_groups.values())
    feat_html, feat_count = _build_featured_cards(rows)

    carousel_block = ""
    if feat_html:
        carousel_block = (
            '<div class="ch-carousel-head">'
            '<span class="ch-eyebrow">Headliners &amp; Big Theater Shows (Book Ahead)</span>'
            '<div class="ch-arrows">'
            '<button type="button" class="ch-arrow" id="ch-prev" aria-label="Scroll left">‹</button>'
            '<button type="button" class="ch-arrow" id="ch-next" aria-label="Scroll right">›</button>'
            '</div></div>'
            f'<div class="ch-carousel" id="ch-carousel">{feat_html}</div>'
        )

    hero_h1 = (
        f'Find live comedy shows in {escape(city_config.short_name)}'
        if city_config is not None else 'Find live comedy shows in New York City'
    )
    hero = (
        '<section class="ch-hero"><div class="ch-hero-inner">'
        '<div class="ch-hero-top">'
        f'<h1>{hero_h1}</h1>'
        f'<p class="ch-stats">{len(rows):,} upcoming shows · {unique_venues} venues'
        f'{f" · {feat_count} featured headliners" if feat_count else ""}</p>'
        '</div>'
        f'{carousel_block}'
        '</div></section>'
    )

    optgroups = []
    for b_label in sorted(venue_groups):
        opts = "".join(
            f'<option value="{escape(v)}">{escape(v)} ({cnt})</option>'
            for v, cnt in sorted(venue_groups[b_label].items(), key=lambda kv: (-kv[1], kv[0]))
        )
        optgroups.append(f'<optgroup label="{escape(b_label)}">{opts}</optgroup>')

    boro_chks = "".join(
        f'<label class="ch-chk"><input type="checkbox" class="ch-boro-chk" value="{b}" checked>'
        f'<span>{escape(borough_display.get(b, b.title()))} ({borough_counts[b]})</span></label>'
        for b in borough_order if b in borough_counts
    )
    area_heading = "Region" if city_config is not None else "Borough"

    sidebar = (
        '<aside class="ch-sidebar" id="ch-sidebar" aria-label="Filter comedy shows">'
        '<div class="ch-fg"><p class="ch-fg-title">Search</p>'
        '<input type="search" id="ch-search" class="ch-input" placeholder="Comics, shows, clubs…" autocomplete="off"></div>'
        '<div class="ch-fg"><p class="ch-fg-title">When</p>'
        '<select id="ch-date" class="ch-select">'
        '<option value="all">All Upcoming Dates</option>'
        '<option value="today">Today</option>'
        '<option value="tomorrow">Tomorrow</option>'
        '<option value="weekend">This Weekend</option>'
        '<option value="week">Next 7 Days</option>'
        '</select>'
        '<select id="ch-time" class="ch-select">'
        '<option value="all">Any Start Time</option>'
        '<option value="matinee">Matinee (before 5 PM)</option>'
        '<option value="early">Early (5–8 PM)</option>'
        '<option value="late">Late (8 PM+)</option>'
        '</select></div>'
        f'<div class="ch-fg"><p class="ch-fg-title">{area_heading}</p>{boro_chks}</div>'
        '<div class="ch-fg"><p class="ch-fg-title">Club / Venue</p>'
        f'<select id="ch-venue" class="ch-select"><option value="all">All Venues ({unique_venues})</option>{"".join(optgroups)}</select></div>'
        '<div class="ch-fg"><p class="ch-fg-title">Style</p>'
        '<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="standup" checked><span>Stand-Up</span></label>'
        '<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="improv" checked><span>Improv &amp; Sketch</span></label>'
        '<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="openmic" checked><span>Open Mic</span></label>'
        '</div>'
        '<div class="ch-fg"><p class="ch-fg-title">Options</p>'
        '<label class="ch-chk"><input type="checkbox" id="ch-free"><span>Free shows only</span></label>'
        '<label class="ch-chk"><input type="checkbox" id="ch-avail" checked><span>Hide sold-out shows</span></label>'
        '</div>'
        '<button type="button" class="ch-reset" id="ch-reset">↺ Reset filters</button>'
        '<div class="ch-fg"><p class="ch-fg-title">Club Map</p>'
        '<div class="ch-map-wrap"><div id="ch-map" aria-label="Comedy clubs map"></div></div></div>'
        '</aside>'
    )

    payload_obj = {
        "today": today.isoformat(),
        "boroOrder": list(borough_order),
        "boroDisplay": borough_display,
        "shows": rows,
    }
    if city_config is not None:
        payload_obj["tz"] = city_config.tz_name
        payload_obj["mapCenter"] = list(city_config.map_center)
        payload_obj["mapZoom"] = city_config.map_zoom
    data_json = json.dumps(payload_obj, ensure_ascii=False).replace("</", "<\\/")

    filters = (
        '<div class="ch-mob-bar">'
        '<button type="button" class="ch-mob-btn" id="ch-mob-toggle"><span>⚙️ Filter Comedy Shows</span><span id="ch-mob-status">All</span></button>'
        '</div>'
    )

    body = (
        '<div class="ch-layout">'
        f'{sidebar}'
        '<div class="ch-feed-col">'
        '<div class="ch-feed-head"><span class="ch-feed-count" id="ch-count"></span></div>'
        '<div id="ch-list"></div>'
        '<div class="ch-more-wrap" id="ch-more-wrap" hidden>'
        '<button type="button" class="ch-more-btn" id="ch-more">Load More Shows</button>'
        '</div>'
        '<p class="ch-disclaimer">*Lineups and showtimes are subject to change. Click through to confirm with the club.</p>'
        '</div>'
        '</div>'
        f'<script id="ch-data" type="application/json">{data_json}</script>'
    )
    return hero, filters, body


COMEDY_JS = f"""<script>
(function () {{
  var rawEl = document.getElementById('ch-data');
  if (!rawEl) return;
  var payload = JSON.parse(rawEl.textContent);
  var SHOWS = payload.shows || [];
  var BORO_ORDER = payload.boroOrder || [];
  var BORO_DISPLAY = payload.boroDisplay || {{}};
  var PAGE = {INITIAL_PAGE_SIZE};
  var shownLimit = PAGE;

  var today;
  try {{ today = new Intl.DateTimeFormat('en-CA', {{ timeZone: payload.tz || 'America/New_York' }}).format(new Date()); }}
  catch (e) {{ today = payload.today; }}
  function addDays(iso, n) {{
    var d = new Date(iso + 'T12:00:00Z');
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }}
  var tomorrow = addDays(today, 1);
  var next7 = addDays(today, 7);
  var wd = new Date(today + 'T12:00:00Z').getUTCDay();
  var fri = addDays(today, wd === 0 ? -2 : (wd === 6 ? -1 : 5 - wd));
  var sun = addDays(fri, 2);

  var searchIn = document.getElementById('ch-search');
  var dateSel = document.getElementById('ch-date');
  var timeSel = document.getElementById('ch-time');
  var venueSel = document.getElementById('ch-venue');
  var freeChk = document.getElementById('ch-free');
  var availChk = document.getElementById('ch-avail');
  var boroChks = [].slice.call(document.querySelectorAll('.ch-boro-chk'));
  var styleChks = [].slice.call(document.querySelectorAll('.ch-style-chk'));
  var listEl = document.getElementById('ch-list');
  var countEl = document.getElementById('ch-count');
  var moreWrap = document.getElementById('ch-more-wrap');

  function esc(s) {{
    return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }}

  // Featured carousel scroll arrows
  var car = document.getElementById('ch-carousel');
  var prev = document.getElementById('ch-prev'), next = document.getElementById('ch-next');
  if (car && prev && next) {{
    prev.addEventListener('click', function () {{ car.scrollBy({{ left: -520, behavior: 'smooth' }}); }});
    next.addEventListener('click', function () {{ car.scrollBy({{ left: 520, behavior: 'smooth' }}); }});
  }}

  // Mobile sidebar toggle
  var mobBtn = document.getElementById('ch-mob-toggle');
  var sidebar = document.getElementById('ch-sidebar');
  if (mobBtn && sidebar) {{
    mobBtn.addEventListener('click', function () {{
      sidebar.classList.toggle('open');
      setTimeout(function () {{ if (map) map.invalidateSize(); }}, 120);
    }});
  }}

  // Leaflet club map
  var map = null, layer = null;
  function initMap() {{
    if (map || typeof L === 'undefined') return;
    var el = document.getElementById('ch-map');
    if (!el) return;
    map = L.map(el, {{ scrollWheelZoom: false }}).setView(payload.mapCenter || [40.728, -73.988], payload.mapZoom || 11);
    L.tileLayer('https://{{s}}.basemaps.cartocdn.com/rastertiles/voyager/{{z}}/{{x}}/{{y}}{{r}}.png', {{
      attribution: '&copy; OSM &copy; CARTO', maxZoom: 18
    }}).addTo(map);
    layer = L.layerGroup().addTo(map);
  }}

  function updateMap(filtered) {{
    if (!map) initMap();
    if (!layer) return;
    layer.clearLayers();
    var byVenue = {{}};
    filtered.forEach(function (s) {{
      if (s.lat == null || s.lng == null) return;
      if (!byVenue[s.venue]) byVenue[s.venue] = {{ venue: s.venue, area: s.area, lat: s.lat, lng: s.lng, count: 0 }};
      byVenue[s.venue].count++;
    }});
    Object.keys(byVenue).forEach(function (k) {{
      var v = byVenue[k];
      var sz = v.count >= 10 ? 28 : 22;
      var icon = L.divIcon({{ className: 'ch-pin', html: String(v.count), iconSize: [sz, sz], iconAnchor: [sz/2, sz/2] }});
      L.marker([v.lat, v.lng], {{ icon: icon }})
        .bindPopup('<strong>' + esc(v.venue) + '</strong><br>' + esc(v.area) + ' · ' + v.count + ' shows<br><a href="#" data-filter-venue="' + esc(v.venue) + '" style="color:#E72C21;font-weight:700;">Filter club →</a>')
        .addTo(layer);
    }});
  }}

  document.addEventListener('click', function (ev) {{
    var fv = ev.target.closest('[data-filter-venue]');
    if (fv) {{
      ev.preventDefault();
      venueSel.value = fv.getAttribute('data-filter-venue');
      shownLimit = PAGE; render();
    }}
    var sh = ev.target.closest('.ch-share');
    if (sh) {{
      var u = sh.getAttribute('data-url') || location.href;
      var t = sh.getAttribute('data-title') || document.title;
      if (navigator.share) navigator.share({{ title: t, url: u }}).catch(function () {{}});
      else if (navigator.clipboard) {{
        navigator.clipboard.writeText(u);
        sh.textContent = '✓';
        setTimeout(function () {{ sh.textContent = '⤴'; }}, 1200);
      }}
    }}
  }});

  function cardHtml(s) {{
    var styleLabel = s.style === 'improv' ? 'Improv' : (s.style === 'openmic' ? 'Open Mic' : 'Stand-Up');
    var tags = '';
    if (s.pick) tags += '<span class="ch-tag pick">✨ Editor\\'s Pick</span>';
    if (s.free) tags += '<span class="ch-tag free">Free</span>';
    tags += '<span class="ch-tag">' + styleLabel + '</span>';
    var cta = s.soldout
      ? '<span class="ch-cta soldout">Sold Out</span>'
      : '<a class="ch-cta" href="' + esc(s.url || '#') + '" target="_blank" rel="noopener">' + esc(s.cta) + '</a>';
    var titleHtml = s.url
      ? '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.title) + '</a>'
      : esc(s.title);
    var descHtml = s.desc ? '<p class="ch-desc">' + esc(s.desc) + '</p>' : '';
    return (
      '<article class="ch-card">' +
      '<div class="ch-card-top">' +
      '<div class="ch-card-main">' +
      '<h3 class="ch-card-title">' + titleHtml + '</h3>' +
      '<p class="ch-card-meta"><span class="ch-card-time">' + esc(s.time_lbl) + '</span> · ' +
      '<button type="button" class="ch-venue-btn" data-filter-venue="' + esc(s.venue) + '">' + esc(s.venue) + '</button>' +
      (s.area ? ' · ' + esc(s.area) : '') + '</p>' +
      '</div>' +
      '<div class="ch-card-actions">' + cta +
      '<button type="button" class="ch-share" title="Share show" aria-label="Share show" data-url="' + esc(s.url) + '" data-title="' + esc(s.title) + '">⤴</button>' +
      '</div></div>' +
      '<div class="ch-tags">' + tags + '</div>' +
      descHtml +
      '</article>'
    );
  }}

  function render() {{
    var q = (searchIn.value || '').trim().toLowerCase();
    var df = dateSel.value, tf = timeSel.value, vf = venueSel.value;
    var freeOnly = freeChk.checked, availOnly = availChk.checked;
    var activeBoros = new Set(boroChks.filter(function (c) {{ return c.checked; }}).map(function (c) {{ return c.value; }}));
    var activeStyles = new Set(styleChks.filter(function (c) {{ return c.checked; }}).map(function (c) {{ return c.value; }}));

    var filtered = SHOWS.filter(function (s) {{
      if (s.date < today) return false;
      if (availOnly && s.soldout) return false;
      if (freeOnly && !s.free) return false;
      if (!activeBoros.has(s.borough)) return false;
      if (!activeStyles.has(s.style)) return false;
      if (vf !== 'all' && s.venue !== vf) return false;
      if (df === 'today' && s.date !== today) return false;
      if (df === 'tomorrow' && s.date !== tomorrow) return false;
      if (df === 'weekend' && (s.date < fri || s.date > sun)) return false;
      if (df === 'week' && s.date > next7) return false;
      if (tf === 'matinee' && s.hour >= 17) return false;
      if (tf === 'early' && (s.hour < 17 || s.hour >= 20)) return false;
      if (tf === 'late' && s.hour < 20) return false;
      if (q && (s.title + ' ' + s.venue + ' ' + s.area + ' ' + s.desc).toLowerCase().indexOf(q) === -1) return false;
      return true;
    }});

    var slice = filtered.slice(0, shownLimit);
    countEl.textContent = filtered.length
      ? 'Showing ' + slice.length + ' of ' + filtered.length.toLocaleString() + ' upcoming comedy shows'
      : '0 matching shows';

    if (!slice.length) {{
      listEl.innerHTML = '<div class="ch-empty">No comedy shows match these filters. Try resetting filters or widening the date.</div>';
    }} else {{
      // Group by Date -> Borough
      var byDate = {{}}, dateOrder = [];
      slice.forEach(function (s) {{
        if (!byDate[s.date]) {{ byDate[s.date] = {{ hdr: s.date_hdr, boros: {{}} }}; dateOrder.push(s.date); }}
        if (!byDate[s.date].boros[s.borough]) byDate[s.date].boros[s.borough] = [];
        byDate[s.date].boros[s.borough].push(s);
      }});
      var out = [];
      dateOrder.forEach(function (d) {{
        var day = byDate[d];
        out.push('<h2 class="ch-day-hdr">' + esc(day.hdr) + '</h2>');
        BORO_ORDER.forEach(function (b) {{
          var items = day.boros[b];
          if (!items || !items.length) return;
          out.push('<h3 class="ch-boro-hdr">' + esc(BORO_DISPLAY[b] || b) + '</h3>');
          out.push('<div class="ch-cards">' + items.map(cardHtml).join('') + '</div>');
        }});
      }});
      listEl.innerHTML = out.join('');
    }}
    moreWrap.hidden = slice.length >= filtered.length;
    updateMap(filtered);
  }}

  function onChange() {{ shownLimit = PAGE; render(); }}
  searchIn.addEventListener('input', onChange);
  dateSel.addEventListener('change', onChange);
  timeSel.addEventListener('change', onChange);
  venueSel.addEventListener('change', onChange);
  freeChk.addEventListener('change', onChange);
  availChk.addEventListener('change', onChange);
  boroChks.forEach(function (c) {{ c.addEventListener('change', onChange); }});
  styleChks.forEach(function (c) {{ c.addEventListener('change', onChange); }});
  document.getElementById('ch-reset').addEventListener('click', function () {{
    searchIn.value = ''; dateSel.value = 'all'; timeSel.value = 'all'; venueSel.value = 'all';
    freeChk.checked = false; availChk.checked = true;
    boroChks.forEach(function (c) {{ c.checked = true; }});
    styleChks.forEach(function (c) {{ c.checked = true; }});
    shownLimit = PAGE; render();
  }});
  document.getElementById('ch-more').addEventListener('click', function () {{ shownLimit += PAGE; render(); }});

  render();
}})();
</script>"""
