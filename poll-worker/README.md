# Friend polls on a shared My Schedule (prototype)

Nothing here is deployed, no Cloudflare storage exists for it, and `friend_polls.ENABLED = False` keeps every page as it is.

**What it does.** The My Schedule share window gets a "Let friends vote" box. Ticking it swaps the long link for a short
one (`/p/<id>`). Friends open the same schedule page with a thumbs up on every event, give a first name on their first
tap, and see who else is in. The person who made it sees the top three and can copy the link, close voting, take someone
off, or delete the poll.

| File | |
| --- | --- |
| `poll.js` | one poll: the list, the votes, the limits |
| `api.js` | the addresses, the keys, the group-chat preview |
| `worker.js` | Cloudflare wiring: one Durable Object per poll, and `/p/<id>` |
| `../schedule/poll.js`, `poll.css` | the voting view, loaded by `schedule/index.html` for `/p/` links only |
| `../schedule/poll-share.js` | the box in the share window |
| `../friend_polls.py` | the off switch and the privacy page's paragraph |
| `demo/build.py` | the demo page: the same code with pretend friends and no server |

## Choices

- **A Durable Object per poll, not KV.** KV keeps the last write when two arrive together, takes one write a second per
  key, can show old votes for a minute, and allows 1,000 writes a day on the free plan. An object handles one request at
  a time, so votes sent in the same second all count, and it deletes itself on a timer.
- **Names, not accounts.** Any nickname, 24 characters. A second Mia becomes "Mia 2".
- **One vote per browser.** The browser keeps a random key; we store its hash. A second device can vote again. Names are
  shown and the maker can take people off, which is enough for a group chat and not enough for anything that matters.
- **Links.** 10 random characters, about 57 bits. Not a hash of the list like Boston's short links: two people sharing
  the same list would land in one poll. Kept out of search and out of the visit counter (`tally.js`).
- **Limits.** 25 events and 30 voters a poll, 5 new polls and 60 requests a minute per visitor.
- **Kept until** a day after the last event, or until the maker deletes it. Cloudflare can restore an object's storage
  for up to 30 days, which the privacy paragraph says.
- **The list is fixed** once sent, so a vote always means the event it was given to.

## Not done

- The maker's controls live in the browser that made the poll. Opening the link on another device shows the friend view.
- Cloudflare Web Analytics would still record `/p/<id>` as a page address. Leave its script off that page.
- Anyone can put any text and web links in a poll under our address, as they already can in the long link. A shipped
  version should accept only events that are on the site.
- New York only. Boston has its own copy of the schedule page and its own short-link worker.

## Run it

```bash
cd poll-worker
npm test                             # node --test, no installs
python3 demo/build.py demo.html      # the demo page
npx wrangler dev                     # the real thing on your machine (set SITE and ALLOWED_ORIGINS to a local copy)
```
