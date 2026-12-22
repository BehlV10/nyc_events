import unittest
from datetime import date

import scrapers

CARD = """
<div class="col-md-4 event-list-box"><div class="event-list-box-in">
 <h3><a href="https://www.palladiumtimessquare.com/event/{slug}/">{title}</a></h3>
 <div class="event-list-box-info"><div class="event-date"><i></i> {d} {doors}</div>
  <div class="event-venue"><a href="/venue/palladium-times-square/">Palladium Times Square</a></div></div>
 <div class="event-list-box-info event-list-box-info-mobile"><div class="event-date">{d} {doors}</div></div>
 <div class="event-list-box-excerpt"><p>&nbsp; {title} will be at Palladium Times Square.</p></div>
</div></div>"""


def page(*cards):
    return "<html><body>" + "".join(CARD.format(**c) for c in cards) + "</body></html>"


class PalladiumTimesSquare(unittest.TestCase):
    def test_parses_title_date_doors_and_excerpt(self):
        html = page({"slug": "oneus", "title": "Sean Healy Presents: 2026 ONEUS World Tour: Full Moon",
                     "d": "12/16/2026", "doors": '<div class="event-door">Doors: 6:30 pm</div>'})
        [e] = scrapers.parse_palladium_times_square(html, today=date(2026, 11, 25))
        assert e["name"] == "2026 ONEUS World Tour: Full Moon"
        assert e["date"] == "2026-12-16T23:30:00+00:00"  # 6:30 pm EST
        assert e["url"].endswith("/event/oneus/")
        assert e["venue"] == "Palladium Times Square"
        assert "will be at Palladium" in e["description"]

    def test_no_doors_defaults_to_7pm_and_past_dates_dropped(self):
        html = page({"slug": "a", "title": "Night Of Classic RnB", "d": "11/27/2026", "doors": ""},
                    {"slug": "b", "title": "Old Show", "d": "11/01/2026", "doors": ""})
        evs = scrapers.parse_palladium_times_square(html, today=date(2026, 11, 25))
        assert [e["name"] for e in evs] == ["Night Of Classic RnB"]
        assert evs[0]["date"] == "2026-11-28T00:00:00+00:00"

    def test_registered_as_direct_calendar(self):
        assert any(v["name"] == "Palladium Times Square (own calendar)" for v in scrapers.VENUES)


if __name__ == "__main__":
    unittest.main()
