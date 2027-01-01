// PROTOTYPE. The sign-up choices: the best-of email as today, or only the places and kinds someone picks, with a
// live count from the week's listings so nobody signs up for an email that will never come.
import { BOROUGHS, KINDS, HOODS, ENOUGH, matching, ranked, closest, describe } from "./match.js";

export const SIGNUP_CSS = `
.te { background:var(--card); color:var(--fg); border:1px solid var(--border); border-radius:20px; padding:22px 20px; text-align:left; font-size:16px; line-height:1.45; }
.te * { box-sizing:border-box; }
.te fieldset { border:0; margin:0 0 20px; padding:0; min-width:0; }
.te legend { font-weight:700; padding:0; margin:0 0 9px; }
.te legend span { font-weight:400; color:var(--muted); }
.te .chips { display:flex; flex-wrap:wrap; gap:8px; }
.te .chip { position:relative; }
.te .chip input { position:absolute; inset:0; opacity:0; width:100%; height:100%; margin:0; cursor:pointer; }
.te .chip span { display:flex; align-items:center; min-height:44px; padding:0 15px; border:1px solid var(--border); border-radius:999px; font-size:15px; }
.te .chip input:hover + span { border-color:var(--accent); }
.te .chip input:checked + span { background:var(--accent); border-color:var(--accent); color:var(--on-accent,#0c0e14); font-weight:700; }
.te .chip input:focus-visible + span, .te button:focus-visible, .te select:focus-visible, .te .mail:focus-visible { outline:3px solid var(--gold); outline-offset:2px; }
.te .mode { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr)); gap:10px; }
.te .mode .chip span { display:block; border-radius:14px; padding:12px 15px; height:100%; }
.te .mode b { display:block; }
.te .mode small { font-size:14px; font-weight:400; }
.te select, .te .mail { font:inherit; color:var(--fg); background:var(--bg); border:1px solid var(--border); border-radius:12px; min-height:44px; padding:0 12px; width:100%; }
.te select { margin-top:10px; max-width:340px; }
.te .count { color:var(--fg); font-size:16px; border-radius:14px; border:1px solid var(--border); background:var(--bg); padding:14px 16px; margin:0 0 18px; }
.te .count p { margin:0; } .te .count p + p, .te .count p + .chips { margin-top:8px; }
.te .count b { font-size:20px; }
.te .count .soft { color:var(--muted); font-size:15px; }
.te .count button { font:inherit; font-size:15px; min-height:44px; padding:6px 14px; text-align:left; border-radius:12px; border:1px solid var(--accent); background:transparent; color:var(--accent); cursor:pointer; }
.te form { margin:0; } .te .send { display:flex; flex-wrap:wrap; gap:10px; }
.te .send .mail { flex:1 1 210px; width:auto; }
.te .go { flex:0 1 auto; font:inherit; font-weight:700; min-height:44px; padding:0 20px; border:0; border-radius:12px; background:var(--accent); color:var(--on-accent,#0c0e14); cursor:pointer; }
.te .fine { color:var(--muted); font-size:14px; margin:10px 0 0; }
.te [hidden] { display:none !important; }`;

const chip = (type, name, value, label, on) => `<label class="chip"><input type="${type}" id="te-${name}-${value.replace(/\W/g, "-")}" name="te-${name}" value="${value}"${on ? " checked" : ""}><span>${label}</span></label>`;
const amp = (s) => s.replace(/&/g, "&amp;");

/** Draws the choices into `el` and calls onChange({ mode, choice }) at every change. Returns { set(choice) }. */
export function mountSignup(el, events, { from, to, choice, onChange, onSubmit }) {
  let mode = "mine", now = { places: [], kinds: [], free: false, ...choice };
  const boroughOptions = Object.entries(BOROUGHS).map(([b, name]) => `<optgroup label="${name}">` + Object.entries(HOODS).filter(([, h]) => h[1] === b)
    .map(([id, h]) => `<option value="n:${id}">${amp(h[0])}</option>`).join("") + "</optgroup>").join("");
  el.innerHTML = `<div class="te"><form novalidate>
    <fieldset><legend>Which email?</legend><div class="mode">
      ${chip("radio", "mode", "best", "<b>The best of NYC</b><small>Our picks, weekday or weekend</small>")}
      ${chip("radio", "mode", "mine", "<b>Only what I choose</b><small>Your places, your kind of thing</small>", true)}</div></fieldset>
    <div class="mine">
      <fieldset><legend>Where? <span>Leave empty for anywhere</span></legend><div class="chips places"></div>
        <select id="te-hood" aria-label="Add a neighborhood"><option value="">Add a neighborhood</option>${boroughOptions}</select></fieldset>
      <fieldset><legend>What? <span>Leave empty for anything</span></legend><div class="chips kinds"></div></fieldset>
      <fieldset><legend>Price</legend><div class="chips">${chip("checkbox", "free", "free", "Free only")}</div></fieldset>
      <div class="count" role="status"></div>
    </div>
    <div class="send"><input class="mail" id="te-mail" type="email" autocomplete="email" placeholder="you@example.com" aria-label="Your email"><button class="go">Sign me up</button></div>
    <p class="fine"></p></form></div>`;
  const $ = (s) => el.querySelector(s);

  function draw() {
    const mine = mode === "mine";
    $(".mine").hidden = !mine;
    $(".places").innerHTML = Object.entries(BOROUGHS).map(([b, n]) => chip("checkbox", "place", b, n, now.places.includes(b))).join("")
      + now.places.filter((p) => p.startsWith("n:")).map((p) => chip("checkbox", "place", p, amp(HOODS[p.slice(2)][0]) + "&nbsp; ×", true)).join("");
    $(".kinds").innerHTML = Object.entries(KINDS).map(([k, [n]]) => chip("checkbox", "kind", k, amp(n), now.kinds.includes(k))).join("");
    $("#te-free-free").checked = now.free;
    $(".fine").textContent = mine ? "One email every Thursday. If nothing fits that week, you won't get one. Unsubscribe anytime." : "One or two emails a week. Unsubscribe anytime.";
    if (mine) count();
    onChange?.({ mode, choice: now });
  }
  function count() {
    const { total } = ranked(matching(events, now, from, to), 0), box = $(".count"), any = !now.places.length && !now.kinds.length && !now.free;
    const wider = total < ENOUGH ? closest(events, now, from, to) : [];
    box.innerHTML = `<p><b>${total ? total.toLocaleString("en-US") + (total === 1 ? " thing fits" : " things fit") : "Nothing fits"}</b> this coming week</p><p class="soft"></p><div class="chips"></div>`;
    box.querySelector(".soft").textContent = any ? "That's nearly everything we list. Pick a place or a kind of thing, or take the best of NYC instead."
      : total >= ENOUGH ? "You'd get " + (total > 10 ? "the best 10" : "all " + total) + ": " + describe(now) + "."
        : total ? "That's thin. We'd fill the email with what's closest. You could also add:" : "You wouldn't get an email in a week like this. To get more, add:";
    box.querySelector(".chips").innerHTML = wider.map((w, i) => `<button type="button" data-w="${i}">${amp(w.label.replace(/^In /, "").replace(/^Elsewhere in /, "All of ").replace(/^Other things to do in .*/, "Every kind of event"))} (${w.count} in all)</button>`).join("");
    box.querySelectorAll("button").forEach((b) => { b.onclick = () => { now = wider[b.dataset.w].choice; draw(); }; });
  }
  el.addEventListener("change", (ev) => {
    const t = ev.target, id = t.id;
    if (t.name === "te-mode") mode = t.value;
    else if (t.name === "te-place") now = { ...now, places: t.checked ? [...now.places, t.value] : now.places.filter((p) => p !== t.value) };
    else if (t.name === "te-kind") now = { ...now, kinds: t.checked ? [...now.kinds, t.value] : now.kinds.filter((k) => k !== t.value) };
    else if (t.name === "te-free") now = { ...now, free: t.checked };
    else if (id === "te-hood" && t.value) { now = { ...now, places: [...new Set([...now.places.filter((p) => p !== HOODS[t.value.slice(2)][1]), t.value])] }; t.value = ""; }
    else return;
    draw();
    if (id !== "te-hood") el.querySelector("#" + id)?.focus();
  });
  el.querySelector("form").addEventListener("submit", (ev) => { ev.preventDefault(); onSubmit?.({ mode, choice: now, note: $(".fine") }); });
  draw();
  return { set(c) { mode = "mine"; $("#te-mode-mine").checked = true; now = { places: [], kinds: [], free: false, ...c }; draw(); } };
}
