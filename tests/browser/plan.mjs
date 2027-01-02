// Headless-Chrome check of /plan/ (plan_page.py): from a restaurant's card to a plan somebody else can open.
//   node tests/browser/plan.mjs <chrome> <site url> <cdp_port> <restaurant code>
import { spawn } from "node:child_process";

const [,, chromePath, site, port, code] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/plan-${port}`, "--no-first-run", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, status = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(status); };
setTimeout(() => done({ error: "timeout" }, 1), 40000);
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
const pending = new Map(), errors = [];
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params?.exceptionDetails?.exception?.description || "error");
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, userGesture: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description, expression, errors }, 1);
  return r.result.value;
};
const until = async test => { for (let i = 0; i < 60; i++) { if (await run(test)) return; await sleep(100); } done({ error: "never: " + test, errors, page: await run("document.getElementById('pl')?.innerText") }, 1); };
const open = async hash => { await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: site + "plan/" + hash }); await until("document.readyState === 'complete' && !!document.getElementById('pl')"); };
const names = q => run(`[...document.querySelectorAll('${q} li b')].map(e => e.textContent)`);
const text = q => run(`document.querySelector('${q}').textContent`);
const click = q => run(`document.querySelector('${q}').click()`);
const hidden = q => run(`!document.querySelector('${q}').checkVisibility()`);

await send("Page.enable"); await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
// A visitor in Los Angeles still plans in New York time
await send("Emulation.setTimezoneOverride", { timezoneId: "America/Los_Angeles" });
const out = {};
await open(""); out.empty = [await hidden("#pl-plan"), await text("#pl-note")];
await open("#at=" + code); await until("document.querySelectorAll('#pl-list li').length > 1");
out.near = [await text("#pl-near"), await names("#pl-list"), await text("#pl-list")];
await click("#pl-list li:nth-child(2) button"); await click("#pl-list li:nth-child(1) button");
out.added = [await names("#pl-stops"), await run("[...document.querySelectorAll('#pl-list button')].map(e => e.textContent)")];
await run("(() => { const i = document.querySelector('#pl-stops input'); i.value = '17:30'; i.dispatchEvent(new Event('change')); })()");
await run("(() => { document.getElementById('pl-what').value = '<i>Drinks'; document.getElementById('pl-when').value = '23:30'; document.querySelector('#pl-form button').click(); })()");
out.plan = await names("#pl-stops"); out.saved = await run("JSON.parse(localStorage.getItem('nyc_plan'))");
await run("Object.defineProperty(navigator, 'share', { value: d => { window.sent = d.url; return Promise.resolve(); }, configurable: true })"); await click("#pl-share");
const link = await run("window.sent"); out.overflow = await run("document.documentElement.scrollWidth - innerWidth");
out.small = await run("[...document.querySelectorAll('.pl button, .pl input')].filter(e => e.checkVisibility() && e.offsetHeight < 44).length");
// A friend, with nothing saved
await run("localStorage.clear()"); await open(link.slice(link.indexOf("#")));
out.friend = [await text("#pl-title"), await names("#pl-stops"), await hidden("#pl-add"), await hidden("#pl-share"), await run("document.querySelectorAll('#pl-stops input, #pl-stops button').length")];
await click("#pl-keep"); await until("location.hash === '' && !document.getElementById('pl-add').hidden"); out.kept = await run("JSON.parse(localStorage.getItem('nyc_plan')).length");
await click("#pl-stops .pl-x"); out.dropped = (await names("#pl-stops")).length;
// A link made by somebody up to no good: no outside address gets through
const bad = Buffer.from(JSON.stringify([["e", "Show<img src=x onerror=window.hit=1>", "Hall", Math.floor(Date.now() / 1000) + 9000, "https://evil.example/"], ["r", "Two", "x", Math.floor(Date.now() / 1000) + 9000, "javascript:alert(1)"]])).toString("base64url");
await open("#p=" + bad); out.bad = await run("[document.querySelectorAll('#pl-stops li').length, [...document.querySelectorAll('#pl-stops a')].map(a => a.hostname), !!window.hit, document.querySelectorAll('#pl-stops img').length]");
await open("#p=zz"); out.cut = await text("#pl-said");
done({ ...out, errors });
