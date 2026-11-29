// Notion Worker for NYC Fun Events and Wicked Boston Events.
//
// - Syncs: "NYC Events" and "Boston Events" databases with the next 3 days of listings,
//   refreshed hourly. "replace" mode, so events that have passed drop out on the next run.
// - Agent tools for Notion Custom Agents: searchEvents and eventsNear. They call the same public
//   MCP connector Claude uses (https://mcp.nycfunevents.com/mcp), so answers match everywhere.
//
// Data comes from the connector's read-only JSON (/v1/<city>/days/<date>.json), which each site's
// build publishes (export_api.py -> scripts/publish_api_kv.py -> Workers KV).
import { Worker } from "@notionhq/workers";
import * as Builder from "@notionhq/workers/builder";
import * as Schema from "@notionhq/workers/schema";
import { j } from "@notionhq/workers/schema-builder";
import type { JSONValue } from "@notionhq/workers/types";

const API = "https://mcp.nycfunevents.com";
const SYNC_DAYS = 3;
const TZ = "America/New_York";

type City = "nyc" | "boston";
type Listing = {
  id: string; title: string; start: string; end?: string; time_known?: boolean; venue?: string; address?: string;
  area?: string; neighborhood?: string; price?: string; free?: boolean; category?: string; url: string; source?: string; sold_out?: boolean;
};

const worker = new Worker();
export default worker;

const api = worker.pacer("eventsApi", { allowedRequests: 5, intervalMs: 1000 });

const CATEGORY_OPTIONS = ["music", "comedy", "clubbing", "party", "theater", "art", "community", "family", "food", "outdoors",
  "sports", "dance", "film", "books", "gaming", "markets", "tech", "talks", "fitness", "other"].map((name) => ({ name }));

function eventSchema(areaOptions: string[]) {
  return {
    properties: {
      Event: Schema.title(),
      "Event ID": Schema.richText(),
      When: Schema.date(),
      Venue: Schema.richText(),
      Area: Schema.select(areaOptions.map((name) => ({ name }))),
      Neighborhood: Schema.richText(),
      Category: Schema.select(CATEGORY_OPTIONS),
      Price: Schema.richText(),
      Free: Schema.checkbox(),
      "Sold out": Schema.checkbox(),
      Link: Schema.url(),
      Source: Schema.richText(),
    },
  };
}

const databases = {
  nyc: worker.database("nycEvents", {
    type: "managed",
    initialTitle: "NYC Events (next 3 days)",
    primaryKeyProperty: "Event ID",
    schema: eventSchema(["manhattan", "brooklyn", "queens", "bronx", "staten_island"]),
  }),
  boston: worker.database("bostonEvents", {
    type: "managed",
    initialTitle: "Boston Events (next 3 days)",
    primaryKeyProperty: "Event ID",
    schema: eventSchema(["boston", "cambridge", "somerville"]),
  }),
};

function localDate(offsetDays: number): string {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date());
  const d = new Date(`${today}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

async function dayListings(city: City, date: string): Promise<Listing[]> {
  await api.wait();
  const res = await fetch(`${API}/v1/${city}/days/${date}.json`);
  if (res.status === 404) return [];
  if (!res.ok) throw new Error(`events API ${res.status} for ${city} ${date}`);
  const body = (await res.json()) as { events?: Listing[] };
  return body.events ?? [];
}

const KNOWN_CATEGORIES = new Set(CATEGORY_OPTIONS.map((o) => o.name));

function toRow(ev: Listing) {
  return {
    type: "upsert" as const,
    key: ev.id,
    properties: {
      Event: Builder.title(ev.title),
      "Event ID": Builder.richText(ev.id),
      When: ev.time_known === false ? Builder.date(ev.start.slice(0, 10)) : Builder.dateTime(ev.start, TZ),
      Venue: Builder.richText(ev.venue ?? ""),
      Neighborhood: Builder.richText(ev.neighborhood ?? ""),
      Price: Builder.richText(ev.price ?? ""),
      Free: Builder.checkbox(Boolean(ev.free)),
      "Sold out": Builder.checkbox(Boolean(ev.sold_out)),
      Link: Builder.url(ev.url),
      Source: Builder.richText(ev.source ?? ""),
      Category: Builder.select(ev.category && KNOWN_CATEGORIES.has(ev.category) ? ev.category : "other"),
      ...(ev.area ? { Area: Builder.select(ev.area) } : {}),
    },
  };
}

for (const city of ["nyc", "boston"] as const) {
  worker.sync(`${city}EventsSync`, {
    database: databases[city],
    mode: "replace",
    schedule: "1h",
    // One day per execution; after the last day, rows not seen this run (past events) are removed.
    execute: async (state: { day: number } | undefined) => {
      const day = state?.day ?? 0;
      const listings = await dayListings(city, localDate(day));
      const more = day + 1 < SYNC_DAYS;
      return { changes: listings.map(toRow), hasMore: more, nextState: more ? { day: day + 1 } : undefined };
    },
  });
}

// ---------- agent tools (call the public MCP connector) ----------

// Tools run on demand (no pacer: pacers are for scheduled syncs).
async function callConnector(name: string, args: Record<string, unknown>): Promise<JSONValue> {
  const res = await fetch(`${API}/mcp`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }),
  });
  if (!res.ok) throw new Error(`events connector returned ${res.status}`);
  const body = (await res.json()) as { result?: { content?: { text: string }[]; structuredContent?: JSONValue; isError?: boolean }; error?: { message: string } };
  if (body.error) throw new Error(body.error.message);
  const text = body.result?.content?.[0]?.text ?? "";
  if (body.result?.isError) return { ok: false, error: text };
  return { ok: true, summary: text, results: body.result?.structuredContent ?? null };
}

const city = j.enum("nyc", "boston").describe("'nyc' for New York City, 'boston' for Boston/Cambridge/Somerville.");
const when = j.string().describe("'today', 'tonight', 'tomorrow', 'this weekend', 'next 7 days', a weekday, or YYYY-MM-DD.").nullable();

worker.tool("searchEvents", {
  title: "Search NYC & Boston events",
  description: "Find upcoming events in New York City or the Boston area by date, area, category, price or keywords. " +
    "Use when someone asks what's on, e.g. 'free comedy in Brooklyn tonight' or 'family events in Cambridge this weekend'. Always include each event's link.",
  schema: j.object({
    city,
    when,
    area: j.string().describe("NYC borough (manhattan, brooklyn, queens, bronx, staten_island) or boston, cambridge, somerville.").nullable(),
    category: j.string().describe("e.g. comedy, music, clubbing, art, family, food, outdoors, theater.").nullable(),
    free_only: j.boolean().describe("Only free events.").nullable(),
    max_price: j.number().describe("Lowest listed price at most this many dollars.").nullable(),
    query: j.string().describe("Words to match in the title or venue, e.g. 'jazz', 'trivia'.").nullable(),
    limit: j.integer().describe("Maximum results, default 15.").nullable(),
  }),
  hints: { readOnlyHint: true },
  execute: async (input) => {
    const args = Object.fromEntries(Object.entries(input).filter(([, v]) => v !== null && v !== undefined));
    return callConnector("search_events", { limit: 15, ...args });
  },
});

worker.tool("eventsNear", {
  title: "Events near a place (NYC & Boston)",
  description: "Find events near a neighborhood or venue (e.g. 'Williamsburg', 'Harvard Square'), nearest first.",
  schema: j.object({
    city,
    near: j.string().describe("Neighborhood or venue name."),
    when,
    radius_miles: j.number().describe("Default 1, max 5.").nullable(),
    limit: j.integer().describe("Maximum results, default 15.").nullable(),
  }),
  hints: { readOnlyHint: true },
  execute: async (input) => {
    const args = Object.fromEntries(Object.entries(input).filter(([, v]) => v !== null && v !== undefined));
    return callConnector("events_near", { limit: 15, ...args });
  },
});
