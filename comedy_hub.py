"""The /comedy/ hub: ComedyRadar-inspired live comedy guide for New York City.

Features:
- Dark comedy-club brick-wall hero with a horizontal Featured Shows carousel (Editor's Picks &
  flagship club headliners, stacking multiple showtimes per card)
- Sticky filter bar: live search, quick date pills (Today / Tomorrow / This Weekend / Next 7 Days /
  All Dates), time-of-day filter, borough-grouped venue dropdown, style pills (Stand-Up / Improv /
  Open Mic / Free), and Available Only toggle
- 2-column split view: crisp show feed on the left (red CTA ticket buttons, amber showtimes,
  clickable venue links, share button, pagination) + sticky interactive Leaflet club map on the right
"""
import json
import re
from datetime import datetime, timedelta
from html import escape

from scrapers import EASTERN
from venues_geo import resolve_event_geo

CARD_LIMIT = 1500
INITIAL_PAGE_SIZE = 25

FLAGSHIP_CLUBS = (
    "comedy cellar", "village underground", "fat black pussycat", "the stand",
    "gotham comedy", "new york comedy club", "the bell house", "caveat",
    "union hall", "littlefield", "ucb", "upright citizens", "second city",
    "asylum nyc", "magnet theater", "pit ", "peoples improv", "carolines",
    "west side comedy", "eastville", "st. marks comedy", "grisly pear",
    "tiny cupboard", "q.e.d.", "qed", "grove 34", "beacon theatre",
    "town hall", "symphony space", "gramercy theatre", "irving plaza",
)

_IMPROV_RE = re.compile(r"\b(improv|sketch|asssscat|harold|ucb|magnet|second city|musical improv|crowd work)\b", re.I)
_OPENMIC_RE = re.compile(r"\b(open mic|open-mic|mic night|bucket pull|sign[- ]?up mic)\b", re.I)
_PRICE_NUM_RE = re.compile(r"\$\s*(\d+(?:\.\d{2})?)")

COMEDY_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Fredoka:wght@600;700&display=swap" rel="stylesheet">\n'
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>'
)

# Subtle brick-wall SVG data URI for the comedy-club hero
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
  --c-amber-text: #D97706;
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
body.comedy-hub main {{
  max-width: none;
  padding: 0 0 48px;
}}
.ch-hero {{
  background-color: #120b0c;
  background-image:
    radial-gradient(ellipse 65% 80% at 50% 0%, rgba(231,44,33,0.28) 0%, rgba(245,158,11,0.09) 42%, rgba(12,8,9,0.92) 100%),
    url("{_BRICK_SVG}");
  color: #fff;
  padding: 28px 20px 30px;
  border-bottom: 1px solid rgba(255,255,255,0.08);
}}
.ch-hero-inner {{ max-width: 1280px; margin: 0 auto; }}
.ch-hero-top {{ text-align: center; margin-bottom: 22px; }}
.ch-hero h1 {{
  font-family: 'Fredoka', system-ui, -apple-system, sans-serif;
  font-size: clamp(26px, 4vw, 38px);
  font-weight: 700;
  margin: 0 0 6px;
  color: #fff;
  letter-spacing: -0.01em;
}}
.ch-stats {{
  font-size: 14px;
  color: rgba(255,255,255,0.78);
  margin: 0;
}}
.ch-carousel-head {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}}
.ch-eyebrow {{
  font-size: 11px;
  font-weight: 700;
  letter-spacing: .1em;
  text-transform: uppercase;
  color: rgba(255,255,255,0.72);
}}
.ch-arrows {{ display: flex; gap: 6px; }}
.ch-arrow {{
  width: 30px; height: 30px; border-radius: 50%;
  border: 1px solid rgba(255,255,255,0.22);
  background: rgba(0,0,0,0.45);
  color: #fff; font-size: 16px; line-height: 1;
  cursor: pointer; display: grid; place-items: center;
}}
.ch-arrow:hover {{ background: var(--c-red); border-color: var(--c-red); }}
.ch-carousel {{
  display: flex;
  gap: 12px;
  overflow-x: auto;
  scroll-snap-type: x mandatory;
  scrollbar-width: none;
  padding-bottom: 4px;
}}
.ch-carousel::-webkit-scrollbar {{ display: none; }}
.ch-feat {{
  flex: 0 0 230px;
  scroll-snap-align: start;
  background: rgba(18,18,24,0.82);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255,255,255,0.12);
  border-radius: 12px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: transform .15s ease, border-color .15s ease;
}}
.ch-feat:hover {{ transform: translateY(-2px); border-color: rgba(245,158,11,0.55); }}
.ch-feat-top {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; }}
.ch-date-pill {{
  display: inline-block; font-size: 11px; font-weight: 700;
  background: rgba(0,0,0,0.65); color: #fff;
  border: 1px solid rgba(255,255,255,0.16);
  border-radius: 999px; padding: 2px 8px;
}}
.ch-pick-pill {{
  font-size: 10px; font-weight: 700; color: #F59E0B;
  background: rgba(245,158,11,0.14); border: 1px solid rgba(245,158,11,0.35);
  border-radius: 999px; padding: 2px 7px;
}}
.ch-feat-title {{
  font-weight: 700; font-size: 15px; line-height: 1.25; color: #fff;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  min-height: 38px;
}}
.ch-feat-venue {{ font-size: 12.5px; color: rgba(255,255,255,0.68); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ch-feat-times {{ margin-top: auto; padding-top: 6px; display: flex; flex-direction: column; gap: 4px; }}
.ch-feat-time {{
  font-size: 12.5px; font-weight: 700; color: #F59E0B; text-decoration: none;
  display: inline-flex; align-items: center; gap: 4px;
}}
.ch-feat-time:hover {{ color: #fbbf24; text-decoration: underline; }}

/* Sticky filter bar */
.ch-filter-bar {{
  position: sticky; top: 0; z-index: 20;
  background: var(--c-surface);
  border-bottom: 1px solid var(--c-border);
  box-shadow: 0 2px 10px rgba(0,0,0,0.06);
  padding: 12px 20px;
}}
.ch-filter-inner {{
  max-width: 1280px; margin: 0 auto;
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
}}
.ch-search-wrap {{ position: relative; flex: 1 1 210px; min-width: 180px; max-width: 300px; }}
.ch-search {{
  width: 100%; padding: 8px 12px 8px 32px;
  border-radius: 999px; border: 1px solid var(--c-border);
  background: var(--c-surface-2); color: var(--c-fg);
  font: inherit; font-size: 13.5px; outline: none;
}}
.ch-search:focus {{ border-color: var(--c-red); box-shadow: 0 0 0 2px rgba(231,44,33,0.18); }}
.ch-search-ic {{ position: absolute; left: 11px; top: 50%; transform: translateY(-50%); font-size: 13px; opacity: .6; pointer-events: none; }}
.ch-pill {{
  padding: 7px 13px; border-radius: 999px;
  border: 1px solid var(--c-border);
  background: var(--c-surface); color: var(--c-fg);
  font: inherit; font-size: 13px; font-weight: 600; cursor: pointer;
  white-space: nowrap; transition: all .12s ease;
}}
.ch-pill:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-pill[aria-pressed="true"] {{ background: var(--c-red); border-color: var(--c-red); color: #fff; }}
.ch-select {{
  padding: 7px 12px; border-radius: 999px;
  border: 1px solid var(--c-border);
  background: var(--c-surface); color: var(--c-fg);
  font: inherit; font-size: 13px; font-weight: 600; cursor: pointer;
  max-width: 210px;
}}
.ch-sep {{ width: 1px; height: 22px; background: var(--c-border); margin: 0 2px; }}

/* 2-column split view */
.ch-split {{
  max-width: 1280px; margin: 20px auto 0; padding: 0 20px;
  display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(320px, 0.85fr);
  gap: 20px; align-items: start;
}}
.ch-feed-head {{
  display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px;
  margin-bottom: 12px;
}}
.ch-feed-label {{ font-size: 11px; font-weight: 700; letter-spacing: .09em; text-transform: uppercase; color: var(--c-muted); }}
.ch-feed-count {{ font-size: 13px; color: var(--c-muted); }}
.ch-active-venue {{
  display: inline-flex; align-items: center; gap: 6px;
  background: rgba(231,44,33,0.12); color: var(--c-red);
  border: 1px solid rgba(231,44,33,0.3); border-radius: 999px;
  padding: 3px 10px; font-size: 12px; font-weight: 700; margin-bottom: 10px;
}}
.ch-active-venue button {{
  background: none; border: 0; color: inherit; font-weight: 800; cursor: pointer; padding: 0 2px;
}}
.ch-list {{ display: flex; flex-direction: column; gap: 12px; }}
.ch-card {{
  background: var(--c-surface);
  border: 1px solid var(--c-border);
  border-radius: 14px;
  padding: 16px 18px;
  transition: border-color .15s ease, box-shadow .15s ease;
}}
.ch-card:hover {{ border-color: rgba(231,44,33,0.4); box-shadow: 0 4px 16px rgba(0,0,0,0.06); }}
.ch-card-top {{
  display: flex; justify-content: space-between; align-items: flex-start; gap: 14px;
}}
.ch-card-main {{ min-width: 0; flex: 1; }}
.ch-card-title {{
  font-size: 17px; font-weight: 700; line-height: 1.25; margin: 0 0 5px;
}}
.ch-card-title a {{ color: var(--c-fg); text-decoration: none; }}
.ch-card-title a:hover {{ color: var(--c-red); }}
.ch-card-time {{
  font-size: 13.5px; font-weight: 700; color: var(--c-amber-text); margin: 0 0 3px;
}}
.ch-card-venue {{
  font-size: 13.5px; color: var(--c-muted); margin: 0;
}}
.ch-venue-btn {{
  background: none; border: 0; padding: 0; font: inherit; color: var(--c-fg);
  font-weight: 600; cursor: pointer; text-align: left;
}}
.ch-venue-btn:hover {{ color: var(--c-red); text-decoration: underline; }}
.ch-card-actions {{
  display: flex; align-items: center; gap: 6px; flex-shrink: 0;
}}
.ch-cta {{
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  min-width: 158px; padding: 9px 14px; border-radius: 8px;
  background: var(--c-red); color: #fff !important;
  font-size: 13.5px; font-weight: 700; text-decoration: none !important;
  transition: background .12s ease; white-space: nowrap;
}}
.ch-cta:hover {{ background: var(--c-red-hover); }}
.ch-cta.soldout {{
  background: var(--c-surface-2); color: var(--c-muted) !important;
  border: 1px solid var(--c-border); pointer-events: none;
}}
.ch-share {{
  width: 36px; height: 36px; border-radius: 8px;
  border: 1px solid var(--c-border); background: var(--c-surface);
  color: var(--c-muted); cursor: pointer; display: grid; place-items: center;
  font-size: 15px;
}}
.ch-share:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }}
.ch-tag {{
  font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
  background: var(--c-surface-2); color: var(--c-muted); border: 1px solid var(--c-border);
}}
.ch-tag.pick {{ background: rgba(245,158,11,0.14); color: var(--c-amber-text); border-color: rgba(245,158,11,0.35); }}
.ch-tag.free {{ background: rgba(16,185,129,0.14); color: #10b981; border-color: rgba(16,185,129,0.35); }}
.ch-desc {{
  margin: 9px 0 0; font-size: 13.5px; line-height: 1.48; color: var(--c-muted);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}}
.ch-more-wrap {{ text-align: center; margin-top: 18px; }}
.ch-more-btn {{
  padding: 10px 26px; border-radius: 999px; border: 0;
  background: var(--c-red); color: #fff; font: inherit; font-size: 14px; font-weight: 700;
  cursor: pointer;
}}
.ch-more-btn:hover {{ background: var(--c-red-hover); }}
.ch-disclaimer {{ text-align: center; font-size: 12px; color: var(--c-muted); font-style: italic; margin-top: 10px; }}
.ch-empty {{
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 14px;
  padding: 32px 20px; text-align: center; color: var(--c-muted);
}}

/* Sticky Map */
.ch-map-col {{ position: sticky; top: 72px; }}
.ch-map-box {{
  border-radius: 14px; overflow: hidden;
  border: 1px solid var(--c-border);
  height: calc(100vh - 104px); min-height: 440px; max-height: 760px;
  background: var(--c-surface-2);
}}
#ch-map {{ width: 100%; height: 100%; }}
.ch-pin {{
  background: #E72C21; color: #fff; font-weight: 800; font-size: 12px;
  border: 2px solid #fff; border-radius: 50%;
  box-shadow: 0 2px 8px rgba(0,0,0,0.35);
  display: flex; align-items: center; justify-content: center;
}}
.ch-mob-map-btn {{ display: none; }}

@media (max-width: 960px) {{
  .ch-split {{ grid-template-columns: 1fr; padding: 0 14px; }}
  .ch-map-col {{ position: static; display: none; }}
  .ch-map-col.open {{ display: block; margin-bottom: 14px; }}
  .ch-map-box {{ height: 340px; min-height: 300px; }}
  .ch-mob-map-btn {{ display: inline-flex; }}
  .ch-card-top {{ flex-direction: column; }}
  .ch-card-actions {{ width: 100%; }}
  .ch-cta {{ flex: 1; }}
  .ch-filter-bar {{ position: static; padding: 10px 14px; }}
}}
"""


def _clean_venue(e):
    v = (e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s*\((?=[^)]*\d)[^)]*\)\s*$", "", v)
    v = re.sub(r"(?i)\s*\(own calendar\)$", "", v)
    return v or "NYC Comedy Club"


def _classify_style(e):
    blob = f"{e.get('name') or ''} {e.get('venue') or ''} {(e.get('description') or '')[:160]}"
    if _OPENMIC_RE.search(blob):
        return "openmic"
    if _IMPROV_RE.search(blob):
        return "improv"
    return "standup"


def _cta_label(price, is_free, soldout):
    if soldout:
        return "Sold Out"
    if is_free:
        return "Free · Info →"
    m = _PRICE_NUM_RE.search(price or "")
    if m:
        amt = m.group(1).removesuffix(".00")
        return f"Tickets from ${amt} →"
    return "Get Tickets →"


def _is_flagship(venue):
    low = (venue or "").lower()
    return any(k in low for k in FLAGSHIP_CLUBS)


def _fmt_time(t):
    if not t or (t.hour == 0 and t.minute == 0):
        return "TBA", 19
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return (f"{h}:{t.minute:02d} {ampm}" if t.minute else f"{h}:00 {ampm}"), t.hour


def _build_featured_cards(rows):
    """Group top Editor's Picks & flagship club headliners into up to 14 carousel cards."""
    candidates = [r for r in rows if not r["soldout"] and (r["pick"] or r["flagship"])]
    candidates.sort(key=lambda r: (not r["pick"], r["date"], r["hour"], r["title"]))
    grouped = {}
    order = []
    for r in candidates:
        key = (r["date"], r["title"].lower(), r["venue"].lower())
        if key not in grouped:
            if len(order) >= 14:
                continue
            grouped[key] = {
                "date_lbl": r["date_short"],
                "title": r["title"],
                "venue": r["venue"],
                "pick": r["pick"],
                "times": [],
            }
            order.append(key)
        slot = (r["time_lbl"], r["url"])
        if slot not in grouped[key]["times"] and len(grouped[key]["times"]) < 3:
            grouped[key]["times"].append(slot)
    cards = []
    for k in order:
        c = grouped[k]
        badge = '<span class="ch-pick-pill">✨ Pick</span>' if c["pick"] else ""
        t_links = "".join(
            f'<a class="ch-feat-time" href="{escape(u)}" target="_blank" rel="noopener">{escape(tl)} · Tickets →</a>'
            if u else f'<span class="ch-feat-time">{escape(tl)}</span>'
            for tl, u in c["times"]
        )
        cards.append(
            '<article class="ch-feat">'
            f'<div class="ch-feat-top"><span class="ch-date-pill">{escape(c["date_lbl"])}</span>{badge}</div>'
            f'<div class="ch-feat-title">{escape(c["title"])}</div>'
            f'<div class="ch-feat-venue">{escape(c["venue"])}</div>'
            f'<div class="ch-feat-times">{t_links}</div>'
            '</article>'
        )
    return "".join(cards), len(order)


def render_body(events, city_of, is_free_fn, query, title, subtitle, city_labels):
    """Return (hero_html, filters_html, body_html) for seo.render_hub_page()."""
    from template import _get_event_highlight, _load_highlights, sold_out_state

    highlights = _load_highlights()
    today = datetime.now(EASTERN).date()
    rows = []
    venue_groups = {}  # borough -> {venue: count}
    for e in events[:CARD_LIMIT]:
        t = e.get("_time")
        if not t:
            continue
        d = t.date()
        venue = _clean_venue(e)
        geo = resolve_event_geo(e) or {}
        borough = city_of(e) or "manhattan"
        b_label = city_labels.get(borough, borough.replace("_", " ").title())
        time_lbl, hour = _fmt_time(t)
        is_free = bool(is_free_fn(e))
        soldout = bool(sold_out_state(e))
        hl = _get_event_highlight(e, highlights)
        style = _classify_style(e)
        desc = (hl.get("note") if hl and hl.get("note") else (e.get("description") or "")).strip()
        desc = re.sub(r"\s+", " ", desc)[:220]
        price = (e.get("price") or "").strip()
        lat = geo.get("lat")
        lng = geo.get("lng")
        row = {
            "title": (e.get("name") or "").strip(),
            "url": (e.get("url") or "").strip(),
            "venue": venue,
            "area": (geo.get("neighborhood") or b_label).strip(),
            "borough": borough,
            "b_label": b_label,
            "date": d.isoformat(),
            "date_short": d.strftime("%a, %b %-d"),
            "time_lbl": time_lbl,
            "hour": hour,
            "price": price,
            "free": is_free,
            "soldout": soldout,
            "cta": _cta_label(price, is_free, soldout),
            "style": style,
            "pick": bool(hl and not hl.get("auto")),
            "flagship": _is_flagship(venue),
            "desc": desc,
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        }
        rows.append(row)
        venue_groups.setdefault(b_label, {})[venue] = venue_groups.get(b_label, {}).get(venue, 0) + 1

    unique_venues = sum(len(v) for v in venue_groups.values())
    feat_html, feat_count = _build_featured_cards(rows)

    # Venue <optgroup> options grouped by borough
    optgroups = []
    for b_label in sorted(venue_groups):
        opts = "".join(
            f'<option value="{escape(v)}">{escape(v)} ({cnt})</option>'
            for v, cnt in sorted(venue_groups[b_label].items(), key=lambda kv: (-kv[1], kv[0]))
        )
        optgroups.append(f'<optgroup label="{escape(b_label)}">{opts}</optgroup>')

    carousel_block = ""
    if feat_html:
        carousel_block = (
            '<div class="ch-carousel-head">'
            '<span class="ch-eyebrow">Featured Shows</span>'
            '<div class="ch-arrows">'
            '<button type="button" class="ch-arrow" id="ch-prev" aria-label="Scroll left">‹</button>'
            '<button type="button" class="ch-arrow" id="ch-next" aria-label="Scroll right">›</button>'
            '</div></div>'
            f'<div class="ch-carousel" id="ch-carousel">{feat_html}</div>'
        )

    hero = (
        '<section class="ch-hero"><div class="ch-hero-inner">'
        '<div class="ch-hero-top">'
        '<h1>Find live comedy shows in New York City</h1>'
        f'<p class="ch-stats">{len(rows):,} upcoming shows · {unique_venues} venues'
        f'{f" · {feat_count} featured" if feat_count else ""}</p>'
        '</div>'
        f'{carousel_block}'
        '</div></section>'
    )

    filters = (
        '<div class="ch-filter-bar" role="region" aria-label="Filter comedy shows">'
        '<div class="ch-filter-inner">'
        '<div class="ch-search-wrap"><span class="ch-search-ic">🔍</span>'
        '<input type="search" id="ch-search" class="ch-search" placeholder="Search comics, shows, clubs…" autocomplete="off"></div>'
        '<button type="button" class="ch-pill" data-date="today" aria-pressed="false">Today</button>'
        '<button type="button" class="ch-pill" data-date="tomorrow" aria-pressed="false">Tomorrow</button>'
        '<button type="button" class="ch-pill" data-date="weekend" aria-pressed="false">This Weekend</button>'
        '<button type="button" class="ch-pill" data-date="all" aria-pressed="true">All Dates</button>'
        '<select id="ch-time" class="ch-select" aria-label="Start time">'
        '<option value="all">🕐 All Times</option>'
        '<option value="matinee">Matinee (before 5 PM)</option>'
        '<option value="early">Early (5–8 PM)</option>'
        '<option value="late">Late (8 PM+)</option>'
        '</select>'
        f'<select id="ch-venue" class="ch-select" aria-label="All venues"><option value="all">📍 All Venues ({unique_venues})</option>{"".join(optgroups)}</select>'
        '<span class="ch-sep" aria-hidden="true"></span>'
        '<button type="button" class="ch-pill" data-style="standup" aria-pressed="false">Stand-Up</button>'
        '<button type="button" class="ch-pill" data-style="improv" aria-pressed="false">Improv</button>'
        '<button type="button" class="ch-pill" data-style="openmic" aria-pressed="false">Open Mic</button>'
        '<button type="button" class="ch-pill" id="ch-free" aria-pressed="false">Free</button>'
        '<button type="button" class="ch-pill" id="ch-avail" aria-pressed="true">Available Only</button>'
        '<button type="button" class="ch-pill ch-mob-map-btn" id="ch-mob-map" aria-pressed="false">🗺️ Map</button>'
        '</div></div>'
    )

    data_json = json.dumps({"today": today.isoformat(), "shows": rows}, ensure_ascii=False).replace("</", "<\\/")
    body = (
        '<div class="ch-split">'
        '<div class="ch-feed-col">'
        '<div class="ch-feed-head">'
        '<span class="ch-feed-label">All Upcoming Shows</span>'
        '<span class="ch-feed-count" id="ch-count"></span>'
        '</div>'
        '<div id="ch-venue-chip"></div>'
        '<div class="ch-list" id="ch-list"></div>'
        '<div class="ch-more-wrap" id="ch-more-wrap" hidden>'
        '<button type="button" class="ch-more-btn" id="ch-more">More Shows</button>'
        '</div>'
        '<p class="ch-disclaimer">*Lineups and showtimes are subject to change. Click through to confirm with the club.</p>'
        '</div>'
        '<aside class="ch-map-col" id="ch-map-col">'
        '<div class="ch-map-box"><div id="ch-map" aria-label="Comedy clubs map"></div></div>'
        '</aside>'
        '</div>'
        f'<script id="ch-data" type="application/json">{data_json}</script>'
    )
    return hero, filters, body


COMEDY_JS = f"""
(function () {{
  var rawEl = document.getElementById('ch-data');
  if (!rawEl) return;
  var payload = JSON.parse(rawEl.textContent);
  var SHOWS = payload.shows || [];
  var PAGE = {INITIAL_PAGE_SIZE};
  var shownLimit = PAGE;

  var today;
  try {{ today = new Intl.DateTimeFormat('en-CA', {{ timeZone: 'America/New_York' }}).format(new Date()); }}
  catch (e) {{ today = payload.today; }}
  function addDays(iso, n) {{
    var d = new Date(iso + 'T12:00:00Z');
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }}
  var tomorrow = addDays(today, 1);
  var wd = new Date(today + 'T12:00:00Z').getUTCDay();
  var fri = addDays(today, wd === 0 ? -2 : (wd === 6 ? -1 : 5 - wd));
  var sun = addDays(fri, 2);

  var state = {{ q: '', date: 'all', time: 'all', venue: 'all', style: 'all', free: false, avail: true }};
  var listEl = document.getElementById('ch-list');
  var countEl = document.getElementById('ch-count');
  var moreWrap = document.getElementById('ch-more-wrap');
  var moreBtn = document.getElementById('ch-more');
  var venueSel = document.getElementById('ch-venue');
  var venueChip = document.getElementById('ch-venue-chip');

  function esc(s) {{
    return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }}

  // Carousel arrows
  var car = document.getElementById('ch-carousel');
  var prev = document.getElementById('ch-prev'), next = document.getElementById('ch-next');
  if (car && prev && next) {{
    prev.addEventListener('click', function () {{ car.scrollBy({{ left: -480, behavior: 'smooth' }}); }});
    next.addEventListener('click', function () {{ car.scrollBy({{ left: 480, behavior: 'smooth' }}); }});
  }}

  // Leaflet map
  var map = null, layer = null;
  function initMap() {{
    if (map || typeof L === 'undefined') return;
    var el = document.getElementById('ch-map');
    if (!el) return;
    map = L.map(el, {{ scrollWheelZoom: false }}).setView([40.728, -73.988], 12);
    L.tileLayer('https://{{s}}.basemaps.cartocdn.com/rastertiles/voyager/{{z}}/{{x}}/{{y}}{{r}}.png', {{
      attribution: '&copy; OpenStreetMap &copy; CARTO', maxZoom: 18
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
      var sz = v.count >= 10 ? 32 : 26;
      var icon = L.divIcon({{
        className: 'ch-pin',
        html: String(v.count),
        iconSize: [sz, sz],
        iconAnchor: [sz / 2, sz / 2]
      }});
      var m = L.marker([v.lat, v.lng], {{ icon: icon }});
      m.bindPopup(
        '<strong>' + esc(v.venue) + '</strong><br>' + esc(v.area) + ' · ' + v.count + ' show' + (v.count === 1 ? '' : 's') +
        '<br><a href="#" data-filter-venue="' + esc(v.venue) + '" style="color:#E72C21;font-weight:700;">Filter to this club →</a>'
      );
      m.addTo(layer);
    }});
  }}

  document.addEventListener('click', function (ev) {{
    var fv = ev.target.closest('[data-filter-venue]');
    if (fv) {{
      ev.preventDefault();
      state.venue = fv.getAttribute('data-filter-venue');
      if (venueSel) venueSel.value = state.venue;
      shownLimit = PAGE;
      render();
      window.scrollTo({{ top: 0, behavior: 'smooth' }});
    }}
    var sh = ev.target.closest('.ch-share');
    if (sh) {{
      var u = sh.getAttribute('data-url') || location.href;
      var t = sh.getAttribute('data-title') || document.title;
      if (navigator.share) {{ navigator.share({{ title: t, url: u }}).catch(function () {{}}); }}
      else if (navigator.clipboard) {{
        navigator.clipboard.writeText(u);
        sh.textContent = '✓';
        setTimeout(function () {{ sh.textContent = '⤴'; }}, 1200);
      }}
    }}
  }});

  function matches(s) {{
    if (s.date < today) return false;
    if (state.avail && s.soldout) return false;
    if (state.free && !s.free) return false;
    if (state.style !== 'all' && s.style !== state.style) return false;
    if (state.venue !== 'all' && s.venue !== state.venue) return false;
    if (state.date === 'today' && s.date !== today) return false;
    if (state.date === 'tomorrow' && s.date !== tomorrow) return false;
    if (state.date === 'weekend' && (s.date < fri || s.date > sun)) return false;
    if (state.time === 'matinee' && s.hour >= 17) return false;
    if (state.time === 'early' && (s.hour < 17 || s.hour >= 20)) return false;
    if (state.time === 'late' && s.hour < 20) return false;
    if (state.q) {{
      var hay = (s.title + ' ' + s.venue + ' ' + s.area + ' ' + s.desc).toLowerCase();
      if (hay.indexOf(state.q) === -1) return false;
    }}
    return true;
  }}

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
      '<h2 class="ch-card-title">' + titleHtml + '</h2>' +
      '<p class="ch-card-time">' + esc(s.date_short) + ' · ' + esc(s.time_lbl) + '</p>' +
      '<p class="ch-card-venue"><button type="button" class="ch-venue-btn" data-filter-venue="' + esc(s.venue) + '">' +
      esc(s.venue) + '</button> · ' + esc(s.area) + '</p>' +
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
    var filtered = SHOWS.filter(matches);
    var slice = filtered.slice(0, shownLimit);
    countEl.textContent = filtered.length
      ? 'Viewing ' + slice.length + ' of ' + filtered.length.toLocaleString() + ' shows'
      : '0 matching shows';
    venueChip.innerHTML = state.venue !== 'all'
      ? '<span class="ch-active-venue">📍 ' + esc(state.venue) + ' <button type="button" id="ch-clear-venue" aria-label="Clear venue">✕</button></span>'
      : '';
    var cv = document.getElementById('ch-clear-venue');
    if (cv) cv.addEventListener('click', function () {{ state.venue = 'all'; venueSel.value = 'all'; shownLimit = PAGE; render(); }});

    listEl.innerHTML = slice.length
      ? slice.map(cardHtml).join('')
      : '<div class="ch-empty">No comedy shows match those filters. Try widening the date or clearing search.</div>';
    moreWrap.hidden = slice.length >= filtered.length;
    updateMap(filtered);
  }}

  document.getElementById('ch-search').addEventListener('input', function (ev) {{
    state.q = ev.target.value.trim().toLowerCase();
    shownLimit = PAGE;
    render();
  }});
  document.querySelectorAll('[data-date]').forEach(function (b) {{
    b.addEventListener('click', function () {{
      state.date = b.getAttribute('data-date');
      document.querySelectorAll('[data-date]').forEach(function (x) {{ x.setAttribute('aria-pressed', String(x === b)); }});
      shownLimit = PAGE;
      render();
    }});
  }});
  document.getElementById('ch-time').addEventListener('change', function (ev) {{
    state.time = ev.target.value; shownLimit = PAGE; render();
  }});
  venueSel.addEventListener('change', function (ev) {{
    state.venue = ev.target.value; shownLimit = PAGE; render();
  }});
  document.querySelectorAll('[data-style]').forEach(function (b) {{
    b.addEventListener('click', function () {{
      var val = b.getAttribute('data-style');
      state.style = state.style === val ? 'all' : val;
      document.querySelectorAll('[data-style]').forEach(function (x) {{
        x.setAttribute('aria-pressed', String(x.getAttribute('data-style') === state.style));
      }});
      shownLimit = PAGE;
      render();
    }});
  }});
  document.getElementById('ch-free').addEventListener('click', function (ev) {{
    state.free = !state.free; ev.currentTarget.setAttribute('aria-pressed', String(state.free));
    shownLimit = PAGE; render();
  }});
  document.getElementById('ch-avail').addEventListener('click', function (ev) {{
    state.avail = !state.avail; ev.currentTarget.setAttribute('aria-pressed', String(state.avail));
    shownLimit = PAGE; render();
  }});
  moreBtn.addEventListener('click', function () {{ shownLimit += PAGE; render(); }});
  var mobBtn = document.getElementById('ch-mob-map');
  var mapCol = document.getElementById('ch-map-col');
  if (mobBtn && mapCol) {{
    mobBtn.addEventListener('click', function () {{
      var open = mapCol.classList.toggle('open');
      mobBtn.setAttribute('aria-pressed', String(open));
      if (open) {{ initMap(); setTimeout(function () {{ if (map) map.invalidateSize(); }}, 150); }}
    }});
  }}

  render();
}})();
"""
