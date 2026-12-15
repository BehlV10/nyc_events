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

`events.json` isn't in git and the site no longer publishes it, so build from the newest copy: the one the
daily run on this Mac writes (`~/sites-ops/nyc_events/events.json`) or the `data` branch (GitHub Actions),
whichever was generated later. From the repo root:

```bash
mkdir -p reddit
git fetch -q origin data && git show origin/data:events.json > reddit/events.data.json
python3 -c "import json,shutil,sys; a,b=sys.argv[1:]; g=lambda p: json.load(open(p)).get('generated_at',''); shutil.copy(max((a,b),key=g),'reddit/events.json'); print('using',max((a,b),key=g))" ~/sites-ops/nyc_events/events.json reddit/events.data.json
python3 scripts/generate_reddit_roundup.py --events reddit/events.json --weekday --out reddit/weekday-roundup-$(date +%F).md  # weekday
python3 scripts/generate_reddit_roundup.py --events reddit/events.json --out reddit/weekend-roundup-$(date +%F).md            # weekend
```

Keep "weekday" or "weekend" in the file name: the email code uses it to pick the header button label.
Merging duplicate events takes about 5 minutes, so run it in the background.

It writes the email to `email/<mode>-roundup-<today>.html` (`reddit/` and `email/` are
git-ignored) and prints the subject, preview text, size and the **HubSpot audience** line (subscription type and list, taken
from `AUDIENCES` in `scripts/reddit_to_email.py`, which a test pins to the table above). `scripts/reddit_to_email.py` does the
email part:

- Picks, links, times, prices and the hand-written notes from `highlights.json` are copied word for
  word; nothing is written by a model. Picks without notes are the first to go if the email is too big.
- A weather row for each day comes from Open-Meteo (free, no key). The weekend post is grouped by
  category, not day, so the days come from the date range in its title. If the fetch fails the row is
  left out, so check it's there.
- One centered header button, "See all weekend/weekday picks →", links to /highlights/.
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
   from the script's "HubSpot audience" line** (`subscriptionTypeId` and `includeListIds: [<list>]`).
   Copies keep the original's audience, so set both every time, whichever email you copied from: a
   weekday email must never go to the weekend list or the reverse. If the line says UNKNOWN, ask the
   user which list it's for before going on.
4. `GET_CONTENT`, then `EDIT_CONTENT`, resending the whole layout unchanged except for the one rich text
   module (`EmailTextModule`, usually `module-0-0-0`), whose `html` becomes the new email file's contents.
   Keep every section, column and module id and all styles, including the footer module.
5. `GET_EMAIL_DETAILS` and check subject, preview and sender, and that `subscriptionTypeId` and
   `includeListIds` **exactly** match the audience line (no other list, nothing in `exclusionListIds`
   you didn't put there). If they don't, `UPDATE` again and recheck; never hand over an email whose
   audience is wrong. Then
   `PREVIEW_CONTENT` and check the text starts with the header, the weather row and the first day.

Also look at the other weekday/weekend emails that are still drafts or scheduled
(`search_crm_objects` on `MARKETING_EMAIL`, `hs_publish_status` not `PUBLISHED`) and `GET_EMAIL_DETAILS`
each one: tell the user about any whose audience doesn't match its name (a scheduled email has to be
cancelled in HubSpot before it can be fixed).

Sending, test sends and scheduling aren't possible through the connector. Give the user the email's
HubSpot link and suggest a test send to themselves, then scheduling it for the time in the table above. When scheduling, HubSpot's review panel shows
"Send to"; it should name the same list as the audience line.
Note any `readinessWarnings` HubSpot returns.
