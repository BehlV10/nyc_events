"""Temporary: a small site from real listings, for the pictures. python sample.py <events.json> <out>"""
import json, os, re, shutil, sys
sys.path.insert(0, os.getcwd())
src, out = sys.argv[1:3]
WANT = re.compile(r"bowery ballroom|bell house|comedy cellar|smalls|nowadays|house of yes|elsewhere|film forum|ifc center|le poisson|village vanguard|"
                  r"blue note|barbes|union hall|littlefield|brooklyn museum|caveat|joe'?s pub|mezzrow|baby'?s all right|tiny cupboard|bossa nova|st\.? ann|"
                  r"symphony space|strand|bushwick|1123[17]|11221|1120[56]|11215|10012|10014", re.I)
data = json.load(open(src, encoding="utf-8"))
for v in data["venues"]:
    v["events"] = [e for e in v["events"] if WANT.search(f'{e.get("venue") or v.get("venue") or ""} {e.get("address") or ""}')]
data["venues"] = [v for v in data["venues"] if v["events"]]
print(len(data["venues"]), sum(len(v["events"]) for v in data["venues"]))
import event_pages as E, follow_pages as F, neighborhood_pages as N, template as T, venue_pages as V
SITE = "https://nycfunevents.com"
os.makedirs(out, exist_ok=True)
for f in ("banner.jpg", "favicon.svg", "favicon.ico"):
    shutil.copy(f, out)
r = T.render_page(data)
open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(r if isinstance(r, str) else r[0])
dated_all, _t, _o = T.group_by_date(data["venues"], include_film_only=True)
dated = [(d, k) for d, evs in dated_all if (k := [e for e in evs if not e.get("film_only")])]
venues = V.venue_index(dated_all); idx = E.event_page_index(dated)
E.tag_pages([e for _d, evs in dated for e in evs], idx)
hoods = N.neighborhood_index(dated)
V.write_venue_pages(out, venues, SITE); N.write_neighborhood_pages(out, hoods, SITE, idx); F.write_follow_pages(out, venues, hoods, SITE)
print(len(venues), "venues", len(hoods), "areas", sorted((len(v["events"]), s) for s, v in venues.items())[-25:])
