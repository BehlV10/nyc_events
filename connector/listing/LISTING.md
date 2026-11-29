# Directory listings: Claude and ChatGPT

Everything needed to list the events connector (`https://mcp.nycfunevents.com/mcp`) in the Claude
connectors directory and the ChatGPT app directory. One server covers both sites, so there is one listing
per directory.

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

1. Run every tool once from MCP Inspector or a custom connector (see "Testing" below; last run results are
   in this file).
2. Read the privacy policy and terms. They describe what the sites do today (no accounts, analytics or
   cookies on the calendar; HubSpot for the email; Cloudflare hosting; OpenStreetMap tiles; Boston's flyer
   reader uses Gemini). Update `policy_pages.py` in both repos if that changes.

## Claude (claude.ai/directory/manage → "MCP connector")

Needs a paid Claude plan. Steps in the portal and what to enter:

1. **Connection:** `https://mcp.nycfunevents.com/mcp`
2. **Tools:** imported from the server. Each has a title and `readOnlyHint: true`,
   `destructiveHint: false`.
3. **Listing**
   - Server name (≤100): `NYC & Boston Events`
   - One-liner (≤200): `Find concerts, comedy, nightlife, markets, family and free events in New York City and the Boston area, with links to each event.`
   - Description (≤2000):

     > Ask Claude what's on in New York City or the Boston area. Search upcoming events by date (today,
     > tonight, this weekend or a specific day), borough or city, neighborhood, category, price and start
     > time, or find what's happening near a neighborhood or venue.
     >
     > Listings come from NYC Fun Events (nycfunevents.com) and Wicked Boston Events
     > (wickedbostonevents.com), independent, ad-free calendars that gather events from hundreds of venue
     > and organizer calendars and refresh at least twice a day. Results cover the next two weeks and include
     > the time, venue, area, price and a link to each event's own page.
     >
     > Tools: Search events, Events near a place, Get event, List categories, List areas. All read-only; no
     > sign-in.
   - Categories: Lifestyle / Travel / Entertainment (pick what the portal offers, up to 5)
   - Documentation URL: `https://nycfunevents.com/support/#assistant`
   - Privacy policy URL: `https://nycfunevents.com/privacy/`
   - Support contact: `hello@nycfunevents.com`
   - Icon: `openai-plugin/assets/icon.png`
   - URL slug (permanent): `nyc-boston-events`
4. **Use cases:** use the five positive prompts below.
5. **Company:** name `NYC Fun Events`, website `https://nycfunevents.com`, primary contact (you).
6. **Authentication:** none (public data).
7. **Data handling:** read-only public event listings; receives only the search parameters; stores nothing
   per user; no personal data in responses.
8. **Test & launch:** confirm every tool was run (see Testing).
9. **Compliance:** read and accept the seven acknowledgments yourself.

## ChatGPT (OpenAI plugin portal → "With MCP")

The portal takes a plugin ZIP. `openai-plugin/` is the package: zip its contents (not the folder) so that
`plugin.json`, `mcp.json` and `assets/` sit at the ZIP root:

```bash
cd connector/listing/openai-plugin && zip -r ../nyc-boston-events-plugin.zip plugin.json mcp.json assets
```

Before zipping:

1. **Demo video:** record a short screen capture of ChatGPT using the app (the five positive prompts work
   well), upload it somewhere reviewers can open (unlisted YouTube, Loom, Drive link), and put the link in
   `plugin.json` → `extensions.com.openai.review.demo_recording_url` (it says `REPLACE_WITH_DEMO_VIDEO_URL`).
2. **Category:** `Lifestyle` is a guess; use the matching title from the portal's list.
3. **Countries:** set to `US`; add more if you want.

In the portal:

1. Verify your organization and identity if asked.
2. Enter the MCP URL and **Scan Tools**.
3. **Domain verification:** the portal shows a token. Store it on the connector, then click Verify:

   ```bash
   cd connector && npx wrangler secret put OPENAI_APPS_CHALLENGE
   ```

   The Worker then serves it at `https://mcp.nycfunevents.com/.well-known/openai-apps-challenge`.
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
2. "What concerts are happening in Los Angeles this weekend?" (outside coverage)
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

## Testing

`npx @modelcontextprotocol/inspector --cli https://mcp.nycfunevents.com/mcp --transport http --method tools/list`
lists the tools; `--method tools/call --tool-name search_events --tool-arg city=nyc --tool-arg when=tonight`
calls one. `connector/worker.test.js` covers the same calls offline (`node --test`).
