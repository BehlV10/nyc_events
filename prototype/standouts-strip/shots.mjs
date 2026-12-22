// Opens each version in headless Chrome at phone and computer size, takes the pictures and measures how far the list moves.
//   node shots.mjs <chrome> <base url> <out folder>
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";
const [,, chromePath, base, out] = process.argv, port = 9377;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`, "--user-data-dir=/tmp/so-shots", "--no-first-run", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0; const pending = new Map(), errors = [];
ws.onmessage = m => { const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => { const r = (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result;
  return r.exceptionDetails ? { error: r.exceptionDetails.exception?.description || r.exceptionDetails.text } : r.result.value; };
const shot = async name => { const r = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(`${out}/${name}.png`, Buffer.from(r.result.data, "base64")); };
await send("Page.enable"); await send("Runtime.enable");
// It is 5 PM on Tuesday Dec 22, 2026, and the clock runs from there.
await send("Page.addScriptToEvaluateOnNewDocument", { source: `{ const R = Date, day = /jan12/.test(location.pathname) ? '2027-01-12' : /dec26/.test(location.pathname) ? '2026-12-26' : '2026-12-22', off = R.parse(day + 'T17:00:00-05:00') - R.now();
  Date = class extends R { constructor(...a) { a.length ? super(...a) : super(R.now() + off); } static now() { return R.now() + off; } }; }` });
const report = {};
const STATE = `(() => { const y = el => el ? Math.round(el.getBoundingClientRect().top + scrollY) : null, vis = Array.from(document.querySelectorAll('main .day:not(.out-of-week) .cities .event:not(.hidden):not(.over)')).filter(x => x.offsetParent);
  const all = Array.from(document.querySelectorAll('main .day:not(.out-of-week) .cities .event:not(.hidden)')).filter(x => !x.closest('.empty'));
  return { search: y(document.querySelector('.home-search')), day: y(document.querySelector('main .day:not(.out-of-week) h2')), firstEvent: y(vis[0]), listed: all.length, often: all.filter(x => x.dataset.rep).length,
    first20: vis.slice(0, 20).map(x => x.querySelector('.what > a').textContent.trim().slice(0, 60) + (x.dataset.rep ? ' [' + x.dataset.rep + ']' : '')), sideways: document.documentElement.scrollWidth - innerWidth,
    photos: Array.from(document.querySelectorAll('.so-media')).filter(x => x.offsetParent).map(m => m.classList.contains('so-ph') ? 'none' : (m.querySelector('img')?.naturalWidth || 'not loaded')) }; })()`;
const PANEL = `({ title: document.getElementById('so-panel-title').textContent, all: document.getElementById('so-all').hidden ? '' : document.getElementById('so-all').textContent, rows: Array.from(document.querySelectorAll('#so-rows li')).map(x => x.innerText.replace(/\\s+/g, ' ')), panelHeight: document.getElementById('so-panel').offsetHeight })`;
const open = async (page, scheme) => { await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: scheme || "light" }] });
  await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: `${base}/${page}` });
  for (let i = 0; i < 60 && await run("document.readyState") !== "complete"; i++) await sleep(200); await sleep(900); };
for (const [size, w, h, mobile] of [["desktop", 1440, 900, false], ["phone", 390, 844, true]]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile });
  await send("Emulation.setTouchEmulationEnabled", { enabled: mobile });
  for (const [name, page] of [["before", "before.html"], ["picks508", "pr508.html"], ["strip", "after.html?top=strip"], ["grid", "after.html?top=grid"], ["chips", "after.html?top=chips"]]) {
    await open(page); report[`${size}-${name}`] = await run(STATE); await shot(`${size}-${name}`);
    if (name === "strip") { await run("document.querySelector('.so-strip').scrollBy(9999, 0)"); await sleep(500); await shot(`${size}-strip-end`); }
    if (name === "grid" && mobile) { await run("document.querySelector('.so-rest').click()"); await sleep(400); report["phone-grid-open"] = await run(STATE); }
    if (name === "chips") for (const q of ["date", "cheap", "late", "closing"]) { await run(`document.querySelector('.so-chip[data-q=${q}]').click()`); await sleep(350); report[`${size}-chips-${q}`] = { ...(await run(PANEL)), listed: (await run(STATE)).listed }; await shot(`${size}-chips-${q}`); }
  }
  for (const once of [0, 1]) { await open(`after.html?once=${once}`); report[`${size}-order-${once}`] = await run(STATE);
    await run("(() => { const h = document.querySelector('main .day:not(.out-of-week) h2'); scrollTo(0, h.getBoundingClientRect().top + scrollY - (innerWidth > 860 ? 60 : 8)); })()"); await sleep(400); await shot(`${size}-order-${once ? "after" : "before"}`); }
  await open("after.html?top=strip", "dark"); await shot(`${size}-strip-dark`);
}
// What each choice returns on another Tuesday and on a Saturday, computer size
await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
for (const d of ["jan12", "dec26"]) { await open(`${d}.html?top=chips`); const s = await run(STATE); report[d] = { listed: s.listed, often: s.often };
  for (const q of ["date", "cheap", "late", "closing"]) { await run(`document.querySelector('.so-chip[data-q=${q}]').click()`); await sleep(300); report[d][q] = { ...(await run(PANEL)), listed: (await run(STATE)).listed }; } }
// The private demo page, at the size and with the limits claude.ai gives it
for (const [size, w, h, mobile] of [["desktop", 1440, 900, false], ["phone", 390, 844, true]]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile });
  await open("demo.html"); await shot(`demo-${size}`); report[`demo-${size}`] = await run(STATE);
  for (const v of ["", "picks", "strip", "grid", "chips"]) { await run(`document.querySelector('#demo-bar button[data-v="${v}"]').click()`); await sleep(300); report[`demo-${size}-${v || 'now'}`] = { top: await run("Array.from(document.querySelectorAll('.so, .pk-wrap')).filter(x => x.offsetParent).map(x => x.dataset.top || 'picks').join()"), firstEvent: (await run(STATE)).firstEvent, photos: (await run(STATE)).photos }; if (v === "chips") await shot(`demo-${size}-chips`); }
  await run("document.getElementById('demo-once').click()"); await sleep(300); report[`demo-${size}-once`] = (await run(STATE)).first20.filter(x => /\[/.test(x)).length;
  await run("document.querySelector('.bucket-more').click()"); await sleep(300); await run("(document.querySelector('.so-every') || document.body).scrollIntoView({ block: 'center' })"); await sleep(300); await shot(`demo-${size}-line`);
}
report.errors = errors; writeFileSync(`${out}/report.json`, JSON.stringify(report, null, 1)); console.log(JSON.stringify(report, null, 1));
chrome.kill(); process.exit(0);
