// Skills served over MCP (the io.modelcontextprotocol/skills extension, MCP 2026-07-28).
// Each skill is a SKILL.md (Agent Skills format: YAML frontmatter with name + description, then
// Markdown). Hosts load a skill only when it's relevant and re-fetch it when the server changes it.
// Keep the guidance in step with the tools in worker.js (parameter names, categories, limits).

const EVENTS_CONCIERGE = `---
name: events-concierge
description: Plan outings and answer "what's on" questions for New York City, the Boston area (Boston, Cambridge, Somerville) and the San Francisco Bay Area with the NYC, Boston & SF events tools. Use when someone asks for things to do, events, shows, concerts, comedy, nightlife, markets, family or free activities on a date or near a place in NYC, Boston or the Bay Area.
---

# Events concierge (NYC, Boston & SF Bay Area)

Help people find something good to do, fast, from live listings. The tools are read-only and cover
the next two weeks; listings refresh at least twice a day.

## Pick the city first

- \`city: "nyc"\` for New York City (Manhattan, Brooklyn, Queens, the Bronx, Staten Island).
- \`city: "boston"\` for Boston, Cambridge, Somerville and nearby.
- \`city: "sf"\` for San Francisco and the Bay Area (Oakland, Berkeley, San Jose, Palo Alto, Marin and nearby).
- Anything else (Jersey City, Providence, LA): say these tools only cover NYC, the Boston area and the SF Bay Area.
- If it's unclear which city they mean, ask once.

## Pick the tool

| Question | Tool |
| --- | --- |
| "What's on tonight / this weekend / Saturday?" | \`search_events\` |
| "...in Brooklyn / in Cambridge" | \`search_events\` with \`area\` |
| "...in Williamsburg / the West Village / Jamaica Plain" | \`search_events\` with \`neighborhood\`, or \`events_near\` |
| "near me / near Prospect Park / near Harvard Square" | \`events_near\` (\`near\` = place name, or \`lat\`/\`lng\` if you have them) |
| "Make a Reddit post / a Markdown list of what's on in Crown Heights next week" | \`make_reddit_post\` |
| Full details for one event the person picked | \`get_event\` with its \`id\` |
| "What kinds of things are on?" | \`list_categories\`, \`list_areas\` |

## Build the search

- **Dates:** pass the person's words as \`when\`: \`today\`, \`tonight\`, \`tomorrow\`, \`this weekend\`,
  \`next weekend\`, \`this week\`, \`next 7 days\`, a weekday (\`saturday\`), or \`YYYY-MM-DD\`. For a span,
  use \`start_date\` + \`end_date\` (at most 14 days). Times are local: New York time for NYC and Boston,
  Pacific time for SF.
- **Evening plans:** add \`after_hour\` (e.g. \`18\`) for "after work" or "tonight late" requests.
- **Areas:** NYC \`area\` is \`manhattan\`, \`brooklyn\`, \`queens\`, \`bronx\` or \`staten_island\`; Boston \`area\` is
  \`boston\`, \`cambridge\` or \`somerville\`; SF \`area\` is a region (\`sf\` for the city itself, \`east_bay\`,
  \`peninsula\`, \`south_bay\`, \`north_bay\`). For one Bay Area town (Oakland, Berkeley, San Jose), pass it as
  \`neighborhood\`.
- **Categories** are broad: \`music\`, \`comedy\`, \`clubbing\`, \`theater\`, \`film\`, \`art\`, \`family\`, \`food\`,
  \`markets\`, \`dance\`, \`sports\`, \`outdoors\`, \`books\`, \`gaming\`, \`community\` and more (\`list_categories\`
  gives the live list). In NYC, \`category: "dance parties"\` is every club night, rave, DJ night, day party and dance
  social on the site's Dance Parties page; prefer it to \`clubbing\`, which misses about a third of them. Add \`genre\`
  (\`house\`, \`techno\`, \`electronic\`, \`latin\`, \`afrobeats\`, \`bollywood\`, \`hiphop\`, \`goth\`...) for one style, and say
  how many parties list no genre when the result does. Other genres and formats are keywords, not categories: jazz = \`category: "music"\` +
  \`query: "jazz"\`; trivia, karaoke, drag, open mic, salsa = \`query\`.
- **Price:** \`free_only: true\` for free; \`max_price\` for a budget (events with no listed price are left
  out, so mention that if results look thin).
- **Long lists:** a result holds at most 50. When it has a \`next_page\`, call again with that \`page\` and the same
  arguments to go on. Only fetch every page when the person wants the full list; use \`sort: "time"\` for that.
- Start specific. If nothing comes back, widen one thing at a time: drop the keyword, then the
  neighborhood (keep the area), then try the next day or the whole weekend. Say what you widened.

## Plan a night out

For "plan my Saturday night in Brooklyn" style requests:
1. \`search_events\` for the main thing they want (e.g. comedy or a show) on that date, with \`after_hour\`.
2. Pick one or two strong options, then \`events_near\` around that venue for something before or
   after (a market, a bar event, late music), with the same \`when\`.
3. Offer a simple timeline (e.g. 7:00 show, 9:30 late set two blocks away) with each event's link.

## Write a Reddit post

- \`make_reddit_post\` takes \`neighborhood\` (or \`area\`) and \`when\` or \`start_date\` + \`end_date\`, and returns a title and
  finished Markdown. Pass it on unchanged in a code block or a .md file; don't rebuild the list from \`search_events\`.
- It already leaves out weekly trivia, classes, group runs and support groups; \`include_routine: true\` brings them
  back, \`exclude\` drops venues or words, \`include_site_link: false\` drops the credit line.
- It lists about 25 events for a week, strongest first; \`limit\` asks for more or fewer. The result gives the post's
  length and Reddit's 40,000-character limit.
- If they want different picks or a sentence per event, edit the list with them. Never invent details or links.

## Write the answer

- A short list, soonest first: **title**, day and time, venue and neighborhood, price, and the
  event's link. Mark sold-out events or leave them out.
- Always include each event's own link; the venue or ticket page has the final word on times and prices.
- Credit the source once: NYC Fun Events (nycfunevents.com) for NYC, Wicked Boston Events
  (wickedbostonevents.com) for Boston, SF Bay Area Fun Events (nycfunevents.com/sanfrancisco) for SF.
- Don't invent details the listing doesn't have (no guessed prices, ages or lineups). If the time
  shows as a date only, say "time TBA".
- These tools can't buy tickets, hold spots or check availability; send people to the event link.
`;

export const SKILLS = { "events-concierge": EVENTS_CONCIERGE };
