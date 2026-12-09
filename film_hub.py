"""The /film/ page: every movie showtime we know of across the five boroughs, one day at a time.

Listings come in two shapes. Regular showtimes (`film_only`, one film at one cinema on one day,
with every start time in `showtimes`) appear here only. Special screenings (Q&As, 35mm prints,
festivals, one-offs) are ordinary calendar events and appear here and on the main calendar.
The page groups both by day, then by film, then by theater, so a movie playing at six cinemas
reads as one entry with six rows of times.
"""

import re
from datetime import datetime, timezone
from html import escape

from scrapers import EASTERN

CARD_LIMIT = 6000   # listings handed to the page (two weeks of showtimes city-wide)
MAX_DAYS = 14

_CITY_ORDER = ("manhattan", "brooklyn", "queens", "bronx", "staten_island", "citywide")
_CITY_SHORT = {"manhattan": "Manhattan", "brooklyn": "Brooklyn", "queens": "Queens", "bronx": "Bronx",
               "staten_island": "Staten Island", "citywide": "NYC"}

_SPECIAL_TAGS = (
    ("q&a", re.compile(r"(?i)\b(q\s?&\s?a|in person|conversation|talkback|discussion|introduced|intro by)\b"), "Q&A / guest"),
    ("35mm", re.compile(r"(?i)\b(35|70|16)\s?mm\b"), None),
    ("premiere", re.compile(r"(?i)\b(premiere|sneak|preview|advance screening|early access)\b"), "Premiere / preview"),
    ("festival", re.compile(r"(?i)\bfestival\b"), "Festival"),
    ("party", re.compile(r"(?i)\b(party|sing-?along|quote-?along|marathon|movie party|brunch)\b"), "Movie party"),
)

# Venue/series decorations that differ between calendars for the same film.
_PREFIX_RE = re.compile(r"(?i)^(?:film forum|metrograph|ifc center|quad cinema|anthology|film|movie|screening)\s*[:\-–]\s*")
_PAREN_RE = re.compile(r"\s*[\(\[][^)\]]*[\)\]]")
_TAIL_RE = re.compile(r"(?i)\s*(?:[+|–—-]\s*(?:q&a|live|intro|discussion|post-film|panel).*|\s+(?:in\s+)?(?:35|70|16)\s?mm.*|:\s*the imax experience)$")


def film_key(name):
    """'Film Forum: RAISE THE RED LANTERN (35mm)' and 'Raise the Red Lantern' -> same key."""
    t = _PREFIX_RE.sub("", (name or "").strip())
    t = _PAREN_RE.sub("", t)
    t = _TAIL_RE.sub("", t)
    t = re.sub(r"(?i)^the\s+", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def display_title(name):
    t = _PREFIX_RE.sub("", (name or "").strip()).strip()
    if t.isupper() and len(t) > 3:
        t = re.sub(r"\b([A-Z])([A-Z']*)\b", lambda m: m.group(1) + m.group(2).lower(), t)
    return t


def theater_name(e, default_venue="NYC cinema"):
    v = (e.get("venue") or e.get("_source_venue") or "").strip()
    # "SVA Theatre (333 W 23rd St, New York, NY 10011, USA)" -> "SVA Theatre"
    v = re.sub(r"\s*\((?=[^)]*\d)[^)]*\)\s*$", "", v)
    v = re.sub(r"(?i)\s*\(own calendar\)$", "", v)
    return v or default_venue


def special_tags(e):
    blob = f"{e.get('name') or ''} {e.get('film_note') or ''}"
    tags = []
    for key, rx, label in _SPECIAL_TAGS:
        m = rx.search(blob)
        if m:
            tags.append(label or m.group(0).replace(" ", "").lower())
    return tags


def _times(e, tz=EASTERN):
    out = []
    for raw in e.get("showtimes") or [e.get("date")]:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            out.append((dt if dt.tzinfo else dt.replace(tzinfo=tz)).astimezone(tz))
        except (TypeError, ValueError):
            continue
    if not out and isinstance(e.get("_time"), datetime):
        t = e["_time"]
        out.append(t.astimezone(tz) if t.tzinfo else t.replace(tzinfo=tz))
    return out


def _when(t):
    return t.strftime("%-I:%M%p").lower().replace(":00", "")


def group_showings(events, city_of, tz=EASTERN, default_venue="NYC cinema"):
    """{day: {film_key: {"title", "special", "tags", "theaters": {theater: {...}}}}}."""
    days = {}
    for e in events:
        times = _times(e, tz=tz)
        if not times:
            continue
        k = film_key(e.get("name"))
        if not k:
            continue
        theater = theater_name(e, default_venue=default_venue)
        city = city_of(e) if city_of else "citywide"
        tags = special_tags(e)
        special = bool(tags) or not e.get("film_only")
        for t in times:
            day = days.setdefault(t.date(), {})
            film = day.setdefault(k, {"title": display_title(e.get("name")), "special": False, "tags": [],
                                      "theaters": {}, "desc": ""})
            if len(display_title(e.get("name"))) < len(film["title"]):
                film["title"] = display_title(e.get("name"))  # the plainest spelling reads best
            film["special"] = film["special"] or special
            film["tags"] += [x for x in tags if x not in film["tags"]]
            if not film["desc"] and e.get("description"):
                film["desc"] = re.sub(r"\s+", " ", str(e["description"])).strip()[:220]
            row = film["theaters"].setdefault(theater, {"city": city, "times": {}, "special": False, "url": e.get("url")})
            row["special"] = row["special"] or special
            row["times"].setdefault(t.strftime("%H:%M"), (t, e.get("ticket_url") or e.get("url")))
    return days


def _day_label(d, today):
    delta = (d - today).days
    if delta == 0:
        return "Today", d.strftime("%a %-d")
    if delta == 1:
        return "Tomorrow", d.strftime("%a %-d")
    return d.strftime("%a"), d.strftime("%b %-d")


def render_body(events, city_of, query, title, subtitle, city_labels, city_config=None):
    tz = city_config.tz if city_config else EASTERN
    if city_config is not None:
        city_labels = city_labels or city_config.city_labels
        if city_of is None:
            city_of = lambda ev: city_config.infer_city(ev.get("venue"), ev.get("_source_venue") or "", event=ev)
        city_order = tuple(city_config.default_cities)
        city_short = city_config.city_labels
        default_venue = f"{city_config.short_name} cinema"
        home_href = f"/{city_config.slug}/" if city_config.slug else "../"
        area_aria = "Filter by region"
        area_all_label = "All regions"
        store_key_attr = f' data-store-key="{escape(city_config.storage_prefix)}nycfun_film_theaters_v1"'
    else:
        city_order = _CITY_ORDER
        city_short = _CITY_SHORT
        default_venue = "NYC cinema"
        home_href = "../"
        area_aria = "Filter by borough"
        area_all_label = "All boroughs"
        store_key_attr = ""

    today = datetime.now(tz).date()
    days = group_showings(events, city_of, tz=tz, default_venue=default_venue)
    day_keys = sorted(d for d in days if d >= today)[:MAX_DAYS]
    films_all, theaters_all, n_times, cities = set(), set(), 0, set()
    theater_cities = {}
    sections, tabs = [], []
    for i, d in enumerate(day_keys):
        films = days[d]
        order = sorted(films.items(), key=lambda kv: (-len(kv[1]["theaters"]), kv[1]["title"].lower()))
        blocks = []
        for k, f in order:
            films_all.add(k)
            rows = []
            for th, r in sorted(f["theaters"].items(), key=lambda kv: (city_order.index(kv[1]["city"]) if kv[1]["city"] in city_order else 9, kv[0].lower())):
                theaters_all.add(th)
                theater_cities.setdefault(th, r["city"])
                cities.add(r["city"])
                n_times += len(r["times"])
                times = "".join(
                    f'<a class="film-time" href="{escape(url or "#")}" target="_blank" rel="noopener">{_when(t)}</a>'
                    for _hm, (t, url) in sorted(r["times"].items()))
                rows.append(
                    f'<li class="film-row" data-city="{r["city"]}" data-theater="{escape(th)}" data-kind="{"special" if r["special"] else "regular"}">'
                    f'<span class="film-theater">{escape(th)}<span class="film-boro"> · {escape(city_short.get(r["city"], city_labels.get(r["city"], "")))}</span></span>'
                    f'<span class="film-times">{times}</span></li>')
            tags = "".join(f'<span class="film-tag">{escape(x)}</span>' for x in f["tags"][:3])
            n_th = len(f["theaters"])
            count = f'<span class="film-count">{n_th} theaters</span>' if n_th > 1 else ""
            q = escape(f"{f['title']} {' '.join(f['theaters'])}".lower())
            desc = f'<p class="film-desc">{escape(f["desc"])}</p>' if f["desc"] else ""
            first_url = next(iter(f["theaters"].values()))["url"]
            blocks.append(
                f'<article class="film-card{" film-special" if f["special"] else ""}" data-q="{q}">'
                f'<div class="film-head"><h3><a href="{escape(first_url or "#")}" target="_blank" rel="noopener">{escape(f["title"])}</a></h3>{tags}{count}</div>'
                f'{desc}<ul class="film-rows">{"".join(rows)}</ul></article>')
        big, small = _day_label(d, today)
        tabs.append(f'<button type="button" class="film-day-tab{" active" if i == 0 else ""}" data-day="{d.isoformat()}">'
                    f'<strong>{big}</strong><span>{small}</span></button>')
        sections.append(f'<section class="film-day{" active" if i == 0 else ""}" data-day="{d.isoformat()}">'
                        f'<h2 class="film-day-title">{d.strftime("%A, %B")} {d.day}</h2>'
                        f'<div class="film-grid">{"".join(blocks)}</div>'
                        f'<p class="film-empty" hidden>Nothing matches these filters on this day.</p></section>')
    hero = f"""<div class="hero film-hero">
    <div class="film-hero-badge">🎬 MOVIES &amp; FILM</div>
    <h1>{escape(title)}</h1>
    <p>{escape(subtitle)}</p>
    <div class="film-stats"><span><strong>{len(films_all):,}</strong> films</span><span><strong>{len(theaters_all):,}</strong> theaters</span><span><strong>{n_times:,}</strong> showtimes</span></div>
    <a class="cta" href="{home_href}{query}">Open the interactive calendar &amp; map →</a>
  </div>"""
    chips = "".join(f'<button type="button" class="film-chip" data-city="{c}">{escape(city_short.get(c, city_labels.get(c, c.title())))}</button>'
                    for c in city_order if c in cities)
    by_boro = {}
    for th, c in theater_cities.items():
        by_boro.setdefault(c, []).append(th)
    th_groups = []
    for c in city_order:
        if c not in by_boro:
            continue
        lbl = city_short.get(c, c.title())
        items = "".join(
            f'<label class="film-th-opt"><input type="checkbox" class="film-th-chk" value="{escape(th)}" checked><span>{escape(th)}</span></label>'
            for th in sorted(by_boro[c], key=str.lower)
        )
        th_groups.append(f'<div class="film-th-grp"><div class="film-th-boro">{escape(lbl)}</div>{items}</div>')
    theater_picker = (
        '<div class="film-th-wrap">'
        f'<button type="button" class="film-th-btn" id="film-th-btn" aria-expanded="false">🎬 Theaters <span id="film-th-badge">All ({len(theaters_all)})</span> ▾</button>'
        '<div class="film-th-panel" id="film-th-panel" hidden>'
        '<div class="film-th-actions">'
        '<button type="button" class="film-th-act" id="film-th-all">Select all</button>'
        '<button type="button" class="film-th-act" id="film-th-none">Clear</button>'
        '<button type="button" class="film-th-act" id="film-th-done">Done</button>'
        '</div>'
        f'<div class="film-th-list">{"".join(th_groups)}</div>'
        '</div></div>'
    ) if theaters_all else ""
    filters = f"""<div class="film-filters"{store_key_attr}>
    <div class="film-days" role="tablist" aria-label="Pick a day">{"".join(tabs)}</div>
    <div class="film-controls">
      <input type="search" class="film-search" placeholder="Search a movie or theater…" aria-label="Search movies or theaters">
      {theater_picker}
      <div class="film-chip-row" role="group" aria-label="Kind of screening">
        <button type="button" class="film-kind active" data-kind="all">All showtimes</button>
        <button type="button" class="film-kind" data-kind="special">Special screenings</button>
      </div>
      <div class="film-chip-row" role="group" aria-label="{area_aria}">
        <button type="button" class="film-chip active" data-city="all">{area_all_label}</button>{chips}
      </div>
    </div>
  </div>"""
    body = "\n".join(sections) or "<p>No showtimes right now — the full calendar has everything.</p>"
    body += ('<p class="film-note">Times come from each theater\'s own calendar and refresh twice a day; '
             'tap a time for tickets. Special screenings (Q&amp;As, 35mm, premieres, festivals) are also on the main calendar.</p>')
    return hero, filters, body


FILM_FONTS = ""

FILM_CSS = """
  body.film-hub { --film-gold:#f5c26b; --film-red:#e5484d; }
  .film-hero { background: radial-gradient(120% 140% at 0% 0%, #2a1d0f 0%, #12131a 55%, #0c0e14 100%); border:1px solid #2a2f3d; }
  .film-hero-badge { display:inline-block; font-size:12px; letter-spacing:.12em; color:var(--film-gold); font-weight:700; margin-bottom:6px; }
  .film-stats { display:flex; gap:18px; flex-wrap:wrap; margin:10px 0 14px; color:var(--muted); font-size:14px; }
  .film-stats strong { color:var(--fg); font-size:18px; }
  .film-filters { position:sticky; top:0; z-index:5; background:var(--bg); padding:10px 0 8px; border-bottom:1px solid #222736; margin-bottom:14px; }
  .film-days { display:flex; gap:6px; overflow-x:auto; padding-bottom:6px; scrollbar-width:thin; }
  .film-day-tab { flex:0 0 auto; display:flex; flex-direction:column; align-items:center; min-width:64px; padding:6px 10px; border-radius:10px;
    border:1px solid #2a2f3d; background:var(--card); color:var(--muted); cursor:pointer; font:inherit; }
  .film-day-tab strong { color:var(--fg); font-size:14px; } .film-day-tab span { font-size:12px; }
  .film-day-tab.active { border-color:var(--film-gold); background:#241c10; } .film-day-tab.active strong { color:var(--film-gold); }
  .film-controls { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; margin-top:6px; }
  .film-search { flex:1 1 220px; min-width:180px; padding:8px 12px; border-radius:999px; border:1px solid #2a2f3d; background:var(--card); color:var(--fg); font:inherit; }
  .film-chip-row { display:flex; flex-wrap:wrap; gap:6px; }
  .film-chip, .film-kind { padding:5px 12px; border-radius:999px; border:1px solid #2a2f3d; background:var(--card); color:var(--muted); cursor:pointer; font:inherit; font-size:13px; }
  .film-chip.active, .film-kind.active { background:var(--film-gold); border-color:var(--film-gold); color:#1a1206; font-weight:600; }
  .film-th-wrap { position:relative; }
  .film-th-btn { padding:6px 13px; border-radius:999px; border:1px solid #2a2f3d; background:var(--card); color:var(--fg); cursor:pointer; font:inherit; font-size:13px; font-weight:600; }
  .film-th-btn.filtered { border-color:var(--film-gold); color:var(--film-gold); }
  .film-th-panel { position:absolute; left:0; top:calc(100% + 6px); z-index:30; width:min(340px, 88vw); max-height:380px; display:flex; flex-direction:column;
    background:var(--card); border:1px solid #2f3546; border-radius:12px; box-shadow:0 14px 36px rgba(0,0,0,.45); overflow:hidden; }
  .film-th-actions { display:flex; gap:6px; padding:8px 10px; border-bottom:1px solid #232838; }
  .film-th-act { padding:4px 10px; border-radius:6px; border:1px solid #2f3546; background:transparent; color:var(--fg); font:inherit; font-size:12px; cursor:pointer; }
  .film-th-act:last-child { margin-left:auto; background:var(--film-gold); border-color:var(--film-gold); color:#1a1206; font-weight:700; }
  .film-th-list { overflow-y:auto; padding:8px 10px 10px; display:flex; flex-direction:column; gap:10px; }
  .film-th-boro { font-size:11px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; color:var(--muted); margin-bottom:4px; }
  .film-th-opt { display:flex; align-items:center; gap:8px; padding:4px 2px; font-size:13px; color:var(--fg); cursor:pointer; }
  .film-th-opt input { accent-color:var(--film-gold); }
  .film-day { display:none; } .film-day.active { display:block; }
  .film-day-title { font-size:18px; margin:6px 0 12px; color:var(--muted); font-weight:600; }
  .film-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(320px, 1fr)); gap:12px; }
  .film-card { background:var(--card); border:1px solid #232838; border-radius:12px; padding:12px 14px; }
  .film-card.film-special { border-color:#5a4521; box-shadow: inset 3px 0 0 var(--film-gold); }
  .film-head { display:flex; flex-wrap:wrap; align-items:baseline; gap:6px 8px; }
  .film-head h3 { margin:0; font-size:16px; line-height:1.3; flex:1 1 100%; }
  .film-head h3 a { color:var(--fg); text-decoration:none; } .film-head h3 a:hover { color:var(--film-gold); }
  .film-tag { font-size:11px; padding:2px 7px; border-radius:6px; background:#3a2c12; color:var(--film-gold); font-weight:600; }
  .film-count { font-size:11px; color:var(--muted); }
  .film-desc { margin:6px 0 0; font-size:13px; color:var(--muted); line-height:1.4; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .film-rows { list-style:none; margin:8px 0 0; padding:0; display:flex; flex-direction:column; gap:7px; }
  .film-row { display:flex; flex-direction:column; gap:4px; }
  .film-theater { font-size:13px; font-weight:600; color:var(--fg); } .film-boro { color:var(--muted); font-weight:400; }
  .film-times { display:flex; flex-wrap:wrap; gap:5px; }
  .film-time { font-size:12px; padding:3px 8px; border-radius:6px; border:1px solid #2f3546; color:var(--fg); text-decoration:none; font-variant-numeric:tabular-nums; }
  .film-time:hover { border-color:var(--film-gold); color:var(--film-gold); }
  .film-time.past { opacity:.35; }
  .film-empty, .film-note { color:var(--muted); font-size:13px; } .film-note { margin-top:20px; }
  [hidden] { display:none !important; }
"""

FILM_JS = """<script>
(function () {
  var state = { day: null, city: 'all', kind: 'all', q: '', theaters: null };
  var filterWrap = document.querySelector('.film-filters');
  var STORE_KEY = (filterWrap && filterWrap.getAttribute('data-store-key')) || 'nycfun_film_theaters_v1';
  var tabs = document.querySelectorAll('.film-day-tab');
  var days = document.querySelectorAll('.film-day');
  var thBtn = document.getElementById('film-th-btn');
  var thPanel = document.getElementById('film-th-panel');
  var thBadge = document.getElementById('film-th-badge');
  var thChks = [].slice.call(document.querySelectorAll('.film-th-chk'));

  function syncTheaters(save) {
    if (!thChks.length) return;
    var checked = thChks.filter(function (c) { return c.checked; }).map(function (c) { return c.value; });
    var allOn = checked.length === thChks.length;
    state.theaters = allOn ? null : new Set(checked);
    if (thBadge) thBadge.textContent = allOn ? ('All (' + thChks.length + ')') : (checked.length + ' of ' + thChks.length);
    if (thBtn) thBtn.classList.toggle('filtered', !allOn);
    if (save) {
      try {
        if (allOn) localStorage.removeItem(STORE_KEY);
        else localStorage.setItem(STORE_KEY, JSON.stringify(checked));
      } catch (e) {}
    }
  }
  try {
    var saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
    if (Array.isArray(saved) && thChks.length) {
      var set = new Set(saved);
      thChks.forEach(function (c) { c.checked = set.has(c.value); });
      syncTheaters(false);
    }
  } catch (e) {}

  function apply() {
    days.forEach(function (sec) {
      var on = sec.getAttribute('data-day') === state.day;
      sec.classList.toggle('active', on);
      if (!on) return;
      var shown = 0;
      sec.querySelectorAll('.film-card').forEach(function (card) {
        var rows = 0;
        card.querySelectorAll('.film-row').forEach(function (r) {
          var ok = (state.city === 'all' || r.getAttribute('data-city') === state.city) &&
                   (state.kind === 'all' || r.getAttribute('data-kind') === state.kind) &&
                   (!state.theaters || state.theaters.has(r.getAttribute('data-theater')));
          r.hidden = !ok; if (ok) rows++;
        });
        var ok = rows > 0 && (!state.q || card.getAttribute('data-q').indexOf(state.q) !== -1);
        card.hidden = !ok; if (ok) shown++;
      });
      var empty = sec.querySelector('.film-empty'); if (empty) empty.hidden = shown > 0;
    });
    tabs.forEach(function (t) { t.classList.toggle('active', t.getAttribute('data-day') === state.day); });
  }
  if (thBtn && thPanel) {
    thBtn.addEventListener('click', function () {
      var open = thPanel.hidden;
      thPanel.hidden = !open;
      thBtn.setAttribute('aria-expanded', String(open));
    });
    document.addEventListener('click', function (ev) {
      if (!thPanel.hidden && !ev.target.closest('.film-th-wrap')) {
        thPanel.hidden = true; thBtn.setAttribute('aria-expanded', 'false');
      }
    });
    thChks.forEach(function (c) { c.addEventListener('change', function () { syncTheaters(true); apply(); }); });
    var bAll = document.getElementById('film-th-all');
    var bNone = document.getElementById('film-th-none');
    var bDone = document.getElementById('film-th-done');
    if (bAll) bAll.addEventListener('click', function () { thChks.forEach(function (c) { c.checked = true; }); syncTheaters(true); apply(); });
    if (bNone) bNone.addEventListener('click', function () { thChks.forEach(function (c) { c.checked = false; }); syncTheaters(true); apply(); });
    if (bDone) bDone.addEventListener('click', function () { thPanel.hidden = true; thBtn.setAttribute('aria-expanded', 'false'); });
  }
  function group(sel, key, attr) {
    document.querySelectorAll(sel).forEach(function (b) {
      b.addEventListener('click', function () {
        document.querySelectorAll(sel).forEach(function (x) { x.classList.remove('active'); });
        b.classList.add('active'); state[key] = b.getAttribute(attr); apply();
      });
    });
  }
  tabs.forEach(function (t) { t.addEventListener('click', function () { state.day = t.getAttribute('data-day'); apply(); }); });
  group('.film-chip', 'city', 'data-city');
  group('.film-kind', 'kind', 'data-kind');
  var search = document.querySelector('.film-search');
  if (search) search.addEventListener('input', function () { state.q = search.value.trim().toLowerCase(); apply(); });
  // Open on today's date in the visitor's clock (the page is built twice a day), and dim times already past.
  var now = new Date(), pad = function (n) { return (n < 10 ? '0' : '') + n; };
  var today = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
  state.day = (document.querySelector('.film-day-tab[data-day="' + today + '"]') || tabs[0] || { getAttribute: function () { return null; } }).getAttribute('data-day');
  apply();
})();
</script>"""
