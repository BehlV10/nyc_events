// node targeted-email/check.mjs <folder of api/v1 days/*.json> [first day of the week]
// How often each choice would have something to send, on real listings.
import fs from "node:fs"; import path from "node:path";
import { slim, plan, matching, ranked, BOROUGHS, KINDS, HOODS } from "./match.js";
const [dir, first] = process.argv.slice(2);
const events = fs.readdirSync(dir).sort().flatMap((f) => JSON.parse(fs.readFileSync(path.join(dir, f))).events.map(slim).filter(Boolean));
const add = (d, n) => new Date(Date.parse(d + "T12:00:00Z") + n * 864e5).toISOString().slice(0, 10);
const last = events[events.length - 1].date;
for (let from = first; add(from, 6) <= last; from = add(from, 7)) {
  const to = add(from, 6);
  console.log("\n" + from + " to " + to + ": " + events.filter((e) => e.date >= from && e.date <= to).length + " listings");
  for (const [name, places] of [["borough", Object.keys(BOROUGHS)], ["neighborhood", Object.keys(HOODS).map((h) => "n:" + h)]])
    for (const [w, kinds] of [["any kind", [[]]], ["one kind", Object.keys(KINDS).map((k) => [k])]])
      for (const free of [false, true]) {
        const got = places.flatMap((p) => kinds.map((k) => plan(events, { places: [p], kinds: k, free }, from, to).type));
        const c = (t) => got.filter((x) => x === t).length;
        console.log(`  ${name} + ${w}${free ? " + free" : ""}: ${got.length} choices, full ${c("full")}, short ${c("short")}, nothing ${c("skip")}`);
      }
}
if (process.argv[4]) for (const c of JSON.parse(process.argv[4])) { const to = add(first, 6); const l = ranked(matching(events, c, first, to), 12); console.log(JSON.stringify(c), l.total); l.picks.forEach((e) => console.log("   ", e.date, e.time, e.rank, e.title.slice(0, 70), "|", e.venue.slice(0, 40), "|", e.place, "|", e.price, e.also || "", e.routine ? "R" : "")); }
