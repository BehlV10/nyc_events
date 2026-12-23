# Click counter

Which events people open and click through to on nycfunevents.com and wickedbostonevents.com, as anonymous
daily totals. No cookies, IDs, IP addresses or per-click rows are stored; both sites' /privacy/ pages say so,
so change `policy_pages.py` in both repos if this changes.

- **`tally.js`** (repo root, the same file in both repos) runs on every published page; `scripts/prepare_deploy.py`
  adds it at deploy time. It counts an *open* when the details panel opens (`event_panel.py` fires `ev-open`) and a
  *link* when someone follows a link to an organizer or ticket site. Each event counts once per page view. Maps,
  calendars and links in the header, footer and menus don't count.
- **`worker.js`** (Cloudflare Worker `event-tally`, `POST /api/tally` on both domains) adds one to today's totals in
  the D1 database `event-tally` (`schema.sql`). Bots, other origins and bursts are ignored.
- **The totals** are in the private repo BehlV10/event-stats: Actions → *Clicks (event totals)* → latest run. It runs
  once a day, or press *Run workflow* for a longer period. `GET /api/tally` answers only that repo's own runs.

```bash
cd click-counter
npm test                                                       # node --test, real SQL on an in-memory database
npx wrangler deploy                                            # worker and routes
npx wrangler d1 execute event-tally --remote --file schema.sql # once
npx wrangler d1 execute event-tally --remote --command "SELECT day, name, n FROM totals WHERE site='nyc' AND kind='link' ORDER BY day DESC, n DESC LIMIT 20"
```
