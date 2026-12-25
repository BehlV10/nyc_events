#!/usr/bin/env python3
"""Prototype: turn a built homepage into a lighter one. Not part of the deploy.

    python3 scripts/lean_pages.py <built folder> <output folder>

Reads index.html and deferred_days_N.html as template.py wrote them and writes the same page with
- the events still to come, up to ten a category, as ordinary HTML (first paint, search engines, no-script),
- every other card as compact data (deferred_days_N.json, and one block in the page), drawn by static/lean.js,
- a venue search box (venues.<hash>.json, fetched when it's used) in place of the list of 2,000 checkboxes.

It works on the finished page so that template.py, which many changes touch, stays as it is. Every edit to the page's
script goes through swap(), which fails if the text it expects has changed.
"""
import collections
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEAD = 10

MAPS = "https://www.google.com/maps/search/?api=1&amp;query="
CARD = re.compile(r'<li (class="event[^>]*)>(.*?)</li>', re.S)
STAR = '<button type="button" class="star-btn" aria-label="Add to My Schedule">☆</button>'
PIN = ' <button type="button" class="venue-map-jump" aria-label="Show on map">📍</button>'
CAL = ('<button type="button" class="cal-btn" aria-label="Add to calendar" title="Add to calendar" aria-haspopup="menu" '
       'aria-expanded="false">📅</button>')
INNER = re.compile(
    r'<div class="when">(?P<when>.*?)</div><div class="what">' + re.escape(STAR) +
    r'(?:<a href="(?P<url>[^"]*)" target="_blank" rel="noopener">(?P<title>[^<]*)</a>|(?P<plain>[^<]*))(?P<badges>.*?)'
    r'<div class="venue-tag"><span class="vt1">(?:(?P<ptag><span class="(?:price|badge).*?</span>) · )?'
    r'(?P<pill><(?P<pt>button|span)[^>]*class="cat-pill[^>]*>.*?</(?P=pt)>)'
    r'(?: · <a class="venue-link" href="(?P<vh>[^"]*)"[^>]*>(?P<vn>[^<]*)</a>)?</span>'
    r'<span class="vt2">(?P<pin>' + re.escape(PIN) + r')?(?P<area>.*?<span class="subarea-tag[^>]*><i>· </i>[^<]*</span>)'
    r'(?P<extra>.*?)(?P<cal>' + re.escape(CAL) + r')?</span></div>(?P<body>.*)</div>', re.S)
FLAGS = {"data-soldout": 1, "data-highlight": 2, "data-free": 4, "data-lgbtq": 8, "data-pic": 16, "data-sp": 32}
FIELDS = ["cls", "cat", "bucket", "genre", "src", "pres", "city", "sub", "recur", "fl", "price", "show", "e", "t", "len", "mins",
          "geo", "when", "url", "title", "badges", "ptag", "pill", "vn", "vh", "area", "extra", "nocal", "body", "raw"]


def clock(m):
    return f"{m // 60 % 12 or 12}:{m % 60:02d} {'AM' if m < 720 else 'PM'}"


def quote(t):
    from urllib.parse import quote as q
    return q(t)


def pack_card(attr_text, inner):
    """A card as a small dict; {"raw": [attributes, contents]} when it has a shape the fields can't hold."""
    r = dict.fromkeys(FIELDS, 0)
    a = dict(re.findall(r'([\w-]+)="([^"]*)"', attr_text))
    m = INNER.fullmatch(inner)
    try:
        if not m:
            raise ValueError("shape")
        t, end = int(a.get("data-epoch", 0)), int(a.get("data-end-epoch", 0))
        if t % 60 or end % 60:
            raise ValueError("seconds")
        g = m.groupdict()
        vn, vh = g["vn"] or "", g["vh"] or ""
        if vh.startswith("venues/"):
            vh = "/" + vh[7:-1]
        elif vh:
            base, target = quote(html.unescape(vn)), vh[len(MAPS):]
            if not vh.startswith(MAPS) or not target.startswith(base):
                raise ValueError("map link")
            from urllib.parse import unquote
            vh = unquote(target[len(base):])
        mins = int(a["data-time-mins"])
        r.update(cls=a["class"], cat=a["data-cat"], bucket=a["data-bucket"], genre=a.get("data-genre", 0), src=a["data-venue"],
                 pres=1 if a.get("data-presenter") == a["data-venue"] else a.get("data-presenter", 0), city=a["data-city"],
                 sub=a["data-subarea"], recur=int(a["data-recur"] == "weekly"), fl=sum(v for k, v in FLAGS.items() if k in a),
                 price=a.get("data-price", 0), show=a.get("data-show", 0), e=a.get("data-e", 0), t=t // 60,
                 len=(end - t) // 60 if end else 0, mins=mins,
                 geo=[a["data-lat"], a["data-lng"], 1 if a["data-venue-name"] == vn else a["data-venue-name"], a["data-neighborhood"]] if "data-lat" in a else 0,
                 when=1 if mins >= 0 and g["when"] == clock(mins) else g["when"], url=g["url"] or 0,
                 title=g["title"] if g["title"] is not None else g["plain"], badges=g["badges"], ptag=g["ptag"] or 0, pill=g["pill"],
                 vn=vn, vh=vh, area=g["area"], extra=g["extra"], nocal=0 if g["cal"] else 1,
                 body=re.sub(r'^<div class="desc">([^<]+)</div>$', r"\1", g["body"]))
        if bool(g["pin"]) != bool(r["geo"]):
            raise ValueError("pin")
    except (ValueError, KeyError):
        r = dict.fromkeys(FIELDS, 0)
        r["raw"] = [attr_text, inner]
    return r


def pack(cards):
    """Columns; a column with few different values becomes a dictionary plus numbers."""
    cols = {}
    for k in FIELDS:
        vals = [c[k] for c in cards]
        keys = [json.dumps(v, ensure_ascii=False) for v in vals]
        seen = list(dict.fromkeys(keys))
        if not isinstance(vals[0] if vals else 0, int) or len(seen) == 1 or any(not isinstance(v, int) for v in vals):
            if len(seen) <= max(1, len(vals) * 0.6):
                order = [k2 for k2, _ in collections.Counter(keys).most_common()]
                at = {k2: i for i, k2 in enumerate(order)}
                cols[k] = [[json.loads(x) for x in order], [at[x] for x in keys]]
                continue
        cols[k] = [0, vals]
    return {"n": len(cards), "cols": cols}


def dumps(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def pack_days(text):
    """deferred_days_N.html -> {"h": the page around the cards, "c": the cards}."""
    cards = []

    def run(m):
        found = CARD.findall(m.group(0))
        cards.extend(pack_card(*c) for c in found)
        return f"\x01{len(found)};"
    text = re.sub(r'(?:<li class="event[^>]*>.*?</li>\s*)+', run, text, flags=re.S)
    return {"h": re.sub(r">\s+<", "><", text), "c": pack(cards)}, cards


def swap(page, old, new, count=1):
    n = page.count(old)
    if n != count:
        raise SystemExit(f"lean_pages: expected {count} of {old[:70]!r} in the page, found {n}")
    return page.replace(old, new)


VENUE_BOX = """<div class="filter-group venues">
        <h3>Venue <span id="venue-filter-count" class="filter-badge" style="display:none;"></span></h3>
        <button type="button" id="venue-all" hidden>all</button><button type="button" id="venue-none" hidden>none</button>
        <div class="vs" id="venue-search">
          <div class="vs-chips" id="vs-chips"></div>
          <input type="search" id="vs-input" placeholder="Find a venue" autocomplete="off" role="combobox" aria-expanded="false"
            aria-controls="vs-list" aria-autocomplete="list" aria-label="Find a venue">
          <ul class="vs-list" id="vs-list" role="listbox" hidden></ul>
          <p class="vs-note" id="vs-note">Showing every venue.</p>
        </div>
      </div>"""
VENUE_CSS = """
  /* Venue search box (prototype) */
  .vs { position:relative; }
  .vs input { width:100%; font:inherit; font-size:14px; padding:9px 11px; border-radius:var(--radius-md); border:1px solid var(--border-hover);
    background:var(--bg); color:var(--fg); }
  .vs input:focus { outline:2px solid var(--accent); outline-offset:1px; }
  .vs-list { list-style:none; margin:6px 0 0; padding:4px; border:1px solid var(--border-hover); border-radius:var(--radius-md); background:var(--bg); }
  .vs-list li { display:block; padding:8px; border-radius:var(--radius-sm); font-size:13px;
    cursor:pointer; line-height:1.3; }
  .vs-list li[aria-selected="true"], .vs-list li:hover { background:var(--card-hover); }
  .vs-list small { display:block; color:var(--muted); font-size:12px; margin-top:1px; }
  .vs-chips { display:flex; flex-wrap:wrap; gap:6px; }
  .vs-chips:not(:empty) { margin-bottom:8px; }
  .vs-chips button { font:inherit; font-size:12.5px; font-weight:600; border:1px solid var(--accent); color:var(--accent); background:none; border-radius:999px;
    padding:5px 10px; cursor:pointer; text-align:left; }
  .vs-note { margin:6px 0 0; font-size:12px; color:var(--muted); }
  @media (max-width:860px) { .filter-group.venues:focus-within { margin-bottom:55vh; } }   /* room to bring the list above the button and the keyboard */
  .ongoing-more { margin-top:8px; }
"""
VENUE_JS = r"""
    // ---- Venue search box ----
    // venueBoxes stands in for the old checkboxes: the same value/checked pairs, one per place, loaded when needed.
    (function venueSearch() {
      const input = document.getElementById('vs-input'), list = document.getElementById('vs-list');
      const chips = document.getElementById('vs-chips'), note = document.getElementById('vs-note');
      let hits = [], at = -1;
      const plain = t => uxWords(t).join(' ');
      const picked = () => venueBoxes.length && venueBoxes.some(b => !b.checked) ? venueBoxes.filter(b => b.checked) : [];
      venueLoad = () => venueLoading || (venueLoading = fetch(VENUES_SRC).then(r => r.json()).then(rows => {
        rows.forEach(([value, n, area, days, also]) => venueBoxes.push({ value, n, area, days, also, checked: true, key: ' ' + plain(value) }));
      }));
      function show() {
        const q = plain(input.value);
        const start = q ? venueBoxes.filter(b => b.key.includes(' ' + q)) : [];
        hits = start.sort((a, b) => (b.key.startsWith(' ' + q) - a.key.startsWith(' ' + q)) || b.n - a.n).slice(0, 8);
        at = hits.length ? 0 : -1;
        list.replaceChildren(...hits.map((b, i) => {
          const li = document.createElement('li');
          li.setAttribute('role', 'option'); li.id = 'vs-' + i; li.setAttribute('aria-selected', i === at);
          const next = b.days.find(d => d >= todayISO);
          li.innerHTML = `<span>${escapeHTML(b.value)}</span><small>${[b.area && escapeHTML(b.area), next ? (next === todayISO ? 'today' : 'next ' + DAYS_FULL[parseISO(next).getDay()].slice(0, 3) + ', ' + fmtShort(parseISO(next))) : '', b.n + (b.n === 1 ? ' event' : ' events')].filter(Boolean).join(' · ')}</small>`;
          li.addEventListener('mousedown', e => { e.preventDefault(); choose(b); });
          return li;
        }));
        if (q && !hits.length) list.innerHTML = '<li aria-disabled="true"><span>No venue by that name has events coming up.</span></li>';
        list.hidden = !q;
        input.setAttribute('aria-expanded', q ? 'true' : 'false');
        if (at >= 0) input.setAttribute('aria-activedescendant', 'vs-0'); else input.removeAttribute('aria-activedescendant');
      }
      function choose(b) {
        const was = picked();
        if (!was.length) venueBoxes.forEach(x => { x.checked = false; });
        b.checked = true; input.value = ''; show(); apply();
        // Nothing there in this view: go to the first day that has something.
        const next = b.days.find(d => d > todayISO || (d === todayISO && timeFilter !== 'today'));
        if (!was.length && next && !document.querySelector('main > .day:not(.out-of-week):not(.empty)') && eventDates.has(next)) {
          clearRange(); showAll = false; timeFilter = 'day'; anchor = parseISO(next); calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1); apply();
        }
      }
      input.addEventListener('focus', () => {
        venueLoad().then(show);
        if (window.matchMedia('(max-width: 860px)').matches) setTimeout(() => input.closest('.venues').scrollIntoView({ block: 'start' }), 250);   // above the keyboard
      });
      input.addEventListener('input', () => { venueLoad().then(show); });
      input.addEventListener('blur', () => { list.hidden = true; });
      input.addEventListener('keydown', e => {
        if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && hits.length) {
          e.preventDefault();
          at = (at + (e.key === 'ArrowDown' ? 1 : hits.length - 1)) % hits.length;
          Array.from(list.children).forEach((li, i) => li.setAttribute('aria-selected', i === at));
          input.setAttribute('aria-activedescendant', 'vs-' + at);
        } else if (e.key === 'Enter' && hits[at]) { e.preventDefault(); choose(hits[at]); }
        else if (e.key === 'Escape') { input.value = ''; show(); }
      });
      venueDraw = () => {
        const on = picked();
        note.textContent = on.length ? `Showing ${on.length === 1 ? 'this venue' : 'these venues'} only.` : 'Showing every venue.';
        chips.replaceChildren(...on.map(b => {
          const x = document.createElement('button');
          x.type = 'button'; x.textContent = b.value + ' ×'; x.setAttribute('aria-label', 'Remove ' + b.value);
          x.addEventListener('click', () => { b.checked = false; if (!picked().length || !venueBoxes.some(v => v.checked)) venueBoxes.forEach(v => { v.checked = true; }); apply(); });
          return x;
        }));
      };
      // A shared link or a saved choice names venues: load the list, then read them again.
      let saved = null;
      try { saved = localStorage.getItem(UX_PREFIX + 'nyc_saved_venues'); } catch (_) {}
      if (saved || /[#&]venues=/.test(location.hash)) venueLoad().then(() => { hashToState(); apply(false); });
    })();
"""


TOWN = re.compile(r"(?:\s*[,(]\s*(?:New York(?: City)?|NYC|NY|Manhattan|Brooklyn|Queens|Bronx|Staten Island)\b[\s,)]*)+$", re.I)


def venues_of(cards):
    """[name, events, area, first days, other spellings] for each place with something coming up. "House of Yes" and
    "House of Yes (New York)" are one place."""
    seen = {}
    for c in cards:
        if c["raw"] or not c["vn"]:
            continue
        full = html.unescape(c["vn"]).strip()
        name = TOWN.sub("", full).strip() or full
        key = re.sub(r"\W+", " ", re.sub(r"[’'‘]|^the ", "", name.lower())).strip() or name
        p = seen.setdefault(key, [collections.Counter(), collections.Counter(), set(), set()])
        p[0][name] += 1
        p[1][html.unescape(re.sub(r"^.*· </i>|</span>$", "", c["area"]))] += 1
        p[2].add(full)
        if c["t"]:
            p[3].add(datetime.fromtimestamp(c["t"] * 60, ZoneInfo("America/New_York")).date().isoformat())
    rows = []
    for names, areas, full, days in seen.values():
        name = names.most_common(1)[0][0]
        rows.append([name, sum(names.values()), areas.most_common(1)[0][0], sorted(days)[:6], sorted(full - {name})])
    return sorted(rows, key=lambda r: r[0].lower())


def lead_mix(ul_cards, now):
    """Which cards of one category stay as HTML: the first ten still to come. Returns [True/False, ...]."""
    keep, n = [], 0
    for attr_text, _ in ul_cards:
        t = int((re.search(r'data-epoch="(\d+)"', attr_text) or [0, 0])[1])
        ok = n < LEAD and 'data-soldout="' not in attr_text and (not t or t > now)
        n += ok
        keep.append(ok)
    return keep


def lean(src, dst, now=None):
    now = now or time.time()
    os.makedirs(dst, exist_ok=True)
    with open(os.path.join(src, "index.html"), encoding="utf-8") as f:
        page = f.read()
    everything = []

    # The later days: compact data files, listed in the page's manifest by their new names.
    m = re.search(r"data-chunks='([^']*)'", page)
    chunks = json.loads(html.unescape(m.group(1)))
    for c in chunks:
        name = c["src"].split("?")[0]
        with open(os.path.join(src, name), encoding="utf-8") as f:
            data, cards = pack_days(f.read())
        everything += cards
        body = dumps(data)
        out = name.replace(".html", ".json")
        with open(os.path.join(dst, out), "w", encoding="utf-8") as f:
            f.write(body)
        c["src"] = f"{out}?v={hashlib.sha1(body.encode()).hexdigest()[:10]}"
    page = page.replace(m.group(0), "data-chunks='" + html.escape(json.dumps(chunks), quote=True) + "'")

    # Today: the first ten to come in each category stay as HTML, the rest is one block of data.
    rest = []

    def split_list(m):
        found = CARD.findall(m.group(2))
        if not found:
            return m.group(0)
        keep = lead_mix(found, now)
        runs, out = [], []
        for (attr_text, inner), k in zip(found, keep):
            packed = pack_card(attr_text, inner)
            everything.append(packed)
            if k:
                out.append(f"<li {attr_text}>{inner}</li>")
            else:
                rest.append(packed)
            kind = "k" if k else "r"
            if runs and runs[-1][0] == kind:
                runs[-1][1] += 1
            else:
                runs.append([kind, 1])
        if all(keep):
            return m.group(0)
        mix = " ".join(f"{k}{n}" for k, n in runs)
        return f'<ul data-mix="{mix}">{"".join(out)}</ul>'
    page = re.sub(r"<(ul)>(<li class=\"event.*?)</ul>", split_list, page, flags=re.S)
    data = dumps({"c": pack(rest)}).replace("</", "<\\/")
    page = swap(page, "<template id=\"deferred-days\"", f'<script type="application/json" id="lean-today">{data}</script>\n<template id="deferred-days"')

    # Venue search box
    a = page.index('<div class="filter-group venues">')
    page = page[:a] + VENUE_BOX + page[page.index("</aside>", a):]
    venues = dumps(venues_of(everything))
    vname = f"venues.{hashlib.sha1(venues.encode()).hexdigest()[:10]}.json"
    with open(os.path.join(dst, vname), "w", encoding="utf-8") as f:
        f.write(venues)

    # The page's script
    page = swap(page, "const venueBoxes = document.querySelectorAll('.venue-chk');",
                f"const venueBoxes = [], VENUES_SRC = '{vname}'; let venueLoading = null, venueLoad = null, venueDraw = () => {{}};")
    page = swap(page, "hasAltTime: !!li.querySelector('.when-alt, .also-on'),", "place: LEAN.place(li),")
    page = swap(page, "const venueOk = venues.has(m.venue) || (!!m.presenter && venues.has(m.presenter));",
                "const venueOk = !venueSome || venues.has(m.place) || venues.has(m.venue) || (!!m.presenter && venues.has(m.presenter));")
    page = swap(page, "const venueOk = venues.has(li.dataset.venue) || (li.dataset.presenter && venues.has(li.dataset.presenter));",
                "const venueOk = !venueSome || venues.has(LEAN.place(li)) || venues.has(li.dataset.venue) || (li.dataset.presenter && venues.has(li.dataset.presenter));")
    page = swap(page, "const venues = new Set(Array.from(venueBoxes).filter(boxOn).map(b => b.value));",
                "const venueSome = !starredOnly && venueBoxes.some(b => !b.checked), venues = new Set(venueSome ? venueBoxes.filter(b => b.checked).flatMap(b => [b.value, ...(b.also || [])]) : []);")
    page = swap(page, "holder.innerHTML = restChunk.text;", "holder.innerHTML = restChunk.text; LEAN.arm(holder.content);")
    page = swap(page, "holder.innerHTML = text || '';", "holder.innerHTML = text || ''; LEAN.arm(holder.content);")
    page = swap(page, "holder.innerHTML = text.slice(from, end < 0 ? undefined : end + 10);",
                "holder.innerHTML = text.slice(from, end < 0 ? undefined : end + 10); LEAN.arm(holder.content);")
    page = swap(page, ".then(text => { c.text = text; return text; });", ".then(text => { c.text = LEAN.expand(text); return c.text; });")
    # Draw a card when it is one of the ten its category shows (or its category is opened)
    page = swap(page, "if (li.classList.contains('over') !== over) li.classList.toggle('over', over);",
                "if (li.classList.contains('over') !== over) li.classList.toggle('over', over);\n        if (!over) LEAN.fill(li);")
    # Saved events are marked when their card is drawn
    page = swap(page, "root.querySelectorAll('.event').forEach(li => {\n        const btn = li.querySelector('.star-btn');",
                "root.querySelectorAll('.event:not([data-l])').forEach(li => {\n        const btn = li.querySelector('.star-btn');")
    page = swap(page, "    loadStarredState();\n    hashToState();\n    apply(false);\n",
                VENUE_JS + "    LEAN.stars(() => starredEvents.size, li => starredEvents.has(eventKey(li)), li => setStar(li.querySelector('.star-btn'), true));\n"
                "    loadStarredState();\n    hashToState();\n    apply(false);\n")
    page = swap(page, "      uxSync(totalVisible);\n", "      uxSync(totalVisible);\n      venueDraw();\n")
    # On view now: the ten closing soonest, the rest behind a button (it was the longest list on the page)
    page = swap(page, "            li.classList.toggle('hidden', !isVisible);\n          });\n",
                "            li.classList.toggle('hidden', !isVisible);\n          });\n          leanOngoing(ongoingEl);\n")
    page = swap(page, "    function renderCal() {", """    function leanOngoing(box) {
      const shown = Array.from(box.querySelectorAll('.event')).filter(li => !li.classList.contains('hidden'));
      shown.forEach((li, i) => { const over = !box._open && i >= 10; li.classList.toggle('over', over); if (!over) LEAN.fill(li); });
      let btn = box.querySelector('.ongoing-more');
      if (!btn) {
        btn = document.createElement('button');
        btn.type = 'button'; btn.className = 'bucket-more ongoing-more';
        btn.addEventListener('click', () => { box._open = true; leanOngoing(box); });
        box.appendChild(btn);
      }
      btn.hidden = box._open || shown.length <= 10;
      btn.textContent = `Show ${shown.length - 10} more on view now`;
    }

    function renderCal() {""")
    i = page.rindex("</style>\n</head>")
    page = page[:i] + VENUE_CSS + page[i:]

    # The runtime goes in right before the page's own script.
    with open(os.path.join(ROOT, "static", "lean.js"), encoding="utf-8") as f:
        runtime = f.read()
    i = page.rindex("  <script>\n    const catBoxes")
    page = page[:i] + "  <script>\n" + runtime + "</script>\n" + page[i:]
    with open(os.path.join(dst, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    if os.path.exists(os.path.join(src, "search_index.txt")):
        shutil.copy(os.path.join(src, "search_index.txt"), dst)
    return everything, rest


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    cards, later = lean(sys.argv[1], sys.argv[2])
    print(f"{len(cards)} cards packed, {sum(1 for c in cards if c['raw'])} kept as they were; {len(later)} of today's cards moved out of the page's HTML")
