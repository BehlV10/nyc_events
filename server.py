#!/usr/bin/env python3
"""NYC Events — scrape venue sites across all 5 boroughs and serve at localhost:3001."""

import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone

from flask import Flask, abort, jsonify, request, send_from_directory


def _load_dotenv():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except FileNotFoundError:
        pass


_load_dotenv()

import event_prices  # noqa: E402
import free_claims  # noqa: E402
from scrapers import (  # noqa: E402
    CACHE_SECONDS,
    VENUES,
    _cache,
    get_all_events,
    fetch_nyc_weather,
    fetch_luckyseat_nyc,
)
from template import render_page  # noqa: E402

PORT = int(os.environ.get("PORT", 3001))

app = Flask(__name__)

_bg_refresh_lock = threading.Lock()
_bg_refreshing = False


def _get_events_nonblocking(force=False):
    """Return cached events immediately (or from events.json on cold start) and revalidate in background if stale."""
    global _bg_refreshing
    if force:
        return get_all_events(force=True)

    now = time.time()
    if _cache["data"] is None:
        json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                if isinstance(payload, dict) and payload.get("venues"):
                    _cache["data"] = payload
                    _cache["ts"] = os.path.getmtime(json_path)
            except Exception:
                pass

    if _cache["data"] is not None:
        if (now - _cache["ts"]) >= CACHE_SECONDS:
            with _bg_refresh_lock:
                if not _bg_refreshing:
                    _bg_refreshing = True

                    def _bg_worker():
                        global _bg_refreshing
                        try:
                            get_all_events(force=False)
                        finally:
                            with _bg_refresh_lock:
                                _bg_refreshing = False

                    threading.Thread(target=_bg_worker, daemon=True).start()
        return _cache["data"]

    return get_all_events(force=False)


@app.get("/banner.jpg")
@app.get("/static/banner.jpg")
def banner_img():
    banner_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "banner.jpg")
    if os.path.exists(banner_path):
        return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "banner.jpg")
    return "", 404


@app.get("/")
def index():
    return render_page(_get_events_nonblocking(force="refresh" in request.args))


@app.get("/<path:filename>")
def static_export(filename):
    """Serve exported artifacts (landing pages, feeds, sitemap, OG images) on the live server."""
    base = os.path.dirname(os.path.abspath(__file__))
    target = os.path.join(base, filename)
    if os.path.isdir(target):
        filename = os.path.join(filename, "index.html")
    allowed = filename.endswith((".xml", ".ics", ".txt", ".jpg", ".webp", ".json", "index.html",
                                 ".ico", ".svg", ".png", ".webmanifest"))
    if not allowed or ".." in filename or not os.path.isfile(os.path.join(base, filename)):
        return ("Not found", 404)
    return send_from_directory(base, filename)


@app.get("/deferred_days_<int:n>.html")
def deferred_days_html(n):
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), f"deferred_days_{n}.html")


@app.get("/sanfrancisco")
@app.get("/sanfrancisco/")
def sanfrancisco_index():
    base = os.path.dirname(os.path.abspath(__file__))
    sf_html = os.path.join(base, "sanfrancisco", "index.html")
    if os.path.isfile(sf_html) and "refresh" not in request.args:
        return send_from_directory(os.path.join(base, "sanfrancisco"), "index.html")
    from cities import SF_CONFIG
    from sf_scrapers import get_all_sf_events
    data = get_all_sf_events(force="refresh" in request.args)
    return render_page(data, city_config=SF_CONFIG)


@app.get("/chicago")
@app.get("/chicago/")
def chicago_index():
    base = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(os.path.join(base, "chicago"), "index.html")


@app.get("/search_index.txt")
@app.get("/<city>/search_index.txt")
def search_index(city=""):
    """Word index the home page's search reads (ux_home.build_search_index)."""
    if city not in ("", "sanfrancisco", "chicago"):
        abort(404)
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), city), "search_index.txt")


@app.get("/chicago/deferred_days_<int:n>.html")
def chicago_deferred_days_html(n):
    base = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(os.path.join(base, "chicago"), f"deferred_days_{n}.html")


@app.get("/sanfrancisco/deferred_days_<int:n>.html")
def sf_deferred_days_html(n):
    base = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(os.path.join(base, "sanfrancisco"), f"deferred_days_{n}.html")


@app.get("/sanfrancisco/<path:subpath>")
def sanfrancisco_subpath(subpath):
    """Serve exported SF Bay Area hub subpages (/sanfrancisco/<slug>/) and static assets."""
    if ".." in subpath:
        return ("Not found", 404)
    base = os.path.dirname(os.path.abspath(__file__))
    sf_dir = os.path.join(base, "sanfrancisco")
    rel = subpath.strip("/")
    target = os.path.join(sf_dir, rel)
    if os.path.isdir(target):
        rel = os.path.join(rel, "index.html")
    allowed = rel.endswith((".xml", ".ics", ".txt", ".jpg", ".json", ".html",
                            ".ico", ".svg", ".png", ".webmanifest"))
    if not allowed or not os.path.isfile(os.path.join(sf_dir, rel)):
        return ("Not found", 404)
    return send_from_directory(sf_dir, rel)


@app.get("/api/events")
def api_events():
    return jsonify(_get_events_nonblocking(force="refresh" in request.args))


def export_json(dest="events.json"):
    force = os.environ.get("FORCE_SCRAPE", "").lower() in ("1", "true")
    data = get_all_events(force=force)
    try:  # which sources errored, refused us, or have nothing coming up (CI run summary + .cache/)
        from scrapers import HOST_GATE
        from source_health import write_report
        write_report(data.get("venues") or [], HOST_GATE.refused)
    except Exception as ex:
        print(f"source health report failed: {ex}")
    new_total = sum(len(v.get("events", [])) for v in data.get("venues", []))

    # Guard against degraded cloud scrapes (e.g. CI runner datacenter IP blocks losing thousands of events)
    if os.path.exists(dest):
        try:
            with open(dest, "r", encoding="utf-8") as existing_file:
                existing_data = json.load(existing_file)
            old_total = sum(len(v.get("events", [])) for v in existing_data.get("venues", []))
            if new_total < old_total * 0.50 and new_total < 2500:
                print(f"Preserving existing {dest} ({old_total} events) — new scrape yielded only {new_total} events (likely CI runner datacenter IP rate-limits)")
                return
        except Exception:
            pass

    if "luckyseat" not in data or not data.get("luckyseat"):
        data["luckyseat"] = fetch_luckyseat_nyc()
    if "weather" not in data or not data.get("weather"):
        data["weather"] = fetch_nyc_weather()

    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"wrote {dest}: {new_total} events across {len(data.get('venues', []))} venues")


def _write_api_files(base_dir, ctx):
    """api/v1 day files (see export_api) from the same de-duplicated listings the page shows."""
    import event_rank
    import template
    from export_api import write_api
    event_rank.tag(ctx["dated"])
    events = [e for _, evs in ctx["dated"] for e in evs]

    def area(e, geo):
        return template._event_city(e.get("venue"), e.get("_source_venue"), geo, e)

    return write_api(base_dir, events, "nyc", ctx["site_url"], area_fn=area, geo_fn=template._cached_geo)


def _write_sf_api_files(base_dir, ctx, cfg, city="sf"):
    """sanfrancisco/api/v1 day files for the connector's city "sf": Pacific dates, Bay Area
    regions (sf, east_bay, peninsula, south_bay, north_bay) as areas."""
    from zoneinfo import ZoneInfo

    import event_rank
    import template
    from export_api import write_api
    events = [e for _, evs in ctx["dated"] for e in evs]
    site = ctx["site_url"].rstrip("/")
    if not site.endswith("/" + cfg.slug):
        site = f"{site}/{cfg.slug}"
    token = template._CITY.set(cfg)   # region lookups use the SF config, as on the page
    try:
        event_rank.tag(ctx["dated"])
        return write_api(base_dir, events, city, site, area_fn=lambda e, geo: cfg.infer_city(
            e.get("venue"), e.get("_source_venue"), geo=geo, event=e), geo_fn=lambda e: _sf_geo(e, cfg), tz=ZoneInfo(cfg.tz_name))
    finally:
        template._CITY.reset(token)


def _sf_geo(e, cfg):
    """The event's own pin (the SF feeds carry coordinates; NYC's venue pins don't apply), kept
    only inside the Bay Area, plus its neighbourhood/address text."""
    out = {k: e[k] for k in ("neighborhood", "address") if e.get(k)}
    try:
        lat, lng = float(e.get("lat")), float(e.get("lng"))
    except (TypeError, ValueError):
        return out or None
    if not cfg.outside_area(lat=lat, lng=lng):
        out.update(lat=lat, lng=lng)
    return out or None


def _write_song_previews(base_dir, dated):
    import song_preview
    events = [e for _, evs in dated for e in evs]
    song_preview.refresh(events)
    out_path = os.path.join(base_dir, song_preview.PUBLIC_PATH)
    song_preview.write_public(events, out_path=out_path)
    return [out_path]


def export_html(dest="index.html", source_json="events.json"):
    data = None
    if os.path.exists(source_json):
        try:
            with open(source_json, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Warning: could not read {source_json} ({e}), re-scraping...")
            data = None
    if not data:
        data = get_all_events(force=True)
    # A build between scrapes reuses the saved listings, so odd prices are cleaned here too
    event_prices.drop_non_prices(data.get("venues") or [])
    free_claims.clean(data.get("venues") or [])
    if "weather" not in data or not data.get("weather"):
        data["weather"] = fetch_nyc_weather()
    if "luckyseat" not in data or not data.get("luckyseat"):
        data["luckyseat"] = fetch_luckyseat_nyc()
    import feed_first_seen
    seen_path = os.path.join(os.path.dirname(os.path.abspath(dest)), feed_first_seen.FILE)
    feed_first_seen.begin(data.get("generated_at"), seen_path)
    ctx = {}
    html, deferred_files = render_page(data, split_deferred=True, context_out=ctx)
    if os.environ.get("RECORD_FIRST_SEEN") == "1" and ctx.get("dated") is not None:   # after a scrape (scrape.yml)
        try:
            seen = feed_first_seen.record([e for _d, evs in ctx.get("dated_all") or ctx["dated"] for e in evs], seen_path)
            print(f"wrote {feed_first_seen.FILE}: {len(seen):,} events")
        except Exception as exc:  # noqa: BLE001 - only the feeds' dates
            print(f"Warning: failed to save when events were first listed: {exc}")
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {dest}: {len(html.encode('utf-8')):,} bytes")
    # Later days load on demand from weekly sibling files (see render_page).
    out_dir = os.path.dirname(os.path.abspath(dest))
    for name in os.listdir(out_dir):
        if re.fullmatch(r"deferred_days(_\d+)?\.html", name):
            os.remove(os.path.join(out_dir, name))  # stale weeks from an earlier export
    for name, body in deferred_files:
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(body)
        print(f"wrote {name}: {len(body.encode('utf-8')):,} bytes")

    # Search/social outputs: landing pages, sitemap/robots/llms.txt, RSS + iCal feeds, OG images.
    # Each step is independent so one failure never blocks publishing the main page.
    base_dir = os.path.dirname(os.path.abspath(dest))
    if ctx.get("dated") is not None:
        import comedy_hub
        import seo
        comedy_hub.FETCH_FEATURED_IMAGES = True   # featured cards without a picture look up their ticket page
        from export_feeds import write_feeds
        from export_og import write_og_images
        steps = (
            ("landing pages & crawler files", lambda: seo.write_seo_files(base_dir, ctx.get("dated_all") or ctx["dated"], ctx["total"], ctx["n_sources"], ctx["site_url"], venues=ctx.get("venue_index"), nights=ctx.get("nights"), sources=data.get("venues") or [])),
            # Not inside the step above: tests call that one with made-up events
            ("venue page addresses", lambda: __import__("auto_venues").remember(ctx.get("venue_index") or {}, seo.datetime.now(seo.EASTERN).date().isoformat())),
            ("carousel pictures", lambda: __import__("carousel_images").localize(base_dir)),
            ("song previews", lambda: _write_song_previews(base_dir, ctx.get("dated_all") or ctx["dated"])),
            ("RSS & iCal feeds", lambda: write_feeds(base_dir, ctx["dated"], ctx["site_url"])),
            ("OpenGraph images", lambda: write_og_images(base_dir, ctx["dated"], ctx["total"], ctx["site_url"])),
            ("API data files", lambda: _write_api_files(base_dir, ctx)),
            # Last, after every page folder exists: a real 404 (otherwise Pages serves the home page for
            # unknown paths and its relative links stack onto the wrong address)
            ("404 page", lambda: [__import__("not_found").write(base_dir, "NYC Fun Events", [
                ("/music/", "Live music"), ("/comedy/", "Comedy"), ("/film/", "Film"),
                ("/theater/", "Theater"), ("/free/", "Free events"), ("/highlights/", "Highlights")],
                sections={"sanfrancisco": sorted(__import__("sf_hubs").SF_HUBS)})]),
        )
        for label, fn in steps:
            try:
                written = fn()
                print(f"wrote {label}: {len(written)} files")
            except Exception as exc:  # noqa: BLE001 - report and keep exporting
                print(f"Warning: failed to write {label}: {exc}")
    if dest in ("index.html", "events.html"):
        other = "events.html" if dest == "index.html" else "index.html"
        try:
            with open(other, "w", encoding="utf-8") as f2:
                f2.write(html)
            print(f"wrote {other}: {len(html.encode('utf-8')):,} bytes")
        except Exception:
            pass


def export_sf_json(dest="sf_events.json"):
    from sf_scrapers import fetch_sf_weather, get_all_sf_events
    force = os.environ.get("FORCE_SCRAPE", "").lower() in ("1", "true")
    data = get_all_sf_events(force=force)
    new_total = sum(len(v.get("events", [])) for v in data.get("venues", []))

    if os.path.exists(dest):
        try:
            with open(dest, "r", encoding="utf-8") as existing_file:
                existing_data = json.load(existing_file)
            old_total = sum(len(v.get("events", [])) for v in existing_data.get("venues", []))
            if new_total < old_total * 0.40 and new_total < 400:
                print(f"Preserving existing {dest} ({old_total} events) — new scrape yielded only {new_total} events")
                return
        except Exception:
            pass

    if "weather" not in data or not data.get("weather"):
        data["weather"] = fetch_sf_weather()

    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"wrote {dest}: {new_total} events across {len(data.get('venues', []))} sources")


def export_sf_html(dest="sanfrancisco/index.html", source_json="sf_events.json"):
    from cities import SF_CONFIG
    from sf_scrapers import fetch_sf_weather, get_all_sf_events
    data = None
    if os.path.exists(source_json):
        try:
            with open(source_json, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Warning: could not read {source_json} ({e}), re-scraping SF...")
            data = None
    if not data:
        data = get_all_sf_events(force=False)
    # A build between scrapes reuses the saved listings, so odd prices are cleaned here too
    event_prices.drop_non_prices(data.get("venues") or [])
    free_claims.clean(data.get("venues") or [])
    if "weather" not in data or not data.get("weather"):
        data["weather"] = fetch_sf_weather()

    out_dir = os.path.dirname(os.path.abspath(dest))
    os.makedirs(out_dir, exist_ok=True)
    ctx = {}
    html, deferred_files = render_page(data, split_deferred=True, context_out=ctx, city_config=SF_CONFIG)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {dest}: {len(html.encode('utf-8')):,} bytes ({ctx.get('total', 0)} events)")
    for name in os.listdir(out_dir):
        if re.fullmatch(r"deferred_days(_\d+)?\.html", name):
            os.remove(os.path.join(out_dir, name))
    for name, body in deferred_files:
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(body)
        print(f"wrote {os.path.join(os.path.basename(out_dir), name)}: {len(body.encode('utf-8')):,} bytes")
    if ctx.get("dated") is not None:
        try:  # connector data (city "sf"), published to KV by scripts/publish_api_kv.py --city sf
            written = _write_sf_api_files(out_dir, ctx, SF_CONFIG)
            print(f"wrote SF API data files: {len(written)} files")
        except Exception as exc:  # noqa: BLE001 - the page is already written
            print(f"Warning: failed to write SF API data files: {exc}")

    if ctx.get("dated") is not None:
        try:
            import comedy_hub
            import sf_hubs
            comedy_hub.FETCH_FEATURED_IMAGES = True   # featured cards without a picture look up their ticket page
            written = sf_hubs.write_sf_hub_pages(
                out_dir,
                ctx["dated"],
                ctx.get("dated_all") or ctx["dated"],
                ctx.get("total", 0),
                ctx.get("n_sources", 0),
                site_url=ctx.get("site_url"),
            )
            print(f"wrote SF hub pages: {len(written)} files")
            __import__("carousel_images").localize(out_dir)
        except Exception as exc:  # noqa: BLE001 - report and keep exporting
            print(f"Warning: failed to write SF hub pages: {exc}")


def export_chicago_json(dest="chi_events.json"):
    from chicago_scrapers import fetch_chicago_weather, get_all_chicago_events
    force = os.environ.get("FORCE_SCRAPE", "").lower() in ("1", "true")
    data = get_all_chicago_events(force=force)
    new_total = sum(len(v.get("events", [])) for v in data.get("venues", []))
    if os.path.exists(dest):
        try:
            with open(dest, "r", encoding="utf-8") as f:
                old_total = sum(len(v.get("events", [])) for v in json.load(f).get("venues", []))
            if new_total < old_total * 0.40 and new_total < 400:
                print(f"Preserving existing {dest} ({old_total} events) — new scrape yielded only {new_total} events")
                return
        except Exception:
            pass
    if not data.get("weather"):
        data["weather"] = fetch_chicago_weather()
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"wrote {dest}: {new_total} events across {len(data.get('venues', []))} sources")


def export_chicago_html(dest="chicago/index.html", source_json="chi_events.json"):
    from chicago_scrapers import fetch_chicago_weather, get_all_chicago_events
    from cities import CHI_CONFIG
    data = None
    if os.path.exists(source_json):
        try:
            with open(source_json, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Warning: could not read {source_json} ({e}), re-scraping Chicago...")
    if not data:
        data = get_all_chicago_events(force=False)
    if not data.get("weather"):
        data["weather"] = fetch_chicago_weather()
    from chicago_scrapers import _pin
    for src in data.get("venues") or []:   # venue pins added since the scrape
        for e in src.get("events") or []:
            _pin(e)
    out_dir = os.path.dirname(os.path.abspath(dest))
    os.makedirs(out_dir, exist_ok=True)
    ctx = {}
    html, deferred_files = render_page(data, split_deferred=True, context_out=ctx, city_config=CHI_CONFIG)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {dest}: {len(html.encode('utf-8')):,} bytes ({ctx.get('total', 0)} events)")
    for name in os.listdir(out_dir):
        if re.fullmatch(r"deferred_days(_\d+)?\.html", name):
            os.remove(os.path.join(out_dir, name))
    for name, body in deferred_files:
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(body)
    if ctx.get("dated") is not None:
        try:  # chicago/api/v1 day files (read by the Chicago roundups); same layout as SF's
            written = _write_sf_api_files(out_dir, ctx, CHI_CONFIG, city="chicago")
            print(f"wrote Chicago API data files: {len(written)} files")
        except Exception as exc:  # noqa: BLE001 - the page is already written
            print(f"Warning: failed to write Chicago API data files: {exc}")


def run_diagnostics(filter_name=None):
    targets = VENUES
    if filter_name:
        targets = [v for v in VENUES if filter_name.lower() in v["name"].lower()]
        if not targets:
            print(f"No venues matched '{filter_name}'. Available: {', '.join(v['name'] for v in VENUES)}")
            return

    print(f"\n{'Venue':<44} {'Status':<9} {'Events':<8} {'Time':<8} Notes")
    print("=" * 85)
    total_events = 0
    ok_count = 0
    err_count = 0
    empty_count = 0
    t_start = time.time()

    for v in targets:
        t0 = time.time()
        try:
            evs = v["scraper"](v["url"], v["ua"])
            dur = time.time() - t0
            count = len(evs)
            total_events += count
            if count > 0:
                ok_count += 1
                status = "OK"
                note = ""
            else:
                empty_count += 1
                status = "EMPTY"
                note = "No upcoming events parsed"
        except Exception as e:
            dur = time.time() - t0
            err_count += 1
            count = 0
            status = "ERROR"
            note = str(e)[:30]

        print(f"{v['name'][:42]:<44} {status:<9} {count:<8} {dur:.2f}s   {note}")

    total_time = time.time() - t_start
    print("=" * 85)
    print(f"Summary: {ok_count} OK | {empty_count} EMPTY | {err_count} ERROR | {total_events} Events | {total_time:.1f}s Total\n")


def _start_background_refresher():
    def _loop():
        while True:
            time.sleep(30 * 60)
            try:
                get_all_events(force=True)
            except Exception:
                pass

    t = threading.Thread(target=_loop, daemon=True)
    t.start()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("test", "check"):
        filter_arg = sys.argv[2] if len(sys.argv) > 2 else None
        run_diagnostics(filter_arg)
    elif len(sys.argv) > 1 and sys.argv[1] == "export":
        if len(sys.argv) > 2 and sys.argv[2] in ("chicago", "chi"):
            sub = sys.argv[3] if len(sys.argv) > 3 else "json"
            if sub == "html":
                export_chicago_html(sys.argv[4] if len(sys.argv) > 4 else "chicago/index.html")
            else:
                export_chicago_json(sys.argv[4] if len(sys.argv) > 4 else "chi_events.json")
        elif len(sys.argv) > 2 and sys.argv[2] in ("sf", "sanfrancisco"):
            sub = sys.argv[3] if len(sys.argv) > 3 else "json"
            if sub == "html":
                target = sys.argv[4] if len(sys.argv) > 4 else "sanfrancisco/index.html"
                export_sf_html(target)
            else:
                target = sys.argv[4] if len(sys.argv) > 4 else "sf_events.json"
                export_sf_json(target)
        elif len(sys.argv) > 2 and sys.argv[2] == "html":
            target = sys.argv[3] if len(sys.argv) > 3 else "events.html"
            export_html(target)
        elif len(sys.argv) > 2 and sys.argv[2] == "json":
            target = sys.argv[3] if len(sys.argv) > 3 else "events.json"
            export_json(target)
        else:
            out = sys.argv[2] if len(sys.argv) > 2 else "events.json"
            if out.endswith(".html"):
                export_html(out)
            else:
                export_json(out)
    else:
        _start_background_refresher()
        host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
        print(f"NYC Events → http://{host}:{PORT}")
        app.run(host=host, port=PORT, debug=False)
