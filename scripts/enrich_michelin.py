#!/usr/bin/env python3
"""Enrich michelin.json with verified open-data fields (no proprietary review scraping):
- NYC DOHMH restaurant inspection grade (data.cityofnewyork.us, dataset 43nn-pn8j)
- Wikidata official website and founding year for places with a wiki article
- Wikipedia 1-sentence summary & article URL (CC BY-SA, REST API) for places with a wiki
  article (all famous spots + matched starred/bib restaurants).

Run manually when updating michelin.json; nothing is fetched at site build time.
"""
import json
import os
import re
import time
import unicodedata
from urllib.parse import quote

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MICHELIN_PATH = os.path.join(ROOT, "michelin.json")
UA = {"User-Agent": "nycfunevents.com/1.0 (https://nycfunevents.com; michelin enrichment)"}

SECTIONS = ("bib", "past", "starred", "past_starred", "famous")

_BORO_DOHMH = {
    "manhattan": "Manhattan",
    "brooklyn": "Brooklyn",
    "queens": "Queens",
    "bronx": "Bronx",
    "staten_island": "Staten Island",
}


_COMMON = {"the", "and", "bar", "nyc", "new", "york", "cafe", "restaurant"}


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()   # Jōji is JOJI in the city's data
    s = re.sub(r"['’`]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _addr_num(addr):
    m = re.match(r"^\s*([0-9]+(?:-[0-9]+)?[A-Za-z]?)\b", addr or "")
    return m.group(1).upper() if m else ""


_ORDINALS = {w: str(n) for n, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split(), 1)}
_STREET_WORDS = {"st": "street", "ave": "avenue", "av": "avenue", "e": "east", "w": "west", "n": "north", "s": "south",
                 "rd": "road", "pl": "place", "blvd": "boulevard", "ext": "extension"}


def _street(s):
    """A street name spelled one way: "East 7th Street" and "EAST    7 STREET" are both "east 7 street"."""
    words = _norm(s).split()
    out = []
    for i, w in enumerate(words):
        if w in ("st", "saint") and i < len(words) - 1:   # St. Marks Place, not Elizabeth St
            w = "saint"
        w = _ORDINALS.get(w, _STREET_WORDS.get(w, w))
        out.append(re.sub(r"^(\d+)(?:st|nd|rd|th)$", r"\1", w))
    return " ".join(out)


def _same_place(name, addr, row):
    """Is this inspection record the restaurant? The street has to match as well as the building number: 11 Madison
    Avenue isn't 11 Avenue of the Americas. Then the name, since a building can hold several restaurants."""
    if _street(re.sub(r"^\s*\S+\s+", "", addr or "")) != _street(row.get("street", "")):
        return False
    n, dba = _norm(name), _norm(row.get("dba", ""))
    if not dba:
        return False
    if n.replace(" ", "") == dba.replace(" ", ""):
        return True
    tokens = [t for t in n.split() if len(t) >= 3 and t not in _COMMON] or n.split()
    return tokens[0] in dba.split() or all(t in dba.split() for t in tokens)


def _all_entries(data):
    """Yield (section, dict_obj, parent_name) for every restaurant and branch in michelin.json."""
    for sec in SECTIONS:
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
            "$limit": 50000,
        }
        resp = requests.get(url, params=params, headers=UA, timeout=60)
        resp.raise_for_status()   # stop here: michelin.json is only written at the end, so nothing is lost
        rows = resp.json()
        for row in rows:
            key = (row.get("building", "").upper().strip(), row.get("boro", "").strip())
            by_bldg.setdefault(key, []).append(row)

    matched = 0
    for _, r, name in entries:
        for k in ("grade", "grade_date", "phone"):   # all three come from here: an old match mustn't outlive a new run
            r.pop(k, None)
        num = _addr_num(r.get("addr", ""))
        boro = _BORO_DOHMH.get(r.get("boro", ""), "")
        cands = by_bldg.get((num, boro), [])
        if not cands:
            continue
        best = next((row for row in cands if _same_place(name, r["addr"], row)), None)   # newest first
        if best and best.get("grade") in ("A", "B", "C"):
            r["grade"] = best["grade"]
            if best.get("grade_date"):
                r["grade_date"] = best["grade_date"][:10]
            ph = re.sub(r"\D+", "", best.get("phone") or "")
            if len(ph) == 10:
                r["phone"] = f"({ph[:3]}) {ph[3:6]}-{ph[6:]}"
            matched += 1
    print(f"[DOHMH] Matched {matched}/{len(entries)} locations with official NYC health grades.")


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
    for sec in ("starred", "past_starred", "bib", "past"):
        for r in data[sec]:
            if r.get("wiki"):
                continue
            n = _norm(r["name"])
            if n in by_norm:
                r["wiki"] = by_norm[n]
                matched += 1
    print(f"[Wiki] Discovered {matched} Wikipedia links for starred, bib and past restaurants.")


def fetch_wikipedia_summaries(data):
    """Fetch 1-sentence summaries from Wikipedia REST API (CC BY-SA) for places with a wiki title."""
    discover_starred_wikis(data)
    targets = []
    for sec in SECTIONS:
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
            blurb = "" if r.get("blurb") else _first_sentence(extract)   # the hand-written ones stay
            if blurb and "<" not in blurb and "|" not in blurb:
                r["blurb"] = blurb
                ok += 1
        except Exception as e:
            print(f"[Wiki] {title} error: {e}")
        time.sleep(0.06)
    print(f"[Wiki] Added {ok} Wikipedia summaries.")


def _gone(url):
    """Does the site say the page no longer exists? One that refuses scripts or is slow gets the benefit of the doubt."""
    try:
        return requests.get(url, headers=UA, timeout=15).status_code in (404, 410)
    except requests.RequestException as e:
        return "resolve" in str(e)   # the domain itself is gone


def fetch_wikidata_details(data):
    """Fetch official websites (P856) and founding years (P571) from Wikidata for places with Wikipedia articles."""
    wiki_entries = [r for sec in SECTIONS for r in data[sec] if r.get("wiki")]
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
        if info.get("website") and not r.get("website") and not _gone(info["website"]):
            r["website"] = info["website"]
            added_w += 1
        if info.get("founded"):
            r["founded"] = info["founded"]
            added_f += 1
    print(f"[Wikidata] Added {added_w} official websites and {added_f} founding years.")


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Enrich michelin.json with NYC DOHMH grades, Wikipedia blurbs, and Wikidata links.")
    parser.add_argument("--dohmh-only", action="store_true", help="Only refresh NYC DOHMH health grades and phone numbers.")
    args = parser.parse_args(argv)

    with open(MICHELIN_PATH, encoding="utf-8") as f:
        data = json.load(f)

    fetch_dohmh_grades(data)
    if not args.dohmh_only:
        fetch_wikipedia_summaries(data)
        fetch_wikidata_details(data)

    # Clean out any accidental forbidden characters (< or |) tested by test_michelin.py
    for _, r, _ in _all_entries(data):
        for k in ("blurb", "website", "phone"):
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
