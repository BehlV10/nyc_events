"""Render the homepage from the saved sample (every listing from 5 PM on Saturday Dec 26, 2026) as if it were 5:30 PM that day.
    python prototype/split-map/build_page.py <repo folder> <out.html>
"""
import datetime as dt
import gzip
import json
import os
import sys
import time

repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
sys.path.insert(0, repo)
real = dt.datetime
NOW = real(2026, 12, 26, 17, 30, tzinfo=dt.timezone(dt.timedelta(hours=-5)))


class Frozen(real):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(NOW.timestamp(), tz)


import requests  # noqa: E402


def _offline(*a, **k):
    raise requests.ConnectionError("offline")


requests.Session.request = _offline
import template as T  # noqa: E402

for m in list(sys.modules.values()):
    if (getattr(m, "__file__", None) or "").startswith(repo) and getattr(m, "datetime", None) is real:
        m.datetime = Frozen
t = time.time()
with gzip.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample-dec26-evening.json.gz"), "rt", encoding="utf-8") as f:
    html = T.render_page(json.load(f))
with open(out, "w", encoding="utf-8") as f:
    f.write(html)
print(f"{out}: {len(html):,} characters in {time.time() - t:.1f}s")
