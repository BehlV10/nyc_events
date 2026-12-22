// The poll service's addresses. env.POLLS.getByName(id) gives one poll (poll.js).
//
//   POST   /api/poll               {n, e}         start a poll -> {id, key}; key is the owner's, shown once
//   GET    /api/poll/<id>                         the list and the votes
//   PUT    /api/poll/<id>/vote     {name, picks}  this browser's picks
//   DELETE /api/poll/<id>/vote                    take this browser's votes off
//   POST   /api/poll/<id>/close    {closed}       owner
//   DELETE /api/poll/<id>/voters/<n>              owner
//   DELETE /api/poll/<id>                         owner
//
// X-Voter and X-Owner carry random keys the browser keeps. Only their hashes are stored, and they never go in an
// address, so they can't end up in a log or a forwarded link.

import { cleanList, DAY } from "./poll.js";

const ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz";   // nothing that looks like something else
const MAX_BYTES = 24576;
const SECRET = /^[0-9a-f]{32}$/;

export const json = (data, status = 200) => new Response(JSON.stringify(data),
  { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });

// 10 random characters is about 57 bits: not guessable. Not a hash of the list, as Boston's schedule links are:
// two people sharing the same list would land in one poll, and anyone who knew the list could work out its link.
export function newId(random = n => crypto.getRandomValues(new Uint8Array(n))) {
  let id = "";
  while (id.length < 10) for (const byte of random(16)) if (byte < 224 && id.length < 10) id += ALPHABET[byte % 56];
  return id;
}
export const isId = id => /^[2-9A-HJ-NP-Za-km-np-z]{10}$/.test(id);

async function hash(secret) {
  if (!SECRET.test(secret || "")) return "";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(secret));
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, "0")).join("");
}

async function readBody(request) {
  const raw = await request.text();
  if (raw.length > MAX_BYTES) return null;
  try { return JSON.parse(raw); } catch { return null; }
}

export async function handleApi(request, env) {
  const parts = new URL(request.url).pathname.split("/").filter(Boolean).slice(2);
  const [id, what, which] = parts, method = request.method;
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const slowDown = async limiter => limiter && !(await limiter.limit({ key: ip })).success;

  if (method !== "GET" && !(env.ALLOWED_ORIGINS || "").split(",").includes(request.headers.get("Origin"))) return json({ error: "origin" }, 403);

  if (!parts.length) {
    if (method !== "POST") return json({ error: "method" }, 405);
    if (await slowDown(env.NEW_POLLS)) return json({ error: "slow" }, 429);
    const list = cleanList(await readBody(request), Math.floor(Date.now() / 1000));
    if (!list.e.length) return json({ error: "empty" }, 400);
    const key = [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, "0")).join("");
    const owner = await hash(key);
    for (let tries = 0; tries < 3; tries++) {
      const fresh = newId();
      if (await env.POLLS.getByName(fresh).create(list, owner)) return json({ id: fresh, key, ends: list.e[list.e.length - 1][1] + DAY }, 201);
    }
    return json({ error: "again" }, 500);
  }

  if (!isId(id) || parts.length > 3) return json({ error: "gone" }, 404);
  if (await slowDown(env.POLL_USE)) return json({ error: "slow" }, 429);
  const poll = env.POLLS.getByName(id);
  const me = await hash(request.headers.get("X-Voter")), owner = await hash(request.headers.get("X-Owner"));
  const reply = async result => { const { status, body } = await result; return json(body, status); };

  if (parts.length === 1 && method === "GET") return reply(poll.view(me, owner));
  if (parts.length === 1 && method === "DELETE") return reply(poll.manage(owner, "delete"));
  if (what === "vote" && parts.length === 2 && (method === "PUT" || method === "DELETE")) {
    if (!me) return json({ error: "voter" }, 400);
    return reply(method === "PUT" ? poll.vote(me, await readBody(request)) : poll.leave(me));
  }
  if (what === "close" && parts.length === 2 && method === "POST") return reply(poll.manage(owner, "close", Boolean((await readBody(request))?.closed)));
  if (what === "voters" && parts.length === 3 && method === "DELETE") return reply(poll.manage(owner, "remove", Number(which)));
  return json({ error: "gone" }, 404);
}

// "Sam's weekend: vote on it", for the preview a group chat shows.
export function preview({ n, e }) {
  const day = start => new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "short", month: "short", day: "numeric" }).format(new Date(start * 1000));
  const days = [...new Set(e.map(row => day(row[1])))];
  const kind = days.length <= 3 && e[e.length - 1][1] - e[0][1] < 3 * DAY && days.every(d => /^(Fri|Sat|Sun)/.test(d)) ? "weekend" : "schedule";
  const title = n ? `${n}${/s$/i.test(n) ? "'" : "'s"} ${kind}` : kind === "weekend" ? "A weekend plan" : "A schedule";
  return { title: `${title}: which would you go to?`,
    description: `${e.length} ${e.length === 1 ? "event" : "events"}, ${days.length > 1 ? `${days[0]} to ${days[days.length - 1]}` : days[0]}. Tap a thumbs up on your favorites.` };
}
