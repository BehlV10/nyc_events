"""AllEvents listings point at the seller's own page (Eventbrite etc.) when AllEvents says where they came from."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402

EB = "https://www.eventbrite.com/e/destin-conrad-bashment-tickets-2004496419751"


def _page(seller, origin="eventbrite", extra=""):
    wrapped = f"https://consumer.pxf.io/c/1/2/3?partnerpropertyid=9&u={quote(seller + '?aff=allevents&utm_source=x', safe='')}"
    return (f"<script>gtag('event','page_view',{{ 'event_origin': '{origin}', 'ticket_tagging': 'ticketed-external' }});</script>"
            f"<script>clevertap_obj['external_ticket_url'] = \"{wrapped.replace('/', chr(92) + '/')}\";</script>{extra}")


class TicketLinkTests(unittest.TestCase):
    def test_affiliate_wrapper_is_unwrapped_and_eventbrite_url_normalised(self):
        origin, url = scrapers._allevents_ticket_link(_page(EB + "/"))
        self.assertEqual((origin, url), ("eventbrite", EB))

    def test_other_sellers_keep_their_path_but_lose_tracking(self):
        _o, url = scrapers._allevents_ticket_link(_page("https://posh.vip/e/some-party", origin="46"))
        self.assertEqual(url, "https://posh.vip/e/some-party")

    def test_facebook_and_allevents_pages_do_not_count(self):
        for seller in ("https://www.facebook.com/events/123", "https://allevents.in/x/1"):
            self.assertEqual(scrapers._allevents_ticket_link(_page(seller))[1], None, seller)

    def test_resale_marketplaces_are_never_used(self):
        # Resale relists carry their own dates (John Scofield on the wrong night at TicketNetwork)
        _o, url = scrapers._allevents_ticket_link(_page("https://www.vividseats.com/charles-lloyd-quartet-tickets/production/1?utm_campaign=x", origin="46"))
        self.assertIsNone(url)
        _o, url = scrapers._allevents_ticket_link(_page("https://www.ticketnetwork.com/tickets/8188984", origin="46"))
        self.assertIsNone(url)

    def test_any_primary_seller_outranks_resale_and_eventbrite_outranks_both(self):
        resale = quote("https://www.vividseats.com/x-tickets/production/1", safe="")
        primary = quote("https://posh.vip/e/party", safe="")
        extra = f'<a href="https://x.pxf.io/c?u={resale}">r</a><a href="https://y.pxf.io/c?u={primary}">p</a>'
        self.assertEqual(scrapers._allevents_ticket_link(_page("https://www.stubhub.com/e/9", extra=extra))[1], "https://posh.vip/e/party")
        self.assertEqual(scrapers._allevents_ticket_link(_page(EB, extra=extra))[1], EB)

    def test_eventbrite_is_preferred_over_another_candidate(self):
        other = quote("https://posh.vip/e/other", safe="")
        extra = f'<a href="https://x.pxf.io/c?u={other}">t</a>'
        self.assertEqual(scrapers._allevents_ticket_link(_page(EB, extra=extra))[1], EB)

    def test_page_without_a_ticket_link(self):
        self.assertEqual(scrapers._allevents_ticket_link("<script>{ 'event_origin': 'eventbrite' }</script>"), ("eventbrite", None))


def _ev(url, days=2, price=None):
    when = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    return {"name": "Party", "date": when, "url": url, "venue": "Club", "price": price}


class ResolveTests(unittest.TestCase):
    def _run(self, results, pages, details=None, **kw):
        asked, checked = [], []

        def fetch(url):
            asked.append(url)
            return pages[url]

        def eb(event_id, ua):
            checked.append(event_id)
            return (details or {}).get(event_id, {"price": None, "sold_out": False, "status": "live"})
        with tempfile.TemporaryDirectory() as tmp:
            args = dict(links_path=os.path.join(tmp, "l.json"), details_path=os.path.join(tmp, "d.json"), fetch=fetch, details=eb)
            n = scrapers._resolve_allevents_links(results, **args, **kw)
            again = []
            scrapers._resolve_allevents_links(results, **{**args, "fetch": lambda u: again.append(u) or pages[u]}, **kw)
        return n, asked, checked, again

    def test_relinks_prices_and_flags_sold_out(self):
        a = _ev("https://allevents.in/brooklyn/party/1", price="$20")
        results = [{"venue": "AllEvents: Brooklyn (all)", "events": [a]}]
        details = {"2004496419751": {"price": "$28.52 - $71.21", "sold_out": True, "status": "live"}}
        n, asked, checked, again = self._run(results, {a["url"]: _page(EB)}, details)
        self.assertEqual(n, 1)
        self.assertEqual(a["url"], EB)
        self.assertEqual(a["_allevents_url"], "https://allevents.in/brooklyn/party/1")
        self.assertEqual((a["price"], a["sold_out"]), ("$28.52 - $71.21", True))
        self.assertEqual(checked, ["2004496419751"])
        self.assertEqual(again, [])  # the AllEvents page was cached, not read twice

    def test_unresolved_pages_and_other_sources_are_untouched(self):
        a = _ev("https://allevents.in/queens/x/2")
        b = _ev("https://allevents.in/queens/y/3")
        results = [{"venue": "AllEvents: Queens (all)", "events": [a]}, {"venue": "Elsewhere", "events": [b]}]
        n, asked, _checked, _again = self._run(results, {a["url"]: "<script>{ 'event_origin': 'eventbrite' }</script>"})
        self.assertEqual(n, 0)
        self.assertEqual(a["url"], "https://allevents.in/queens/x/2")
        self.assertEqual(asked, [a["url"]])  # the other source's listing was never fetched

    def test_non_eventbrite_sellers_relink_without_eventbrite_calls(self):
        a = _ev("https://allevents.in/new-york/p/4")
        n, _asked, checked, _again = self._run([{"venue": "AllEvents: New York (all)", "events": [a]}],
                                               {a["url"]: _page("https://posh.vip/e/party", origin="46")})
        self.assertEqual((n, a["url"], checked), (1, "https://posh.vip/e/party", []))

    def test_budgets_and_cancelled_events(self):
        events = [_ev(f"https://allevents.in/b/{i}", days=2 + i) for i in range(4)]
        pages = {e["url"]: _page(f"https://www.eventbrite.com/e/p-tickets-{2004496419751 + i}") for i, e in enumerate(events)}
        details = {str(2004496419751): {"price": "$5", "sold_out": False, "status": "canceled"}}
        originals = [e["url"] for e in events]  # relinking rewrites the listings in place
        n, asked, checked, again = self._run([{"venue": "AllEvents: Brooklyn (all)", "events": events}], pages, details, page_limit=3, detail_limit=2)
        self.assertEqual(asked, originals[:3])  # soonest first, 3 pages
        self.assertEqual(again, originals[3:])  # the rest next run
        self.assertEqual(len(checked), 3)  # two on the first run (budget), the third on the next
        self.assertIsNone(events[0].get("price"))  # cancelled: relinked, but its details aren't applied


if __name__ == "__main__":
    unittest.main()


class DiscoverOrganizersTests(unittest.TestCase):
    def _run(self, eb, scrape, **kw):
        results = [{"venue": "AllEvents: Brooklyn (all)", "events": []}]
        with tempfile.TemporaryDirectory() as t:
            dp, op = os.path.join(t, "d.json"), os.path.join(t, "o.json")
            json.dump(eb, open(dp, "w"))
            n = scrapers._discover_eventbrite_organizers(results, details_path=dp, path=op, scrape=scrape, tracked={"111"},
                                                         sleep=lambda s: None, **kw)
            n2 = scrapers._discover_eventbrite_organizers(results, details_path=dp, path=op, scrape=scrape, tracked={"111"},
                                                          sleep=lambda s: None, **kw)
            state = json.load(open(op))
        return n, n2, results, state

    def test_follows_new_organizers_with_two_events_and_rejects_the_rest(self):
        eb = {"1": {"organizer_id": "111", "organizer_name": "Tracked"},
              "2": {"organizer_id": "222", "organizer_name": "Good Org"},
              "3": {"organizer_id": "333", "organizer_name": "Thin Org"}}
        calls = []

        def scrape(v):
            calls.append(v["name"])
            n = 3 if "Good" in v["name"] else 1
            return {"venue": v["name"], "events": [{"name": f"e{i}"} for i in range(n)], "error": None}
        n, n2, results, state = self._run(eb, scrape)
        self.assertEqual((n, n2), (1, 0))
        self.assertEqual(state["222"]["status"], "ok")
        self.assertEqual(state["333"]["status"], "rejected")
        self.assertNotIn("Tracked", calls)
        self.assertEqual(calls.count("Thin Org"), 1)  # not retried on the second run
        self.assertEqual([r["venue"] for r in results if r["venue"] == "Good Org"], ["Good Org", "Good Org"])

    def test_transient_errors_are_retried_and_new_per_run_is_capped(self):
        eb = {str(i): {"organizer_id": str(200 + i)} for i in range(5)}
        n, _n2, _r, state = self._run(eb, lambda v: {"venue": v["name"], "events": [], "error": "boom"}, max_new=2)
        self.assertEqual((n, state), (0, {}))
        seen = []
        self._run(eb, lambda v: seen.append(v["name"]) or {"venue": v["name"], "events": [{}, {}], "error": None}, max_new=2)
        self.assertTrue(len(set(seen)) <= 5)


class RefusalsAndResale(unittest.TestCase):
    def test_backs_off_after_a_refusal_and_keeps_going(self):
        evs = [_ev(f"https://allevents.in/brooklyn/p/{i}", days=i + 1) for i in range(3)]
        results = [{"venue": "AllEvents: Brooklyn (all)", "events": evs}]
        calls = []

        def fetch(url):
            calls.append(url)
            if len(calls) == 2:
                raise scrapers.SiteRefused("429")
            return _page(EB)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(scrapers.time, "sleep"):
            scrapers._resolve_allevents_links(results, links_path=os.path.join(tmp, "l.json"), details_path=os.path.join(tmp, "d.json"),
                                              fetch=fetch, details=lambda i, ua: {"status": "live"})
        self.assertEqual(len(calls), 3)  # the refused page is skipped, the rest still resolve
        self.assertEqual(sum(e["url"] == EB for e in evs), 2)

    def test_listings_imported_from_resale_sites_are_dropped(self):
        resale, ok = _ev("https://allevents.in/new-york/john-scofield/1"), _ev("https://allevents.in/new-york/party/2")
        results = [{"venue": "AllEvents: Art", "events": [resale, ok]}]
        pages = {resale["url"]: _page("https://www.ticketnetwork.com/tickets/7881594", origin="ticket-network"), ok["url"]: _page(EB)}
        with tempfile.TemporaryDirectory() as tmp:
            scrapers._resolve_allevents_links(results, links_path=os.path.join(tmp, "l.json"), details_path=os.path.join(tmp, "d.json"),
                                              fetch=lambda u: pages[u], details=lambda i, ua: {"status": "live"})
        self.assertEqual([e["url"] for e in results[0]["events"]], [EB])

    def _follow(self, runs, **kw):
        """Six followed organizers over several runs: (names read, names served from their saved copy) per run."""
        out = []
        with tempfile.TemporaryDirectory() as t:
            dp, op = os.path.join(t, "d.json"), os.path.join(t, "o.json")
            json.dump({}, open(dp, "w"))
            json.dump({str(i): {"status": "ok", "name": f"Org {i}", "category": "community", "ts": 0} for i in range(200, 206)}, open(op, "w"))

            def result(v, cached, seen):
                seen.append(v["name"])
                return {"venue": v["name"], "events": [{"name": "a"}, {"name": "b"}], "error": None, "cached": cached}

            for run in range(runs):
                read, kept, results = [], [], []
                with mock.patch.object(scrapers.time, "time", return_value=1_800_000_000 + run * 43200), \
                        mock.patch.object(scrapers, "_load_venue_cache", return_value=None):
                    scrapers._discover_eventbrite_organizers(results, details_path=dp, path=op, tracked=set(), sleep=lambda s: None,
                                                             scrape=lambda v: result(v, False, read), saved=lambda v: result(v, True, kept), **kw)
                self.assertEqual(len(results), 6)  # every followed organizer is listed, read again or not
                out.append((sorted(read), sorted(kept)))
        return out

    def test_followed_organizers_take_turns_being_read_again(self):
        """Reading all 225 of them every run is what pushed both scrapes of Dec 27, 2026 past the job's time limit."""
        first, second, third, fourth = self._follow(4, max_reads=2)
        self.assertEqual(len(first[0]), 2)
        self.assertEqual(len(first[1]), 4)
        self.assertEqual(sorted(first[0] + second[0] + third[0]), [f"Org {i}" for i in range(200, 206)])
        self.assertEqual(fourth[0], first[0])  # back to the longest unread

    def test_no_followed_organizer_is_read_past_the_deadline(self):
        with mock.patch.object(scrapers, "_past_run_deadline", return_value=True):
            [(read, kept)] = self._follow(1)
        self.assertEqual((read, len(kept)), ([], 6))
