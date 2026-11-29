import { test } from "node:test";
import assert from "node:assert/strict";
import worker, { resolveDates, minPrice, TOOLS } from "./worker.js";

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
      ev("a1", "Late Show", `${today}T21:30:00-05:00`),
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
