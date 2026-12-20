// The worker starts community-event.yml with the submission and never claims success it didn't get.
import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "../worker.js";

const ORIGIN = "https://www.nycfunevents.com";
const ENV = { GITHUB_TOKEN: "t", GITHUB_REPO: "BehlV10/nyc_events", ALLOWED_ORIGINS: `${ORIGIN},https://nycfunevents.com` };

async function submit(body, { env = ENV, origin = ORIGIN, ghStatus = 204 } = {}) {
  const real = globalThis.fetch;
  let sent = null;
  let sentUrl = null;
  globalThis.fetch = async (url, init) => {
    if (String(url).includes("api.github.com")) {
      sentUrl = String(url);
      sent = JSON.parse(init.body);
      return new Response(ghStatus === 204 ? null : "nope", { status: ghStatus });
    }
    return new Response(JSON.stringify({ success: true }), { status: 200 });
  };
  try {
    const r = await worker.fetch(new Request("https://w.example/", { method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", Origin: origin } }), env, {});
    return { status: r.status, data: await r.json(), sent, sentUrl };
  } finally {
    globalThis.fetch = real;
  }
}

const EVENT = { name: "Swing Night", venue: "Swing 46", date: "2027-01-09T19:30:00", url: "https://swing46.nyc",
  category: "dance", price: "$15", city: "manhattan", address: "349 W 46th St", description: "<b>Live</b> band.",
  _is_community: true, submitted_at: "2026-12-20T05:00:00Z" };

test("an event starts the community workflow with a cleaned payload", async () => {
  const { status, data, sent, sentUrl } = await submit(EVENT);
  assert.equal(status, 200);
  assert.equal(data.success, true);
  assert.match(sentUrl, /repos\/BehlV10\/nyc_events\/actions\/workflows\/community-event\.yml\/dispatches$/);
  assert.equal(sent.ref, "main");
  assert.equal(sent.inputs.submission_type, "event");
  const payload = JSON.parse(sent.inputs.payload_json);
  assert.equal(payload.name, "Swing Night");
  assert.equal(payload.description, "Live band.");
  assert.equal(payload.date, "2027-01-09T19:30:00");
  assert.ok(!("_is_community" in payload));
});

test("a venue suggestion goes as a venue", async () => {
  const { status, sent } = await submit({ type: "suggest_venue", name: "New Room", url: "https://new.example", city: "brooklyn" });
  assert.equal(status, 200);
  assert.equal(sent.inputs.submission_type, "venue");
  assert.equal(JSON.parse(sent.inputs.payload_json).city, "brooklyn");
});

test("without a GitHub token it says submissions aren't open", async () => {
  const { status, data, sent } = await submit(EVENT, { env: { ...ENV, GITHUB_TOKEN: "" } });
  assert.equal(status, 503);
  assert.equal(data.success, false);
  assert.equal(sent, null);
});

test("a GitHub failure is reported, not hidden", async () => {
  const { status, data } = await submit(EVENT, { ghStatus: 401 });
  assert.equal(status, 502);
  assert.equal(data.success, false);
});

test("bad fields are refused before anything is sent", async () => {
  for (const bad of [{ ...EVENT, name: "x" }, { ...EVENT, venue: "" }, { ...EVENT, date: "soon" }, { ...EVENT, url: "javascript:alert(1)" }]) {
    const { status, sent } = await submit(bad);
    assert.equal(status, 400);
    assert.equal(sent, null);
  }
});

test("other sites and the honeypot are refused quietly", async () => {
  assert.equal((await submit(EVENT, { origin: "https://evil.example" })).status, 403);
  const hp = await submit({ ...EVENT, _hp_company: "bot" });
  assert.equal(hp.status, 200);
  assert.equal(hp.sent, null);
});

test("the daily cap stops a flood", async () => {
  const store = new Map();
  const kv = { get: async (k) => store.get(k) ?? null, put: async (k, v) => { store.set(k, v); } };
  const env = { ...ENV, SUBMISSION_LIMITS: kv, DAILY_LIMIT_PER_IP: "2" };
  assert.equal((await submit(EVENT, { env })).status, 200);
  assert.equal((await submit(EVENT, { env })).status, 200);
  assert.equal((await submit(EVENT, { env })).status, 429);
});
