# NYC Fun Events, Wicked Boston Events & SF Bay Area MCP connector

A public, read-only [MCP](https://modelcontextprotocol.io) server that lets Claude, ChatGPT,
Cursor and other MCP clients search upcoming events in New York City, the Boston area and the San Francisco Bay Area
(`city`: `nyc`, `boston` or `sf`; SF dates and times are Pacific).

**Endpoint:** `https://mcp.nycfunevents.com/mcp` (also `https://mcp.wickedbostonevents.com/mcp`)
Transport: Streamable HTTP, JSON responses, no auth.

## Add it to Claude

Settings → Connectors → **Add custom connector** → paste the endpoint URL. Then ask things like
"free comedy in Brooklyn tonight", "family events in Cambridge this weekend" or "live music in Oakland on Saturday".

## Tools

| Tool | What it does |
| --- | --- |
| `search_events` | Date words (today, tonight, this weekend, a weekday, YYYY-MM-DD) + area, neighborhood, category, free/max price, keywords |
| `events_near` | Events within a radius of lat/lng or a neighborhood/venue name, nearest first (SF places use fixed centres from `places.js`) |
| `make_reddit_post` | A neighborhood, area or city over up to 14 days as a Reddit post (title + Markdown). Keeps the strongest (`rank` in the day files, from `event_rank.py`), leaves out routine listings, sold-out events and links posts avoid, and says how many. Text only: it never posts |
| `get_event` | One listing by id |
| `list_categories` / `list_areas` | Counts for the next three weeks |

Results are short listings (title, time, venue, area, price, category) with a link to each
event's own page; text output asks the model to share the link and credit the site.

## Data flow

1. Each site's build writes `api/v1/days/*.json` (`export_api.py`); the SF page build
   (`server.py export sf html`) writes `sanfrancisco/api/v1/` for city `sf`.
2. `scripts/publish_api_kv.py --city nyc|boston|sf` pushes them to the `EVENTS_API` KV namespace.
3. This Worker reads KV (cached a few minutes per isolate).

`reddit_post.js` is the post layout, with no imports: `neighborhood_pages.py` also copies it into the site's
`/neighborhoods/reddit.js` for the "Make a Reddit post" panel (link straight to it with `#reddit`). The Worker is
deployed by hand from this folder (`npx wrangler deploy`); the site picks the file up on its next build.

## Tests

`node --test` (fake KV; MCP handshake, every tool, date logic).
Verified live with the official MCP Python SDK client (`mcp` 2.3.0, streamable HTTP).

## Directory listings (Claude and ChatGPT)

`listing/LISTING.md` has the copy, test cases and steps for both directories. `listing/openai-plugin/` is
the ChatGPT plugin package (zip its contents). Public pages the listings point to: `/privacy/`, `/terms/`
and `/support/` on both sites (`policy_pages.py`). For ChatGPT's domain check, store the portal's token
with `npx wrangler secret put OPENAI_APPS_CHALLENGE`; the Worker serves it at
`/.well-known/openai-apps-challenge`. Every tool is annotated read-only, non-destructive and idempotent.
