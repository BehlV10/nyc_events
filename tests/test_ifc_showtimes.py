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


METRO = """
<div class="calendar"><a href="javascript:void(0)"><span>Today</span><span>December</span><span>20</span></a>
 <a href="javascript:void(0)"><span>Monday</span><span>December</span><span>21</span></a></div>
<div id="calendar-list-day-2026-12-20"><div class="date">Dec 20</div>
 <div class="film"><h4><a href="/film/9999005150-gertrud/">Gertrud</a></h4>
  <a href="https://t.metrograph.com/Ticketing/visSelectTickets.aspx?txtSessionId=1">3:30pm</a></div></div>
<div id="calendar-list-day-2026-12-21" style="display:none"><div class="date">Dec 21</div>
 <div class="film"><h4><a href="https://metrograph.com/film/9999005150-gertrud/">Gertrud</a></h4>
  <a href="https://t.metrograph.com/Ticketing/visSelectTickets.aspx?txtSessionId=2">1:00pm</a>
  <a href="https://t.metrograph.com/Ticketing/visSelectTickets.aspx?txtSessionId=3">7:15pm</a></div>
 <div class="film"><h4><a href="/film/9999000036-taxi-driver/">Taxi Driver</a></h4><p>Opens Dec 26</p>
  <a href="https://t.metrograph.com/Ticketing/visSelectTickets.aspx?txtSessionId=4">9:45pm</a></div></div>
"""


# Shaped like the real page (Dec 22): a day selector of separate weekday/month/date divs, then one
# panel per day whose id carries the date; sold-out times have no ticket link.
METRO_REAL = """
<div class="day-selector-days">
 <a id="day-selector-day-2026-12-22" class="day-selector-day" href="javascript:void(0);">
  <div class="weekday">Today</div><div class="month">December</div><div class="date">22</div></a>
 <a id="day-selector-day-2026-12-23" class="day-selector-day" href="javascript:void(0);">
  <div class="weekday">Wednesday</div><div class="month">December</div><div class="date">23</div></a></div>
<div class="showtimes-grid">
 <div id="calendar-list-day-2026-12-22" class="calendar-list-day movies-grid">
  <div class="item film-thumbnail"><a class="image" href="https://metrograph.com/film/9999002406-a-separation/"><img></a>
   <h4><a class="title" href="https://metrograph.com/film/9999002406-a-separation/">A Separation</a></h4>
   <div class="film-metadata">Asghar Farhadi / 2011 / 123min / 35mm</div>
   <div class="showtimes"><a href="https://t.metrograph.com/Ticketing/visSelectTickets.aspx?txtSessionId=31772">3:45pm</a>
    <a class="sold_out">7:40pm</a></div></div>
  <div class="item film-thumbnail"><h4><a class="title" href="https://metrograph.com/film/9999001012-stalker/">Stalker</a></h4>
   <div class="showtimes"><a href="https://t.metrograph.com/x?1">8:45pm</a><a href="https://t.metrograph.com/x?2">12:15am</a></div></div>
 </div>
 <div id="calendar-list-day-2026-12-23" class="calendar-list-day movies-grid">
  <div class="item film-thumbnail"><h4><a class="title" href="https://metrograph.com/film/9999002406-a-separation/">A Separation</a></h4>
   <div class="showtimes"><a href="https://t.metrograph.com/x?3">1:00pm</a></div></div>
 </div>
</div>
"""


class MetrographShowtimes(unittest.TestCase):
    def test_real_page_day_panels(self):
        rows = scrapers.parse_metrograph_showtimes(METRO_REAL, "https://metrograph.com/nyc/")
        got = [(r["title"], r["dt"].strftime("%m-%d %H:%M")) for r in rows]
        self.assertEqual(got, [("A Separation", "12-22 15:45"), ("Stalker", "12-22 20:45"),
                               ("Stalker", "12-23 00:15"), ("A Separation", "12-23 13:00")])
        self.assertEqual(rows[0]["url"], "https://metrograph.com/film/9999002406-a-separation/")

    def test_scraper_builds_film_cards_from_panels(self):
        # Pinned: the saved page's last showing was the evening of Dec 23, 2026, after which none are upcoming
        fake_now = scrapers.datetime(2026, 12, 20, 12, tzinfo=scrapers.timezone.utc)
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, METRO_REAL)), \
                mock.patch.object(scrapers, "datetime", wraps=scrapers.datetime) as dt:
            dt.now.side_effect = lambda tz=None: fake_now.astimezone(tz) if tz else fake_now
            events = scrapers.scrape_metrograph("https://metrograph.com/nyc/", "ua")
        self.assertTrue(events)
        self.assertTrue(all(e.get("film_only") for e in events))

    def test_hidden_day_panels_are_read(self):
        rows = scrapers.parse_daily_showtimes(METRO, "https://metrograph.com/nyc/", r"^/film/",
                                              r"(^|\.)t\.metrograph\.com$", today=date(2026, 12, 20))
        got = [(r["title"], r["dt"].strftime("%m-%d %H:%M")) for r in rows]
        self.assertEqual(got, [("Gertrud", "12-20 15:30"), ("Gertrud", "12-21 13:00"),
                               ("Gertrud", "12-21 19:15"), ("Taxi Driver", "12-21 21:45")])

    def test_lumped_days_fall_back_to_cards(self):
        one_day = "<div>Dec 20</div>" + "".join(
            f'<h4><a href="/film/{i}-f/">Film {i}</a></h4><a href="https://t.metrograph.com/x?{i}">7:00pm</a>'
            for i in range(90))
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, one_day)), \
                mock.patch.object(scrapers, "scrape_html_cards", return_value=["card"]):
            self.assertEqual(scrapers.scrape_metrograph("https://metrograph.com/nyc/", "ua"), ["card"])

    def test_registered(self):
        m = [v for v in scrapers.VENUES if v["name"] == "Metrograph"]
        self.assertIs(m[0]["scraper"], scrapers.scrape_metrograph)


class CinemaVillageToday(unittest.TestCase):
    def test_now_playing_times_are_today(self):
        html = """<h2>Now Playing</h2>
        <div><h3><a href="/Now-Playing/elsinore.html">Elsinore</a></h3>
          <ul><li>3:00PM</li><li>5:30PM</li><li>8:00PM</li></ul>
          <a href="https://www.fandango.com/cinema-village-aaefn/theater-page">buy tickets ></a></div>
        <div><h3><a href="/Now-Playing/ink.html">Ink</a></h3><ul><li>2:30PM</li></ul></div>"""
        rows = scrapers.parse_todays_showtimes(html, "https://www.cinemavillage.com/", r"^/Now-Playing/",
                                               today=date(2026, 12, 21))
        self.assertEqual([(r["title"], r["dt"].strftime("%m-%d %H:%M")) for r in rows],
                         [("Elsinore", "12-21 15:00"), ("Elsinore", "12-21 17:30"), ("Elsinore", "12-21 20:00"),
                          ("Ink", "12-21 14:30")])


class FilmAtLincolnCenter(unittest.TestCase):
    FILM = """<h1>La Gradiva</h1><p>Opens January 1</p>
      <div><h6>Mon, Dec 21</h6><button><span>12:00 PM</span></button><button><span>3:00 PM</span></button>
           <button><span>12:00 PM</span></button></div>
      <div><h6>Tue, Dec 22</h6><button><span>6:00 PM</span><span>OC</span></button></div>"""
    NOW = """<a href="/films/la-gradiva/">La Gradiva</a><a href="/films/la-gradiva/">Get Tickets</a>
             <a href="/series/new-releases/">New Releases</a>"""

    def test_film_page_dates_and_times(self):
        rows = scrapers.parse_film_page_showtimes(self.FILM, "La Gradiva", "https://www.filmlinc.org/films/la-gradiva/",
                                                  today=date(2026, 12, 20))
        self.assertEqual([r["dt"].strftime("%m-%d %H:%M") for r in rows], ["12-21 12:00", "12-21 15:00", "12-22 18:00"])

    def test_reads_each_film_page(self):
        soup = scrapers.BeautifulSoup(self.NOW, "html.parser")
        with mock.patch.object(scrapers, "fetch_soup", return_value=soup), \
                mock.patch.object(scrapers, "fetch_text", return_value=(200, self.FILM)) as ft, \
                mock.patch.object(scrapers, "_cinema_listings", side_effect=lambda rows, *a, **k: rows), \
                mock.patch.object(scrapers.time, "sleep"):
            rows = scrapers.scrape_film_at_lincoln_center("https://www.filmlinc.org/now-playing/", "ua")
        ft.assert_called_once()
        self.assertEqual({r["title"] for r in rows}, {"La Gradiva"})


class BamFilm(unittest.TestCase):
    def test_screening_links_carry_date_and_time(self):
        html = """<h2>UPCOMING Screenings</h2>
          <a href="https://commerce.bam.org/booking/production/60447">Mon, Dec 21 at 4:15PM</a>
          <a href="https://commerce.bam.org/booking/production/60448">Mon, Dec 21 at 6:50PM</a>
          <a href="https://www.bam.org/film">Tue, Dec 22 at 1:00PM</a>"""
        rows = scrapers.parse_dated_ticket_links(html, "Club Kid", "https://www.bam.org/film/2026/club-kid",
                                                 r"commerce\.bam\.org$", today=date(2026, 12, 20))
        self.assertEqual([r["dt"].strftime("%m-%d %H:%M") for r in rows], ["12-21 16:15", "12-21 18:50"])

    def test_registered(self):
        b = [v for v in scrapers.VENUES if v["name"] == "BAM Rose Cinemas (own calendar)"]
        self.assertIs(b[0]["scraper"], scrapers.scrape_bam_film)


if __name__ == "__main__":
    unittest.main()
