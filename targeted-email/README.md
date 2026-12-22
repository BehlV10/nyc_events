# Prototype: a weekly email for just your neighborhoods and kinds of events

Not used by the site. Nothing here sends email or stores an address.

- `match.js`: which listings fit a reader's choices, what a thin or empty week does (`plan`), and wider choices.
- `render.js`: the email (subject, preview, HTML, text).
- `signup.js`: the choices for /newsletter/, with a live count of matches.
- `check.mjs`: how often each kind of choice comes up empty: `node targeted-email/check.mjs api/v1/days 2026-12-25`
- `demo.html` + `build_demo.mjs`: a one-file demo: `node targeted-email/build_demo.mjs api/v1/days out.html`
- Tests: `node --test` in this folder (`tests/test_targeted_email.py` runs them).

It reads the `api/v1/days/*.json` files the build already writes and ranks with `connector/reddit_post.js`.

## Left to build for real
1. A place to keep choices (Cloudflare D1), with a confirmation email before the first send.
2. A signed link per reader for "Change what you get" and "Unsubscribe", plus the one-click unsubscribe header.
3. The Thursday job: read the choices, `plan`, `email`, send, count empty weeks, handle bounces.
4. A sending service, its DNS records on a subdomain, and a mailing address in the footer (US law asks for one).
5. The privacy page: addresses and choices would live outside HubSpot too.
6. A small file of the week's listings for the live count. The demo's is about 1.1 MB before compression.
