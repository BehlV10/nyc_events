import test from "node:test"; import assert from "node:assert/strict"; import fs from "node:fs";
import { slim, plan, describe as say, widen, closest, matching, KINDS, HOODS, BOROUGHS } from "./match.js";
import { email } from "./render.js";

const FROM = "2026-12-25", TO = "2026-12-31";
let n = 0;
const ev = (o) => slim({ title: "Show " + ++n, start: "2026-12-26T20:00:00-05:00", time_known: true, venue: "Venue " + n, area: "brooklyn",
  neighborhood: "Bushwick", neighborhoods: ["Bushwick"], price: "Free", free: true, category: "comedy", rank: 55, url: "https://example.com/" + n, page_slug: "show-" + n, ...o });
const many = (k, o) => Array.from({ length: k }, () => ev(o));
const pick = (places, kinds, free = false) => ({ places, kinds, free });

test("a choice keeps to its place, kind and price", () => {
  const events = [ev({ title: "yes" }), ev({ area: "queens", neighborhoods: ["Astoria"] }), ev({ category: "film" }), ev({ price: "$20", free: false }), ev({ start: "2027-01-02T20:00:00-05:00" })];
  assert.deepEqual(matching(events, pick(["brooklyn"], ["comedy"], true), FROM, TO).map((e) => e.title), ["yes"]);
  assert.equal(matching(events, pick(["n:astoria"], []), FROM, TO).length, 1);
});
test("a full week sends the best 10, one line per show", () => {
  const p = plan([...many(14), ...["26", "27"].map((d) => ev({ title: "Twice", venue: "Room", rank: 99, start: `2026-12-${d}T19:00:00-05:00` }))], pick(["brooklyn"], ["comedy"]), FROM, TO);
  assert.equal(p.type, "full"); assert.equal(p.total, 15); assert.equal(p.picks.length, 10);
  assert.equal(p.picks.filter((e) => e.title === "Twice").length, 1); assert.equal(p.extra, null);
});
test("a thin week adds what's nearest, and never a paid event for free only", () => {
  const events = [ev({ title: "Only one", area: "queens", neighborhoods: ["Astoria"] }), ...many(3), ...many(9, { price: "$30", free: false })];
  const p = plan(events, pick(["queens"], ["comedy"], true), FROM, TO);
  assert.equal(p.type, "short"); assert.equal(p.extra.label, "In Brooklyn"); assert.equal(p.extra.picks.length, 3);
  assert.ok(p.extra.picks.every((e) => e.free));
  for (const w of widen(pick(["queens"], ["comedy"], true))) assert.equal(w.choice.free, true);
});
test("nothing on: no email, one note in the third week, then silence", () => {
  const events = many(4, { area: "manhattan", neighborhoods: ["Harlem"] }), c = pick(["bronx"], ["comedy"]);
  const types = []; let weeks = 0;
  for (let i = 0; i < 5; i++) { const p = plan(events, c, FROM, TO, weeks); weeks = p.emptyWeeks; types.push(p.type); }
  assert.deepEqual(types, ["skip", "skip", "note", "skip", "skip"]);
  assert.equal(email(plan(events, c, FROM, TO), c, FROM, TO), null);
  assert.match(email(plan(events, c, FROM, TO, 2), c, FROM, TO).html, /Comedy in the Bronx and Manhattan \(4 this week\)/);
});
test("open mics come last, support groups never", () => {
  const p = plan([ev({ title: "Monday Open Mic", rank: 90 }), ev({ title: "Real show" }), ev({ title: "Grief support group", category: "community" })], pick(["brooklyn"], []), FROM, TO);
  assert.deepEqual(p.picks.map((e) => e.title), ["Real show", "Monday Open Mic"]);
});
test("tours, services and sold-out shows are left out", () => {
  for (const o of [{ category: "cruises" }, { category: "services" }, { category: "dance class" }, { sold_out: true }]) assert.equal(ev(o), null);
});
test("a neighborhood inside a chosen borough isn't listed twice", () => {
  assert.deepEqual(closest([...many(2), ev({ neighborhoods: ["Park Slope"] })], pick(["n:park-slope"], ["comedy"]), FROM, TO)[0].choice.places, ["brooklyn"]);
});
test("listing text can't become markup, and every email can be stopped", () => {
  const c = pick(["brooklyn"], ["comedy"]), m = email(plan([ev({ title: "<img src=x onerror=1> & \"friends\"" })], c, FROM, TO), c, FROM, TO);
  assert.ok(!m.html.includes("<img")); assert.match(m.html, /Unsubscribe/); assert.match(m.html, /Change what you get/);
});
test("a full email stays under the size Gmail cuts", () => {
  const c = pick([], []), m = email(plan(many(30, { title: "A long title that goes on ".repeat(8) }), c, FROM, TO), c, FROM, TO);
  assert.ok(Buffer.byteLength(m.html) < 20 * 1024);
});
test("words", () => {
  assert.equal(say(pick(["brooklyn"], ["comedy"], true)), "free comedy in Brooklyn");
  assert.equal(say(pick(["bronx", "n:astoria"], ["music", "nightlife"])), "live music and DJs & parties in the Bronx and Astoria");
  assert.equal(say(pick([], [])), "things to do in New York City");
  for (const [, b, re] of Object.values(HOODS)) { assert.ok(BOROUGHS[b]); assert.ok(re instanceof RegExp); }
});
test("the files can be joined into one script for the page", () => {
  const read = (f) => fs.readFileSync(new URL(f, import.meta.url), "utf8").replace(/^import .*$/gm, "").replace(/^export /gm, "");
  new Function(["../connector/reddit_post.js", "match.js", "render.js", "signup.js"].map(read).join("\n"));
});
