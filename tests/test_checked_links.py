"""Links and listings checked by hand against the source's own page on 2026-12-21."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import sf_scrapers  # noqa: E402


class CheckedLinksTest(unittest.TestCase):
    def test_links_are_repaired(self):
        for bad, good in (
            ("https://co.uk/e/book-club-tickets-1?", "https://www.eventbrite.co.uk/e/book-club-tickets-1?"),
            ("https://com.au/e/social-tickets-2?&aff=donyc", "https://www.eventbrite.com.au/e/social-tickets-2?&aff=donyc"),
            ("https://blackbaudhosting.com/35948/tickets?tab=2", "https://35948.blackbaudhosting.com/35948/tickets?tab=2"),
            ("https://citywinery.com/event/a--u5ksme", "https://tickets.citywinery.com/event/a--u5ksme"),
            ("https://venuepilot.com/e/some-band-1eefee", "https://tickets.venuepilot.com/e/some-band-1eefee"),
            ("https://ovationtix.com/35133/production/1225103", "https://ci.ovationtix.com/35133/production/1225103"),
            ("https://taogroup.com/e/marquee-new-york-12-31-26/tickets", "https://tickets.taogroup.com/e/marquee-new-york-12-31-26/tickets"),
            ("https://salesforce-sites.com/ticket/#/instances/a0FVw00000E5Vsk", "https://thepit.my.salesforce-sites.com/ticket/#/instances/a0FVw00000E5Vsk"),
            ("https://salesforce-sites.com/ticket/#/events/a0SVt00000gPDzZMAW", "https://newyorklivearts.my.salesforce-sites.com/ticket/#/events/a0SVt00000gPDzZMAW"),
            ("https://us.atgtickets.com/events/wicked-in-concert/", "https://us.atgtickets.com/events/wicked-in-concert/orpheum-theatre/"),
        ):
            self.assertEqual(scrapers.sanitize_event_url(bad), good)
            self.assertEqual(scrapers.sanitize_event_url(good), good)

    def test_wrong_listings(self):
        wrong = scrapers.is_wrong_listing
        self.assertTrue(wrong({"name": "AEA Annual Meeting Washington", "venue": "New York Marriott Marquis"}))
        self.assertTrue(wrong({"name": "Career Days", "venue": "The New School - Parsons Paris", "address": "45 Rue Saint-Roch"}))
        self.assertTrue(wrong({"name": "A CLINICAL RESEARCH STUDY PROGRAM FOR MDD", "venue": "Stanford University"}))
        self.assertFalse(wrong({"name": "Parsons Benefit", "venue": "The New School", "address": "66 W 12th St"}))
        self.assertFalse(wrong({"name": "Paris Blues", "venue": None}))

    def test_new_school_ignores_padded_dates(self):
        now = datetime.now(timezone.utc)
        ms = lambda d: int((now + timedelta(days=d)).timestamp() * 1000)
        iso = lambda d: (now + timedelta(days=d)).isoformat()
        hits = [
            {"title": "One Night Recital", "first_date": iso(-15), "last_date": iso(-14.8), "tns_dates": [ms(d) for d in range(-15, 26)]},
            {"title": "Three Night Play", "first_date": iso(-1), "last_date": iso(1.2), "tns_dates": [ms(-1), ms(1)]},
            {"title": "Next Month Talk", "first_date": iso(30), "last_date": iso(30), "tns_dates": [ms(30)]},
        ]
        with mock.patch.object(scrapers._SESSION, "post", return_value=mock.Mock(json=lambda: {"hits": hits})):
            got = scrapers.scrape_new_school("", "ua")
        self.assertEqual([e["name"] for e in got], ["Three Night Play", "Next Month Talk"])

    def test_bacds_feed(self):
        day = (datetime.now() + timedelta(days=9)).strftime("%Y%m%d")
        ev = lambda name: (f"BEGIN:VEVENT\nSUMMARY:{name}\nDTSTART;TZID=America/Los_Angeles:{day}T194500\n"
                           "LOCATION:Christ Church East Bay\\, 2138 Cedar Street\\, Berkeley\nURL:https://bacds.org/series/x/\nEND:VEVENT\n")
        feed = ev("Berkeley English: Bruce Hamilton") + ev("Palo Alto Contra Dance: Andy Shore") + ev("SFFMC Camp Harmony")
        with mock.patch.object(sf_scrapers._SESSION, "get", return_value=mock.Mock(text=feed)):
            got = sf_scrapers.scrape_bacds("https://bacds.org/ical", "ua")
        self.assertEqual([e["name"] for e in got], ["Berkeley English Dance: Bruce Hamilton", "Palo Alto Contra Dance: Andy Shore"])
        self.assertEqual((got[0]["venue"], got[0]["category"]), ("Christ Church East Bay", "dance"))


if __name__ == "__main__":
    unittest.main()
