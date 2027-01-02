// Headless-Chrome check of the quiet map on /dance-parties/ (base_map.py) and its backup.
//   node tests/browser/quiet_map.mjs <chrome> <url> <cdp_port> <ok|nostyle|notiles>
// OpenFreeMap is answered from here, so the test never depends on their servers: "ok" gives a plain style and empty
// tiles, "nostyle" fails the style, "notiles" fails every tile. MapLibre and Leaflet come from unpkg as on the page.
// Prints which map is up, the pins, what pointing at a party lights up, and what opens on a pin.
import { spawn } from "node:child_process";

const [,, chromePath, url, port, mode] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.TMPDIR || "/tmp"}/quiet-map-${port}`,
  "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 60000);

let targets;
for (let i = 0; i < 80 && !targets; i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); }
}
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
const pending = new Map(), pageErrors = [];
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const style = { version: 8, sources: { openmaptiles: { type: "vector", tiles: ["https://tiles.openfreemap.org/t/{z}/{x}/{y}.pbf"], maxzoom: 14, attribution: "OpenFreeMap" } },
  layers: [{ id: "land", type: "background", paint: { "background-color": "#dddddd" } }, { id: "water", type: "fill", source: "openmaptiles", "source-layer": "water" }] };
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params?.exceptionDetails?.exception?.description || "error");
  if (d.method === "Fetch.requestPaused") {
    const isStyle = d.params.request.url.includes("/styles/"), bad = mode === "nostyle" ? isStyle : mode === "notiles" && !isStyle;
    send("Fetch.fulfillRequest", { requestId: d.params.requestId, responseCode: bad ? 503 : 200, responseHeaders: [{ name: "Access-Control-Allow-Origin", value: "*" }, { name: "Content-Type", value: isStyle ? "application/json" : "application/x-protobuf" }],
      body: isStyle && !bad ? Buffer.from(JSON.stringify(style)).toString("base64") : "" });
  }
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", pageErrors }, 1);
  return r.result.value;
};
const until = async (expression, ms = 20000) => { for (let t = 0; t < ms; t += 200) { if (await run(expression)) return true; await sleep(200); } return false; };
await send("Page.enable");
await send("Runtime.enable");
await send("Fetch.enable", { patterns: [{ urlPattern: "https://tiles.openfreemap.org/*" }] });
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url });
await until("document.readyState === 'complete' && !!document.querySelector('#dp-list .dp-row')");
const webgl = await run("!!document.createElement('canvas').getContext('webgl2')");
const want = mode === "ok" && webgl ? "#dp-map .maplibregl-canvas" : "#dp-map .leaflet-pane";
const up = await until(`!!document.querySelector('${want}') && !!document.querySelector('#dp-map .dp-pin')`);
await sleep(500);
const seen = await run(`(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), map = document.getElementById('dp-map'), one = s => map.querySelector(s);
  const out = { engine: one('.maplibregl-canvas') ? 'gl' : one('.leaflet-pane') ? 'leaflet' : '', maps: map.querySelectorAll('.maplibregl-canvas, .leaflet-map-pane').length, pins: map.querySelectorAll('.dp-pin').length };
  const row = document.querySelector('#dp-list .dp-row'), list = document.getElementById('dp-list'), name = () => (one('.bm-name:not([hidden])') || {}).textContent || '';
  row.querySelector('h4').dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
  out.venue = row.querySelector('.dp-venue').textContent; out.named = name(); out.lit = map.querySelectorAll('.dp-hot').length;
  list.dispatchEvent(new MouseEvent('mouseleave')); out.after = [name(), map.querySelectorAll('.dp-hot').length];
  const pin = one('.dp-pin:not(.dp-many)');
  if (pin) { pin.click(); await sleep(400); out.popup = !!one('.dp-pop'); }
  return out;
})()`);
done({ mode, webgl, up, ...seen, pageErrors });
