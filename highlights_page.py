"""The public NYC highlights page (/nyc-event-highlights/): the best events each day for the next 2–3 weeks.

Shows every hand-written / synced highlights.json pick (with its note and badge), grouped by day and
borough, plus date presets (This weekend, Next 7 days, Next 2 weeks, Next 3 weeks) and borough filters.
"""
import json
import os
from datetime import datetime, timedelta
from html import escape

import hub_theme
from newsletter import newsletter_signup_html
from scrapers import EASTERN

ROOT = os.path.dirname(os.path.abspath(__file__))
SLUG = "nyc-event-highlights"
DEFAULT_DAYS = 14
MAX_DAYS = 21
BOROUGH_LABELS = [
    ("manhattan", "Manhattan"),
    ("brooklyn", "Brooklyn"),
    ("queens", "Queens"),
    ("bronx", "The Bronx"),
    ("staten-island", "Staten Island"),
]
TITLE = "NYC Event Highlights: The Best Things to Do Each Day"
DESCRIPTION = (
    "A curated list of the best concerts, DJ nights, comedy, film, markets and free events "
    "across Manhattan, Brooklyn, Queens, the Bronx & Staten Island for the next two to three weeks."
)

PAGE_CSS = """
  main { max-width: 860px; margin: 0 auto; padding: 28px 16px 60px; }
  main h1 { font-size: clamp(26px, 5vw, 36px); line-height: 1.15; margin: 0 0 8px; letter-spacing: -0.01em; }
  .lede { color: var(--muted, #8e96a8); margin: 0 0 18px; max-width: 680px; line-height: 1.5; }
  .guide-links { display: flex; gap: 10px; flex-wrap: wrap; margin: 0 0 18px; }
  .guide-links a { display: inline-block; background: var(--card, #151822); border: 1px solid var(--border, rgba(255,255,255,.1));
    border-radius: 999px; padding: 6px 13px; font-size: 13px; font-weight: 600; color: var(--fg, #eef1f8); text-decoration: none; }
  .guide-links a:hover { border-color: var(--accent, #5d9bff); color: var(--accent, #5d9bff); }
  .controls { position: sticky; top: 0; z-index: 5; background: var(--bg, #0c0e14); padding: 12px 0 14px;
    border-bottom: 1px solid var(--border, rgba(255,255,255,.1)); margin-bottom: 8px; }
  .range { display: flex; gap: 10px; align-items: end; flex-wrap: wrap; }
  .range label { display: flex; flex-direction: column; font-size: 12px; color: var(--muted, #8e96a8); gap: 4px; }
  .range input[type=date] { background: var(--card, #151822); color: var(--fg, #eef1f8);
    border: 1px solid var(--border, rgba(255,255,255,.1)); border-radius: 8px; padding: 7px 9px; font: inherit; font-size: 14px; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
  .chip { background: var(--card, #151822); color: var(--fg, #eef1f8); border: 1px solid var(--border, rgba(255,255,255,.1));
    border-radius: 999px; padding: 5px 12px; font: inherit; font-size: 13px; cursor: pointer; }
  .chip[aria-pressed="true"] { background: var(--accent, #5d9bff); border-color: var(--accent, #5d9bff); color: #fff; }
  .chip-sep { width: 1px; background: var(--border, rgba(255,255,255,.1)); margin: 2px 4px; }
  .status { font-size: 13px; color: var(--muted, #8e96a8); margin-top: 10px; }
  .day { margin-top: 26px; }
  .day h2 { font-size: 19px; margin: 0 0 10px; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .day-name { color: var(--accent, #5d9bff); }
  .day-count { font-size: 12px; font-weight: 500; color: var(--muted, #8e96a8); margin-left: auto; }
  .city-group h3 { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
    color: var(--muted, #8e96a8); margin: 14px 0 6px; }
  .city-group:first-of-type h3 { margin-top: 4px; }
  .picks { list-style: none; margin: 0; padding: 0; background: var(--card, #151822);
    border: 1px solid var(--border, rgba(255,255,255,.1)); border-radius: 12px; overflow: hidden; }
  .pick { display: grid; grid-template-columns: 74px 1fr; gap: 10px; padding: 11px 14px;
    border-top: 1px solid var(--border, rgba(255,255,255,.1)); }
  .pick:first-child { border-top: 0; }
  .pick[data-curated="1"] { background: linear-gradient(90deg, rgba(245,195,91,0.12), transparent 60%); }
  .pick-time { font-size: 13px; font-weight: 600; color: var(--muted, #8e96a8); padding-top: 1px; white-space: nowrap; }
  .pick-title { font-weight: 650; overflow-wrap: anywhere; }
  .pick-title a { color: var(--fg, #eef1f8); text-decoration: none; }
  .pick-title a:hover { color: var(--accent, #5d9bff); text-decoration: underline; }
  .pick-badge { display: inline-block; margin-left: 8px; font-size: 11px; font-weight: 600; color: #f5c35b;
    border: 1px solid currentColor; border-radius: 999px; padding: 0 7px; vertical-align: 2px; }
  .pick-meta { font-size: 13px; color: var(--muted, #8e96a8); overflow-wrap: anywhere; margin-top: 2px; }
  .pick-note { margin: 4px 0 0; font-size: 14px; line-height: 1.45; }
  .pick-empty { padding: 12px 14px; color: var(--muted, #8e96a8); }
  .empty-range { margin-top: 26px; color: var(--muted, #8e96a8); }
  [hidden] { display: none !important; }
  @media (max-width: 520px) {
    .pick { grid-template-columns: 1fr; gap: 2px; }
    .controls { position: static; }
  }
"""


def _safe_url(u):
    return u if isinstance(u, str) and u.startswith(("https://", "http://")) else ""


def _borough_slug(city):
    c = (city or "").lower()
    if "staten" in c:
        return "staten-island"
    if "bronx" in c:
        return "bronx"
    if "queens" in c:
        return "queens"
    if "brooklyn" in c:
        return "brooklyn"
    return "manhattan"


def _fmt_time(e):
    t = e.get("_time")
    if not t or (t.hour == 0 and t.minute == 0):
        return "", "00:00"
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    lbl = f"{h}:{t.minute:02d}{ampm}" if t.minute else f"{h}{ampm}"
    return lbl, t.strftime("%H:%M")


def build_highlight_days(dated=None, today=None, days=None):
    """Build [{"date": date, "picks": [row, ...]}, ...] for MAX_DAYS days."""
    from template import _event_city, _get_event_highlight, _is_event_free, _load_highlights, group_by_date
    from venues_geo import resolve_event_geo

    if dated is None:
        with open(os.path.join(ROOT, "events.json"), encoding="utf-8") as f:
            data = json.load(f)
        dated, _, _ = group_by_date(data.get("venues") or [])

    highlights = _load_highlights()
    today = today or datetime.now(EASTERN).date()
    day_list = list(days) if days else [today + timedelta(days=i) for i in range(MAX_DAYS)]

    by_day = {}
    for entry in dated:
        evs = entry[1] if isinstance(entry, tuple) else [entry]
        for e in evs:
            t = e.get("_time")
            if not t:
                continue
            d = t.date()
            if d < day_list[0] or d > day_list[-1]:
                continue
            hl = _get_event_highlight(e, highlights)
            if not hl:
                continue
            by_day.setdefault(d, []).append((e, hl))

    out = []
    for d in day_list:
        rows = []
        seen = set()
        for e, hl in by_day.get(d, []):
            title = (e.get("name") or "").strip()
            venue = (e.get("venue") or e.get("_source_venue") or "").strip()
            key = (title.lower(), venue.lower())
            if key in seen:
                continue
            seen.add(key)
            geo = resolve_event_geo(e)
            city = _event_city(venue, e.get("source") or "", geo=geo, event=e)
            when, sort_t = _fmt_time(e)
            price = "Free" if _is_event_free(e) else (e.get("price") or "")
            note = (hl.get("note") or "").strip()
            badge = (hl.get("badge") or "✨ Editor's pick").strip()
            curated = not bool(hl.get("auto"))
            rows.append({
                "title": title,
                "url": _safe_url(e.get("url") or ""),
                "venue": venue,
                "time": when,
                "sort": sort_t,
                "price": price,
                "area": (geo or {}).get("neighborhood") or "",
                "borough": _borough_slug(city),
                "note": note,
                "badge": badge,
                "curated": curated,
            })
        rows.sort(key=lambda r: (not r["curated"], r["sort"], r["title"]))
        out.append({"date": d, "picks": rows})
    return out


def _pick_html(p):
    title = escape(p["title"])
    head = f'<a href="{escape(p["url"])}" target="_blank" rel="noopener">{title}</a>' if p["url"] else title
    meta = " · ".join(escape(x) for x in (p["venue"], p["price"], p["area"]) if x)
    badge = f'<span class="pick-badge">{escape(p["badge"])}</span>' if p["badge"] else ""
    note = f'<p class="pick-note">{escape(p["note"])}</p>' if p["note"] else ""
    when = escape(p["time"]) if p["time"] else "All day"
    return (
        f'<li class="pick" data-borough="{p["borough"]}" data-curated="{int(p["curated"])}">'
        f'<span class="pick-time">{when}</span>'
        f'<div class="pick-body"><div class="pick-title">{head}{badge}</div>'
        f'<div class="pick-meta">{meta}</div>{note}</div></li>'
    )


def render_highlights_page(dated=None, site_url=None, today=None, days=None):
    import seo

    site_url = (site_url or seo.get_site_url()).rstrip("/")
    today = today or datetime.now(EASTERN).date()
    if days is None:
        days = build_highlight_days(dated=dated, today=today)

    meta = seo.build_seo_meta_tags(
        title=f"{TITLE} · {seo.SITE_NAME}",
        description=DESCRIPTION,
        path=f"{SLUG}/",
        site_url=site_url,
    )

    sections = []
    for i, day in enumerate(days):
        d = day["date"]
        groups = []
        for b_slug, b_label in BOROUGH_LABELS:
            ps = [p for p in day["picks"] if p["borough"] == b_slug]
            if ps:
                groups.append(
                    f'<div class="city-group" data-borough="{b_slug}"><h3>{b_label}</h3>'
                    f'<ul class="picks">{"".join(_pick_html(p) for p in ps)}</ul></div>'
                )
        items = "".join(groups) or '<ul class="picks"><li class="pick-empty">No highlights picked yet for this day.</li></ul>'
        curated = sum(p["curated"] for p in day["picks"])
        hidden = " hidden" if i >= DEFAULT_DAYS else ""
        sections.append(
            f'<section class="day" data-date="{d.isoformat()}"{hidden}>'
            f'<h2><span class="day-name">{d.strftime("%A")}</span> {d.strftime("%B %-d")}'
            f'<span class="day-count">{len(day["picks"])} picks{f" · {curated} ✨" if curated else ""}</span></h2>'
            f'{items}</section>'
        )

    first, last = days[0]["date"], days[-1]["date"]
    default_to = days[min(DEFAULT_DAYS, len(days)) - 1]["date"]
    total = sum(len(d["picks"]) for d in days[:DEFAULT_DAYS])
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": TITLE,
        "description": DESCRIPTION,
        "url": f"{site_url}/{SLUG}/",
        "isPartOf": {"@type": "WebSite", "name": seo.SITE_NAME, "url": f"{site_url}/"},
    }
    ld_json = json.dumps(ld).replace("</", "<\\/")
    built = datetime.now(EASTERN).strftime("%b %-d, %-I:%M %p")
    borough_chips = (
        '<button class="chip" data-borough="all" aria-pressed="true">All boroughs</button>'
        + "".join(
            f'<button class="chip" data-borough="{b}" aria-pressed="false">{lbl}</button>'
            for b, lbl in BOROUGH_LABELS
        )
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
<script type="application/ld+json">{ld_json}</script>
{hub_theme.THEME_HEAD_JS}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{PAGE_CSS}</style>
</head>
<body>
<header>
  <a href="../" class="logo"><span>NYC</span> Fun Events</a>
  <nav class="hub-nav">
    {seo._hub_nav(None)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
  <h1>NYC Event Highlights</h1>
  <p class="lede">The standout things to do each day across all five boroughs for the next two to three weeks.
  <strong>✨ Hand-picked highlights</strong> (in gold) carry our written notes on why they're worth going to.
  For everything happening across the city, see the <a href="../">full calendar</a>.</p>
  <div class="guide-links">
    <a href="../weekend-guide/">Weekend Guide →</a>
    <a href="../weekday-guide/">Weekday Guide →</a>
    <a href="../">Full Live Calendar</a>
  </div>

  <div class="controls" role="region" aria-label="Choose dates">
    <div class="range">
      <label>From <input type="date" id="from" value="{first.isoformat()}" min="{first.isoformat()}" max="{last.isoformat()}"></label>
      <label>To <input type="date" id="to" value="{default_to.isoformat()}" min="{first.isoformat()}" max="{last.isoformat()}"></label>
    </div>
    <div class="chips" id="presets">
      <button class="chip" data-preset="weekend" aria-pressed="false">This weekend</button>
      <button class="chip" data-preset="7" aria-pressed="false">Next 7 days</button>
      <button class="chip" data-preset="14" aria-pressed="true">Next 2 weeks</button>
      <button class="chip" data-preset="21" aria-pressed="false">Next 3 weeks</button>
      <span class="chip-sep" aria-hidden="true"></span>
      {borough_chips}
      <span class="chip-sep" aria-hidden="true"></span>
      <button class="chip" id="curated" aria-pressed="false">✨ Hand-picked only</button>
    </div>
    <div class="status" id="status" aria-live="polite">{total} picks over {min(DEFAULT_DAYS, len(days))} days</div>
  </div>

  {"".join(sections)}
  <p class="empty-range" id="empty" hidden>Nothing matches these filters. Try more dates or all boroughs.</p>
</main>
{newsletter_signup_html("../")}
<footer><a href="../">{seo.SITE_NAME}</a> · updated {escape(built)} ·
  <a href="../feed.xml">RSS</a> · <a href="../events.ics">Subscribe (iCal)</a></footer>
<script>
(function () {{
  var MAX = {MAX_DAYS}, DAY = 864e5;
  var from = document.getElementById('from'), to = document.getElementById('to');
  var days = [].slice.call(document.querySelectorAll('.day'));
  var status = document.getElementById('status'), empty = document.getElementById('empty');
  var borough = 'all', curatedOnly = false;
  function iso(d) {{ return d.toISOString().slice(0, 10); }}
  function parse(s) {{ return new Date(s + 'T12:00:00Z'); }}
  function add(s, n) {{ return iso(new Date(parse(s).getTime() + n * DAY)); }}
  var today;
  try {{ today = new Intl.DateTimeFormat('en-CA', {{timeZone: 'America/New_York'}}).format(new Date()); }} catch (e) {{ today = from.min; }}
  if (today > from.min && today <= from.max) {{ from.min = to.min = today; }}
  var lo = from.min, hi = from.max;
  function clamp(s) {{ return s < lo ? lo : (s > hi ? hi : s); }}
  function setRange(a, b) {{
    a = clamp(a); b = clamp(b);
    if (b < a) b = a;
    if (b > add(a, MAX - 1)) b = add(a, MAX - 1);
    from.value = a; to.value = b; apply();
  }}
  function press(sel, el) {{ document.querySelectorAll(sel).forEach(function (b) {{ b.setAttribute('aria-pressed', b === el ? 'true' : 'false'); }}); }}
  function apply() {{
    var a = from.value, b = to.value, shown = 0, nd = 0;
    days.forEach(function (sec) {{
      var d = sec.dataset.date, inRange = d >= a && d <= b, n = 0, c = 0;
      sec.querySelectorAll('.pick').forEach(function (li) {{
        var ok = (borough === 'all' || li.dataset.borough === borough) && (!curatedOnly || li.dataset.curated === '1');
        li.hidden = !ok; if (ok) {{ n++; if (li.dataset.curated === '1') c++; }}
      }});
      sec.querySelectorAll('.city-group').forEach(function (g) {{
        g.hidden = !g.querySelector('.pick:not([hidden])');
      }});
      var dc = sec.querySelector('.day-count');
      if (dc) dc.textContent = n + ' pick' + (n === 1 ? '' : 's') + (c ? ' · ' + c + ' ✨' : '');
      sec.hidden = !inRange || n === 0;
      if (!sec.hidden) {{ shown += n; nd++; }}
    }});
    empty.hidden = shown > 0;
    status.textContent = shown + ' picks over ' + nd + ' day' + (nd === 1 ? '' : 's');
  }}
  document.getElementById('presets').addEventListener('click', function (ev) {{
    var b = ev.target.closest('button'); if (!b) return;
    if (b.dataset.preset) {{
      press('[data-preset]', b);
      if (b.dataset.preset === 'weekend') {{
        var wd = parse(lo).getUTCDay(), fri = add(lo, wd === 0 ? -2 : (wd === 6 ? -1 : 5 - wd));
        setRange(fri < lo ? lo : fri, add(fri, 2));
      }} else setRange(lo, add(lo, +b.dataset.preset - 1));
    }} else if (b.dataset.borough) {{ borough = b.dataset.borough; press('[data-borough]', b); apply(); }}
    else if (b.id === 'curated') {{ curatedOnly = !curatedOnly; b.setAttribute('aria-pressed', String(curatedOnly)); apply(); }}
  }});
  function manual() {{ press('[data-preset]', null); setRange(from.value || lo, to.value || from.value || lo); }}
  from.addEventListener('change', manual); to.addEventListener('change', manual);
  setRange(lo, add(lo, {DEFAULT_DAYS - 1}));
}})();
</script>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def write_highlights_page(base_dir, dated=None, site_url=None):
    html = render_highlights_page(dated=dated, site_url=site_url)
    d = os.path.join(base_dir, SLUG)
    os.makedirs(d, exist_ok=True)
    out_path = os.path.join(d, "index.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {SLUG}/index.html: {len(html):,} bytes")
    return out_path


if __name__ == "__main__":
    write_highlights_page(ROOT)
