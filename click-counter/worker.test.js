import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import test from "node:test";
import worker, { isOurWorkflow, nyDay, siteOf, totalsFor } from "./worker.js";

// D1's prepare/bind/batch on top of Node's own SQLite, so the real SQL runs.
function fakeD1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("./schema.sql", import.meta.url), "utf8"));
  const prepare = sql => ({ sql, args: [], bind(...args) { return { sql, args }; } });
  return { db, prepare, batch: async list => list.map(({ sql, args }) => {
    const st = db.prepare(sql.replace(/\?(\d)/g, "?$1"));
    return /^SELECT/.test(sql) ? { results: st.all(...args) } : st.run(...args);
  }) };
}
const click = (body, headers = {}, host = "nycfunevents.com") => new Request(`https://${host}/api/tally`, {
  method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
  headers: { Origin: `https://${host}`, "User-Agent": "Mozilla/5.0 (iPhone)", "CF-Connecting-IP": "203.0.113.9", ...headers },
});
const LINK = { k: "link", e: "jazz-night-smalls-abc123", p: "comedy", h: "eventbrite.com" };
const rows = env => env.DB.db.prepare("SELECT site, kind, name, n FROM totals ORDER BY kind, name").all().map(r => Object.values(r).join(" "));

test("a click adds one to each total and stores nothing about the visitor", async () => {
  const env = { DB: fakeD1() };
  for (let i = 0; i < 2; i++) assert.equal((await worker.fetch(click(LINK), env)).status, 204);
  await worker.fetch(click({ k: "open", e: "jazz-night-smalls-abc123", p: "home" }, {}, "www.wickedbostonevents.com"), env);
  assert.deepEqual(rows(env), ["nyc link jazz-night-smalls-abc123 2", "nyc link_host eventbrite.com 2", "nyc link_page comedy 2",
    "boston open jazz-night-smalls-abc123 1", "boston open_page home 1"]);
  const all = JSON.stringify(env.DB.db.prepare("SELECT * FROM totals").all());
  assert.ok(!all.includes("203.0.113.9") && !all.includes("Mozilla"));
  assert.equal(env.DB.db.prepare("SELECT DISTINCT day FROM totals").get().day, nyDay());
});

test("bots, other sites, floods and junk add nothing", async () => {
  const env = { DB: fakeD1() };
  await worker.fetch(click(LINK, { "User-Agent": "Googlebot/2.1" }), env);
  await worker.fetch(click(LINK, { Origin: "https://evil.example" }), env);
  await worker.fetch(click(LINK, { Origin: "null" }), env);
  await worker.fetch(click(LINK), { ...env, TALLY_RATE: { limit: async () => ({ success: false }) } });
  await worker.fetch(click("not json"), env);
  await worker.fetch(click({ ...LINK, e: "<b>hi</b>" }), env);
  await worker.fetch(click({ ...LINK, e: "a".repeat(121) }), env);
  await worker.fetch(click({ ...LINK, k: "other" }), env);
  assert.deepEqual(rows(env), []);
  assert.deepEqual(totalsFor({ ...LINK, h: "x y" }).map(r => r[0]), ["link", "link_page"]);
});

test("a page view counts the page, and a visit from outside counts its source and device", async () => {
  const env = { DB: fakeD1() };
  await worker.fetch(click({ k: "view", e: "reddit", p: "home", d: "phone" }), env);
  await worker.fetch(click({ k: "view", e: "internal", p: "comedy", d: "phone" }), env);
  await worker.fetch(click({ k: "view", e: "facebook.com", p: "home", d: "phone" }), env);    // not a source group
  await worker.fetch(click({ k: "view", e: "direct", p: "home", d: "tablet" }), env);          // not a device
  await worker.fetch(click({ k: "view", e: "direct", p: "home", d: "phone" }, { "User-Agent": "HeadlessChrome" }), env);
  assert.deepEqual(rows(env), ["nyc view_page comedy 1", "nyc view_page home 1", "nyc visit_device phone 1", "nyc visit_source reddit 1"]);
});

test("days turn over at midnight in New York", () => {
  assert.equal(nyDay(new Date("2026-12-22T04:59:00Z")), "2026-12-21");
  assert.equal(nyDay(new Date("2026-12-22T05:01:00Z")), "2026-12-22");
  assert.equal(siteOf("mcp.nycfunevents.com"), "");
});

const b64 = v => Buffer.from(typeof v === "string" ? v : JSON.stringify(v)).toString("base64url");
async function signer() {
  const rsa = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]) };
  const pair = await crypto.subtle.generateKey(rsa, true, ["sign", "verify"]);
  const jwk = { ...await crypto.subtle.exportKey("jwk", pair.publicKey), kid: "k1" };
  const now = Math.floor(Date.now() / 1000);
  const good = { iss: "https://token.actions.githubusercontent.com", aud: "event-tally", repository: "BehlV10/event-stats", nbf: now - 5, exp: now + 300 };
  const sign = async (claims, alg = "RS256") => {
    const body = `${b64({ alg, kid: "k1" })}.${b64({ ...good, ...claims })}`;
    return `Bearer ${body}.${Buffer.from(await crypto.subtle.sign(rsa.name, pair.privateKey, new TextEncoder().encode(body))).toString("base64url")}`;
  };
  return { sign, keys: async () => [jwk], jwk, now };
}

test("only this repo's own workflow can read the totals", async t => {
  const { sign, keys, now, jwk } = await signer(), ok = auth => isOurWorkflow(auth, Date.now(), keys);
  assert.equal(await ok(await sign({})), true);
  assert.equal(await ok(await sign({ repository: "BehlV10/nyc_events" })), false);
  assert.equal(await ok(await sign({ aud: "other" })), false);
  assert.equal(await ok(await sign({ exp: now - 10 })), false);
  assert.equal(await ok(await sign({ exp: undefined })), false);
  assert.equal(await ok(await sign({}, "none")), false);
  const parts = (await sign({ repository: "someone/x" })).split("."), mine = (await sign({})).split(".");
  assert.equal(await ok([mine[0], mine[1], parts[2]].join(".")), false);
  assert.equal(await ok(null), false);

  const env = { DB: fakeD1() };
  await worker.fetch(click(LINK), env);
  const get = auth => worker.fetch(new Request("https://nycfunevents.com/api/tally?days=7", { headers: auth ? { Authorization: auth } : {} }), env);
  assert.equal((await get()).status, 404);
  t.mock.method(globalThis, "fetch", async () => Response.json({ keys: [jwk] }));
  const r = await (await get(await sign({}))).json();
  assert.deepEqual(r.daily, [{ day: nyDay(), site: "nyc", kind: "link", n: 1 }]);
  assert.deepEqual(r.top.map(x => `${x.kind} ${x.name} ${x.n}`), ["link jazz-night-smalls-abc123 1", "link_host eventbrite.com 1", "link_page comedy 1"]);
});
