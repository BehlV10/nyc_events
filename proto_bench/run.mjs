// run.mjs <chrome> <built folder> <out folder>: load times, tap times, a same-result check and screenshots.
import { spawn } from "node:child_process";
import http from "node:http"; import fs from "node:fs"; import path from "node:path"; import zlib from "node:zlib";
// The picked venue's cards must all be that venue's (names can carry a town).
const [,, chromePath, folder, out] = process.argv, root = path.resolve(folder); fs.mkdirSync(out, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript", css: "text/css", json: "application/json", txt: "text/plain", jpg: "image/jpeg", webp: "image/webp" };
const packed = new Map();
const server = http.createServer((q, s) => {
  let p = decodeURIComponent(q.url.split("?")[0]); if (p.endsWith("/")) p += "index.html";
  const f = path.join(root, path.normalize(p)); if (!f.startsWith(root) || !fs.existsSync(f)) { s.writeHead(404); return s.end(); }
  const ext = f.split(".").pop(), text = !/jpg|webp/.test(ext);
  if (!packed.has(f)) { const b = fs.readFileSync(f); packed.set(f, text ? zlib.brotliCompressSync(b, { params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 4 } }) : b); }
  const b = packed.get(f), keep = /assets\/|\.webp$/.test(p);
  s.writeHead(200, { "Content-Type": TYPES[ext] || "application/octet-stream", "Content-Length": b.length, ...(text ? { "Content-Encoding": "br" } : {}),
    ...(p.startsWith("/demo/") ? { "Content-Security-Policy": "default-src 'self' 'unsafe-inline' data: blob:" } : {}),
    "Cache-Control": keep ? "public, max-age=31536000, immutable" : "no-cache" });
  s.end(b);
}).listen(0, "127.0.0.1");
await new Promise(r => server.on("listening", r));
const base = `http://127.0.0.1:${server.address().port}`;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--remote-debugging-port=9333", `--user-data-dir=/tmp/bench-${process.pid}`, "--no-first-run", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
let v; for (let i = 0; i < 80 && !v; i++) { try { v = await (await fetch("http://127.0.0.1:9333/json/version")).json(); } catch { await sleep(250); } }
const ws = new WebSocket(v.webSocketDebuggerUrl); await new Promise(r => (ws.onopen = r));
let id = 0; const wait = new Map(), seen = new Map();
ws.onmessage = m => { const d = JSON.parse(m.data); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } else if (d.sessionId) seen.get(d.sessionId)?.(d); };
const call = (method, params = {}, sessionId) => new Promise((r, j) => { const i = ++id; wait.set(i, d => d.error ? j(new Error(method + ": " + d.error.message)) : r(d.result)); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
async function tab({ phone, net, cpu, ctx, theme }) {
  const browserContextId = ctx || (await call("Target.createBrowserContext")).browserContextId;
  const { targetId } = await call("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await call("Target.attachToTarget", { targetId, flatten: true });
  const c = (m, p) => call(m, p, sessionId), errors = [], bytes = { all: 0 };
  seen.set(sessionId, d => { if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text); if (d.method === "Network.loadingFinished") bytes.all += d.params.encodedDataLength; });
  for (const d of ["Page", "Runtime", "Network"]) await c(d + ".enable");
  await c("Emulation.setDeviceMetricsOverride", phone ? { width: 390, height: 844, deviceScaleFactor: 2, mobile: true } : { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  if (phone) await c("Emulation.setTouchEmulationEnabled", { enabled: true });
  await c("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
  await c("Emulation.setTimezoneOverride", { timezoneId: "America/New_York" });
  if (net) await c("Network.emulateNetworkConditions", { offline: false, latency: net.rtt, downloadThroughput: net.mbps * 125000, uploadThroughput: 125000 * 2 });
  if (cpu) await c("Emulation.setCPUThrottlingRate", { rate: cpu });
  await c("Page.addScriptToEvaluateOnNewDocument", { source: `window.__m={lcp:0,long:0,cls:0};new PerformanceObserver(l=>l.getEntries().forEach(e=>__m.lcp=e.startTime)).observe({type:'largest-contentful-paint',buffered:true});new PerformanceObserver(l=>l.getEntries().forEach(e=>__m.long+=Math.max(0,e.duration-50))).observe({type:'longtask',buffered:true});new PerformanceObserver(l=>l.getEntries().forEach(e=>{if(!e.hadRecentInput)__m.cls+=e.value})).observe({type:'layout-shift',buffered:true});` });
  const js = async e => { const r = await c("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error((r.exceptionDetails.exception?.description || r.exceptionDetails.text) + " in " + e.slice(0, 90)); return r.result.value; };
  return { c, js, errors, bytes, browserContextId, close: async keep => { await call("Target.closeTarget", { targetId }); if (!keep) await call("Target.disposeBrowserContext", { browserContextId }); } };
}
const median = a => a.slice().sort((x, y) => x - y)[Math.floor(a.length / 2)];
const settled = `new Promise(r=>{const t0=performance.now();(function f(){(document.readyState==='complete'&&window.__m.lcp)||performance.now()-t0>25000?setTimeout(r,600):setTimeout(f,100)})()})`;
const TAP = sel => `new Promise(r=>{const b=document.querySelector(${JSON.stringify(sel)});const t=performance.now();b.click();requestAnimationFrame(()=>{const c=new MessageChannel();c.port1.onmessage=()=>r(performance.now()-t);c.port2.postMessage(0)})})`;
const names = ["before", "banner", "filejs", "filecssjs", "lean"];
const report = {};
const NETS = { typical: { mbps: 10, rtt: 60 }, slow: { mbps: 1.6, rtt: 150 } };
if (process.env.MEASURE === "true") for (const [label, net] of Object.entries(NETS)) for (const name of names) {
  const runs = [], warm = [];
  for (let i = 0; i < (label === "slow" ? 3 : 7); i++) {
    const t = await tab({ phone: true, net, cpu: 4 });
    const read = `(()=>{const n=performance.getEntriesByType('navigation')[0],p=performance.getEntriesByType('paint').find(x=>x.name==='first-contentful-paint');return {fcp:p&&p.startTime,lcp:__m.lcp,dcl:n.domContentLoadedEventEnd,load:n.loadEventEnd,long:__m.long,cls:__m.cls,nodes:document.getElementsByTagName('*').length}})()`;
    await t.c("Page.navigate", { url: `${base}/${name}/` }); await sleep(50); await t.js(settled);
    const r = await t.js(read); r.kb = t.bytes.all / 1000;
    if (label === "typical") {
      await sleep(1500);
      r.tapFree = await t.js(TAP("#quick-free")); await sleep(200); r.tapFreeOff = await t.js(TAP("#quick-free")); await sleep(200);
      r.tapWeek = await t.js(TAP('[data-when="week"]')); await sleep(2500);
      r.tapFreeWeek = await t.js(TAP("#quick-free"));
      r.nodesWeek = await t.js("document.getElementsByTagName('*').length");
      await t.js("document.querySelector('[data-when=\"today\"]').click(),localStorage.clear(),location.hash='',0");
      t.bytes.all = 0; await t.c("Page.navigate", { url: "about:blank" }); await sleep(100);
      await t.c("Page.navigate", { url: `${base}/${name}/` }); await sleep(50); await t.js(settled);
      const w = await t.js(read); w.kb = t.bytes.all / 1000; warm.push(w);
    }
    runs.push(r); if (t.errors.length) report.errors = (report.errors || []).concat(name + ": " + t.errors[0]);
    await t.close();
  }
  const mid = a => a.length ? Object.fromEntries(Object.keys(a[0]).map(k => [k, Math.round(median(a.map(x => x[k])) * (k === "cls" ? 1000 : 1)) / (k === "cls" ? 1000 : 1)])) : undefined;
  report[`${label} ${name}`] = { first: mid(runs), again: mid(warm) };
  console.log("RESULT", label, name, JSON.stringify(report[`${label} ${name}`]));
}
// Same result, whatever the visitor does: the cards shown (all their text and links), their order and the counts.
const SHOWN = `(()=>{const vis=e=>e.getClientRects().length>0;const one=e=>{const c=e.cloneNode(true);c.querySelectorAll('.when-alt.show-times').forEach(x=>x.remove());return (e.closest('[data-date]')||{dataset:{}}).dataset.date+'|'+c.textContent.replace(/\\s+/g,' ').trim()+'|'+Array.from(c.querySelectorAll('a')).map(a=>a.getAttribute('href')).join(' ')};
 return {cards:Array.from(document.querySelectorAll('main .event')).filter(e=>vis(e)&&!e.closest('.ongoing')).map(one),counts:Array.from(document.querySelectorAll('main .day .count, #cat-jump')).filter(vis).map(e=>e.textContent)}})()`;
const STEPS = [["open", "0"], ["free", "document.getElementById('quick-free').click()"], ["free off, under $20", "document.getElementById('quick-free').click(),document.getElementById('quick-under20').click()"],
  ["under $20 off, Brooklyn", "document.getElementById('quick-under20').click(),document.querySelector('.loc-chip[data-city=brooklyn]').click()"], ["tomorrow", "document.querySelector('[data-when=tomorrow]').click()"],
  ["all boroughs, weekend", "document.querySelector('.loc-chip[data-city=all]').click(),document.querySelector('[data-when=weekend]').click()"], ["show more", "Array.from(document.querySelectorAll('main .day .bucket-more:not([hidden])')).filter(b=>b.getClientRects().length).slice(0,4).forEach(b=>b.click())"],
  ["by start time", "document.getElementById('btn-by-time').click()"], ["7 days", "document.getElementById('btn-view-list').click(),document.querySelector('[data-when=week]').click()"],
  ["only music", "document.getElementById('cat-none').click(),(()=>{const b=document.querySelector('.cat-chk');b.checked=true;b.dispatchEvent(new Event('change',{bubbles:true}))})()"],
  ["today, all categories", "document.getElementById('cat-all').click(),document.querySelector('[data-when=today]').click()"],
  ["search jazz", "(()=>{const s=document.getElementById('search-input');s.focus();s.value='jazz';s.dispatchEvent(new Event('input',{bubbles:true}))})()"],
  ["search cleared", "document.getElementById('search-clear').click()"],
  ["save three", "Array.from(document.querySelectorAll('main .day .event .star-btn')).filter(e=>e.getClientRects().length).slice(0,3).forEach(b=>b.click())"], ["my schedule", "document.getElementById('schedule-view').click()"]];
{
  const a = await tab({}), b = await tab({}); const same = [];
  for (const [t, n] of [[a, "banner"], [b, "lean"]]) { await t.c("Page.navigate", { url: `${base}/${n}/` }); await sleep(100); await t.js(settled); }
  await sleep(2500);
  for (const [what, act] of STEPS) {
    const r = []; for (const t of [a, b]) { await t.js(`void(${act})`); await sleep(1800); r.push(await t.js(SHOWN)); }
    const ok = JSON.stringify(r[0]) === JSON.stringify(r[1]);
    const i = r[0].cards.findIndex((x, k) => x !== r[1].cards[k]);
    same.push([what, r[0].cards.length, ok]); console.log("SAME", what, r[0].cards.length, r[1].cards.length, ok, ok ? "" : JSON.stringify([r[0].cards[i], r[1].cards[i], r[0].counts.slice(0, 12), r[1].counts.slice(0, 12)]).slice(0, 900));
  }
  report.same = same; if (b.errors.length) console.log("LEAN ERRORS", b.errors.slice(0, 3)); await a.close(); await b.close();
}
const shot = async (t, name) => { const { data } = await t.c("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(`${out}/${name}.png`, Buffer.from(data, "base64")); };
for (const phone of [true, false]) for (const name of ["before", "banner", "lean"]) {
  const t = await tab({ phone }); await t.c("Page.navigate", { url: `${base}/${name}/` }); await sleep(100); await t.js(settled); await sleep(2500);
  const p = `${name}-${phone ? "phone" : "desktop"}`; await shot(t, p);
  if (name !== "before") {
    if (phone) { await t.js("document.getElementById('mobile-filter-toggle').click()"); await sleep(500); }
    await t.js("document.querySelector('.filter-group.venues').scrollIntoView({block:'center'})"); await sleep(400);
    if (name === "lean") { await t.js("(()=>{const i=document.getElementById('vs-input');i.focus();i.value=window.__q||'house of';i.dispatchEvent(new Event('input'))})()"); await sleep(1500); }
    await shot(t, p + "-venues");
    if (name === "lean") {
      await t.js("document.querySelector('#vs-list li').dispatchEvent(new MouseEvent('mousedown',{bubbles:true,cancelable:true}))"); await sleep(800);
      console.log("VENUE PICK", JSON.stringify(await t.js("({chip:document.getElementById('vs-chips').textContent,hash:decodeURIComponent(location.hash),cards:Array.from(document.querySelectorAll('main .day .event')).filter(e=>e.getClientRects().length).map(e=>e.querySelector('.venue-link').textContent)})")));
      if (phone) { await t.js("document.getElementById('mobile-filter-close').click()"); await sleep(400); }
      await t.js("scrollTo(0,0)"); await sleep(300); await shot(t, p + "-venue-picked");
      const link = await t.js("location.href"); await t.c("Page.navigate", { url: "about:blank" }); await sleep(100); await t.c("Page.navigate", { url: link }); await sleep(3500);
      console.log("VENUE LINK", await t.js("document.getElementById('vs-chips').textContent+' '+Array.from(document.querySelectorAll('main .day .event')).filter(e=>e.getClientRects().length).length"));
    }
  }
  if (t.errors.length) console.log("ERRORS", p, t.errors.slice(0, 2)); await t.close();
}
// The demo page, under rules like the ones it's shown with (nothing from other sites)
for (const phone of [true, false]) {
  const t = await tab({ phone }); await t.c("Page.navigate", { url: `${base}/demo/` }); await sleep(100); await t.js(settled); await sleep(2500);
  await shot(t, `demo-${phone ? "phone" : "desktop"}`);
  await t.js("document.getElementById('demo-venue').click()"); await sleep(1200);
  await t.js("(()=>{const i=document.getElementById('vs-input');i.value='smalls';i.dispatchEvent(new Event('input'))})()"); await sleep(1500);
  await shot(t, `demo-${phone ? "phone" : "desktop"}-venues`);
  console.log("DEMO", phone ? "phone" : "desktop", JSON.stringify(await t.js("({stat:document.getElementById('demo-stat').textContent,hits:Array.from(document.querySelectorAll('#vs-list li')).map(l=>l.textContent),links:Array.from(document.querySelectorAll('main .day .event a')).slice(0,400).map(a=>a.href).filter(h=>h.startsWith(location.origin)).slice(0,3)})")), t.errors.slice(0, 2));
  await t.close();
}
fs.writeFileSync(`${out}/report.json`, JSON.stringify(report, null, 1)); chrome.kill(); server.close(); process.exit(0);
