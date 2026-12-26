// Saved lists for nycfunevents.com: the places someone follows or hides and the events they starred, kept under a
// private link so they aren't lost with the browser's data. The page side is SYNC_JS in follow_pages.py.
//
// POST /api/list with a JSON body. The key travels in the body, never in an address, so it isn't in request logs.
//   {do: "create", set, name}      a new list -> {key, view, list, name}
//   {do: "save", key, set, del, name}  changes only, so two devices don't overwrite each other -> {view, list, name}
//   {do: "open", key}              look at a list before using it: changes nothing and sets no cookie -> {view, list, name}
//   {do: "mine"}                   the list in this browser's cookie, for a browser that cleared its storage -> {key, view, list, name} or {}
//   {do: "view", id}               the view-only link: what's followed, by page name, the list's name if it has one, and nothing else -> {places, only, name}
//   {do: "delete", key, keep}      empties it. Its other devices get 410 and forget it too, or with keep, hold on to
//                                  their own copy and stop saving here.
//   {do: "forget"}                 drops this browser's cookie
// GET /api/list/<view-only id>.xml is what's coming up from a list as RSS, for a phone's widget. It reads feed/rss/<n>.json, which
// follow_pages.py writes. Unlike the calls above it's for any app, and its address is in request logs, so it takes the view-only id.
// set is {p: {...}, h: {...}, s: {...}} and del is {p: [...], h: [...], s: [...]}, as in follow_pages.py. name is what the list is called:
// left out to leave it as it is, "" for none.

const LIVE = ["https://nycfunevents.com", "https://www.nycfunevents.com"];
const STAGING = "https://staging.nyc-fun-events.pages.dev";
const BOTS = /bot|crawl|spider|slurp|preview|headless|lighthouse|python|curl|wget/i;
const KEY = /^[0-9A-Za-z]{16}$/, VIEW = /^[0-9A-Za-z]{12}$/;
const PLACE = { p: /^[vagm]:[a-z0-9-]{1,90}$/, h: /^v:[a-z0-9-]{1,90}$/ };
const ONLY = /^(?:[a-z]{1,20}|=[a-z0-9 ]{1,38})$/;
const STAR = /^\d{4}-\d\d-\d\d\|\d*\|[^]{0,400}$/;
const MAX_ITEMS = 300, MAX_NAME = 60, MAX_BYTES = 150000, MAX_NEW_PER_DAY = 5000;
const DAY = 86400, KEEP_DAYS = 365, SEEN_EVERY = 7;
const COOKIE_AGE = 400 * DAY;   // the longest browsers allow
const LETTERS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
const PARTS = ["p", "h", "s"];
// A web address in a list's name. follow_pages.py has the same one.
const ADDRESS = /:\/\/|\bwww\.|[a-z0-9]\.(?:com|net|org|info|biz|io|co|me|app|xyz|site|online|shop|store|top|club|live|link|ly|gg|tv|ru|cn|us|uk|nyc|boston)\b|[a-z0-9]\.[a-z]{2,}\//i;

export function randomId(length) {
  let id = "";
  while (id.length < length) for (const b of crypto.getRandomValues(new Uint8Array(length * 2))) if (b < 248 && id.length < length) id += LETTERS[b % 62];
  return id;
}

export async function idOf(key) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode("list:" + key)));
  return [...d].map(b => b.toString(16).padStart(2, "0")).join("");
}

const object = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};
const text = (v, max) => typeof v === "string" ? v.trim().slice(0, max) : "";
const whole = v => Number.isFinite(v) && v > 0 && v < 1e11 ? Math.floor(v) : 0;

function webLink(v) {
  try {
    const u = new URL(String(v));
    return /^https?:$/.test(u.protocol) && u.href.length <= 1000 ? u.href : "";
  } catch { return ""; }
}

// Whoever holds a link writes these, so only the expected fields are kept. null: not something we store.
export function clean(part, key, rec, now) {
  if (part === "s") {   // [title, starts, venue, link, 1 when the hour isn't known]
    if (!STAR.test(key) || !Array.isArray(rec)) return null;
    const title = text(rec[0], 300), at = whole(rec[1]);
    return title && at >= now - DAY ? [title, at, text(rec[2], 160), webLink(rec[3]), rec[4] ? 1 : 0] : null;
  }
  const r = object(rec), name = text(r.n, 120);
  if (!PLACE[part].test(key) || !name) return null;
  const out = { n: name, t: whole(r.t) };
  if (/^-?\d{1,3}\.\d{1,6},-?\d{1,3}\.\d{1,6}$/.test(r.ll)) out.ll = r.ll;
  const only = part !== "p" || !Array.isArray(r.o) ? [] : key[0] === "v" ? r.o.filter(x => typeof x === "string" && ONLY.test(x)).slice(0, 8)
    : key[0] === "m" && r.o.includes("all") ? ["all"] : [];   // a genre: everything, not just its top picks
  if (only.length) out.o = only;   // only some of what's on there
  return out;
}

// A list's name is one visitor's words that strangers read on our page: one short line, without characters that can't be seen,
// turn the text around or pile up on each other. null: it has a web address in it, so it isn't kept. The page shows it as plain text.
export function listName(v) {
  const s = String(v).slice(0, 1000).replace(/\s+/g, " ").replace(/(?![\u200c\u200d])[\p{Cc}\p{Cf}\p{Cs}\p{Co}\u115f\u1160\u3164\uffa0\u2800]/gu, "").replace(/(\p{M}{4})\p{M}+/gu, "$1");
  if (ADDRESS.test(s.normalize("NFKC"))) return null;
  const name = [...s.trim()].slice(0, MAX_NAME).join("").trim();
  return /[^\s\u200c\u200d]/.test(name) ? name : "";
}

export function change(list, set, del, now, name) {
  const out = {};
  for (const part of PARTS) out[part] = { ...object(list[part]) };
  for (const part of PARTS) {
    const gone = object(del)[part];
    if (Array.isArray(gone)) for (const k of gone) delete out[part][k];
    for (const [k, rec] of Object.entries(object(object(set)[part]))) {
      const ok = clean(part, k, rec, now);
      if (!ok) continue;
      out[part][k] = ok;
      if (part === "p") delete out.h[k];   // followed or hidden, never both
      if (part === "h") delete out.p[k];
    }
  }
  for (const [k, row] of Object.entries(out.s)) if (row[1] < now - DAY) delete out.s[k];   // a day after it started, like My Schedule
  const called = typeof name === "string" ? listName(name) : null, n = called === null ? list.n : called;
  if (n) out.n = n;
  return out;
}

const KEPT = "-";   // what's left of a deleted list: '' or this, so its other devices know what to do
const shown = ({ n = "", ...list }) => ({ list, name: n });   // a page from before lists had names expects only the parts in list
const inUse = row => row.data.startsWith("{");
const tooBig = (list, json) => PARTS.some(p => Object.keys(list[p]).length > MAX_ITEMS) || json.length > MAX_BYTES;

function cookies(key) {
  const age = key ? COOKIE_AGE : 0;
  // nyc_list can't be read by scripts. nyc_list_on only says there is one, so a page knows to ask.
  return [`nyc_list=${key}; Path=/api/list; Max-Age=${age}; Secure; HttpOnly; SameSite=Strict`,
    `nyc_list_on=${key ? 1 : ""}; Path=/; Max-Age=${age}; Secure; SameSite=Lax`];
}

async function handle(body, request, env, live, now) {
  const day = Math.floor(now / DAY), db = env.DB;
  const find = id => db.prepare("SELECT view, data, ver, seen FROM lists WHERE id = ?1").bind(id).first();

  if (body.do === "create") {
    if (env.NEW_RATE && !(await env.NEW_RATE.limit({ key: request.headers.get("CF-Connecting-IP") || "unknown" })).success) return [429];
    const list = change({}, body.set, null, now, body.name), json = JSON.stringify(list);
    if (PARTS.every(p => !Object.keys(list[p]).length)) return [400];
    if (tooBig(list, json)) return [413];
    const made = await db.prepare("INSERT INTO made (day, n) VALUES (?1, 1) ON CONFLICT (day) DO UPDATE SET n = n + 1 RETURNING n").bind(day).first();
    if (made.n > MAX_NEW_PER_DAY) return [429];
    const key = randomId(16), view = randomId(12);
    await db.prepare("INSERT INTO lists (id, view, data, ver, seen) VALUES (?1, ?2, ?3, 1, ?4)").bind(await idOf(key), view, json, day).run();
    return [200, { key, view, ...shown(list) }, live && key];
  }

  if (body.do === "open") {
    const row = typeof body.key === "string" && KEY.test(body.key) ? await find(await idOf(body.key)) : null;
    return row && inUse(row) ? [200, { view: row.view, ...shown(change(JSON.parse(row.data), null, null, now)) }] : [row ? 410 : 404];
  }

  if (body.do === "save" || body.do === "mine") {
    let key = body.key;
    if (body.do === "mine") {
      key = live ? (/(?:^|;\s*)nyc_list=([0-9A-Za-z]{16})(?:;|$)/.exec(request.headers.get("Cookie") || "") || [])[1] : "";
      if (!key) return [200, {}, live && ""];
    }
    if (typeof key !== "string" || !KEY.test(key)) return [400];
    const id = await idOf(key);
    for (let i = 0; i < 5; i++) {
      const row = await find(id);
      if (!row || !inUse(row)) return body.do === "mine" ? [200, {}, live && ""] : [row ? 410 : 404, row ? { kept: row.data === KEPT } : null, live && ""];
      const list = change(JSON.parse(row.data), body.set, body.del, now, body.name), json = JSON.stringify(list);
      const said = { view: row.view, ...shown(list) };
      if (body.do === "mine") said.key = key;
      if (json === row.data && row.seen > day - SEEN_EVERY) return [200, said, live && key];
      if (json !== row.data && tooBig(list, json)) return [413];
      const wrote = await db.prepare("UPDATE lists SET data = ?2, ver = ver + 1, seen = ?3 WHERE id = ?1 AND ver = ?4").bind(id, json, day, row.ver).run();
      if (wrote.meta.changes) return [200, said, live && key];
    }
    return [409];   // five other devices got in first; the page tries again later
  }

  if (body.do === "view") {
    if (typeof body.id !== "string" || !VIEW.test(body.id)) return [404];
    const row = await db.prepare("SELECT data FROM lists WHERE view = ?1").bind(body.id).first();
    if (!row || !inUse(row)) return [404];
    const { p, n } = JSON.parse(row.data), only = {};
    for (const k of Object.keys(p)) if (p[k].o) only[k] = p[k].o;
    return [200, { places: Object.keys(p), ...(Object.keys(only).length ? { only } : {}), ...(n ? { name: n } : {}) }];
  }

  if (body.do === "delete") {
    if (typeof body.key !== "string" || !KEY.test(body.key)) return [400];
    await db.prepare("UPDATE lists SET data = ?3, ver = ver + 1, seen = ?2 WHERE id = ?1").bind(await idOf(body.key), day, body.keep ? KEPT : "").run();
    return [200, {}, live && ""];
  }
  if (body.do === "forget") return [200, {}, live && ""];
  return [400];
}

const RSS_FILES = 256, RSS_READ = 40, RSS_DAYS = 7, RSS_ITEMS = 40, PER_PLACE = { v: 3, g: 3, m: 5, a: 5 };   // a Worker may fetch 50 files a visit on the free plan
const nyDay = at => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date(at * 1000));
const plain = s => String(s || "").normalize("NFKD").toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g, "").match(/[a-z0-9]+/g) || [];
const xml = s => String(s).replace(/[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\u{10000}-\u{10ffff}]/gu, "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

export function rssFile(key) {   // file_of() in follow_pages.py
  let h = 7;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) % 1000003;
  return h % RSS_FILES;
}

// What My Feed shows with "Top picks only": each event once, a few per place and day, nothing from hidden venues or that's over.
export function upcoming(list, rows, now) {
  const today = nyDay(now), last = nyDay(now + RSS_DAYS * DAY), P = object(list.p), H = object(list.h), cut = new Set(), seen = new Set(), out = [];
  const passes = (r, only) => !only || only.some(x => x[0] === "=" ? plain(x.slice(1)).every(w => (" " + plain(r.n).join(" ")).includes(" " + w)) : (r.g || []).includes(x));
  for (const k of Object.keys(P)) if (P[k].o && k[0] === "v") for (const r of rows[k] || []) if (!passes(r, P[k].o)) cut.add(r.i);
  for (const k of Object.keys(P).sort((a, b) => "gvma".indexOf(a[0]) - "gvma".indexOf(b[0]))) {
    const days = {};
    for (const r of rows[k] || []) {
      if (seen.has(r.i) || r.o <= now || r.d >= last || (k[0] === "m" ? !P[k].o && !r.k : !passes(r, P[k].o)) || ("va".includes(k[0]) && cut.has(r.i)) || (k[0] !== "g" && H["v:" + r.h])) continue;
      seen.add(r.i);
      (days[r.d] ||= []).push(r);
    }
    for (const day of Object.values(days)) out.push(...("am".includes(k[0]) ? day.sort((a, b) => (b.q || 0) - (a.q || 0)) : day).slice(0, PER_PLACE[k[0]]));
  }
  const day = r => r.d < today ? today : r.d;   // last night's party that's still on
  return out.sort((a, b) => day(a) < day(b) ? -1 : day(a) > day(b) ? 1 : (a.e || 0) - (b.e || 0)).slice(0, RSS_ITEMS);
}

// Readers put the newest first, so the soonest event gets the latest date. On its day an event comes again as a new item
// ("Today 8 PM"): a reader that saw it days ago would otherwise keep it far down.
export function rss(list, events, now, self) {
  const today = nyDay(now), site = LIVE[0] + "/", date = at => new Date(at * 1000).toUTCString();
  const items = events.map((r, i) => {
    const now_on = r.e && r.w && r.e <= now, soon = r.d <= today;
    const when = now_on ? "On now" : (soon ? "Today" : new Date(r.d + "T12:00:00Z").toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" })) + (r.w ? " " + r.w : "");
    return `<item><title>${xml(`${when}: ${r.n}`)}</title><link>${xml(/^https?:/.test(r.u) ? r.u : site + (r.u || ""))}</link><guid isPermaLink="false">${xml(r.i)}${soon ? "-today" : ""}</guid>`
      + `<pubDate>${date(now - i * 60)}</pubDate><description>${xml([r.v, r.p].filter(Boolean).join(" · "))}</description>${r.m ? `<media:content url="${xml(r.m)}" medium="image"/>` : ""}</item>`;
  });
  return `<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/"><channel>`
    + `<title>${xml(list.n || "My Feed")} · NYC Fun Events</title><link>${site}feed/</link><description>What's coming up from the places on this list.</description><language>en-us</language><ttl>60</ttl>`
    + `<atom:link href="${xml(self)}" rel="self" type="application/rss+xml"/>\n${items.join("\n")}\n</channel></rss>\n`;
}

async function feed(view, request, env, now) {
  const headers = { "Content-Type": "application/rss+xml; charset=utf-8", "Cache-Control": "private, max-age=900", "X-Robots-Tag": "noindex" };
  const no = status => new Response("", { status, headers: { "Cache-Control": "no-store" } });
  if (env.RATE && !(await env.RATE.limit({ key: request.headers.get("CF-Connecting-IP") || "unknown" })).success) return no(429);
  try {
    const row = await env.DB.prepare("SELECT data, seen FROM lists WHERE view = ?1").bind(view).first(), day = Math.floor(now / DAY);
    if (!row || !inUse(row)) return no(row ? 410 : 404);
    if (row.seen <= day - SEEN_EVERY) await env.DB.prepare("UPDATE lists SET seen = ?2 WHERE view = ?1").bind(view, day).run();   // a list read only by a widget is in use too
    const list = JSON.parse(row.data), keys = Object.keys(object(list.p)), files = [...new Set(keys.map(rssFile))].slice(0, RSS_READ), rows = {};
    const got = await Promise.all(files.map(async n => {
      try {
        const r = await fetch(`${LIVE[0]}/feed/rss/${n}.json`, { cf: { cacheTtl: 600, cacheEverything: true } });
        return r.ok ? await r.json() : null;
      } catch { return null; }
    }));
    if (files.length && got.every(g => !g)) return no(503);   // the app keeps what it has
    for (const g of got) for (const k of keys) if (g && Array.isArray(g[k])) rows[k] = g[k];
    return new Response(rss(list, upcoming(list, rows, now), now, request.url), { headers });
  } catch { return no(503); }
}

export default {
  async fetch(request, env, ctx, now = Math.floor(Date.now() / 1000)) {
    const asked = /^\/api\/list\/([0-9A-Za-z]{12})\.xml$/.exec(new URL(request.url).pathname);
    if (asked && request.method === "GET") return feed(asked[1], request, env, now);
    if (new URL(request.url).pathname !== "/api/list" || request.method !== "POST") return new Response("Not found", { status: 404 });
    const origin = request.headers.get("Origin"), live = LIVE.includes(origin);
    const headers = new Headers({ "Content-Type": "application/json", "Cache-Control": "no-store" });
    const answer = (status, body) => new Response(JSON.stringify(body || {}), { status, headers });
    if (!live && origin !== STAGING) return answer(403);
    if (!live) { headers.set("Access-Control-Allow-Origin", STAGING); headers.set("Vary", "Origin"); }
    if (BOTS.test(request.headers.get("User-Agent") || "bot")) return answer(403);
    if (env.RATE && !(await env.RATE.limit({ key: request.headers.get("CF-Connecting-IP") || "unknown" })).success) return answer(429);
    if (Number(request.headers.get("Content-Length") || 0) > MAX_BYTES * 2) return answer(413);
    const raw = await request.text();
    if (raw.length > MAX_BYTES * 2) return answer(413);
    let body = null;
    try { body = object(JSON.parse(raw)); } catch { return answer(400); }
    let said;
    try { said = await handle(body, request, env, live, now); } catch { return answer(503); }   // the day's free quota, or a hiccup: the page keeps its own copy
    const [status, out, key] = said;
    if (typeof key === "string") for (const c of cookies(key)) headers.append("Set-Cookie", c);
    return answer(status, out);
  },

  // Once a day: lists nobody has opened for a year
  async scheduled(event, env) {
    const day = Math.floor(Date.now() / 1000 / DAY);
    await env.DB.batch([env.DB.prepare("DELETE FROM lists WHERE seen < ?1").bind(day - KEEP_DAYS),
      env.DB.prepare("DELETE FROM made WHERE day < ?1").bind(day - 30)]);
  },
};
