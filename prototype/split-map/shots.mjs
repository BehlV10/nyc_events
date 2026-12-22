// Drives the before and after pages in headless Chrome, takes the pictures and checks each step.
//   node shots.mjs <chrome> <base url with before.html and after.html> <out folder>
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";
const [,, chromePath, base, out] = process.argv, port = +(process.env.PORT || 9377);
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`, `--user-data-dir=/tmp/split-shots-${port}`,
  "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0; const pending = new Map(), errors = [];
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result;
  if (r.exceptionDetails) return { error: r.exceptionDetails.exception?.description || r.exceptionDetails.text };
  return r.result.value;
};
const shot = async name => { const r = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(`${out}/${name}.png`, Buffer.from(r.result.data, "base64")); };
const until = async (expr, ms = 20000) => { for (let t = 0; t < ms; t += 200) { if (await run(expr) === true) return true; await sleep(200); } return false; };
const mouse = async (type, x, y) => send("Input.dispatchMouseEvent", { type, x, y, button: type === "mouseMoved" ? "none" : "left", clickCount: 1 });
const tap = async (x, y) => { await mouse("mouseMoved", x, y); await mouse("mousePressed", x, y); await mouse("mouseReleased", x, y); };
const size = (width, height, mobile) => send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
const report = {};
const note = (k, v) => { report[k] = v; console.log(k, JSON.stringify(v)); };

await send("Page.enable"); await send("Runtime.enable");
// It is 5:30 PM on Saturday Dec 26, 2026, and the clock runs from there.
await send("Page.addScriptToEvaluateOnNewDocument", { source: `{ const R = Date, off = R.parse('2026-12-26T17:30:00-05:00') - R.now();
  Date = class extends R { constructor(...a) { a.length ? super(...a) : super(R.now() + off); } static now() { return R.now() + off; } }; }` });
const open = async (page, hash = "") => { await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: `${base}/${page}.html${hash}` }); await until("document.readyState === 'complete'"); await sleep(700); };
const mapUp = () => until("!!((glMap && glMap.isStyleLoaded() && glMap.getSource('venues') && glMap.loaded() && glMap.areTilesLoaded()) || (leafletMap && document.querySelectorAll('.custom-venue-icon').length))", 25000);
const settle = async () => { await sleep(400); await until("!glMap || (glMap.loaded() && glMap.areTilesLoaded() && !glMap.isMoving())"); await sleep(500); };
const state = `({ engine: mapEngine, bar: document.getElementById('sm-bar')?.innerText.replace(/\\s+/g, ' '), y: Math.round(scrollY),
  cards: Array.from(document.querySelectorAll('main .day:not(.out-of-week) .cities .event:not(.hidden)')).filter(x => !x.closest('.empty')).length,
  pins: mapVenues.length, dayCount: document.querySelector('.day:not(.out-of-week) h2 .count')?.textContent, zoom: glMap ? +glMap.getZoom().toFixed(2) : null, mapWidth: document.getElementById('leaflet-map').offsetWidth, mapHeight: document.getElementById('leaflet-map').offsetHeight, overflowX: document.documentElement.scrollWidth - innerWidth })`;
const dist = `(() => { const b = smBounds(); return Array.from(document.querySelectorAll('.day:not(.out-of-week) .cities .event:not(.hidden)')).filter(l => !l.closest('.empty') && l.dataset.lat && !(+l.dataset.lng >= b.w && +l.dataset.lng <= b.e && +l.dataset.lat >= b.s && +l.dataset.lat <= b.n)).length; })()`;

if (process.env.DEMO) {   // the private demo page, served with the same limits claude.ai puts on a page
  for (const [name, w, h, phone] of [["demo-desktop", 1440, 900, false], ["demo-phone", 390, 844, true]]) {
    await size(w, h, phone); await open("demo"); note(name + "Up", await until("!!(glMap && glMap.getSource('venues') && glMap.loaded())", 15000)); await sleep(1200); await shot(name); note(name, await run(state));
    await run("mapSetView(40.7235, -73.9880, 14.4)"); await sleep(1500); await run("(() => { const c = Array.from(document.querySelectorAll('.day:not(.out-of-week) .cities .event[data-lat]:not(.hidden):not(.over)'))[1]; c.querySelector('.what').dispatchEvent(new MouseEvent('mouseover', { bubbles: true })); })()"); await sleep(700); await shot(name + "-moved"); note(name + "Moved", await run(state));
  }
  note("errors", errors); writeFileSync(`${out}/demo-report.json`, JSON.stringify(report, null, 1)); chrome.kill(); process.exit(0);
}
// ---- computer ----
await size(1440, 900, false);
await open("before");
await shot("before-desktop-list");
await run("document.getElementById('btn-view-map').click()"); note("beforeMap", await mapUp()); await settle();
await run("document.querySelector('.home-search').scrollIntoView(); scrollBy(0,-62)"); await sleep(400);
await shot("before-desktop-map"); note("before", await run(state));
await run("mapSetView(40.7145, -73.9560, 14.6)"); await sleep(1200); await settle(); await shot("before-desktop-map-moved"); note("beforeMoved", await run(state));

await open("after");
await run("document.getElementById('btn-view-map').click()"); note("afterMap", await mapUp()); await settle(); await sleep(600);
await shot("after-desktop-open"); note("open", await run(state)); note("outsideFrame", await run(dist));
await run("mapSetView(40.7145, -73.9560, 14.6)"); await sleep(1300); await settle();
const card = await run(`(() => { const c = Array.from(document.querySelectorAll('.day:not(.out-of-week) .cities .event[data-lat]:not(.hidden):not(.over)')).filter(x => x.offsetParent)[2]; const r = c.getBoundingClientRect(); return { x: r.x + r.width * .7, y: r.y + r.height - 8, t: c.querySelector('.what > a').textContent }; })()`);
await mouse("mouseMoved", card.x, card.y); await sleep(900);
await shot("after-desktop-williamsburg"); note("williamsburg", await run(state)); note("hover", { card, lit: await run("glMap ? glMap.queryRenderedFeatures({ layers: ['sm-hot-dot'] }).length : document.querySelectorAll('.venue-marker.pin-hot').length") }); note("outsideFrame2", await run(dist));
// click a pin: popup, and its cards are lit in the list
const pin = await run(`(() => { if (!glMap) return null; const m = document.getElementById('leaflet-map').getBoundingClientRect(); const v = mapVenues.filter(v => v.events.length > 1).map(v => ({ v, p: glMap.project([v.lng, v.lat]) })).filter(o => o.p.x > 60 && o.p.x < m.width - 60 && o.p.y > 260 && o.p.y < m.height - 60)[0]; return v && { x: m.x + v.p.x, y: m.y + v.p.y, name: v.v.name, n: v.v.events.length }; })()`);
if (pin) { await tap(pin.x, pin.y); await sleep(1500); await shot("after-desktop-pin"); note("pin", { pin, popup: await run("document.querySelector('.maplibregl-popup-content')?.innerText.slice(0,120)"), lit: await run("Array.from(document.querySelectorAll('.event.pin-hot')).filter(x => { const r = x.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; }).length") }); }
// follow off: the list waits for the button
await run("document.getElementById('sm-follow').click(); mapSetView(40.6760, -73.9800, 14)"); await sleep(1300); await settle();
note("followOff", { ...(await run(state)), button: await run("!document.getElementById('sm-search').hidden") }); await shot("after-desktop-follow-off");
await run("document.getElementById('sm-search').click()"); await sleep(400); note("followOffPressed", await run(state)); await run("document.getElementById('sm-follow').click()");
await run("document.getElementById('area-toggle').click(); document.querySelector('.loc-chip[data-city=queens]').click()"); await sleep(1600); await settle(); note("queens", await run(state)); await shot("after-desktop-queens");
await run("document.getElementById('area-toggle').click(); document.getElementById('sm-all').click()"); await sleep(1600); await settle(); note("whole", await run(state));
await run("document.getElementById('mobile-filter-toggle').click()"); await sleep(600); await shot("after-desktop-filters"); note("filters", await run(state)); await run("document.getElementById('mobile-filter-toggle').click()");
note("applyMs", await run(`(() => { const t = []; for (let i = 0; i < 12; i++) { smBox = { ...smBox, w: smBox.w + (i % 2 ? .03 : -.03) }; const a = performance.now(); smApply(); document.body.offsetHeight; t.push(performance.now() - a); } t.sort((a, b) => a - b); return { median: Math.round(t[6]), worst: Math.round(t[11]) }; })()`));
// The same evening copied onto seven days, as a stand-in for "Next 7 days"
note("weekMs", await run(`(() => { const day = document.querySelector('.day[data-date="2026-12-26"]'), old = daySections, dates = ['26','27','28','29','30','31'].map(d => '2026-12-' + d).concat('2027-01-01');
  const copies = dates.map(d => { const c = day.cloneNode(true); c.dataset.date = d; day.parentNode.append(c); return c; }); old.forEach(d => d.remove());
  daySections = copies; timeFilter = 'week'; apply(false); const t = []; for (let i = 0; i < 8; i++) { smBox = { ...smBox, w: smBox.w + (i % 2 ? .03 : -.03) }; const a = performance.now(); smApply(); document.body.offsetHeight; t.push(performance.now() - a); } t.sort((a, b) => a - b);
  return { cards: document.querySelectorAll('.day .cities .event').length, shown: smStat.here, median: Math.round(t[4]), worst: Math.round(t[7]) }; })()`));
await open("after", "#v=map&at=40.7273,-73.9481,12.5"); await mapUp(); await settle();
const link = await run("location.hash"); note("link", link);
await run("document.getElementById('btn-view-map').click()"); await sleep(400); note("closed", await run(state));
await open("after", "#v=map&at=40.7265,-73.9850,15.2&order=time"); note("linkMap", await mapUp()); await sleep(800); await settle(); note("fromLink", await run(state)); await shot("after-desktop-eastvillage-by-time");

await run("scrollBy(0, 700)"); await sleep(500); await shot("after-desktop-scrolled"); note("scrolled", await run(state));
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
await size(1280, 800, false); await open("after", "#v=map&at=40.7265,-73.9850,14.2"); await mapUp(); await sleep(800); await settle(); await run("document.querySelector('.home-search').scrollIntoView(); scrollBy(0,-52)"); await sleep(500); await shot("after-desktop-dark-1280"); note("dark1280", await run(state));
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
// ---- phone ----
await size(390, 844, true); await send("Emulation.setTouchEmulationEnabled", { enabled: true });
await open("before"); await run("document.getElementById('btn-view-map').click()"); note("phoneBeforeMap", await mapUp()); await settle(); await run("document.getElementById('map-view-wrapper').scrollIntoView()"); await sleep(500); await shot("before-phone-map"); note("phoneBefore", await run(state));
await open("after"); await shot("phone-list"); await run("document.getElementById('btn-view-map').click()"); note("phoneMap", await mapUp()); await sleep(900); await settle(); await shot("after-phone-open"); note("phoneOpen", await run(state));
await run("scrollBy(0, 420)"); await sleep(600); await shot("after-phone-sheet-up"); note("phoneSheet", await run("({ y: scrollY, tomap: !document.getElementById('sm-tomap').hidden })"));
await run("scrollBy(0, 900)"); await sleep(600); await shot("after-phone-sheet-over");
note("phoneToMap", await run("(async () => { document.getElementById('sm-tomap').click(); await new Promise(r => setTimeout(r, 1200)); return { y: scrollY, top: Math.round(document.getElementById('map-view-wrapper').getBoundingClientRect().top), bar: Math.round(document.getElementById('sm-bar').getBoundingClientRect().top) }; })()"));
await run("mapSetView(40.7270, -73.9860, 14.6)"); await sleep(1300); await settle(); await shot("after-phone-eastvillage"); note("phoneEV", await run(state));
const p2 = await run(`(() => { if (!glMap) return null; const m = document.getElementById('leaflet-map').getBoundingClientRect(); const v = mapVenues.filter(v => v.events.length > 1).map(v => ({ v, p: glMap.project([v.lng, v.lat]) })).filter(o => o.p.x > 60 && o.p.x < 330 && o.p.y > 120 && o.p.y < 400)[0]; return v && { x: m.x + v.p.x + 9, y: m.y + v.p.y + 9, name: v.v.name, n: v.v.events.length }; })()`);
if (p2) { await tap(p2.x, p2.y); await sleep(1000); await shot("after-phone-pin"); note("phonePin", { p2, ...(await run(state)) }); }
note("errors", errors);
writeFileSync(`${out}/report.json`, JSON.stringify(report, null, 1));
chrome.kill(); process.exit(0);
