// MCP connector for NYC Fun Events (and its SF Bay Area page) and Wicked Boston Events.
//
// A remote MCP server (Streamable HTTP transport, JSON responses) on Cloudflare Workers. It reads
// the day files that each site's build publishes to Workers KV (see export_api.py and
// scripts/publish_api_kv.py): "<city>:index" and "<city>:day:YYYY-MM-DD".
//
// Cities: nyc, boston, sf. Each city's dates and times are local to it (SF is Pacific time).
// Tools (all read-only): search_events, events_near, get_event, list_categories, list_areas.
// Results are the short public listing with a link back to each event's own page.

import { SKILLS } from "./skills.js";
import { placeFor } from "./places.js";

const SERVER_INFO = { name: "nyc-boston-events", title: "NYC Fun Events, Wicked Boston Events & SF Bay Area", version: "1.1.0" };
const PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"];   // legacy era: initialize handshake
const MODERN_VERSIONS = ["2026-07-28"];                                    // stateless: server/discover, per-request _meta
const ALL_VERSIONS = [...MODERN_VERSIONS, ...PROTOCOL_VERSIONS];
const CACHEABLE = { ttlMs: 5 * 60 * 1000, cacheScope: "public" };
const SKILLS_EXT = "io.modelcontextprotocol/skills";
const CITIES = {
  nyc: { label: "New York City", site: "https://nycfunevents.com", tz: "America/New_York" },
  boston: { label: "Boston area (Boston, Cambridge, Somerville and nearby)", site: "https://www.wickedbostonevents.com", tz: "America/New_York" },
  sf: { label: "SF Bay Area (San Francisco, East Bay, Peninsula, South Bay, North Bay)", site: "https://nycfunevents.com/sanfrancisco",
    tz: "America/Los_Angeles", areas: { sf: "San Francisco", east_bay: "East Bay", peninsula: "Peninsula", south_bay: "South Bay", north_bay: "North Bay" } },
};
// What people (and models) call each city, beyond its key.
const CITY_ALIASES = { "new york": "nyc", "new york city": "nyc", ny: "nyc", "san francisco": "sf", sanfrancisco: "sf",
  "san francisco bay area": "sf", "bay area": "sf", "sf bay area": "sf", sfo: "sf" };
// Other names for the Bay Area regions the listings use. Any other SF "area" (Oakland, Berkeley, San Jose)
// is matched against the venue/address text, like a neighborhood.
const AREA_ALIASES = { san_francisco: "sf", sf_city: "sf", eastbay: "east_bay", southbay: "south_bay", silicon_valley: "south_bay",
  northbay: "north_bay", marin: "north_bay", north_bay_marin: "north_bay" };
const TZ = CITIES.nyc.tz;   // default when no city is given
const MAX_LIMIT = 50;
const MAX_DAYS = 14;

const INSTRUCTIONS =
  "Live listings of things to do in New York City, the Boston area and the San Francisco Bay Area (concerts, " +
  "comedy, nightlife, theater, markets, family, free events and more), refreshed from hundreds of venue calendars. " +
  "Use search_events for 'what's on' questions and events_near for location questions. Dates and times are " +
  "local to the city (America/New_York for nyc and boston, America/Los_Angeles for sf). Always give users the " +
  "event's link and mention the source site.";

// ---------- small helpers ----------

function localParts(d = new Date(), tz = TZ) {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", weekday: "short", hour: "2-digit", hour12: false })
      .formatToParts(d).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, weekday: p.weekday, hour: Number(p.hour) % 24 };
}

function addDays(iso, n) {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

const WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];

/** "today" | "tonight" | "tomorrow" | "this weekend" | "next 7 days" | "saturday" | YYYY-MM-DD -> [from, to] dates,
 * in the city's own time zone. */
export function resolveDates(args, now = new Date(), tz = TZ) {
  const today = localParts(now, tz).date;
  const dow = WEEKDAYS.indexOf(localParts(now, tz).weekday.toLowerCase().slice(0, 3));
  let from = args.start_date, to = args.end_date;
  const w = (args.when || args.date || "").toString().trim().toLowerCase();
  if (!from && w) {
    if (/^\d{4}-\d{2}-\d{2}$/.test(w)) from = to = w;
    else if (w === "today" || w === "tonight") from = to = today;
    else if (w === "tomorrow") from = to = addDays(today, 1);
    else if (w.includes("weekend")) {
      const toFri = (5 - dow + 7) % 7;
      from = dow === 0 ? today : dow === 6 ? addDays(today, -1) : addDays(today, toFri);
      if (from < today) from = today;
      to = dow === 0 ? today : addDays(today, (7 - dow) % 7);
      if (w.includes("next")) { from = addDays(from, 7); to = addDays(to, 7); }
    } else if (/next\s+(\d+)\s+days?/.test(w)) {
      const n = Math.min(Number(w.match(/next\s+(\d+)/)[1]), MAX_DAYS);
      from = today; to = addDays(today, Math.max(n - 1, 0));
    } else if (w === "this week") { from = today; to = addDays(today, 6); }
    else {
      const idx = WEEKDAYS.findIndex((d) => w.startsWith(d));
      if (idx >= 0) { from = to = addDays(today, (idx - dow + 7) % 7); }
    }
  }
  from = from || today;
  to = to || from;
  if (to < from) [from, to] = [to, from];
  if (from < today) from = today;
  const maxTo = addDays(from, MAX_DAYS - 1);
  if (to > maxTo) to = maxTo;
  return { from, to, tonight: w === "tonight" };
}

/** Lowest dollar amount in "$25–$45", "Free", "$10 adv / $15 door"; null when unknown. */
export function minPrice(ev) {
  if (ev.free) return 0;
  const nums = (ev.price || "").match(/\d+(?:\.\d+)?/g);
  return nums ? Math.min(...nums.map(Number)) : null;
}

function milesBetween(a, b) {
  const R = 3958.8, rad = (x) => (x * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

function norm(s) { return (s || "").toString().toLowerCase().replace(/[_-]+/g, " ").trim(); }

function listing(ev, city) {
  const out = { id: ev.id, city, title: ev.title, start: ev.start, venue: ev.venue, area: ev.area, neighborhood: ev.neighborhood,
    address: ev.address, price: ev.price, free: ev.free || undefined, category: ev.category, url: ev.url, source: ev.source,
    sold_out: ev.sold_out || undefined, time_known: ev.time_known === false ? false : undefined, distance_miles: ev.distance_miles };
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v !== undefined && v !== null));
}

function areaLabel(area, city) {
  const named = CITIES[city] && CITIES[city].areas && CITIES[city].areas[area];
  return named || (area || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function normCity(city) {
  const c = norm(city);
  return CITIES[c] ? c : CITY_ALIASES[c] || city;
}

function lineFor(ev, city) {
  const t = new Date(ev.start);
  const when = new Intl.DateTimeFormat("en-US", { timeZone: (CITIES[city] || CITIES.nyc).tz, weekday: "short", month: "short", day: "numeric",
    ...(ev.time_known === false ? {} : { hour: "numeric", minute: "2-digit" }) }).format(t);
  const venue = ev.venue && !norm(ev.title).includes(norm(ev.venue)) ? ev.venue : null;
  const area = ev.neighborhood || areaLabel(ev.area, city);
  const where = venue ? ` @ ${[venue, area].filter(Boolean).join(", ")}` : area ? ` · ${area}` : "";
  const extras = [ev.price, ev.sold_out ? "SOLD OUT" : null, ev.distance_miles != null ? `${ev.distance_miles} mi` : null].filter(Boolean).join(" · ");
  return `- ${when} — ${ev.title}${where}${extras ? ` (${extras})` : ""} ${ev.url} [id ${ev.id}]`;
}

// ---------- data access (KV with a per-isolate cache) ----------

const memo = new Map();
async function kvJson(env, key, ttlMs = 5 * 60 * 1000) {
  const hit = memo.get(key);
  if (hit && Date.now() - hit.at < ttlMs) return hit.value;
  const raw = await env.EVENTS.get(key);
  const value = raw ? JSON.parse(raw) : null;
  memo.set(key, { at: Date.now(), value });
  return value;
}

async function eventsBetween(env, city, from, to) {
  const days = [];
  for (let d = from; d <= to; d = addDays(d, 1)) days.push(d);
  const payloads = await Promise.all(days.map((d) => kvJson(env, `${city}:day:${d}`)));
  return payloads.flatMap((p) => (p && p.events) || []);
}

// ---------- tools ----------

const CITY_PARAM = { type: "string", enum: Object.keys(CITIES), description: "'nyc' for New York City, 'boston' for Boston/Cambridge/Somerville, 'sf' for San Francisco and the Bay Area (Oakland, Berkeley, San Jose, Palo Alto, Marin...)." };
const WHEN_PARAM = { type: "string", description: "'today', 'tonight', 'tomorrow', 'this weekend', 'next weekend', 'this week', 'next 7 days', a weekday like 'saturday', or YYYY-MM-DD. Defaults to today." };
const FILTERS = {
  start_date: { type: "string", description: "Range start, YYYY-MM-DD (instead of 'when')." },
  end_date: { type: "string", description: "Range end, YYYY-MM-DD, at most 14 days after start." },
  category: { type: "string", description: "A category from list_categories, e.g. comedy, music, clubbing, art, family, food, outdoors, theater." },
  free_only: { type: "boolean", description: "Only free events." },
  max_price: { type: "number", description: "Only events whose lowest listed price is at most this many dollars (unknown prices are excluded)." },
  query: { type: "string", description: "Words to match in the title, venue or source, e.g. 'jazz', 'trivia', 'Caveat'." },
  limit: { type: "integer", minimum: 1, maximum: MAX_LIMIT, description: "Maximum results (default 20)." },
};

export const TOOLS = [
  {
    name: "search_events",
    title: "Search events",
    description: "Find upcoming events in NYC, the Boston area or the SF Bay Area by date, area, category, price or keywords. Use for questions like 'free comedy in Brooklyn tonight', 'family events in Cambridge this weekend' or 'live music in Oakland on Saturday'.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM, when: WHEN_PARAM, area: { type: "string", description: "NYC borough (manhattan, brooklyn, queens, bronx, staten_island), Boston-area city (boston, cambridge, somerville), or Bay Area region (sf, east_bay, peninsula, south_bay, north_bay). See list_areas." }, neighborhood: { type: "string", description: "Neighborhood or town name to match, e.g. 'Williamsburg', 'Lower East Side', 'Jamaica Plain', 'Mission', 'Oakland'." }, after_hour: { type: "integer", minimum: 0, maximum: 23, description: "Only events starting at or after this local hour (e.g. 18 for evening)." }, ...FILTERS }, required: ["city"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
  {
    name: "events_near",
    title: "Events near a place",
    description: "Find events near a point (lat/lng) or a neighborhood name, sorted by distance. Use for 'what's on near me / near Prospect Park / near Harvard Square / near the Mission'.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM, lat: { type: "number" }, lng: { type: "number" }, near: { type: "string", description: "Neighborhood, town, landmark or venue name to center on when lat/lng aren't known, e.g. 'Mission', 'Golden Gate Park', 'Palo Alto'." }, radius_miles: { type: "number", description: "Default 1, max 5." }, when: WHEN_PARAM, ...FILTERS }, required: ["city"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
  {
    name: "get_event",
    title: "Get event",
    description: "Full listing for one event by its id (from search results), within the next two weeks.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM, id: { type: "string" }, date: { type: "string", description: "YYYY-MM-DD the event is on, if known (faster)." } }, required: ["city", "id"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
  {
    name: "list_categories",
    title: "List categories",
    description: "Event categories with counts for the next three weeks.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM }, required: ["city"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
  {
    name: "list_areas",
    title: "List areas",
    description: "Areas (NYC boroughs; Boston/Cambridge/Somerville; or SF Bay Area regions) with event counts for the next three weeks.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM }, required: ["city"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
];

function applyFilters(evs, args, tonight, tz = TZ) {
  const q = norm(args.query);
  const cat = norm(args.category);
  let area = norm(args.area).replace(/ /g, "_");
  let hood = norm(args.neighborhood);
  if (area && CITIES[args.city] && CITIES[args.city].areas) {
    area = AREA_ALIASES[area] || area;
    if (!CITIES[args.city].areas[area]) { hood = hood || area.replace(/_/g, " "); area = ""; }   // a town, not a region
  }
  return evs.filter((ev) => {
    if (cat && norm(ev.category) !== cat) return false;
    if (area && (ev.area || "") !== area) return false;
    if (hood && !norm(`${ev.neighborhood} ${ev.address} ${ev.venue}`).includes(hood)) return false;
    if (args.free_only && !ev.free) return false;
    if (args.max_price != null) { const p = minPrice(ev); if (p == null || p > args.max_price) return false; }
    if (q && !q.split(/\s+/).every((w) => norm(`${ev.title} ${ev.venue} ${ev.source} ${ev.category}`).includes(w))) return false;
    const hour = ev.time_known === false ? null : localParts(new Date(ev.start), tz).hour;
    if (args.after_hour != null && (hour == null || hour < args.after_hour)) return false;
    if (tonight && (hour == null || hour < 17)) return false;
    if (new Date(ev.start) < new Date(Date.now() - 2 * 3600 * 1000)) return false;
    return true;
  });
}

function result(city, items, header, structured) {
  const site = CITIES[city].site;
  const text = items.length
    ? `${header}\n${items.map((e) => lineFor(e, city)).join("\n")}\n\nListings from ${site} — share each event's link; details can change, so check the event page.`
    : `${header}\nNo matching events. Try a wider date range, another area, or fewer filters.`;
  return { content: [{ type: "text", text }], structuredContent: { city, count: items.length, events: items.map((e) => listing(e, city)), ...structured } };
}

async function centerFor(env, city, args) {
  if (args.lat != null && args.lng != null) return { lat: args.lat, lng: args.lng, label: `${args.lat}, ${args.lng}` };
  const want = norm(args.near);
  if (!want) return null;
  const place = placeFor(city, args.near);   // a known neighbourhood/town/landmark: its own centre
  if (place && place.ambiguous) throw new ToolError(place.ambiguous);
  if (place) return { lat: place.lat, lng: place.lng, label: place.name };
  const today = localParts(new Date(), CITIES[city].tz).date;
  const evs = await eventsBetween(env, city, today, addDays(today, 6));
  const pts = evs.filter((e) => e.lat != null && norm(`${e.neighborhood} ${e.venue} ${e.address}`).includes(want));
  if (!pts.length) return null;
  const lat = pts.reduce((s, e) => s + e.lat, 0) / pts.length, lng = pts.reduce((s, e) => s + e.lng, 0) / pts.length;
  return { lat, lng, label: args.near };
}

export async function callTool(env, name, args = {}) {
  const city = normCity(args.city);
  if (!CITIES[city]) throw new ToolError(`city must be one of: ${Object.keys(CITIES).join(", ")} (sf = San Francisco Bay Area)`);
  args = { ...args, city };
  const tz = CITIES[city].tz;
  const limit = Math.min(Math.max(Number(args.limit) || 20, 1), MAX_LIMIT);

  if (name === "list_categories" || name === "list_areas") {
    const index = await kvJson(env, `${city}:index`);
    if (!index) throw new ToolError("Listings are being refreshed; try again shortly.");
    const map = name === "list_categories" ? index.categories : index.areas;
    const text = `${name === "list_categories" ? "Categories" : "Areas"} in ${CITIES[city].label}, ${index.first_day} to ${index.last_day} (event counts):\n` +
      Object.entries(map).map(([k, v]) => `- ${k}: ${v}`).join("\n");
    return { content: [{ type: "text", text }], structuredContent: { city, first_day: index.first_day, last_day: index.last_day, counts: map, generated_at: index.generated_at } };
  }

  if (name === "get_event") {
    const today = localParts(new Date(), tz).date;
    const from = /^\d{4}-\d{2}-\d{2}$/.test(args.date || "") ? args.date : today;
    const to = /^\d{4}-\d{2}-\d{2}$/.test(args.date || "") ? args.date : addDays(today, MAX_DAYS - 1);
    const ev = (await eventsBetween(env, city, from, to)).find((e) => e.id === args.id);
    if (!ev) throw new ToolError(`No upcoming event with id ${args.id}. Ids come from search_events results.`);
    return { content: [{ type: "text", text: `${lineFor(ev, city)}\nAddress: ${ev.address || "see event page"}\nSource: ${ev.source || CITIES[city].site}` }], structuredContent: listing(ev, city) };
  }

  const { from, to, tonight } = resolveDates(args, new Date(), tz);
  let evs = applyFilters(await eventsBetween(env, city, from, to), args, tonight, tz);
  const range = from === to ? from : `${from} to ${to}`;

  if (name === "events_near") {
    const center = await centerFor(env, city, args);
    if (!center) throw new ToolError("Give lat/lng, or a 'near' neighborhood or venue name that appears in the listings.");
    const radius = Math.min(Math.max(Number(args.radius_miles) || 1, 0.1), 5);
    evs = evs.filter((e) => e.lat != null).map((e) => ({ ...e, distance_miles: Math.round(milesBetween(center, e) * 10) / 10 }))
      .filter((e) => e.distance_miles <= radius).sort((a, b) => a.distance_miles - b.distance_miles || a.start.localeCompare(b.start));
    const total = evs.length;
    return result(city, evs.slice(0, limit), `${total} events within ${radius} mi of ${center.label} in ${CITIES[city].label}, ${range}${total > limit ? ` (showing ${limit})` : ""}:`, { center, radius_miles: radius, total });
  }

  if (name === "search_events") {
    evs.sort((a, b) => a.start.localeCompare(b.start));
    const total = evs.length;
    return result(city, evs.slice(0, limit), `${total} events in ${CITIES[city].label}, ${range}${total > limit ? ` (showing the first ${limit}; narrow with area, category or query)` : ""}:`, { from, to, total });
  }

  throw new ToolError(`Unknown tool: ${name}`);
}

class ToolError extends Error {}

// ---------- MCP JSON-RPC over HTTP ----------

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Accept, Authorization, Mcp-Session-Id, Mcp-Protocol-Version, Mcp-Method, Mcp-Name, Last-Event-ID",
  "Access-Control-Expose-Headers": "Mcp-Session-Id",
};

function json(body, status = 200, extra = {}) {
  return new Response(body == null ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...CORS, ...extra } });
}

export async function handleRpc(env, msg) {
  const { id, method, params = {} } = msg || {};
  const isNotification = id === undefined || id === null;
  const reply = (result) => ({ jsonrpc: "2.0", id, result });
  const fail = (code, message) => ({ jsonrpc: "2.0", id: isNotification ? null : id, error: { code, message } });
  if (!msg || msg.jsonrpc !== "2.0" || typeof method !== "string") return fail(-32600, "Invalid Request");
  if (method.startsWith("notifications/")) return null;
  try {
    switch (method) {
      case "initialize": {
        const asked = params.protocolVersion;
        return reply({ protocolVersion: PROTOCOL_VERSIONS.includes(asked) ? asked : PROTOCOL_VERSIONS[0],
          capabilities: { tools: { listChanged: false } }, serverInfo: SERVER_INFO, instructions: INSTRUCTIONS });
      }
      case "ping":
        return reply({});
      case "tools/list":
        return reply({ tools: TOOLS });
      case "tools/call": {
        if (!TOOLS.some((t) => t.name === params.name)) return fail(-32602, `Unknown tool: ${params.name}`);
        try {
          return reply(await callTool(env, params.name, params.arguments || {}));
        } catch (e) {
          if (e instanceof ToolError) return reply({ content: [{ type: "text", text: e.message }], isError: true });
          throw e;
        }
      }
      case "resources/list": return reply({ resources: [] });
      case "prompts/list": return reply({ prompts: [] });
      default:
        return fail(-32601, `Method not found: ${method}`);
    }
  } catch (e) {
    console.log("rpc error", method, String(e && e.stack || e));
    return fail(-32603, "Internal error");
  }
}

// ---------- MCP 2026-07-28 (stateless) + the skills extension ----------
// Requests carry their revision in params._meta (and the MCP-Protocol-Version header). Legacy clients
// keep the initialize handshake above; nothing here changes their responses.

const skillUri = (name) => `skill://${name}/SKILL.md`;

function skillFrontmatter(text) {
  const m = text.match(/^---\n([\s\S]*?)\n---/);
  const out = {};
  for (const line of (m ? m[1] : "").split("\n")) {
    const kv = line.match(/^([A-Za-z_][\w-]*):\s*(.*)$/);
    if (kv) out[kv[1]] = kv[2].trim();
  }
  return out;
}

const skillCache = new Map();
async function skillEntry(name) {
  if (!skillCache.has(name)) {
    const text = SKILLS[name];
    const bytes = new TextEncoder().encode(text);
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const hex = Array.from(hash, (b) => b.toString(16).padStart(2, "0")).join("");
    skillCache.set(name, { uri: skillUri(name), frontmatter: skillFrontmatter(text),
      resources: [{ uri: skillUri(name), digest: `sha256:${hex}`, size: bytes.length }] });
  }
  return skillCache.get(name);
}

const skillByUri = (uri) => Object.keys(SKILLS).find((n) => skillUri(n) === uri);

export function requestVersion(msg) {
  const meta = msg && msg.params && msg.params._meta;
  return meta ? meta["io.modelcontextprotocol/protocolVersion"] : undefined;
}

// Returns { status, body } for one modern-era JSON-RPC message (null body for notifications).
export async function handleModernRpc(env, msg) {
  const { id, method, params = {} } = msg || {};
  const done = (result, cacheable = false) => ({ status: 200, body: { jsonrpc: "2.0", id, result: { resultType: "complete", ...result, ...(cacheable ? CACHEABLE : {}) } } });
  const fail = (status, code, message, data) => ({ status, body: { jsonrpc: "2.0", id: id ?? null, error: { code, message, ...(data ? { data } : {}) } } });
  if (!msg || msg.jsonrpc !== "2.0" || typeof method !== "string") return fail(400, -32600, "Invalid Request");
  const version = requestVersion(msg);
  if (!MODERN_VERSIONS.includes(version)) {
    return fail(400, -32022, "Unsupported protocol version", { supported: ALL_VERSIONS, requested: version ?? null });
  }
  if (id === undefined || id === null) return { status: 202, body: null };
  try {
    switch (method) {
      case "server/discover":
        return done({ supportedVersions: ALL_VERSIONS,
          capabilities: { tools: {}, resources: {}, extensions: { [SKILLS_EXT]: {} } },
          instructions: INSTRUCTIONS, _meta: { "io.modelcontextprotocol/serverInfo": SERVER_INFO } }, true);
      case "tools/list":
        return done({ tools: TOOLS }, true);
      case "tools/call": {
        if (!TOOLS.some((t) => t.name === params.name)) return fail(200, -32602, `Unknown tool: ${params.name}`);
        try {
          return done(await callTool(env, params.name, params.arguments || {}));
        } catch (e) {
          if (e instanceof ToolError) return done({ content: [{ type: "text", text: e.message }], isError: true });
          throw e;
        }
      }
      case "resources/list":
        return done({ resources: Object.keys(SKILLS).map((n) => ({ uri: skillUri(n), name: `${n}/SKILL.md`,
          title: `Skill: ${n}`, mimeType: "text/markdown" })) }, true);
      case "resources/read": {
        const name = skillByUri(params.uri);
        if (!name) return fail(200, -32602, `Resource not found: ${params.uri}`);
        return done({ contents: [{ uri: params.uri, mimeType: "text/markdown", text: SKILLS[name] }] }, true);
      }
      case "skills/list":
        return done({ skills: await Promise.all(Object.keys(SKILLS).map(skillEntry)) }, true);
      case "skills/get": {
        const name = skillByUri(params.uri);
        if (!name) return fail(200, -32602, `Skill not found: ${params.uri}`);
        return done({ skill: await skillEntry(name) }, true);
      }
      default:
        return fail(404, -32601, `Method not found: ${method}`);
    }
  } catch (e) {
    console.log("rpc error", method, String(e && e.stack || e));
    return fail(200, -32603, "Internal error");
  }
}

// Standard headers must agree with the body when present (the body is the source of truth).
function headerMismatch(request, msg) {
  const h = (k) => request.headers.get(k);
  const version = requestVersion(msg);
  if (h("MCP-Protocol-Version") && version && h("MCP-Protocol-Version") !== version) return "MCP-Protocol-Version";
  if (h("Mcp-Method") && h("Mcp-Method") !== msg.method) return "Mcp-Method";
  const name = msg.params && (msg.method === "resources/read" ? msg.params.uri : msg.params.name);
  if (h("Mcp-Name") && ["tools/call", "resources/read", "prompts/get"].includes(msg.method) && h("Mcp-Name") !== name) return "Mcp-Name";
  return null;
}

function isModern(request, msg) {
  if (!msg || Array.isArray(msg) || msg.method === "initialize") return false;
  const v = requestVersion(msg) || request.headers.get("MCP-Protocol-Version");
  return Boolean(v) && !PROTOCOL_VERSIONS.includes(v);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    // ChatGPT app directory domain check: the token from OpenAI's portal, as plain text. Set it with
    //   npx wrangler secret put OPENAI_APPS_CHALLENGE
    if (url.pathname === "/.well-known/openai-apps-challenge" && request.method === "GET") {
      return env.OPENAI_APPS_CHALLENGE
        ? new Response(String(env.OPENAI_APPS_CHALLENGE).trim(), { headers: { "Content-Type": "text/plain; charset=utf-8", ...CORS } })
        : json({ error: "not found" }, 404);
    }
    if (url.pathname === "/" && request.method === "GET") {
      return json({ name: SERVER_INFO.title, mcp_endpoint: `${url.origin}/mcp`, transport: "streamable-http", tools: TOOLS.map((t) => t.name),
        cities: CITIES, docs: "https://nycfunevents.com/support/#assistant", privacy_policy: "https://nycfunevents.com/privacy/",
        terms_of_service: "https://nycfunevents.com/terms/", contact: "hello@nycfunevents.com" });
    }
    // Plain read-only JSON for non-MCP clients (the Notion Worker sync):
    // /v1/<city>/index.json (city: nyc, boston, sf) and /v1/<city>/days/YYYY-MM-DD.json
    const rest = url.pathname.match(/^\/v1\/(nyc|boston|sf)\/(?:(index)|days\/(\d{4}-\d{2}-\d{2}))\.json$/);
    if (rest && request.method === "GET") {
      const value = await kvJson(env, rest[2] ? `${rest[1]}:index` : `${rest[1]}:day:${rest[3]}`);
      return value ? json(value, 200, { "Cache-Control": "public, max-age=300" }) : json({ error: "not found" }, 404);
    }
    if (url.pathname !== "/mcp") return json({ error: "not found" }, 404);
    if (request.method === "GET") return json({ error: "This server does not open an SSE stream; POST JSON-RPC to /mcp." }, 405, { Allow: "POST" });
    if (request.method === "DELETE") return new Response(null, { status: 204, headers: CORS });
    if (request.method !== "POST") return json({ error: "method not allowed" }, 405);
    let body;
    try { body = await request.json(); } catch { return json({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }, 400); }
    if (isModern(request, body)) {
      const bad = headerMismatch(request, body);
      if (bad) return json({ jsonrpc: "2.0", id: body.id ?? null, error: { code: -32020, message: `${bad} header does not match the request body` } }, 400);
      const { status, body: out } = await handleModernRpc(env, body);
      return out ? json(out, status) : new Response(null, { status: 202, headers: CORS });
    }
    if (Array.isArray(body)) {
      const out = (await Promise.all(body.map((m) => handleRpc(env, m)))).filter(Boolean);
      return out.length ? json(out) : new Response(null, { status: 202, headers: CORS });
    }
    const out = await handleRpc(env, body);
    return out ? json(out) : new Response(null, { status: 202, headers: CORS });
  },
};
