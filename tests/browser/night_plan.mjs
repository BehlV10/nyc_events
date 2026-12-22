// Headless-Chrome check of the "Make a night of it" prototype (night_plan_ui.js), both ways in, at computer and phone width.
//   node tests/browser/night_plan.mjs <chrome> <url> <cdp_port> [folder for screenshots]
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";

const [,, chromePath, url, port, shots] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/night-plan-${port}`, "--no-first-run", "about:blank"], { stdio: "ignore" });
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
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params?.exceptionDetails?.exception?.description || d.params?.exceptionDetails?.text || "error");
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", pageErrors }, 1);
  return r.result.value;
};
const open = async (width, height, theme, hash = "") => {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: width < 600 ? 2 : 1, mobile: width < 600 });
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: theme }, { name: "prefers-reduced-motion", value: "reduce" }] });
  await send("Page.navigate", { url: "about:blank" });
  await send("Page.navigate", { url: url + hash });
  await sleep(1200);
};
const shot = async (name, full) => {
  if (!shots) return;
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: !!full });
  writeFileSync(`${shots}/${name}.png`, Buffer.from(r.result.data, "base64"));
};
await send("Page.enable");
await send("Runtime.enable");

const HELP = `const $ = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)], sleep = ms => new Promise(r => setTimeout(r, ms));
  const stops = () => all('.np-stop:not([hidden]) h4').filter(e => e.offsetParent).map(e => e.textContent.trim());
  const click = async s => { const el = all(s).find(e => e.offsetParent); el.click(); await sleep(150); };
  const set = async (id, v) => { const el = document.getElementById(id); el.value = v; el.dispatchEvent(new Event(el.tagName === 'INPUT' ? 'input' : 'change')); await sleep(150); };
  const wide = () => document.documentElement.scrollWidth - innerWidth;`;
const pick = shots ? "await set('ev-find', 'stand-up comedy in new york city');" : "";
const out = {};

// From an event, computer
await open(1440, 900, "dark");
out.event = await run(`(async () => { ${HELP} const o = { rows: all('#list .event').length }; ${pick}
  await click('#list .event a'); o.button = $('.ev-night-btn')?.textContent; return o; })()`);
await shot("desktop-event-button");
Object.assign(out.event, await run(`(async () => { ${HELP} const o = {}; await click('.ev-night-btn'); o.after = all('[data-np="append"]').length; return o; })()`));
await shot("desktop-event");
Object.assign(out.event, await run(`(async () => { ${HELP} const o = {}; await click('[data-np="append"]'); o.two = stops().length; await click('[data-np="remove"]'); o.removed = stops().length;
  await click('[data-np="undo"]'); o.undone = stops().length; o.maps = all('.np-foot a').map(a => a.href)[0]; o.wide = wide(); return o; })()`));
await shot("desktop-event-plan");

if (shots) {   // the panel as it is now, for comparison
  for (const [w, h, name] of [[1440, 900, "desktop-before"], [390, 844, "phone-before"]]) {
    await open(w, h, "dark", "#today");
    await run(`(async () => { ${HELP} ${pick} await click('#list .event a'); const p = $('.ev-panel'); if (${w} < 600) p.scrollTop = 9999; })()`);
    await shot(name);
  }
}

// From a neighborhood, computer
await open(1440, 1080, "dark", "#neighborhood");
out.hood = await run(`(async () => { ${HELP} const o = { stops: stops(), legs: all('.np-leg').filter(e => e.offsetParent).length }; await click('[data-np="swap"]'); o.swaps = all('[data-np="put"]').length;
  await click('[data-np="swap"]'); o.wide = wide(); return o; })()`);
await shot("desktop", false);
await open(1440, 1080, "light", "#neighborhood");
await shot("desktop-light", false);

// Phone
await open(390, 844, "dark", "#neighborhood");
out.phone = { wide: await run("document.documentElement.scrollWidth - innerWidth"), small: await run(`[...document.querySelectorAll('#neighborhood button, #neighborhood select, #neighborhood .np-btn')].filter(e => e.offsetParent && e.getBoundingClientRect().height < 43).length`) };
await shot("phone-neighborhood", true);
await open(390, 844, "dark");
await run(`(async () => { ${HELP} ${pick} await click('#list .event a'); await click('.ev-night-btn'); $('.ev-panel').scrollTop = $('.ev-night').offsetTop - 20; })()`);
await shot("phone");
await run(`(async () => { ${HELP} await click('[data-np="append"]'); $('.ev-panel').scrollTop = $('.ev-night').offsetTop - 20; })()`);
await shot("phone-plan");
out.phone.panelWide = await run("(() => { const p = document.querySelector('.ev-panel'); return p.scrollWidth - p.clientWidth; })()");
done({ ...out, pageErrors });
