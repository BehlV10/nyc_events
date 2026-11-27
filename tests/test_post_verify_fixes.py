"""Data bugs found verifying the Nov 23-27 Reddit post: guide prices beating ticket prices,
NYC Parks calling ticketed partner events free, and doNYC linking another event's page."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _iso(days=1, hour=20):
    when = (datetime.now(S.EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return when.astimezone(timezone.utc).isoformat()


def _cards(venues):
    buckets = dict(T.group_by_date(venues)[0])
    return [e for evs in buckets.values() for e in evs]


class TicketPriceBeatsGuidePrice(unittest.TestCase):
    def _venues(self, order):
        iso = _iso()
        feeds = {
            "own": {"venue": "Blue Note Jazz Club", "url": "https://www.bluenotejazz.com/nyc/shows/", "events": [
                {"name": "Reuben James", "venue": "Blue Note Jazz Club", "date": iso, "category": "music",
                 "url": "https://www.ticketweb.com/event/reuben-james-blue-note-jazz-club-tickets/15047083?pl=bluenoteny"}]},
            "guide": {"venue": "Hot House Jazz Guide", "url": "https://www.hothousejazz.com/calendar", "events": [
                {"name": "Reuben James featuring Chris Dave", "venue": "Blue Note", "date": iso, "category": "music",
                 "price": "$20", "url": "https://www.hothousejazz.com/event_detail/178769"}]},
            "tm": {"venue": "Ticketmaster NYC", "url": "https://www.ticketmaster.com", "events": [
                {"name": "Reuben James", "venue": "Blue Note Jazz Club", "date": iso, "category": "music",
                 "price": "$32.47–43.8", "url": "https://www.ticketweb.com/event/reuben-james-blue-note-jazz-club-tickets/15047083"}]},
        }
        return [feeds[k] for k in order]

    def test_seller_price_wins_in_any_order(self):
        for order in (("own", "guide", "tm"), ("guide", "tm", "own"), ("tm", "guide", "own"), ("own", "tm", "guide")):
            cards = [c for c in _cards(self._venues(order)) if "reuben" in c["name"].lower()]
            self.assertEqual(len(cards), 1, order)
            self.assertEqual(cards[0]["price"], "$32.47–43.8", order)
            self.assertNotIn("_price_rank", cards[0])

    def test_guide_price_still_used_when_it_is_the_only_one(self):
        cards = _cards(self._venues(("own", "guide")))
        self.assertEqual([c["price"] for c in cards], ["$20"])

    def test_free_from_a_guide_is_not_repriced_by_a_seller(self):
        iso = _iso(days=3, hour=19)
        for order in ((0, 1), (1, 0)):
            feeds = [
                {"venue": "NYC for FREE (Pop-ups & Experiences)", "url": "https://www.nycforfree.co/events", "events": [
                    {"name": "Rockefeller Center Christmas Tree Lighting", "venue": "Rockefeller Center", "date": iso,
                     "category": "community", "price": "Free",
                     "url": "https://www.nycforfree.co/events/the-rockefeller-center-christmas-tree-lighting"}]},
                {"venue": "Uplyft", "url": "https://www.eventbrite.com/o/uplyft", "events": [
                    {"name": "Rockefeller Center Christmas Tree Lighting", "venue": "Rockefeller Center", "date": iso,
                     "category": "community", "price": "$1348.29 - $5296.03", "url": "https://www.eventbrite.com/e/1976924575623"}]},
            ]
            cards = _cards([feeds[i] for i in order])
            self.assertEqual(len(cards), 1, order)
            new_rule = T._price_rank({"url": feeds[1]["events"][0]["url"]}) > T._price_rank({"url": feeds[0]["events"][0]["url"]})
            self.assertTrue(new_rule)  # the seller does rank higher, but "Free" isn't an amount
            if order == (0, 1):
                self.assertEqual(cards[0]["price"], "Free")

    def test_price_rank(self):
        self.assertEqual(T._price_rank({"url": "https://www.hothousejazz.com/event_detail/1"}), 0)
        self.assertEqual(T._price_rank({"url": "https://www.nycgovparks.org/events/2026/11/26/x"}), 0)
        self.assertEqual(T._price_rank({"url": "https://www.ticketweb.com/event/x/1"}), 1)
        self.assertEqual(T._price_rank({}), 1)


class NycParksPrice(unittest.TestCase):
    def test_reads_admission_from_description(self):
        self.assertEqual(S._parks_price("<p><strong>Admission: </strong>Ticket prices start at $18</p>"), "From $18")
        self.assertEqual(S._parks_price("Tickets $35. Select performances only."), "$35")
        self.assertEqual(S._parks_price("Admission: $5.00 – General Admission $4.00 – Seniors"), "$5")
        self.assertEqual(S._parks_price("Cost is $10 for BHS members and $15 for non-members."), "$10")

    def test_free_by_default_and_for_suggested_donations(self):
        self.assertEqual(S._parks_price("Suggested donation for entry is $3, but no one is turned away."), "Free")
        self.assertEqual(S._parks_price("Bring a mat for free yoga on the lawn."), "Free")
        self.assertEqual(S._parks_price(None), "Free")

    def test_feed_item_gets_its_price(self):
        day = (datetime.now(S.EASTERN) + timedelta(days=2)).date().isoformat()
        xml = f"""<?xml version="1.0"?><rss xmlns:event="http://www.nycgovparks.org/eventsrss_ns/"><channel>
<item><title>Winter Lantern Festival</title><link>http://www.nycgovparks.org/events/{day}/winter-lantern-festival</link>
<description><![CDATA[<p><strong>Admission: </strong>Ticket prices start at $18</p>]]></description>
<event:startdate>{day}</event:startdate><event:starttime>5:00 pm</event:starttime><event:parknames>Snug Harbor</event:parknames></item>
<item><title>Bird Walk</title><link>http://www.nycgovparks.org/events/{day}/bird-walk</link>
<description><![CDATA[<p>Join the Urban Park Rangers.</p>]]></description>
<event:startdate>{day}</event:startdate><event:starttime>9:00 am</event:starttime><event:parknames>Central Park</event:parknames></item>
</channel></rss>"""
        resp = mock.Mock(content=xml.encode(), status_code=200)
        resp.raise_for_status = lambda: None
        with mock.patch.object(S._SESSION, "get", return_value=resp):
            events = S.scrape_nyc_parks("https://www.nycgovparks.org/xml/events_300_rss.xml", "ua")
        self.assertEqual({e["name"]: e["price"] for e in events}, {"Winter Lantern Festival": "From $18", "Bird Walk": "Free"})


class DonycLinkMustBeAboutTheEvent(unittest.TestCase):
    def test_other_events_page_is_refused(self):
        name = "threeASFOUR: FULL CIRCLE Q&A with Filmmaker Sean Ono Lennon"
        self.assertTrue(S._slug_contradicts_title("https://filmforum.org/events/event/the-flowers-of-st-francis-november-26", name))
        e = {"name": name, "url": "https://filmforum.org/"}
        S._apply_donyc_detail(e, {"url": "https://filmforum.org/events/event/the-flowers-of-st-francis-november-26", "info": "$12.00"})
        self.assertEqual(e["url"], "https://filmforum.org/")
        self.assertNotIn("ticket_url", e)
        self.assertEqual(e["price"], "$12.00")

    def test_matching_or_opaque_links_are_used(self):
        for url, name in (
            ("https://www.ticketweb.com/event/chief-adjuah-blue-note-jazz-club-tickets/15032753", "Chief Adjuah (late show)"),
            ("https://dice.fm/event/6a72445734dfb90001624c25", "Rev. Vince Anderson & The Love Choir!"),
            ("https://www.eventbrite.com/e/1993160246953", "Friendsgiving Fete"),
            ("https://www.ticketmaster.com/event/Z7r9jZ1A708PI", "Marilyn Maye"),
            ("https://www.thebroadway.nyc/showcalendar/deante-hitchcock", "Deante' Hitchcock"),
            ("https://filmforum.org/film/threeasfour-full-circle", "threeASFOUR: FULL CIRCLE"),
        ):
            self.assertFalse(S._slug_contradicts_title(url, name), url)
            e = {"name": name}
            S._apply_donyc_detail(e, {"url": url})
            self.assertEqual(e["url"], url)


    def test_jazz_org_ticket_links_go_to_ticketing_host(self):
        # doNYC's jazz.org/<id>/<id> links 404; ticketing.jazz.org serves the same path.
        e = {"name": "Future of Jazz Orchestra"}
        S._apply_donyc_detail(e, {"url": "https://jazz.org/21753/21754"})
        self.assertEqual(e["url"], "https://ticketing.jazz.org/21753/21754")
        self.assertEqual(e["ticket_url"], e["url"])
        self.assertEqual(S._fix_ticket_link("https://www.jazz.org/21998/"), "https://ticketing.jazz.org/21998/")
        for keep in ("https://jazz.org/dizzys/", "https://ticketing.jazz.org/21900/21903",
                     "https://www.ticketmaster.com/event/Z7r9jZ1A708PI", None):
            self.assertEqual(S._fix_ticket_link(keep), keep)

class KillsBoroLinksItsCalendar(unittest.TestCase):
    def test_lofi_jazz_links_events_page(self):
        entries = [x for x in S.MANUAL_RECURRING_EVENTS if x[0] == "Kills Boro Brewing Company"]
        self.assertEqual(entries[0][1], "https://www.killsboro.com/events")
        self.assertTrue(all(ev[1] == "https://www.killsboro.com/events" for ev in entries[0][3]))


if __name__ == "__main__":
    unittest.main()
