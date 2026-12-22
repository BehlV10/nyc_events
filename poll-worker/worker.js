// Friend polls on a shared My Schedule. PROTOTYPE: not deployed, see README.md.
import { DurableObject } from "cloudflare:workers";
import { handleApi, isId, preview } from "./api.js";
import { PollBook } from "./poll.js";

// One object per poll. It handles one request at a time, so two friends voting in the same second both count.
export class Poll extends DurableObject {
  constructor(ctx, env) { super(ctx, env); this.book = new PollBook(ctx.storage); }
  create(list, owner) { return this.book.create(list, owner); }
  view(me, owner) { return this.book.view(me, owner); }
  vote(me, body) { return this.book.vote(me, body); }
  leave(me) { return this.book.leave(me); }
  manage(owner, action, value) { return this.book.manage(owner, action, value); }
  alarm() { return this.book.end(); }
}

// /p/<id> is the normal /schedule/ page with the poll's link preview; schedule/poll.js does the rest.
async function pollPage(request, env, id) {
  const page = await fetch(`${env.SITE}/schedule/`);
  if (!page.ok) return new Response("Please try again in a minute.", { status: 502 });
  const { status, body } = isId(id) ? await env.POLLS.getByName(id).view() : { status: 404 };
  const headers = new Headers({ "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex", "Referrer-Policy": "strict-origin" });   // ticket sites never see the poll's link
  const response = new Response(page.body, { status, headers });
  if (status !== 200) return response;
  const { title, description } = preview(body);
  const set = value => ({ element(el) { el.setAttribute("content", value); } });
  return new HTMLRewriter().on("title", { element(el) { el.setInnerContent(title); } })
    .on('meta[name="description"]', set(description)).on('meta[property="og:title"]', set(title))
    .on('meta[property="og:description"]', set(description)).transform(response);
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (/^\/api\/poll(\/|$)/.test(pathname)) return handleApi(request, env);
    const link = pathname.match(/^\/p\/([^/]*)\/?$/);
    if (link && (request.method === "GET" || request.method === "HEAD")) return pollPage(request, env, link[1]);
    return new Response("Not found", { status: 404 });
  },
};
