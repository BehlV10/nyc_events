"""The homepage-top prototype (standouts.py)."""
import re
from datetime import date, datetime

import standouts
from scrapers import EASTERN

NOW = datetime(2026, 12, 22, 17, 0, tzinfo=EASTERN)


def ev(name, hour, cat, **k):
    return {"name": name, "venue": k.pop("venue", name + " Hall"), "category": cat, "url": "https://example.org/x",
            "_time": NOW.replace(hour=hour), "date": "2026-12-22T00:00:00Z", "_rank": 90, **k}


def test_date_night():
    assert standouts.is_date_night(ev("Carol (35mm)", 19, "film"))
    assert not standouts.is_date_night(ev("Carol (35mm)", 16, "film"))
    assert not standouts.is_date_night(ev("Trivia Night", 19, "gaming"))
    assert not standouts.is_date_night(ev("New Joke Open Mic", 19, "comedy"))
    assert not standouts.is_date_night(ev("Late set", 19, "comedy", _time_unknown=True))


def test_closing_needs_a_real_last_day():
    today = date(2026, 12, 22)
    rows = [{"name": "Fair", "ends": "2026-12-24"}, {"name": "Fair ", "ends": "2026-12-24"}, {"name": "Long show", "ends": "2027-05-01"},
            {"name": "No date"}, {"name": "Over", "ends": "2026-12-20"}]
    assert [(d.isoformat(), e["name"]) for d, e in standouts.closing(rows, today)] == [("2026-12-24", "Fair")]


def test_versions_are_hidden_until_asked_for():
    html = standouts.home_html([(NOW.date(), [ev("Big Band", 20, "music", image="https://example.org/a.jpg"), ev("Improv", 21, "comedy")])], [], NOW)
    sections = re.findall(r'<section class="so"[^>]*>', html)
    assert len(sections) == 3 and all(s.endswith(" hidden>") for s in sections)
    assert html.count('class="so-media so-ph"') == 2   # the one without a photo, in the strip and in the grid


def test_card_attrs():
    assert standouts.card_attrs(ev("Weekly jam", 23, "music"), "w") == ' data-rank="90" data-rep="w"'
    assert 'data-rep="w"' in standouts.card_attrs(ev("Nebula Tuesdays", 23, "clubbing"), "")
    assert "data-rep" not in standouts.card_attrs(ev("Tuesday Weld tribute", 23, "film"), "")
