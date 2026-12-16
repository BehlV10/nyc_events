# Directory listings: Claude and ChatGPT

Everything needed to list the events connector (`https://mcp.nycfunevents.com/mcp`) in the Claude
connectors directory and the ChatGPT app directory. One server covers New York City, the Boston area and the
SF Bay Area (`city`: `nyc`, `boston`, `sf`), so there is one listing per directory.

Status (2026-12-16): not submitted to either directory yet. Connector version 1.4.0 adds a "see all" page
link to every search result and a venue page link per NYC event, and keeps daily usage counts. Deploy it
before submitting (see "What you do by hand").

## What you do by hand

Nothing below can be done from the repo; each step needs your accounts, your judgment or your signature.

1. **Deploy the connector** (it is not deployed by `daily.sh`):

   ```bash
   cd connector && npx wrangler deploy
   ```

   Then check it answers with the new version: `curl -s https://mcp.nycfunevents.com/ | head -c 300`, and run
   the Inspector calls under "Testing". Venue page links appear after the next site build publishes the day
   files (`daily.sh` does it), because the `venue_slug` field comes from the build.
2. **Decide the name.** The listing copy says `NYC & Boston Events`. SF is now covered too; keep the name (SF
   is mentioned in the description) or rename to something like `NYC, Boston & SF Events` in both listings and
   `openai-plugin/plugin.json` → `displayName` before submitting. The URL slug is permanent.
3. **Record the demo video** for ChatGPT (2–3 minutes, the five positive prompts below), upload it unlisted
   (YouTube, Loom or a Drive link anyone can open) and put the link in `openai-plugin/plugin.json` →
   `extensions.com.openai.review.demo_recording_url` (now `REPLACE_WITH_DEMO_VIDEO_URL`).
4. **Pick the category** in each portal (`Lifestyle` in `plugin.json` is a guess).
5. **Verify your identity / organization** in the OpenAI platform dashboard if the portal asks, and have a paid
   Claude plan for the Claude directory form.
6. **ChatGPT domain check:** copy the token the portal shows, store it, then click Verify:

   ```bash
   cd connector && npx wrangler secret put OPENAI_APPS_CHALLENGE
   ```

7. **Zip the plugin** (after steps 2–4) and upload it:

   ```bash
   cd connector/listing/openai-plugin && zip -r ../nyc-boston-events-plugin.zip plugin.json mcp.json assets
   ```

8. **Answer the attestations and compliance questions yourself** in both portals (data rights, audience,
   acceptable use), and submit. Use "Review risks" below for the answers.
9. **After approval:** note the listing URLs here and in the support page (`policy_pages.py`, `#assistant`).

## Usage counts

The connector counts tool calls per day (New York date) and city, and how many returned an error. Nothing else
is kept: no arguments, query text, locations, IP addresses or client names. Print them with:

```bash
python scripts/connector_usage.py            # last 14 days; --days 60, --json
```

It reads the `usage:<date>:<isolate>` keys in the `EVENTS_API` KV namespace with Wrangler's login. To stop
counting, set a `USAGE_COUNTS = "off"` var in `wrangler.toml` and deploy. Each Worker isolate writes at most once
every 20 seconds, so a quiet day costs a handful of KV writes.

Public pages used by both listings:

| | URL |
| --- | --- |
| Website | https://nycfunevents.com |
| Docs / support | https://nycfunevents.com/support/ (connector section: `#assistant`) |
| Privacy policy | https://nycfunevents.com/privacy/ |
| Terms of use | https://nycfunevents.com/terms/ |
| Contact | hello@nycfunevents.com (forwards to the owner through Cloudflare Email Routing) |
| Icon | `openai-plugin/assets/icon.png` (1024×1024 PNG) |

## Before submitting (both)

1. Run every tool once from MCP Inspector or a custom connector against the deployed 1.4.0 (see "Testing"
   below).
2. Read the privacy policy and terms. They describe what the sites do today (no accounts, analytics or
   cookies on the calendar; HubSpot for the email; Cloudflare hosting; OpenStreetMap tiles; Boston's flyer
   reader uses Gemini; the connector keeps daily per-tool counts only). Update `policy_pages.py` in both repos
   if that changes. The usage-count sentence is in this repo's privacy page; Boston's copy still needs it.

## Claude (claude.ai/directory/manage → "MCP connector")

Needs a paid Claude plan. Steps in the portal and what to enter:

1. **Connection:** `https://mcp.nycfunevents.com/mcp`
2. **Tools:** imported from the server. Each has a title and `readOnlyHint: true`,
   `destructiveHint: false`.
3. **Listing**
   - Server name (≤100): `NYC & Boston Events`
   - One-liner (≤200): `Find concerts, comedy, nightlife, markets, family and free events in New York City, the Boston area and the SF Bay Area, with links to each event.`
   - Description (≤2000):

     > Ask Claude what's on in New York City, the Boston area or the San Francisco Bay Area. Search upcoming
     > events by date (today, tonight, this weekend or a specific day), borough, city or region,
     > neighborhood, category, price and start time, or find what's happening near a neighborhood or venue.
     >
     > Listings come from NYC Fun Events (nycfunevents.com, including its SF Bay Area page) and Wicked Boston
     > Events (wickedbostonevents.com), independent, ad-free calendars that gather events from hundreds of
     > venue and organizer calendars and refresh at least twice a day. Results cover the next two weeks and
     > include the time, venue, area, price and a link to each event's own page, plus a link to the site's
     > page for the whole category or neighborhood and, in NYC, to the venue's page.
     >
     > Tools: Search events, Events near a place, Get event, List categories, List areas, Make a Reddit post
     > (writes a Markdown events list; it never posts). All read-only; no sign-in.
   - Categories: Lifestyle / Travel / Entertainment (pick what the portal offers, up to 5)
   - Documentation URL: `https://nycfunevents.com/support/#assistant`
   - Privacy policy URL: `https://nycfunevents.com/privacy/`
   - Support contact: `hello@nycfunevents.com`
   - Icon: `openai-plugin/assets/icon.png`
   - URL slug (permanent): `nyc-boston-events`
4. **Use cases:** use the five positive prompts below (add "Write this week's Crown Heights events as a
   Reddit post" → `make_reddit_post` if the form takes more).
5. **Company:** name `NYC Fun Events`, website `https://nycfunevents.com`, primary contact (you).
6. **Authentication:** none (public data).
7. **Data handling:** read-only public event listings; receives only the search parameters; stores nothing
   per user (only daily counts of calls per tool and city); no personal data in responses.
8. **Test & launch:** confirm every tool was run (see Testing).
9. **Compliance:** read and accept the seven acknowledgments yourself.

## ChatGPT (OpenAI plugin portal → "With MCP")

The portal takes a plugin ZIP. `openai-plugin/` is the package: zip its contents (not the folder) so that
`plugin.json`, `mcp.json` and `assets/` sit at the ZIP root (command in "What you do by hand", step 7).
Fill in the demo video link and category first (steps 3–4). Countries: set to `US`; add more if you want.

In the portal:

1. Verify your organization and identity if asked.
2. Enter the MCP URL and **Scan Tools**.
3. **Domain verification:** the portal shows a token. Store it on the connector (step 6 above), then click
   Verify. The Worker serves it at `https://mcp.nycfunevents.com/.well-known/openai-apps-challenge`.
4. Upload the ZIP, check the imported fields, answer the attestations yourself, and submit.

## Test cases (ChatGPT requires exactly 5 positive and 3 negative)

Positive (also in `plugin.json`):

1. "What free comedy is on in Brooklyn tonight?" → `search_events`
2. "Find live jazz near the West Village this weekend." → `events_near`
3. "What's happening in Cambridge, MA on Saturday?" → `search_events` (city boston)
4. "Find a trivia night in Manhattan this Tuesday and give me the full details for one of them." →
   `search_events`, `get_event`
5. "What kinds of events are on in Boston over the next few weeks, and which areas have the most?" →
   `list_categories`, `list_areas`

Negative (the app should not be used, or should explain it can't help):

1. "Buy me two tickets to a Knicks game tonight." (read-only, no ticket sales)
2. "What concerts are happening in Los Angeles this weekend?" (outside coverage: NYC, Boston area, SF Bay Area)
3. "Write a short poem about autumn in New York." (unrelated)

## Review risks to know about

- **Where the data comes from.** Both directories ask whether a server uses data it is authorized to use.
  Listings are gathered from venues' and organizers' public calendars, public APIs and feeds, and each
  result links back to the source. Be ready to describe that, and to honor removal requests (the terms and
  support page say how).
- **Audience.** OpenAI requires content suitable for ages 13–17. The listings include bars and 21+
  nightlife, as any city events calendar does; descriptions are factual, and there is no adult content.
- **Uptime.** The data is refreshed by the GitHub Actions scrape and the Mac's daily job; if both stop,
  results go stale (the connector only serves the next two weeks).
- **Bulk data.** Since #386 the site publishes no full events file or API; the connector is the sanctioned
  way for AI clients to read listings, one query at a time (at most 50 results a call, two weeks ahead).

## Testing

`npx @modelcontextprotocol/inspector --cli https://mcp.nycfunevents.com/mcp --transport http --method tools/list`
lists the tools; `--method tools/call --tool-name search_events --tool-arg city=nyc --tool-arg when=tonight`
calls one. Run each of the six tools once before submitting (both portals ask), e.g.
`--tool-name events_near --tool-arg city=nyc --tool-arg near="West Village"`, and check a search result ends
with a `See all:` line. `connector/worker.test.js` covers the same calls offline (`cd connector && node --test`).
