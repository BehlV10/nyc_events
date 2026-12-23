// Anonymous click totals for nycfunevents.com and wickedbostonevents.com.
//
// POST /api/tally  from tally.js on the sites: adds one to today's (New York) totals, for an event opened or
//                  clicked through, or for a page view (with the kind of site that sent it and phone or
//                  desktop). What's stored is only
//                  (day, site, kind, name) -> n, see schema.sql. The IP address is used for the rate limit
//                  while the request is handled and is never written down; there are no cookies or IDs.
// GET  /api/tally?days=14  the totals as JSON, only for the private event-stats repo's own GitHub Actions
//                  runs, where the daily report is, which prove who they are with GitHub's signed OIDC token.

const REPO = "BehlV10/event-stats";
const AUDIENCE = "event-tally";
const ISSUER = "https://token.actions.githubusercontent.com";
const SITES = { "nycfunevents.com": "nyc", "wickedbostonevents.com": "boston" };
const BOTS = /bot|crawl|spider|slurp|preview|headless|lighthouse|python|curl|wget/i;

const NAME = /^[a-z0-9]+(?:-+[a-z0-9]+)*$/;
const PAGE = /^[a-z0-9][a-z0-9/-]*$/;
const HOST = /^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/;
const SOURCE = /^(?:reddit|google|bing|duckduckgo|chatgpt|perplexity|facebook|instagram|newsletter|other|direct|internal)$/;
const DEVICE = /^(?:phone|desktop)$/;

export function siteOf(hostname) {
  return SITES[hostname.replace(/^www\./, "")] || "";
}

export function nyDay(now = new Date()) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);
}

// The totals one click adds to, or [] when the message isn't one of ours. Only these patterns are ever
// stored, so nobody can use the counter to save text of their own.
export function totalsFor(body) {
  const ok = (v, re, max) => typeof v === "string" && v.length <= max && re.test(v);
  if (body && body.k === "view") {   // a page view; a visit when it came from outside the site
    if (!ok(body.e, SOURCE, 20) || !ok(body.p, PAGE, 60) || !ok(body.d, DEVICE, 10)) return [];
    const rows = [["view_page", body.p]];
    if (body.e !== "internal") rows.push(["visit_source", body.e], ["visit_device", body.d]);
    return rows;
  }
  if (!body || (body.k !== "open" && body.k !== "link") || !ok(body.e, NAME, 120) || !ok(body.p, PAGE, 60)) return [];
  const rows = [[body.k, body.e], [body.k + "_page", body.p]];
  if (body.k === "link" && ok(body.h, HOST, 80)) rows.push(["link_host", body.h]);
  return rows;
}

async function add(request, env, site) {
  const done = new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  let from = "";
  try { from = siteOf(new URL(request.headers.get("Origin") || "").hostname); } catch { /* not a page */ }
  if (from !== site || BOTS.test(request.headers.get("User-Agent") || "bot")) return done;
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  if (env.TALLY_RATE && !(await env.TALLY_RATE.limit({ key: ip })).success) return done;
  const text = await request.text();
  if (text.length > 500) return done;
  let body = null;
  try { body = JSON.parse(text); } catch { return done; }
  const rows = totalsFor(body), day = nyDay();
  if (rows.length) {
    const up = env.DB.prepare("INSERT INTO totals (day, site, kind, name, n) VALUES (?1, ?2, ?3, ?4, 1) " +
      "ON CONFLICT (day, site, kind, name) DO UPDATE SET n = n + 1");
    await env.DB.batch(rows.map(([kind, name]) => up.bind(day, site, kind, name)));
  }
  return done;
}

const bytes = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));

export async function isOurWorkflow(auth, now = Date.now(), getKeys = null) {
  try {
    const [head, claims, sig] = (auth || "").replace(/^Bearer /, "").split(".");
    const read = part => JSON.parse(new TextDecoder().decode(bytes(part)));
    const h = read(head), c = read(claims);
    if (h.alg !== "RS256" || c.iss !== ISSUER || c.aud !== AUDIENCE || c.repository !== REPO) return false;
    if (!(c.exp * 1000 > now) || c.nbf * 1000 > now + 60000) return false;
    const keys = getKeys ? await getKeys() : (await (await fetch(ISSUER + "/.well-known/jwks")).json()).keys;
    const jwk = keys.find(k => k.kid === h.kid);
    if (!jwk) return false;
    const rsa = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
    const key = await crypto.subtle.importKey("jwk", { kty: jwk.kty, n: jwk.n, e: jwk.e }, rsa, false, ["verify"]);
    return await crypto.subtle.verify(rsa, key, bytes(sig), new TextEncoder().encode(head + "." + claims));
  } catch {
    return false;
  }
}

async function report(url, env) {
  const days = Math.min(Math.max(parseInt(url.searchParams.get("days"), 10) || 14, 1), 366);
  const since = nyDay(new Date(Date.now() - (days - 1) * 86400000));
  const [daily, top] = await env.DB.batch([
    env.DB.prepare("SELECT day, site, kind, SUM(n) AS n FROM totals WHERE day >= ?1 AND kind IN ('open', 'link', 'view_page', 'visit_device') " +
      "GROUP BY day, site, kind ORDER BY day DESC, site, kind").bind(since),
    env.DB.prepare("SELECT site, kind, name, n FROM (SELECT site, kind, name, SUM(n) AS n, " +
      "ROW_NUMBER() OVER (PARTITION BY site, kind ORDER BY SUM(n) DESC, name) AS r " +
      "FROM totals WHERE day >= ?1 GROUP BY site, kind, name) WHERE r <= 25 ORDER BY site, kind, r").bind(since),
  ]);
  return Response.json({ since, daily: daily.results, top: top.results }, { headers: { "Cache-Control": "no-store" } });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url), site = siteOf(url.hostname);
    if (!site || url.pathname !== "/api/tally") return new Response("Not found", { status: 404 });
    if (request.method === "POST") return add(request, env, site);
    if (request.method === "GET" && await isOurWorkflow(request.headers.get("Authorization"))) return report(url, env);
    return new Response("Not found", { status: 404 });
  },
};
