"""Unit tests for the Nov 2026 coverage-audit venue scrapers and Shrine Harlem fix."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scrapers


def _mock_resp(text="", json_data=None):
    resp = MagicMock()
    resp.text = text
    resp.status_code = 200
    resp.raise_for_status = MagicMock()
    if json_data is not None:
        resp.json = MagicMock(return_value=json_data)
    return resp


class TestCoverageAuditScrapers(unittest.TestCase):
    def test_shrine_harlem_parses_each_td_independently_and_midnight_set(self):
        html = """
        <table><tr>
          <td>November 29<br>10pm-12am: John Colonna - Groove / Jazz<br>images/19912.png<br>Bio text here.<br>12am: DJ Dakar - REGGAE SUNDAYS<br>Reggae every Sunday.</td>
          <td>November 30<br>8-10pm: Random Strangers Jam - Funk / Rock Open Jam<br>Bring your instrument.</td>
        </tr></table>
        """
        with patch.object(scrapers._SESSION, "get", return_value=_mock_resp(html)):
            evs = scrapers.scrape_shrine_harlem("https://www.shrinenyc.com/calendar_main.php", scrapers.UA_CHROME)
        by_name = {e["name"]: e["date"] for e in evs}
        self.assertIn("John Colonna - Groove / Jazz", by_name)
        self.assertIn("DJ Dakar - REGGAE SUNDAYS", by_name)
        self.assertIn("Random Strangers Jam - Funk / Rock Open Jam", by_name)
        self.assertTrue(by_name["John Colonna - Groove / Jazz"].startswith("2026-11-30T03:00:00"))
        self.assertTrue(by_name["DJ Dakar - REGGAE SUNDAYS"].startswith("2026-11-30T04:59:00"))
        self.assertTrue(by_name["Random Strangers Jam - Funk / Rock Open Jam"].startswith("2026-12-01T01:00:00"))

    def test_ra_venue_normalizes_price_and_time(self):
        payload = {
            "data": {
                "venue": {
                    "name": "Le Bain",
                    "address": "444 W 13th St",
                    "events": [
                        {
                            "id": "2591644",
                            "title": "DANCE DANCE DANCE",
                            "date": "2026-11-25T00:00:00.000",
                            "startTime": "2026-11-25T22:00:00.000",
                            "cost": "10",
                            "contentUrl": "/events/2591644",
                        }
                    ],
                }
            }
        }
        with patch.object(scrapers._SESSION, "post", return_value=_mock_resp(json_data=payload)):
            evs = scrapers.scrape_ra_venue("https://ra.co/clubs/36873", scrapers.UA_CHROME, venue="Le Bain")
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "DANCE DANCE DANCE")
        self.assertEqual(evs[0]["price"], "$10")
        self.assertEqual(evs[0]["url"], "https://ra.co/events/2591644")

    def test_tickeri_venue_parses_next_data(self):
        next_data = {
            "props": {
                "pageProps": {
                    "apolloState": {
                        "Event:abc": {
                            "__typename": "Event",
                            "name": "WHITE PARTY SALSERO - EL ORIGINAL DE NY!",
                            "status": "LIVE",
                            "url": "https://www.tickeri.com/events/abc/white-party",
                            "ticketPriceRange": {"min": {"major": 15}},
                            "eventDate": {"doorTime": "2026-11-25T22:00-05:00"},
                        }
                    }
                }
            }
        }
        html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data)}</script></html>'
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_tickeri_venue(
                "https://www.tickeri.com/venues/3b5f12b9-dce1-4a45-952e-e95b6f5f9c64",
                scrapers.UA_CHROME,
                venue="The Palace",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "WHITE PARTY SALSERO - EL ORIGINAL DE NY!")
        self.assertEqual(evs[0]["price"], "$15")
        self.assertEqual(evs[0]["venue"], "The Palace")

    def test_retroclubnyc_treats_utc_tagged_wall_clock_as_eastern(self):
        ld = [{
            "@type": "Event",
            "name": "Retroclubnyc Saturday Night 70s, 80s, 90s Dance Party",
            "startDate": "2026-11-28T22:00:00+00:00",
            "url": "https://retroclubnyc.com/event/sat/",
        }]
        html = f'<html><script type="application/ld+json">{json.dumps(ld)}</script></html>'
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_retroclubnyc("https://retroclubnyc.com/events/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertTrue(evs[0]["date"].startswith("2026-11-29T03:00:00"))

    def test_wild_east_brewing_parses_taproom_events(self):
        html = """
        <html><body>
          <h2>TAPROOM EVENTS</h2>
          <h3>NOVEMBER 2026</h3>
          <p>Sat, Nov 28th: AAPI Comedy Night - Friendsgiving from 7-10pm. Free</p>
          <h2>PRIVATE EVENTS</h2>
          <p>Sat, Nov 29th: Ignored Section</p>
        </body></html>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_wild_east_brewing("https://www.wildeastbrewing.com/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "AAPI Comedy Night - Friendsgiving")
        self.assertEqual(evs[0]["price"], "Free")
        self.assertEqual(evs[0]["category"], "comedy")

    def test_blend_lounge_and_joyces_tavern_and_last_stop(self):
        blend_html = """
        <div class="short-content">
          <h4 class="event-name">SPOTLIGHT FRIDAYS – Nov. 27</h4>
          <p><b>Date: </b>November 27, 2026</p>
          <p><b>Time: </b>10:00 pm - 4:00 am</p>
        </div>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(blend_html, "html.parser")):
            evs = scrapers.scrape_blend_lounge("https://blendloungeny.com/event/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "SPOTLIGHT FRIDAYS – Nov. 27")

        joyce_html = """
        <div class="section-group section-group-c2 section-cls-display-rows">
          <div><h3>Anthony Causi</h3></div>
          <div class="module-alias-loopDescription">Wednesday Nov 25th 9 :00pm (Thanksgiving Eve)</div>
        </div>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(joyce_html, "html.parser")):
            evs = scrapers.scrape_joyces_tavern("https://www.joycestavern.com/live-music/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Anthony Causi")

        last_stop_html = """
        <li class="card">
          <a class="card__btn" href="/store/event/noche-tipico/">
            <h3 class="card__heading">Noche Tipico</h3>
            <h2 class="card__subheading">11/25 08:00 PM</h2>
            <p>$25 adv, $50 door</p>
          </a>
        </li>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(last_stop_html, "html.parser")):
            evs = scrapers.scrape_bentobox_store_events(
                "https://www.thelaststopbar.com/store/events/", scrapers.UA_CHROME, venue="The Last Stop"
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Noche Tipico")
        self.assertEqual(evs[0]["url"], "https://www.thelaststopbar.com/store/event/noche-tipico/")

    def test_nybg_united_palace_bronx_music_hall_and_jmih(self):
        nybg_html = """
        <button data-bs-target="#nav-Tuesday">Tuesday Nov. 24</button>
        <div id="nav-Tuesday">
          <a href="https://www.nybg.org/event/holiday-train-show-2026/">Holiday Train Show ®</a>
          <a href="https://www.nybg.org/event/bloomberg_connects_app/">Bloomberg Connects App</a>
        </div>
        """
        with patch.object(scrapers._SESSION, "get", return_value=_mock_resp(nybg_html)):
            evs = scrapers.scrape_nybg("https://www.nybg.org/whats-on/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Holiday Train Show ®")

        up_html = """
        <div class="event" onclick="location.href='./ntg/89970/';">
          <p class="event-date-time">Saturday, November 28, 2026<br/>Doors: 6:30pm | Show: 8:00pm</p>
          <h2 class="event-name">NTG - El Nuevo Norte</h2>
        </div>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(up_html, "html.parser")):
            evs = scrapers.scrape_united_palace("https://unitedpalace.boletosexpress.com/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "NTG - El Nuevo Norte")
        self.assertEqual(evs[0]["url"], "https://unitedpalace.boletosexpress.com/ntg/89970/")

        bmh_html = """
        <div>
          <a href="https://ci.ovationtix.com/36821/production/1285360">Tickets</a>
          <div class="bmh-card-body">
            <div class="bmh-card-date">December 6, 2026 · 3:00 PM</div>
            <h3 class="bmh-card-title">Sunday Salon: Woody Guthrie</h3>
          </div>
        </div>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(bmh_html, "html.parser")):
            evs = scrapers.scrape_bronx_music_hall("https://bronxmusichall.org/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Sunday Salon: Woody Guthrie")

        jmih_html = """
        <table><tr><td>December 2026</td><td>
          <div class="event-item">3 Thu <a href="/event/critics-roundtable/">Year in Jazz Critics Roundtable</a></div>
        </td></tr></table>
        """
        with patch.object(scrapers, "fetch_soup", return_value=scrapers.BeautifulSoup(jmih_html, "html.parser")):
            evs = scrapers.scrape_jmih("https://jmih.org/calendar/list/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Year in Jazz Critics Roundtable")


if __name__ == "__main__":
    unittest.main()
