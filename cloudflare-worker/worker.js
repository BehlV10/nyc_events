/**
 * Cloudflare Worker: Add Event submissions for NYC Fun Events (nycfunevents.com).
 *
 * POST /  with an event, or with { type: "suggest_venue", ... } for a venue suggestion.
 * It checks the submission, then starts the repo's community-event.yml workflow
 * (workflow_dispatch). For an event, that workflow opens a pull request adding it to
 * community_events.json: merging the pull request publishes it, closing it drops it.
 *
 * The GitHub token only needs "Actions: read and write" on BehlV10/nyc_events, because it only
 * starts a workflow; the workflow itself does the git work with its own short-lived token.
 * Deploy steps are in README.md.
 */

const JSON_HEADERS = { "Content-Type": "application/json" };
const DAY_TTL = { expirationTtl: 60 * 60 * 48 };

function nycToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());
}

function clean(v, max) {
  return String(v ?? "").replace(/<[^>]*>/g, "").trim().slice(0, max);
}

function isHttpUrl(v) {
  try {
    const u = new URL(v);
    return u.protocol === "http:" || u.protocol === "https:";
  } catch {
    return false;
  }
}

export const NOT_OPEN = "The form isn't taking submissions right now. Please try again later.";

/** Validate an event submission. Returns { event } or { error }. */
export function validateEvent(body) {
  const event = {
    name: clean(body.name, 150),
    venue: clean(body.venue, 150),
    date: clean(body.date, 40),
    url: clean(body.url, 500),
    category: clean(body.category || "other", 30).toLowerCase(),
    price: clean(body.price, 50) || null,
    city: clean(body.city, 30).toLowerCase() || null,
    address: clean(body.address, 150),
    description: clean(body.description, 500),
  };
  if (event.name.length < 2) return { error: "Event name must be at least 2 characters." };
  if (event.venue.length < 2) return { error: "Venue name must be at least 2 characters." };
  if (!/^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?/.test(event.date)) return { error: "Event date is required." };
  if (!isHttpUrl(event.url)) return { error: "Please give a link to the event (starting with http:// or https://)." };
  return { event };
}

/** Validate a venue suggestion. Returns { venue } or { error }. */
export function validateVenue(body) {
  const venue = {
    name: clean(body.name, 150),
    url: clean(body.url, 500),
    city: clean(body.city || "other", 30).toLowerCase(),
    category: clean(body.category || "music", 30).toLowerCase(),
    address: clean(body.address, 150),
    notes: clean(body.notes, 500),
  };
  if (venue.name.length < 2) return { error: "Venue name must be at least 2 characters." };
  if (!isHttpUrl(venue.url)) return { error: "Valid venue website link is required." };
  return { venue };
}

/** Soft daily caps so a script can't open hundreds of review pull requests. Returns an error or null. */
async function checkDailyLimit(env, ip) {
  if (!env.SUBMISSION_LIMITS) return null;
  const day = nycToday();
  const perIp = parseInt(env.DAILY_LIMIT_PER_IP || "10", 10);
  const total = parseInt(env.DAILY_LIMIT_TOTAL || "60", 10);
  const [ipCount, totalCount] = await Promise.all([
    env.SUBMISSION_LIMITS.get(`ip:${ip}:${day}`).then((v) => parseInt(v || "0", 10)),
    env.SUBMISSION_LIMITS.get(`total:${day}`).then((v) => parseInt(v || "0", 10)),
  ]);
  if (ipCount >= perIp || totalCount >= total) {
    return "We've had a lot of submissions today. Please try again tomorrow.";
  }
  await Promise.all([
    env.SUBMISSION_LIMITS.put(`ip:${ip}:${day}`, String(ipCount + 1), DAY_TTL),
    env.SUBMISSION_LIMITS.put(`total:${day}`, String(totalCount + 1), DAY_TTL),
  ]);
  return null;
}

async function verifyTurnstile(env, token) {
  const resp = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ secret: env.TURNSTILE_SECRET_KEY, response: token }),
  });
  return (await resp.json()).success === true;
}

/** Start community-event.yml with the submission. Returns null, or an error string. */
async function startWorkflow(env, type, payload) {
  const repo = env.GITHUB_REPO || "BehlV10/nyc_events";
  const resp = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/community-event.yml/dispatches`, {
    method: "POST",
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      "User-Agent": "NYCFunEvents-Submissions",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: "main", inputs: { submission_type: type, payload_json: JSON.stringify(payload) } }),
  });
  if (resp.ok) return null;
  console.error("GitHub workflow dispatch failed", resp.status, (await resp.text()).slice(0, 500));
  return "We couldn't save your submission just now. Please try again in a few minutes.";
}

export default {
  async fetch(request, env) {
    const allowed = (env.ALLOWED_ORIGINS || "").split(",").map((s) => s.trim()).filter(Boolean);
    const origin = request.headers.get("Origin") || "";
    const originOk = !allowed.length || allowed.includes(origin);
    const cors = {
      "Access-Control-Allow-Origin": originOk && origin ? origin : allowed[0] || "*",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      Vary: "Origin",
    };
    const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { ...JSON_HEADERS, ...cors } });

    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return json({ ok: true, accepting: Boolean(env.GITHUB_TOKEN) });
    }
    if (request.method !== "POST" || url.pathname !== "/") return json({ error: "Not found" }, 404);
    if (!originOk) return json({ error: "Submissions are only accepted from the NYC Fun Events site." }, 403);
    if (!env.GITHUB_TOKEN) return json({ success: false, error: NOT_OPEN }, 503);

    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "Invalid request." }, 400);
    }
    if (!body || typeof body !== "object") return json({ error: "Invalid request." }, 400);

    // Honeypot: bots fill the hidden field. Answer as if it worked and do nothing.
    if (body._hp_company) return json({ success: true, message: "Received" });

    if (env.TURNSTILE_SECRET_KEY && !(body.turnstileToken && (await verifyTurnstile(env, body.turnstileToken)))) {
      return json({ error: "CAPTCHA verification failed" }, 400);
    }

    const isVenue = body.type === "suggest_venue";
    const checked = isVenue ? validateVenue(body) : validateEvent(body);
    if (checked.error) return json({ error: checked.error }, 400);

    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    if (env.SUBMIT_RATE_LIMITER && !(await env.SUBMIT_RATE_LIMITER.limit({ key: ip })).success) {
      return json({ error: "Too many submissions at once. Please wait a minute and try again." }, 429);
    }
    const limitError = await checkDailyLimit(env, ip);
    if (limitError) return json({ error: limitError }, 429);

    const err = await startWorkflow(env, isVenue ? "venue" : "event", isVenue ? checked.venue : checked.event);
    if (err) return json({ success: false, error: err }, 502);

    return json(isVenue
      ? { success: true, message: "Venue suggestion received. We'll review it." }
      : { success: true, message: "Event received. We check each one by hand before it goes on the site." });
  },
};
