# Notion Worker: NYC & Boston events

A [Notion Worker](https://developers.notion.com/workers/get-started/overview) (Notion-hosted
TypeScript) with:

- **Syncs**: "NYC Events (next 3 days)" and "Boston Events (next 3 days)" databases, refreshed
  hourly from the connector's read-only JSON (`https://mcp.nycfunevents.com/v1/<city>/days/<date>.json`).
  Replace mode, so past events drop out automatically.
- **Agent tools** for Notion Custom Agents: `searchEvents` and `eventsNear`. They call the public
  MCP connector (`../connector`), so Notion, Claude and other MCP clients give the same answers.

## Deploy

```bash
npm install
npx ntn login            # or: npx ntn login --no-browser
npx ntn workers deploy   # creates the worker and its two databases in your workspace
npx ntn workers exec searchEvents -d '{"city":"nyc","when":"tonight","area":null,"category":"comedy","free_only":null,"max_price":null,"query":null,"limit":5}'
```

Then in a Custom Agent: add the worker's tools, and ask "free comedy in Brooklyn tonight?".

## Check locally

`npx tsc -p . && node local-check.mjs` runs both tools and the first sync step against the live
connector (set `NODE_USE_ENV_PROXY=1` behind an HTTPS proxy).
