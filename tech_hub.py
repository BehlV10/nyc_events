"""The /tech/ hub: NYCTechEvents-inspired editorial guide to NYC tech, AI, startup & founder events.

Features:
- Dark editorial NYC skyline hero with Space Grotesk headline, live stats, and inline search
- Sticky filter bar: quick date pills (All Dates / Today / Tomorrow / This Weekend / Next 7 Days),
  topic filters (AI, Startups & Founders, Hackathons, FinTech & VC, Dev & Engineering, Networking,
  Web3 & Crypto), and Free toggle
- 2-column layout: chronologically grouped editorial event rows on the left (pastel topic pills,
  venue & time metadata, speaker/description preview, pagination) + sticky right sidebar with a
  working interactive Leaflet map (#FF5A00 orange pins) and Popular Channels with live counts
"""
import json
import re
from datetime import datetime
from html import escape

from scrapers import EASTERN
from venues_geo import resolve_event_geo

CARD_LIMIT = 1500
INITIAL_PAGE_SIZE = 30

CHANNELS = [
    ("ai", "Artificial Intelligence", "🤖", re.compile(r"\b(ai|artificial intelligence|llm|gpt|agent|agents|agentic|machine learning|deep learning|genai|claude|openai|anthropic|rag|mcp|neural|hugging face|vision)\b", re.I)),
    ("startups", "Startups & Founders", "🚀", re.compile(r"\b(startup|startups|founder|founders|entrepreneur|pitch|demo day|accelerator|yc|y combinator|bootstrap|seed|series a|gtm|b2b|saas)\b", re.I)),
    ("hackathons", "Hackathons & Demos", "⚡", re.compile(r"\b(hackathon|hack night|build night|demo night|vibecod|vibe cod|coding jam|buildathon|shipathon|code jam)\b", re.I)),
    ("fintech", "FinTech & VC", "💼", re.compile(r"\b(fintech|venture|vc|investor|investors|angel|capital|family office|fundraising|finance|banking|payments)\b", re.I)),
    ("dev", "Dev & Engineering", "💻", re.compile(r"\b(developer|developers|engineer|engineering|python|javascript|typescript|rust|golang|react|kubernetes|cloud|devops|data|security|cybersecurity|open source|infra|software)\b", re.I)),
    ("networking", "Networking & Socials", "🤝", re.compile(r"\b(networking|happy hour|mixer|social|meetup|coffee|breakfast|fireside|panel|dinner|drinks|community|coworking|techwalk)\b", re.I)),
    ("web3", "Web3 & Crypto", "⛓️", re.compile(r"\b(web3|crypto|blockchain|ethereum|solana|bitcoin|defi|nft|onchain|zk)\b", re.I)),
]

TECH_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">\n'
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>'
)

TECH_CSS = """
body.tech-hub {
  --t-accent: #FF5A00;
  --t-accent-hover: #E04E00;
  --t-bg: #0d0f15;
  --t-surface: #151822;
  --t-surface-2: #1c202e;
  --t-border: rgba(255,255,255,0.09);
  --t-fg: #f3f5fa;
  --t-muted: #98a2b3;
  background: var(--t-bg);
  color: var(--t-fg);
}
[data-theme="light"] body.tech-hub,
html[data-theme="light"] body.tech-hub {
  --t-bg: #ffffff;
  --t-surface: #ffffff;
  --t-surface-2: #f8fafc;
  --t-border: #e5e7eb;
  --t-fg: #111827;
  --t-muted: #6b7280;
}
body.tech-hub main { max-width: none; padding: 0 0 56px; }

/* Editorial Hero */
.th-hero {
  background:
    linear-gradient(125deg, rgba(10,14,26,0.92) 0%, rgba(16,20,34,0.82) 55%, rgba(255,90,0,0.22) 100%),
    radial-gradient(ellipse 80% 90% at 85% 10%, rgba(255,90,0,0.25), transparent 60%),
    #0b0e17;
  color: #fff;
  padding: 40px 20px 38px;
  border-bottom: 1px solid rgba(255,255,255,0.08);
}
.th-hero-inner { max-width: 1240px; margin: 0 auto; }
.th-kicker {
  font-size: 11px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase;
  color: var(--t-accent); margin: 0 0 10px;
}
.th-hero h1 {
  font-family: 'Space Grotesk', system-ui, -apple-system, sans-serif;
  font-size: clamp(28px, 4.5vw, 44px); font-weight: 700; line-height: 1.08;
  margin: 0 0 10px; color: #fff; letter-spacing: -0.02em; max-width: 680px;
}
.th-sub { color: rgba(255,255,255,0.78); font-size: 15px; margin: 0 0 20px; max-width: 600px; line-height: 1.5; }
.th-search-row {
  display: flex; max-width: 540px; gap: 0;
  border: 1px solid rgba(255,255,255,0.18); border-radius: 6px; overflow: hidden;
  background: rgba(255,255,255,0.08);
}
.th-search-row input {
  flex: 1; border: 0; background: transparent; color: #fff;
  padding: 11px 14px; font: inherit; font-size: 14px; outline: none;
}
.th-search-row input::placeholder { color: rgba(255,255,255,0.58); }
.th-search-btn {
  border: 0; background: var(--t-accent); color: #fff;
  padding: 0 20px; font: inherit; font-size: 12px; font-weight: 700;
  letter-spacing: .08em; text-transform: uppercase; cursor: pointer;
}
.th-search-btn:hover { background: var(--t-accent-hover); }

/* Sticky Filter Strip */
.th-filters {
  position: sticky; top: 0; z-index: 20;
  background: var(--t-surface);
  border-bottom: 1px solid var(--t-border);
  padding: 11px 20px;
}
.th-filters-inner {
  max-width: 1240px; margin: 0 auto;
  display: flex; flex-wrap: wrap; gap: 7px; align-items: center;
}
.th-pill {
  padding: 6px 12px; border-radius: 999px;
  border: 1px solid var(--t-border); background: var(--t-surface); color: var(--t-fg);
  font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; white-space: nowrap;
  transition: all .12s ease;
}
.th-pill:hover { border-color: var(--t-accent); color: var(--t-accent); }
.th-pill[aria-pressed="true"] { background: var(--t-fg); border-color: var(--t-fg); color: var(--t-bg); }
.th-pill.accent[aria-pressed="true"] { background: var(--t-accent); border-color: var(--t-accent); color: #fff; }
.th-sep { width: 1px; height: 20px; background: var(--t-border); margin: 0 3px; }

/* 2-Column Editorial Layout */
.th-grid {
  max-width: 1240px; margin: 24px auto 0; padding: 0 20px;
  display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(290px, 0.9fr);
  gap: 28px; align-items: start;
}
.th-feed-bar {
  display: flex; justify-content: space-between; align-items: baseline;
  margin-bottom: 14px; font-size: 13px; color: var(--t-muted);
}
.th-day-hdr {
  font-family: 'Space Grotesk', system-ui, sans-serif;
  font-size: 12px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase;
  padding: 18px 0 7px; margin: 0;
  border-bottom: 2px solid var(--t-fg);
  color: var(--t-fg);
}
.th-day-hdr:first-child { padding-top: 0; }
.th-row {
  display: flex; justify-content: space-between; align-items: flex-start; gap: 14px;
  padding: 14px 4px; border-bottom: 1px solid var(--t-border);
  text-decoration: none; color: inherit; transition: background .12s ease;
}
.th-row:hover { background: var(--t-surface-2); }
.th-row-main { min-width: 0; flex: 1; }
.th-tags { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 5px; }
.th-tag {
  font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 4px;
  background: rgba(99,102,241,0.14); color: #818cf8;
}
[data-theme="light"] .th-tag { background: #eef2ff; color: #4338ca; }
.th-tag.t-ai { background: rgba(139,92,246,0.16); color: #a78bfa; }
[data-theme="light"] .th-tag.t-ai { background: #f3e8ff; color: #6d28d9; }
.th-tag.t-startups { background: rgba(255,90,0,0.15); color: #fb923c; }
[data-theme="light"] .th-tag.t-startups { background: #ffedd5; color: #c2410c; }
.th-tag.t-hackathons { background: rgba(236,72,153,0.15); color: #f472b6; }
[data-theme="light"] .th-tag.t-hackathons { background: #fce7f3; color: #be185d; }
.th-tag.t-free { background: rgba(16,185,129,0.15); color: #34d399; }
[data-theme="light"] .th-tag.t-free { background: #dcfce7; color: #15803d; }
.th-row-title {
  font-family: 'Space Grotesk', system-ui, sans-serif;
  font-size: 16.5px; font-weight: 700; line-height: 1.25; margin: 0 0 4px; color: var(--t-fg);
}
.th-row:hover .th-row-title { color: var(--t-accent); }
.th-row-meta { font-size: 13px; color: var(--t-muted); margin: 0; }
.th-row-desc {
  margin: 5px 0 0; font-size: 13px; color: var(--t-muted); line-height: 1.45;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.th-arrow { font-size: 18px; color: var(--t-muted); padding-top: 8px; flex-shrink: 0; }
.th-row:hover .th-arrow { color: var(--t-accent); transform: translateX(2px); }
.th-more-wrap { text-align: center; margin-top: 20px; }
.th-more-btn {
  padding: 10px 24px; border-radius: 6px; border: 1px solid var(--t-fg);
  background: transparent; color: var(--t-fg); font: inherit; font-size: 13px; font-weight: 700;
  letter-spacing: .04em; text-transform: uppercase; cursor: pointer;
}
.th-more-btn:hover { background: var(--t-accent); border-color: var(--t-accent); color: #fff; }
.th-empty { padding: 28px 16px; text-align: center; color: var(--t-muted); border: 1px solid var(--t-border); border-radius: 8px; }

/* Sidebar */
.th-side { position: sticky; top: 68px; display: flex; flex-direction: column; gap: 18px; }
.th-panel {
  background: var(--t-surface); border: 1px solid var(--t-border); border-radius: 10px; overflow: hidden;
}
.th-panel-hdr {
  padding: 12px 14px; border-bottom: 1px solid var(--t-border);
  font-family: 'Space Grotesk', system-ui, sans-serif;
  font-size: 13px; font-weight: 700; letter-spacing: .04em; text-transform: uppercase;
  display: flex; justify-content: space-between; align-items: center;
}
.th-panel-sub { font-size: 12px; font-weight: 500; color: var(--t-muted); text-transform: none; letter-spacing: 0; }
#th-map { width: 100%; height: 260px; background: var(--t-surface-2); }
.th-pin {
  background: #FF5A00; color: #fff; font-weight: 800; font-size: 11px;
  border: 2px solid #fff; border-radius: 50%;
  box-shadow: 0 2px 6px rgba(0,0,0,0.35);
  display: flex; align-items: center; justify-content: center;
}
.th-chan-list { list-style: none; margin: 0; padding: 6px 0; }
.th-chan-btn {
  width: 100%; background: none; border: 0; padding: 9px 14px;
  display: flex; justify-content: space-between; align-items: center;
  color: var(--t-fg); font: inherit; font-size: 13.5px; cursor: pointer; text-align: left;
}
.th-chan-btn:hover { background: var(--t-surface-2); color: var(--t-accent); }
.th-chan-btn.active { background: rgba(255,90,0,0.1); color: var(--t-accent); font-weight: 700; }
.th-chan-cnt { font-size: 12px; color: var(--t-muted); }

@media (max-width: 920px) {
  .th-grid { grid-template-columns: 1fr; padding: 0 14px; }
  .th-side { position: static; }
  .th-filters { position: static; padding: 10px 14px; }
  .th-hero { padding: 28px 14px 26px; }
}
"""


def _clean_venue(e):
    v = (e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s*\((?=[^)]*\d)[^)]*\)\s*$", "", v)
    v = re.sub(r"(?i)\s*\(own calendar\)$", "", v)
    return v or "NYC"


def _topics_for(e):
    blob = f"{e.get('name') or ''} {e.get('venue') or ''} {(e.get('description') or '')[:260]}"
    out = []
    for key, _lbl, _ic, rx in CHANNELS:
        if rx.search(blob):
            out.append(key)
    return out or ["networking"]


def _fmt_time(t):
    if not t or (t.hour == 0 and t.minute == 0):
        return "TBA"
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return f"{h}:{t.minute:02d} {ampm}" if t.minute else f"{h}:00 {ampm}"


def render_body(events, city_of, is_free_fn, query, title, subtitle, city_labels):
    """Return (hero_html, filters_html, body_html) for seo.render_hub_page()."""
    today = datetime.now(EASTERN).date()
    rows = []
    chan_counts = {k: 0 for k, *_ in CHANNELS}
    free_count = 0
    venues = set()

    for e in events[:CARD_LIMIT]:
        t = e.get("_time")
        if not t:
            continue
        d = t.date()
        venue = _clean_venue(e)
        venues.add(venue)
        geo = resolve_event_geo(e) or {}
        borough = city_of(e) or "manhattan"
        b_label = city_labels.get(borough, borough.replace("_", " ").title())
        is_free = bool(is_free_fn(e))
        if is_free:
            free_count += 1
        topics = _topics_for(e)
        for tk in topics:
            chan_counts[tk] = chan_counts.get(tk, 0) + 1
        desc = re.sub(r"\s+", " ", (e.get("description") or "").strip())[:220]
        price = "Free" if is_free else (e.get("price") or "").strip()
        lat, lng = geo.get("lat"), geo.get("lng")
        rows.append({
            "title": (e.get("name") or "").strip(),
            "url": (e.get("url") or "").strip(),
            "venue": venue,
            "area": (geo.get("neighborhood") or b_label).strip(),
            "date": d.isoformat(),
            "day_hdr": d.strftime("%A, %b %-d"),
            "time_lbl": _fmt_time(t),
            "price": price,
            "free": is_free,
            "topics": topics,
            "desc": desc,
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        })

    hero = (
        '<section class="th-hero"><div class="th-hero-inner">'
        '<p class="th-kicker">NYC · TECH &amp; STARTUP EVENTS</p>'
        '<h1>New York Tech, AI &amp; Startup Events</h1>'
        f'<p class="th-sub">{len(rows):,} upcoming conferences, AI meetups, hackathons, founder socials and demos across {len(venues)} NYC venues — pulled from Luma, Gary\'s Guide, Meetup &amp; Eventbrite.</p>'
        '<form class="th-search-row" id="th-search-form">'
        '<input type="search" id="th-search" placeholder="Search AI, startups, hackathons, venues…" autocomplete="off">'
        '<button type="submit" class="th-search-btn">Search</button>'
        '</form>'
        '</div></section>'
    )

    topic_pills = "".join(
        f'<button type="button" class="th-pill accent" data-topic="{k}" aria-pressed="false">{ic} {escape(lbl.split(" &")[0])}</button>'
        for k, lbl, ic, _ in CHANNELS
    )
    filters = (
        '<div class="th-filters" role="region" aria-label="Filter tech events">'
        '<div class="th-filters-inner">'
        '<button type="button" class="th-pill" data-date="all" aria-pressed="true">All Dates</button>'
        '<button type="button" class="th-pill" data-date="today" aria-pressed="false">Today</button>'
        '<button type="button" class="th-pill" data-date="tomorrow" aria-pressed="false">Tomorrow</button>'
        '<button type="button" class="th-pill" data-date="weekend" aria-pressed="false">This Weekend</button>'
        '<button type="button" class="th-pill" data-date="week" aria-pressed="false">Next 7 Days</button>'
        '<span class="th-sep" aria-hidden="true"></span>'
        f'{topic_pills}'
        '<button type="button" class="th-pill accent" id="th-free" aria-pressed="false">Free</button>'
        '</div></div>'
    )

    chan_items = "".join(
        f'<li><button type="button" class="th-chan-btn" data-chan="{k}">'
        f'<span>{ic} {escape(lbl)}</span><span class="th-chan-cnt">{chan_counts.get(k, 0)}</span></button></li>'
        for k, lbl, ic, _ in CHANNELS
    ) + (
        f'<li><button type="button" class="th-chan-btn" data-chan="free">'
        f'<span>🎟️ Free Events</span><span class="th-chan-cnt">{free_count}</span></button></li>'
    )

    topic_labels = {k: lbl.split(" &")[0] for k, lbl, *_ in CHANNELS}
    data_json = json.dumps({"today": today.isoformat(), "labels": topic_labels, "events": rows}, ensure_ascii=False).replace("</", "<\\/")
    body = (
        '<div class="th-grid">'
        '<div class="th-feed">'
        '<div class="th-feed-bar"><span id="th-count"></span><span id="th-active-filter"></span></div>'
        '<div id="th-list"></div>'
        '<div class="th-more-wrap" id="th-more-wrap" hidden>'
        '<button type="button" class="th-more-btn" id="th-more">Load More Events</button>'
        '</div>'
        '</div>'
        '<aside class="th-side">'
        '<div class="th-panel">'
        '<div class="th-panel-hdr"><span>Map</span><span class="th-panel-sub" id="th-map-cnt"></span></div>'
        '<div id="th-map" aria-label="NYC tech events map"></div>'
        '</div>'
        '<div class="th-panel">'
        '<div class="th-panel-hdr"><span>Popular Channels</span></div>'
        f'<ul class="th-chan-list">{chan_items}</ul>'
        '</div>'
        '</aside>'
        '</div>'
        f'<script id="th-data" type="application/json">{data_json}</script>'
    )
    return hero, filters, body


TECH_JS = f"""
(function () {{
  var raw = document.getElementById('th-data');
  if (!raw) return;
  var payload = JSON.parse(raw.textContent);
  var EVENTS = payload.events || [];
  var LABELS = payload.labels || {{}};
  var PAGE = {INITIAL_PAGE_SIZE};
  var limit = PAGE;

  var today;
  try {{ today = new Intl.DateTimeFormat('en-CA', {{ timeZone: 'America/New_York' }}).format(new Date()); }}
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

  var state = {{ q: '', date: 'all', topic: 'all', free: false, venue: 'all' }};
  var listEl = document.getElementById('th-list');
  var countEl = document.getElementById('th-count');
  var filterEl = document.getElementById('th-active-filter');
  var mapCnt = document.getElementById('th-map-cnt');
  var moreWrap = document.getElementById('th-more-wrap');

  function esc(s) {{
    return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }}

  var map = null, layer = null;
  function initMap() {{
    if (map || typeof L === 'undefined') return;
    var el = document.getElementById('th-map');
    if (!el) return;
    map = L.map(el, {{ scrollWheelZoom: false }}).setView([40.736, -73.992], 12);
    L.tileLayer('https://{{s}}.basemaps.cartocdn.com/rastertiles/voyager/{{z}}/{{x}}/{{y}}{{r}}.png', {{
      attribution: '&copy; OpenStreetMap &copy; CARTO', maxZoom: 18
    }}).addTo(map);
    layer = L.layerGroup().addTo(map);
  }}

  function updateMap(filtered) {{
    if (!map) initMap();
    if (!layer) return;
    layer.clearLayers();
    var byV = {{}}, mapped = 0;
    filtered.forEach(function (e) {{
      if (e.lat == null || e.lng == null) return;
      mapped++;
      if (!byV[e.venue]) byV[e.venue] = {{ venue: e.venue, area: e.area, lat: e.lat, lng: e.lng, count: 0 }};
      byV[e.venue].count++;
    }});
    if (mapCnt) mapCnt.textContent = mapped + ' pinned';
    Object.keys(byV).forEach(function (k) {{
      var v = byV[k];
      var sz = v.count >= 10 ? 30 : 24;
      var icon = L.divIcon({{ className: 'th-pin', html: String(v.count), iconSize: [sz, sz], iconAnchor: [sz/2, sz/2] }});
      L.marker([v.lat, v.lng], {{ icon: icon }})
        .bindPopup('<strong>' + esc(v.venue) + '</strong><br>' + esc(v.area) + ' · ' + v.count + ' events<br><a href="#" data-vfilter="' + esc(v.venue) + '" style="color:#FF5A00;font-weight:700;">Filter venue →</a>')
        .addTo(layer);
    }});
  }}

  document.addEventListener('click', function (ev) {{
    var vf = ev.target.closest('[data-vfilter]');
    if (vf) {{
      ev.preventDefault();
      state.venue = vf.getAttribute('data-vfilter');
      limit = PAGE; render();
    }}
  }});

  function matches(e) {{
    if (e.date < today) return false;
    if (state.free && !e.free) return false;
    if (state.topic !== 'all' && e.topics.indexOf(state.topic) === -1) return false;
    if (state.venue !== 'all' && e.venue !== state.venue) return false;
    if (state.date === 'today' && e.date !== today) return false;
    if (state.date === 'tomorrow' && e.date !== tomorrow) return false;
    if (state.date === 'weekend' && (e.date < fri || e.date > sun)) return false;
    if (state.date === 'week' && e.date > next7) return false;
    if (state.q) {{
      var hay = (e.title + ' ' + e.venue + ' ' + e.area + ' ' + e.desc).toLowerCase();
      if (hay.indexOf(state.q) === -1) return false;
    }}
    return true;
  }}

  function render() {{
    var filtered = EVENTS.filter(matches);
    var slice = filtered.slice(0, limit);
    countEl.textContent = filtered.length
      ? 'Showing ' + slice.length + ' of ' + filtered.length.toLocaleString() + ' upcoming tech events'
      : '0 matching events';
    filterEl.innerHTML = state.venue !== 'all'
      ? '📍 ' + esc(state.venue) + ' <a href="#" id="th-clear-v" style="color:#FF5A00;font-weight:700;">Clear</a>'
      : '';
    var cv = document.getElementById('th-clear-v');
    if (cv) cv.addEventListener('click', function (e) {{ e.preventDefault(); state.venue = 'all'; limit = PAGE; render(); }});

    if (!slice.length) {{
      listEl.innerHTML = '<div class="th-empty">No tech events match these filters. Try widening the date or clearing search.</div>';
    }} else {{
      var out = [], curDay = '';
      slice.forEach(function (e) {{
        if (e.date !== curDay) {{
          curDay = e.date;
          out.push('<h2 class="th-day-hdr">' + esc(e.day_hdr) + '</h2>');
        }}
        var tags = e.topics.slice(0, 2).map(function (tk) {{
          return '<span class="th-tag t-' + tk + '">' + esc(LABELS[tk] || tk) + '</span>';
        }}).join('');
        if (e.free) tags += '<span class="th-tag t-free">Free</span>';
        var meta = [e.venue, e.area, e.time_lbl, (!e.free && e.price ? e.price : '')].filter(Boolean).join(' · ');
        var desc = e.desc ? '<p class="th-row-desc">' + esc(e.desc) + '</p>' : '';
        out.push(
          '<a class="th-row" href="' + esc(e.url || '#') + '" target="_blank" rel="noopener">' +
          '<div class="th-row-main"><div class="th-tags">' + tags + '</div>' +
          '<h3 class="th-row-title">' + esc(e.title) + '</h3>' +
          '<p class="th-row-meta">' + esc(meta) + '</p>' + desc + '</div>' +
          '<span class="th-arrow" aria-hidden="true">→</span></a>'
        );
      }});
      listEl.innerHTML = out.join('');
    }}
    moreWrap.hidden = slice.length >= filtered.length;
    updateMap(filtered);
  }}

  function syncTopicUI() {{
    document.querySelectorAll('[data-topic]').forEach(function (b) {{
      b.setAttribute('aria-pressed', String(b.getAttribute('data-topic') === state.topic));
    }});
    document.querySelectorAll('[data-chan]').forEach(function (b) {{
      var c = b.getAttribute('data-chan');
      b.classList.toggle('active', (c === 'free' && state.free) || (c === state.topic));
    }});
    document.getElementById('th-free').setAttribute('aria-pressed', String(state.free));
  }}

  var searchIn = document.getElementById('th-search');
  searchIn.addEventListener('input', function () {{ state.q = searchIn.value.trim().toLowerCase(); limit = PAGE; render(); }});
  document.getElementById('th-search-form').addEventListener('submit', function (e) {{
    e.preventDefault(); state.q = searchIn.value.trim().toLowerCase(); limit = PAGE; render();
  }});
  document.querySelectorAll('[data-date]').forEach(function (b) {{
    b.addEventListener('click', function () {{
      state.date = b.getAttribute('data-date');
      document.querySelectorAll('[data-date]').forEach(function (x) {{ x.setAttribute('aria-pressed', String(x === b)); }});
      limit = PAGE; render();
    }});
  }});
  document.querySelectorAll('[data-topic]').forEach(function (b) {{
    b.addEventListener('click', function () {{
      var v = b.getAttribute('data-topic');
      state.topic = state.topic === v ? 'all' : v;
      syncTopicUI(); limit = PAGE; render();
    }});
  }});
  document.getElementById('th-free').addEventListener('click', function () {{
    state.free = !state.free; syncTopicUI(); limit = PAGE; render();
  }});
  document.querySelectorAll('[data-chan]').forEach(function (b) {{
    b.addEventListener('click', function () {{
      var c = b.getAttribute('data-chan');
      if (c === 'free') state.free = !state.free;
      else state.topic = state.topic === c ? 'all' : c;
      syncTopicUI(); limit = PAGE; render();
      window.scrollTo({{ top: 240, behavior: 'smooth' }});
    }});
  }});
  document.getElementById('th-more').addEventListener('click', function () {{ limit += PAGE; render(); }});

  render();
}})();
"""
