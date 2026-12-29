#!/usr/bin/env python3
"""Enrich michelin.json with verified open-data fields (no proprietary review scraping):
- NYC DOHMH restaurant inspection grade (data.cityofnewyork.us, dataset 43nn-pn8j)
- OpenStreetMap tags via Overpass API (website, phone, opening_hours, outdoor_seating,
  diet:vegetarian/vegan, wheelchair)
- Wikipedia 1-sentence summary & article URL (CC BY-SA, REST API) for places with a wiki
  article (all famous spots + matched starred/bib restaurants).

Run manually when updating michelin.json; nothing is fetched at site build time.
"""
import json
import math
import os
import re
import sys
import time
from urllib.parse import quote

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MICHELIN_PATH = os.path.join(ROOT, "michelin.json")
UA = {"User-Agent": "nycfunevents.com/1.0 (https://nycfunevents.com; michelin enrichment)"}

_BORO_DOHMH = {
    "manhattan": "Manhattan",
    "brooklyn": "Brooklyn",
    "queens": "Queens",
    "bronx": "Bronx",
    "staten_island": "Staten Island",
}


def _norm(s):
    s = (s or "").lower()
    s = re.sub(r"['’`]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _addr_num(addr):
    m = re.match(r"^\s*([0-9]+(?:-[0-9]+)?[A-Za-z]?)\b", addr or "")
    return m.group(1).upper() if m else ""


def _all_entries(data):
    """Yield (section, dict_obj, parent_name) for every restaurant and branch in michelin.json."""
    for sec in ("bib", "past", "starred", "famous"):
        for r in data[sec]:
            yield sec, r, r["name"]
            for b in r.get("branches", ()):
                yield sec, b, r["name"]


def fetch_dohmh_grades(data):
    """Batch-query NYC DOHMH inspections (43nn-pn8j) by building number + borough."""
    entries = list(_all_entries(data))
    nums = sorted({_addr_num(r.get("addr", "")) for _, r, _ in entries if _addr_num(r.get("addr", ""))})
    print(f"[DOHMH] Querying grades for {len(entries)} locations ({len(nums)} building numbers)...")
    by_bldg = {}
    batch_size = 40
    for i in range(0, len(nums), batch_size):
        chunk = nums[i:i + batch_size]
        in_list = ",".join(f"'{n}'" for n in chunk)
        where = f"building in({in_list}) AND grade in('A','B','C')"
        url = "https://data.cityofnewyork.us/resource/43nn-pn8j.json"
        params = {
            "$select": "dba,building,street,boro,grade,grade_date,cuisine_description,phone",
            "$where": where,
            "$order": "grade_date DESC",
            "$limit": 5000,
        }
        try:
            resp = requests.get(url, params=params, headers=UA, timeout=20)
            resp.raise_for_status()
            rows = resp.json()
        except Exception as e:
            print(f"[DOHMH] batch {i} failed: {e}")
            continue
        for row in rows:
            key = (row.get("building", "").upper().strip(), row.get("boro", "").strip())
            by_bldg.setdefault(key, []).append(row)

    matched = 0
    for _, r, name in entries:
        num = _addr_num(r.get("addr", ""))
        boro = _BORO_DOHMH.get(r.get("boro", ""), "")
        cands = by_bldg.get((num, boro), [])
        if not cands:
            continue
        n_tokens = [t for t in _norm(name).split() if len(t) >= 3 and t not in ("the", "and", "bar", "nyc", "new", "york", "cafe", "restaurant")]
        if not n_tokens:
            n_tokens = _norm(name).split()
        best = None
        for row in cands:
            dba = _norm(row.get("dba", ""))
            if not dba:
                continue
            if _norm(name) == dba or all(t in dba for t in n_tokens):
                best = row
                break
            # partial match on first distinctive word + street match
            street_words = [w for w in _norm(r.get("addr", "")).split()[1:] if len(w) >= 3]
            row_street = _norm(row.get("street", ""))
            if n_tokens and n_tokens[0] in dba and any(sw in row_street for sw in street_words):
                best = row
                break
        if best and best.get("grade") in ("A", "B", "C"):
            r["grade"] = best["grade"]
            if best.get("grade_date"):
                r["grade_date"] = best["grade_date"][:10]
            ph = re.sub(r"\D+", "", best.get("phone") or "")
            if len(ph) == 10 and not r.get("phone"):
                r["phone"] = f"({ph[:3]}) {ph[3:6]}-{ph[6:]}"
            matched += 1
    print(f"[DOHMH] Matched {matched}/{len(entries)} locations with official NYC health grades.")


def _dist_m(lat1, lng1, lat2, lng2):
    ky = 110540.0
    kx = 111320.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat1 - lat2) * ky, (lng1 - lng2) * kx)


def fetch_osm_tags(data):
    """Query Overpass API in small batches around each restaurant's coordinates for OSM tags."""
    entries = list(_all_entries(data))
    print(f"[OSM] Querying Overpass for {len(entries)} locations...")
    # Group into chunks of 35 locations per Overpass query
    chunk_size = 10
    all_elements = []
    endpoints = [
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    ]
    for i in range(0, len(entries), chunk_size):
        chunk = entries[i:i + chunk_size]
        lines = []
        for _, r, _ in chunk:
            lat, lng = r["ll"]
            lines.append(f'node(around:45,{lat:.5f},{lng:.5f})["name"];')
        query = "[out:json][timeout:12];(\n" + "\n".join(lines) + "\n);out;"
        ok = False
        for ep in endpoints:
            try:
                resp = requests.post(ep, data={"data": query}, headers=UA, timeout=15)
                if resp.status_code == 200:
                    all_elements.extend(resp.json().get("elements", []))
                    ok = True
                    break
                print(f"[OSM] {ep} returned {resp.status_code} for chunk {i}", flush=True)
            except Exception as e:
                print(f"[OSM] {ep} error for chunk {i}: {e}", flush=True)
        if not ok:
            print(f"[OSM] skipping chunk {i}", flush=True)
        time.sleep(0.4)

    print(f"[OSM] Fetched {len(all_elements)} nearby OSM elements.")
    # Index elements with coordinates
    parsed = []
    for el in all_elements:
        tags = el.get("tags") or {}
        if not tags.get("name"):
            continue
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lng is None:
            continue
        parsed.append((lat, lng, _norm(tags["name"]), tags))

    matched = 0
    for _, r, name in entries:
        lat, lng = r["ll"]
        n_full = _norm(name)
        n_tokens = [t for t in n_full.split() if len(t) >= 3 and t not in ("the", "and", "bar", "nyc", "cafe", "restaurant")]
        if not n_tokens:
            n_tokens = n_full.split()
        best = None
        best_score = 9999.0
        for elat, elng, ename, tags in parsed:
            d = _dist_m(lat, lng, elat, elng)
            if d > 65:
                continue
            if ename == n_full:
                score = d - 100
            elif n_tokens and all(t in ename for t in n_tokens):
                score = d - 50
            elif n_tokens and n_tokens[0] in ename and d < 35:
                score = d
            else:
                continue
            if score < best_score:
                best_score = score
                best = tags
        if not best:
            continue
        matched += 1
        web = best.get("website") or best.get("contact:website") or ""
        if web and re.match(r"^https?://", web):
            r["website"] = web.strip()
        elif web and "." in web and " " not in web:
            r["website"] = "https://" + web.strip()
        if best.get("opening_hours") and len(best["opening_hours"]) <= 90:
            r["hours"] = best["opening_hours"].strip()
        ph = best.get("phone") or best.get("contact:phone") or ""
        if ph and not r.get("phone"):
            digits = re.sub(r"\D+", "", ph)
            if len(digits) == 11 and digits.startswith("1"):
                digits = digits[1:]
            if len(digits) == 10:
                r["phone"] = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
        tags_out = []
        if best.get("outdoor_seating") in ("yes", "terrace", "patio", "sidewalk", "garden"):
            tags_out.append("Outdoor seating")
        if best.get("diet:vegan") in ("yes", "only"):
            tags_out.append("Vegan-friendly" if best["diet:vegan"] == "yes" else "Vegan")
        elif best.get("diet:vegetarian") in ("yes", "only"):
            tags_out.append("Vegetarian-friendly" if best["diet:vegetarian"] == "yes" else "Vegetarian")
        if best.get("wheelchair") == "yes":
            tags_out.append("Wheelchair accessible")
        if best.get("reservation") in ("yes", "required", "recommended"):
            tags_out.append("Reservations" + (" required" if best["reservation"] == "required" else ""))
        if tags_out:
            r["tags"] = tags_out
        if best.get("wikipedia") and not r.get("wiki"):
            w = best["wikipedia"]
            if w.startswith("en:"):
                r["wiki"] = w[3:].strip()
    print(f"[OSM] Enriched {matched}/{len(entries)} locations from OpenStreetMap.")


def _first_sentence(text, max_len=165):
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        return ""
    # Split on sentence boundary (avoiding St., Mr., etc.)
    m = re.match(r"^(.{35,}?[.!?])(?:\s+[A-Z]|$)", text)
    s = m.group(1) if m else text
    if len(s) > max_len:
        s = s[:max_len - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return s


def discover_starred_wikis(data):
    """Find Wikipedia article titles for starred restaurants from Wikipedia's NYC Michelin-starred list."""
    url = "https://en.wikipedia.org/w/api.php"
    params = {
        "action": "parse",
        "page": "List_of_Michelin-starred_restaurants_in_New_York_City",
        "prop": "links",
        "format": "json",
    }
    try:
        resp = requests.get(url, params=params, headers=UA, timeout=15)
        resp.raise_for_status()
        links = resp.json().get("parse", {}).get("links", [])
    except Exception as e:
        print(f"[Wiki] Could not fetch starred list links: {e}")
        return
    # Map normalized link title -> real Wikipedia title (only existing ns=0 articles)
    by_norm = {}
    for lk in links:
        if lk.get("ns") == 0 and "exists" in lk:
            title = lk.get("*", "")
            base = re.sub(r"\s*\([^)]+\)$", "", title)
            by_norm[_norm(title)] = title
            by_norm.setdefault(_norm(base), title)
    matched = 0
    for sec in ("starred", "bib"):
        for r in data[sec]:
            if r.get("wiki"):
                continue
            n = _norm(r["name"])
            if n in by_norm:
                r["wiki"] = by_norm[n]
                matched += 1
    print(f"[Wiki] Discovered {matched} Wikipedia links for starred/bib restaurants.")


def fetch_wikipedia_summaries(data):
    """Fetch 1-sentence summaries from Wikipedia REST API (CC BY-SA) for places with a wiki title."""
    discover_starred_wikis(data)
    targets = []
    for sec in ("bib", "past", "starred", "famous"):
        for r in data[sec]:
            if r.get("wiki"):
                targets.append(r)
    print(f"[Wiki] Fetching summaries for {len(targets)} restaurants with Wikipedia pages...")
    ok = 0
    for r in targets:
        title = r["wiki"].replace(" ", "_")
        url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title, safe='')}"
        try:
            resp = requests.get(url, headers=UA, timeout=8)
            if resp.status_code != 200:
                continue
            js = resp.json()
            extract = js.get("extract") or ""
            # Sanity check: ensure it's actually about a restaurant/deli/bakery/bar/food spot
            if not re.search(r"restaurant|deli|bakery|pizzeria|steakhouse|diner|bar|tavern|cafe|café|eatery|dining|bistro|michelin|cuisine|noodle|hot dog|burger|appeti|food|chef|kitchen", extract, re.I):
                if r.get("wiki") and not r.get("readers"):
                    del r["wiki"]  # false positive link (e.g. "Daniel" -> Book of Daniel)
                continue
            blurb = _first_sentence(extract)
            if blurb and "<" not in blurb and "|" not in blurb:
                r["blurb"] = blurb
                ok += 1
        except Exception as e:
            print(f"[Wiki] {title} error: {e}")
        time.sleep(0.06)
    print(f"[Wiki] Added {ok} Wikipedia summaries.")


def fetch_wikidata_details(data):
    """Fetch official websites (P856) and founding years (P571) from Wikidata for places with Wikipedia articles."""
    wiki_entries = [r for sec in ("bib", "past", "starred", "famous") for r in data[sec] if r.get("wiki")]
    titles = [r["wiki"] for r in wiki_entries]
    qids = {}
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        try:
            resp = requests.get("https://en.wikipedia.org/w/api.php", params={
                "action": "query", "titles": "|".join(batch), "prop": "pageprops", "ppprop": "wikibase_item", "format": "json"
            }, headers=UA, timeout=15).json()
        except Exception as e:
            print(f"[Wikidata] title batch failed: {e}")
            continue
        norm = {x["from"]: x["to"] for x in resp.get("query", {}).get("normalized", [])}
        for p in resp.get("query", {}).get("pages", {}).values():
            qid = (p.get("pageprops") or {}).get("wikibase_item")
            if qid and p.get("title"):
                qids[p["title"]] = qid
                for fr, to in norm.items():
                    if to == p["title"]:
                        qids[fr] = qid
    qid_list = sorted(set(qids.values()))
    props = {}
    for i in range(0, len(qid_list), 50):
        batch = qid_list[i:i + 50]
        try:
            resp = requests.get("https://www.wikidata.org/w/api.php", params={
                "action": "wbgetentities", "ids": "|".join(batch), "props": "claims", "format": "json"
            }, headers=UA, timeout=15).json()
        except Exception as e:
            print(f"[Wikidata] entity batch failed: {e}")
            continue
        for qid, ent in resp.get("entities", {}).items():
            cl = ent.get("claims", {})
            info = {}
            if "P856" in cl:
                for c in cl["P856"]:
                    v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                    if isinstance(v, str) and v.startswith("http"):
                        info["website"] = v
                        break
            if "P571" in cl:
                for c in cl["P571"]:
                    t = (c.get("mainsnak", {}).get("datavalue", {}).get("value") or {}).get("time", "")
                    m = re.match(r"^[+-]?(\d{4})", t)
                    if m:
                        yr = int(m.group(1))
                        if 1700 <= yr <= 2026:
                            info["founded"] = yr
                            break
            props[qid] = info
    added_w, added_f = 0, 0
    for r in wiki_entries:
        qid = qids.get(r["wiki"]) or qids.get(r["wiki"].replace("_", " "))
        info = props.get(qid, {})
        if info.get("website") and not r.get("website"):
            r["website"] = info["website"]
            added_w += 1
        if info.get("founded"):
            r["founded"] = info["founded"]
            added_f += 1
    print(f"[Wikidata] Added {added_w} official websites and {added_f} founding years.")


def main():
    with open(MICHELIN_PATH, encoding="utf-8") as f:
        data = json.load(f)

    fetch_dohmh_grades(data)
    fetch_wikipedia_summaries(data)
    fetch_wikidata_details(data)

    # Clean out any accidental forbidden characters (< or |) tested by test_michelin.py
    for _, r, _ in _all_entries(data):
        for k in ("blurb", "hours", "website", "phone"):
            if k in r and isinstance(r[k], str):
                r[k] = r[k].replace("<", "").replace("|", "/").strip()
                if not r[k]:
                    del r[k]

    with open(MICHELIN_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("Saved enriched michelin.json!")


if __name__ == "__main__":
    main()
