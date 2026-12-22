"""Small copies of the strip's pictures, made the way the guides' cards already get theirs (carousel_images.py), for the demo page.
    python fetch_pics.py <page.html> <folder>"""
import json
import os
import re
import sys
import time
from html import unescape

sys.path.insert(0, os.getcwd())
import carousel_images as C  # noqa: E402

page, out = sys.argv[1:]
os.makedirs(out, exist_ok=True)
urls = list(dict.fromkeys(unescape(u) for u in re.findall(r'class="so-media[^>]*>.*?<img src="([^"]+)"', open(page, encoding="utf-8").read())))
got = {u: (C._name(u) if C._fetch(u, os.path.join(out, C._name(u)), time.time() + 60) else None) for u in urls}
json.dump(got, open(os.path.join(out, "pics.json"), "w"), indent=1)
print(json.dumps(got, indent=1))
