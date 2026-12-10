"""The one way our scripts query the OpenStreetMap Overpass API (overpass-api.de), politely.

Overpass is a free, volunteer-run service shared by everyone; it limits each IP by how long its
queries occupy the servers, and blocks IPs that keep pushing. Every script on this Mac (NYC's and
Boston's discover_venues.py, build_chi_venue_pins.py, sweep_neighbourhood.py) goes through query():

  * a stop switch: once Overpass says we're banned or forbids us (HTTP 403), STOP_FILE is written
    and no query runs again until a person deletes it after checking https://overpass-api.de/api/status
  * one query at a time across both repos (home_lock's "overpass" lock)
  * at least MIN_GAP seconds between queries and at most DAILY_CAP a day, counted across runs in
    LEDGER_FILE
  * the status page is read first: no query is sent unless it shows a free slot (it waits for the
    slot time it gives, up to MAX_SLOT_WAIT)
  * busy answers (429, 502, 503, 504, "at capacity", a timed-out query) back off: BACKOFF seconds,
    honouring Retry-After, at most len(BACKOFF) + 1 tries; never an instant second try
  * the declared [timeout:N] is capped at MAX_TIMEOUT, so a query can't hold a slot for minutes
  * a User-Agent naming the project and its site

query_tiled() splits a region-wide query into smaller boxes, sent one at a time under the same
rules, and merges the answers.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from home_lock import LOCK_DIR, site_lock  # noqa: E402

OVERPASS = "https://overpass-api.de/api/interpreter"
STATUS = "https://overpass-api.de/api/status"
USER_AGENT = "nyc-fun-events-venue-discovery/1.1 (+https://www.nycfunevents.com/)"
STOP_FILE = os.path.join(LOCK_DIR, "overpass.STOP")
LEDGER_FILE = os.path.join(LOCK_DIR, "overpass-ledger.json")

MIN_GAP = 60            # seconds between queries
DAILY_CAP = 25          # queries per rolling 24 hours, all scripts together
MAX_TIMEOUT = 120       # cap on a query's declared [timeout:N]
MAX_SLOT_WAIT = 600     # longest wait for a slot the status page promises
BACKOFF = (180, 600)    # waits after a busy answer; then give up
BUSY_CODES = {429, 502, 503, 504}
_BAN_RE = re.compile(r"\bbann(?:ed|ing)\b", re.I)
_BUSY_RE = re.compile(r"at capacity|too many requests|rate limit(?:ed| exceeded)|runtime error|timed out", re.I)


def _log(msg):
    print(f"[overpass] {msg}", file=sys.stderr, flush=True)


def stopped():
    """The stop notice, or None when queries may run."""
    try:
        with open(STOP_FILE, encoding="utf-8") as f:
            return f.read().strip() or "stopped"
    except OSError:
        return None


def _stop(reason):
    os.makedirs(LOCK_DIR, exist_ok=True)
    with open(STOP_FILE, "w", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M')} {reason}\n"
                f"No Overpass queries run until this file is deleted. Check {STATUS} first.\n")
    _log(f"STOPPED: {reason}. Wrote {STOP_FILE}; delete it by hand once Overpass is fine with us again.")


def _ledger():
    try:
        with open(LEDGER_FILE, encoding="utf-8") as f:
            return [float(t) for t in json.load(f)]
    except (OSError, ValueError, TypeError):
        return []


def _record(now):
    stamps = [t for t in _ledger() if now - t < 86400] + [now]
    os.makedirs(LOCK_DIR, exist_ok=True)
    with open(LEDGER_FILE, "w", encoding="utf-8") as f:
        json.dump(stamps, f)


def _cap_timeout(ql):
    return re.sub(r"\[timeout:(\d+)\]", lambda m: f"[timeout:{min(int(m.group(1)), MAX_TIMEOUT)}]", ql)


def _slot_wait(session):
    """Seconds to wait for a free slot (0 = one is free), or None when the status page says no or is unreadable."""
    try:
        r = session.get(STATUS, headers={"User-Agent": USER_AGENT}, timeout=30)
    except Exception as exc:  # noqa: BLE001
        _log(f"status page unreachable ({type(exc).__name__})")
        return None
    text = r.text or ""
    if _BAN_RE.search(text) or r.status_code == 403:
        _stop(f"status page says: {text.strip()[:200]}")
        return None
    if r.status_code != 200 or "slots available now" not in text and "Slot available after" not in text:
        _log(f"status page busy or unexpected (HTTP {r.status_code}): {text.strip()[:120]!r}")
        return None
    m = re.search(r"(\d+) slots? available now", text)
    if m and int(m.group(1)) > 0:
        return 0
    waits = [int(s) for s in re.findall(r"in (\d+) seconds", text)]
    return min(waits) + 5 if waits else None


def query(ql, session=None, sleep=time.sleep, clock=time.time):
    """The Overpass answer as JSON text, or None. Never raises for network trouble."""
    if stopped():
        _log(f"not querying: {stopped().splitlines()[0]}")
        return None
    import requests
    session = session or requests.Session()
    ql = _cap_timeout(ql)
    with site_lock("overpass"):
        for attempt in range(len(BACKOFF) + 1):
            if stopped():
                return None
            stamps = [t for t in _ledger() if clock() - t < 86400]
            if len(stamps) >= DAILY_CAP:
                _log(f"daily cap reached ({DAILY_CAP} queries in 24h); try again tomorrow")
                return None
            if stamps and clock() - max(stamps) < MIN_GAP:
                sleep(MIN_GAP - (clock() - max(stamps)))
            wait = _slot_wait(session)
            if wait and wait <= MAX_SLOT_WAIT:
                _log(f"waiting {wait}s for a free slot")
                sleep(wait)
            elif wait is None:
                if stopped() or attempt == len(BACKOFF):
                    break
                _log(f"no free slot; backing off {BACKOFF[attempt]}s")
                sleep(BACKOFF[attempt])
                continue
            _record(clock())
            try:
                r = session.post(OVERPASS, data={"data": ql}, headers={"User-Agent": USER_AGENT}, timeout=MAX_TIMEOUT + 30)
                code, text, retry_after = r.status_code, r.text or "", r.headers.get("Retry-After")
            except requests.exceptions.SSLError:
                code, text, retry_after = _curl(ql)
            except Exception as exc:  # noqa: BLE001 - a dropped connection counts as busy
                code, text, retry_after = 0, f"{type(exc).__name__}", None
            is_result = code == 200 and text.startswith("{") and '"elements"' in text[:4000]
            if code == 403 or (not is_result and _BAN_RE.search(text[:2000])):
                _stop(f"HTTP {code}: {text.strip()[:200]}")
                return None
            if is_result:
                remark = (json.loads(text).get("remark") or "") if '"remark"' in text[-2000:] else ""
                if not _BUSY_RE.search(remark):
                    return text
                _log(f"query gave a partial answer: {remark[:120]}")
            if attempt == len(BACKOFF):
                break
            delay = BACKOFF[attempt]
            if retry_after and retry_after.isdigit():
                delay = max(delay, int(retry_after))
            _log(f"busy answer (HTTP {code}); backing off {delay}s")
            sleep(delay)
    _log("giving up on this query for now")
    return None


def _curl(ql):
    """Some Pythons' SSL can't reach Overpass: the same single request through curl."""
    import subprocess
    try:
        out = subprocess.run(["curl", "-s", "-m", str(MAX_TIMEOUT + 30), "-A", USER_AGENT, "-w", "\n%{http_code}",
                              "--data-urlencode", f"data={ql}", OVERPASS], capture_output=True, text=True,
                             timeout=MAX_TIMEOUT + 60)
        body, _, code = out.stdout.rpartition("\n")
        return int(code or 0), body, None
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0, "curl failed", None


def tiles(bbox, rows=2, cols=2):
    """bbox "south,west,north,east" split into rows x cols smaller boxes (same format)."""
    s, w, n, e = (float(x) for x in str(bbox).split(","))
    dy, dx = (n - s) / rows, (e - w) / cols
    return [f"{s + i * dy:.4f},{w + j * dx:.4f},{s + (i + 1) * dy:.4f},{w + (j + 1) * dx:.4f}"
            for i in range(rows) for j in range(cols)]


def query_tiled(build, bbox, rows=2, cols=2, **kw):
    """build(box) -> Overpass QL for one box. Sends one query per box (each under query()'s rules)
    and returns the merged answer as JSON text, or None if any box failed (no partial caches)."""
    seen, elements = set(), []
    for box in tiles(bbox, rows, cols):
        text = query(build(box), **kw)
        if text is None:
            return None
        for el in json.loads(text).get("elements") or []:
            key = (el.get("type"), el.get("id"))
            if key not in seen:
                seen.add(key)
                elements.append(el)
    return json.dumps({"elements": elements})
