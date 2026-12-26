// MCP connector for NYC Fun Events (and its SF Bay Area page) and Wicked Boston Events.
//
// A remote MCP server (Streamable HTTP transport, JSON responses) on Cloudflare Workers. It reads
// the day files that each site's build publishes to Workers KV (see export_api.py and
// scripts/publish_api_kv.py): "<city>:index" and "<city>:day:YYYY-MM-DD".
//
// Cities: nyc, boston, sf. Each city's dates and times are local to it (SF is Pacific time).
// Tools (all read-only): search_events, events_near, get_event, list_categories, list_areas, make_reddit_post.
// Results are the short public listing with a link back to each event's own page.

import { flatWords, nearWord } from "./near_words.js";
import { SKILLS } from "./skills.js";
import { placeFor } from "./places.js";
import { REDDIT_MAX_CHARS, collapseRepeats, defaultCount, isRoutine, postLength, postableLink, rankPicks, redditPost } from "./reddit_post.js";

const SERVER_INFO = { name: "nyc-boston-events", title: "NYC Fun Events, Wicked Boston Events & SF Bay Area", version: "1.6.0" };
const PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"];   // legacy era: initialize handshake
const MODERN_VERSIONS = ["2026-07-28"];                                    // stateless: server/discover, per-request _meta
const ALL_VERSIONS = [...MODERN_VERSIONS, ...PROTOCOL_VERSIONS];
const CACHEABLE = { ttlMs: 5 * 60 * 1000, cacheScope: "public" };
const SKILLS_EXT = "io.modelcontextprotocol/skills";
const CITIES = {
  nyc: { label: "New York City", place: "NYC", brand: "NYC Fun Events", home: "https://www.nycfunevents.com/", site: "https://nycfunevents.com", tz: "America/New_York" },
  boston: { label: "Boston area (Boston, Cambridge, Somerville and nearby)", place: "the Boston area", brand: "Wicked Boston Events", home: "https://www.wickedbostonevents.com/",
    site: "https://www.wickedbostonevents.com", tz: "America/New_York" },
  sf: { label: "SF Bay Area (San Francisco, East Bay, Peninsula, South Bay, North Bay)", place: "the SF Bay Area", brand: "SF Bay Area Fun Events",
    home: "https://www.nycfunevents.com/sanfrancisco/", site: "https://nycfunevents.com/sanfrancisco",
    tz: "America/Los_Angeles", areas: { sf: "San Francisco", east_bay: "East Bay", peninsula: "Peninsula", south_bay: "South Bay", north_bay: "North Bay" } },
};
// What people (and models) call each city, beyond its key.
const CITY_ALIASES = { "new york": "nyc", "new york city": "nyc", ny: "nyc", "san francisco": "sf", sanfrancisco: "sf",
  "san francisco bay area": "sf", "bay area": "sf", "sf bay area": "sf", sfo: "sf" };
// Other names for the Bay Area regions the listings use. Any other SF "area" (Oakland, Berkeley, San Jose)
// is matched against the venue/address text, like a neighborhood.
const AREA_ALIASES = { san_francisco: "sf", sf_city: "sf", eastbay: "east_bay", southbay: "south_bay", silicon_valley: "south_bay",
  northbay: "north_bay", marin: "north_bay", north_bay_marin: "north_bay" };
const HOOD_ALIASES = { "bed stuy": "bedford stuyvesant", bedstuy: "bedford stuyvesant", les: "lower east side", ues: "upper east side",
  uws: "upper west side", fidi: "financial district", lic: "long island city" };
// The site's own pages that list a whole category or area, for a result's "see all" link. Paths are under the
// city's `home`; each one is a hub page the site builds (seo.HUBS, Boston's template.HUBS, sf_hubs.SF_HUBS).
const PAGES = {
  nyc: {
    categories: { music: "music", comedy: "comedy", theater: "theater", film: "film", clubbing: "dance-parties", "dance parties": "dance-parties", family: "kids-family",
      markets: "markets-festivals", outdoors: "outdoors", art: "art", books: "books", food: "food-drink", gaming: "board-games",
      tech: "tech", talks: "talks", classical: "classical", dance: "dance", fitness: "fitness" },
    areas: { manhattan: "manhattan", brooklyn: "brooklyn", queens: "queens", bronx: "bronx", staten_island: "staten-island" },
    hoods: true,   // /neighborhoods/<slug>/
  },
  boston: {
    categories: { music: "music", comedy: "comedy", theater: "theater", film: "film", clubbing: "dance-parties", "dance parties": "dance-parties", family: "kids-family",
      markets: "markets-festivals", art: "art", books: "book", food: "food-drink", gaming: "board-games", tech: "tech",
      talks: "talks", trivia: "trivia", classical: "classical", dance: "dance", fitness: "fitness" },
    areas: { boston: "boston", cambridge: "cambridge", somerville: "somerville" },
  },
  sf: {
    categories: { music: "live-music", comedy: "comedy", theater: "theater", film: "film", clubbing: "edm", "dance parties": "edm", markets: "markets",
      art: "art", books: "books", gaming: "trivia-board-games", tech: "tech", outdoors: "outdoors", dance: "dance", karaoke: "karaoke" },
    areas: { sf: "sf-city", east_bay: "east-bay", peninsula: "peninsula", south_bay: "south-bay", north_bay: "north-bay" },
  },
};
const TZ = CITIES.nyc.tz;   // default when no city is given
const MAX_LIMIT = 50;
const MAX_DAYS = 14;
const POST_MAX = 150;   // events in one make_reddit_post

const INSTRUCTIONS =
  "Live listings of things to do in New York City, the Boston area and the San Francisco Bay Area (concerts, " +
  "comedy, nightlife, theater, markets, family, free events and more), refreshed from hundreds of venue calendars. " +
  "Use search_events for 'what's on' questions, events_near for location questions and make_reddit_post to write up " +
  "an area and date range as a Reddit post. Dates and times are " +
  "local to the city (America/New_York for nyc and boston, America/Los_Angeles for sf). Results come best first. " +
  "Always give users the event's link (its page on the listings site, which links on to tickets) and mention the source site.";

// ---------- small helpers ----------

const FORMATTERS = new Map();   // building an Intl.DateTimeFormat is slow: one per time zone
function localParts(d = new Date(), tz = TZ) {
  let f = FORMATTERS.get(tz);
  if (!f) FORMATTERS.set(tz, f = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", weekday: "short", hour: "2-digit", hour12: false }));
  const p = Object.fromEntries(f.formatToParts(d).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, weekday: p.weekday, hour: Number(p.hour) % 24 };
}

/** An event's local date and hour. The day files write each start in the city's own offset
 * ("2026-12-22T19:00:00-05:00"), so read them off the text; anything else goes through the time zone. */
function startParts(ev, tz) {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):\d{2}(?::\d{2}(?:\.\d+)?)?[+-]\d{2}:\d{2}$/.exec(ev.start || "");
  if (m) return { date: m[1], hour: Number(m[2]) };
  const p = localParts(new Date(ev.start), tz);
  return { date: p.date, hour: p.hour };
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

/** The entries of an event's `neighborhoods` (every area page it is listed on, borders included) that are `hood`.
 * Whole names only: "dumbo" must not match everything in "Downtown Brooklyn-DUMBO-Boerum Hill". */
function hoodEntries(ev, hood) {
  return (ev.neighborhoods || []).filter((n) => norm(n) === hood || n.split(" & ").some((part) => norm(part) === hood));
}

function wantedHood(args) {
  const h = norm(args.neighborhood);
  return HOOD_ALIASES[h] || h;
}

function listing(ev, city) {
  const out = { id: ev.id, city, title: ev.title, start: ev.start, venue: ev.venue, area: ev.area, neighborhood: ev.neighborhood,
    address: ev.address, price: ev.price, free: ev.free || undefined, category: ev.category, url: ev.url, source: ev.source,
    genres: ev.dance && ev.dance.length ? ev.dance.map((g) => GENRE_NAMES[g] || g) : undefined,
    sold_out: ev.sold_out || undefined, time_known: ev.time_known === false ? false : undefined, distance_miles: ev.distance_miles,
    venue_page: venuePage(ev, city) };
  const page = eventPage(ev, city);
  if (page) { out.url = page; out.source_url = ev.url; }   // the site's own page first; it links on to the source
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

function lineFor(ev, city, withVenue = false) {
  const t = new Date(ev.start);
  const when = new Intl.DateTimeFormat("en-US", { timeZone: (CITIES[city] || CITIES.nyc).tz, weekday: "short", month: "short", day: "numeric",
    ...(ev.time_known === false ? {} : { hour: "numeric", minute: "2-digit" }) }).format(t);
  const venue = ev.venue && !norm(ev.title).includes(norm(ev.venue)) ? ev.venue : null;
  const area = ev.neighborhood || areaLabel(ev.area, city);
  const where = venue ? ` @ ${[venue, area].filter(Boolean).join(", ")}` : area ? ` · ${area}` : "";
  const extras = [ev.price, ev.sold_out ? "SOLD OUT" : null, ev.distance_miles != null ? `${ev.distance_miles} mi` : null].filter(Boolean).join(" · ");
  const vpage = withVenue && venuePage(ev, city);
  const page = eventPage(ev, city);
  const link = page ? `${page} (tickets/source: ${ev.url})` : ev.url;
  return `- ${when} — ${ev.title}${where}${extras ? ` (${extras})` : ""} ${link}${vpage ? ` · venue page ${vpage}` : ""} [id ${ev.id}]`;
}

// ---------- data access (KV with a per-isolate cache) ----------

const memo = new Map();
export function clearCache() { memo.clear(); }   // tests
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
// Genres of a dance party: dance_hub.GENRES' keys, as the day files give them in an event's `dance`.
const DANCE_GENRES = { house: "House", techno: "Techno", disco: "Disco & funk", bass: "Bass, D&B & garage", trance: "EDM & trance",
  electronic: "All electronic (house, techno, bass, trance and the rest)", latin: "Reggaeton & Latin", afrobeats: "Afrobeats & amapiano", caribbean: "Soca, dancehall & reggae", hiphop: "Hip-hop & R&B",
  bollywood: "Bollywood & desi", kpop: "K-pop, J-pop & city pop", arabic: "Arabic & Middle Eastern", pop: "Pop, 2000s & themes", emo: "Emo, indie & rock",
  goth: "Goth & darkwave", social: "Salsa, swing & line dance" };
const GENRE_KEYS = { trance: ["edm"], electronic: ["house", "techno", "bass", "edm", "electronic"], afrobeats: ["afro"] };   // else the name itself
const GENRE_NAMES = { edm: "trance", afro: "afrobeats" };   // the site's key -> the name used here
const GENRE_ALIASES = { edm: "electronic", "electronic music": "electronic", rave: "electronic", "drum and bass": "bass", "drum & bass": "bass", dnb: "bass", "d&b": "bass", dubstep: "bass",
  garage: "bass", jungle: "bass", "deep house": "house", "tech house": "house", "afro house": "house", funk: "disco", reggaeton: "latin", perreo: "latin", amapiano: "afrobeats", afrobeat: "afrobeats",
  afro: "afrobeats", soca: "caribbean", dancehall: "caribbean", reggae: "caribbean", "hip hop": "hiphop", "r&b": "hiphop", rnb: "hiphop", rap: "hiphop", desi: "bollywood", bhangra: "bollywood",
  "k pop": "kpop", "j pop": "kpop", jpop: "kpop", "middle eastern": "arabic", y2k: "pop", "2000s": "pop", indie: "emo", rock: "emo", darkwave: "goth", salsa: "social", bachata: "social", swing: "social", "line dance": "social" };
const isDanceParties = (cat) => /^(?:dance|club) (?:part(?:y|ies)|nights?)$|^(?:raves?|dj (?:parties|nights))$/.test(cat);

const FILTERS = {
  start_date: { type: "string", description: "Range start, YYYY-MM-DD (instead of 'when')." },
  end_date: { type: "string", description: "Range end, YYYY-MM-DD, at most 14 days after start." },
  category: { type: "string", description: "A category from list_categories, e.g. comedy, music, art, family, food, outdoors, theater. Use 'dance parties' for club nights, raves, DJ nights and day parties: in NYC it is the full list on the site's Dance Parties page, whichever category each was filed under." },
  genre: { type: "string", enum: Object.keys(DANCE_GENRES), description: "Dance parties of one genre (NYC only; implies category 'dance parties'). For EDM in general use electronic. Many parties list no genre; the result says how many." },
  free_only: { type: "boolean", description: "Only free events." },
  max_price: { type: "number", description: "Only events whose lowest listed price is at most this many dollars (unknown prices are excluded)." },
  query: { type: "string", description: "Words to match in the title, venue or source, e.g. 'jazz', 'trivia', 'Caveat'." },
  limit: { type: "integer", minimum: 1, maximum: MAX_LIMIT, description: "Maximum results (default 20)." },
};

const PAGE_PARAM = { type: "integer", minimum: 1, description: "Which page of results (default 1). Keep every other argument the same; the result gives `pages` and `next_page` until the last one." };

export const TOOLS = [
  {
    name: "search_events",
    title: "Search events",
    description: "Find upcoming events in NYC, the Boston area or the SF Bay Area by date, area, category, price or keywords, best picks first, up to 50 per page. For all dance parties in a date range, use category 'dance parties' and go through the pages. Use for questions like 'free comedy in Brooklyn tonight', 'family events in Cambridge this weekend' or 'live music in Oakland on Saturday'.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM, when: WHEN_PARAM, area: { type: "string", description: "NYC borough (manhattan, brooklyn, queens, bronx, staten_island), Boston-area city (boston, cambridge, somerville), or Bay Area region (sf, east_bay, peninsula, south_bay, north_bay). See list_areas." }, neighborhood: { type: "string", description: "Neighborhood or town name to match, e.g. 'Williamsburg', 'Lower East Side', 'Jamaica Plain', 'Mission', 'Oakland'." }, after_hour: { type: "integer", minimum: 0, maximum: 23, description: "Only events starting at or after this local hour (e.g. 18 for evening)." }, sort: { type: "string", enum: ["best", "time"], description: "'best' (default): the strongest picks first, spread across venues and days. 'time': in start order." }, ...FILTERS, page: PAGE_PARAM }, required: ["city"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
  {
    name: "events_near",
    title: "Events near a place",
    description: "Find events near a point (lat/lng) or a neighborhood name, best picks first (or nearest first with sort 'distance'). Use for 'what's on near me / near Prospect Park / near Harvard Square / near the Mission'.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM, lat: { type: "number" }, lng: { type: "number" }, near: { type: "string", description: "Neighborhood, town, landmark or venue name to center on when lat/lng aren't known, e.g. 'Mission', 'Golden Gate Park', 'Palo Alto'." }, radius_miles: { type: "number", description: "Default 1, max 5." }, when: WHEN_PARAM, sort: { type: "string", enum: ["best", "distance"], description: "'best' (default): the strongest picks within the radius first. 'distance': nearest first." }, ...FILTERS, page: PAGE_PARAM }, required: ["city"] },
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
  {
    name: "make_reddit_post",
    title: "Make a Reddit post",
    description: "Write up the events in one neighborhood, borough or city over a date range as a ready-to-paste Reddit post in Markdown: a title, then one line per event (link, venue, time, price) under a heading for each day. Use when someone, e.g. a subreddit moderator, wants a weekly events post or a Markdown list of events. It only returns text; it never posts to Reddit. Routine listings (weekly trivia, classes, group runs, support groups), sold-out events and links Reddit posts avoid (Eventbrite, Posh, social and aggregator pages) are left out and counted. The strongest events are kept: roundup picks, venues the site's roundups keep choosing, then one-off events.",
    inputSchema: { type: "object", properties: { city: CITY_PARAM, neighborhood: { type: "string", description: "Neighborhood or town the post is about, e.g. 'Crown Heights', 'Jamaica Plain', 'Oakland'." }, area: { type: "string", description: "Instead of a neighborhood: an NYC borough, Boston-area city or Bay Area region. See list_areas." }, when: { ...WHEN_PARAM, description: WHEN_PARAM.description.replace("Defaults to today.", "Defaults to the next 7 days.") }, ...FILTERS, limit: { type: "integer", minimum: 1, maximum: POST_MAX, description: "How many events to list, strongest first (default about 25 for a week). The result says how many more there are." }, exclude: { type: "array", items: { type: "string" }, description: "Leave out events whose title, venue or category contains any of these words, e.g. ['Anyone Comics', 'clubbing']." }, include_routine: { type: "boolean", description: "Also list weekly trivia, classes, group runs, support groups and the like (default false)." }, include_site_link: { type: "boolean", description: "Include the one line crediting the listings site (default true)." } }, required: ["city"] },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
];

/** The events for a post about `hood`. Stricter than search, where a stray extra hit is harmless: the map pin's areas
 * decide when the city has that area, then the feed's own tag, and the address only when there's neither. */
function inHood(evs, hood) {
  const known = evs.some((ev) => hoodEntries(ev, hood).length);
  return evs.filter((ev) => {
    if (known && ev.neighborhoods && ev.neighborhoods.length) return hoodEntries(ev, hood).length > 0;
    if (ev.neighborhood) return norm(ev.neighborhood).includes(hood);
    return norm(`${ev.address} ${ev.venue}`).includes(hood);
  });
}

const THE_PLACES = /^(?:bronx|(?:upper|lower) (?:east|west) side|(?:east|west) village|financial district|mission|(?:east|south|north) bay|peninsula|(?:north|south|west) end|tenderloin|castro)$/i;
function withThe(name) { return THE_PLACES.test(name) ? `the ${name}` : name; }

/** The /neighborhoods/<slug>/ page for one of an event's `neighborhoods` entries. Page addresses follow
 * venue_pages.venue_slug, except this one page named for two places. */
function hoodUrl(city, entry) {
  const slug = entry === "Prospect Heights & Prospect Park" ? "prospect-heights"
    : entry.toLowerCase().replace(/&/g, " and ").replace(/['’]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return slug ? `${CITIES[city].home}neighborhoods/${slug}/` : null;
}

/** The event's venue page on the site, when the site has one that lists it (NYC: the day files' venue_slug). */
export function venuePage(ev, city) {
  return city === "nyc" && ev.venue_slug && /^[a-z0-9-]+$/.test(ev.venue_slug) ? `${CITIES.nyc.home}venues/${ev.venue_slug}/` : undefined;
}

/** The event's own page on the site (/e/<slug>/), when the build wrote one (export_api's `page_slug`). */
export function eventPage(ev, city) {
  return (city === "nyc" || city === "boston") && ev.page_slug && /^[a-z0-9-]+$/.test(ev.page_slug)
    ? `${CITIES[city].home}e/${ev.page_slug}/` : undefined;
}

/** Best first, with the Reddit post's ranking (reddit_post.rankPicks: event_rank's `rank`, routine listings last,
 * repeats of a venue or day count a little less, each day's best before any day's second). Only the strongest few
 * hundred go through the diversity pass, so a two-week search stays cheap. Sold-out events sink. */
export function bestFirst(evs, city, most, pageSize = most) {
  const tz = (CITIES[city] || CITIES.nyc).tz;
  const picks = evs.map((ev) => ({ ev, title: ev.title, url: ev.url, venue: ev.venue, category: ev.category,
    date: startParts(ev, tz).date, rank: (ev.rank == null ? 50 : ev.rank) - (ev.sold_out ? 40 : 0) }));
  const keep = Math.max(pageSize * 8, 300);   // from the page size, so every page is cut from the same order
  let pool = picks;
  if (picks.length > keep) {
    // Strongest by rank first (cheap), then the routine check (regexes) only on those candidates.
    const byRank = [...picks].sort((a, b) => b.rank - a.rank);
    const cands = new Set(byRank.slice(0, keep * 2)), perDay = {};
    for (const p of byRank) if ((perDay[p.date] = (perDay[p.date] || 0) + 1) <= 3) cands.add(p);   // every day's best stays in
    const scored = [...cands].map((p) => [p, p.rank - (isRoutine(p) ? 100 : 0)]).sort((a, b) => b[1] - a[1]);
    const chosen = new Set(scored.slice(0, keep).map(([p]) => p)), seen = {};
    for (const [p] of scored) if ((seen[p.date] = (seen[p.date] || 0) + 1) <= 3) chosen.add(p);
    pool = picks.filter((p) => chosen.has(p));
  }
  const out = rankPicks(pool, most, { linkPenalty: false }).map((p) => p.ev);
  if (out.length < most && pool.length < picks.length) {   // a far page: what wasn't in the pool, strongest first
    const used = new Set(pool);
    out.push(...picks.filter((p) => !used.has(p)).sort((a, b) => b.rank - a.rank || a.ev.start.localeCompare(b.ev.start) || String(a.ev.id).localeCompare(String(b.ev.id)))
      .slice(0, most - out.length).map((p) => p.ev));
  }
  return out;
}

const capFirst = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** The site page that lists everything a search matched and more: a neighborhood, category, area, free or day page,
 * else the city's calendar. { url, label } */
export function seeAllPage(city, args, evs = []) {
  const c = CITIES[city], p = PAGES[city];
  let cat = norm(args.category);
  if (isDanceParties(cat)) cat = "dance parties";
  let area = norm(args.area).replace(/ /g, "_");
  if (c.areas) area = AREA_ALIASES[area] || area;
  const hood = wantedHood(args) || (area && !p.areas[area] ? area.replace(/_/g, " ") : "") || norm(args.near);
  if (hood && p.hoods) {
    const entries = evs.flatMap((ev) => hoodEntries(ev, hood));
    const entry = entries.find((n) => norm(n) === hood) || entries[0];
    const url = entry && hoodUrl(city, entry);
    if (url) return { url, label: `Events in ${withThe(entry.split(" & ").find((part) => norm(part) === hood) || entry)}` };
  }
  if (city === "nyc" && args.genre && cat === "dance parties") {
    const own = { electronic: "edm/", bollywood: "bollywood/", afrobeats: "afrobeats/" }[args.genre];
    return { url: `${c.home}${own || `dance-parties/#when=all&genre=${(GENRE_KEYS[args.genre] || [args.genre])[0]}`}`, label: `${DANCE_GENRES[args.genre].replace(/ \(.*/, "")} parties in ${c.place}` };
  }
  if (cat && p.categories[cat]) return { url: `${c.home}${p.categories[cat]}/`, label: `${capFirst(cat)} in ${c.place}` };
  if (area && p.areas[area]) return { url: `${c.home}${p.areas[area]}/`, label: `Events in ${withThe(areaLabel(area, city))}` };
  if (args.free_only) return { url: `${c.home}free/`, label: `Free events in ${c.place}` };
  const w = norm(args.when);
  if (w === "today" || w === "tonight") return { url: `${c.home}today/`, label: `Today in ${c.place}` };
  if (w === "this weekend" || w === "weekend") return { url: `${c.home}this-weekend/`, label: `This weekend in ${c.place}` };
  return { url: c.home, label: `All events in ${c.place}` };
}

/** What to call the post's area, and the page to credit (a neighborhood's own page when it has one). */
function postPlace(city, args, evs) {
  const c = CITIES[city];
  const area = norm(args.area).replace(/ /g, "_");
  let hood = wantedHood(args);
  if (!hood && area && c.areas && !c.areas[AREA_ALIASES[area] || area]) hood = area.replace(/_/g, " ");   // a town, as in applyFilters
  if (hood) {
    const entries = evs.flatMap((ev) => hoodEntries(ev, hood));
    const entry = entries.find((n) => norm(n) === hood) || entries[0];
    const name = entry ? entry.split(" & ").find((part) => norm(part) === hood) || entry
      : /[A-Z]/.test(args.neighborhood || "") && !HOOD_ALIASES[norm(args.neighborhood)] ? args.neighborhood.trim() : hood.replace(/(^|\s)\S/g, (x) => x.toUpperCase());
    const url = entry ? hoodUrl(city, entry) : null;
    return { hood, label: withThe(name), url: url || c.home, page: url ? name : null };
  }
  return { hood: "", label: area ? withThe(areaLabel(AREA_ALIASES[area] && c.areas ? AREA_ALIASES[area] : area, city)) : c.place, url: c.home };
}

function makeRedditPost(city, evs, args, from, to) {
  const c = CITIES[city];
  const place = postPlace(city, args, evs);
  if (place.hood) evs = inHood(evs, place.hood);
  const found = evs.length;
  const left = { routine: 0, sold_out: 0, link_not_postable: 0, excluded: 0, over_limit: 0 };
  const words = (Array.isArray(args.exclude) ? args.exclude : args.exclude ? [args.exclude] : []).map(norm).filter(Boolean);
  let picks = [];
  for (const ev of evs) {
    const at = localParts(new Date(ev.start), c.tz);
    // Say where it is only when that adds something: not the post's own area, the borough, or a tag the pin contradicts.
    const at_hood = norm(ev.neighborhood);
    const pinned = (ev.neighborhoods || []).flatMap((n) => n.split(/ & |-/)).map(norm);
    const adds = at_hood && !(place.hood && at_hood.includes(place.hood)) && at_hood !== norm(ev.area) && at_hood !== norm(place.label)
      && (!pinned.length || pinned.includes(at_hood) || pinned.join(" ").includes(at_hood) && at_hood.includes(" "));
    const tag = adds ? ev.neighborhood : null;
    const pick = { title: ev.title, url: ev.url, venue: ev.venue, date: at.date, time: ev.time_known === false ? null : new Intl.DateTimeFormat("en-GB", { timeZone: c.tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(ev.start)),
      price: ev.price, free: ev.free, category: ev.category, place: tag, rank: ev.rank };
    if (words.some((w) => norm(`${ev.title} ${ev.venue} ${ev.category}`).includes(w))) left.excluded++;
    else if (ev.sold_out || /\bsold[ -]?out\b/i.test(`${ev.title} ${ev.price}`)) left.sold_out++;
    else if (!args.include_routine && isRoutine(pick)) left.routine++;
    else if (!postableLink(ev.url)) left.link_not_postable++;
    else picks.push(pick);
  }
  picks = collapseRepeats(picks);
  const distinct = picks.length;
  const days = new Set(picks.map((p) => p.date)).size;
  let limit = Math.min(Math.max(Number(args.limit) || defaultCount(days), 1), POST_MAX), post;
  const best = rankPicks(picks, limit), all = picks;
  for (;;) {
    const keep = new Set(best.slice(0, limit));
    picks = all.filter((p) => keep.has(p));   // back in start order
    post = redditPost({ place: place.label, from, to, picks, site: args.include_site_link === false ? null : { name: c.brand, url: place.url, area: place.page } });
    if (postLength(post.body) <= REDDIT_MAX_CHARS || limit <= 1) break;
    limit = Math.floor(Math.min(limit, picks.length) * 0.9);
  }
  left.over_limit = distinct - picks.length;
  const range = from === to ? from : `${from} to ${to}`;
  const structured = { city, place: place.label, from, to, found, count: picks.length, left_out: left };
  if (!picks.length) {
    return { content: [{ type: "text", text: `No events to post for ${place.label}, ${range} (${found} found). Try a wider date range, another area, or include_routine.` }], structuredContent: structured };
  }
  const characters = postLength(post.body);
  const why = [[left.routine, "routine (weekly trivia, classes, group runs, support groups)"], [left.sold_out, "sold out"],
    [left.link_not_postable, "only an Eventbrite, Posh, social or aggregator link"], [left.excluded, "excluded by your words"],
    [left.over_limit, "weaker (a higher limit adds them, next strongest first)"]].filter(([n]) => n).map(([n, label]) => `${n} ${label}`).join("; ");
  const note = `${picks.length} events listed from ${found} listings in ${place.label}, ${range}.${why ? ` Left out: ${why}.` : ""} The post is ${characters.toLocaleString("en-US")} of the ${REDDIT_MAX_CHARS.toLocaleString("en-US")} characters Reddit allows. ` +
    "Not part of the post: give the person the title and the Markdown unchanged unless they ask for edits (in a code block or a .md file, so the formatting survives), " +
    "and suggest they trim it to their picks and check times on the event pages before posting.";
  return { content: [{ type: "text", text: `Title: ${post.title}\n\n${post.body}` }, { type: "text", text: note }], structuredContent: { ...structured, title: post.title, characters, max_characters: REDDIT_MAX_CHARS, markdown: post.body } };
}

function applyFilters(evs, args, tonight, tz = TZ) {
  const q = norm(args.query);
  const cat = norm(args.category);
  const dance = isDanceParties(cat), genres = args.genre ? GENRE_KEYS[args.genre] || [args.genre] : null;
  // Only NYC's build marks dance parties; elsewhere the nearest thing is the clubbing category.
  const marked = dance && evs.some((ev) => ev.dance);
  let area = norm(args.area).replace(/ /g, "_");
  let hood = wantedHood(args);
  if (area && CITIES[args.city] && CITIES[args.city].areas) {
    area = AREA_ALIASES[area] || area;
    if (!CITIES[args.city].areas[area]) { hood = hood || area.replace(/_/g, " "); area = ""; }   // a town, not a region
  }
  return evs.filter((ev) => {
    if (dance ? !(marked ? ev.dance : norm(ev.category) === "clubbing") : cat && norm(ev.category) !== cat) return false;
    if (genres && !(ev.dance || []).some((g) => genres.includes(g))) return false;
    if (area && (ev.area || "") !== area) return false;
    // A place on a border belongs to both sides: the single `neighborhood` tag names only one of them.
    if (hood && !norm(`${ev.neighborhood} ${ev.address} ${ev.venue}`).includes(hood) && !hoodEntries(ev, hood).length) return false;
    if (args.free_only && !ev.free) return false;
    if (args.max_price != null) { const p = minPrice(ev); if (p == null || p > args.max_price) return false; }
    if (q && !q.split(/\s+/).every((w, i, all) => norm(`${ev.title} ${ev.venue} ${ev.source} ${ev.category}`).includes(w) || nearWord(flatWords(`${ev.title}, ${ev.venue}`), w, i, all))) return false;
    const hour = ev.time_known === false ? null : startParts(ev, tz).hour;
    if (args.after_hour != null && (hour == null || hour < args.after_hour)) return false;
    if (tonight && (hour == null || hour < 17)) return false;
    if (new Date(ev.start) < new Date(Date.now() - 2 * 3600 * 1000)) return false;
    return true;
  });
}

/** One page of a list: { shown, page, pages, from } (from: the first one's place in the list). */
function pageOf(total, limit, args) {
  const page = Math.max(Math.floor(Number(args.page) || 1), 1);
  return { page, pages: Math.ceil(total / limit), from: (page - 1) * limit };
}

/** The header's note on which part of the list this is, and the structured fields that go with it. */
function pageNote({ page, pages, from }, count, how) {
  if (pages <= 1 && page === 1) return how ? `, ${how}` : "";
  if (!count) return ` (there is no page ${page}; the last is ${pages})`;
  return ` (${how ? `${how}, ` : ""}page ${page} of ${pages}: ${from + 1}-${from + count}${page < pages ? `; for more, call again with page: ${page + 1}` : ""})`;
}
const pageFields = ({ page, pages }) => ({ page, pages, next_page: page < pages ? page + 1 : null });

function result(city, items, header, structured, seeAll) {
  const site = CITIES[city].site;
  const more = `See all: ${seeAll.label} — ${seeAll.url}`;
  const text = items.length || structured.page > 1 && structured.total
    ? `${header}\n${items.map((e) => lineFor(e, city, true)).join("\n")}\n\n${more}\nListings from ${site} — share each event's link; details can change, so check the event page.`
    : `${header}\nNo matching events. Try a wider date range, another area, or fewer filters.\n${more}`;
  return { content: [{ type: "text", text }], structuredContent: { city, count: items.length, events: items.map((e) => listing(e, city)), ...structured, see_all: seeAll } };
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
  if (args.genre) {
    const g = norm(args.genre);
    args.genre = DANCE_GENRES[g] ? g : GENRE_ALIASES[g];
    if (!args.genre) throw new ToolError(`genre must be one of: ${Object.keys(DANCE_GENRES).join(", ")}. For another style, use query.`);
    if (city !== "nyc") throw new ToolError("genre works for NYC only. Here, use category 'dance parties' with the genre as query.");
    if (!args.category || norm(args.category) === "clubbing") args.category = "dance parties";
  }
  const tz = CITIES[city].tz;
  const limit = Math.min(Math.max(Number(args.limit) || 20, 1), MAX_LIMIT);

  if (name === "list_categories" || name === "list_areas") {
    const index = await kvJson(env, `${city}:index`);
    if (!index) throw new ToolError("Listings are being refreshed; try again shortly.");
    // Dance parties cut across categories, so they come with their own count.
    const dp = name === "list_categories" ? index.dance_parties : null;
    const map = dp ? { "dance parties": dp.count, ...index.categories } : name === "list_categories" ? index.categories : index.areas;
    const genres = dp && Object.fromEntries(Object.entries(dp.genres).map(([g, n]) => [GENRE_NAMES[g] || (g === "electronic" ? "other electronic" : g), n]));
    const text = `${name === "list_categories" ? "Categories" : "Areas"} in ${CITIES[city].label}, ${index.first_day} to ${index.last_day} (event counts):\n` +
      Object.entries(map).map(([k, v]) => `- ${k}: ${v}`).join("\n") +
      (dp ? `\n"dance parties" also counts under clubbing, music and others. By genre: ${Object.entries(genres).map(([k, v]) => `${k} ${v}`).join(", ")}.` : "");
    return { content: [{ type: "text", text }], structuredContent: { city, first_day: index.first_day, last_day: index.last_day, counts: map, ...(dp ? { dance_genres: genres } : {}), generated_at: index.generated_at } };
  }

  if (name === "get_event") {
    const today = localParts(new Date(), tz).date;
    const from = /^\d{4}-\d{2}-\d{2}$/.test(args.date || "") ? args.date : today;
    const to = /^\d{4}-\d{2}-\d{2}$/.test(args.date || "") ? args.date : addDays(today, MAX_DAYS - 1);
    const ev = (await eventsBetween(env, city, from, to)).find((e) => e.id === args.id);
    if (!ev) throw new ToolError(`No upcoming event with id ${args.id}. Ids come from search_events results.`);
    const venue = venuePage(ev, city);
    const page = eventPage(ev, city);
    const seeAll = seeAllPage(city, { category: ev.category });
    const text = `${lineFor(ev, city)}\nAddress: ${ev.address || "see event page"}\nSource: ${ev.source || CITIES[city].site}` +
      `${page ? `\nEvent page: ${page}\nTickets/source: ${ev.url}` : ""}${venue ? `\nVenue page (everything on at ${ev.venue}): ${venue}` : ""}\nSee all: ${seeAll.label} — ${seeAll.url}`;
    return { content: [{ type: "text", text }], structuredContent: { ...listing(ev, city), see_all: seeAll } };
  }

  if (name === "make_reddit_post" && !args.when && !args.date && !args.start_date) args.when = "next 7 days";
  const { from, to, tonight } = resolveDates(args, new Date(), tz);
  const inRange = await eventsBetween(env, city, from, to);
  let evs = applyFilters(inRange, args, tonight, tz);
  // No marks at all means the listings came from a build without them: "0 parties" would be false.
  if (args.genre && inRange.length && !inRange.some((ev) => ev.dance)) {
    throw new ToolError("Genres aren't marked on the listings for these dates, so this can't be filtered by genre. Use category 'dance parties' without genre, or put the genre in query.");
  }
  // Parties that say nothing about their music can't match a genre: say so rather than look complete.
  const unlisted = args.genre ? applyFilters(inRange, { ...args, genre: "" }, tonight, tz).filter((ev) => ev.dance && !ev.dance.length).length : 0;
  const what = args.genre ? `${args.genre} dance parties` : isDanceParties(norm(args.category)) ? "dance parties" : "events";
  const genreNote = unlisted ? ` ${unlisted} more dance parties here list no genre.` : "";
  const genreFields = args.genre ? { genre: args.genre, no_genre_listed: unlisted } : {};
  const range = from === to ? from : `${from} to ${to}`;

  if (name === "events_near") {
    const center = await centerFor(env, city, args);
    if (!center) throw new ToolError("Give lat/lng, or a 'near' neighborhood or venue name that appears in the listings.");
    const radius = Math.min(Math.max(Number(args.radius_miles) || 1, 0.1), 5);
    evs = evs.filter((e) => e.lat != null).map((e) => ({ ...e, distance_miles: Math.round(milesBetween(center, e) * 10) / 10 }))
      .filter((e) => e.distance_miles <= radius).sort((a, b) => a.distance_miles - b.distance_miles || a.start.localeCompare(b.start));
    const total = evs.length;
    const byDistance = norm(args.sort) === "distance";
    const pg = pageOf(total, limit, args), upTo = pg.from + limit;
    const shown = (byDistance ? evs : bestFirst(evs, city, upTo, limit)).slice(pg.from, upTo);
    const seeAll = seeAllPage(city, { ...args, near: args.lat != null && args.lng != null ? "" : args.near }, evs);
    return result(city, shown, `${total} ${what} within ${radius} mi of ${center.label} in ${CITIES[city].label}, ${range}${pageNote(pg, shown.length, byDistance ? "nearest first" : "best first")}:${genreNote}`, { center, radius_miles: radius, total, ...pageFields(pg), ...genreFields, sort: byDistance ? "distance" : "best" }, seeAll);
  }

  if (name === "make_reddit_post") {
    evs.sort((a, b) => a.start.localeCompare(b.start));
    return makeRedditPost(city, evs, args, from, to);
  }

  if (name === "search_events") {
    evs.sort((a, b) => a.start.localeCompare(b.start));
    const total = evs.length;
    const byTime = norm(args.sort) === "time";
    const pg = pageOf(total, limit, args), upTo = pg.from + limit;
    const shown = (byTime ? evs : bestFirst(evs, city, upTo, limit)).slice(pg.from, upTo);
    return result(city, shown, `${total} ${what} in ${CITIES[city].label}, ${range}${pageNote(pg, shown.length, byTime ? "in start order" : "best first")}:${genreNote}`, { from, to, total, ...pageFields(pg), ...genreFields, sort: byTime ? "time" : "best" }, seeAllPage(city, args, evs));
  }

  throw new ToolError(`Unknown tool: ${name}`);
}

class ToolError extends Error {}

// ---------- usage counts ----------
// How many times each tool was called per day (New York date), and for which city: counts only, never the
// arguments, query text, location, IP address or client. Each isolate keeps its own running totals in memory and
// writes them to KV at most once every USAGE_FLUSH_MS (in waitUntil, after the response), as the metadata of
// "usage:<YYYY-MM-DD>:<isolate>" so one key listing returns every count. scripts/connector_usage.py adds them up.
// Set the USAGE_COUNTS variable to "off" to stop counting.

const USAGE_FLUSH_MS = 20 * 1000;          // waitUntil may run up to 30 s after the response
const USAGE_TTL = 400 * 24 * 3600;         // keys expire after about 13 months
const usage = new Map();                   // day -> { tools: {name: n}, cities: {city: n}, errors: n }
const usageDirty = new Set();
let usageFlush = null, isolate = null;

export function countUsage(name, city, isError = false, now = new Date()) {
  const day = localParts(now, TZ).date;
  let d = usage.get(day);
  if (!d) { d = { tools: {}, cities: {}, errors: 0 }; usage.set(day, d); }
  d.tools[name] = (d.tools[name] || 0) + 1;
  if (CITIES[city]) d.cities[city] = (d.cities[city] || 0) + 1;
  if (isError) d.errors++;
  usageDirty.add(day);
}

export async function flushUsage(env, delayMs = 0) {
  if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
  usageFlush = null;
  isolate = isolate || crypto.randomUUID().slice(0, 12);   // not at module scope: Workers forbid randomness there
  const days = [...usageDirty];
  usageDirty.clear();
  await Promise.all(days.map(async (day) => {
    try {
      await env.EVENTS.put(`usage:${day}:${isolate}`, "", { metadata: usage.get(day), expirationTtl: USAGE_TTL });
    } catch (e) {
      usageDirty.add(day);   // totals are cumulative: the next flush writes them
      console.log("usage write failed", String(e));
    }
  }));
  const today = localParts(new Date(), TZ).date;
  for (const day of usage.keys()) if (day < addDays(today, -2) && !usageDirty.has(day)) usage.delete(day);
}

function scheduleUsageFlush(env, ctx) {
  if (!usageDirty.size || usageFlush || env.USAGE_COUNTS === "off" || !env.EVENTS || typeof env.EVENTS.put !== "function") return;
  usageFlush = flushUsage(env, USAGE_FLUSH_MS);
  if (ctx && typeof ctx.waitUntil === "function") ctx.waitUntil(usageFlush);
}

/** Runs one tools/call and counts it. */
async function countedCall(env, name, args) {
  let isError = true;
  try {
    const out = await callTool(env, name, args);
    isError = Boolean(out && out.isError);
    return out;
  } finally {
    if (env.USAGE_COUNTS !== "off") countUsage(name, normCity(args && args.city), isError);
  }
}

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
          return reply(await countedCall(env, params.name, params.arguments || {}));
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
          return done(await countedCall(env, params.name, params.arguments || {}));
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
  async fetch(request, env, ctx) {
    const res = await route(request, env);
    scheduleUsageFlush(env, ctx);
    return res;
  },
};

async function route(request, env) {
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
  // Plain read-only JSON for non-MCP clients (the roundup generator in BehlV10/event_roundups):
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
}
