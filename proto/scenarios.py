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
    for pg in ("before", "ledger", "hours"):
        add(f"{pg}-m-phone", pg, P, do="measure()", shot=False)
        add(f"{pg}-m-small", pg, dict(w=390, h=664), do="measure()", shot=False)
        add(f"{pg}-m-desktop", pg, D, do="measure()", shot=False)
json.dump(dict(now=NOW, helpers=HELPERS, shots=S), open("scenarios.json", "w"))
