"""Jazz rooms that reached the site only through the Hot House guide now come from their own
calendars, and a club's own listing beats the guide's copy of the same show for the card's link."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _day(days=2):
    return (datetime.now(S.EASTERN) + timedelta(days=days)).date()


def _utc(d, hour, minute=0):
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=S.EASTERN).astimezone(timezone.utc).isoformat()


def _cards(venues):
    buckets = dict(T.group_by_date(venues)[0])
    return [e for evs in buckets.values() for e in evs]


def _resp(text=None, data=None, status=200):
    return mock.Mock(status_code=status, text=text if text is not None else json.dumps(data),
                     json=mock.Mock(return_value=data), raise_for_status=mock.Mock())


# --- SmallsLIVE schedule (trimmed from /search/upcoming-ajax/) --------------------------------

def _smalls_template(d):
    stamp = f"{d.strftime('%b')}. {d.day}, {d.year}"
    return f"""
<div class="flex-column day-list"><div class="title1" data-date="{stamp}">{d.strftime('%a %b %d')}</div>
 <div class="venue-group"><div class="jazzcultural-color text2">Jazzcultural</div>
  <div class="flex-column day-event"><a href="/events/34260-joe-farnsworth-quartet/">
   <div class="text-grey text2">7:30 PM &amp; 9:00 PM</div><div class="text2 day_event_title">Joe Farnsworth Quartet</div></a></div>
 </div>
 <div class="venue-group"><div class="mezzrow-color text2">Mezzrow</div>
  <div class="flex-column day-event"><a href="/events/34458-vinyl-after-hours/">
   <div class="text-grey text2">11:30 PM - 12:45 AM</div><div class="text2 day_event_title">VINYL AFTER HOURS</div></a></div>
  <div class="flex-column day-event"><a href="/events/34459-late-late-set/">
   <div class="text-grey text2">12:30 AM - 2:00 AM</div><div class="text2 day_event_title">Late Late Set</div></a></div>
 </div>
 <div class="venue-group"><div class="smalls-color text2">Smalls</div>
  <div class="flex-column day-event"><a href="/events/34425-eliot-zigmund-quintet/">
   <div class="text-grey text2">6:00 PM &amp; 7:30 PM</div><div class="text2 day_event_title">Eliot Zigmund Quintet</div></a></div>
 </div>
</div>"""


class SmallsLiveSchedule(unittest.TestCase):
    def test_reads_every_room_with_first_set_time(self):
        d = _day()
        evs = {e["url"].rsplit("/", 2)[-2]: e for e in S._parse_smalls_upcoming(_smalls_template(d))}
        self.assertEqual(len(evs), 4)
        jc = evs["34260-joe-farnsworth-quartet"]
        self.assertEqual((jc["name"], jc["venue"], jc["date"]), ("Joe Farnsworth Quartet", "Jazzcultural", _utc(d, 19, 30)))
        smalls = evs["34425-eliot-zigmund-quintet"]
        self.assertEqual((smalls["name"], smalls["venue"]), ("Smalls Jazz: Eliot Zigmund Quintet", "Smalls Jazz Club (West Village)"))
        self.assertEqual(evs["34458-vinyl-after-hours"]["venue"], "Mezzrow")
        # a set after midnight belongs to the next calendar day
        self.assertEqual(evs["34459-late-late-set"]["date"], _utc(d + timedelta(days=1), 0, 30))

    def test_scraper_uses_the_schedule_call(self):
        d = _day()
        data = {"template": _smalls_template(d), "current_page_number": 1, "page_range": [1, 2]}
        with mock.patch.object(S._SESSION, "get", return_value=_resp(data=data)) as get:
            evs = S.scrape_smalls_live("https://www.smallslive.com/", "ua")
        self.assertIn("upcoming-ajax", get.call_args[0][0])
        self.assertEqual(len(evs), 4)


# --- Roxy Bar ---------------------------------------------------------------------------------

def _roxy_html(d):
    long_date = f"{d.strftime('%A, %B')} {d.strftime('%d')}, {d.year}"
    return f"""<article class="grid__content"><div class="grid__listings--group" data-date="{d.isoformat()}">
 <article class="event_card" data-datetime="{d.isoformat()}T18:30:00.000-0500">
  <h3 class="event__title">Jon Regen LIVE at Roxy Bar</h3>
  <div class="event__info"><p class="event__date">{long_date}</p>
   <div class="event__times"><p class="event_card__time-pair"><span>5:30PM</span><span class="time-divider">|</span><span>6:45PM</span></p></div></div>
  <div class="event__ctas"><a class="card__ctas--link event__cta" href="https://www.roxybarnyc.com/events/best-live-music-bars-nyc-31/?selected_date={d.isoformat()}">Details</a>
   <a class="card__ctas--link event__cta" href="https://resy.com/cities/new-york-ny/venues/roxy-bar">Reserve</a></div>
 </article>
 <article class="event_card" data-datetime="{d.isoformat()}T18:30:00.000-0500">
  <h3 class="event__title">Roxy Bar Presents: Pianist Michael Garin</h3>
  <div class="event__info"><p class="event__date">{long_date}</p>
   <div class="event__times"><p><span>8:00PM</span></p></div></div>
  <div class="event__ctas"><a class="card__ctas--link event__cta" href="https://www.roxybarnyc.com/events/garin/?selected_date={d.isoformat()}">Details</a></div>
 </article></div></article>"""


class RoxyBar(unittest.TestCase):
    def test_titles_and_printed_times(self):
        d = _day()
        with mock.patch.object(S, "fetch_soup", return_value=BeautifulSoup(_roxy_html(d), "html.parser")):
            evs = S.scrape_roxy_bar("https://www.roxybarnyc.com/events/", "ua", venue="Roxy Bar", address="2 Avenue of the Americas")
        self.assertEqual([(e["name"], e["date"]) for e in evs],
                         [("Jon Regen", _utc(d, 17, 30)), ("Pianist Michael Garin", _utc(d, 20, 0))])
        self.assertIn("roxybarnyc.com/events/best-live-music", evs[0]["url"])
        self.assertEqual(evs[0]["venue"], "Roxy Bar")


# --- Arthur's Tavern --------------------------------------------------------------------------

def _arthurs_card(d, name, label, begin):
    return f"""<div class="e-con"><div class="elementor-widget-heading"><div class="elementor-widget-container">
  <h3 class="elementor-heading-title">{name}</h3></div></div>
 <div class="futura-pt elementor-widget-heading"><div class="elementor-widget-container">
  <div class="elementor-heading-title">{d.strftime('%B %d')}, {label}</div></div></div>
 <div class="futura-pt elementor-widget-heading"><div class="elementor-widget-container"><div class="elementor-heading-title">
  <a href="https://arthurstavern.nyc/events/{name.lower().replace(' ', '-')}/?id=9311&amp;date={d.isoformat()}&amp;begin={begin}&amp;endtime=18:30:00">READ MORE</a>
 </div></div></div></div>"""


class ArthursTavern(unittest.TestCase):
    def test_printed_time_wins_over_link(self):
        d = _day()
        page = "<main>" + _arthurs_card(d, "Tomohiro Mori", "07:00 pm", "17:00:00") + \
               _arthurs_card(d, "Terry Waldo’s Gotham City Band", "10:00 pm", "22:00:00") + "</main>"
        with mock.patch.object(S, "fetch_soup", return_value=BeautifulSoup(page, "html.parser")):
            evs = S.scrape_arthurs_tavern("https://arthurstavern.nyc/events/", "ua", venue="Arthur's Tavern", price="No Cover")
        self.assertEqual([(e["name"], e["date"]) for e in evs],
                         [("Tomohiro Mori", _utc(d, 19)), ("Terry Waldo’s Gotham City Band", _utc(d, 22))])
        self.assertEqual(evs[0]["price"], "No Cover")
        self.assertIn("id=9311", evs[0]["url"])

    def test_static_weekly_placeholder_is_gone(self):
        names = {row[0] for entry in S.MANUAL_RECURRING_EVENTS for row in entry[3]}
        self.assertIn("The EarRegulars Classic Sunday Jazz Session", names)
        self.assertNotIn("Arthur's Historic Live Jazz & Blues Hang", names)


# --- Elfsight Event Calendar (Flatiron Room, Red Rooster) --------------------------------------

def _elf_event(name, start, time="18:00", **kw):
    ev = {"id": name, "name": name, "start": {"type": "datetime", "date": start.isoformat(), "time": time},
          "timeZone": "America/New_York", "repeatPeriod": "noRepeat", "repeatFrequency": "daily", "repeatInterval": 1,
          "repeatWeeklyOnDays": [], "repeatEnds": "never", "repeatEndsDate": None, "repeatEndsOccurrences": 1,
          "repeatMonthlyOnDay": "sameDay", "exceptions": [], "location": [], "actions": [], "isAllDay": False}
    ev.update(kw)
    return ev


class ElfsightRepeats(unittest.TestCase):
    first, last = date(2026, 11, 23), date(2026, 12, 20)

    def test_single(self):
        self.assertEqual(S._elfsight_dates(_elf_event("x", date(2026, 11, 25)), self.first, self.last), [date(2026, 11, 25)])
        self.assertEqual(S._elfsight_dates(_elf_event("x", date(2026, 11, 2)), self.first, self.last), [])

    def test_weekly_on_days_until_end_date(self):
        ev = _elf_event("x", date(2026, 11, 2), repeatPeriod="custom", repeatFrequency="weekly",
                        repeatWeeklyOnDays=["mo", "th"], repeatEnds="onDate", repeatEndsDate={"date": "2026-12-07"})
        self.assertEqual(S._elfsight_dates(ev, self.first, self.last),
                         [date(2026, 11, 23), date(2026, 11, 26), date(2026, 11, 30), date(2026, 12, 3), date(2026, 12, 7)])

    def test_every_other_week_and_after_n(self):
        ev = _elf_event("x", date(2026, 11, 3), repeatPeriod="custom", repeatFrequency="weekly", repeatInterval=2,
                        repeatWeeklyOnDays=["tu"], repeatEnds="after", repeatEndsOccurrences=3)
        self.assertEqual(S._elfsight_dates(ev, self.first, self.last), [date(2026, 12, 1)])  # 11/3, 11/17, 12/1

    def test_nth_weekday_monthly(self):
        ev = _elf_event("x", date(2026, 10, 13), repeatPeriod="nthDayInMonth")  # 2nd Tuesday
        self.assertEqual(S._elfsight_dates(ev, self.first, self.last), [date(2026, 12, 8)])


class ElfsightScraper(unittest.TestCase):
    def _scrape(self, events, locations=(), **kw):
        wid = "w1"
        data = {"status": 1, "data": {"widgets": {wid: {"status": 1, "data": {"settings": {
            "events": events, "locations": list(locations)}}}}}}
        with mock.patch.object(S._SESSION, "get", return_value=_resp(data=data)):
            return S.scrape_elfsight_calendar("https://www.theflatironroom.com/calendar#nomad", "ua", widget_id=wid, **kw)

    def test_expands_skips_and_drops_closed_nights(self):
        d = _day(3)
        skipped = datetime(d.year, d.month, d.day, 18, tzinfo=S.EASTERN) + timedelta(days=7)
        evs = self._scrape([
            _elf_event("GYPSY SOUL with Edwin Vazquez Duo", d, repeatPeriod="custom", repeatFrequency="weekly",
                       repeatWeeklyOnDays=[["mo", "tu", "we", "th", "fr", "sa", "su"][d.weekday()]],
                       exceptions=[{"type": "skip", "originalDate": int(skipped.timestamp() * 1000)}]),
            _elf_event("CLOSED FOR PRIVATE EVENT", d, time="15:22"),
        ], venue="The Flatiron Room NoMad", address="37 W 26th St", days=20)
        dates = [e["date"] for e in evs]
        self.assertIn(_utc(d, 18), dates)
        self.assertNotIn(_utc(d + timedelta(days=7), 18), dates)
        self.assertIn(_utc(d + timedelta(days=14), 18), dates)
        self.assertTrue(all(e["venue"] == "The Flatiron Room NoMad" and "CLOSED" not in e["name"] for e in evs))

    def test_location_names_pick_the_room(self):
        d = _day(3)
        locs = [{"id": "a", "name": "Red Rooster Harlem", "address": "310 Lenox Ave"},
                {"id": "b", "name": "Ginny's Supper Club", "address": "310 Lenox Ave"},
                {"id": "c", "name": "Somewhere Else", "address": "1 Main St"}]
        evs = self._scrape([_elf_event("Way Campbell Quartet", d, time="19:00", location=["a"]),
                            _elf_event("Gospel Brunch", d, time="10:00", location=["b"]),
                            _elf_event("Elsewhere", d, location=["c"])], locations=locs,
                           venue="Red Rooster Harlem", location_names={"red rooster harlem": "Red Rooster Harlem",
                                                                       "ginny's supper club": "Ginny's Supper Club"})
        self.assertEqual(sorted((e["name"], e["venue"]) for e in evs),
                         [("Gospel Brunch", "Ginny's Supper Club"), ("Way Campbell Quartet", "Red Rooster Harlem")])


# --- The Jazz Club at Aman, BentoBox (Rum House), Squarespace titles, ticket tiers -------------

class AmanJazzClub(unittest.TestCase):
    def test_one_listing_per_set(self):
        d = _day()
        night = {"acf": {"information": {"times": {"date": d.isoformat(), "times": [
            {"timeInText": "18:30 – 20:30", "textLeft": "Helio Alves"},
            {"timeInText": "23:00 ", "textLeft": "DJ Sir Shorty "},
            {"timeInText": "", "textLeft": "Closed in observance of Thanksgiving"}]}}},
            "link": "https://www.thejazzclub.com/events/x"}
        blob = {"props": {"pageProps": {"blocks": [{"acf_fc_layout": "events_list", "content": {"events": [night]}}]}}}
        page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(blob, separators=(",", ":"))}</script>'
        with mock.patch.object(S, "fetch_soup", return_value=BeautifulSoup(page, "html.parser")):
            evs = S.scrape_aman_jazz_club("https://www.thejazzclub.com/programming-schedule", "ua")
        self.assertEqual([(e["name"], e["date"]) for e in evs], [("Helio Alves", _utc(d, 18, 30)), ("DJ Sir Shorty", _utc(d, 23))])


class SmallSiteHelpers(unittest.TestCase):
    def test_bentobox_titles_lose_their_date(self):
        with mock.patch.object(S, "scrape_jsonld_crawl", return_value=[{"name": "Nov 23 | Sneak Thievery Orchestra", "date": "x"}]):
            evs = S.scrape_bentobox_events("https://www.therumhousenyc.com/events/", "ua", venue="The Rum House")
        self.assertEqual(evs[0]["name"], "Sneak Thievery Orchestra")

    def test_bar_bayeux_title_prefix(self):
        strip = lambda t: " ".join(__import__("re").sub(S._DAY_AND_SET_TIMES_PREFIX, "", t, flags=2).split())
        self.assertEqual(strip("WED 8 & 9:30 Lolivone de la Rosa w/Ned Goold"), "Lolivone de la Rosa w/Ned Goold")
        self.assertEqual(strip("SAT 8 & 9:30 -   Vinnie Sperrazza Trio"), "Vinnie Sperrazza Trio")
        self.assertEqual(strip("TUES 8-11pm Jam Session"), "Jam Session")
        self.assertEqual(strip("Thurs Happy Hour w/Max Light"), "Happy Hour w/Max Light")

    def test_ticket_tiers_become_a_range(self):
        e = {"price": "$55"}
        for p in ("$45", "$35", "$55"):
            S._widen_price(e, p)
        self.assertEqual(e["price"], "$35–55")
        e = {"price": "Free"}
        S._widen_price(e, "$20")
        self.assertEqual(e["price"], "Free")

    def test_sources_registered(self):
        by_name = {v["name"]: v for v in S.VENUES}
        for name, fn in [("Roxy Bar (own calendar)", S.scrape_roxy_bar), ("Arthur's Tavern (own calendar)", S.scrape_arthurs_tavern),
                         ("The Flatiron Room NoMad (own calendar)", S.scrape_elfsight_calendar),
                         ("The Flatiron Room Murray Hill (own calendar)", S.scrape_elfsight_calendar),
                         ("Red Rooster Harlem (own calendar)", S.scrape_elfsight_calendar),
                         ("Bar Bayeux (own calendar)", S.scrape_squarespace_calendar),
                         ("The Pocket Jazz Club (own calendar)", S.scrape_jsonld_crawl),
                         ("The Jazz Club at Aman (own calendar)", S.scrape_aman_jazz_club),
                         ("The Rum House (own calendar)", S.scrape_bentobox_events)]:
            self.assertIs(by_name[name]["scraper"], fn, name)
            self.assertEqual(by_name[name]["default_category"], "music")


# --- Merging with the guide's copy ------------------------------------------------------------

class VenueBeatsGuide(unittest.TestCase):
    def test_guide_ranks_below_a_venue_site(self):
        self.assertEqual(T._url_priority("https://www.hothousejazz.com/event_detail/181429", "Hot House Jazz Guide"), 1)
        self.assertEqual(T._url_priority("https://www.smallslive.com/events/34260-joe-farnsworth-quartet/", "Smalls Jazz Club"), 10)

    def _merge(self, guide_ev, own_feed, order):
        guide = {"venue": "Hot House Jazz Guide", "url": "https://www.hothousejazz.com/calendar",
                 "events": [dict(guide_ev, url="https://www.hothousejazz.com/event_detail/181429", category="music")]}
        feeds = [guide, own_feed] if order == 0 else [own_feed, guide]
        return _cards(feeds)

    def _check(self, guide_ev, own_feed, own_host):
        for order in (0, 1):
            cards = self._merge(guide_ev, own_feed, order)
            self.assertEqual(len(cards), 1, (order, [c["name"] for c in cards]))
            self.assertIn(own_host, cards[0]["url"], order)
            self.assertIn("https://www.hothousejazz.com/event_detail/181429", [a.get("url") for a in cards[0].get("_alt_sources") or []])

    def test_smallslive_room(self):
        d = _day()
        own = {"venue": "Smalls Jazz Club", "url": "https://www.smallslive.com/", "events": [
            {"name": "Joe Farnsworth Quartet", "venue": "Jazzcultural", "date": _utc(d, 19, 30), "category": "music",
             "url": "https://www.smallslive.com/events/34260-joe-farnsworth-quartet/"}]}
        self._check({"name": "Joe Farnsworth Quartet", "venue": "Jazz Cultural", "date": _utc(d, 19, 30)}, own, "smallslive.com")

    def test_roxy_bar(self):
        d = _day()
        own = {"venue": "Roxy Bar (own calendar)", "url": "https://www.roxybarnyc.com/events/", "events": [
            {"name": "Pianist Michael Garin", "venue": "Roxy Bar", "date": _utc(d, 17, 30), "category": "music",
             "url": f"https://www.roxybarnyc.com/events/live-music-in-downtown-nyc-event-47/?selected_date={d.isoformat()}"}]}
        self._check({"name": "Pianist Michael Garin", "venue": "Roxy Bar", "date": _utc(d, 17, 30)}, own, "roxybarnyc.com")

    def test_arthurs_tavern(self):
        d = _day()
        own = {"venue": "Arthur's Tavern (own calendar)", "url": "https://arthurstavern.nyc/events/", "events": [
            {"name": "The Grove Street Stompers", "venue": "Arthur's Tavern", "date": _utc(d, 19), "category": "music",
             "price": "No Cover", "url": f"https://arthurstavern.nyc/events/the-grove-street-stompers/?id=6924&date={d.isoformat()}"}]}
        self._check({"name": "The Grove Street Stompers", "venue": "Arthur's Tavern", "date": _utc(d, 19)}, own, "arthurstavern.nyc")

    def test_flatiron_room_calendar_page(self):
        d = _day()
        own = {"venue": "The Flatiron Room NoMad (own calendar)", "url": "https://www.theflatironroom.com/calendar#nomad", "events": [
            {"name": "GYPSY SOUL with Edwin Vazquez Duo", "venue": "The Flatiron Room NoMad", "date": _utc(d, 18), "category": "music",
             "url": "https://www.theflatironroom.com/calendar#nomad", "lat": 40.7442, "lng": -73.9897}]}
        self._check({"name": "GYPSY SOUL with Edwin Vazquez Duo", "venue": "The Flatiron Room NoMad", "date": _utc(d, 18)},
                    own, "theflatironroom.com")


class GuideCopyFoldsIntoVenueCard(unittest.TestCase):
    """The venue's calendar titles the show differently from the guide; same venue and hour."""

    def _feeds(self, guide_name, own_name, guide_hour=21, own_hour=20, venue="Brooklyn Paramount"):
        d = _day(4)
        return [
            {"venue": "Songkick NYC Concerts", "url": "https://www.songkick.com/metro-areas/7644-us-new-york-nyc", "events": [
                {"name": guide_name, "venue": venue, "date": _utc(d, guide_hour), "category": "music",
                 "url": "https://www.songkick.com/concerts/43286646-x"}]},
            {"venue": "Brooklyn Paramount (Official Calendar)", "url": "https://www.brooklynparamount.com/shows", "events": [
                {"name": own_name, "venue": venue, "date": _utc(d, own_hour), "category": "music", "price": "$55",
                 "url": "https://www.ticketmaster.com/event/3B00630F"}]},
        ]

    def test_folds(self):
        for guide_name, own_name in (("Tyla", "TYLA - THE A*POP WORLD TOUR"), ("KES", "KESmas"),
                                     ("Pink Martini", "Pink Martini All-Stars present A Season of Stars")):
            cards = _cards(self._feeds(guide_name, own_name))
            self.assertEqual(len(cards), 1, guide_name)
            self.assertEqual(cards[0]["url"], "https://www.ticketmaster.com/event/3B00630F")
            self.assertIn("https://www.songkick.com/concerts/43286646-x", [a["url"] for a in cards[0]["_alt_sources"]])

    def test_other_acts_and_other_hours_stay_apart(self):
        self.assertEqual(len(_cards(self._feeds("Ted Rosenthal Trio", "Joe Farnsworth Trio", venue="Jazz Cultural"))), 2)
        self.assertEqual(len(_cards(self._feeds("Tyla", "TYLA - THE A*POP WORLD TOUR", guide_hour=23, own_hour=20))), 2)
        self.assertEqual(len(_cards(self._feeds("Tyla", "TYLA - THE A*POP WORLD TOUR", venue="Brooklyn Paramount")
                                    [:1] + [dict(self._feeds("x", "TYLA - THE A*POP WORLD TOUR")[1],
                                                 events=[dict(self._feeds("x", "TYLA - THE A*POP WORLD TOUR")[1]["events"][0],
                                                              venue="Irving Plaza")])])), 2)

if __name__ == "__main__":
    unittest.main()
