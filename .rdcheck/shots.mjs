// Prototype only: pictures and measurements of the built pages in headless Chrome, printed to the job log.
//   node proto/shots.mjs <chrome> <port of the static server> <scenarios.json>
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
const [,, chromePath, webPort, file, port = "9333"] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`, `--user-data-dir=/tmp/shots${port}`, "--no-first-run",
  "--hide-scrollbars", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0; const pending = new Map();
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
  if (d.method === "Runtime.exceptionThrown") console.log("PAGE ERROR", (d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text).slice(0, 400));
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const d = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true });
  if (d.result?.exceptionDetails) return "ERR " + (d.result.exceptionDetails.exception?.description || d.result.exceptionDetails.text).slice(0, 300);
  return d.result?.result?.value;
};
await send("Page.enable"); await send("Runtime.enable");
const { now, helpers, shots } = JSON.parse(readFileSync(file, "utf8"));
let shim = null;
for (const s of shots) {
  const phone = s.w < 700;
  if (shim) await send("Page.removeScriptToEvaluateOnNewDocument", { identifier: shim });
  shim = (await send("Page.addScriptToEvaluateOnNewDocument", { source:
    `{ const R = Date, off = ${now} - R.now(); window.Date = class extends R { constructor(...a) { a.length ? super(...a) : super(R.now() + off); } static now() { return R.now() + off; } };
       try { localStorage.clear(); } catch (_) {} } ${helpers}` })).result.identifier;
  await send("Emulation.setDeviceMetricsOverride", { width: s.w, height: s.h, deviceScaleFactor: s.dpr || (phone ? 2 : 1), mobile: phone });
  await send("Emulation.setTouchEmulationEnabled", { enabled: phone });
  await send("Page.navigate", { url: `http://127.0.0.1:${webPort}/${s.page}?theme=${s.theme || "classic"}${s.q2 || ""}${s.hash || ""}` });
  for (let i = 0; i < (s.raw ? 4 : 100); i++) { await sleep(150); if (await run("document.readyState") === "complete" && await run("!!document.querySelector('.day:not(.empty) .event')")) break; }
  await run("document.fonts.ready.then(() => 1)");
  await sleep(500);
  if (s.do) { const out = await run(s.do); if (out !== undefined && out !== null) console.log("OUT", s.name, JSON.stringify(out)); await sleep(s.wait || 700); }
  if (s.after) { const out = await run(s.after); console.log("OUT", s.name, JSON.stringify(out)); }
  if (s.shot === false) continue;
  const pic = await send("Page.captureScreenshot", { format: "jpeg", quality: s.q || 72 });
  const b = pic.result.data;
  for (let i = 0; i < b.length; i += 30000) console.log("IMG", s.name, b.slice(i, i + 30000));
}
chrome.kill(); process.exit(0);
