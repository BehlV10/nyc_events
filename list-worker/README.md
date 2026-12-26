# Saved lists

Keeps the places someone follows or hides and the events they star on nycfunevents.com under a private link, so they aren't
lost when a browser clears its data. The page side is in `follow_pages.py` (the saved copy, in `FOLLOW_JS`). What's stored is
described on /privacy/, so change `policy_pages.py` if this changes.

- **`worker.js`** (Cloudflare Worker `saved-lists`, `POST /api/list`) reads and writes the D1 database `saved-lists` (`schema.sql`).
  The database holds a hash of each link's key, so the links can't be read out of it.
- `/l/#my-...` can change a list; `/l/#see-...` only shows the followed places. The staging site uses the same service and database.
- A list can have a name (`n` in its data), which the view-only link shows in place of "A shared list". It's one visitor's words read by
  strangers, so `listName()` keeps one line of 60 characters with no web address in it, and the page shows it as plain text under
  the words "A shared list". A `worker.js` from before names drops the name of each list it saves.
- `GET /api/list/<view-only id>.xml` is a list's next week as RSS, for a phone's widget or any reader: each event once, up to 3 per
  venue or group and 5 per neighborhood a day, 40 in all. It leaves out venues the owner hid. The events come from the site's
  `feed/rss/<n>.json`, so deploy the site before this. It reads at most 40 of those files, about 40 places; the rest of a longer list is left out.
- A list goes a year after it was last opened (the daily cron), and a starred event a day after it starts.
- Limits: 300 places, 300 hidden and 300 starred per list, 5 new lists a minute per visitor, 5,000 new lists a day. Past a limit,
  or when the service is down, the page keeps working from the browser and tries again later.

```bash
cd list-worker
npm test                                                       # node --test, real SQL on an in-memory database
npx wrangler deploy                                            # worker, routes and the daily cleanup
npx wrangler d1 execute saved-lists --remote --file schema.sql # once
npx wrangler d1 execute saved-lists --remote --command "SELECT COUNT(*) AS lists FROM lists WHERE data LIKE '{%'"
```
