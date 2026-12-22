import assert from "node:assert/strict";
import test from "node:test";
import { handleApi, isId, newId, preview } from "./api.js";
import { fakeEnv } from "./fake.js";
import { cleanList, DAY, MAX_EVENTS, MAX_VOTERS } from "./poll.js";

const SITE = "https://www.nycfunevents.com", now = Math.floor(Date.now() / 1000);
const LIST = { n: "Sam", e: [["Late set", now + 2 * DAY, "Bar B", "https://b.example/1", 0], ["Early set", now + DAY, "Bar A", "https://a.example/1", 0], ["Market", now + DAY + 60, "", "javascript:alert(1)", 1]] };
const key = n => String(n).padStart(32, "0");
const start = () => {
  const env = fakeEnv(SITE);
  const call = async (method, path = "", body, headers = {}) => {
    const r = await handleApi(new Request(SITE + "/api/poll" + path, { method, headers: { Origin: SITE, ...headers }, body: body === undefined ? undefined : JSON.stringify(body) }), env);
    return { status: r.status, ...(await r.json()) };
  };
  const vote = (id, who, name, picks) => call("PUT", `/${id}/vote`, { name, picks }, { "X-Voter": key(who) });
  return { env, call, vote };
};

test("friends vote, change their minds and see each other", async () => {
  const { call, vote } = start();
  const { id, key: owner, status } = await call("POST", "", LIST);
  assert.equal(status, 201);
  assert.ok(isId(id));
  await vote(id, 1, "Mia", [0, 1]);
  await vote(id, 1, "Mia", [0, 1]);            // the same phone sending again is still one vote
  const mine = await vote(id, 1, "", [1]);     // and it can change its picks
  assert.equal(mine.me, 1);
  await vote(id, 2, "Dev", [1, 1, 7, -1, "0"]);
  const seen = await call("GET", "/" + id);
  assert.deepEqual(seen.voters, [{ i: 1, name: "Mia", picks: [1] }, { i: 2, name: "Dev", picks: [1] }]);
  assert.deepEqual(seen.e.map(r => r[0]), ["Early set", "Market", "Late set"]);
  assert.equal(seen.e[1][3], "");              // only web links are kept
  assert.equal(seen.owner, false);
  assert.equal((await call("GET", "/" + id, undefined, { "X-Owner": owner })).owner, true);
  await call("DELETE", `/${id}/vote`, undefined, { "X-Voter": key(1) });
  assert.deepEqual((await call("GET", "/" + id)).voters.map(v => v.name), ["Dev"]);
});

test("votes sent at the same moment all count", async () => {
  const { call, vote } = start();
  const { id } = await call("POST", "", LIST);
  await Promise.all(Array.from({ length: 20 }, (_, n) => vote(id, n + 1, "Friend " + n, [n % 3])));
  const { voters } = await call("GET", "/" + id);
  assert.equal(voters.length, 20);
  assert.equal(new Set(voters.map(v => v.i)).size, 20);
});

test("a second Mia can't pass for the first", async () => {
  const { call, vote } = start();
  const { id } = await call("POST", "", LIST);
  await vote(id, 1, "Mia", [0]);
  await vote(id, 2, " mia\u202e ", [1]);
  assert.deepEqual((await call("GET", "/" + id)).voters.map(v => v.name), ["Mia", "mia 2"]);
});

test("only the owner can close, remove or delete", async () => {
  const { call, vote, env } = start();
  const { id, key: owner } = await call("POST", "", LIST), own = { "X-Owner": owner };
  await vote(id, 1, "Mia", [0]);
  await vote(id, 2, "Stranger", [0, 1, 2]);
  for (const [method, path, body] of [["POST", "/close", { closed: true }], ["DELETE", "/voters/2"], ["DELETE", ""]])
    assert.equal((await call(method, "/" + id + path, body, { "X-Owner": key(9) })).status, 403);
  await call("DELETE", `/${id}/voters/2`, undefined, own);
  assert.equal((await vote(id, 2, "Stranger", [0])).status, 403);
  await call("POST", `/${id}/close`, { closed: true }, own);
  assert.equal((await vote(id, 3, "Late", [0])).error, "closed");
  assert.deepEqual((await call("GET", "/" + id)).voters.map(v => v.name), ["Mia"]);
  await call("DELETE", "/" + id, undefined, own);
  assert.equal((await call("GET", "/" + id)).status, 404);
  assert.equal(env.polls.get(id).storage.data.size, 0);
});

test("limits, and what is stored", async () => {
  const { call, vote, env } = start();
  const { id, key: owner } = await call("POST", "", LIST);
  assert.equal((await vote(id, 1, "  ", [0])).error, "name");
  for (let n = 1; n <= MAX_VOTERS; n++) await vote(id, n, "F" + n, [0]);
  assert.equal((await vote(id, 99, "One more", [0])).error, "full");
  assert.equal((await vote(id, 1, "", [1])).status, 200);   // those already in can still change
  const store = env.polls.get(id).storage, all = JSON.stringify([...store.data]);
  assert.ok(!all.includes(owner) && !all.includes(key(1)));   // hashes only
  assert.equal(store.alarm, (now + 3 * DAY) * 1000);          // a day after the last event
  await env.polls.get(id).end();
  assert.equal((await call("GET", "/" + id)).status, 404);
  assert.equal(cleanList({ e: Array.from({ length: 60 }, () => ["x", now + 9]) }, now).e.length, MAX_EVENTS);
  assert.deepEqual(cleanList({ e: [["old", now - 2 * DAY], ["", now], ["no time"], "junk"] }, now).e, []);
});

test("other sites, floods and junk are refused", async () => {
  const { call, env } = start();
  assert.equal((await call("POST", "", LIST, { Origin: "https://evil.example" })).status, 403);
  assert.equal((await call("POST", "", { n: "x", e: [] })).status, 400);
  assert.equal((await call("GET", "/nope")).status, 404);
  assert.equal((await call("GET", "/" + newId())).status, 404);
  env.NEW_POLLS = { limit: async () => ({ success: false }) };
  assert.equal((await call("POST", "", LIST)).status, 429);
});

test("the group chat preview", () => {
  const fri = Date.UTC(2026, 11, 26, 1) / 1000;   // Fri Dec 25, 8 PM in New York
  assert.deepEqual(preview({ n: "Sam", e: [["a", fri], ["b", fri + DAY]] }),
    { title: "Sam's weekend: which would you go to?", description: "2 events, Fri, Dec 25 to Sat, Dec 26. Tap a thumbs up on your favorites." });
});
