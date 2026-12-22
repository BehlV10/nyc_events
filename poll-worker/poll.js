// One friend poll: the list someone shared, and who gave a thumbs up to what.
// It only needs a synchronous key-value store and an alarm, so the same code runs inside the Durable Object
// (worker.js), in the tests and in the demo page.

export const DAY = 86400;
export const MAX_EVENTS = 25;
export const MAX_VOTERS = 30;
export const NAME_LENGTH = 24;

const text = (value, max) => String(value ?? "").replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2060-\u2069]/g, " ")
  .replace(/\s+/g, " ").trim().slice(0, max);

function webLink(value) {
  try {
    const url = new URL(String(value));
    return url.protocol === "https:" || url.protocol === "http:" ? url.href.slice(0, 600) : "";
  } catch {
    return "";
  }
}

// Whoever calls the service writes this, so only the expected fields survive: [title, start, venue, link, no time?],
// the same rows the My Schedule share link carries.
export function cleanList(body, now) {
  const events = [];
  for (const row of body && Array.isArray(body.e) ? body.e : []) {
    if (!Array.isArray(row)) continue;
    const title = text(row[0], 200), start = Math.floor(Number(row[1]));
    if (!title || !Number.isFinite(start) || start < now - DAY || start > now + 366 * DAY) continue;
    events.push([title, start, text(row[2], 120), webLink(row[3]), row[4] ? 1 : 0]);
  }
  events.sort((a, b) => a[1] - b[1]);
  return { n: text(body && body.n, NAME_LENGTH), e: events.slice(0, MAX_EVENTS) };
}

const no = (status, error) => ({ status, body: { error } });

export class PollBook {
  constructor(storage) { this.storage = storage; this.kv = storage.kv; }

  get poll() { return this.kv.get("poll"); }
  voters() { return [...this.kv.list({ prefix: "v:" })].sort((a, b) => a[1].i - b[1].i); }

  // False when this id is already taken.
  async create(list, owner) {
    if (this.poll) return false;
    const ends = list.e[list.e.length - 1][1] + DAY;   // everything goes a day after the last event starts
    this.kv.put("poll", { ...list, owner, ends, closed: false, next: 1 });
    await this.storage.setAlarm(ends * 1000);
    return true;
  }

  view(me, owner) {
    const poll = this.poll;
    if (!poll) return no(404, "gone");
    const voters = this.voters();
    const mine = me && voters.find(([key]) => key === "v:" + me);
    return { status: 200, body: {
      n: poll.n, e: poll.e, ends: poll.ends, closed: poll.closed, owner: Boolean(owner) && owner === poll.owner,
      me: mine ? mine[1].i : 0, voters: voters.map(([, v]) => ({ i: v.i, name: v.name, picks: v.picks })),
    } };
  }

  // Replaces everything this browser has picked, so sending the same vote twice changes nothing.
  vote(me, body) {
    const poll = this.poll;
    if (!poll) return no(404, "gone");
    if (poll.closed) return no(409, "closed");
    if (this.kv.get("x:" + me)) return no(403, "removed");
    const voters = this.voters(), before = voters.find(([key]) => key === "v:" + me);
    const wanted = text(body && body.name, NAME_LENGTH);
    if (!before && !wanted) return no(400, "name");
    if (!before && voters.length >= MAX_VOTERS) return no(409, "full");
    const picks = [...new Set(Array.isArray(body && body.picks) ? body.picks : [])]
      .filter(p => Number.isInteger(p) && p >= 0 && p < poll.e.length).sort((a, b) => a - b);
    let name = before ? before[1].name : wanted;
    if (!before) {   // two Mias become Mia and Mia 2, so nobody can quietly pass for someone who already voted
      const taken = new Set(voters.map(([, v]) => v.name.toLowerCase()));
      for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${wanted.slice(0, NAME_LENGTH - 3)} ${n}`;
      this.kv.put("poll", { ...poll, next: poll.next + 1 });
    }
    this.kv.put("v:" + me, { i: before ? before[1].i : poll.next, name, picks });
    return this.view(me);
  }

  leave(me) {
    this.kv.delete("v:" + me);
    return this.view(me);
  }

  async manage(owner, action, value) {
    const poll = this.poll;
    if (!poll) return no(404, "gone");
    if (!owner || owner !== poll.owner) return no(403, "owner");
    if (action === "close") this.kv.put("poll", { ...poll, closed: Boolean(value) });
    if (action === "remove") {
      const found = this.voters().find(([, v]) => v.i === value);
      if (found) {
        this.kv.delete(found[0]);
        this.kv.put("x:" + found[0].slice(2), 1);   // that browser can still look, but not vote again
      }
    }
    if (action === "delete") {
      await this.end();
      return { status: 200, body: { deleted: true } };
    }
    return { status: 200, body: { ok: true } };
  }

  async end() {
    await this.storage.deleteAlarm();
    await this.storage.deleteAll();
  }
}
