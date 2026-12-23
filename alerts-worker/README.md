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

## Before opening sign-ups to the public

`POST /subscribe` accepts any address, so someone could sign up a person who never asked. Add a confirmation email
(store the row as pending, activate it from a signed link) before linking a form to it. A sign-up for an address that
is already stored changes nothing; people edit or restart their alerts from the link in their email.
