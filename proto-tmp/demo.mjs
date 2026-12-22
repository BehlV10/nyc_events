// Temporary: pictures of the demo page
import { spawn } from "node:child_process"; import { writeFileSync } from "node:fs";
const [,, chromePath, url, out] = process.argv, port = 9444, sleep = ms => new Promise(r => setTimeout(r, ms));
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`, "--user-data-dir=/tmp/demo-prof", "about:blank"], { stdio: "ignore" });
let t; for (let i = 0; i < 80 && !t; i++) { try { t = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
const ws = new WebSocket(t.find(x => x.type === "page").webSocketDebuggerUrl); await new Promise(r => (ws.onopen = r));
let id = 0; const wait = new Map(), errs = [];
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.method === "Runtime.exceptionThrown") errs.push(d.params.exceptionDetails.exception?.description); if (wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } };
const send = (method, params = {}) => new Promise(r => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async e => (await send("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true })).result.result?.value;
const shot = async n => { await sleep(500); writeFileSync(`${out}/demo-${n}.png`, Buffer.from((await send("Page.captureScreenshot", { format: "png" })).result.data, "base64")); };
await send("Page.enable"); await send("Runtime.enable");
const res = {};
for (const [name, w, h, m] of [["phone", 390, 844, true], ["desktop", 1280, 860, false]]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: m });
  await send("Page.navigate", { url }); await sleep(1500); await shot(name + "-venue");
  await run(`document.querySelector('[data-view=hood]').click(); document.querySelector('#demo-hood h3 a').click()`); await shot(name + "-panel");
  await run(`document.querySelector('.ev-close').click(); document.getElementById('d-rename').click()`); await shot(name + "-renamed");
  await run(`document.getElementById('d-phone').click()`); await shot(name + "-link");
  await run(`document.getElementById('mv-import-yes').click()`); await sleep(400); res[name] = await run(`({over: document.documentElement.scrollWidth - innerWidth, rows: document.querySelectorAll('#mv-list .ev').length})`);
  await run(`document.getElementById('mv-places').scrollIntoView()`); await shot(name + "-manage");
}
console.log(JSON.stringify({ res, errs })); chrome.kill(); process.exit(0);
