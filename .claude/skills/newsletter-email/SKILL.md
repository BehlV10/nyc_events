---
name: newsletter-email
description: Build the NYC Fun Events weekday (Mon–Thu) or weekend (Fri–Sun) newsletter email from the site's events, with a weather row, and set it up as a HubSpot draft for the right subscriber list. Use when asked to make, draft or prepare the weekday or weekend email / newsletter.
argument-hint: weekday | weekend
---

# Weekday / weekend newsletter email (NYC)

Two emails go out each week, each to its own HubSpot subscription:

| Email | Days | Goes out | Subscription type | Segment (list) |
|---|---|---|---|---|
| weekday | Mon–Thu | Sunday evening | NYC Weekday Picks `4222754328` | NYC Weekday Picks subscribers `13` |
| weekend | Fri–Sun | Thursday afternoon | NYC Weekend Picks `4222754509` | NYC Weekend Picks subscribers `14` |

Both the light and dark sign-up forms on /newsletter/ feed those same subscriptions, so these two
lists are the whole audience. Sender: **NYC Fun Events** `<admin@nycfunevents.com>`,
brand **NYC Fun Events** (`brandId` 0).

The argument says which email (`weekday` or `weekend`); if it's missing, ask. The email always covers
the next upcoming Mon–Thu or Fri–Sun.

## 1. Build the email

`events.json` isn't in git and the local copy is often days old, so build from the copy the live site
publishes (the scraper updates it several times a day). From the repo root:

```bash
mkdir -p reddit
curl -sf https://nycfunevents.com/events.json -o reddit/events.json
python3 scripts/generate_reddit_roundup.py --events reddit/events.json --weekday --out reddit/weekday-roundup-$(date +%F).md  # weekday
python3 scripts/generate_reddit_roundup.py --events reddit/events.json --out reddit/weekend-roundup-$(date +%F).md            # weekend
```

Keep "weekday" or "weekend" in the file name: the email code uses it to pick the header button label.
Merging duplicate events takes about 5 minutes, so run it in the background.

It writes the email to `email/<mode>-roundup-<today>.html` (`reddit/` and `email/` are
git-ignored) and prints the subject, preview text and size. `scripts/reddit_to_email.py` does the
email part:

- Picks, links, times, prices and the hand-written notes from `highlights.json` are copied word for
  word; nothing is written by a model. Picks without notes are the first to go if the email is too big.
- A weather row for each day comes from Open-Meteo (free, no key). The weekend post is grouped by
  category, not day, so the days come from the date range in its title. If the fetch fails the row is
  left out, so check it's there.
- One header button, "See all weekend/weekday picks →", links to /highlights/.
- The HTML stays under 20KB so Gmail won't clip it after HubSpot adds its tracking.

Picks with a note in `highlights.json` show it under the pick. If the big shows have none, offer to
write one-line, factual notes from the event pages and rerun before going on.

## 2. Show it to the user

Open the HTML in the browser pane at about 640px wide, screenshot it, and report: subject, preview
text, picks kept, size, and the weather row. Wait for the user to OK it, or make the
changes they ask for and rerun.

## 3. Make the HubSpot draft

Every write below needs the user's OK first: show what will be created, then wait for yes.

1. Find the newest **sent** NYC email to copy (it already has the right template, brand, sender and
   unsubscribe footer): `search_crm_objects` on `MARKETING_EMAIL`, sorted by `hs_createdate` descending,
   and take the latest with "NYC" in `hs_name` and `hs_publish_status` = `PUBLISHED`.
   "NYC Weekend Guide (Nov 27-29, 2026)" (`610012601742`) works if nothing newer turns up.
2. `manage_marketing_email` `CLONE` it, named like `NYC Weekend Guide (Dec 4-6, 2026)` or
   `NYC Weekday Guide (Nov 30-Dec 3, 2026)`. If the result says `CREATION_PENDING`, poll with
   `POLL_EMAIL_CREATION` until you get the `marketingEmailObjectId`.
3. `UPDATE` the copy: `subject` and `previewText` from the script, plus the **subscription type and list
   from the table above for this email**. Copies keep the original's audience, so set both every time:
   a weekday email must never go to the weekend list or the reverse.
4. `GET_CONTENT`, then `EDIT_CONTENT`, resending the whole layout unchanged except for the one rich text
   module (`EmailTextModule`, usually `module-0-0-0`), whose `html` becomes the new email file's contents.
   Keep every section, column and module id and all styles, including the footer module.
5. `GET_EMAIL_DETAILS` and check subject, preview, subscription type, `includeListIds` and sender. Then
   `PREVIEW_CONTENT` and check the text starts with the header, the weather row and the first day.

Sending, test sends and scheduling aren't possible through the connector. Give the user the email's
HubSpot link and suggest a test send to themselves, then scheduling it for the time in the table above.
Note any `readinessWarnings` HubSpot returns.
