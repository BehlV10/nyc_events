// node targeted-email/build_demo.mjs <folder of api/v1 days/*.json> <out.html> [notes.json: { lead, end } HTML kept out of git]
// One self-contained page: the four modules with import/export removed (as neighborhood_pages.py does with
// reddit_post.js), plus one week of listings.
import fs from "node:fs"; import path from "node:path"; import { fileURLToPath } from "node:url";
import { slim, matching, ranked, BOROUGHS, KINDS, HOODS } from "./match.js";
const here = path.dirname(fileURLToPath(import.meta.url)), [dir, out, notes] = process.argv.slice(2);
const FROM = "2026-12-25", TO = "2026-12-31";
const events = fs.readdirSync(dir).map((f) => f.slice(0, 10)).filter((d) => d >= FROM && d <= TO).sort()
  .flatMap((d) => JSON.parse(fs.readFileSync(path.join(dir, d + ".json"))).events.map(slim).filter(Boolean));
const rows = events.map((e) => [e.title, e.date, e.time, e.venue, e.area, e.hoods, e.place, e.kind, e.category, e.price, +e.free, e.rank,
  e.url.replace("https://nycfunevents.com/e/", "/"), +e.routine]);
const kinds = Object.keys(KINDS), hoods = Object.keys(HOODS).map((h) => "n:" + h);
const none = (places, ks, free) => places.flatMap((p) => ks.map((k) => ranked(matching(events, { places: [p], kinds: k, free }, FROM, TO), 0).total)).filter((n) => !n).length;
const one = kinds.map((k) => [k]), boroughs = Object.keys(BOROUGHS);
const empty = [["One borough, one kind", none(boroughs, one, false), 60], ["One borough, one kind, free only", none(boroughs, one, true), 60], ["One neighborhood, any kind", none(hoods, [[]], false), hoods.length],
  ["One neighborhood, one kind", none(hoods, one, false), hoods.length * 12], ["One neighborhood, one kind, free only", none(hoods, one, true), hoods.length * 12]];
console.log(empty);
const code = ["../connector/reddit_post.js", "match.js", "render.js", "signup.js"].map((f) => fs.readFileSync(path.join(here, f), "utf8")
  .replace(/^import .*$/gm, "").replace(/^export /gm, "")).join("\n");
const safe = (o) => JSON.stringify(o).replace(/</g, "\\u003c");
const own = notes ? JSON.parse(fs.readFileSync(notes, "utf8")) : { lead: "", end: "" };
const html = fs.readFileSync(path.join(here, "demo.html"), "utf8").replace("<!--LEAD-->", () => own.lead).replace("<!--END-->", () => own.end).replace("/*CODE*/", () => code).replace("/*DATA*/", () => safe({ rows, empty }));
fs.writeFileSync(out, html); console.log(out, rows.length, "listings", Math.round(html.length / 1024), "KB");
