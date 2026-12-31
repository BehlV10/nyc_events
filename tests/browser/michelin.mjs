// Headless-Chrome check of /michelin/ (michelin.py): the filters, the search box and Near me.
//   node tests/browser/michelin.mjs <chrome> <page url> <cdp_port>
// The map library may not load where there's no internet, so this reads the list, which has to work without it.
import { spawn } from "node:child_process";

const [,, chromePath, url, port] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/michelin-${port}`, "--no-first-run", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 50000);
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
const shown = `[...document.querySelectorAll('#r-lists li')].filter(e => e.offsetWidth)`;
const press = v => run(`document.querySelector('.ch-qk[data-v="${v}"]').click()`);

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
await send("Browser.grantPermissions", { permissions: ["geolocation"] });
await send("Emulation.setGeolocationOverride", { latitude: 40.7596, longitude: -73.8300, accuracy: 10 });   // Main Street, Flushing
await send("Page.navigate", { url });
for (let i = 0; i < 60 && !(await run("document.readyState === 'complete' && !!document.getElementById('r-lists')")); i++) await sleep(250);
const out = { start: await run(`${shown}.length`) };
await press("bib"); out.past = await run(`${shown}.length`);
await press("past"); out.all = await run(`${shown}.length`);   // none on: everything
await press("starred"); out.starred = await run(`${shown}.length`);
await press("3"); out.three = await run(`${shown}.length`);
await press("starred"); await press("paststar"); out.paststar = await run(`${shown}.length`);
await press("paststar"); await press("famous"); out.famous = await run(`${shown}.length`);   // with the famous ones that had an award
await press("famous"); await press("bib"); await press("past");   // back to how it opens; clears the stars
const type = t => run(`(() => { const f = document.getElementById('r-find'); f.value = '${t}'; f.dispatchEvent(new Event('input')); })()`);
await type("jiang nan"); out.found = await run(`${shown}.map(e => e.querySelector('p').textContent.split(" · ").pop()).sort()`);
await type("");
await run("document.getElementById('dp-near').click()"); await sleep(800);
out.near = await run(`({ n: ${shown}.length, first: ${shown}[0].querySelector('h3').textContent, miles: ${shown}.map(e => e._mi) })`);
await run("document.getElementById('dp-near').click()");
out.off = await run(`[${shown}.length, document.querySelector('.r-mi').textContent]`);
out.overflow = await run("document.documentElement.scrollWidth - innerWidth");
out.minInputFont = await run("Math.min(...[...document.querySelectorAll('input, select')].map(e => parseFloat(getComputedStyle(e).fontSize)))");
done({ ...out, errors });
