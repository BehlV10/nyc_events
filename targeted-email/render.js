// PROTOTYPE. One reader's weekly email as { subject, preview, html, text }, in the look of the current newsletter
// (scripts/reddit_to_email.py): inline styles only, one column, works with pictures off.
import { shortDate, timeLabel, venueName } from "../connector/reddit_post.js";
import { describe, placeText } from "./match.js";

const SITE = "https://nycfunevents.com/";
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const FULL_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const cap = (s) => s[0].toUpperCase() + s.slice(1);
const longDate = (iso) => { const d = new Date(iso + "T12:00:00Z"); return WEEKDAYS[d.getUTCDay()] + ", " + FULL_MONTHS[d.getUTCMonth()] + " " + d.getUTCDate(); };
const range = (a, b) => { const x = shortDate(a).slice(5), y = shortDate(b).slice(5); return x + " to " + (x.slice(0, 3) === y.slice(0, 3) ? y.slice(4) : y); };

const A = "color:#2563eb;text-decoration:none;font-weight:700;";
const P = "margin:0 0 14px;line-height:1.5;color:#1e293b;font-size:15px;";

/** "Free", "$22.66", or nothing. Sources write prices many ways; anything long is left to the event page. */
function priceText(e) { return e.free ? "Free" : /^\$[\d.,]+(?:\s*[–-]\s*\$?[\d.,]+)?$/.test(e.price) ? e.price : ""; }
const short = (t, max = 92) => t.length <= max + 3 ? t : t.slice(0, max).replace(/\s+\S*$/, "") + "…";
function facts(e) { return [e.times || timeLabel(e.time), priceText(e), e.place, e.also].filter(Boolean).join(" · "); }

function item(e, withDay) {
  const venue = venueName(e.venue);
  return `<tr><td style="padding:0 0 13px;line-height:1.45;font-size:15px;color:#1e293b;"><a href="${esc(e.url)}" style="${A}">${esc(short(e.title.replace(/\*\*/g, "").trim()))}</a><br>`
    + `<span style="color:#475569;font-size:14px;">${esc([withDay ? shortDate(e.date) : "", venue].filter(Boolean).join(" · "))}${venue ? "<br>" : " · "}${esc(facts(e))}</span></td></tr>`;
}
const table = (rows) => `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">${rows}</table>`;
const h2 = (t) => `<h2 style="font-size:16px;margin:20px 0 11px;padding:7px 11px;background:#f1f5f9;border-left:4px solid #2563eb;border-radius:4px;color:#0f172a;">${esc(t)}</h2>`;
const button = (href, t) => `<a href="${href}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;font-size:14px;font-weight:700;padding:11px 16px;border-radius:6px;">${esc(t)}</a>`;

function shell(kicker, title, body, choice) {
  // In a real send these two links carry a signed token for the reader; HubSpot or the sender fills in the address.
  return `<div style="background:#eaf0f6;padding:14px 8px;font-family:Arial,Helvetica,sans-serif;"><div style="max-width:600px;margin:0 auto;background:#ffffff;border-radius:10px;overflow:hidden;">`
    + `<div style="background:#0f172a;color:#ffffff;padding:20px;"><div style="font-size:13px;color:#93c5fd;font-weight:700;">${esc(kicker)}</div>`
    + `<div style="font-size:23px;font-weight:800;margin:5px 0 0;line-height:1.2;">${esc(title)}</div></div>`
    + `<div style="padding:18px 20px 6px;">${body}</div>`
    + `<div style="padding:14px 20px 20px;border-top:1px solid #e2e8f0;font-size:13px;line-height:1.5;color:#475569;">You asked for ${esc(describe(choice))}, once a week. `
    + `<a href="${SITE}newsletter/" style="color:#2563eb;">Change what you get</a> · <a href="${SITE}newsletter/" style="color:#2563eb;">Unsubscribe</a><br>NYC Fun Events · mailing address goes here</div></div></div>`;
}

/** `p` is match.js plan(). Returns null for a week that sends nothing. */
export function email(p, choice, from, to) {
  if (p.type === "skip") return null;
  const what = describe(choice), when = range(from, to);
  let subject, preview, title, body, lines;
  if (p.type === "note") {
    subject = "Nothing has matched lately. Want to widen it?";
    preview = "Three weeks without " + what + ". Here's what's close.";
    title = "Three quiet weeks";
    body = `<p style="${P}">We haven't sent you anything for three weeks because we found no ${esc(what)}. ${p.wider.length ? "One tap widens what you get:" : "You can change what you get:"}</p>`
      + p.wider.map((w) => `<p style="margin:0 0 12px;">${button(SITE + "newsletter/", cap(describe(w.choice)) + " (" + w.count + " this week)")}</p>`).join("")
      + `<p style="${P}">Or do nothing. We'll write again when something you asked for comes up.</p>`;
    lines = p.wider.map((w) => "- " + cap(describe(w.choice)) + " (" + w.count + " this week)");
  } else {
    const n = p.picks.length, first = p.picks[0];
    const topic = what.length > 45 ? "Your week in " + placeText(choice) : cap(what);   // phones cut a subject at about 40 to 60 characters
    subject = p.type === "full" ? topic + ": " + (p.total > n ? "the best " + n : n + " picks") + ", " + when : topic + ": " + p.total + (p.total === 1 ? " thing" : " things") + " this week";
    preview = p.picks.slice(0, 2).map((e) => short(e.title.replace(/\*+/g, "").replace(/\s+/g, " ").trim(), 50)).join(", ") + (n > 2 ? " and more" : "");
    title = cap(what);
    const days = [...new Set(p.picks.map((e) => e.date))].sort();
    body = `<p style="${P}">${esc(p.total > n ? "The best " + n + " of " + p.total + " this week, " + when + "." : p.total === 1 ? "One thing fits this week, " + when + "." : "All " + p.total + " that fit this week, " + when + ".")}</p>`;
    lines = [];
    for (const d of days) {
      const rows = p.picks.filter((e) => e.date === d).sort((a, b) => String(a.time).localeCompare(String(b.time)));
      body += h2(longDate(d)) + table(rows.map((e) => item(e)).join(""));
      lines.push("", longDate(d), ...rows.map((e) => "- " + e.title + " @ " + venueName(e.venue) + " · " + facts(e) + "\n  " + e.url));
    }
    if (p.extra) {
      const label = p.extra.label + (choice.free ? ", also free" : "");
      body += h2(label) + `<p style="${P}">It's a quiet week for what you asked for, so here's what comes closest.</p>` + table(p.extra.picks.map((e) => item(e, true)).join(""));
      lines.push("", label, ...p.extra.picks.map((e) => "- " + shortDate(e.date) + " · " + e.title + " @ " + venueName(e.venue) + " · " + facts(e) + "\n  " + e.url));
    }
    if (p.total > n) body += `<p style="margin:16px 0 14px;">${button(SITE, "See everything on the site")}</p>`;
  }
  const html = shell(p.type === "note" ? "NYC Fun Events" : "Your week from NYC Fun Events · " + when, title, body, choice);
  return { subject, preview, html, text: [title, "", ...lines, "", "You asked for " + what + ". Change or stop: " + SITE + "newsletter/"].join("\n") };
}
