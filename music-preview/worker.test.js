import assert from "node:assert/strict";
import test from "node:test";
import worker, { actsIn, norm, pick, sameAct } from "./worker.js";

const SITE = "https://nycfunevents.com", STAGING = "https://staging.nyc-fun-events.pages.dev";
const song = (artistName, more = {}) => ({ artistName, trackName: "A Song", previewUrl: "https://audio-ssl.itunes.apple.com/a.m4a", artworkUrl100: "https://is1-ssl.mzstatic.com/a.jpg", trackViewUrl: "https://music.apple.com/us/album/1", ...more });
const ctx = { waitUntil: p => p };
const ask = (title, headers = {}, env = {}) => worker.fetch(new Request(`${SITE}/api/preview?title=${encodeURIComponent(title)}`, { headers: { "User-Agent": "Mozilla/5.0 (iPhone)", ...headers } }), env, ctx);

// Apple, played by a function from the name asked for to its answer. Returns the names asked for.
function apple(t, answer) {
  const asked = [], was = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    const u = new URL(url);
    assert.equal(u.origin + u.pathname, "https://itunes.apple.com/search");
    assert.doesNotMatch(init.headers["User-Agent"], /iPhone/);
    asked.push(u.searchParams.get("term"));
    const a = await answer(asked.at(-1));
    return a instanceof Response ? a : new Response(JSON.stringify({ results: a }));
  };
  t.after(() => { globalThis.fetch = was; });
  return asked;
}

// Titles from the live calendar (December 2026), and who should be looked up
test("who's playing, from real titles", () => {
  const cases = {
    "LCD Soundsystem": ["LCD Soundsystem"],
    "FREE TUESDAY: Yaya Bey": ["Yaya Bey"],
    "Peace, Love & Lights": ["Peace, Love & Lights"],
    "Earth, Wind & Fire": ["Earth, Wind & Fire"],
    "Panic! at the Disco": ["Panic! at the Disco"],
    "Free Nationals": ["Free Nationals"],
    "They Might Be Giants, Jonathan Coulton": ["They Might Be Giants, Jonathan Coulton", "They Might Be Giants", "Jonathan Coulton"],
    "FREE RANGE, JODI & AL MENNE, H. PRUZ, & More!": ["FREE RANGE", "AL MENNE", "H. PRUZ"],
    "Portugal. The Man": ["Portugal. The Man"],
    "Robert Hurst Quartet with Gary Bartz, Orrin Evans and Jeff \"Tain\" Watts": ["Robert Hurst Quartet", "Robert Hurst", "Gary Bartz"],
    "In the Cafe with Steve Nelson": ["Steve Nelson"],
    "LIVE MUSIC: Zan Harrold | No cover charge": ["Zan Harrold"],
    "Smalls Jazz: Mike Troy Quartet": ["Smalls Jazz", "Mike Troy Quartet"],
    "Mojo & The Mayhem": ["Mojo & The Mayhem"],
    "Song Dongye (18 and Over)": ["Song Dongye"],
    "National Sawdust Presents: Silkroad Up-Close": ["Silkroad Up-Close"],
  };
  for (const [title, names] of Object.entries(cases)) assert.deepEqual(actsIn(title), names, title);
});

test("tributes, themed nights, classes and plain words get nobody", () => {
  for (const title of ["Photoshop Essentials, in-person", "FREE Live Jazz Jam  - Every Sunday!  - Jazz by Jorei  Weekly Series", "The Music of Amy Winehouse", "Almost Queen: A Tribute to QUEEN with Jon Smith's Voyages",
    "Laurel Canyon Unplugged: The Music of Joni Mitchell, Neil Young, and More", "The Machine performs Pink Floyd", "Just Like a Woman (Singing Bob Dylan)", "Piano Karaoke with Wendy Ip",
    "Motion Graphics with After Effects, BPL", "ChamberFest 2027 Master Class With Emanuel Ax", "Sunday Sessions: Live Jazz & Blues", "New Year's Eve 2026", "Trio", "Free Jazz", "", "???"])
    assert.deepEqual(actsIn(title), [], title);
  assert.deepEqual(actsIn(null), []);
});

test("only the very same name counts", () => {
  for (const [a, b] of [["The Rapture", "Rapture"], ["Nick Cave & the Bad Seeds", "Nick Cave and The Bad Seeds"], ["Mūlghī", "Mulghi"], ["Guns N' Roses", "GUNS N’ ROSES"]]) assert.ok(sameAct(a, b), a);
  for (const [a, b] of [["Live Jazz Jam", "LIVE"], ["Photoshop Essentials", "Photoshop"], ["Peace, Love & Lights", "Peace"], ["", ""], ["!!!", "???"]]) assert.ok(!sameAct(a, b), a);
  assert.equal(norm("  Beyoncé+JAY-Z "), "beyonce and jay z");
  assert.equal(pick([song("Yaya Bey Tribute"), song("Yaya Bey", { previewUrl: undefined }), song("Yaya Bey", { trackName: "Right" })], "yaya bey").track, "Right");
  assert.equal(pick([song("Yaya Bey", { previewUrl: "https://evil.example/a.m4a" })], "Yaya Bey"), null);
  assert.equal(pick([song("Yaya Bey", { trackViewUrl: "javascript:alert(1)" })], "Yaya Bey"), null);
});

test("an iPhone gets the song, and the next name is tried when the first has none", async t => {
  const asked = apple(t, name => name === "Robert Hurst" ? [song("Someone Else"), song("Robert Hurst")] : []);
  const r = await ask("Robert Hurst Quartet");
  assert.equal(r.status, 200);
  assert.deepEqual(await r.json(), { song: { artist: "Robert Hurst", track: "A Song", audio: "https://audio-ssl.itunes.apple.com/a.m4a", art: "https://is1-ssl.mzstatic.com/a.jpg", link: "https://music.apple.com/us/album/1" } });
  assert.deepEqual(asked, ["Robert Hurst Quartet", "Robert Hurst"]);
  assert.match(r.headers.get("Cache-Control"), /max-age=3600/);
});

test("Apple is asked once per name, and a failure isn't remembered", async t => {
  const kept = new Map();
  globalThis.caches = { default: { match: async k => kept.get(k.url)?.clone(), put: async (k, v) => { kept.set(k.url, v); } } };
  t.after(() => { delete globalThis.caches; });
  let down = true;
  const asked = apple(t, name => down ? new Response("", { status: 500 }) : [song(name)]);
  const r = await ask("Vivian Green");
  assert.deepEqual([r.status, r.headers.get("Cache-Control"), kept.size], [503, "no-store", 0]);
  down = false;
  for (const title of ["Vivian Green", "Vivian Green Tickets", "VIVIAN GREEN"]) assert.equal((await (await ask(title)).json()).song.artist, "Vivian Green");
  assert.equal(asked.length, 2);
});

test("other sites, bots, floods and other addresses are turned away without asking Apple", async t => {
  const asked = apple(t, name => [song(name)]);
  assert.equal((await ask("Yaya Bey", { Origin: "https://evil.example" })).status, 403);
  assert.equal((await ask("Yaya Bey", { "Sec-Fetch-Site": "cross-site" })).status, 403);
  assert.equal((await ask("Yaya Bey", { "User-Agent": "Googlebot/2.1" })).status, 403);
  assert.equal((await ask("Yaya Bey", {}, { RATE: { limit: async () => ({ success: false }) } })).status, 429);
  assert.equal((await worker.fetch(new Request(`${SITE}/api/previews`), {}, ctx)).status, 404);
  assert.deepEqual(asked, []);
  const r = await ask("Yaya Bey", { Origin: STAGING, "Sec-Fetch-Site": "cross-site" });
  assert.deepEqual([r.status, r.headers.get("Access-Control-Allow-Origin")], [200, STAGING]);
});

test("when Apple says it's too many, it's left alone for a while", async t => {
  const asked = apple(t, () => new Response("", { status: 403 }));
  assert.equal((await ask("Mollie Elizabeth")).status, 503);
  assert.equal((await ask("Roger Sanchez")).status, 503);
  assert.deepEqual(asked, ["Mollie Elizabeth"]);
});
