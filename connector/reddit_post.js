// The Reddit post layout, shared by the connector's make_reddit_post tool (worker.js) and the "Make a Reddit
// post" panel on the neighborhood pages: neighborhood_pages.py copies this file into /neighborhoods/reddit.js
// with the `export` keywords removed. So: no imports, and only syntax a few-years-old phone browser can run.
//
// A pick is { title, url, venue, date: "2026-12-18", time: "19:30" or null, price, free, sold_out, category,
// place (shown when it isn't the post's own area), also: "also Sat, Dec 19" }.

export const REDDIT_MAX_CHARS = 40000;   // Reddit's limit for a post body

// Links the weekly roundups don't post: social pages that need a login, Eventbrite, and listing sites.
const NO_POST_HOSTS = ["facebook.com", "fb.com", "fb.me", "instagram.com", "instagr.am", "eventbrite.com", "eventbrite.co.uk",
  "evbuc.com", "songkick.com", "bandsintown.com", "donyc.com", "do617.com", "allevents.in", "seatgeek.com", "stubhub.com",
  "vividseats.com", "eventschaser.com", "hothousejazz.com", "thecomedybureau.com", "harvardsquare.com",
  "thebostoncalendar.com", "events.brooklynpaper.com", "events.bxtimes.com", "events.qns.com", "nyctrivialist.com"];

export function postableLink(url) {
  const m = /^https?:\/\/([^/?#:]+)/i.exec(url || "");
  if (!m) return false;
  const host = m[1].toLowerCase();
  if (NO_POST_HOSTS.some((h) => host === h || host.endsWith("." + h))) return false;
  if (/\.ics(?:[?#]|$)/i.test(url)) return false;   // a calendar feed, not a page
  return !/^https?:\/\/[^/]+\/e\/[^/?#]*-tickets-\d+/i.test(url);   // Eventbrite on any of its country domains
}

// Standing services, classes and group runs: never news to a neighborhood.
const ROUTINE = new RegExp("\\b(?:support group|support letters|counsell?ing|appointments? available|(?:smart|refuge) recovery|"
  + "(?:aa|na|al-anon) meeting|testing (?:mon|tues|wednes|thurs|fri|satur|sun)days?|(?:hiv|sti|std|covid) test(?:ing|s)?|blood drive|"
  + "office hours|info(?:rmation)? session|webinar|run club|(?:community|group|loop|social) run|language exchange|"
  + "story ?time|speed dating|singles (?:mixer|party|mingle)|bottle service|class|classes|lessons?|"
  + "school tour|bible study|worship|(?:sunday|church) service)\\b", "i");
// Weekly nights and workouts, unless it's a special edition ("Holiday Trivia", "Karaoke Finals").
const WEEKLY = /\b(?:trivia|bingo|karaoke|open mic|friday night magic|commander|mtg|dungeons (?:and|&) dragons|happy hour|yoga|hatha|vinyasa|pilates|zumba|fitness|circuit training)\b/i;
const SPECIAL = /\b(?:holiday|christmas|xmas|hanukkah|kwanzaa|new year|nye|halloween|valentine|anniversary|edition|finals?|championship|launch|premiere)/i;

export function isRoutine(pick) {
  const title = (pick.title || "").replace(/\b(?:working|world|first|master|middle|upper|high)[ -]?class\b/gi, " ");
  if ((pick.category || "").toLowerCase() === "dance class" || ROUTINE.test(title)) return true;
  return WEEKLY.test(title) && !SPECIAL.test(title);
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const LONG_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function dateParts(iso) {
  const d = new Date(iso + "T12:00:00Z");
  return { dow: d.getUTCDay(), month: MONTHS[d.getUTCMonth()], day: d.getUTCDate(), year: d.getUTCFullYear() };
}

/** "Fri, Dec 18" */
export function shortDate(iso) {
  const p = dateParts(iso);
  return DAYS[p.dow] + ", " + p.month + " " + p.day;
}

/** "19:30" -> "7:30PM", "20:00" -> "8PM" */
export function timeLabel(hhmm) {
  const m = /^(\d{2}):(\d{2})/.exec(hhmm || "");
  if (!m) return "";
  const h = Number(m[1]);
  return ((h + 11) % 12 + 1) + (m[2] === "00" ? "" : ":" + m[2]) + (h < 12 ? "AM" : "PM");
}

/** Plain text that can't turn into Markdown: listing titles are other people's words. */
export function mdText(s) {
  return String(s == null ? "" : s).replace(/\s+/g, " ").trim().replace(/[\\`*_[\]~^<>#|]/g, "\\$&");
}

function mdUrl(url) {
  return String(url).trim().replace(/[\s()<>\\[\]]/g, (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0"));
}

const CITY = "(?:new york(?: city)?|nyc|manhattan|brooklyn|queens|(?:the )?bronx|staten island|boston|cambridge|somerville|san francisco|oakland|berkeley)";
const CITY_TAIL = new RegExp("\\s*,\\s*" + CITY + "(?:\\s*,?\\s*[a-z]{2})?(?:\\s+\\d{5})?(?:\\s*,?\\s*(?:usa?|united states))?$", "i");
const CITY_PARENS = new RegExp("\\s*\\((?:[^()]*,\\s*)?" + CITY + "\\s*(?:,[^()]*)?\\)$", "i");

/** "Cordelia, Brooklyn" and "Barn (1 Main St, Brooklyn, NY 11216, USA)" without the address. */
export function venueName(v) {
  const s = (v || "").trim();
  return s.replace(CITY_PARENS, "").replace(CITY_TAIL, "").trim() || s;
}

function pickLine(p) {
  const name = venueName(p.venue);
  const title = (p.title || "").trim().replace(/\s*:$/, "");
  const venue = name && !title.toLowerCase().includes(name.toLowerCase()) ? name : "";
  const facts = [p.times || timeLabel(p.time), p.free ? "Free" : p.price, p.place, p.also].filter(Boolean).map(mdText).join(" · ");
  return "* **[" + mdText(title) + "](" + mdUrl(p.url) + ")**" + (venue ? " @ " + mdText(venue) : "") + (facts ? " · " + facts : "");
}

function key(s) { return (s || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim(); }

/** One line per event: a second show the same day joins its times, other days become "also Sat, Dec 19". */
export function collapseRepeats(picks) {
  const groups = new Map();
  for (const p of picks) {
    const k = (key(p.title) || p.title) + "|" + key(p.venue);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(p);
  }
  return [...groups.values()].map((all) => {
    const first = all[0];
    const times = [...new Set(all.filter((p) => p.date === first.date && p.time).map((p) => timeLabel(p.time)))];
    const dates = [...new Set(all.map((p) => p.date))].slice(1);
    const out = { ...first };
    if (times.length > 1) out.times = times.length > 3 ? times[0] + " and later" : times.slice(0, -1).join(", ") + " & " + times[times.length - 1];
    if (dates.length) out.also = dates.length > 3 ? "also " + dates.length + " more days to " + shortDate(dates[dates.length - 1]) : "also " + dates.map(shortDate).join(", ");
    return out;
  });
}

/** At most `limit` picks, shared fairly between days and spread over each day (not just its earliest). */
export function spreadPicks(picks, limit) {
  if (picks.length <= limit) return picks;
  const byDay = new Map();
  for (const p of picks) byDay.set(p.date, [...(byDay.get(p.date) || []), p]);
  const keep = new Set();
  let left = limit, daysLeft = byDay.size;
  for (const day of [...byDay.values()].sort((a, b) => a.length - b.length)) {
    const n = Math.min(day.length, Math.floor(left / daysLeft));
    for (let i = 0; i < n; i++) keep.add(day[Math.floor((i * day.length) / n)]);
    left -= n;
    daysLeft--;
  }
  return picks.filter((p) => keep.has(p));
}

/** { title, body } for picks already in start order. `site` ({ name, url }) adds the one line crediting the list. */
export function redditPost({ place, from, to, picks, site }) {
  const a = dateParts(from), b = dateParts(to);
  const day = (p) => DAYS[p.dow] + " " + p.month + " " + p.day;
  const title = "Things to do in " + place + ": " + (from === to ? "" : day(a) + " – ") + day(b) + ", " + b.year;
  const out = ["Here's what's on in " + mdText(place) + (from === to ? " on " + LONG_DAYS[a.dow] : "") + ". Add anything I missed in the comments!"];
  if (site) out.push("", "*Event list from [" + mdText(site.name) + "](" + mdUrl(site.url) + "), updated twice a day.*");
  let cur = null;
  for (const p of picks) {
    if (p.date !== cur) {
      cur = p.date;
      const d = dateParts(cur);
      out.push("", "## 📅 " + (LONG_DAYS[d.dow] + ", " + d.month + " " + d.day).toUpperCase());
    }
    out.push(pickLine(p));
  }
  return { title, body: out.join("\n") + "\n" };
}
