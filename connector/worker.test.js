import { test } from "node:test";
import assert from "node:assert/strict";
import worker, { resolveDates, minPrice, TOOLS, clearCache } from "./worker.js";

// A Saturday afternoon in New York: 2099-11-28 is a Saturday.
const SAT = new Date("2099-11-28T17:00:00Z");
const day = (date, events) => JSON.stringify({ city: "nyc", date, count: events.length, events });
const ev = (id, title, start, extra = {}) => ({ id, title, start, venue: "Caveat", area: "manhattan", neighborhood: "Lower East Side",
  lat: 40.7203, lng: -73.9844, price: "$15", free: false, category: "comedy", url: `https://x/${id}`, source: "Caveat (own calendar)", ...extra });

function env(now) {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);
  const plus = (n) => { const d = new Date(`${today}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  const store = {
    "nyc:index": JSON.stringify({ city: "nyc", first_day: today, last_day: plus(20), categories: { comedy: 3, music: 1 }, areas: { manhattan: 3, brooklyn: 1 } }),
    [`nyc:day:${today}`]: day(today, [
      ev("a1", "Late Show", `${today}T21:30:00-05:00`, { venue_slug: "caveat", neighborhoods: ["Lower East Side"] }),
      ev("a2", "Free Jazz Brunch", `${today}T11:00:00-05:00`, { free: true, price: "Free", category: "music", area: "brooklyn", neighborhood: "Williamsburg", lat: 40.714, lng: -73.961, venue: "Pete's" }),
    ]),
    [`nyc:day:${plus(1)}`]: day(plus(1), [ev("b1", "Sunday Standup", `${plus(1)}T19:00:00-05:00`, { price: "$25–$40" })]),
  };
  return { EVENTS: { get: async (k) => store[k] ?? null } };
}

async function rpc(e, body) {
  const res = await worker.fetch(new Request("https://mcp.test/mcp", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }), e);
  return { status: res.status, body: res.status === 202 ? null : await res.json() };
}

test("resolveDates handles relative words in New York time", () => {
  assert.deepEqual(resolveDates({ when: "today" }, SAT), { from: "2099-11-28", to: "2099-11-28", tonight: false });
  assert.deepEqual(resolveDates({ when: "this weekend" }, SAT), { from: "2099-11-28", to: "2099-11-29", tonight: false });
  assert.deepEqual(resolveDates({ when: "tomorrow" }, SAT), { from: "2099-11-29", to: "2099-11-29", tonight: false });
  assert.deepEqual(resolveDates({ when: "wednesday" }, SAT), { from: "2099-12-02", to: "2099-12-02", tonight: false });
  const wk = resolveDates({ when: "this weekend" }, new Date("2099-11-25T17:00:00Z")); // Wednesday
  assert.deepEqual([wk.from, wk.to], ["2099-11-27", "2099-11-29"]);
  const capped = resolveDates({ start_date: "2099-11-28", end_date: "2099-12-31" }, SAT);
  assert.equal(capped.to, "2099-12-11"); // 14 days max
});

test("resolveDates uses the city's own time zone", () => {
  const late = new Date("2099-11-29T06:00:00Z");   // Sat 10 PM in San Francisco, Sun 1 AM in New York
  assert.equal(resolveDates({ when: "today" }, late).from, "2099-11-29");
  assert.equal(resolveDates({ when: "today" }, late, "America/Los_Angeles").from, "2099-11-28");
  assert.deepEqual(resolveDates({ when: "this weekend" }, late, "America/Los_Angeles"), { from: "2099-11-28", to: "2099-11-29", tonight: false });
});

test("minPrice", () => {
  assert.equal(minPrice({ price: "$25–$45" }), 25);
  assert.equal(minPrice({ free: true }), 0);
  assert.equal(minPrice({ price: null }), null);
});

test("initialize, notifications and tools/list", async () => {
  const e = env(new Date());
  const init = await rpc(e, { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } } });
  assert.equal(init.body.result.protocolVersion, "2025-06-18");
  assert.ok(init.body.result.capabilities.tools);
  const note = await rpc(e, { jsonrpc: "2.0", method: "notifications/initialized" });
  assert.equal(note.status, 202);
  const list = await rpc(e, { jsonrpc: "2.0", id: 2, method: "tools/list" });
  assert.deepEqual(list.body.result.tools.map((t) => t.name), TOOLS.map((t) => t.name));
  assert.ok(list.body.result.tools.every((t) => t.annotations.readOnlyHint && t.inputSchema.type === "object"));
});

test("search_events filters and links back", async () => {
  const e = env(new Date());
  const call = (args) => rpc(e, { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "search_events", arguments: { city: "nyc", ...args } } });
  const all = (await call({ when: "next 2 days" })).body.result;
  assert.ok(all.structuredContent.count >= 1);
  const free = (await call({ when: "next 2 days", free_only: true })).body.result.structuredContent;
  assert.ok(free.events.every((x) => x.free));
  const cheap = (await call({ when: "next 2 days", max_price: 20, category: "comedy" })).body.result.structuredContent;
  assert.ok(cheap.events.every((x) => x.category === "comedy" && x.price !== "$25–$40"));
  const bk = (await call({ when: "next 2 days", area: "Brooklyn" })).body.result.structuredContent;
  assert.ok(bk.events.every((x) => x.area === "brooklyn"));
  const q = (await call({ when: "next 2 days", query: "standup" })).body.result;
  assert.match(q.content[0].text, /nycfunevents\.com/);
});

test("a name is found with or without its spaces", async () => {
  const e = env(new Date());
  const titles = async (query) => (await rpc(e, { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "search_events", arguments: { city: "nyc", when: "next 2 days", query } } })).body.result.structuredContent.events.map((x) => x.title);
  assert.deepEqual(await titles("sundaystandup"), ["Sunday Standup"]);
  assert.deepEqual(await titles("stand up sunday"), ["Sunday Standup"]);
  assert.deepEqual(await titles("sundayscaries"), []);
});

test("events_near sorts by distance from a named neighborhood", async () => {
  const e = env(new Date());
  const r = (await rpc(e, { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "events_near", arguments: { city: "nyc", near: "Lower East Side", radius_miles: 5, when: "next 2 days" } } })).body.result;
  const d = r.structuredContent.events.map((x) => x.distance_miles);
  assert.deepEqual(d, [...d].sort((a, b) => a - b));
});

test("errors: bad city is a tool error, unknown method is a JSON-RPC error", async () => {
  const e = env(new Date());
  const bad = (await rpc(e, { jsonrpc: "2.0", id: 5, method: "tools/call", params: { name: "search_events", arguments: { city: "la" } } })).body.result;
  assert.equal(bad.isError, true);
  const nf = (await rpc(e, { jsonrpc: "2.0", id: 6, method: "nope" })).body;
  assert.equal(nf.error.code, -32601);
  const missing = (await rpc(e, { jsonrpc: "2.0", id: 7, method: "tools/call", params: { name: "get_event", arguments: { city: "nyc", id: "zzz" } } })).body.result;
  assert.equal(missing.isError, true);
});

test("REST day files for non-MCP clients", async () => {
  const e = env(new Date());
  const idx = await worker.fetch(new Request("https://mcp.test/v1/nyc/index.json"), e);
  assert.equal(idx.status, 200);
  assert.equal((await idx.json()).city, "nyc");
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());
  const d = await worker.fetch(new Request(`https://mcp.test/v1/nyc/days/${today}.json`), e);
  assert.equal((await d.json()).events.length, 2);
  assert.equal((await worker.fetch(new Request("https://mcp.test/v1/la/index.json"), e)).status, 404);
});

test("directory review: every tool has a title and explicit read-only annotations", () => {
  for (const t of TOOLS) {
    assert.ok(t.title && t.description, t.name);
    assert.deepEqual(t.annotations, { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }, t.name);
  }
});

test("OpenAI domain check serves the token as plain text, 404 when unset", async () => {
  const path = "https://mcp.test/.well-known/openai-apps-challenge";
  assert.equal((await worker.fetch(new Request(path), env(new Date()))).status, 404);
  const res = await worker.fetch(new Request(path), { ...env(new Date()), OPENAI_APPS_CHALLENGE: "tok123\n" });
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Content-Type"), /^text\/plain/);
  assert.equal(await res.text(), "tok123");
});

// ---------- MCP 2026-07-28 + skills ----------
import { createHash } from "node:crypto";
import { SKILLS } from "./skills.js";

const META = { "io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": { name: "t", version: "1" }, "io.modelcontextprotocol/clientCapabilities": {} };
async function modern(e, method, params = {}, headers = {}) {
  const res = await worker.fetch(new Request("https://mcp.test/mcp", { method: "POST",
    headers: { "Content-Type": "application/json", "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method, ...headers },
    body: JSON.stringify({ jsonrpc: "2.0", id: 7, method, params: { ...params, _meta: META } }) }), e);
  return { status: res.status, body: res.status === 202 ? null : await res.json() };
}

test("server/discover declares tools, resources and the skills extension", async () => {
  const { status, body } = await modern(env(new Date()), "server/discover");
  assert.equal(status, 200);
  const r = body.result;
  assert.equal(r.resultType, "complete");
  assert.ok(r.supportedVersions.includes("2026-07-28") && r.supportedVersions.includes("2025-06-18"));
  assert.deepEqual(r.capabilities.extensions, { "io.modelcontextprotocol/skills": {} });
  assert.ok(r.capabilities.tools && r.capabilities.resources);
  assert.equal(r._meta["io.modelcontextprotocol/serverInfo"].name, "nyc-boston-events");
  assert.ok(r.ttlMs > 0 && r.cacheScope === "public");
});

test("modern tools/list and tools/call carry resultType; list results are cacheable", async () => {
  const e = env(new Date());
  const list = (await modern(e, "tools/list")).body.result;
  assert.equal(list.resultType, "complete");
  assert.ok(list.ttlMs > 0);
  assert.equal(list.tools.length, TOOLS.length);
  const call = await modern(e, "tools/call", { name: "list_areas", arguments: { city: "nyc" } }, { "Mcp-Name": "list_areas" });
  assert.equal(call.body.result.resultType, "complete");
  assert.ok(call.body.result.content[0].text.includes("manhattan"));
  assert.equal(call.body.result.ttlMs, undefined);
  const bad = await modern(e, "tools/call", { name: "search_events", arguments: { city: "la" } }, { "Mcp-Name": "search_events" });
  assert.equal(bad.body.result.isError, true);
});

test("skills/list and skills/get describe events-concierge with a correct digest", async () => {
  const e = env(new Date());
  const text = SKILLS["events-concierge"];
  const digest = "sha256:" + createHash("sha256").update(text, "utf8").digest("hex");
  const { body } = await modern(e, "skills/list");
  assert.equal(body.result.resultType, "complete");
  const [skill] = body.result.skills;
  assert.equal(skill.uri, "skill://events-concierge/SKILL.md");
  assert.equal(skill.frontmatter.name, "events-concierge");
  assert.ok(skill.frontmatter.description.length > 50);
  assert.deepEqual(skill.resources, [{ uri: skill.uri, digest, size: Buffer.byteLength(text, "utf8") }]);
  const got = await modern(e, "skills/get", { uri: skill.uri });
  assert.deepEqual(got.body.result.skill, skill);
  const missing = await modern(e, "skills/get", { uri: "skill://nope/SKILL.md" });
  assert.equal(missing.body.error.code, -32602);
});

test("the skill's SKILL.md is readable as a resource and starts with frontmatter", async () => {
  const e = env(new Date());
  const list = (await modern(e, "resources/list")).body.result.resources;
  assert.deepEqual(list.map((r) => r.uri), ["skill://events-concierge/SKILL.md"]);
  const read = await modern(e, "resources/read", { uri: list[0].uri }, { "Mcp-Name": list[0].uri });
  const [c] = read.body.result.contents;
  assert.equal(c.mimeType, "text/markdown");
  assert.match(c.text, /^---\nname: events-concierge\ndescription: .+\n---\n/);
  assert.equal((await modern(e, "resources/read", { uri: "skill://x/SKILL.md" }, { "Mcp-Name": "skill://x/SKILL.md" })).body.error.code, -32602);
});

test("skill guidance only names real tools and parameters", () => {
  const text = SKILLS["events-concierge"];
  for (const t of ["search_events", "events_near", "get_event", "list_categories", "list_areas"]) assert.ok(text.includes(t), t);
  const params = new Set(TOOLS.flatMap((t) => Object.keys(t.inputSchema.properties)));
  for (const p of ["city", "when", "area", "neighborhood", "after_hour", "start_date", "end_date", "category", "free_only", "max_price", "query", "near", "lat", "lng", "id"]) {
    assert.ok(params.has(p), `skill mentions unknown parameter ${p}`);
  }
});

test("modern errors: unsupported version, header mismatch, unknown method, notifications", async () => {
  const e = env(new Date());
  const res = await worker.fetch(new Request("https://mcp.test/mcp", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list", params: { _meta: { ...META, "io.modelcontextprotocol/protocolVersion": "2099-01-01" } } }) }), e);
  assert.equal(res.status, 400);
  const err = (await res.json()).error;
  assert.equal(err.code, -32022);
  assert.equal(err.data.requested, "2099-01-01");
  assert.ok(err.data.supported.includes("2026-07-28"));
  const mismatch = await modern(e, "tools/list", {}, { "Mcp-Method": "tools/call" });
  assert.equal(mismatch.status, 400);
  assert.equal(mismatch.body.error.code, -32020);
  const unknown = await modern(e, "ping/forever");
  assert.equal(unknown.status, 404);
  assert.equal(unknown.body.error.code, -32601);
  const note = await worker.fetch(new Request("https://mcp.test/mcp", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", method: "notifications/cancelled", params: { _meta: META } }) }), e);
  assert.equal(note.status, 202);
});

test("legacy clients are unchanged: initialize works and results have no modern fields", async () => {
  const e = env(new Date());
  const init = await rpc(e, { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } } });
  assert.equal(init.body.result.protocolVersion, "2025-06-18");
  assert.equal(init.body.result.resultType, undefined);
  const list = await rpc(e, { jsonrpc: "2.0", id: 2, method: "tools/list" });
  assert.equal(list.body.result.resultType, undefined);
  assert.equal(list.body.result.ttlMs, undefined);
});

// ---------- SF Bay Area (city "sf", Pacific time) ----------

function sfEnv(now) {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(now);
  const plus = (n) => { const d = new Date(`${today}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  const tmrw = plus(1);
  const sfEv = (id, title, extra = {}) => ({ id, title, start: `${tmrw}T19:00:00-08:00`, venue: "The Chapel", area: "sf", neighborhood: "Mission",
    lat: 37.7605, lng: -122.4212, price: "$20", free: false, category: "music", url: `https://sf.example/${id}`, source: "The Chapel (SF)", ...extra });
  const store = {
    "sf:index": JSON.stringify({ city: "sf", timezone: "America/Los_Angeles", first_day: today, last_day: plus(20), categories: { music: 3 }, areas: { sf: 2, east_bay: 1 } }),
    [`sf:day:${tmrw}`]: day(tmrw, [
      sfEv("s1", "Indie Night"),
      sfEv("s2", "Fox Theater Show", { venue: "Fox Theater (Oakland, CA)", address: "1807 Telegraph Ave, Oakland, CA", area: "east_bay", neighborhood: undefined, lat: 37.8077, lng: -122.2697 }),
      sfEv("s3", "Free Park Concert", { venue: "Stern Grove", area: "sf", neighborhood: "Sunset", free: true, price: "Free", lat: 37.7357, lng: -122.4774 }),
    ]),
  };
  return { e: { EVENTS: { get: async (k) => store[k] ?? null } }, today, tmrw };
}

const sfCall = (e, name, args) => rpc(e, { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name, arguments: args } }).then((r) => r.body.result);

test("sf: city aliases, Pacific times, SF link and region names", async () => {
  const { e, tmrw } = sfEnv(new Date());
  const r = await sfCall(e, "search_events", { city: "San Francisco", when: tmrw });
  assert.equal(r.isError, undefined);
  assert.equal(r.structuredContent.city, "sf");
  assert.equal(r.structuredContent.count, 3);
  assert.match(r.content[0].text, /SF Bay Area/);
  assert.match(r.content[0].text, /nycfunevents\.com\/sanfrancisco/);
  assert.match(r.content[0].text, /7:00\s?PM — Indie Night @ The Chapel, Mission/);   // Pacific, not 10 PM Eastern
  assert.match(r.content[0].text, /Fox Theater Show @ Fox Theater \(Oakland, CA\), East Bay/);
  for (const city of ["sf", "bay area", "SF"]) {
    assert.equal((await sfCall(e, "search_events", { city, when: tmrw })).structuredContent.count, 3, city);
  }
});

test("sf: regions and towns as area, free filter, events_near", async () => {
  const { e, tmrw } = sfEnv(new Date());
  const ids = async (args) => (await sfCall(e, "search_events", { city: "sf", when: tmrw, ...args })).structuredContent.events.map((x) => x.id);
  assert.deepEqual(await ids({ area: "East Bay" }), ["s2"]);
  assert.deepEqual(await ids({ area: "Oakland" }), ["s2"]);            // a town: matched on venue/address
  assert.deepEqual(await ids({ area: "san francisco" }), ["s1", "s3"]);
  assert.deepEqual(await ids({ neighborhood: "Mission" }), ["s1"]);
  assert.deepEqual(await ids({ free_only: true }), ["s3"]);
  const near = await sfCall(e, "events_near", { city: "sf", near: "Mission", radius_miles: 5, when: tmrw });
  assert.deepEqual(near.structuredContent.events.map((x) => x.id), ["s1", "s3"]);
  const areas = await sfCall(e, "list_areas", { city: "sf" });
  assert.match(areas.content[0].text, /SF Bay Area/);
});

test("sf: REST day files", async () => {
  const { e } = sfEnv(new Date());
  const idx = await worker.fetch(new Request("https://mcp.test/v1/sf/index.json"), e);
  assert.equal(idx.status, 200);
  assert.equal((await idx.json()).city, "sf");
});

// ---------- fixed place centres (places.js) ----------
import { placeFor, placeKey, PLACES } from "./places.js";

test("places: name forms resolve to one fixed centre; unknown or ambiguous names don't", () => {
  const mission = placeFor("sf", "Mission");
  assert.equal(mission.name, "the Mission");
  for (const n of ["the Mission", "Mission District", "Mission, SF", "mission district, San Francisco"]) assert.deepEqual(placeFor("sf", n), mission, n);
  assert.notEqual(placeFor("sf", "Mission Bay"), mission);
  assert.equal(placeFor("sf", "Fisherman's Wharf").name, "Fisherman's Wharf");
  assert.equal(placeFor("sf", "Palo Alto, CA").name, "downtown Palo Alto");
  assert.equal(placeFor("sf", "South San Francisco").name, "South San Francisco");
  assert.match(placeFor("sf", "Richmond").ambiguous, /richmond ca/);   // SF district or Richmond, CA
  assert.equal(placeFor("sf", "Richmond, CA").name, "Richmond, CA");
  assert.equal(placeFor("sf", "Narnia"), null);
  assert.equal(placeFor("nyc", "Mission"), null);       // tables are per city
  assert.equal(placeKey("Haight-Ashbury"), "haight ashbury");
});

test("places: every SF centre is inside the Bay Area", () => {
  for (const [k, p] of Object.entries(PLACES.sf)) {
    assert.ok(p.lat > 36.9 && p.lat < 38.5 && p.lng > -122.75 && p.lng < -121.5, k);
    assert.equal(placeKey(k), k, `key not normalised: ${k}`);
  }
});

test("sf: events_near uses the fixed centre, not the listings' average", async () => {
  const { e, tmrw } = sfEnv(new Date());
  // "Mission" appears in no listing's text except s1's neighborhood; the centre must still be the Mission itself
  const r = await sfCall(e, "events_near", { city: "sf", near: "Mission", radius_miles: 1, when: tmrw });
  assert.deepEqual(r.structuredContent.center, { lat: 37.7599, lng: -122.4148, label: "the Mission" });
  assert.deepEqual(r.structuredContent.events.map((x) => x.id), ["s1"]);
  const gg = await sfCall(e, "events_near", { city: "sf", near: "Golden Gate Park", radius_miles: 1, when: tmrw });
  assert.equal(gg.structuredContent.center.label, "Golden Gate Park (Music Concourse)");
  const rich = await sfCall(e, "events_near", { city: "sf", near: "Richmond", when: tmrw });
  assert.equal(rich.isError, true);
  assert.match(rich.content[0].text, /inner richmond/);
  const oak = await sfCall(e, "events_near", { city: "sf", near: "Oakland", radius_miles: 2, when: tmrw });
  assert.deepEqual(oak.structuredContent.events.map((x) => x.id), ["s2"]);
});

// ---------- make_reddit_post and neighborhood borders ----------

function hoodEnv() {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());
  const d = new Date(`${today}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + 20);   // beyond the other tests' dates: the Worker remembers day files it has read
  const on = d.toISOString().slice(0, 10);
  d.setUTCDate(d.getUTCDate() + 1);
  const next = d.toISOString().slice(0, 10);
  const CH = { area: "brooklyn", neighborhood: "Crown Heights", neighborhoods: ["Crown Heights"], category: "music" };
  const at = (date, t) => `${date}T${t}:00-05:00`;
  const store = {
    [`nyc:day:${on}`]: day(on, [
      ev("c1", "Jazz [Late] Set", at(on, "20:00"), { ...CH, venue: "Bar Bayeux, Brooklyn", neighborhood: "Prospect Lefferts Gardens", neighborhoods: ["Prospect Lefferts Gardens-Wingate", "Crown Heights"], url: "https://bar.example/a_(b)", price: "Free", free: true }),
      ev("c2", "Big Arena Show", at(on, "20:00"), { ...CH, venue: "Kings Theatre", neighborhoods: ["Flatbush"] }),
      ev("c3", "Trivia Night at The Crown Inn", at(on, "19:30"), { ...CH, venue: "The Crown Inn" }),
      ev("c4", "Holiday Trivia Special", at(on, "19:00"), { ...CH, venue: "Covenhoven", rank: 90 }),
      ev("c5", "LGBTQ+ Mental Health Support Group", at(on, "18:00"), { ...CH, venue: "Pride Center" }),
      ev("c6", "Loft Party", at(on, "22:00"), { ...CH, venue: "Loft", url: "https://www.eventbrite.com/e/loft-party-tickets-123" }),
      ev("c7", "Gone Already", at(on, "21:00"), { ...CH, sold_out: true }),
      ev("c8", "Two Night Play", at(on, "19:00"), { ...CH, venue: "Juna" }),
      ev("c9", "Two Night Play", at(on, "21:30"), { ...CH, venue: "Juna" }),
      ev("d1", "Downtown Thing", at(on, "19:00"), { area: "brooklyn", neighborhood: "Downtown Brooklyn", neighborhoods: ["Downtown Brooklyn-DUMBO-Boerum Hill"] }),
      ev("d2", "Waterfront Thing", at(on, "19:00"), { area: "brooklyn", neighborhood: "DUMBO", neighborhoods: ["Downtown Brooklyn-DUMBO-Boerum Hill"] }),
      ev("p1", "Garden Walk", at(on, "11:00"), { area: "brooklyn", neighborhood: "Prospect Heights", neighborhoods: ["Prospect Heights & Prospect Park"] }),
    ]),
    [`nyc:day:${next}`]: day(next, [ev("c10", "Two Night Play", at(next, "19:00"), { ...CH, venue: "Juna" })]),
  };
  return { env: { on, next, EVENTS: { get: async (k) => store[k] ?? null } } };
}
const callOn = async (e, name, args) => (await rpc(e, { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name, arguments: { city: "nyc", start_date: e.on, end_date: e.next, ...args } } })).body.result;

test("search_events finds a border venue from both neighborhoods, but not a whole compound area", async () => {
  const { env: e } = hoodEnv();
  const titles = async (neighborhood) => (await callOn(e, "search_events", { neighborhood })).structuredContent.events.map((x) => x.title);
  assert.ok((await titles("Crown Heights")).includes("Jazz [Late] Set"));
  assert.ok((await titles("Prospect Lefferts Gardens")).includes("Jazz [Late] Set"));
  assert.deepEqual(await titles("DUMBO"), ["Waterfront Thing"]);
  assert.deepEqual(await titles("Prospect Park"), ["Garden Walk"]);
});

test("make_reddit_post writes the post and says what it left out", async () => {
  const { env: e } = hoodEnv();
  const r = await callOn(e, "make_reddit_post", { neighborhood: "crown heights" });
  const { markdown, title, left_out, count } = r.structuredContent;
  assert.match(title, /^Things to do in Crown Heights: \w{3} \w{3} \d+ – \w{3} \w{3} \d+, \d{4}$/);
  assert.match(markdown, /\(https:\/\/www\.nycfunevents\.com\/neighborhoods\/crown-heights\/\)/);
  // titles can't break the Markdown, brackets in links are encoded, the address tail is gone
  assert.ok(markdown.includes("* **[Jazz \\[Late\\] Set](https://bar.example/a_%28b%29)** @ Bar Bayeux · 8PM · Free · Prospect Lefferts Gardens"), markdown);
  assert.match(markdown, /Two Night Play\]\([^)]*\)\*\* @ Juna · 7PM & 9:30PM · \$15 · also \w{3}, \w{3} \d+/);
  assert.ok(markdown.includes("Holiday Trivia Special"));
  for (const gone of ["Kings", "Crown Inn", "Support Group", "Loft Party", "Gone Already"]) assert.ok(!markdown.includes(gone), gone);
  assert.deepEqual(left_out, { routine: 2, sold_out: 1, link_not_postable: 1, excluded: 0, over_limit: 0 });
  assert.equal(count, 3);
  assert.ok(markdown.split("\n").filter((l) => l.startsWith("* ")).length === 3);
  assert.ok(r.content[0].text.startsWith("Title: ") && r.content[0].text.endsWith(markdown));
  assert.match(r.content[1].text, /Left out: 2 routine/);
  const opts = (await callOn(e, "make_reddit_post", { neighborhood: "Crown Heights", include_routine: true, include_site_link: false, exclude: ["juna"],})).structuredContent;
  assert.ok(opts.markdown.includes("Crown Inn") && !opts.markdown.includes("Juna") && !opts.markdown.includes("nycfunevents"));
  assert.equal(opts.left_out.excluded, 3);
});

test("make_reddit_post: page links, the limit keeps the strongest, and nothing found", async () => {
  const { env: e } = hoodEnv();
  const ph = (await callOn(e, "make_reddit_post", { neighborhood: "Prospect Heights" })).structuredContent;
  assert.equal(ph.place, "Prospect Heights");
  assert.match(ph.markdown.split("\n")[2], /^\*See \[all Prospect Heights events\]\(\S+\/neighborhoods\/prospect-heights\/\) on NYC Fun Events/);
  const two = (await callOn(e, "make_reddit_post", { neighborhood: "Crown Heights", limit: 2 })).structuredContent;
  assert.equal(two.count, 2);
  assert.ok(two.markdown.includes("Holiday Trivia Special") && two.left_out.over_limit === 1);   // rank 90 below
  assert.equal(two.characters, Array.from(two.markdown).length);
  assert.equal(two.max_characters, 40000);
  const none = await callOn(e, "make_reddit_post", { neighborhood: "Nowhere" });
  assert.equal(none.structuredContent.markdown, undefined);
  assert.match(none.content[0].text, /No events to post for Nowhere/);
});

test("reddit_post helpers", async () => {
  const R = await import("./reddit_post.js");
  assert.equal(R.timeLabel("00:15"), "12:15AM");
  assert.equal(R.timeLabel("12:00"), "12PM");
  assert.equal(R.venueName("1001 Bergen Street (1001 Bergen St, Brooklyn, NY 11216, USA)"), "1001 Bergen Street");
  assert.equal(R.venueName("Juna, Brooklyn"), "Juna");
  assert.equal(R.venueName("Gymnasium (in St. John's Park)"), "Gymnasium (in St. John's Park)");
  assert.equal(R.venueName("Brooklyn Bowl"), "Brooklyn Bowl");
  for (const t of ["BS Classes in Prospect Heights", "SMART Recovery", "Testing Tuesdays", "Crown Heights Saturday Morning Community Run", "Hatha Flow"]) assert.ok(R.isRoutine({ title: t }), t);
  for (const t of ["Working Class Comedy", "A Charlie Brown Christmas", "Karaoke Finals", "Midnight Run: A Screening", "Jazz Workshop"]) assert.ok(!R.isRoutine({ title: t }), t);
  assert.ok(!R.postableLink("https://co.uk/e/some-social-tickets-2004607643424?"));
  assert.ok(!R.postableLink("javascript:alert(1)"));
  assert.ok(!R.postableLink("https://calendar.google.com/calendar/ical/x/public/basic.ics"));
  assert.ok(R.postableLink("https://dice.fm/event/abc"));
  assert.ok(!R.postableLink("https://posh.vip/e/some-party"));
  assert.equal(R.defaultCount(7), 25);
  assert.equal(R.postLength("📅 ab"), 4);
  const P = (title, rank, x = {}) => ({ title, rank, venue: title, date: "2030-01-01", url: "https://v.example/", ...x });
  const order = R.rankPicks([P("Plain", 55), P("Trivia Night", 90), P("Posh Party", 99, { url: "https://posh.vip/e/x" }), P("Pick", 85), P("Unranked", undefined)]).map((p) => p.title);
  assert.deepEqual(order, ["Pick", "Plain", "Unranked", "Trivia Night", "Posh Party"]);
  // one venue's run of equal listings makes room for others
  const bar = Array.from({ length: 6 }, (_, i) => P(`Set ${i}`, 57, { venue: "Bar", date: `2030-01-0${i + 1}` }));
  assert.ok(R.rankPicks([...bar, P("Elsewhere", 55, { date: "2030-01-07" })], 5).some((p) => p.title === "Elsewhere"));
  // every day's best decent event comes first, but a day with only weak or routine ones isn't padded
  const week = [...Array.from({ length: 5 }, (_, i) => P(`Sat ${i}`, 90)), P("Tue", 45, { date: "2030-01-04" }),
    P("Weak", 20, { date: "2030-01-05" }), P("Trivia Night", 80, { date: "2030-01-06" })];
  assert.deepEqual(new Set(R.rankPicks(week, 2).map((p) => p.date)), new Set(["2030-01-01", "2030-01-04"]));
  assert.ok(R.rankPicks(week, 6).every((p) => p.title !== "Weak" && p.title !== "Trivia Night"));
  assert.ok(R.redditPost({ place: "the East Village", from: "2030-01-01", to: "2030-01-01", site: { name: "Site", url: "https://s.example/" },
    picks: [P("A", 1, { url: "https://lu.ma/abc" })] }).body.endsWith("https://luma.com/abc)**\n"));
  const top = (site) => R.redditPost({ place: "the East Village", from: "2030-01-01", to: "2030-01-01", site, picks: [P("A", 1)] }).body.split("\n")[2];
  assert.equal(top({ name: "Site", url: "https://s.example/ev/", area: "East Village" }), "*See [all East Village events](https://s.example/ev/) on Site, updated twice a day.*");
  assert.equal(top({ name: "Site", url: "https://s.example/" }), "*More events on [Site](https://s.example/), updated twice a day.*");
});

test("results link to the matching site page and to each event's venue page", async () => {
  const e2 = env(new Date());   // the Late Show (a1) is on the Caveat venue page and pinned to the Lower East Side
  const call = async (name, args) => (await rpc(e2, { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name, arguments: { city: "nyc", ...args } } })).body.result;

  const comedy = await call("search_events", { category: "comedy" });
  assert.deepEqual(comedy.structuredContent.see_all, { url: "https://www.nycfunevents.com/comedy/", label: "Comedy in NYC" });
  assert.match(comedy.content[0].text, /See all: Comedy in NYC — https:\/\/www\.nycfunevents\.com\/comedy\//);
  const late = comedy.structuredContent.events.find((x) => x.id === "a1");
  assert.equal(late.venue_page, "https://www.nycfunevents.com/venues/caveat/");
  assert.match(comedy.content[0].text, /https:\/\/x\/a1 · venue page https:\/\/www\.nycfunevents\.com\/venues\/caveat\/ \[id a1\]/);
  const two = (await call("search_events", { when: "next 2 days" })).structuredContent.events;
  assert.ok(two.filter((x) => x.id !== "a1").every((x) => !("venue_page" in x)));

  const pick = async (args) => (await call("search_events", args)).structuredContent.see_all.url;
  assert.equal(await pick({ neighborhood: "LES", category: "comedy" }), "https://www.nycfunevents.com/neighborhoods/lower-east-side/");
  assert.equal(await pick({ area: "staten island" }), "https://www.nycfunevents.com/staten-island/");
  assert.equal(await pick({ free_only: true }), "https://www.nycfunevents.com/free/");
  assert.equal(await pick({ when: "tonight" }), "https://www.nycfunevents.com/today/");
  assert.equal(await pick({ when: "this weekend" }), "https://www.nycfunevents.com/this-weekend/");
  assert.equal(await pick({ when: "next 2 days" }), "https://www.nycfunevents.com/");
  assert.equal(await pick({ category: "deals" }), "https://www.nycfunevents.com/");   // no page for it

  const near = await call("events_near", { near: "Lower East Side", radius_miles: 5 });
  assert.equal(near.structuredContent.see_all.url, "https://www.nycfunevents.com/neighborhoods/lower-east-side/");
  const none = await call("search_events", { query: "zzzz nothing" });
  assert.match(none.content[0].text, /No matching events[\s\S]*See all:/);

  const one = await call("get_event", { id: "a1" });
  assert.equal(one.structuredContent.venue_page, "https://www.nycfunevents.com/venues/caveat/");
  assert.equal(one.structuredContent.see_all.url, "https://www.nycfunevents.com/comedy/");
  assert.match(one.content[0].text, /Venue page \(everything on at Caveat\): https:\/\/www\.nycfunevents\.com\/venues\/caveat\//);
});

test("see-all pages for Boston and SF use their own hub paths; venue pages are NYC only", async () => {
  const { seeAllPage, venuePage } = await import("./worker.js");
  assert.equal(seeAllPage("boston", { category: "books" }).url, "https://www.wickedbostonevents.com/book/");
  assert.equal(seeAllPage("boston", { area: "Cambridge" }).url, "https://www.wickedbostonevents.com/cambridge/");
  assert.equal(seeAllPage("sf", { category: "music" }).url, "https://www.nycfunevents.com/sanfrancisco/live-music/");
  assert.equal(seeAllPage("sf", { area: "eastbay" }).url, "https://www.nycfunevents.com/sanfrancisco/east-bay/");
  assert.equal(seeAllPage("sf", { area: "oakland" }).url, "https://www.nycfunevents.com/sanfrancisco/");
  assert.equal(venuePage({ venue_slug: "caveat" }, "boston"), undefined);
  assert.equal(venuePage({ venue_slug: "../evil" }, "nyc"), undefined);
});

test("usage counts: tool, city and errors per day, never the arguments; written as key metadata", async () => {
  const { countUsage, flushUsage } = await import("./worker.js");
  const puts = [];
  const e = env(new Date());
  e.EVENTS.put = async (key, value, opts) => { puts.push({ key, value, opts: JSON.parse(JSON.stringify(opts)) }); };
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());
  countUsage("list_areas", "nyc");   // so the baseline flush writes today's running totals
  await flushUsage(e);
  const base = puts.find((p) => p.key.startsWith(`usage:${today}:`)).opts.metadata;
  puts.length = 0;
  await rpc(e, { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "search_events", arguments: { city: "nyc", query: "secret words" } } });
  await rpc(e, { jsonrpc: "2.0", id: 2, method: "tools/call", params: { name: "search_events", arguments: { city: "boston" } } });
  await rpc(e, { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "get_event", arguments: { city: "nyc", id: "nope" } } });
  countUsage("list_areas", "sf", false, new Date("2099-01-02T15:00:00Z"));
  await flushUsage(e);
  const mine = puts.find((p) => p.key.startsWith(`usage:${today}:`));
  assert.match(mine.key, /^usage:\d{4}-\d{2}-\d{2}:[0-9a-f-]{12}$/);
  assert.equal(mine.value, "");
  const m = mine.opts.metadata, plus = (o, k) => (o[k] || 0);
  // Totals are the isolate's running count for the day: this test's calls are what it added.
  assert.equal(plus(m.tools, "search_events") - plus(base.tools, "search_events"), 2);
  assert.equal(plus(m.tools, "get_event") - plus(base.tools, "get_event"), 1);
  assert.equal(plus(m.cities, "nyc") - plus(base.cities, "nyc"), 2);
  assert.equal(plus(m.cities, "boston") - plus(base.cities, "boston"), 1);
  assert.equal(m.errors - base.errors, 1);
  assert.deepEqual(Object.keys(m).sort(), ["cities", "errors", "tools"]);
  assert.ok(mine.opts.expirationTtl > 300 * 24 * 3600);
  assert.ok(!JSON.stringify(puts).includes("secret"));
  assert.ok(puts.some((p) => p.key.startsWith("usage:2099-01-02:")));
  puts.length = 0;
  await flushUsage(e);
  assert.equal(puts.length, 0);   // nothing new, nothing written
  e.USAGE_COUNTS = "off";
  await rpc(e, { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "list_areas", arguments: { city: "nyc" } } });
  await flushUsage(e);
  assert.equal(puts.length, 0);
});

test("search_events and events_near rank best first; sort time/distance keeps the old order", async () => {
  const { bestFirst, clearCache } = await import("./worker.js");
  clearCache();
  const now = new Date();
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);
  const later = (h) => new Date(Date.now() + h * 3600 * 1000).toISOString();
  const store = {
    [`nyc:day:${today}`]: day(today, [
      ev("w1", "Library Wreath Craft", later(1), { rank: 20, venue: "Library" }),
      ev("w2", "Weekly Trivia Night", later(2), { rank: 70, venue: "Bar" }),
      ev("w3", "Big Headliner Concert", later(3), { rank: 90, venue: "Hall", page_slug: "big-headliner-concert-hall" }),
      ev("w4", "Sold Out Show", later(4), { rank: 95, venue: "Club", sold_out: true }),
    ]),
  };
  const e = { EVENTS: { get: async (k) => store[k] ?? null } };
  const call = async (name, args) => (await rpc(e, { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name, arguments: args } })).body.result;
  const best = await call("search_events", { city: "nyc", when: "today" });
  assert.deepEqual(best.structuredContent.events.map((x) => x.id), ["w3", "w4", "w1", "w2"]);   // trivia is routine: last
  assert.equal(best.structuredContent.sort, "best");
  const byTime = await call("search_events", { city: "nyc", when: "today", sort: "time" });
  assert.deepEqual(byTime.structuredContent.events.map((x) => x.id), ["w1", "w2", "w3", "w4"]);
  const near = await call("events_near", { city: "nyc", lat: 40.7203, lng: -73.9844, when: "today" });
  assert.equal(near.structuredContent.events[0].id, "w3");
  // Ranking a big day stays bounded and keeps the strongest on top.
  const many = Array.from({ length: 3000 }, (_, i) => ({ id: `m${i}`, title: `Event ${i}`, start: later(1), venue: `V${i % 400}`, rank: i % 100 }));
  const top = bestFirst(many, "nyc", 20);
  assert.equal(top.length, 20);
  assert.ok(top.every((x) => x.rank >= 90));
});

test("results link to the site's own event page first, with the source kept", async () => {
  const now = new Date();
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);
  const start = new Date(Date.now() + 3600 * 1000).toISOString();
  for (const [city, home] of [["nyc", "https://www.nycfunevents.com/"], ["boston", "https://www.wickedbostonevents.com/"]]) {
    const store = { [`${city}:day:${today}`]: JSON.stringify({ city, date: today, events: [
      ev("p1", "With Page", start, { page_slug: "with-page-caveat" }),
      ev("p2", "No Page", start),
      ev("p3", "Bad Slug", start, { page_slug: "../evil" }),
    ] }) };
    (await import("./worker.js")).clearCache();
    const e = { EVENTS: { get: async (k) => store[k] ?? null } };
    const res = (await rpc(e, { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "search_events", arguments: { city, when: "today", sort: "time" } } })).body.result;
    const [a, b, c] = res.structuredContent.events;
    assert.equal(a.url, `${home}e/with-page-caveat/`);
    assert.equal(a.source_url, "https://x/p1");
    assert.equal(b.url, "https://x/p2");
    assert.equal(b.source_url, undefined);
    assert.equal(c.url, "https://x/p3");
    assert.match(res.content[0].text, new RegExp(`${home}e/with-page-caveat/ \\(tickets/source: https://x/p1\\)`));
    const one = (await rpc(e, { jsonrpc: "2.0", id: 2, method: "tools/call", params: { name: "get_event", arguments: { city, id: "p1" } } })).body.result;
    assert.match(one.content[0].text, /Event page: \S+\/e\/with-page-caveat\/\nTickets\/source: https:\/\/x\/p1/);
  }
});

// ---------- dance parties, genres and pages ----------

const plusDays = (n) => { const d = new Date(`${new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date())}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
function danceEnv(city = "nyc", marked = city === "nyc") {
  const d = plusDays(1);
  const mk = (id, category, extra = {}) => ev(id, `Party ${id}`, `${d}T22:00:00-05:00`, { category, venue: `Room ${id}`, ...extra });
  const events = [mk("c1", "clubbing", { dance: ["techno", "house"] }), mk("c2", "clubbing"), mk("m1", "music", { dance: ["edm"] }),
    mk("b1", "cruises", { dance: ["latin"] }), mk("u1", "party", { dance: [] }), mk("x1", "comedy")];
  const bare = events.map(({ dance, ...e }) => e);
  const store = { [`${city}:day:${d}`]: JSON.stringify({ events: marked ? events : bare }),
    [`${city}:index`]: JSON.stringify({ first_day: d, last_day: d, categories: { clubbing: 2 }, areas: {}, ...(city === "nyc" ? { dance_parties: { count: 4, genres: { edm: 1, techno: 1, afro: 0 } } } : {}) }) };
  const e = { EVENTS: { get: async (k) => store[k] ?? null } };
  return async (name, args) => { clearCache(); return (await rpc(e, { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: { city, ...args } } })).body.result; };
}
const ids = (r) => r.structuredContent.events.map((x) => x.id).sort();

test("dance parties: every marked event whatever its category, and genres", async () => {
  const call = danceEnv();
  const all = await call("search_events", { category: "Dance Parties", when: "tomorrow" });
  assert.deepEqual(ids(all), ["b1", "c1", "m1", "u1"]);
  assert.equal(all.structuredContent.see_all.url, "https://www.nycfunevents.com/dance-parties/");
  assert.deepEqual(ids(await call("search_events", { category: "clubbing", when: "tomorrow" })), ["c1", "c2"]);   // the plain category still works
  const techno = await call("search_events", { genre: "techno", when: "tomorrow" });
  assert.deepEqual(ids(techno), ["c1"]);
  assert.equal(techno.structuredContent.no_genre_listed, 1);
  assert.match(techno.content[0].text, /1 techno dance parties.*1 more dance parties here list no genre/);
  assert.deepEqual(ids(await call("search_events", { genre: "EDM", when: "tomorrow" })), ["c1", "m1"]);   // all electronic, like /edm/
  assert.deepEqual((await call("search_events", { genre: "trance", when: "tomorrow" })).structuredContent.events[0].genres, ["trance"]);
  assert.equal((await call("search_events", { genre: "polka", when: "tomorrow" })).isError, true);
  const cats = await call("list_categories", {});
  assert.equal(cats.structuredContent.counts["dance parties"], 4);
  assert.deepEqual(cats.structuredContent.dance_genres, { trance: 1, techno: 1, afrobeats: 0 });
});

test("NYC listings without marks: dance parties fall back to clubbing, a genre is refused, never '0 parties'", async () => {
  const call = danceEnv("nyc", false);
  assert.deepEqual(ids(await call("search_events", { category: "dance parties", when: "tomorrow" })), ["c1", "c2"]);
  const r = await call("search_events", { genre: "techno", when: "tomorrow" });
  assert.equal(r.isError, true);
  assert.match(r.content[0].text, /aren't marked/);
});

test("dance parties outside NYC fall back to clubbing; genre is refused there", async () => {
  const call = danceEnv("boston");
  const r = await call("search_events", { category: "dance parties", when: "tomorrow" });
  assert.deepEqual(ids(r), ["c1", "c2"]);
  assert.equal(r.structuredContent.see_all.url, "https://www.wickedbostonevents.com/dance-parties/");
  assert.equal((await call("search_events", { genre: "techno", when: "tomorrow" })).isError, true);
});

test("pages: every event once, in both orders, and none past the last", async () => {
  const d = plusDays(1);
  const events = Array.from({ length: 453 }, (_, i) => ev(`e${i}`, `Show ${i}`, `${d}T${String(17 + (i % 6)).padStart(2, "0")}:00:00-05:00`, { venue: `Room ${i % 90}`, rank: (i * 37) % 100 }));
  const e = { EVENTS: { get: async (k) => (k === `nyc:day:${d}` ? JSON.stringify({ events }) : null) } };
  const call = async (name, args) => { clearCache(); return (await rpc(e, { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: { city: "nyc", when: "tomorrow", limit: 50, ...args } } })).body.result; };
  for (const [name, extra] of [["search_events", { sort: "best" }], ["search_events", { sort: "time" }], ["search_events", { limit: 20 }], ["events_near", { near: "Lower East Side" }]]) {
    const got = [];
    let page = 1, guard = 0;
    while (page && guard++ < 40) {
      const s = (await call(name, { ...extra, page })).structuredContent;
      assert.equal(s.total, 453);
      got.push(...s.events.map((x) => x.id));
      page = s.next_page;
    }
    assert.equal(got.length, 453, name);
    assert.equal(new Set(got).size, 453, name);
  }
  const text = (await call("search_events", { page: 2 })).content[0].text;
  assert.match(text, /page 2 of 10: 51-100; for more, call again with page: 3/);
  const past = await call("search_events", { page: 11 });
  assert.equal(past.structuredContent.count, 0);
  assert.match(past.content[0].text, /there is no page 11; the last is 10/);
});
