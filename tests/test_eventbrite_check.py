import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import event_prices as p  # noqa: E402
import eventbrite_check as c  # noqa: E402
import scrapers as S  # noqa: E402

DAY = datetime.now(S.EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=3)


def eb(i, start=DAY, lo=None, hi=None, code=None, sale="on_sale", left=True, out=False, series=None):
    money = lambda x: {"major_value": f"{x:.2f}"}  # noqa: E731
    ta = {"has_available_tickets": left, "is_sold_out": out, "is_free": lo == 0 and not hi}
    if lo is not None:
        ta.update(minimum_ticket_price=money(lo), maximum_ticket_price=money(hi if hi is not None else lo))
    return {"id": i, "start_date": f"{start:%Y-%m-%d}", "start_time": f"{start:%H:%M}", "series_id": series,
            "event_sales_status": {"sales_status": sale, "message_code": code}, "ticket_availability": ta}


def ours(i, when=DAY, **kw):
    return {"name": "Show", "url": f"https://www.eventbrite.com/e/show-tickets-{i}?aff=x", "date": when.isoformat(), **kw}


def run(events, answers, source="DoNYC Citywide", editions=None):
    r = [{"venue": source, "events": events}]
    if editions is None:   # looked up: the organizer has nothing that day
        editions = {f"{a['id']}|{S._parse_iso(e['date']).astimezone(S.EASTERN).date()}": "" for a in answers for e in events}
    n = c.apply(r, {a["id"]: c.facts(a) for a in answers}, editions)
    return r[0]["events"], n


class Apply(unittest.TestCase):
    def test_cancelled_and_postponed_go(self):
        kept, n = run([ours("100000001"), ours("100000002", sold_out=True), ours("100000003")],
                      [eb("100000001", code="event_cancelled", sale="sales_ended"), eb("100000002", code="event_postponed", sale="sales_ended"),
                       eb("100000003", lo=10)])
        self.assertEqual(([e["url"][-15:-6] for e in kept], n["off"]), (["100000003"], 2))

    def test_time_and_price_are_eventbrites(self):
        (e,), _ = run([ours("100000001", DAY - timedelta(hours=11), price="$10", end="x")], [eb("100000001", lo=12.51, hi=20)])
        self.assertEqual((S._parse_iso(e["date"]), e["price"], "end" in e), (DAY, "$12.51 - $20", False))

    def test_a_named_door_charge_beats_a_free_reservation(self):
        (a, b), _ = run([ours("100000001", price="$15"), ours("100000002")], [eb("100000001", lo=0, hi=251.81), eb("100000002", lo=0, hi=251.81)])
        self.assertEqual((a["price"], b["price"]), ("$15", "Free - $251.81"))

    def test_other_day(self):
        later, past = DAY + timedelta(days=7), DAY - timedelta(days=40)
        kept, n = run([ours("100000001"), ours("100000002")], [eb("100000001", later), eb("100000002", past)], "AllEvents NYC")
        self.assertEqual(([S._parse_iso(e["date"]) for e in kept], n["moved"], n["over"]), ([later], 1, 1))
        kept, _ = run([ours("100000001"), ours("100000001", later)], [eb("100000001", later)])
        self.assertEqual(len(kept), 1)   # its real day is listed already

    def test_the_right_edition_of_a_weekly_night(self):
        old, new, key = eb("100000001", DAY - timedelta(days=28)), eb("100000009", DAY + timedelta(hours=1), lo=10), f"100000001|{DAY.date()}"
        (e,), n = run([ours("100000001")], [old, new], "AllEvents NYC", {key: "100000009"})
        self.assertEqual((e["url"], e["price"], S._parse_iso(e["date"]), n["relinked"]), ("https://www.eventbrite.com/e/100000009", "$10", DAY + timedelta(hours=1), 1))
        off = eb("100000009", DAY, code="event_cancelled", sale="sales_ended")
        self.assertEqual(run([ours("100000001")], [old, off], "AllEvents NYC", {key: "100000009"})[0], [])
        (e,), _ = run([ours("100000001")], [old], "AllEvents NYC", {})   # not looked up: untouched
        self.assertEqual((S._parse_iso(e["date"]), "100000001" in e["url"]), (DAY, True))

    def test_pick_edition(self):
        def ev(i, text, day):
            return {"id": i, "name": {"text": text}, "start": {"local": f"{day:%Y-%m-%d}T20:00:00"}}
        evs = [ev("1", "Trivia Night", DAY), ev("2", "Karaoke Tremendous", DAY + timedelta(days=7)), ev("3", "KARAOKE TREMENDOUS", DAY)]
        self.assertEqual((c.pick_edition(evs, "Karaoke Tremendous", DAY.date()), c.pick_edition(evs[:2], "Karaoke Tremendous", DAY.date())), ("3", ""))

    def test_a_series_link_says_nothing_about_one_date(self):
        (e,), _ = run([ours("100000001", price="$5")], [eb("100000001", DAY - timedelta(days=200), lo=9, series="100000001")])
        self.assertEqual((e["price"], S._parse_iso(e["date"])), ("$5", DAY))

    def test_sold_out_follows_the_tickets_not_the_sales_status(self):
        evs = [ours("100000001"), ours("100000002", sold_out=True), ours("100000003", sold_out=True), ours("100000004")]
        kept, _ = run(evs, [eb("100000001", code="tickets_sold_out", sale="sold_out", left=False), eb("100000002", left=False, out=True),
                            eb("100000003"), eb("100000004", code="tickets_with_sales_ended", sale="sales_ended", left=False, out=True)])
        self.assertEqual([bool(e.get("sold_out")) for e in kept], [True, True, False, False])


class Check(unittest.TestCase):
    def test_asks_in_batches_once_and_survives_a_refusal(self):
        evs, asked = [ours(str(100000000 + i)) for i in range(60)], []

        def fetch(ids):
            asked.append(len(ids))
            return [eb(i, lo=10) for i in ids]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, "_past_run_deadline", return_value=False):
            path = os.path.join(d, "c.json")
            for _ in range(2):
                c.check([{"venue": "x", "events": evs}], path=path, fetch=fetch, sleep=lambda s: None)
            self.assertEqual((asked, {e["price"] for e in evs}), ([50, 10], {"$10"}))
            c.check([{"venue": "x", "events": [ours("200000000", price="$1")]}], path=path, sleep=lambda s: None,
                    fetch=mock.Mock(side_effect=S.SiteRefused("no")))


class OtherPages(unittest.TestCase):
    def page(self, extra, offers='[{"@type":"Offer","price":"42","priceCurrency":"USD"}]'):
        return (f'<script type="application/ld+json">{{"@context":"https://schema.org","@type":"Event","name":"Show","startDate":"{DAY.isoformat()}",'
                f'"location":{{"@type":"Place","name":"X"}},"offers":{offers}{extra}}}</script>')

    def test_page_facts(self):
        self.assertEqual(p.facts_from_page(self.page(""), "https://x.com/e", DAY.date()),
                         {"price": "$42", "off": False, "sold_out": False, "start": DAY.isoformat(), "name": "Show"})
        self.assertTrue(p.facts_from_page(self.page(',"eventStatus":"https://schema.org/EventCancelled"'), "https://x.com/e", DAY.date())["off"])
        gone = '[{"@type":"Offer","price":"42","availability":"https://schema.org/SoldOut"}]'
        self.assertTrue(p.facts_from_page(self.page("", gone), "https://x.com/e", DAY.date())["sold_out"])
        stream = '[{"@type":"Offer","price":"20"},{"@type":"Offer","price":"12.19","url":"https://caveatnyc.vhx.tv/products/x"}]'
        self.assertEqual(p.facts_from_page(self.page("", stream), "https://x.com/e", DAY.date())["price"], "$20")
        cents = '[{"@type":"Offer","price":"0.50"}]'   # JamBase's stand-in for a price it doesn't have
        self.assertIsNone(p.facts_from_page(self.page("", cents), "https://x.com/e", DAY.date())["price"])
        self.assertFalse(p.facts_from_page("<p>hi</p>", "https://x.com/e", DAY.date())["off"])

    def test_copied_prices_are_replaced_and_a_venues_own_kept(self):
        guide, own, party = ({"name": "Show", "date": DAY.isoformat(), "url": u, "price": q, "category": "party"}
                             for u, q in (("https://a.com/1", "$99"), ("https://b.com/1", "$40"), ("https://partiful.com/e/1", "Free")))
        res = [{"venue": "DoNYC Citywide", "events": [guide]}, {"venue": "B", "events": [own]}, {"venue": "Partiful NYC", "events": [party]}]
        with tempfile.TemporaryDirectory() as d:
            p.fill_missing_prices(res, path=os.path.join(d, "c.json"), fetch=lambda u: self.page(""))
        self.assertEqual([e["price"] for e in (guide, own, party)], ["$42", "$40", "$42"])

    def test_a_guides_start_time_gives_way_to_the_events_page(self):
        early = (DAY - timedelta(hours=1)).isoformat()
        for source, name, want in (("DoNYC Citywide", "The Show", DAY), ("St. Marks", "The Show", None), ("DoNYC Citywide", "Another Party", None)):
            e = {"name": name, "date": early, "url": "https://a.com/1", "category": "comedy"}
            with tempfile.TemporaryDirectory() as d:
                p.fill_missing_prices([{"venue": source, "events": [e]}], path=os.path.join(d, "c.json"), fetch=lambda u: self.page(""))
            self.assertEqual(S._parse_iso(e["date"]), want or S._parse_iso(early), (source, name))

    def test_oddly_typed_prices(self):
        for raw, want in (("usd 15", "$15"), ("9-12", "$9–12"), ("$36.22 - $36", "$36 - $36.22"), ("$", None), ("$27¢", None),
                          ("$10 - $20", "$10 - $20"), ("$10/$15", "$10/$15")):
            e = {"price": raw}
            p.drop_non_prices([{"events": [e]}])
            self.assertEqual(e["price"], want, raw)


class Sources(unittest.TestCase):
    def reply(self, data):
        return mock.Mock(ok=True, json=lambda: data, raise_for_status=lambda: None)

    def test_caveat_prices_are_for_a_seat_with_fees(self):
        base = {"Event": "Tom D", "Event start date and time": DAY.isoformat()}
        rows = [{**base, "Tickets Livestream": 10.0, "Tickets Livestream with fees": 12.19, "Tickets advance": 15.0, "Tickets advance with fees": 18.76,
                 "Tickets door": 25.0, "Tickets door with fees": None}, {**base, "Tickets Livestream": 10.0}, {**base, "Tickets advance": 0},
                {**base, "Tickets advance": 0, "Tickets door": 5}, base]
        with mock.patch.object(S._SESSION, "get", return_value=self.reply({"records": [{"fields": f} for f in rows]})):
            got = [e["price"] for e in S.scrape_caveat("https://caveat.nyc/api", "ua")]
        self.assertEqual(got, ["$18.76–25", "$10", "Free", "Free - $5", None])

    def test_viewcy_skips_instrument_rental(self):
        course = {"name": "Banjo", "url": "https://v.com/1", "events": [{"starts_at": DAY.isoformat()}],
                  "tickets": [{"name": "Registration - sliding scale 1", "price": "300.0"}, {"name": "Instrument Rental (Add-on)", "price": "50.0"},
                              {"name": "25% off sibling discount", "price": "225.0"}]}
        with mock.patch.object(S._SESSION, "get", return_value=self.reply({"data": [course]})):
            self.assertEqual(S.scrape_viewcy("https://v.com/api", "ua")[0]["price"], "$300.00")

    def test_luma_full_and_price_range(self):
        def entry(**info):
            return S._luma_entry_to_event({"event": {"name": "Reading Rave", "start_at": DAY.isoformat(), "url": "x"}, "ticket_info": info},
                                          datetime.now(S.EASTERN))
        a = entry(price={"cents": 2000}, max_price={"cents": 2500}, spots_remaining=0)
        b = entry(is_free=True, spots_remaining=None)
        self.assertEqual((a["price"], a.get("sold_out"), b["price"], b.get("sold_out")), ("$20–25", True, "Free", None))


if __name__ == "__main__":
    unittest.main()
