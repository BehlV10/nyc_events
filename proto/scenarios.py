"""Prototype only: what proto/shots.mjs should open, press, measure and photograph."""
import json, sys
NOW = 1797978600000   # Tue Dec 22 2026, 5:30 PM in New York, so "before" and "after" show the same evening
HELPERS = """
window.vis = () => { const bar = Math.max(0, ...Array.from(document.querySelectorAll('.cl-bar, .home-nav, .day h2')).filter(e => getComputedStyle(e).position === 'sticky').map(e => e.getBoundingClientRect()).filter(r => r.height && r.top < 130 && r.bottom > 0).map(r => r.bottom));
  return Array.from(document.querySelectorAll('main .event')).filter(e => { const r = e.getBoundingClientRect(); return r.height > 10 && r.top >= bar - 2 && r.bottom <= innerHeight + 1; }).length; };
window.nap = ms => new Promise(r => setTimeout(r, ms));
window.measure = async () => { scrollTo(0, 0); await nap(200); const first = vis(), out = []; const li = Array.from(document.querySelectorAll('main .event')).find(e => e.getBoundingClientRect().height > 10);
  const y0 = li.getBoundingClientRect().top + scrollY - 60;
  for (let i = 0; i < 10; i++) { scrollTo(0, y0 + i * innerHeight); await nap(250); out.push(vis()); }
  const hs = Array.from(document.querySelectorAll('main .event')).map(e => e.getBoundingClientRect().height).filter(h => h > 10).sort((a, b) => a - b);
  return { onLoad: first, screens: out, avg: out.reduce((a, b) => a + b, 0) / out.length, rowMedian: hs[hs.length >> 1], sideways: document.documentElement.scrollWidth - innerWidth }; };
window.toList = async (extra = 0) => { const li = Array.from(document.querySelectorAll('main .event')).find(e => e.getBoundingClientRect().height > 10); scrollTo(0, li.getBoundingClientRect().top + scrollY - innerHeight * .2 + extra); await nap(400); };
"""
P, D = dict(w=390, h=844), dict(w=1440, h=900)
S = []
def add(name, page, size, **k): S.append(dict(name=name, page=page, **size, **k))
which = sys.argv[1] if len(sys.argv) > 1 else "look"
if which == "look":
    for pg in ("ledger", "hours"):
        add(f"{pg}-phone", pg, P)
        add(f"{pg}-phone-list", pg, P, do="toList(700)")
        add(f"{pg}-desktop", pg, D)
        add(f"{pg}-desktop-light", pg, D, theme="light", do="toList(500)")
    add("ledger-phone-light", "ledger", P, theme="light", do="toList(300)")
    add("ledger-phone-filters", "ledger", P, do="document.querySelector('[data-menu=all]').click()")
    add("ledger-phone-date", "ledger", P, do="document.querySelector('[data-menu=date]').click()")
    add("ledger-desktop-date", "ledger", D, do="document.querySelector('[data-menu=date]').click()")
    add("ledger-desktop-area", "ledger", D, do="document.querySelector('[data-menu=area]').click()")
    add("ledger-desktop-active", "ledger", D, do="document.querySelector('[data-menu=more]').click(); document.querySelector('.genre-chk[value=jazz_blues]').click(); document.getElementById('picks-only-chk').click(); document.getElementById('picks-only-chk').click(); document.getElementById('skip-soldout-chk').click()")
    add("before-phone", "before", P)
    add("before-phone-list", "before", P, do="toList(700)")
    add("before-m-simple", "before", P, do="(async () => { document.getElementById('btn-simple-view').click(); return measure(); })()", shot=False)
    add("before-simple", "before", P, do="document.getElementById('btn-simple-view').click(); toList(700)")
    add("ledger-ongoing", "ledger", D, do="(async () => { document.querySelector('.ongoing').scrollIntoView(); await nap(500); scrollBy(0, -140); })()")
    add("before-desktop", "before", D)
    add("before-desktop-list", "before", D, do="toList(500)")
    add("before-desktop-light", "before", D, theme="light", do="toList(500)")
    add("before-phone-light", "before", P, theme="light", do="toList(300)")
    for pg in ("before", "ledger", "hours"):
        add(f"{pg}-m-phone", pg, P, do="measure()", shot=False)
        add(f"{pg}-m-small", pg, dict(w=390, h=664), do="measure()", shot=False)
        add(f"{pg}-m-desktop", pg, D, do="measure()", shot=False)
if which == "act":
    # Every control does what it did: count events after each, then photograph the panel, search, map and active filters.
    N = "Array.from(document.querySelectorAll('.day:not(.empty):not(.out-of-week) > h2 .count')).reduce((n, e) => n + (parseInt(e.textContent) || 0), 0)"
    steps = "[['Free', '#quick-free'], ['Free off', '#quick-free'], ['Under $20', '#quick-under20'], ['Under $20 off', '#quick-under20'], ['Brooklyn', '.loc-chip[data-city=brooklyn]'], ['A neighborhood', '#subarea-chips-bar .sub-chip:nth-child(3)'], ['All areas', '.loc-chip[data-city=all]'], ['One type off', '.cat-chk[value=Stage]'], ['Types all', '#cat-all'], ['Music style off', '.genre-chk[value=jazz_blues]'], ['Styles all', '#genre-all'], ['Arts kind off', '.artsub-chk[value=film]'], ['Arts kind on', '.artsub-chk[value=film]'], ['Highlights', '#picks-only-chk'], ['Highlights off', '#picks-only-chk'], ['LGBTQ+', '#lgbtq-only-chk'], ['LGBTQ+ off', '#lgbtq-only-chk'], ['Sold out shown', '#skip-soldout-chk'], ['Sold out hidden', '#skip-soldout-chk'], ['One-time off', '.recur-chk[value=once]'], ['One-time on', '.recur-chk[value=once]'], ['Venues none', '#venue-none'], ['Venues all', '#venue-all'], ['Evening', '[data-window=\"17:00-21:00\"]'], ['Any hour', '#btn-clear-time-window'], ['Several areas: none', '#city-none'], ['Several areas: all', '#city-all'], ['Tomorrow', '[data-when=tomorrow]'], ['Weekend', '[data-when=weekend]'], ['7 days', '[data-when=week]'], ['A day', '#mini-cal-grid .d.has-events:not(.anchor)'], ['Today', '[data-when=today]'], ['By start time', '#btn-by-time'], ['By category', '#btn-view-list'], ['Earlier today', '#btn-toggle-past'], ['Earlier hidden', '#btn-toggle-past'], ['Save one', 'main .event:not(.hidden):not(.over) .star-btn'], ['My Schedule', '#schedule-view'], ['Back', '#schedule-view'], ['Reset', '#btn-reset-filters']]"
    walk = "(async () => { const out = {}; for (const [n, q] of " + steps + ") { const el = document.querySelector(q); if (!el) { out[n] = 'MISSING'; continue; } el.click(); await nap(n.length > 3 && /day|7/i.test(n) ? 900 : 180); out[n] = " + N + "; } return out; })()"
    for pg in ("before", "ledger", "hours"):
        for nm, size in (("d", D), ("p", P)):
            add(f"{pg}-act-{nm}", pg, size, do=walk, shot=False)
    for pg in ("before", "ledger"):
        add(f"{pg}-ids", pg, D, shot=False, do="Array.from(document.querySelectorAll('button[id], input[id], select[id]')).map(e => e.id).sort()")
    PANEL = "(async () => { await toList(0); const li = Array.from(document.querySelectorAll('main .event.highlighted, main .event')).filter(e => e.offsetHeight > 10 && e.dataset.highlight)[0] || Array.from(document.querySelectorAll('main .event')).find(e => e.offsetHeight > 10); li.querySelector('.what > a').click(); await nap(1500); return document.querySelector('.ev-panel').innerText.slice(0, 700); })()"
    for pg in ("before", "ledger"):
        add(f"{pg}-panel", pg, P, do=PANEL)
    add("ledger-panel-d", "ledger", D, do=PANEL)
    add("ledger-search", "ledger", D, do="const q = document.getElementById('search-input'); q.focus(); q.value = 'jazz'; q.dispatchEvent(new Event('input'))", wait=2500)
    add("ledger-search-p", "ledger", P, do="const q = document.getElementById('search-input'); q.focus(); q.value = 'jazz'; q.dispatchEvent(new Event('input'))", wait=2500)
    add("ledger-find-p", "ledger", P, do="(async () => { await toList(900); document.getElementById('cl-mag').click(); })()")
    add("ledger-map", "ledger", D, do="document.getElementById('btn-view-map').click()", wait=6000)
    add("ledger-map-p", "ledger", P, do="document.getElementById('btn-view-map').click()", wait=6000)
    ACTIVE = "(async () => { for (const q of ['.loc-chip[data-city=brooklyn]', '#quick-free', '#lgbtq-only-chk', '[data-window=\"17:00-21:00\"]']) { document.querySelector(q).click(); await nap(150); } })()"
    add("ledger-active", "ledger", D, do=ACTIVE)
    add("ledger-active-p", "ledger", P, do=ACTIVE)
    add("ledger-desc", "ledger", D, do="document.getElementById('cl-desc').click(); toList(0)")
    add("ledger-more", "ledger", D, do="document.querySelector('[data-menu=more]').click()")
    add("ledger-tablet", "ledger", dict(w=820, h=1100), do="toList(200)")
    add("ledger-laptop", "ledger", dict(w=1024, h=720), do="toList(200)")
    add("ledger-360", "ledger", dict(w=360, h=740), do="toList(200)")
    add("hours-stuck", "hours", D, do="toList(900)")
    for t in ("christmas", "indie", "anime"):
        add(f"ledger-{t}", "ledger", D, theme=t, do="toList(100)")
if which == "final":
    for pg in ("before", "ledger", "hours"):
        for t, tag in (("classic", ""), ("light", "-light")):
            add(f"{pg}-phone{tag}", pg, P, theme=t, q=92)
            add(f"{pg}-desktop{tag}", pg, D, theme=t, q=92)
        add(f"{pg}-phone-list", pg, P, do="toList(1150)", q=92)
    add("ledger-phone-filters", "ledger", P, do="document.querySelector('[data-menu=all]').click()", q=92)
    add("ledger-desktop-date", "ledger", D, do="document.querySelector('[data-menu=date]').click()", q=92)
    add("ledger-desktop-filters-on", "ledger", D, do="(async () => { for (const q of ['.loc-chip[data-city=brooklyn]', '#quick-under20', '.cat-chk[value=Stage]', '[data-window=\\"17:00-21:00\\"]']) { document.querySelector(q).click(); await nap(150); } })()", q=92)
    add("ledger-phone-panel", "ledger", P, do="(async () => { await toList(0); Array.from(document.querySelectorAll('main .event')).filter(e => e.offsetHeight > 10)[0].querySelector('.what > a').click(); await nap(1500); })()", q=92)
    add("demo-phone", "demo", P, do="nap(2500)", raw=1)
if which == "demo":
    CLICK = lambda *q: "(async () => { await nap(1500); for (const q of " + json.dumps(q) + ") { document.querySelector(q).click(); await nap(1800); } })()"
    add("demo-wide", "demo", dict(w=1300, h=1000), do=CLICK(), raw=1)
    add("demo-phone-b-light", "demo", dict(w=1000, h=1000), do=CLICK('[data-v=hours]', '[data-v=phone]', '[data-v=light]'), raw=1)
    add("demo-today-pc", "demo", dict(w=1300, h=1000), do=CLICK('[data-v=today]', '[data-v=pc]'), raw=1)
    add("demo-on-phone", "demo", P, do=CLICK(), raw=1)
    add("demo-tables", "demo", dict(w=1300, h=1500), do="(async () => { await nap(800); document.getElementById('counts').scrollIntoView(); scrollBy(0, -120); })()", raw=1)
    add("demo-tables-phone", "demo", dict(w=390, h=1800), do="(async () => { await nap(800); document.getElementById('moves').scrollIntoView(); scrollBy(0, -200); })()", raw=1)
    add("demo-sandbox", "box", dict(w=1300, h=1000), do=CLICK(), raw=1, wait=2500)
json.dump(dict(now=NOW, helpers=HELPERS, shots=S), open(f"scenarios-{which}.json", "w"))
