// PROTOTYPE. Which listings go in one reader's weekly email, from the choices they made at sign-up, and what
// to do in a week when little or nothing fits. The sign-up form (signup.js), the emails (render.js) and a sending
// job would all use this one file, so the count someone sees before signing up is the count they get.
//
// A choice is { places: ["brooklyn", "n:astoria"], kinds: ["comedy"], free: true }; an empty list means "any".
// Events are the site's own api/v1 day records (export_api.py), trimmed by slim().
import { rankPicks, collapseRepeats, isRoutine } from "../connector/reddit_post.js";

export const BOROUGHS = { manhattan: "Manhattan", brooklyn: "Brooklyn", queens: "Queens", bronx: "The Bronx", staten_island: "Staten Island" };

// Label, then the site's categories it covers. Tours, cruises, dance classes, deals and services are left out:
// nobody should get an email about a harbor cruise because they asked for "anything in Manhattan".
export const KINDS = {
  music: ["Live music", ["music", "classical"]],
  comedy: ["Comedy", ["comedy"]],
  nightlife: ["DJs & parties", ["clubbing", "party", "nightlife"]],
  theater: ["Theater & dance", ["theater", "dance"]],
  film: ["Film", ["film"]],
  art: ["Art", ["art"]],
  food: ["Food & markets", ["food", "markets"]],
  games: ["Games & trivia", ["gaming"]],
  books: ["Books & talks", ["books", "talks", "tech"]],
  outdoors: ["Outdoors & sports", ["outdoors", "sports", "fitness"]],
  family: ["Kids & family", ["family"]],
  community: ["Community", ["community"]],
};
const KIND_OF = Object.fromEntries(Object.entries(KINDS).flatMap(([k, [, cats]]) => cats.map((c) => [c, k])));

// Neighborhoods by the name people use. The site's own areas split some of them ("Astoria-Woodside"), so each lists
// how its area names start.
export const HOODS = {
  "williamsburg": ["Williamsburg", "brooklyn", /^(East |South )?Williamsburg/],
  "bushwick": ["Bushwick", "brooklyn", /^Bushwick/],
  "greenpoint": ["Greenpoint", "brooklyn", /^Greenpoint/],
  "park-slope": ["Park Slope", "brooklyn", /^Park Slope|South Slope/],
  "gowanus": ["Carroll Gardens, Gowanus & Red Hook", "brooklyn", /^Carroll Gardens/],
  "downtown-brooklyn": ["Downtown Brooklyn & Dumbo", "brooklyn", /^Downtown Brooklyn|^Brooklyn Heights/],
  "fort-greene": ["Fort Greene & Clinton Hill", "brooklyn", /^Fort Greene|^Clinton Hill/],
  "prospect-heights": ["Prospect Heights", "brooklyn", /^Prospect Heights/],
  "crown-heights": ["Crown Heights", "brooklyn", /^Crown Heights/],
  "bed-stuy": ["Bed-Stuy", "brooklyn", /^Bedford-Stuyvesant/],
  "flatbush": ["Flatbush & Ditmas Park", "brooklyn", /^Flatbush/],
  "bay-ridge": ["Bay Ridge", "brooklyn", /^Bay Ridge/],
  "east-village": ["East Village", "manhattan", /^East Village/],
  "west-village": ["West Village", "manhattan", /^West Village/],
  "greenwich-village": ["Greenwich Village", "manhattan", /^Greenwich Village/],
  "lower-east-side": ["Lower East Side", "manhattan", /^Lower East Side/],
  "soho": ["SoHo & Little Italy", "manhattan", /^SoHo/],
  "chinatown": ["Chinatown", "manhattan", /^Chinatown/],
  "chelsea": ["Chelsea", "manhattan", /^Chelsea/],
  "hells-kitchen": ["Hell's Kitchen", "manhattan", /^Hell's Kitchen/],
  "times-square": ["Times Square", "manhattan", /^Midtown-Times Square/],
  "upper-west-side": ["Upper West Side", "manhattan", /^Upper West Side/],
  "upper-east-side": ["Upper East Side", "manhattan", /^Upper East Side/],
  "harlem": ["Harlem", "manhattan", /Harlem/],
  "washington-heights": ["Washington Heights & Inwood", "manhattan", /^Washington Heights|^Inwood/],
  "astoria": ["Astoria", "queens", /^Astoria/],
  "long-island-city": ["Long Island City", "queens", /^Long Island City|^Queensbridge/],
  "ridgewood": ["Ridgewood", "queens", /^Ridgewood/],
  "sunnyside": ["Sunnyside & Woodside", "queens", /^Sunnyside|^Woodside/],
  "jackson-heights": ["Jackson Heights & Elmhurst", "queens", /^Jackson Heights|^Elmhurst/],
  "flushing": ["Flushing", "queens", /^Flushing-/],
  "forest-hills": ["Forest Hills", "queens", /^Forest Hills/],
  "riverdale": ["Riverdale & Kingsbridge", "bronx", /^Riverdale|^Kingsbridge/],
  "south-bronx": ["South Bronx", "bronx", /^Mott Haven|^Concourse|^Yankee Stadium/],
  "belmont": ["Belmont & Bronx Park", "bronx", /^Belmont|^Bronx Park/],
  "st-george": ["St. George & Stapleton", "staten_island", /^St\. George|^Tompkinsville|^Snug Harbor/],
};

// Where to look next when a borough comes up short. Only boroughs people really cross for a night out.
const NEXT_DOOR = { brooklyn: ["manhattan"], queens: ["brooklyn", "manhattan"], bronx: ["manhattan"], manhattan: ["brooklyn"], staten_island: ["brooklyn", "manhattan"] };

/** An api/v1 record as the matching needs it, or null for the kinds the email never carries. */
export function slim(e) {
  const kind = KIND_OF[(e.category || "").toLowerCase()];
  if (!kind || e.sold_out) return null;
  const names = e.neighborhoods || [];
  const hoods = Object.keys(HOODS).filter((h) => HOODS[h][1] === e.area && names.some((n) => HOODS[h][2].test(n)));
  const out = { title: e.title, date: e.start.slice(0, 10), time: e.time_known ? e.start.slice(11, 16) : null, venue: e.venue || "",
    area: e.area || null, hoods, place: e.neighborhood || BOROUGHS[e.area] || "", kind, category: e.category,
    price: e.price || "", free: !!e.free, rank: e.rank ?? 50, url: e.page_slug ? "https://nycfunevents.com/e/" + e.page_slug + "/" : e.url };
  out.routine = isRoutine({ title: e.title, category: e.category, url: e.url });
  return out;
}

const inPlace = (e, places) => !places.length || places.some((p) => p.startsWith("n:") ? e.hoods.includes(p.slice(2)) : e.area === p);
const ofKind = (e, kinds) => !kinds.length || kinds.includes(e.kind);

/** Every listing in [from, to] that fits all three choices. */
export function matching(events, choice, from, to) {
  return events.filter((e) => e.date >= from && e.date <= to && inPlace(e, choice.places) && ofKind(e, choice.kinds) && (!choice.free || e.free));
}

// Open mics, trivia and karaoke are the same every week. They are worth an email to someone who asked for games or
// comedy, but only after everything else; support groups, classes and services never are.
const WEEKLY_OK = /\b(?:trivia|bingo|karaoke|open mic|friday night magic|commander|mtg|dungeons)\b/i;

/** Matches as the email lists them: one line per show, best first, weekly regulars last. `total` counts them all;
 * `picks` holds the first `most`. */
export function ranked(list, most = Infinity) {
  const lines = collapseRepeats([...list].sort((a, b) => a.date.localeCompare(b.date) || String(a.time).localeCompare(String(b.time))));
  const once = lines.filter((e) => !e.routine), weekly = lines.filter((e) => e.routine && WEEKLY_OK.test(e.title));
  const picks = rankPicks(once, most, { linkPenalty: false });
  if (picks.length < most) picks.push(...rankPicks(weekly, most - picks.length, { linkPenalty: false }));
  return { picks, total: once.length + weekly.length };
}

export const FULL = 10;      // most lines in one email
export const ENOUGH = 5;     // fewer than this and the email looks a little further out as well
export const EMPTY_WEEKS = 3; // this many weeks in a row with nothing, then one note offering to widen

/** The next places and kinds to try, nearest to what they asked for first. "Free only" is never dropped: someone
 * who asked for free shouldn't be sent a $40 show. */
export function widen(choice) {
  const steps = [], add = (label, next) => steps.push({ label, choice: { ...choice, ...next } });
  const hoods = choice.places.filter((p) => p.startsWith("n:")).map((p) => HOODS[p.slice(2)][1]);
  const boroughs = choice.places.filter((p) => !p.startsWith("n:"));
  if (hoods.length) {
    const all = [...new Set([...boroughs, ...hoods])];
    add("Elsewhere in " + listOf(all.map((b) => BOROUGHS[b])), { places: all });
  }
  for (const b of [...new Set([...boroughs, ...hoods].flatMap((x) => NEXT_DOOR[x]))].filter((x) => !boroughs.includes(x) && !hoods.includes(x)))
    add("In " + BOROUGHS[b], { places: [b] });
  if (choice.kinds.length && choice.places.length) add("Other things to do in " + placeText(choice), { kinds: [] });
  return steps;
}

/** What this reader gets this week:
 *  send:  { type: "full" | "short", picks, total, extra: { label, picks } | null }
 *  skip:  nothing fits, so no email. A weekly email with nothing in it teaches people to ignore the next one.
 *  note:  the third empty week in a row: one short email offering wider choices, each with this week's count. */
export function plan(events, choice, from, to, emptyWeeksBefore = 0) {
  const { picks, total } = ranked(matching(events, choice, from, to), FULL);
  if (!total) {
    if (emptyWeeksBefore + 1 !== EMPTY_WEEKS) return { type: "skip", picks, total, extra: null, emptyWeeks: emptyWeeksBefore + 1 };
    return { type: "note", picks, total, extra: null, wider: closest(events, choice, from, to), emptyWeeks: EMPTY_WEEKS };
  }
  let extra = null;
  if (total < ENOUGH) {
    const seen = new Set(picks.map((e) => e.url));
    for (const w of widen(choice)) {
      const more = ranked(matching(events, w.choice, from, to), FULL + ENOUGH).picks.filter((e) => !seen.has(e.url) && !e.routine).slice(0, ENOUGH + 1 - total);
      if (more.length) { extra = { label: w.label, picks: more.sort((a, b) => a.date.localeCompare(b.date)) }; break; }
    }
  }
  return { type: total < ENOUGH ? "short" : "full", picks, total, extra, emptyWeeks: 0 };
}

/** Up to three wider choices that keep what they have and add to it, each with how much it brings this week. */
export function closest(events, choice, from, to) {
  return widen(choice).map((w) => {
    const c = { ...w.choice, places: [...new Set([...choice.places, ...w.choice.places])] };
    // "Astoria and Queens" is just Queens
    c.places = c.places.filter((p) => !p.startsWith("n:") || !c.places.includes(HOODS[p.slice(2)][1]));
    return { label: w.label, choice: c, count: ranked(matching(events, c, from, to), 0).total };
  }).filter((w) => w.count).slice(0, 3);
}

export function listOf(a, and = "and") {
  return a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " " + and + " " + a[a.length - 1];
}
const midSentence = (s) => s.replace(/^The /, "the ");
export function placeText(choice) {
  return choice.places.length ? listOf(choice.places.map((p) => midSentence(p.startsWith("n:") ? HOODS[p.slice(2)][0] : BOROUGHS[p]))) : "New York City";
}
/** "free comedy in Brooklyn" */
export function describe(choice) {
  const kinds = choice.kinds.map((k) => KINDS[k][0].replace(/^[A-Z](?![A-Z])/, (c) => c.toLowerCase()));
  return (choice.free ? "free " : "") + (kinds.length ? listOf(kinds) : "things to do") + " in " + placeText(choice);
}
