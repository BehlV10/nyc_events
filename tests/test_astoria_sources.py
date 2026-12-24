"""The Astoria venues added from curiousastoria.com's list: Grove 34, Our House, Malikah (Partiful)."""
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import calendar_readers
import scrapers

GROVE = """<title>Sin Verg&uuml;enza: Latin Stand-Up Comedy in Astoria, Queens | at Grove 34</title><h1>grove34</h1>
<div>January 2, 2027</div><div>7:30 PM</div>"""


class AstoriaSourcesTests(unittest.TestCase):
    def test_grove34_links_and_show_time(self):
        home = '<a href="/shows/a">x</a><a href="/shows/a">Tickets</a><a href="/about">y</a>'
        assert calendar_readers.parse_grove34_links(home, "https://grove34.com/") == ["https://grove34.com/shows/a"]
        show = calendar_readers.parse_grove34_show(GROVE, "https://grove34.com/shows/a")
        assert show["name"] == "Sin Vergüenza: Latin Stand-Up Comedy"
        assert show["date"] == "2027-01-03T00:30:00+00:00"
        assert calendar_readers.parse_grove34_show("<h1>No date</h1>", "u") is None


    def test_ourhouse_blocks(self):
        block = "<p>{}</p><h3>{}</h3><p>About it.</p><p>{}</p>"
        page = "".join([
            block.format("December 29, 7-9pm", "Supper Club", "$85 to attend"),
            block.format("December 29, 7-9pm", "Supper Club", "$85 to attend"),  # the phone copy
            block.format("December 20, 12pm-4:30pm", "Closed for Private Event", ""),
            block.format("January 3, 11-1pm", "Morning Class", "Free event"),
        ])
        events = calendar_readers.parse_ourhouse(page, "https://x/events-calendar", today=date(2026, 12, 24))
        assert [(e["name"], e["date"], e["price"]) for e in events] == [
            ("Supper Club", "2026-12-30T00:00:00+00:00", "$85"),
            ("Morning Class", "2027-01-03T16:00:00+00:00", "Free"),
        ]


    def test_partiful_venue_reads_ahead_and_drops_the_placeless(self):
        later = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%dT22:00:00.000Z")
        profile = "https://partiful.com/u/host"
        listed = [{"id": "a", "title": "Pilates", "startDate": later}, {"id": "b", "title": "Walking", "startDate": later}]
        place = {"type": "freeform", "value": "25-61 Steinway St, Queens, NY 11103"}

        def props(url, headers):
            if url == profile:
                return {"initialPublishedEvents": listed}
            return {"event": dict(listed[0], locationInfo=place) if url.endswith("/a") else listed[1]}

        with tempfile.TemporaryDirectory() as tmp, patch("scrapers._partiful_page_props", side_effect=props):
            events = scrapers.scrape_partiful(profile, scrapers.UA_CHROME, cache_path=f"{tmp}/c.json", own_profile=True)
        self.assertEqual([(e["name"], e["venue"]) for e in events], [("Pilates", "25-61 Steinway St")])


if __name__ == "__main__":
    unittest.main()
