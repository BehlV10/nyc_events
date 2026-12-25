/**
 * Cloudflare Worker + D1: Personalized neighborhood alert subscribers for NYC Fun Events.
 *
 * Endpoints:
 *   POST /subscribe              Start a signup; emails a confirm link (or a manage link if already active)
 *   GET/POST /confirm?token=...  Confirm a signup
 *   GET  /preferences?token=...  HTML preference editor (or JSON with Accept: application/json)
 *   POST /preferences            Update preferences for a signed token
 *   GET  /unsubscribe?token=...  Unsubscribe page with a button
 *   POST /unsubscribe?token=...  RFC 8058 one-click unsubscribe (Gmail / Apple Mail)
 *   GET  /subscribers            Admin endpoint (Bearer ALERTS_ADMIN_TOKEN) for GitHub Actions
 */

const JSON_HEADERS = { "Content-Type": "application/json; charset=utf-8" };
const HTML_HEADERS = { "Content-Type": "text/html; charset=utf-8" };
const VALID_CADENCES = new Set(["weekend", "weekday", "weekly"]);
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const SLUG_RE = /^[a-z0-9-]{2,50}$/;
const RESEND_WAIT_MINUTES = 10;
const MAX_PENDING_PER_HOUR = 50; // a cap on how much mail a script of made-up signups can cause

function b64urlEncode(bytes) {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function b64urlDecode(str) {
  const padded = str.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((str.length + 3) % 4);
  const bin = atob(padded);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function timingSafeEqual(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function hmacSign(payload, secret) {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(payload));
  return b64urlEncode(new Uint8Array(sig));
}

export async function signToken(email, secret) {
  const norm = email.trim().toLowerCase();
  const payload = b64urlEncode(new TextEncoder().encode(norm));
  const sig = await hmacSign(payload, secret);
  return `${payload}.${sig}`;
}

export async function verifyToken(token, secret) {
  if (!token || !secret || !token.includes(".")) return null;
  const [payload, sig] = token.split(".", 2);
  if (!payload || !sig) return null;
  const expected = await hmacSign(payload, secret);
  if (!timingSafeEqual(sig, expected)) return null;
  try {
    const email = new TextDecoder().decode(b64urlDecode(payload));
    return EMAIL_RE.test(email) ? email : null;
  } catch {
    return null;
  }
}

function cleanSlugs(list, max) {
  if (!Array.isArray(list)) return [];
  const out = [];
  for (const raw of list) {
    const s = String(raw || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    if (SLUG_RE.test(s) && !out.includes(s)) out.push(s);
    if (out.length >= max) break;
  }
  return out;
}

// The one email the worker sends itself: confirm a signup, or (already signed up) manage it.
async function sendLink(env, email, link, active) {
  const action = active ? "Change your alert preferences" : "Confirm your neighborhood alerts";
  const note = active ? "Someone asked to sign this address up again." : "Someone signed this address up for NYC Fun Events alerts.";
  const res = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      from: env.ALERTS_FROM_EMAIL || "NYC Fun Events <alerts@nycfunevents.com>",
      to: [email],
      subject: action,
      text: `${note}\n\n${action}: ${link}\n\nIf that wasn't you, ignore this email and nothing changes.`,
    }),
  });
  return res.ok;
}

function corsHeaders(request, env) {
  const origin = request.headers.get("Origin") || "";
  const allowed = String(env.ALLOWED_ORIGINS || "").split(",").map((s) => s.trim()).filter(Boolean);
  if (!origin || !allowed.includes(origin)) return {};
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    Vary: "Origin",
  };
}

function jsonResp(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), { status, headers: { ...JSON_HEADERS, ...extra } });
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function pageShell(title, body, siteUrl) {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)} · NYC Fun Events</title>
<style>
  body { margin:0; padding:24px 16px; background:#0c0e14; color:#eef1f8; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; line-height:1.5; }
  .card { max-width:520px; margin:24px auto; background:#151822; border:1px solid rgba(255,255,255,.1); border-radius:16px; padding:24px; }
  h1 { margin:0 0 8px; font-size:22px; }
  p { color:#9aa3b5; font-size:14px; }
  label { display:block; font-size:13px; font-weight:600; margin:14px 0 6px; }
  input[type=text], select { width:100%; box-sizing:border-box; padding:10px 12px; border-radius:8px; border:1px solid rgba(255,255,255,.16); background:#0c0e14; color:#eef1f8; font-size:14px; }
  .chk { display:flex; align-items:center; gap:8px; margin-top:14px; font-weight:500; }
  .btn { display:inline-block; margin-top:18px; padding:10px 18px; border:0; border-radius:9px; background:#5d9bff; color:#0c0e14; font-weight:700; font-size:14px; cursor:pointer; text-decoration:none; }
  .btn-ghost { background:transparent; color:#f87171; border:1px solid rgba(248,113,113,.4); margin-left:8px; }
  .msg { margin-top:14px; padding:10px 12px; border-radius:8px; background:rgba(74,222,128,.12); color:#86efac; font-size:13px; }
  a { color:#93c5fd; }
</style>
</head>
<body>
  <div class="card">${body}
    <p style="margin-top:22px;font-size:12px;"><a href="${esc(siteUrl)}">← Back to NYC Fun Events</a></p>
  </div>
</body>
</html>`;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = corsHeaders(request, env);
    const siteUrl = env.SITE_URL || "https://nycfunevents.com";

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors });
    }

    // POST /subscribe
    // Anyone can type anyone's address, so this changes nothing that gets mailed: a new signup stays
    // "pending" until the owner of the inbox confirms, and an active one is only sent its manage link.
    // The answer is the same either way and never carries a token.
    if (request.method === "POST" && url.pathname === "/subscribe") {
      let body;
      try {
        body = await request.json();
      } catch {
        return jsonResp({ error: "Invalid JSON body." }, 400, cors);
      }
      const email = String(body.email || "").trim().toLowerCase();
      if (!EMAIL_RE.test(email)) return jsonResp({ error: "Please enter a valid email address." }, 400, cors);
      const neighborhoods = cleanSlugs(body.neighborhoods, 8);
      const categories = cleanSlugs(body.categories, 12);
      const cadence = VALID_CADENCES.has(body.cadence) ? body.cadence : "weekend";
      const freeOnly = body.free_only ? 1 : 0;
      if (neighborhoods.length === 0 && categories.length === 0 && !freeOnly) {
        return jsonResp({ error: "Pick at least one neighborhood, category, or free-only filter." }, 400, cors);
      }
      if (!env.RESEND_API_KEY || !env.ALERTS_SIGNING_SECRET) {
        return jsonResp({ error: "Signups are not open yet." }, 503, cors);
      }
      const done = jsonResp({ ok: true, message: "Check your email to finish." }, 200, cors);
      const now = new Date();
      const ago = (minutes) => new Date(now.getTime() - minutes * 60000).toISOString();

      const row = await env.ALERTS_DB.prepare("SELECT status, updated_at FROM subscribers WHERE email = ?1").bind(email).first();
      if (row && row.updated_at > ago(RESEND_WAIT_MINUTES)) return done; // one email per address at a time
      const recent = await env.ALERTS_DB.prepare(
        "SELECT COUNT(*) AS n FROM subscribers WHERE status = 'pending' AND updated_at > ?1",
      ).bind(ago(60)).first();
      if (recent && recent.n >= MAX_PENDING_PER_HOUR) return jsonResp({ error: "Too many signups right now. Try again later." }, 429, cors);

      const active = row && row.status === "active";
      if (active) {
        await env.ALERTS_DB.prepare("UPDATE subscribers SET updated_at = ?1 WHERE email = ?2").bind(now.toISOString(), email).run();
      } else {
        await env.ALERTS_DB.prepare(
          `INSERT INTO subscribers (email, neighborhoods, categories, cadence, free_only, status, created_at, updated_at)
           VALUES (?1, ?2, ?3, ?4, ?5, 'pending', ?6, ?6)
           ON CONFLICT(email) DO UPDATE SET
             neighborhoods = excluded.neighborhoods,
             categories = excluded.categories,
             cadence = excluded.cadence,
             free_only = excluded.free_only,
             status = 'pending',
             updated_at = excluded.updated_at`,
        )
          .bind(email, JSON.stringify(neighborhoods), JSON.stringify(categories), cadence, freeOnly, now.toISOString())
          .run();
      }
      const token = encodeURIComponent(await signToken(email, env.ALERTS_SIGNING_SECRET));
      const link = `${url.origin}/${active ? "preferences" : "confirm"}?token=${token}`;
      if (!(await sendLink(env, email, link, active))) return jsonResp({ error: "Couldn't send the email. Try again later." }, 502, cors);
      return done;
    }

    // GET /confirm shows a button; only the POST confirms, so a mail scanner opening the link does nothing.
    if ((request.method === "GET" || request.method === "POST") && url.pathname === "/confirm") {
      const token = url.searchParams.get("token") || "";
      const email = await verifyToken(token, env.ALERTS_SIGNING_SECRET);
      if (!email) return new Response(pageShell("Invalid link", "<h1>Link expired or invalid</h1>", siteUrl), { status: 400, headers: HTML_HEADERS });
      if (request.method === "GET") {
        return new Response(
          pageShell("Confirm", `<h1>Confirm your alerts</h1><p>Send neighborhood alerts to <strong>${esc(email)}</strong>?</p>
          <form method="POST" action="/confirm?token=${encodeURIComponent(token)}"><button type="submit" class="btn">Yes, send them</button></form>`, siteUrl),
          { status: 200, headers: HTML_HEADERS },
        );
      }
      await env.ALERTS_DB.prepare("UPDATE subscribers SET status='active', updated_at=?1 WHERE email=?2 AND status='pending'")
        .bind(new Date().toISOString(), email)
        .run();
      return new Response(
        pageShell("Confirmed", `<h1>You're signed up</h1><p><a href="/preferences?token=${encodeURIComponent(token)}">Change your preferences</a></p>`, siteUrl),
        { status: 200, headers: HTML_HEADERS },
      );
    }

    // GET /preferences?token=...
    if (request.method === "GET" && url.pathname === "/preferences") {
      const token = url.searchParams.get("token") || "";
      const email = await verifyToken(token, env.ALERTS_SIGNING_SECRET);
      if (!email) return new Response(pageShell("Invalid link", "<h1>Link expired or invalid</h1><p>Please use the latest link from your email.</p>", siteUrl), { status: 400, headers: HTML_HEADERS });

      const row = await env.ALERTS_DB.prepare("SELECT * FROM subscribers WHERE email = ?1").bind(email).first();
      if (!row) return new Response(pageShell("Not found", "<h1>Subscription not found</h1><p>This email isn't subscribed to neighborhood alerts.</p>", siteUrl), { status: 404, headers: HTML_HEADERS });

      const sub = {
        email: row.email,
        neighborhoods: JSON.parse(row.neighborhoods || "[]"),
        categories: JSON.parse(row.categories || "[]"),
        cadence: row.cadence,
        free_only: Boolean(row.free_only),
        status: row.status,
      };
      if ((request.headers.get("Accept") || "").includes("application/json")) {
        return jsonResp(sub, 200, cors);
      }
      const saved = url.searchParams.get("saved") === "1" ? '<div class="msg">Preferences saved!</div>' : "";
      const html = pageShell(
        "Alert preferences",
        `<h1>Neighborhood alert preferences</h1>
        <p>Signed in as <strong>${esc(sub.email)}</strong> (${esc(sub.status)})</p>
        ${saved}
        <form method="POST" action="/preferences">
          <input type="hidden" name="token" value="${esc(token)}">
          <label for="neighborhoods">Neighborhoods or boroughs (comma-separated slugs, leave blank for all NYC)</label>
          <input type="text" id="neighborhoods" name="neighborhoods" value="${esc(sub.neighborhoods.join(", "))}" placeholder="williamsburg, east-village, astoria">
          <label for="categories">Categories (optional, leave blank for all)</label>
          <input type="text" id="categories" name="categories" value="${esc(sub.categories.join(", "))}" placeholder="music, comedy, art, food">
          <label for="cadence">Cadence</label>
          <select id="cadence" name="cadence">
            <option value="weekend"${sub.cadence === "weekend" ? " selected" : ""}>Weekend picks (sent Thursday)</option>
            <option value="weekday"${sub.cadence === "weekday" ? " selected" : ""}>Weekday picks (sent Monday)</option>
            <option value="weekly"${sub.cadence === "weekly" ? " selected" : ""}>Next 7 days (sent Thursday)</option>
          </select>
          <label class="chk"><input type="checkbox" name="free_only" value="1"${sub.free_only ? " checked" : ""}> Free events only</label>
          <button type="submit" class="btn">Save preferences</button>
          <a class="btn btn-ghost" href="/unsubscribe?token=${encodeURIComponent(token)}">Unsubscribe</a>
        </form>`,
        siteUrl,
      );
      return new Response(html, { status: 200, headers: HTML_HEADERS });
    }

    // POST /preferences
    if (request.method === "POST" && url.pathname === "/preferences") {
      const ct = request.headers.get("Content-Type") || "";
      let data;
      if (ct.includes("application/json")) {
        data = await request.json();
      } else {
        const fd = await request.formData();
        data = {
          token: fd.get("token"),
          neighborhoods: String(fd.get("neighborhoods") || "").split(","),
          categories: String(fd.get("categories") || "").split(","),
          cadence: fd.get("cadence"),
          free_only: Boolean(fd.get("free_only")),
        };
      }
      const email = await verifyToken(String(data.token || ""), env.ALERTS_SIGNING_SECRET);
      if (!email) return jsonResp({ error: "Invalid token." }, 401, cors);
      const neighborhoods = cleanSlugs(data.neighborhoods, 8);
      const categories = cleanSlugs(data.categories, 12);
      const cadence = VALID_CADENCES.has(data.cadence) ? data.cadence : "weekend";
      const freeOnly = data.free_only ? 1 : 0;
      if (!neighborhoods.length && !categories.length && !freeOnly) {
        return jsonResp({ error: "Pick at least one neighborhood, category, or free-only filter." }, 400, cors);
      }

      await env.ALERTS_DB.prepare(
        `UPDATE subscribers SET neighborhoods=?1, categories=?2, cadence=?3, free_only=?4, status='active', updated_at=?5 WHERE email=?6`,
      )
        .bind(JSON.stringify(neighborhoods), JSON.stringify(categories), cadence, freeOnly, new Date().toISOString(), email)
        .run();

      if (ct.includes("application/json")) {
        return jsonResp({ ok: true, email, neighborhoods, categories, cadence, free_only: Boolean(freeOnly) }, 200, cors);
      }
      return Response.redirect(`${url.origin}/preferences?token=${encodeURIComponent(data.token)}&saved=1`, 303);
    }

    // GET /unsubscribe asks first (mail scanners open links); POST does it, including RFC 8058 one-click.
    if ((request.method === "GET" || request.method === "POST") && url.pathname === "/unsubscribe") {
      const token = url.searchParams.get("token") || "";
      const email = await verifyToken(token, env.ALERTS_SIGNING_SECRET);
      if (!email) return new Response(pageShell("Invalid link", "<h1>Link expired or invalid</h1>", siteUrl), { status: 400, headers: HTML_HEADERS });
      const q = encodeURIComponent(token);
      if (request.method === "GET") {
        return new Response(
          pageShell("Unsubscribe", `<h1>Unsubscribe?</h1><p>Stop neighborhood alerts to <strong>${esc(email)}</strong>.</p>
          <form method="POST" action="/unsubscribe?token=${q}"><button type="submit" class="btn">Unsubscribe</button></form>`, siteUrl),
          { status: 200, headers: HTML_HEADERS },
        );
      }

      await env.ALERTS_DB.prepare(
        "UPDATE subscribers SET status='unsubscribed', updated_at=?1 WHERE email=?2",
      )
        .bind(new Date().toISOString(), email)
        .run();

      if (!(request.headers.get("Accept") || "").includes("text/html")) {
        return jsonResp({ ok: true, unsubscribed: true }, 200, cors);
      }
      return new Response(
        pageShell(
          "Unsubscribed",
          `<h1>You're unsubscribed</h1><p>We won't send any more neighborhood alerts to <strong>${esc(email)}</strong>.</p>
          <p><a href="/preferences?token=${q}">Changed your mind? Re-subscribe here</a></p>`,
          siteUrl,
        ),
        { status: 200, headers: HTML_HEADERS },
      );
    }

    // GET /subscribers?cadence=weekend (admin only, for GitHub Actions)
    if (request.method === "GET" && url.pathname === "/subscribers") {
      const auth = request.headers.get("Authorization") || "";
      const token = auth.startsWith("Bearer ") ? auth.slice(7) : "";
      if (!env.ALERTS_ADMIN_TOKEN || !timingSafeEqual(token, env.ALERTS_ADMIN_TOKEN)) {
        return jsonResp({ error: "Unauthorized" }, 401);
      }
      const cadence = url.searchParams.get("cadence") || "";
      let res;
      if (cadence === "weekend") {
        // Thursday run sends both 'weekend' and 'weekly' subscribers
        res = await env.ALERTS_DB.prepare(
          "SELECT email, neighborhoods, categories, cadence, free_only FROM subscribers WHERE status='active' AND cadence IN ('weekend', 'weekly')",
        ).all();
      } else if (VALID_CADENCES.has(cadence)) {
        res = await env.ALERTS_DB.prepare(
          "SELECT email, neighborhoods, categories, cadence, free_only FROM subscribers WHERE status='active' AND cadence = ?1",
        )
          .bind(cadence)
          .all();
      } else {
        res = await env.ALERTS_DB.prepare(
          "SELECT email, neighborhoods, categories, cadence, free_only FROM subscribers WHERE status='active'",
        ).all();
      }
      const subscribers = (res.results || []).map((r) => ({
        email: r.email,
        neighborhoods: JSON.parse(r.neighborhoods || "[]"),
        categories: JSON.parse(r.categories || "[]"),
        cadence: r.cadence,
        free_only: Boolean(r.free_only),
      }));
      return jsonResp({ subscribers });
    }

    return jsonResp({ error: "Not found" }, 404, cors);
  },
};
