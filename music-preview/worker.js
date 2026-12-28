// The 30-second song preview in a music event's details (event_panel.py).
//
// GET /api/preview?title=<event title>  ->  {song: {artist, track, audio, art, link}} or {song: null}
//
// Finds who's playing in the event's title and looks them up in Apple's free iTunes Search API. The page can't ask
// Apple itself: an iPhone's request is sent on to the Music app instead of being answered. A song is only given when
// Apple's artist has exactly the name in the title, because the wrong band is worse than no preview.
// Answers are kept in Cloudflare's cache (free, and not KV). A failed lookup isn't kept, so the next visitor tries again.

const LIVE = ["https://nycfunevents.com", "https://www.nycfunevents.com"];
const STAGING = "https://staging.nyc-fun-events.pages.dev";
const BOTS = /bot|crawl|spider|slurp|headless|lighthouse|python|curl|wget/i;
const APPLE = "https://itunes.apple.com/search";
const FOUND_FOR = 3 * 86400, NONE_FOR = 86400, MAX_TITLE = 300, MAX_NAMES = 3;

// Nights where the names in the title aren't who's playing (tributes, themed parties), and things that aren't a show
const SKIP = new RegExp("\\b(?:" + [
  "karaoke", "open\\s+(?:mic|jam)", "house\\s+band", "cover\\s+band", "trivia", "bingo", "brunch", "jam\\s+session", "sing[-\\s]?along", "dance\\s+party",
  "listening\\s+(?:party|session)", "dj\\s+(?:night|set)", "silent\\s+disco", "battle\\s+of\\s+the\\s+bands", "(?:vinyl|emo|goth|theme|disco|\\d0s)\\s+(?:night|party)", "disco\\s+ball",
  "tributes?", "salutes?", "celebrat\\w+", "honou?ring", "remembering", "homage", "(?:music|songs|sounds?|life|lives|times|spirit|best|night|evening|festival)\\s+of", "performs?", "plays",
  "singing", "experience", "candlelight", "vs", "versus", "inspired\\s+by", "in\\s+the\\s+style", "sings",
  "class(?:es)?", "workshops?", "lessons?", "essentials", "fundamentals", "intro(?:duction)?\\s+to", "after\\s+effects", "photoshop", "ableton", "seminar", "lecture", "camp", "cruise",
  "exhibitions?", "murder\\s+mystery", "paint", "add[-\\s]?on", "not\\s+an?\\s+(?:event|concert)\\s+ticket",
].join("|") + ")\\b", "i");
// A title or part of one made only of these isn't a name ("Live Jazz", "New Year's Eve 2026")
const PLAIN = new Set(("a an and the of in on at for to with by from this every all our your free live music jazz blues folk soul funk rock pop r b rnb hip hop house techno disco latin salsa swing bachata reggae " +
  "reggaeton classical indie metal punk country bluegrass gospel opera dance dancing fusion acoustic electronic night nights late early day days evening afternoon morning matinee weekly monthly annual " +
  "monday mondays tuesday tuesdays wednesday wednesdays thursday thursdays friday fridays saturday saturdays sunday sundays weekend january february march april may june july august september october " +
  "november december winter spring summer fall autumn holiday holidays christmas xmas hanukkah halloween thanksgiving valentines new year years nye eve happy hour hours open jam session sessions party parties " +
  "show shows showcase concert concerts recital series festival fest event events performance club lounge bar cafe piano guitar violin organ big band bands orchestra ensemble trio quartet quintet sextet duo solo " +
  "group choir chorus singer singers songwriter songwriters dj djs special guest guests friends more tba tbd tickets ticket nyc ny york city brooklyn queens manhattan bronx harlem astoria bushwick " +
  "williamsburg love peace wave darkwave industrial magic dinner lunch drinks food art arts culture fun community family kids first last second third one two three full set sets set1 set2 late show early").split(" "));

const clean = s => s.replace(/^[\s,.:;|/•*~+&"“”–—-]+|[\s,:;|/•*~+&"“”–—-]+$/g, "").replace(/\s+/g, " ");

export function norm(s) {
  return String(s || "").normalize("NFKD").toLowerCase().replace(/[\u0300-\u036f'’‘`´]/g, "").replace(/[&+]/g, " and ").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}
const bare = s => norm(s).replace(/^the /, "");
export const sameAct = (a, b) => !!bare(a) && bare(a) === bare(b);

const words = s => s.split(/\s+/).length;
const SPLIT = /\s*[,/|•+&]\s*|\s+(?:and|x|b2b)\s+/i, THEIR = /\s+(?:&|\+|and)\s+(?=(?:the|his|her|their|friends)\b)/i;
const isPlain = s => norm(s).split(" ").every(w => PLAIN.has(w) || /^\d+(?:st|nd|rd|th|pm|am|s)?$/.test(w));
// What follows a name without being part of it
const tail = s => clean(clean(s).replace(/\s+(?:(?:north american|world|us|usa|farewell|reunion|album|record|ep|single|the)\s+)*(?:tour|release(?:\s+(?:show|party|concert))?|tickets?|live|in concert|residency|(?:night|day|set|vol\.?)\s*\d+.*)$/i, ""));

// Who might be playing, most likely first. Nothing when the title doesn't say.
export function actsIn(title) {
  title = String(title || "").slice(0, MAX_TITLE);
  if (SKIP.test(title)) return [];
  let s = clean(title.replace(/[([{][^)\]}]*[)\]}]/g, " "));
  s = s.replace(/^(?:(?:free|sold\s*out|postponed|rescheduled|new date|just added)\s*[:!–—-]+\s*)+/i, "");   // "FREE: ...", but Free Range and Free Nationals keep their names
  s = clean(s.replace(/^[^:]{1,60}?\b(?:presents\b\s*:?|present\s*:)\s*/i, ""));
  const out = [], seen = new Set();
  const add = (name, short) => {
    name = tail(name).replace(/^(?:(?:very\s+)?special\s+guests?|headliner|featuring)\s+/i, "");
    const n = bare(name);
    // One word cut out of a longer title is too often just a word: "Peace, Love & Lights" isn't the band Peace
    if (n.length < 2 || seen.has(n) || isPlain(name) || (short && words(name) < 2)) return;
    seen.add(n); out.push(name);
  };
  // "Earth, Wind & Fire" and "Panic! at the Disco" are tried whole, a long line-up only name by name
  const lineup = part => words(part) > 6 && SPLIT.test(part);
  // "Mojo & the Mayhem" has Mojo in it, not a band called the Mayhem
  const each = part => { if (SPLIT.test(part)) part.replace(THEIR, "\n").split(SPLIT).forEach(p => add(p.split("\n")[0], true)); };
  const m = /\s*:\s+|:$|\s+[-–—@|•]+\s+|\s+(?:w\/|at\s|with\s|feat(?:uring)?\b\.?|ft\b\.?|starring\s)\s*/i.exec(s);
  const left = m ? s.slice(0, m.index) : s, right = m ? s.slice(m.index + m[0].length) : "";
  if ((!m || (/at|with/i.test(m[0]) && words(s) < 6)) && !lineup(s)) add(s);
  if (m && !lineup(left)) add(left, !/\b(?:tour|album|release|residency|live|night\s+\d|solo)\b/i.test(right));
  const solo = left.replace(/\s+(?:duo|trio|quartet|quintet|sextet|septet|octet|nonet|group|band)$/i, "");
  if (solo !== left) add(solo, true);
  each(left);
  if (m && /:|w\/|with|feat|ft|starring/i.test(m[0]) && !/\b(?:party|rave|hits|bash|ball|covers?|unplugged)\b/i.test(left)) {
    const guests = right.split(/\s+[-–—@|]\s+|\s+at\s+|:\s+/)[0];
    if (!lineup(guests)) add(guests, true);
    each(guests);
  }
  return out.slice(0, MAX_NAMES);
}

const from = (u, hosts) => { try { const x = new URL(u); return x.protocol === "https:" && hosts.some(h => x.hostname === h || x.hostname.endsWith("." + h)) ? x.href : ""; } catch { return ""; } };

export function pick(results, name) {
  for (const r of results || []) {
    if (!sameAct(r.artistName, name)) continue;
    const audio = from(r.previewUrl, ["apple.com"]), link = from(r.trackViewUrl, ["apple.com"]);
    if (audio && link) return { artist: r.artistName, track: r.trackName || "", audio, art: from(r.artworkUrl100, ["mzstatic.com", "apple.com"]), link };
  }
  return null;
}

let restUntil = 0;   // Apple allows about 20 lookups a minute: when it says no, leave it alone for a minute

async function lookup(name, ctx) {
  const cache = globalThis.caches && caches.default;
  const key = new Request(`${LIVE[0]}/api/preview/act/${encodeURIComponent(bare(name))}`);
  const kept = cache && await cache.match(key);
  if (kept) return (await kept.json()).song;
  if (Date.now() < restUntil) throw new Error("resting");
  const r = await fetch(`${APPLE}?${new URLSearchParams({ term: name, media: "music", entity: "song", attribute: "artistTerm", limit: "25", country: "US" })}`,
    { headers: { "User-Agent": "Mozilla/5.0 (compatible; nycfunevents.com)", Accept: "application/json" }, signal: AbortSignal.timeout(5000) });
  if (r.status === 403 || r.status === 429) restUntil = Date.now() + 60000;
  if (!r.ok) throw new Error(`Apple ${r.status}`);
  const song = pick(JSON.parse(await r.text()).results, name);
  if (cache) ctx.waitUntil(cache.put(key, new Response(JSON.stringify({ song }), { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${song ? FOUND_FOR : NONE_FOR}` } })));
  return song;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url), origin = request.headers.get("Origin");
    const answer = (status, body, keep) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", "Cache-Control": keep ? `public, max-age=${keep}` : "no-store",
      "X-Robots-Tag": "noindex", ...(origin === STAGING ? { "Access-Control-Allow-Origin": STAGING } : {}), Vary: "Origin" } });
    if (url.pathname !== "/api/preview" || request.method !== "GET") return answer(404, {});
    // A page of ours sends no Origin here; another site's page does, or is marked cross-site
    if (origin ? !LIVE.includes(origin) && origin !== STAGING : request.headers.get("Sec-Fetch-Site") === "cross-site") return answer(403, {});
    if (BOTS.test(request.headers.get("User-Agent") || "bot")) return answer(403, {});
    const names = actsIn(url.searchParams.get("title"));
    if (!names.length) return answer(200, { song: null }, NONE_FOR);
    if (env.RATE && !(await env.RATE.limit({ key: request.headers.get("CF-Connecting-IP") || "unknown" })).success) return answer(429, {});
    try {
      for (const name of names) {
        const song = await lookup(name, ctx);
        if (song) return answer(200, { song }, 3600);
      }
      return answer(200, { song: null }, 3600);
    } catch { return answer(503, {}); }
  },
};
