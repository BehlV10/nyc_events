// A stand-in for Cloudflare's storage, in memory: for the tests and the demo page.
import { PollBook } from "./poll.js";

export function memoryStorage() {
  const data = new Map();
  const copy = v => (v === undefined ? v : structuredClone(v));
  return { data, alarm: null, kv: {
    get: k => copy(data.get(k)), put: (k, v) => void data.set(k, copy(v)), delete: k => data.delete(k),
    list: ({ prefix = "" } = {}) => [...data].filter(([k]) => k.startsWith(prefix)).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => [k, copy(v)]),
  },
    async setAlarm(at) { this.alarm = at; }, async deleteAlarm() { this.alarm = null; }, async deleteAll() { data.clear(); } };
}

export function fakeEnv(origin) {
  const polls = new Map();
  return { polls, ALLOWED_ORIGINS: origin, POLLS: { getByName(id) {
    if (!polls.has(id)) polls.set(id, new PollBook(memoryStorage()));
    return polls.get(id);
  } } };
}
