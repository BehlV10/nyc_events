# NYC Fun Events — Neighborhood Alerts Worker (Cloudflare + D1 + Resend)

Stores per-subscriber neighborhood & category alert preferences in Cloudflare D1 and exposes HMAC-signed
1-click preference/unsubscribe links. The actual digests are rendered and sent by
`scripts/neighborhood_alerts.py` (triggered by `.github/workflows/neighborhood-alerts.yml`).

## 1. Test with your own email right now (zero Worker setup needed)

1. Sign up for a free [Resend](https://resend.com/) account (3,000 emails/month free) and create an API key.
2. Before verifying `nycfunevents.com` DNS in Resend, you can send test emails to **your own Resend account email**
   using `onboarding@resend.dev`:

```bash
RESEND_API_KEY=re_... \
ALERTS_FROM_EMAIL="NYC Fun Events <onboarding@resend.dev>" \
python3 scripts/neighborhood_alerts.py \
  --send-test you@example.com \
  --neighborhoods williamsburg,east-village \
  --categories music,comedy \
  --cadence weekend
```

## 2. Deploy the Cloudflare Worker + D1 database (when ready for subscribers)

```bash
cd alerts-worker

# Create the D1 database and paste the returned database_id into wrangler.toml
npx wrangler d1 create nyc-events-alerts

# Create the subscribers table
npx wrangler d1 execute nyc-events-alerts --remote --file=schema.sql

# Set the two random secrets (save the same values in GitHub Actions repo secrets)
npx wrangler secret put ALERTS_ADMIN_TOKEN
npx wrangler secret put ALERTS_SIGNING_SECRET
# Sends the confirmation emails; signups stay closed without it
npx wrangler secret put RESEND_API_KEY

# Deploy
npx wrangler deploy
```

## 3. Add secrets to GitHub Actions

In `BehlV10/nyc_events` → **Settings → Secrets and variables → Actions**, add:
- `RESEND_API_KEY` — Resend API key
- `ALERTS_WORKER_URL` — e.g. `https://nyc-events-alerts.<your-subdomain>.workers.dev`
- `ALERTS_ADMIN_TOKEN` — same value as in the Worker
- `ALERTS_SIGNING_SECRET` — same value as in the Worker
- `ALERTS_FROM_EMAIL` (optional) — e.g. `NYC Fun Events <alerts@nycfunevents.com>` (after verifying your domain in Resend)

## 4. Subscribe yourself via curl (smoke test)

```bash
curl -X POST "$ALERTS_WORKER_URL/subscribe" \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","neighborhoods":["williamsburg","east-village"],"categories":["music","comedy"],"cadence":"weekend"}'
```

## 5. Individual signup links for each Reddit post / newsletter type

`/alerts/` reads URL query parameters to render a tailored 1-field signup for any post:

- **Neighborhood posts:**
  - Astoria: `https://nycfunevents.com/alerts/?preset=astoria`
  - Prospect Heights: `https://nycfunevents.com/alerts/?preset=prospect-heights`
  - Crown Heights: `https://nycfunevents.com/alerts/?preset=crown-heights`
  - East Village: `https://nycfunevents.com/alerts/?preset=east-village`
  - Williamsburg: `https://nycfunevents.com/alerts/?preset=williamsburg`
- **Borough posts:**
  - Brooklyn: `https://nycfunevents.com/alerts/?preset=brooklyn`
  - Queens: `https://nycfunevents.com/alerts/?preset=queens`
  - Manhattan: `https://nycfunevents.com/alerts/?preset=manhattan`
- **Category / Free posts:**
  - Comedy: `https://nycfunevents.com/alerts/?preset=comedy`
  - Live Music: `https://nycfunevents.com/alerts/?preset=live-music`
  - DJ & Nightlife: `https://nycfunevents.com/alerts/?preset=dj-nightlife`
  - Free Events: `https://nycfunevents.com/alerts/?preset=free`
- **Any custom combo:**
  - `https://nycfunevents.com/alerts/?area=williamsburg+greenpoint&cat=music,comedy&cadence=weekend`


The reply never contains a link to the subscription. Open the email and press the button to confirm.

## Before real subscribers

- There is no signup form on the site yet; only the curl call above reaches `POST /subscribe`.
- US commercial email needs a postal address in the footer, and the digest has none.
