"""IFC Center: a week of daily showtimes from the home page, one card per film per day."""
import unittest
from datetime import date
from unittest import mock

import scrapers

HTML = """
<div class="daily-schedule">
 <h3>Sun Dec 20</h3>
 <div class="details"><a href="/films/the-devils/"><img src="x.jpg"></a>
  <h3><a href="https://www.ifccenter.com/films/the-devils/">The Devils</a></h3>
  <ul><li><a href="https://tickets.ifccenter.com/websales/pages/x.aspx?evtinfo=1">2:10 PM</a></li>
      <li><a href="https://tickets.ifccenter.com/websales/pages/x.aspx?evtinfo=2">9:50 PM</a></li></ul></div>
 <div class="details"><h3><a href="/films/rose/">Rose</a></h3>
  <ul><li><a href="https://tickets.ifccenter.com/websales/pages/x.aspx?evtinfo=3">12:15 AM</a></li></ul></div>
 <h3>Mon Dec 21</h3>
 <div class="details"><h3><a href="/films/the-devils/">The Devils</a></h3>
  <ul><li><a href="https://tickets.ifccenter.com/websales/pages/x.aspx?evtinfo=4">7:10 PM</a></li></ul></div>
</div>
"""


class IfcShowtimes(unittest.TestCase):
    def test_rows_keep_day_film_and_time(self):
        rows = scrapers.parse_ifc_showtimes(HTML, today=date(2026, 12, 20))
        got = [(r["title"], r["dt"].strftime("%m-%d %H:%M")) for r in rows]
        self.assertEqual(got, [("The Devils", "12-20 14:10"), ("The Devils", "12-20 21:50"),
                               ("Rose", "12-21 00:15"), ("The Devils", "12-21 19:10")])
        self.assertEqual(rows[0]["url"], "https://www.ifccenter.com/films/the-devils/")

    def test_one_card_per_film_per_day(self):
        rows = scrapers.parse_ifc_showtimes(HTML, today=date(2026, 12, 20))
        fake_now = scrapers.datetime(2026, 12, 20, 12, tzinfo=scrapers.timezone.utc)
        with mock.patch.object(scrapers, "datetime", wraps=scrapers.datetime) as dt:
            dt.now.side_effect = lambda tz=None: fake_now.astimezone(tz) if tz else fake_now
            events = scrapers._cinema_listings(rows, "IFC Center", "323 6th Ave, New York, NY 10014")
        devils = [e for e in events if e["name"] == "The Devils"]
        self.assertEqual(len(devils), 2)
        self.assertEqual(len(devils[0]["showtimes"]), 2)
        self.assertTrue(all(e["category"] == "film" for e in events))

    def test_falls_back_to_cards_when_layout_changes(self):
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, "<p>new layout</p>")), \
                mock.patch.object(scrapers, "scrape_html_cards", return_value=["card"]) as cards:
            self.assertEqual(scrapers.scrape_ifc_center("https://www.ifccenter.com/", "ua"), ["card"])
        cards.assert_called_once()

    def test_registered(self):
        ifc = [v for v in scrapers.VENUES if v["name"] == "IFC Center (own calendar)"]
        self.assertIs(ifc[0]["scraper"], scrapers.scrape_ifc_center)


if __name__ == "__main__":
    unittest.main()
