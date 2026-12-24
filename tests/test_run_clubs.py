import json
from datetime import datetime, timedelta, timezone

import scrapers
import seo


def _clubs(tmp_path):
    path = tmp_path / "clubs.json"
    path.write_text(json.dumps({"clubs": [{"id": "a1", "name": "Recess Run Club"}]}))
    return str(path)


def test_heylo_groups_keep_public_runs_with_a_place_in_town(monkeypatch, tmp_path):
    soon = (datetime.now(timezone.utc) + timedelta(days=3)).timestamp() * 1000
    park = {"label": "Grand Army Plaza, Brooklyn, NY, USA", "lat": 40.674, "long": -73.970}
    runs = {
        "kept": {"name": "Flagship Saturday", "locationData": park},
        "hidden": {"name": "Secret run", "locationData": park, "locationHidden": True},
        "away": {"name": "Miami run", "locationData": {"label": "Miami, FL, USA", "lat": 25.76, "long": -80.19}},
        "nowhere": {"name": "Somewhere", "locationData": None},
    }

    def page(url, ua, kind):
        if kind == "groupPage":
            return {"events": [{"id": k, "timestamp": soon + i} for i, k in enumerate(runs)]}
        return {"event": runs[url.rsplit("/", 1)[1]]}

    monkeypatch.setattr(scrapers, "_heylo_page_data", page)
    events = scrapers.scrape_heylo_groups("u", "ua", path=_clubs(tmp_path))
    assert [(e["name"], e["venue"], e["url"]) for e in events] == [
        ("Recess Run Club: Flagship Saturday", "Grand Army Plaza", "https://www.heylo.com/event/kept")]


def test_run_club_page_takes_every_run_from_the_heylo_list():
    run = {"name": "Team WEPA: Thursday", "category": "sports", "_source_venue": "Run Clubs (Heylo)"}
    assert seo.matches_niche("run-clubs", run)
    assert not seo.matches_niche("run-clubs", {**run, "_source_venue": "Somewhere else"})


def test_calendar_runs_need_a_start_place(monkeypatch):
    feed = [{"name": "Tuesday Trot", "description": "Meet 7:10pm at Grand Army Plaza"},
            {"name": "Track", "description": "see Slack"}]
    monkeypatch.setattr(scrapers, "scrape_ical", lambda *a, **k: [dict(e) for e in feed])
    events = scrapers.scrape_ical_starts("u", "ua", "CHRC", "p", places=[("Grand Army", "Grand Army Plaza", "Brooklyn")])
    assert [(e["name"], e["venue"]) for e in events] == [("CHRC: Tuesday Trot", "Grand Army Plaza")]


def test_boogie_down_lists_a_run_only_when_both_pages_agree_on_its_time(monkeypatch):
    pages = {
        "https://x.org/runs": "<p>Tuesday Community Run flagship 🕒 7:00 PM 📍 785 Pelham Parkway N 📏 5K "
                              "Thursday Track Speed work 🕒 6:15 PM 📍 Rice Stadium 📏 Track</p>",
        "https://x.org/calendar": "<p>Tuesday Community Run Every Tuesday 7:00pm • here "
                                  "Thursday Track Speed Every Thursday 8:00am • there</p>",
    }

    class Page:
        def __init__(self, url):
            self.text = pages[url]

        def raise_for_status(self):
            pass

    monkeypatch.setattr(scrapers._SESSION, "get", lambda url, **k: Page(url))
    events = scrapers.scrape_boogie_down_runners("https://x.org/runs", "ua")
    assert events and {e["name"] for e in events} == {"Boogie Down Bronx Runners: Tuesday Community Run"}
    assert events[0]["venue"] == "785 Pelham Parkway N"
