# NYC Fun Events: Add Event submission worker

A Cloudflare Worker behind the site's **Add Event** form (`nyc-events-submissions` on the account,
`https://nyc-events-submissions.boston-events-submissions.workers.dev`).

- **`POST /`** takes an event, or `{ "type": "suggest_venue", ... }` for a venue suggestion. It checks
  the site's origin, a hidden honeypot field, the fields themselves and per-visitor limits, then starts
  `.github/workflows/community-event.yml` with `workflow_dispatch`.
- **Events** become a pull request that adds them to `community_events.json`. Merge it to publish
  (the site redeploys in a few minutes); close it to reject. Nothing goes live without that merge.
- **Venue suggestions** are saved to `suggested_venues.json` on main, as before.
- **The submitted website** (an event's link or website field, a venue suggestion's site) is tried
  against the generic scrapers (`scripts/probe_source.py`), so the site's whole calendar can be followed:
  - a scraper finds upcoming events → a pull request adds the site to `discovered_sources.json`. With
    the `GEMINI_API_KEY` Actions secret set, `scripts/ai_review.py` merges it when the site is clearly
    a real NYC venue or organizer and starts a scrape; otherwise it waits for you to merge.
  - the site loads but no scraper reads it (a calendar built in the browser, a custom layout) → an
    issue titled "Needs a scraper: <domain>" asks for a hand-written one (one open issue per site).
  - ticketing, social and link sites (Eventbrite events, Luma, Instagram...) and existing sources are skipped.
- **`GET /health`** says whether the worker is accepting submissions (`accepting: false` until the
  GitHub token is set).

## The GitHub token

The worker only needs to *start* the workflow; the workflow does the git work with its own
short-lived token. So the token can be narrow:

1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** →
   Generate new token.
2. Repository access: **Only select repositories** → `BehlV10/nyc_events`.
3. Repository permissions: **Actions: Read and write** (Metadata: Read-only is added automatically).
   Nothing else.
4. Copy the token into the worker, never into the repo or a chat:
   Cloudflare dashboard → Workers & Pages → `nyc-events-submissions` → Settings →
   Variables and Secrets → Add → type **Secret**, name `GITHUB_TOKEN` → Deploy.
   (Or `npx wrangler secret put GITHUB_TOKEN` from this folder.)

Without it the worker answers "The form isn't taking submissions right now", and the form shows that.

For the review pull requests, also turn on GitHub → repo Settings → Actions → General →
**Allow GitHub Actions to create and approve pull requests**. Without it, each submission opens an
issue with a one-click link to the pull request instead.

## Limits

- 5 submissions a minute per visitor (`SUBMIT_RATE_LIMITER` binding).
- 10 a day per visitor and 60 a day in total (`DAILY_LIMIT_*`, counted in the
  `NYC_SUBMISSION_LIMITS` KV namespace). Both are approximate.
- Optional: set a `TURNSTILE_SECRET_KEY` secret to require a Turnstile token (only after the site
  renders the widget).

## Deploy and test

```bash
cd cloudflare-worker
npm install
npx wrangler login
npm run deploy        # uses wrangler.toml; secrets are kept
npm test              # node --test, GitHub is faked
```

The site's form uses this worker by default (`DEFAULT_SUBMISSION_ENDPOINT` in `template.py`). Set
the `EVENT_SUBMISSION_ENDPOINT` environment variable at build time to point elsewhere, or to an empty
value to turn the form off. Only the NYC page posts here; the SF and Chicago pages don't.
