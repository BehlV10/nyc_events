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
| `search_events` | Date words (today, tonight, this weekend, a weekday, YYYY-MM-DD) + area, neighborhood, category, dance genre, free/max price, keywords, pages |
| `events_near` | Events within a radius of lat/lng or a neighborhood/venue name, nearest first (SF places use fixed centres from `places.js`) |
| `make_reddit_post` | A neighborhood, area or city over up to 14 days as a Reddit post (title + Markdown). Keeps the strongest (`rank` in the day files, from `event_rank.py`), leaves out routine listings, sold-out events and links posts avoid, and says how many. Text only: it never posts |
| `get_event` | One listing by id |
| `list_categories` / `list_areas` | Counts for the next three weeks |

Results are short listings (title, time, venue, area, price, category). `search_events` and `events_near` come
best first (`sort: "best"`, the default): the same ranking as `make_reddit_post` (`rankPicks` in `reddit_post.js`,
from each event's `rank`), with routine listings last, sold-out events lower and repeats of a venue or day spread
out. `sort: "time"` (search) or `"distance"` (nearby) gives the old order.

Each result's `url` is the event's own page on the site (`/e/<slug>/`, from the day files' `page_slug`, which
`export_api.py` copies from `event_pages.tag_pages`) when the site has one, with the original listing in
`source_url`; otherwise `url` is the original listing. Text output gives both and asks the model to share the link
and credit the site.

Search, nearby and single-event results also carry `see_all` (`{url, label}`): the site page that lists the whole
match, picked in this order: NYC neighborhood page, category hub, borough/city/region page, `/free/`, `/today/` or
`/this-weekend/`, else the city's calendar (`PAGES` in `worker.js` maps categories and areas to each site's hub
paths). NYC events on a venue page also carry `venue_page` (from the day files' `venue_slug`, which
`export_api.py` copies from `venue_pages.venue_index`).

**Dance parties (NYC).** `category: "dance parties"` is the list on `/dance-parties/`, across the categories the feeds
use (clubbing, music, party, cruises...). `export_api.dance_genres` marks each one in the day files with `dance`, its
genre keys from `dance_hub.py` (`[]` when no genre is known), after merging parties listed twice; `genre` filters on
it. Sold-out parties stay in, marked. Boston and SF have no marks: there the category falls back to `clubbing`, and
`genre` is refused.

**Pages.** `search_events` and `events_near` return up to 50 (`limit`) and take `page`; results carry `total`, `page`,
`pages` and `next_page` (null on the last). A range is still at most 14 days.

## Usage counts

Each tool call is counted per day (New York date), per tool and per city, with an error count. Nothing else is
kept: no arguments, query text, locations, IP addresses or client names. Each isolate keeps running totals and
writes them at most every 20 s (after the response, in `waitUntil`) as the metadata of
`usage:<YYYY-MM-DD>:<isolate>` in the `EVENTS` KV namespace (kept about 13 months).
`python scripts/connector_usage.py` lists and adds them up with Wrangler's login. Set the `USAGE_COUNTS` var to
`off` to stop counting.

## Data flow

1. Each site's build writes `api/v1/days/*.json` (`export_api.py`); the SF page build
   (`server.py export sf html`) writes `sanfrancisco/api/v1/` for city `sf`.
2. `scripts/publish_api_kv.py --city nyc|boston|sf` pushes them to the `EVENTS_API` KV namespace.
3. This Worker reads KV (cached a few minutes per isolate).

`reddit_post.js` is the post layout, with no imports: `neighborhood_pages.py` also copies it into the site's
`/neighborhoods/reddit.js` for the "Make a Reddit post" panel (link straight to it with `#reddit`). The Worker is
deployed by hand from this folder (`npx wrangler deploy`); the site picks the file up on its next build.

## Tests

`node --test` (fake KV; MCP handshake, every tool, date logic, see-all/venue links, usage counts).
Verified live with the official MCP Python SDK client (`mcp` 2.3.0, streamable HTTP).

## Directory listings (Claude and ChatGPT)

`listing/LISTING.md` has the copy, test cases and steps for both directories. `listing/openai-plugin/` is
the ChatGPT plugin package (zip its contents). Public pages the listings point to: `/privacy/`, `/terms/`
and `/support/` on both sites (`policy_pages.py`). For ChatGPT's domain check, store the portal's token
with `npx wrangler secret put OPENAI_APPS_CHALLENGE`; the Worker serves it at
`/.well-known/openai-apps-challenge`. Every tool is annotated read-only, non-destructive and idempotent.
