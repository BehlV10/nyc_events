import json, time, sys
P, D = dict(w=390, h=844), dict(w=1440, h=900); S = {"a": [], "b": [], "c": []}
def add(g, name, size, page="redesign/", **k): S[g].append(dict(name=name, page=page, q=70, **size, **k))
HELP = "window.nap = ms => new Promise(r => setTimeout(r, ms));"
GEO = "navigator.geolocation.getCurrentPosition = ok => ok({ coords: { latitude: 40.7359, longitude: -73.9911 } }); "
ROWS = "Array.from(document.querySelectorAll('.day:not(.empty):not(.out-of-week) .near-events-list .event')).slice(0, 4).map(e => e.querySelector('.dist-badge')?.textContent + ' | ' + e.querySelector('.what').textContent.trim().slice(0, 40))"
SEARCH = "(async () => { const q = document.getElementById('search-input'); q.focus(); q.value = 'jazz'; q.dispatchEvent(new Event('input')); await nap(4000); return [document.querySelector('#search-results h2')?.textContent, ...Array.from(document.querySelectorAll('.search-day h3')).map(e => e.textContent)].slice(0, 9); })()"
PIN = "(async () => { document.querySelector('[data-menu=area]').click(); await nap(300); document.getElementById('btn-drop-pin').click(); await nap(8000); const r = e => { const b = document.getElementById(e).getBoundingClientRect(); return [b.left, b.top, b.width, b.height].map(Math.round); }; return { map: r('leaflet-map'), hint: r('pin-hint'), bar: r('cl-bar'), y: Math.round(scrollY) }; })()"
TAP = "(async () => { if (glMap) glMap.fire('click', { lngLat: { lat: 40.7145, lng: -73.957 }, point: { x: 100, y: 100 }, originalEvent: {} }); else leafletMap.fire('click', { latlng: { lat: 40.7145, lng: -73.957 } }); await nap(2500); return [pinCoords, " + ROWS + "]; })()"
PANEL = "(async () => { const a = Array.from(document.querySelectorAll('main .event .what > a')).find(e => e.offsetHeight > 8); a.click(); await nap(2500); return [document.querySelector('.ev-panel').innerText.slice(0, 300), Array.from(document.querySelectorAll('.ev-panel a')).map(x => x.href).filter(h => h.includes('127.0.0.1'))]; })()"
SWITCH = "(async () => { document.querySelector('.loc-chip[data-city=brooklyn]').click(); await nap(500); const a = document.querySelector('.rd-bar a[data-v=b]'); a.addEventListener('click', e => e.preventDefault()); a.click(); return [location.href, a.href]; })()"
STATE = "[document.documentElement.dataset.layout, document.querySelector('.rd-bar [aria-current]')?.textContent, uxByTime, document.querySelector('[data-menu=area]').textContent.trim(), document.querySelectorAll('.hour').length, document.documentElement.scrollWidth - innerWidth]"
for nm, z in (("d", D), ("p", P)):
    add("a", f"a-{nm}", z, do=STATE)
    add("a", f"a-{nm}-search", z, do=SEARCH)
    add("a", f"a-{nm}-near", z, do="(async () => { " + GEO + "document.getElementById('cl-nearest').click(); await nap(1200); return [document.querySelector('[data-menu=view]').textContent.trim(), " + ROWS + "]; })()")
    add("a", f"a-{nm}-sort", z, do=f"document.querySelector('[data-menu={'view' if nm == 'd' else 'all'}]').click(); document.getElementById('cl-nearest').scrollIntoView({{block:'center'}})")
    add("b", f"a-{nm}-pin", z, do=PIN)
    add("b", f"a-{nm}-pinned", z, do=PIN, after=TAP)
    add("c", f"b-{nm}", z, q2="&v=b", do=STATE)
    add("c", f"b-{nm}-brooklyn", z, q2="&v=b", hash="#cities=brooklyn", do=STATE)
    add("c", f"a-{nm}-panel", z, do=PANEL)
    add("c", f"a-{nm}-switch", z, do=SWITCH, shot=False)
    add("c", f"a-{nm}-scrolled", z, do="(async () => { scrollTo(0, 1200); await nap(700); return document.getElementById('cl-bar').getBoundingClientRect().top; })()")
add("c", "a-d-week", D, do="(async () => { document.querySelector('[data-when=weekend]').click(); await nap(3500); return Array.from(document.querySelectorAll('.day:not(.empty):not(.out-of-week) > h2')).map(e => e.textContent.trim()); })()", shot=False)
add("c", "a-p-light", P, theme="light"); add("c", "a-360", dict(w=360, h=740)); add("c", "a-900", dict(w=900, h=700))
for g, s in S.items(): json.dump(dict(now=int(time.time() * 1000), helpers=HELP, shots=s), open(f"/tmp/s-{g}.json", "w"))
