"""Unit tests for the Curious Astoria scraper and aggregator registration."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _future_day(days=3):
    return datetime.now(S.EASTERN).date() + timedelta(days=days)


class CuriousAstoriaParserTests(unittest.TestCase):
    def test_parses_single_overnight_and_ongoing_cards(self):
        d1 = _future_day(3)
        d2 = _future_day(5)
        d2_next = d2 + timedelta(days=1)
        past = datetime.now(S.EASTERN).date() - timedelta(days=4)
        future_end = _future_day(10)

        html = f"""
        <section id="events">
          <div id="event-grid">
            <article class="event-card">
              <a class="event-art" href="https://luma.com/x97xz4hx"></a>
              <div class="event-content">
                <p class="event-category" data-category="make">Make</p>
                <div class="event-meta">
                  <div class="event-date-time">
                    <time datetime="{d1.isoformat()}T19:00:00-05:00">Sun</time>
                    <span><time datetime="{d1.isoformat()}T19:00:00-05:00">7:00 PM</time> – <time datetime="{d1.isoformat()}T21:00:00-05:00">9:00 PM</time></span>
                  </div>
                  <a class="calendar-add" href="https://calendar.google.com/calendar/render?action=TEMPLATE&amp;location=Mosaic+of+Ideas%2C+31-89+Crescent+Street%2C+Astoria%2C+NY%2C+11106"></a>
                </div>
                <h3><a class="event-title-link" href="/event/collage-pigeons">Collage Pigeons</a></h3>
                <p class="event-location">Mosaic of Ideas</p>
                <div class="event-description">
                  <p>Turn newspaper scraps into a pigeon collage with gluten-free snacks.</p>
                  <div class="event-actions"><a class="event-link" href="https://luma.com/x97xz4hx">Event details →</a></div>
                </div>
              </div>
            </article>

            <article class="event-card">
              <div class="event-content">
                <p class="event-category" data-category="explore">Explore</p>
                <div class="event-meta">
                  <div class="event-date-time">
                    <time datetime="{d2.isoformat()}T21:00:00-05:00">Thu</time>
                    <span><time datetime="{d2.isoformat()}T21:00:00-05:00">9:00 PM</time> – <time datetime="{d2_next.isoformat()}T01:00:00-05:00">1:00 AM</time></span>
                  </div>
                  <a class="calendar-add" href="https://calendar.google.com/calendar/render?action=TEMPLATE&amp;location=Bohemian+Beer+Garden%2C+29-19+24th+Avenue%2C+Astoria%2C+NY%2C+11102"></a>
                </div>
                <h2><a class="event-title-link" href="/event/silent-disco">Silent Disco</a></h2>
                <p class="event-location">Bohemian Beer Garden</p>
                <div class="event-description">
                  <p>Dance into the new year at Bohemian Hall.</p>
                  <div class="event-actions"><a class="event-link" href="https://www.bohemianhall.com/event-details/silent-disco">Event details →</a></div>
                </div>
              </div>
            </article>

            <article class="event-card">
              <div class="event-content">
                <p class="event-category" data-category="play">Play</p>
                <div class="event-meta">
                  <div class="event-date-time">
                    <time datetime="{past.isoformat()}T14:00:00-05:00">Thu</time>
                    <span><time datetime="{past.isoformat()}T14:00:00-05:00">2:00 PM</time> – <time datetime="{future_end.isoformat()}T18:00:00-05:00">6:00 PM</time></span>
                  </div>
                  <a class="calendar-add" href="https://calendar.google.com/calendar/render?action=TEMPLATE&amp;location=Museum+of+the+Moving+Image%2C+36-01+35+Avenue%2C+Astoria%2C+NY%2C+11106"></a>
                </div>
                <h2><a class="event-title-link" href="/event/cozy-consoles">Cozy Classic Consoles</a></h2>
                <p class="event-location">Museum of the Moving Image</p>
                <div class="event-description">
                  <p>Play rotating retro games during museum hours. Free; no RSVP needed.</p>
                  <div class="event-actions"><a class="event-link" href="https://movingimage.org/event/cozy-classic-consoles/">Event details →</a></div>
                </div>
              </div>
            </article>
          </div>
        </section>
        """
        soup = BeautifulSoup(html, "html.parser")
        evs = S._parse_curious_astoria_cards(soup, "https://curiousastoria.com/more-this-month", datetime.now(S.EASTERN))
        self.assertEqual(len(evs), 3)

        # Card 1: h3, street address extracted, "gluten-free" is NOT marked Free
        c1 = evs[0]
        self.assertEqual(c1["name"], "Collage Pigeons")
        self.assertEqual(c1["venue"], "Mosaic of Ideas")
        self.assertEqual(c1["address"], "31-89 Crescent Street, Astoria, NY 11106")
        self.assertEqual(c1["url"], "https://luma.com/x97xz4hx")
        self.assertEqual(c1["category"], "art")
        self.assertEqual(c1["borough"], "queens")
        self.assertIsNone(c1["price"])
        self.assertIn("end", c1)

        # Card 2: h2, overnight party keeps date + end (not treated as multi-day ongoing)
        c2 = evs[1]
        self.assertEqual(c2["name"], "Silent Disco")
        self.assertEqual(c2["address"], "29-19 24th Avenue, Astoria, NY 11102")
        self.assertIsNotNone(c2["date"])
        self.assertIn("end", c2)
        self.assertNotIn("ends", c2)

        # Card 3: ongoing multi-day run started in the past -> date=None, ends=future_end, price=Free
        c3 = evs[2]
        self.assertEqual(c3["name"], "Cozy Classic Consoles")
        self.assertIsNone(c3["date"])
        self.assertEqual(c3["ends"], future_end.isoformat())
        self.assertEqual(c3["price"], "Free")
        self.assertEqual(c3["category"], "gaming")

    def test_scrape_deduplicates_across_more_this_month_and_homepage(self):
        d1 = _future_day(2)
        card = f"""
        <article class="event-card">
          <div class="event-content">
            <p class="event-category" data-category="watch">Watch</p>
            <div class="event-meta">
              <div class="event-date-time">
                <time datetime="{d1.isoformat()}T22:00:00.000Z">Sun</time>
                <span><time datetime="{d1.isoformat()}T22:00:00.000Z">5:00 PM</time></span>
              </div>
            </div>
            <h3><a class="event-title-link" href="/event/qed-presents">QED Presents</a></h3>
            <p class="event-location">Q.E.D. Astoria</p>
            <div class="event-description">
              <p>Stand-up lineup at Q.E.D.</p>
              <div class="event-actions"><a class="event-link" href="https://qedastoria.com/products/qed-presents">Event details →</a></div>
            </div>
          </div>
        </article>
        """
        resp = mock.Mock()
        resp.content = card.encode("utf-8")
        resp.raise_for_status = mock.Mock()
        with mock.patch.object(S._SESSION, "get", return_value=resp) as get_mock:
            evs = S.scrape_curious_astoria("https://curiousastoria.com/more-this-month", S.UA_CHROME)
        self.assertEqual(get_mock.call_count, 2)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["category"], "comedy")
        self.assertEqual(evs[0]["address"], "Astoria, NY")

    def test_skips_venue_name_only_card(self):
        d1 = _future_day(2)
        html = f"""
        <article class="event-card">
          <div class="event-content">
            <div class="event-meta">
              <div class="event-date-time">
                <time datetime="{d1.isoformat()}T18:00:00-05:00">Sat</time>
                <span><time datetime="{d1.isoformat()}T18:00:00-05:00">6:00 PM</time></span>
              </div>
            </div>
            <h2><a class="event-title-link" href="/event/foo">Bohemian Beer Garden</a></h2>
            <p class="event-location">Bohemian Beer Garden</p>
          </div>
        </article>
        """
        soup = BeautifulSoup(html, "html.parser")
        evs = S._parse_curious_astoria_cards(soup, "https://curiousastoria.com/more-this-month", datetime.now(S.EASTERN))
        self.assertEqual(evs, [])

    def test_preserves_multiple_same_day_showtimes_and_raises_on_total_failure(self):
        d1 = _future_day(2)
        cards = f"""
        <article class="event-card">
          <div class="event-content">
            <div class="event-meta"><div class="event-date-time">
              <span><time datetime="{d1.isoformat()}T19:00:00-05:00">7:00 PM</time></span>
            </div></div>
            <h3><a class="event-title-link" href="/event/show-7">Comedy Showcase</a></h3>
            <p class="event-location">Q.E.D. Astoria</p>
            <div class="event-description"><p>Admission is not free. Feel free, bring a friend to this smoke free room.</p></div>
          </div>
        </article>
        <article class="event-card">
          <div class="event-content">
            <div class="event-meta"><div class="event-date-time">
              <span><time datetime="{d1.isoformat()}T21:30:00-05:00">9:30 PM</time></span>
            </div></div>
            <h3><a class="event-title-link" href="/event/show-930">Comedy Showcase</a></h3>
            <p class="event-location">Q.E.D. Astoria</p>
          </div>
        </article>
        """
        resp = mock.Mock()
        resp.content = cards.encode("utf-8")
        resp.raise_for_status = mock.Mock()
        with mock.patch.object(S._SESSION, "get", return_value=resp):
            evs = S.scrape_curious_astoria("https://curiousastoria.com/more-this-month", S.UA_CHROME)
        self.assertEqual(len(evs), 2)
        self.assertIsNone(evs[0]["price"])

        with mock.patch.object(S._SESSION, "get", side_effect=RuntimeError("network down")):
            with self.assertRaises(RuntimeError):
                S.scrape_curious_astoria("https://curiousastoria.com/more-this-month", S.UA_CHROME)

    def test_registered_as_aggregator_and_lead_source(self):
        names = [v["name"] for v in S._ALL_VENUES]
        self.assertIn("Curious Astoria", names)
        self.assertIn("Curious Astoria", S.PRIMARY_LEAD_SOURCES)
        self.assertIn("curiousastoria.com", S.PRIMARY_SKIP_HOSTS)
        self.assertTrue(T._is_aggregator_source("Curious Astoria"))
        self.assertIsNotNone(T._GUIDE_LINK_RE.search("https://curiousastoria.com/event/foo"))
        self.assertIsNotNone(T._MISDATED_AGGREGATOR_RE.search("Curious Astoria"))


if __name__ == "__main__":
    unittest.main()
