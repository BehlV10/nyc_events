import unittest
from unittest import mock

import scrapers


def _card(slug, title, day):
    return (f'<div class="show-item"><div class="show-image"><a href="https://www.flushingtownhall.org/show-details/{slug}">'
            f'<img alt="{title}" src="x.webp"></a></div><div class="show-info"><h2 class="show-title">'
            f'<a href="https://www.flushingtownhall.org/show-details/{slug}">{title}</a></h2><div class="show-time">'
            f'<span class="sale-date">{day}</span> - <span class="end-date">{day}</span></div></div></div>')


class CardWeekdayTitles(unittest.TestCase):
    def test_titles_starting_like_a_weekday_are_kept(self):
        # Flushing Town Hall's page (Dec 23): its monthly jazz jam and artist meetup were dropped as day labels
        html = (_card("monthly-jazz-jam", "Monthly Jazz Jam | Born in January", "Jan 13, 2099")
                + _card("monthly-artist-meetup", "Monthly Artist Meetup", "Jan 27, 2099")
                + _card("sunset-salsa", "Sunset Salsa", "Feb 2, 2099"))
        with mock.patch.object(scrapers, "fetch_text", return_value=(200, html)):
            events = scrapers.scrape_html_cards("https://www.flushingtownhall.org/events", "ua",
                                                link_re="^/show-details/", venue="Flushing Town Hall")
        self.assertEqual([e["name"] for e in events],
                         ["Monthly Jazz Jam | Born in January", "Monthly Artist Meetup", "Sunset Salsa"])

    def test_day_labels_are_still_skipped(self):
        for t in ("Fri", "Saturday, Jan 9", "Thurs", "Wednesday"):
            self.assertTrue(scrapers._CARD_WEEKDAY_TITLE_RE.match(t), t)


if __name__ == "__main__":
    unittest.main()
