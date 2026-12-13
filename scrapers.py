"""NYC Events — venue scrapers and data definitions."""

import base64
import collections
import html
import json
import os
import re
import ssl
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from urllib.parse import parse_qs, parse_qsl, quote, quote_plus, unquote, urlencode, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo
import warnings

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

import notion_desk
import nyc_geo
import travel_notes
import venues_geo

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

CACHE_SECONDS = 15 * 60
EASTERN = ZoneInfo("America/New_York")
HORIZON_DAYS = 35

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "venues")
os.makedirs(CACHE_DIR, exist_ok=True)

DEFAULT_VENUE_TTL = 3 * 3600    # 3 hours for standard venue feeds
FAST_VENUE_TTL = 1 * 3600       # 1 hour for high-turnover feeds (Ticketmaster, SeatGeek, RA, Dice, DoNYC)
SLOW_VENUE_TTL = 12 * 3600      # 12 hours for evergreen/slow feeds (NYC Parks XML, Trivia, Bookstores)
POSH_TTL = 0                    # CI reads the committed posh_snapshot.json (cheap, always fresh); the Mac job paces the API
EVENTBRITE_TTL = 6 * 3600       # 6 hours for Eventbrite feeds to prevent Cloudflare bot blocking
# The scrape runs twice a day, so every source that is past its TTL refreshes each run.
# Throttle-sensitive hosts don't burst: their live fetches run on their own slow lanes
# (see _LANES) alongside the main pool, and the run is allowed to take ~20 minutes.
# Eventbrite search pages are the exception: they 429 after ~30 quick loads and 405 from CI
# runners, so only a few refresh per run (stalest first) and the rest serve their cached copy.
EVENTBRITE_PER_RUN = 24
EVENTBRITE_SEARCH_GAP = 20.0     # seconds between search sources (and 5s between their pages)
# Organizer/venue JSON feeds (scrape_eventbrite_organizer): all due sources, one request at a
# time, EVENTBRITE_API_GAP seconds apart.
EVENTBRITE_API_PER_RUN = None
EVENTBRITE_API_GAP = 2.0
EVENTBRITE_API_HOST = "eventbrite.com/api/v3/"
MEETUP_PER_RUN = None            # all due; 3 at a time with a pause (all 230 at 6-wide drew 503s)
MEETUP_LANE_THREADS = 3
MEETUP_GAP = 1.5
MEETUP_TTL = 6 * 3600


def _is_within_horizon(e, max_days=HORIZON_DAYS):
    """Check if event start date is between today and max_days ahead."""
    raw = e.get("date")
    if not raw:
        return True
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(EASTERN)
        today = datetime.now(EASTERN).date()
        max_date = today + timedelta(days=max_days)
        return today <= dt.date() <= max_date
    except Exception:
        return True


def _get_venue_ttl(vname, v=None):
    low = (vname or "").lower()
    url = (v.get("url") if isinstance(v, dict) else "") or ""
    if "eventbrite.com" in url or "eventbrite" in low:
        return EVENTBRITE_TTL
    if "meetup.com" in url:
        return MEETUP_TTL
    if "posh.vip" in url:
        return POSH_TTL
    if isinstance(v, dict) and v.get("scraper") is scrape_donyc_calendar:
        return DEFAULT_VENUE_TTL  # ~300 page loads; hourly would hammer DoNYC
    if any(k in low for k in ["ticketmaster", "seatgeek", "resident advisor", "dice.fm", "donyc", "the skint", "secret nyc", "greenpointers", "flop house", "sesh comedy", "luma"]):
        return FAST_VENUE_TTL
    if any(k in low for k in ["parks", "trivia", "library", "flea", "greenmarket"]):
        return SLOW_VENUE_TTL
    return DEFAULT_VENUE_TTL


def _venue_cache_path(vname):
    slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", vname).strip("_").lower()
    return os.path.join(CACHE_DIR, f"{slug}.json")


def _source_fingerprint(v):
    """Identifies what produced a cache entry, so changing a source's URL or scraper
    in place doesn't keep serving (or falling back to) the old source's events."""
    if not isinstance(v, dict):
        return None
    fn = v.get("scraper")
    kw = v.get("kwargs")
    return f"{v.get('url')}|{getattr(fn, '__name__', fn)}" + (f"|{json.dumps(kw, sort_keys=True)}" if kw else "")


@lru_cache(maxsize=None)
def _code_hash(fn):
    """Hash of a scraper function's source."""
    import hashlib
    import inspect
    try:
        code = inspect.getsource(fn)
    except (OSError, TypeError):
        code = getattr(fn, "__name__", str(fn))
    return hashlib.sha1(code.encode("utf-8")).hexdigest()[:12]


def _source_code(v):
    """A fresh cache entry from different scraper code is ignored, so a scraper fix shows up on
    the next deploy instead of after the TTL. Separate from _source_fingerprint because the
    network-error fallback should still use it: same source, just older code."""
    return _code_hash(v["scraper"]) if isinstance(v, dict) and v.get("scraper") else None


def _load_venue_cache(vname, max_age=None, src=None, code=None):
    path = _venue_cache_path(vname)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        # Entries written before fingerprints existed have no "src"; accept those so a deploy
        # doesn't invalidate every cache at once (and stampede rate-limited hosts).
        if src and cached.get("src") and cached["src"] != src:
            return None
        if code and cached.get("code") != code:
            return None
        if max_age is not None:
            age = time.time() - cached.get("ts", 0)
            if age > max_age:
                return None
        # Upgrade any legacy cached events that still point to donyc.com
        for ev in cached.get("events", []):
            u = ev.get("url") or ""
            if "donyc.com" in u:
                t = ev.get("ticket_url")
                if t and "donyc.com" not in t:
                    ev["url"] = t
                else:
                    v_str = ev.get("venue") or vname or ""
                    q_str = f"{ev.get('name', '')} {v_str} NYC".strip()
                    ev["url"] = f"https://www.google.com/search?q={quote_plus(q_str)}"
        return cached
    except Exception:
        return None


def _save_venue_cache(vname, events, duration=0.0, src=None, code=None):
    path = _venue_cache_path(vname)
    try:
        payload = {"ts": time.time(), "venue": vname, "duration": duration, "events": events}
        if src:
            payload["src"] = src
        if code:
            payload["code"] = code
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception:
        pass

UA_SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)
UA_CHROME = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
UA_CURL = "curl/8.4.0"

_HS_CERTIFI = "/opt/homebrew/var/hs-certifi/cacert.pem"


def _make_session():
    ca = _HS_CERTIFI if os.path.exists(_HS_CERTIFI) else True
    ctx = ssl.create_default_context(cafile=ca if isinstance(ca, str) else None)
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT

    class _Adapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            kwargs["ssl_context"] = ctx
            super().init_poolmanager(*args, **kwargs)

    s = _PoliteSession()
    s.mount("https://", _Adapter())
    s.hooks["response"].append(_default_utf8)
    return s


def _default_utf8(resp, *args, **kwargs):
    """requests falls back to ISO-8859-1 for text/* responses with no charset, which turned
    UTF-8 titles into mojibake ("Dvo\u0158\u00e1k" -> "Dvo\u00c5\u0098\u00c3\u00a1k"). Browsers effectively assume
    UTF-8 there, and so do we."""
    ctype = (resp.headers.get("content-type") or "").lower()
    if "charset" not in ctype and (resp.encoding or "").lower() in ("iso-8859-1", "latin-1", ""):
        if not ctype or any(t in ctype for t in ("html", "xml", "json", "text", "javascript", "calendar")):
            resp.encoding = "utf-8"
    return resp


# --- Polite crawling ------------------------------------------------------------------------
# A run sends thousands of requests to hundreds of sites. Every request goes through _SESSION and
# this gate, so no site sees a burst, whichever scraper or thread pool is asking: at most two
# requests in flight per site with a pause between them. A 429 ("slow down") or 5xx gets one
# retry after a pause; a site that refuses us (403, or 429 again) isn't asked again for the rest
# of the run, and its sources keep their last good data.
HOST_POLICY_DEFAULT = (2, 0.5)  # (max requests in flight, min seconds between request starts)
HOST_POLICY = {
    "eventbrite.com": (1, 1.0),   # the API lane is slower still (EVENTBRITE_API_GAP)
    "meetup.com": (2, 1.0),       # ~1,000 pages a run, ~17 min at this pace; 6 at a time drew 503s
    "partiful.com": (1, 1.0),
    "dice.fm": (2, 1.0),
    "allevents.in": (1, 1.5),     # answered 429 at two every half second
    "donyc.com": (2, 0.5),
    "nycgovparks.org": (1, 1.0),  # its WAF answers rapid crawls with an empty 202
    "danceus.org": (1, 1.0),      # one page per event for start times (_enrich_event_times)
    "feverup.com": (1, 1.0),      # one plan page per listing for the real venue (scrape_fever)
    "posh.vip": (1, 4.0),         # ~90 explore-API pages a run, one at a time (~6 min): stay well under any flagging
}
RETRY_STATUSES = {429, 502, 503, 504}
MAX_RETRY_WAIT = 30
OVERLOADED_AFTER = 3  # 5xx answers (after retrying) before we leave a site alone for the run


class SiteRefused(requests.RequestException):
    """A site refused us earlier this run (403/429), so we don't ask it again."""


def _host_of(url):
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _host_policy(host):
    for domain, policy in HOST_POLICY.items():
        if host == domain or host.endswith("." + domain):
            return policy
    return HOST_POLICY_DEFAULT


class _HostGate:
    """Per-site concurrency and spacing, plus the sites that refused us this run."""

    def __init__(self):
        self._lock = threading.Lock()
        self._slots = {}
        self._next_start = {}
        self._overloads = {}
        self.refused = {}

    def reset(self):
        with self._lock:
            self.refused.clear()
            self._overloads.clear()

    def acquire(self, host):
        in_flight, gap = _host_policy(host)
        with self._lock:
            slot = self._slots.setdefault(host, threading.BoundedSemaphore(in_flight))
        slot.acquire()
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_start.get(host, 0.0))
            self._next_start[host] = start + gap
        if start > now:
            time.sleep(start - now)

    def release(self, host):
        self._slots[host].release()

    def refuse(self, host, reason):
        with self._lock:
            self.refused.setdefault(host, reason)

    def overloaded(self, host):
        with self._lock:
            self._overloads[host] = self._overloads.get(host, 0) + 1
            if self._overloads[host] >= OVERLOADED_AFTER:
                self.refused.setdefault(host, "overloaded")


HOST_GATE = _HostGate()

# Soft deadline for the post-scrape enrichment passes (a time.monotonic() value, or None). Set by
# get_all_events(); each pass checks it before starting another fetch and then applies what it has,
# so its thread ends on its own instead of being abandoned while it still edits the results.
_RUN_DEADLINE = None


def _past_run_deadline():
    return _RUN_DEADLINE is not None and time.monotonic() >= _RUN_DEADLINE


def _retry_after_secs(resp):
    raw = (resp.headers or {}).get("Retry-After", "")
    if raw.strip().isdigit():
        return min(int(raw), MAX_RETRY_WAIT)
    try:
        when = parsedate_to_datetime(raw)
        return max(0, min((when - datetime.now(timezone.utc)).total_seconds(), MAX_RETRY_WAIT))
    except (TypeError, ValueError):
        return 5


class _PoliteSession(requests.Session):
    def request(self, method, url, *args, **kwargs):
        host = _host_of(url)
        if host in HOST_GATE.refused:
            raise SiteRefused(f"{host} refused us earlier this run ({HOST_GATE.refused[host]})")
        for attempt in (1, 2):
            HOST_GATE.acquire(host)
            try:
                resp = super().request(method, url, *args, **kwargs)
            except (requests.exceptions.ConnectionError, requests.exceptions.ReadTimeout):
                if attempt == 1 and str(method).upper() == "GET":
                    time.sleep(2)
                    continue
                raise
            finally:
                HOST_GATE.release(host)
            status = resp.status_code
            if status in RETRY_STATUSES and attempt == 1:
                resp.close()
                time.sleep(_retry_after_secs(resp))
                continue
            if status in (403, 429):
                HOST_GATE.refuse(host, str(status))
            elif status in RETRY_STATUSES:
                HOST_GATE.overloaded(host)
            return resp
        return resp


_SESSION = _make_session()


class FetchDeadlineExceeded(requests.exceptions.Timeout):
    """The whole download took longer than its wall-clock budget."""


def fetch_text(url, headers=None, timeout=15, max_seconds=30, max_bytes=8_000_000):
    """GET a page with a hard wall-clock deadline and return (status_code, text).

    requests' `timeout` bounds each socket read, not the whole download, so a throttling
    server that trickles a few bytes at a time can hold a thread forever (this froze full
    scrapes once Eventbrite started rate-limiting). Streaming with a total deadline caps it.
    """
    started = time.monotonic()
    resp = _SESSION.get(url, headers=headers or {}, timeout=(min(timeout, 10), timeout), stream=True)
    if not isinstance(resp, requests.Response):
        # Already-buffered duck-typed response (test doubles); nothing to stream.
        resp.raise_for_status()
        return resp.status_code, resp.text
    with resp:
        resp.raise_for_status()
        chunks, size = [], 0
        for chunk in resp.iter_content(chunk_size=65536):
            chunks.append(chunk)
            size += len(chunk)
            if time.monotonic() - started > max_seconds:
                raise FetchDeadlineExceeded(f"{url} took over {max_seconds}s")
            if size > max_bytes:
                break
        encoding = resp.encoding or resp.apparent_encoding or "utf-8"
        return resp.status_code, b"".join(chunks).decode(encoding, errors="replace")


def fetch_soup(url, ua=UA_CHROME, timeout=15):
    _status, text = fetch_text(
        url,
        headers={
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=timeout,
    )
    return BeautifulSoup(text, "html.parser")


# "Free" means admission, not "stress-free", "gluten-free", "feel free" or a band called "Dogs Run Free".
_FREE_RE = re.compile(
    r"(?<![\w-])(?<!stress )(?<!gluten )(?<!sugar )(?<!dairy )(?<!alcohol )(?<!care )(?<!cruelty )(?<!fragrance )"
    r"(?<!feel )(?<!run )(?<!runs )(?<!born )"
    r"(?:free|no cover|complimentary)\b(?!\s*(?:week|zone|spirit|style|flow|form|hold))",
    re.I,
)


def mentions_free(text):
    """True when text says getting in is free ("Free show", "no cover"), not "Freebo" or "gluten-free"."""
    return bool(_FREE_RE.search(text or ""))


# A dollar amount that is the price of getting in ("$10 cover", "Tickets: $15", "$5 Tickets",
# "$10 CASH OR VENMO", "$15.00 + fee"), not a prize, a menu price or a fundraising total.
# One amount or a run of them: "$15", "$40 & $30", "$20 - $30", "$10/$15".
_PRICE_GROUP = r"\$\s?\d{1,3}(?:\.\d{2})?(?!(?:\d|,\d))(?:\s*(?:&|/|-|–|or|and)\s*\$?\s?\d{1,3}(?:\.\d{2})?(?!(?:\d|,\d)))*"
_ADMISSION_PRICE_RE = re.compile(
    r"(" + _PRICE_GROUP + r")(?=\s+to (?:enter|attend|play|join|register)\b|[^.!?\n$]{0,20}?(?<!\w)(?:cover|tickets?|"
    r"admission|entry|entrance|at the door|doors?|cash|venmo|zelle|\+\s*fees?|fees?|in advance|advance|adv|per person|per guest)\b)"
    r"|(?<!\w)(?:cover(?: charge)?|tickets?|admission|entry|entrance|cost(?: to (?:attend|participate|enter|join))?|price|paid event)\b[^.!?\n$\d]{0,18}(" + _PRICE_GROUP + r")",
    re.I,
)


def admission_price(text):
    """'$10 CASH ONLY cover' -> '$10'; 'Tickets $15 adv / $20 door' -> '$15–$20'; None if no admission price."""
    amounts = sorted({float(a) for m in _ADMISSION_PRICE_RE.finditer(text or "")
                      for a in re.findall(r"\d{1,3}(?:\.\d{2})?", m.group(1) or m.group(2))} - {0.0})
    if not amounts:
        return None
    fmt = lambda v: f"${v:g}" if v == int(v) else f"${v:.2f}"
    return fmt(amounts[0]) if len(amounts) == 1 else f"{fmt(amounts[0])}–{fmt(amounts[-1])}"


def _format_price_range(lo, hi, curr="USD"):
    sym = "$" if curr in ("USD", "$", None) else f"{curr} "
    def _fmt(val):
        if val is None:
            return None
        # Cents stay two digits ("55.20", not "55.2"); whole dollars drop them ("55").
        s = f"{float(val):.2f}"
        return s[:-3] if s.endswith(".00") else s
    lo_s = _fmt(lo)
    hi_s = _fmt(hi)
    if lo_s is None and hi_s is None:
        return None
    if lo_s is None:
        return f"{sym}{hi_s}"
    if hi_s is None or lo_s == hi_s:
        return f"{sym}{lo_s}"
    return f"{sym}{lo_s}–{hi_s}"


BROADWAY_THEATRES = {
    "broadhurst", "gershwin", "minskoff", "amsterdam theatre", "new amsterdam",
    "winter garden", "richard rodgers", "al hirschfeld", "st. james theatre",
    "st james theatre", "walter kerr", "neil simon", "august wilson",
    "lyric theatre", "marquis theatre", "imperial theatre", "shubert theatre",
    "music box theatre", "belasco theatre", "eugene o'neill", "booth theatre",
    "schoenfeld", "bernard b. jacobs", "barrymore theatre", "ethel barrymore",
    "broadway theatre", "lunt-fontanne", "new world stages", "vivian beaumont",
    "mitzi e. newhouse", "hudson theatre", "samuel j. friedman", "todd haimes",
    "studio 54", "stephen sondheim", "nederlander theatre", "john golden theatre",
    "lyceum theatre", "majestic theatre", "ambassador theatre", "circle in the square",
    "longacre theatre", "st. ann's warehouse", "lucille lortel", "minetta lane",
    "cherry lane theatre", "daryl roth", "astor place theatre", "orpheum theatre",
    "westside theatre", "playwrights horizons", "signature theatre", "atlantic theater",
    "classic stage", "soho rep", "irish rep", "second stage", "manhattan theatre club",
    "lincoln center theater", "new york city center", "city center",
    "james earl jones", "james earl jones theatre", "cort theatre",
    "lena horne", "lena horne theatre", "brooks atkinson",
    "helen hayes", "hayes theater", "helen hayes theatre",
    "palace theatre", "the palace theatre"
}

COMEDY_VENUES = {
    "comedy cellar", "the stand", "gotham comedy", "broadway comedy", "eastville comedy",
    "greenwich village comedy", "grisly pear", "st. marks comedy", "stand up ny", "west side comedy", "stand west", "brooklyn improv", "greenpoint comedy", "bushwick comedy", "comedy village", "tight pants comedy",
    "new york comedy club", "magnet theater", "the pit", "peoples improv theater",
    "caveat", "flop house comedy", "brooklyn comedy collective", "tiny cupboard"
}

CINEMA_VENUES = (
    "film society of lincoln center", "film at lincoln center", "walter reade theater",
    "film forum", "ifc center", "metrograph", "nitehawk cinema", "alamo drafthouse",
    "angelika film center", "paris theater", "quad cinema", "cinema village",
    "roxy cinema", "anthology film archives", "bam rose cinemas", "cinemart", "syndicated bar theater",
    "kew gardens cinemas", "williamsburg cinemas", "cobble hill cinemas", "village east",
)

CATEGORY_KEYWORDS = [
    ("theater",   [r"\b(theater|theatre|musical|the musical|broadway|off-broadway|playwright|stage play|cabaret|drama|drag show|drag queen|drag cabaret|drag brunch|burlesque|curtain call|cats: the jellicle ball|hamilton|hadestown|moulin rouge|aladdin|lion king|the outsiders|great gatsby|buena vista social club|stereophonic|sunset boulevard|book of mormon|little shop of horrors|maybe happy ending|operation mincemeat|swept away|death becomes her|sweeney todd|into the woods|west side story|mamma mia|les miserables|phantom of the opera|rent|funny girl|waitress|kinky boots|dear evan hansen|in the heights|spring awakening|titanique|play that goes wrong|cursed child|water for elephants|illinoise|suffs|our town|romeo and juliet|mcneal|yellow face|left on tenth|hills of california|cult of love|gypsy|amaze)\b"]),
    ("comedy",    [r"\b(comedy|stand-?up|improv|open mic comedy|comic|roast|laugh)\b"]),
    ("clubbing",  [r"\b(dj|rave|techno|house music|edm|club night|dance party|nightclub|party|afters|guestlist|free guestlist|rooftop party|clubbing|nightlife)\b"]),
    ("dance",     [r"\b(salsa|bachata|tango|swing dance|swing dancing|lindy hop|lindy|contra dance|ballroom|dance class|social dance|milonga|cumbia)\b"]),
    ("music",     [r"\b(concert|band|orchestra|jazz|symphony|quartet|choir|acoustic|live music|dj set|indie rock|punk|metal|folk|hip-hop|r&b|brass band|honky-tonk|bar concert|live band)\b"]),
    ("film",      [r"\b(screening|film|movie|cinema|documentary|35mm|q&a screening|indie film)\b"]),
    ("art",       [r"\b(exhibit|gallery|museum|reception|sculpture|painting|open studios?|installation)\b"]),
    ("books",     [r"\b(book launch|author talk|poetry|reading|bookstore|book signing|literary)\b"]),
    ("food",      [r"\b(tasting|wine dinner|beer release|food tour|brewery|pop-up dinner|pairing|culinary)\b"]),
    ("outdoors",  [r"\b(hikes?|hiking|walking tour|nature walk|birding|bird walk|trail|kayak(ing)?|paddl(e|ing)|park tour|outdoor|camping|foraging|stargazing)\b"]),
    ("sports",    [r"\b(yankees|mets|knicks|nets|rangers|islanders|liberty|soccer|5k|10k|half marathon|marathon|hockey|basketball|"
                   r"run club|running club|group run|social run|long run|track night|runners|yoga|pilates|bootcamp|hiit|"
                   r"(rock |indoor )?climbing|bouldering|pickleball|volleyball|kickball|softball|cycling|bike ride|group ride|"
                   r"roller skat\w*|ice skating|skate night|fitness class|workout)\b"]),
    ("gaming",    [r"\b(board games?|trivia|arcade|esports|chess|magic the gathering|d&d|tabletop|video game|smash bros|gaming tournament|smash ultimate|melee|lan|pinball|shuffleboard|billiards|ping-?pong|backgammon|mahjong|loter[ií]a|bingo)\b"]),
    ("community", [r"\b(talk|lecture|panel|discussion|networking|farmers market|flea market|artisan market|expo|festival|parade|sample sale|fashion|symposium|speed-dating|skip the small talk|tech|ai|hackathon|startup|pitch|coworking|founder|mixer)\b"]),
]

CATEGORY_BUCKETS = [
    ("Music & nightlife",  ["music", "clubbing", "dance"]),
    ("Arts & culture",     ["film", "art", "books", "comedy", "talks"]),
    ("Outdoors & active",  ["outdoors", "sports"]),
    ("Social & community", ["community", "food", "gaming", "other"]),
    ("Theater",            ["theater"]),
    ("Dance Classes",      ["dance class"]),
    ("Classes & Services", ["services"]),
    ("Markets & Festivals", ["markets"]),
    ("Kids & Family",      ["family", "kids"]),
    ("Deals & Specials",   ["deals"]),
    ("Tech & Startups",    ["tech"]),
    ("Boat Parties & Cruises", ["cruises"]),
    ("Ticketed Experiences", ["experiences"]),
]

CATEGORY_STYLES = {
    "music":     ("#7aa2f7", "♪"),
    "comedy":    ("#bb9af7", "ツ"),
    "clubbing":  ("#f7768e", "⚡"),
    "dance":     ("#ff7ab2", "💃"),
    "dance class": ("#d08fb0", "🩰"),
    "theater":   ("#e0af68", "🎭"),
    "film":      ("#7dcfff", "🎬"),
    "art":       ("#ffd866", "✦"),
    "books":     ("#9ece6a", "📖"),
    "food":      ("#ff9e64", "🍴"),
    "outdoors":  ("#73daca", "🌿"),
    "sports":    ("#2ac3de", "⚽"),
    "gaming":    ("#b4f9f8", "🎲"),
    "community": ("#c0caf5", "👥"),
    "talks":     ("#a9b1d6", "🎤"),
    "services":  ("#8fa1b3", "🛠"),
    "family":    ("#ffb8d1", "✦"),
    "deals":     ("#c678dd", "🏷"),
    "markets":   ("#e0a458", "🎪"),
    "tech":      ("#73daca", "⌨"),
    "cruises":   ("#f7768e", "🚢"),
    "experiences": ("#a78bfa", "🎟"),
    "other":     ("#6b7280", "·"),
}


# Markets, fairs & festivals: flea and night markets, farmers markets, holiday markets and
# bazaars, craft/vintage/artisan fairs, street festivals and food fests. Matched on the title.
MARKET_FESTIVAL_RE = re.compile(
    r"(?i)\b(?:flea(?:\s+market)?|night\s+market|farmers'?\s*market|greenmarket|smorgasburg|open[- ]air\s+(?:produce\s+)?market|produce\s+market|"
    r"(?:holiday|christmas|winter|spring|summer|fall|autumn|harvest|artisan|craft|crafts|makers?|maker's|vintage|antiques?|"
    r"pop[- ]?up|open|art|artists'?|record|book|zine|plant|night|street|asian|thai|vietnamese|latin|caribbean|"
    r"local|indie|handmade|community|sunday|saturday)\s+(?:market|bazaar|fair|faire|village|festival|fest)s?|"
    r"(?:craft|antiques?|vintage|record|plant|flower)\s+shows?|"  # not "art show": that's a gallery show
    r"bazaar|street\s+(?:fair|festival|party)|block\s+party|renaissance\s+faire?|"
    r"(?:food|beer|wine|cider|taco|dumpling|chili|oyster|lobster|pie|cheese|chocolate|halal|vegan|ramen|bbq|"
    r"lantern|lights?|moon|dragon\s+boat|harvest|heritage|cultural|music|arts?|folk|fall|autumn|winter|spring|summer|"
    r"holiday|oktober|octoberfest|sukkot|diwali|lunar\s+new\s+year|loy\s+krathong)\s*(?:fest(?:ival)?)|"
    r"festival|oktoberfest|swap\s+meet|yard\s+sale|craft\s+show|makers?\s+mart|"
    r"winter\s+village|holiday\s+(?:stroll|pop[- ]?up(?!\s*bar))|tree\s+lighting)\b")
# Fairs that aren't a day out: job fairs, college fairs, resource fairs.
NOT_MARKET_FESTIVAL_RE = re.compile(
    r"(?i)\b(?:job|career|college|resource|health|hiring|grad(?:uate)?|graduate school|internship|volunteer|stem|steam|"
    r"benefits?|employment|recruit(?:ing|ment)|housing|financial aid|study abroad|science|vendor application|"
    r"call for (?:vendors|artists)|vendor sign[- ]?up)\s+(?:fairs?|expos?|markets?|festivals?)\b|"
    r"\bfilm\s+fest|\bfestival\s+(?:of\s+)?(?:films?|shorts)\b|"
    r"\bcall for (?:vendors|artists|makers|artisans)\b|\bvendor (?:applications?|registration|sign[- ]?ups?)\b")
# Categories a market/festival title may replace (a jazz or film festival stays music/film).
_MARKET_OVERRIDABLE = {"community", "other", "food", "art", "arts", "outdoors"}


# A music venue's own listing whose title happens to contain another category's keyword: "Book
# Club" is a band, "Hollow Harvest" a benefit show. If the description says it's music, it stays
# music. Categories music venues really host (trivia, comedy, dance nights) are left alone.
_MUSIC_EVIDENCE_RE = re.compile(
    r"\b(bands?|live music|concert|gig|singer|songwriter|album|ep release|record release|"
    r"jazz|folk|blues|bluegrass|americana|rock|punk|indie|soul|funk|reggae|hip[- ]hop|"
    r"acoustic|quartet|trio|quintet|ensemble|lineup|headlin\w*|opener|tour)\b",
    re.IGNORECASE,
)
_MUSIC_VENUE_OVERRIDABLE = {"books", "outdoors", "food", "community", "art", "other"}


def keep_music_venue_category(cat, source_cat, description):
    """cat, unless the source is a music venue and the description says this is music."""
    if source_cat == "music" and cat in _MUSIC_VENUE_OVERRIDABLE and _MUSIC_EVIDENCE_RE.search(description or ""):
        return "music"
    return cat


# Concert feeds: their "festivals" are concerts, or a band's name ("All Ohio Balloon Festival").
_NOT_MARKET_SOURCES = ("songkick", "seatgeek", "ticketmaster", "dice.fm", "resident advisor", "smoke jazz")


def is_market_or_festival(name, source=None):
    name = name or ""
    if (source or "").lower().startswith(_NOT_MARKET_SOURCES):
        return False
    return bool(MARKET_FESTIVAL_RE.search(name)) and not NOT_MARKET_FESTIVAL_RE.search(name)


def category_bucket(cat):
    for bucket_name, members in CATEGORY_BUCKETS:
        if cat in members:
            return bucket_name
    return "Social & community"


MUSIC_GENRES = {
    "rock_indie": {
        "id": "rock_indie",
        "label": "Rock & Indie",
        "icon": "🎸",
        "color": "#ff708d",
    },
    "folk_trad": {
        "id": "folk_trad",
        "label": "Folk & Trad",
        "icon": "🪕",
        "color": "#9ece6a",
    },
    "jazz_blues": {
        "id": "jazz_blues",
        "label": "Jazz & Blues",
        "icon": "🎷",
        "color": "#f29e4c",
    },
    "electronic": {
        "id": "electronic",
        "label": "Electronic & Club",
        "icon": "🎛",
        "color": "#bb9af7",
    },
    "classical": {
        "id": "classical",
        "label": "Classical",
        "icon": "🎻",
        "color": "#7aa2f7",
    },
    "hiphop_rnb": {
        "id": "hiphop_rnb",
        "label": "Hip-Hop & R&B",
        "icon": "🎤",
        "color": "#f0a07a",
    },
    "latin_global": {
        "id": "latin_global",
        "label": "Latin & Global",
        "icon": "🪇",
        "color": "#ffb8d1",
    },
    "pop": {
        "id": "pop",
        "label": "Pop",
        "icon": "✨",
        "color": "#ffd866",
    },
}

def map_native_genre(name):
    """Maps raw external genre strings (e.g. from Ticketmaster or SeatGeek) into our standard MUSIC_GENRES."""
    if not name or not isinstance(name, str):
        return None
    s = name.strip().lower()
    if s in ("undefined", "other", "music", "concert"):
        return None
    if any(k in s for k in ["classical", "orchestr", "symphon", "opera", "chamber"]):
        return "classical"
    if any(k in s for k in ["jazz", "blues"]):
        return "jazz_blues"
    if any(k in s for k in ["folk", "country", "americana", "bluegrass", "celtic", "irish", "traditional", "acoustic"]):
        return "folk_trad"
    if any(k in s for k in ["dance", "electronic", "edm", "house", "techno", "club", "trance", "drum & bass", "dubstep", "synth"]):
        return "electronic"
    if any(k in s for k in ["hip-hop", "hip hop", "rap", "r&b", "rhythm and blues", "urban", "soul", "trap"]):
        return "hiphop_rnb"
    if any(k in s for k in ["latin", "salsa", "reggaeton", "bachata", "cumbia", "world", "reggae", "afrobeat", "dancehall", "ska"]):
        return "latin_global"
    if any(k in s for k in ["rock", "alternative", "punk", "metal", "indie", "grunge", "emo", "hardcore"]):
        return "rock_indie"
    if any(k in s for k in ["pop", "k-pop", "j-pop"]):
        return "pop"
    return None

MUSIC_VENUE_ANCHORS = {
    # Classical institutions
    "carnegie hall": "classical", "zankel hall": "classical", "weill recital": "classical",
    "lincoln center": "classical", "david geffen hall": "classical", "alice tully": "classical",
    "metropolitan opera": "classical", "the met opera": "classical", "juilliard": "classical",
    "manhattan school of music": "classical", "mannes": "classical", "bargemusic": "classical",
    "92nd street y": "classical", "merkin hall": "classical", "kaufman music center": "classical",
    "new york philharmonic": "classical", "trinity church wall street": "classical",
    "st. thomas church": "classical", "national sawdust": "classical",
    # Jazz & Blues
    "blue note": "jazz_blues", "village vanguard": "jazz_blues", "smalls": "jazz_blues",
    "mezzrow": "jazz_blues", "birdland": "jazz_blues", "jazz standard": "jazz_blues",
    "dizzy's club": "jazz_blues", "jazz at lincoln center": "jazz_blues", "smoke jazz": "jazz_blues",
    "minton's": "jazz_blues", "zinc bar": "jazz_blues", "the django": "jazz_blues",
    "terra blues": "jazz_blues", "arthur's tavern": "jazz_blues", "bar bayeux": "jazz_blues",
    "ornithology": "jazz_blues", "the jazz gallery": "jazz_blues", "swing 46": "jazz_blues",
    "fat cat": "jazz_blues", "cellar dog": "jazz_blues", "the owl music parlor": "jazz_blues",
    "barbès": "jazz_blues", "close up": "jazz_blues", "dizzy's club": "jazz_blues", "fiction bar/cafe": "jazz_blues",
    "midnight blue": "jazz_blues",
    # Folk & Trad
    "paddy reilly": "folk_trad", "mona's": "folk_trad", "the jalopy": "folk_trad", "jalopy theatre": "folk_trad",
    "rockwood music hall": "folk_trad", "postcrypt": "folk_trad", "american folk art": "folk_trad",
    # Electronic / club
    "bossa nova civic club": "electronic", "nowadays": "electronic", "elsewhere": "electronic",
    "basement": "electronic", "good room": "electronic", "public records": "electronic",
    "knockdown center": "electronic", "superior ingredients": "electronic", "mood ring": "electronic",
    "jupiter disco": "electronic", "le bain": "electronic", "silo brooklyn": "electronic",
    "avant gardner": "electronic", "brooklyn mirage": "electronic", "the brooklyn mirage": "electronic",
    "marquee new york": "electronic", "nebula": "electronic", "musica": "electronic", "3 dollar bill": "electronic",
    "outpost artist resources": "electronic", "bushwick public house": "electronic", "h0l0": "electronic",
    "signal brooklyn": "electronic", "paragon": "electronic", "the sultan room": "electronic",
    # Latin & Global
    "s.o.b.'s": "latin_global", "sob's": "latin_global", "sounds of brazil": "latin_global",
    "taj lounge": "latin_global", "club cache": "latin_global", "gonzalez y gonzalez": "latin_global",
    "iguana nyc": "latin_global", "drom": "latin_global", "mehanata": "latin_global", "barbès": "latin_global",
    "barbes": "latin_global", "terraza 7": "latin_global", "lpr": None,
    # Hip-hop
    "apollo theater": None,
}
MUSIC_VENUE_ANCHORS = {k: v for k, v in MUSIC_VENUE_ANCHORS.items() if v}

MUSIC_VENUE_DEFAULTS = {
    "bowery ballroom": "rock_indie", "mercury lounge": "rock_indie", "baby's all right": "rock_indie",
    "music hall of williamsburg": "rock_indie", "brooklyn steel": "rock_indie", "tv eye": "rock_indie",
    "saint vitus": "rock_indie", "arlene's grocery": "rock_indie", "pianos": "rock_indie",
    "berlin": "rock_indie", "union pool": "rock_indie", "trans-pecos": "rock_indie", "our wicked lady": "rock_indie",
    "the knitting factory": "rock_indie", "knitting factory": "rock_indie", "brooklyn bowl": "rock_indie",
    "warsaw": "rock_indie", "irving plaza": "rock_indie", "webster hall": "rock_indie", "terminal 5": "rock_indie",
    "racket": "rock_indie", "bowery electric": "rock_indie", "the bitter end": "rock_indie",
    "gramercy theatre": "rock_indie", "brooklyn made": "rock_indie", "elsewhere rooftop": "electronic",
    "the broadway": "rock_indie", "sleepwalk": "rock_indie", "alphaville": "rock_indie", "littlefield": "rock_indie",
    "gold sounds": "rock_indie", "the meadows": "rock_indie", "le poisson rouge": "rock_indie",
    "sony hall": "rock_indie", "beacon theatre": "rock_indie", "kings theatre": "rock_indie",
    "radio city": "pop", "madison square garden": "pop", "barclays center": "pop", "ubs arena": "pop",
    "forest hills stadium": "rock_indie", "brooklyn paramount": "rock_indie",
}

MUSIC_GENRE_RULES = [
    ("classical", [
        r"\b(symphony(\s+no\b|\s+orchestra|\s+hall)?|philharmonic|concerto|sonata|chamber\s+(orchestra|music|ensemble)|opera\b(?!(\s+(house|theatre|theater|pop|rock)))|soprano|tenor\s+solo|mezzo-soprano|baritone\s+solo|choral\s+(society|concert|works)|requiem|cantata|oratorio|sinfonia|allegro|adagio|beethoven|mozart|\bbach\b(?!ata)|chopin|brahms|tchaikovsky|vivaldi|mahler|handel(\s+and\s+haydn)?|haydn\b|debussy|ravel\b|rachmaninoff|shostakovich|stravinsky|dvorak|mendelssohn|schubert|schumann|puccini|verdi\b|string\s+quartet|piano\s+trio|brass\s+quintet|wind\s+quintet|organ\s+recital|flute\s+recital|cello\s+recital|violin\s+recital|harpsichord)\b"
    ]),
    ("jazz_blues", [
        r"\b(jazz|blues\b(?!(\s+screens|ky))|bebop|post-bop|hard\s+bop|dixieland|big\s+band|trad\s+jazz|jazz\s+fusion|delta\s+blues|chicago\s+blues|rhythm\s+and\s+blues|boogie\s+woogie|stride\s+piano|saxophone\s+(quartet|solo)|coltrane|thelonious|miles\s+davis|charlie\s+parker|bill\s+evans|ella\s+fitzgerald|billie\s+holiday|muddy\s+waters|b\.b\.\s+king|buddy\s+guy|howlin['\''’]?\s*wolf|straight-ahead\s+jazz|jazz\s+(trio|quartet|quintet|ensemble|orchestra|jam|collective|brunch|lounge))\b"
    ]),
    ("folk_trad", [
        r"\b(folk\b(?!(\s+art))|bluegrass|americana|celtic|irish\s+(session|trad|traditional|music|tunes)|seisi[uú]n|fiddle|banjo|mandolin|singer-songwriter|old-time|flatpicking|sea\s+shant(y|ies)|appalachian|honky\s*tonk|outlaw\s+country|country\s+music|acoustic\s+(folk|guitar|showcase|open\s+mic)|woody\s+guthrie|john\s+prine|townes\s+van\s+zandt|doc\s+watson|cape\s+breton)\b"
    ]),
    ("electronic", [
        r"\b(electronic(a)?|edm\b|techno\b|house\s+music|deep\s+house|tech\s+house|drum\s*&\s*bass|drum\s+and\s+bass|\bdnb\b|\bd&b\b|dubstep|synthwave|darkwave|ebm\b|industrial\s+(dance|music)|trance\b|psytrance|ambient\s+music|dj\s+(set|night|party)|all-night\s+dance|dance\s+party|rave\b|turntabli(sm|st)|boiler\s+room|club\s+night|modular\s+synth|synthesizer\s+music|nightclub|electro-pop|electronic\s+dance|heavy\s+bass|bass[- ]filled|bass\s+drops?|future\s+bass|melodic\s+bass|midtempo|hardstyle|uk\s+garage|\bukg\b|\bb2b\b|open\s+to\s+close|producer.{0,30}\bdj\b|\bdj\b.{0,30}producer)\b"
    ]),
    ("hiphop_rnb", [
        r"\b(hip[- ]?hop|rap\b(?!ture|id)|rapper|emcee|\bmc\s+[a-z]+|trap\s+music|boom\s+bap|r&b\b|rhythm\s+&\s+blues|neo-soul|soul\s+music|motown|afrobeat|freestyle\s+(rap|session)|cypher|drill\s+music|grime\b)\b"
    ]),
    ("latin_global", [
        r"\b(latin\b(?!o?\s+(america|studies))|salsa\b|bachata|cumbia|merengue|reggaeton|tango\b|flamenco|bossa\s+nova|samba\b|mariachi|ranchera|corrido|latin\s+jazz|afro-cuban|calypso|reggae|dancehall|rocksteady|afrobeats|klezmer|balkan|flamenco\s+guitar|middle\s+eastern\s+music|oud\s+recital|\bsitar\b|\btabla\b|bollywood)\b"
    ]),
    ("rock_indie", [
        r"\b(rock(\s+and\s+roll|\s*'\''n'\''\s*roll)?|indie\s+rock|indie\s+pop|alternative(\s+rock)?|punk(\s+rock)?|hardcore(\s+punk)?|post-punk|post-hardcore|emo\b|metal(\s+band)?|heavy\s+metal|death\s+metal|black\s+metal|thrash(\s+metal)?|doom\s+metal|sludge(\s+metal)?|stoner\s+rock|grunge|shoegaze|dream\s+pop|math\s+rock|psychedelic(\s+rock)?|garage\s+rock|noise\s+rock|art\s+rock|prog\s+rock|progressive\s+rock|glam\s+rock|classic\s+rock|hard\s+rock|tribute\s+band|cover\s+band|screamo|pop-punk|riot\s+grrrl|surf\s+rock|dark\s+star\s+orchestra)\b"
    ]),
    ("pop", [
        r"\b(pop\s+music|electropop|synth-pop|synthpop|k-pop|kpop|j-pop|jpop|boy\s+band|girl\s+group|dance\s+pop|teen\s+pop|hyperpop|taylor\s+swift|swiftie|beatles\s+tribute|disco(\s+night|\s+party)?|abba\s+night|britpop)\b"
    ]),
]

def infer_music_genre(name, venue=None, description=None, native_genre=None, category=None):
    """Music subgenre from a source's own genre tag, an anchor venue, title/description
    keywords, then a venue default. Social-dance listings (swing, salsa, ballroom) only get a
    genre from real evidence; everything else falls back to Rock & Indie."""
    if native_genre:
        mapped = map_native_genre(native_genre)
        if mapped:
            return mapped
    v_str = (venue or "").lower()
    t_str = f"{name or ''} {description or ''}".lower()
    if "dark star orchestra" in t_str or "night at the opera" in t_str:
        return "rock_indie"
    for anchor, g in MUSIC_VENUE_ANCHORS.items():
        if anchor in v_str:
            return g
    for genre, patterns in MUSIC_GENRE_RULES:
        for p in patterns:
            if re.search(p, t_str, re.IGNORECASE):
                return genre
    if category == "dance":
        if re.search(r"\b(swing|lindy|charleston|balboa)\b", t_str):
            return "jazz_blues"
        if re.search(r"\b(kizomba|zouk|samba|forr[oó])\b", t_str):
            return "latin_global"
        return None
    if category == "clubbing" or "clubbing" in v_str:
        return "electronic"
    for v_prefix, g in MUSIC_VENUE_DEFAULTS.items():
        if v_prefix in v_str:
            return g
    return "rock_indie"


MUSIC_CATEGORIES = ("music", "clubbing", "dance")


def guess_category(text, default="community", venue=None, source_url=None):
    if is_utility_event(text):
        return "services"
    if is_kid_family_event(text, venue):
        return "family"
    if is_deal_event(text, source_url):
        return "deals"
    if venue:
        v_low = venue.lower()
        if any(cv in v_low for cv in COMEDY_VENUES):
            return "comedy"
        if any(fv in v_low for fv in CINEMA_VENUES) and "house of wax" not in v_low:
            return "film"
        if any(bt in v_low for bt in BROADWAY_THEATRES) and not any(k in v_low for k in ["comedy", "film", "cinema"]):
            return "theater"
    if default == "theater":
        return "theater"
    if not text:
        return default
    t = _strip_non_film_screenings(_strip_theater_lookalikes(text.lower()))
    for cat, patterns in CATEGORY_KEYWORDS:
        for p in patterns:
            if re.search(p, t):
                return refine_community(t) if cat == "community" else cat
    return refine_community(t) if default == "community" else default


# Place names and phrases that contain a show title or theater word: "Farmers Market at Fort
# Hamilton" and "Hip Hop at Broadway Dance Center" were filed under theater, "Gypsy Jazz" too.
_THEATER_LOOKALIKE_RE = re.compile(
    r"\bfort hamilton\b|\bhamilton (heights|park|beach|grange|ave(nue)?|fish|house)\b|\balexander hamilton\b|"
    r"\bbroadway dance center\b|\b(east|west|old) broadway\b|\b\d+ broadway\b|"
    r"\bbroadway (junction|ave(nue)?|st(reet)?|blvd|triangle|malls?|bridge)\b|"
    r"\bgypsy (jazz|swing|punk|brass)\b|\b(for|pay|paying|the|your|my) rent\b|\brent (party|control|strike|stabiliz\w+)\b|"
    r"\bdrama (club|therapy|free)\b")

def _strip_theater_lookalikes(text):
    """Remove only the misleading word, so "gypsy jazz" still reads as jazz."""
    return _THEATER_LOOKALIKE_RE.sub(lambda m: re.sub(r"\b(hamilton|broadway|gypsy|rent|drama)\b", " ", m.group(0)), text)


def theater_only_by_lookalike(title):
    """True when a title has a theater keyword only inside a place name or phrase ("Broadway
    Dance Center", "Fort Hamilton", "Gypsy Jazz"): a "theater" label stored for it is wrong."""
    t = (title or "").lower()
    if not _THEATER_LOOKALIKE_RE.search(t):
        return False
    pattern = dict(CATEGORY_KEYWORDS)["theater"][0]
    return bool(re.search(pattern, t)) and not re.search(pattern, _strip_theater_lookalikes(t))


# Medical, health, physical-therapy, and safety screenings are not movies ("Free Balance &
# Fall-Risk Screenings", "Red Flag and Injury Prevention Screening").
_NON_FILM_SCREENING_RE = re.compile(
    r"\b(health|medical|clinical|cancer|mammogram|breast|prostate|colon|skin|vision|eye|hearing|"
    r"dental|blood(?:\s+pressure)?|cholesterol|glucose|a1c|diabetes|hiv|sti|std|tb|tuberculosis|"
    r"balance|fall[- ]risk|injury(?:\s+prevention)?|physical\s+therapy|memory|cognitive|mental\s+health|"
    r"wellness|developmental|speech|autism|asthma|bone\s+density|scoliosis|drug|background|tenant|"
    r"security|tsa|pre-?employment)\b",
    re.IGNORECASE,
)
_REAL_CINEMA_WORD_RE = re.compile(r"\b(film|movie|cinema|documentary|35mm)\b", re.IGNORECASE)


def _strip_non_film_screenings(text):
    """Remove 'screening(s)' when the text is a health/medical/safety screening, not a movie."""
    if _NON_FILM_SCREENING_RE.search(text) and not _REAL_CINEMA_WORD_RE.search(text):
        return re.sub(r"\bscreenings?\b", " ", text, flags=re.IGNORECASE)
    return text


def film_only_by_health_screening(title, description=""):
    """True when a stored 'film' label came from a health/injury/safety screening rather than a movie."""
    t = f"{title or ''} {description or ''}"
    return bool(_NON_FILM_SCREENING_RE.search(t) and not _REAL_CINEMA_WORD_RE.search(t))


# "community" is where everything unrecognised lands (a quarter of all listings). These pick
# out the clear cases; the tech/startup words stay community so tech talks aren't pulled out.
_COMMUNITY_REFINE = [
    ("gaming",   r"\bdungeons (&|and) dragons\b|\bgame night\b|\bgo (group|club)\b|\bpoker\b|\bpuzzle (hunt|night|swap)\b|\bjigsaw\b"),
    ("books",    r"\bbook (club|swap|fair|talk|group|discussion|release)\b|\breading (group|circle)\b|\bwriters'? (group|circle|workshop|meetup)\b|"
                 r"\bwriting (group|circle|workshop|session)\b|\bzine\b|\bspoken word\b"),
    ("talks",    r"\b((?<!small )talks?|lectures?|panel|symposium|seminar|colloquium|keynote|fireside chat|in conversation|"
                 r"a conversation with|speaker series|teach-?in|town hall|q&a)\b"),
    ("music",    r"\b(music|singers?|songwriters?|recital|sing-?along|karaoke|drum circle|ensemble|jam session|open jam|chorus)\b"),
    ("outdoors", r"\b(tree care|clean-?up|gardening|stewardship|planting day|mulch\w*|weeding|open street|community garden)\b"),
    ("food",     r"\b(wine|supper club|potluck|brunch|dinner|cook-?off|bake sale|tea ceremony|chili)\b"),
]
_TECH_WORDS_RE = re.compile(r"\b(tech|ai|hackathon|startups?|pitch|coworking|founders?|networking|mixer|saas|crypto|web3|vc|developers?)\b")


def refine_community(title):
    """A more specific category for a listing that would otherwise be "community", or "community"."""
    t = (title or "").lower()
    if _TECH_WORDS_RE.search(t):
        return "community"
    for cat, pattern in _COMMUNITY_REFINE:
        if re.search(pattern, t):
            return cat
    return "community"


# Shows or productions that have closed or concluded their runs but whose
# future ticketing stubs remain in Ticketmaster / SeatGeek feeds.
CLOSED_SHOWS = (
    "heathers",  # Closed Oct 11, 2026 at New World Stages
    "swing 46",  # Closed Jan 2, 2026 permanently on Restaurant Row
)


def is_closed_show(name):
    if not name:
        return False
    low = name.lower()
    return any(c in low for c in CLOSED_SHOWS)


def is_placeholder_or_closed_event(title: str) -> bool:
    """Detect dummy calendar placeholders, cancellations, closures, and private events."""
    if not title:
        return True
    t = title.strip()
    if is_closed_show(t):
        return True

    # 1. Explicit cancellation or postponement at start of title
    if re.match(r"^\s*(\*{1,3}|\[|\()?\s*(canceled|cancelled|postponed)\b", t, re.I):
        return True

    # 2. "No event / no show / no music / no jam / no gypsy jazz"
    if re.search(r"\bno\s+([\w\s]+\s+)?(event|events|show|shows|live\s+music|music|performance|performances|band|bands|jam|jams|open\s+mic|dancing|dance|jazz)\b", t, re.I):
        # Guard against band/show names like "No Cover", "No Bad Chords", "No Static", "No Pressure", "No Friends"
        if not re.search(r"\bno\s+(cover|bad|pressure|static|relation|doubt|friends|more|guarantee|limit|worries|regrets|stopping)\b", t, re.I):
            return True

    # 2b. Relocated shows: "[moved to Brooklyn Steel!] Artist" — the new venue lists it too
    if re.match(r"^\s*[\[\(]?\s*(moved|relocated)\s+to\b", t, re.I):
        return True

    # 3. Check calendar placeholder
    if re.search(r"\bcheck\s+(our\s+)?calendar\b", t, re.I):
        return True

    # 4. Standalone or holiday closures: "club closed", "closed for Thanksgiving", "closed for private event"
    if re.search(r"\b(closed|closing)\b.*(for\s+.*(holiday|thanksgiving|christmas|new\s+year|private)|private\s+(event|party))", t, re.I):
        return True
    if re.search(r"^\s*(club|venue|room|lounge|bar|taproom|brewery|kitchen)?\s*closed(\s+today|\s+tonight)?\s*$", t, re.I):
        return True
    if re.match(r"^\s*open\s+for\s+(?:cocktails|drinks|bowling|dining|lunch|dinner|brunch)\s*$", t, re.I):
        return True
    if re.search(r"\bclosed\s+for\s+(the\s+)?holiday\b", t, re.I):
        return True
    # "Museum Closed", "Thanksgiving Day – Garden is CLOSED"
    if re.search(r"^\s*(museum|garden|gallery|library|zoo|park)\s+closed\s*$|\b(museum|garden|gallery|library|zoo|park)\s+is\s+closed\b", t, re.I):
        return True

    # 5. Standalone Private event / Private party
    if re.search(r"^\s*(\*{1,3}|\[|\()?\s*private\s+(event|party|rental|function)\s*(\*{1,3}|\]|\))?\s*$", t, re.I):
        return True
    if re.search(r"\bclosed\s+for\s+(a\s+)?private\s+(event|party)\b", t, re.I):
        return True

    # 6. Generic single-word / short placeholder
    if t.lower() in ("tba", "tbd", "to be announced", "placeholder", "no title", "closed", "dark"):
        return True

    # 7. Standing "everyday" listings that are not events you attend at a time
    if re.search(r"\bvolunteer\s+opportunities\s+every\s?day\b", t, re.I):
        return True

    return False


_DOUBLED_URL_SPLIT_RE = re.compile(r"(?<=[A-Za-z0-9/])(?=https?://)")


def fix_doubled_url(url):
    """Repair URLs where two absolute URLs got glued together
    (e.g. 'https://venue.comhttps://venue.com/events/x'). Keeps the last full URL.

    Only splits where the second scheme directly follows an alphanumeric or '/', so
    legitimate redirect/share links ('?u=https://...') are left untouched.
    """
    if not url or url.count("://") < 2:
        return url
    parts = [p for p in _DOUBLED_URL_SPLIT_RE.split(url) if p]
    return parts[-1] if len(parts) > 1 else url


# Domains that have lapsed or been taken over by unrelated sites (verified redirect targets).
DEAD_EVENT_DOMAINS = set()


def sanitize_event_url(url, fallback=None):
    """Return a usable absolute event URL, or `fallback` when the scraped link is broken:
    Cloudflare email-obfuscation paths, relative paths, or known-dead domains."""
    if not url:
        return fallback
    u = url.strip()
    if not re.match(r"^https?://", u, re.I) or "/cdn-cgi/l/email-protection" in u:
        return fallback
    host = re.sub(r"^https?://(?:www\.)?", "", u, flags=re.I).split("/")[0].split("?")[0].lower()
    if host in DEAD_EVENT_DOMAINS:
        return fallback
    return u


_MUSEUMISH_VENUE_RE = re.compile(r"museum|gallery|historical\s+society|botanic|library|exhibit", re.I)
_GENERIC_CAMPAIGN_RE = re.compile(r"^\s*(?:winter\s+)?coat\s+drive\s*!?\s*$", re.I)


def is_standing_exhibit(e: dict) -> bool:
    """Detect permanent/long-running exhibits and campaigns that sources list as if they were
    daily events (an exhibit page is not something you attend at a specific time).

    Signals (any one):
      1. DoNYC listing whose URL start-date is >21 days before this occurrence, at a
         museum-type venue (a months-long run, e.g. a photography exhibition).
      2. Generic donation-campaign title with no specific time/place (e.g. "Winter Coat Drive").
    """
    url = e.get("url") or ""
    name = (e.get("name") or "").strip()
    if _GENERIC_CAMPAIGN_RE.match(name):
        return True
    if not MARKET_FESTIVAL_RE.search(name) and re.search(r"(?i)(?:^ongoing\b.*\bexhibit|\bongoing\s+(?:outdoor\s+)?(?:museum\s+)?exhibit\b)", name):
        return True
    m = re.search(r"donyc\.com/events/(\d{4})/(\d{1,2})/(\d{1,2})/", url)
    raw = e.get("date")
    if m and raw and _MUSEUMISH_VENUE_RE.search(e.get("venue") or ""):
        try:
            start = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
            occ = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(EASTERN).date()
        except ValueError:
            return False
        if (occ - start).days > 21:
            return True
    return False


# --- Classes & Services / Kids & Family classification ---
# These buckets are hidden by default in the sidebar so library ESL classes, job fairs,
# and toddler storytimes don't crowd out nightlife and culture listings.
EXCLUDE_UTILITY_RE = re.compile(
    r"\b(world class|jam session|music sessions?|sunday sessions?|recording session)\b",
    re.IGNORECASE,
)

UTILITY_EVENT_RE = re.compile(
    r"\b("
    r"esol|esl|ell\b|ell class(?:es)?|ell conversation|english class(?:es)?|beginning english|language class(?:es)?|"
    r"language courses?|spanish class(?:es)?|portuguese class(?:es)?|french class(?:es)?|italian class(?:es)?|german class(?:es)?|"
    r"citizenship class(?:es)?|citizenship preparation|citizenship prep|"
    r"homework help|drop-in tutoring|tutoring for teens|tutoring|"
    r"tech help|device clinic|computer basics|digital literacy|meet your device|one-on-one tech help|"
    r"safety training|3d printing 101|vinyl cutting 101|laser cutting 101|sewing 101|"
    r"job seekers?|job application|career exploration|career coaching|resume and job|resume help|job fairs?|career fairs?|"
    r"teacher training|coach certification|food safety|first aid|cpr course|cpr class|cpr certification|overdose prevention|"
    r"machine maintenance|machine clinic|"
    r"\d+[- ]sessions|\d+-(?:week|month)|"
    r"social work|city council meeting|community board meeting|school committee|zoning board|"
    r"council on aging|tax prep|tax assistance|medicare|snap enrollment|health insurance enrollment|"
    r"cooking class(?:es)?|cozymeal"
    r")\b|"
    r"english for speakers of[\s\xa0]+other[\s\xa0]+languages|english for u\.s\. citizenship|"
    r"english conversation|conversation practice|conversation group|conversational group|english grammar|accent improvement",
    re.IGNORECASE,
)


def is_utility_event(name):
    """Return True if an event is an instructional, vocational, or civic service event."""
    if not name:
        return False
    if EXCLUDE_UTILITY_RE.search(name):
        return False
    return bool(UTILITY_EVENT_RE.search(name))


EXCLUDE_KID_FAMILY_RE = re.compile(
    r"\b("
    r"dababy|frost children|wild child|childish gambino|fat baby|"
    r"destiny's child|child's play|children of bodom|indiana jones|"
    r"r&b sing-?along|beatles singalong|sing-?along bar|piano bar|"
    r"teenage|teen mom|teen wolf|stroller ?\(band\)|puppet ?master|sock puppet|teen jesus|the marionettes|friends with children"
    r")\b",
    re.IGNORECASE,
)

KID_FAMILY_EVENT_RE = re.compile(
    r"\b("
    r"baby|babies|lapsit|storytime|story time|toddler|toddlers|"
    r"preschool|preschooler|preschoolers|infant|infants|"
    r"children|child(?:ren)?'s|for kids|for children|kid's|kids\b|"
    r"pajama story|baby rave|kids yoga|family day|family fun day|"
    r"family[- ](?:program|programs|workshop|workshops|concert|concerts|festival|art|art project|"
    r"activity|activities|story|stories|tour|tours|time|sunday|saturday|series|show|night|friendly|"
    r"fun|matinee|studio|celebration|open house|garden|hike|walk|yoga|dance|music)|"
    r"for families|families|stroller|tweens?|teens?|ages? (?:[0-9]|1[0-7])\s*(?:-|–|to|\+|and up)|grades? (?:k|pre-?k|\d)|"
    r"ages? (?:[0-9]|1[0-7])\s*(?:&|and)\s*(?:under|up|older)|(?:[0-9]|1[0-7])\s*(?:-|–|to)\s*(?:[0-9]|1[0-7])\s*(?:yrs?|years?|y/?o)|"
    r"kindi\w*|tiny tots|young dancers?|youth (?:class|classes|program|programs|dance|ballet)|"
    r"puppet|puppets|puppetry|marionettes?|parents?'? night out|"
    r"bluey|peppa pig|paw patrol|sesame street|cocomelon|disney junior|daniel tiger"
    r")\b",
    re.IGNORECASE,
)


# Recurring bar/restaurant specials that sources list as daily "events" ("Happy Hour Deals!",
# "$1 Oysters at X", "1/2 OFF APPS"). They go in their own default-off "Deals & Specials" bucket.
DEAL_EVENT_RE = re.compile(
    r"happy\s+hour\s+deals?|half[-\s]?price[ds]?\b|half\s+off|1/2\s+off|"
    r"\bbogo\s+(?!-)\w|\$\d+\s+(?:oysters|martinis|cocktails|margaritas|wings|tacos|burgers|pizza|apps|appetizers)\b|"
    r"\boysters\b.*\$\d|bottomless\s+(?:pasta|maki|steak|mimosas)|\bbottomless\s+brunch!|"
    r"taco\s+tuesday|free\s+biscuit|no\s+weigh\s+wednesday|\$\d+\s+girl\s+dinner|"
    r"discount(?:ed)?\s+(?:drinks?|apps?|appetizers|food|cocktails|beers?|wine|shots|menu|bites)|"
    r"(?:drink|food|bar|menu)\s+discounts?",
    re.IGNORECASE,
)
# Pure ads posted as events ("Follow us and receive a $10 discount", "Gift Certificates",
# "use code SAVE20"). They share the default-off Deals & Specials bucket, whoever posted them.
PROMO_AD_RE = re.compile(
    r"\bfollow\s+us\b|promo\s+code|coupon|\buse\s+code\b|^\W*(?:buy\s+)?(?:an?\s+)?gift\s+(?:cards?|certificates?)\b|"
    r"\b\d{1,2}%\s+off\b|\$\d+\s+(?:off|discount)\b|\b(?:receive|get|enjoy|save)\b.{0,30}\bdiscount\b",
    re.IGNORECASE,
)
# Something you attend that happens to be sold at a discount ("World Team Tennis - 20% Discount").
_NOT_AN_AD_RE = re.compile(r"\btickets?\b|\bvs\.?\s|\bpass\b", re.IGNORECASE)
# Places people post things to attend: a "Taco Tuesday" there is a meetup or a party, not a menu special.
ATTEND_PLATFORM_RE = re.compile(
    r"meetup\.com|lu\.ma|luma\.com|partiful\.com|eventbrite\.|ticketmaster\.|seatgeek\.|dice\.fm|posh\.vip",
    re.IGNORECASE,
)
# A price mention inside a real ticketed show or activity ("Standup Comedy Show and $4 Drinks").
EXCLUDE_DEAL_RE = re.compile(
    r"comedy|stand-?up|improv|ensembles?|stroll|\btour\b|trivia|bingo|karaoke|\bdj\b|live\s+music|\bshow\b|class|"
    r"tasting|part(?:y|ies)|\bwalk\b|run\s+club|\bband\b|concert|tickets?|"
    r"commuter\s+rail|day\s+trip|developers|food\s+drive",
    re.IGNORECASE,
)


def is_deal_event(name, source_url=None):
    """True for a recurring food/drink special or a pure ad, rather than an event you attend.
    source_url (the feed's and/or event's URL) rules out specials posted on RSVP/ticket platforms."""
    if not name:
        return False
    if PROMO_AD_RE.search(name) and not (_NOT_AN_AD_RE.search(name) or EXCLUDE_DEAL_RE.search(name)):
        return True
    if not DEAL_EVENT_RE.search(name) or EXCLUDE_DEAL_RE.search(name):
        return False
    return not (source_url and ATTEND_PLATFORM_RE.search(source_url))


# A special mentioned by a real event ("Karaoke Night ... $8 shots, $8 margaritas"); shown as a note.
SPECIAL_NOTE_RE = re.compile(
    r"\$\d+\s+(?:shots|margaritas?|drinks|beers?|wells?|cocktails|wine|oysters|tacos|wings|mimosas|rum\s+punch|pints?)\b|"
    r"happy\s+hour\s+(?:specials?|prices?|deals?)|drink\s+specials?|half[-\s]?price[ds]?\s+(?:drinks|apps|wings|oysters|cocktails)|"
    r"bottomless\s+(?:mimosas|brunch|drinks)",
    re.IGNORECASE,
)


def special_note(text):
    """The first food/drink special a listing mentions, or None."""
    m = SPECIAL_NOTE_RE.search(text or "")
    return m.group(0) if m else None


# Paid spa/massage services posted as events: promos from massage businesses, hotel spa
# packages ("Spa After Dark", $145), members-club spa nights. Massage *classes* and free wellness walks are real events and stay.
# Tour operators and other vendors are blocked by Eventbrite organizer id ("excluded" in
# eventbrite_organizers.json) and held for review on discovery (vendor_signals), not by name here.
_SERVICE_AD_VENUE_RE = re.compile(
    r"\bmassage\b(?!.*\bschool\b)|\bmed\s*spa\b|\bremedy place\b|\btotal\s+wireless\b|\blovemaze\b", re.I
)
_SERVICE_AD_TITLE_RE = re.compile(
    r"\bspa (?:night|after dark|day|package|weekend)\b|\breflexology experience\b|\bstress[- ]free week\b|"
    r"\b(?:botox|filler|iv (?:drip|therapy))\b|"
    r"^discover\s+(?:dance|fitness|professional[- ]level)\b|"
    r"\bshop\s*[+&]\s*support\b|\bcashmere\s+sale\b|"
    r"\b(?:(?:madison\s+square\s+garden|radio\s+city\s+music\s+hall)\s+tour\s+experience|"
    r"nyc\s+free\s+tour\s+for\s+midtown|"
    r"catacombs\s+by\s+candlelight\s+tour|all[- ]day\s+happy\s+hour|happy\s+hour\s+all[- ]day|riseny:\s*a\s+soaring\s+journey)\b|"
    r"\bat\s+(?:total\s+wireless|metro\s+by\s+t-mobile|cricket\s+wireless|boost\s+mobile)\b|"
    r"\bprivate\s+charter\b|\b(?:boat|yacht)\s+(?:&\s+yacht\s+)?rentals?\b|"
    r"\bopen\s+call\s+(?:to|for)\s+(?:artists|vendors|entries|submissions)\b|\bvendor\s+applications?\b|"
    r"^meet\s+for\s+a\s+happy\s+hour$",
    re.I,
)
_SERVICE_AD_DESC_RE = re.compile(r"\bfavr\.town\b|\blovemaze\b", re.I)


def is_service_ad(name, venue=None, description=None):
    if _SERVICE_AD_TITLE_RE.search(name or ""):
        return True
    if venue and _SERVICE_AD_VENUE_RE.search(venue):
        return True
    return bool(description and _SERVICE_AD_DESC_RE.search(description))


# "Primary Ballet I (Ages 4-6)", "Ballet I/II (Ages 8+)", "Art Lab (Ages 6-12)", "Grades K-2": a class
# or program for children, whatever the source filed it under. A range counts when it starts at 12
# or under; an open-ended "N+" only when N is 10 or under ("Ages 13+" / "14+" classes run into adult levels).
_KID_AGE_RANGE_RE = re.compile(r"(?i)\bages?\s*(\d{1,2})\s*(?:[-–—]|to)\s*\d{1,2}\b")
_KID_AGE_PLUS_RE = re.compile(r"(?i)\bages?\s*(\d{1,2})\s*(?:\+|and up\b|& up\b)")
_KID_GRADES_RE = re.compile(r"(?i)\bgrades?\s*(?:pre-?k|k|[1-5])\b")


def _for_kids_by_age(name):
    m = _KID_AGE_RANGE_RE.search(name)
    if m and int(m.group(1)) <= 12:
        return True
    m = _KID_AGE_PLUS_RE.search(name)
    if m and int(m.group(1)) <= 10:
        return True
    return bool(_KID_GRADES_RE.search(name))


def is_kid_family_event(name, venue=None):
    """Return True if an event is meant for infants, toddlers, kids, or family storytimes."""
    if not name:
        return False
    if re.search(r"(?i)\bstand[- ]?up\b|\bcomedy show\b|\bcomedians?\b", name) and not re.search(r"(?i)\bfamily[- ]friendly\b|\bfor kids\b", name):
        return False  # "Baby Shoes Comedy Show"
    if EXCLUDE_KID_FAMILY_RE.search(name) or re.search(r"\b(?:18|21)\s*\+|\badults? only\b|\bburlesque\b|\bdating\b|\bsingles\b|\bmixer\b|\bages? (?:1[89]|[2-9]\d)\b", name, re.I):
        return False
    return bool(KID_FAMILY_EVENT_RE.search(name)) or _for_kids_by_age(name)


# --- NYC Weather ---
_weather_cache = {"ts": 0, "data": None}
_WMO_ICON = {
    0: ("☀️", "Clear"),
    1: ("🌤️", "Mainly clear"), 2: ("⛅", "Partly cloudy"), 3: ("☁️", "Overcast"),
    45: ("🌫️", "Fog"), 48: ("🌫️", "Depositing rime fog"),
    51: ("🌦️", "Light drizzle"), 53: ("🌦️", "Drizzle"), 55: ("🌧️", "Dense drizzle"),
    61: ("🌧️", "Slight rain"), 63: ("🌧️", "Rain"), 65: ("🌧️", "Heavy rain"),
    71: ("🌨️", "Slight snow"), 73: ("🌨️", "Snow"), 75: ("🌨️", "Heavy snow"),
    77: ("🌨️", "Snow grains"),
    80: ("🌦️", "Slight showers"), 81: ("🌧️", "Showers"), 82: ("🌧️", "Violent showers"),
    85: ("🌨️", "Snow showers"), 86: ("🌨️", "Heavy snow showers"),
    95: ("⛈️", "Thunderstorm"), 96: ("⛈️", "Thunderstorm with hail"), 99: ("⛈️", "Heavy thunderstorm"),
}


def fetch_nyc_weather():
    """Current NYC (Central Park) temp + condition."""
    if _weather_cache["data"] is not None and time.time() - _weather_cache["ts"] < 30 * 60:
        return _weather_cache["data"]
    out = None
    try:
        r = _SESSION.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": 40.78, "longitude": -73.96,
                "current": "temperature_2m,weather_code",
                "temperature_unit": "fahrenheit",
                "timezone": "America/New_York",
            },
            timeout=8,
        )
        r.raise_for_status()
        cur = r.json().get("current") or {}
        temp = cur.get("temperature_2m")
        code = cur.get("weather_code")
        icon, label = _WMO_ICON.get(code, ("🌡️", "—"))
        if temp is not None:
            out = {"temp": round(temp), "icon": icon, "label": label}
    except Exception:
        out = None
    _weather_cache["data"] = out
    _weather_cache["ts"] = time.time()
    return out


# --- Description Sanitizer ---

def clean_description(desc):
    if not desc:
        return None
    # Strip WordPress / WPBakery / Visual Composer shortcodes like [vc_row ...], [/vc_row]
    text = re.sub(r'\[/?[a-zA-Z0-9_-]+[^\]]*\]', ' ', desc)
    # Strip markdown registration / RSVP links like [>> REGISTER HERE <<](...)
    text = re.sub(r'\[(?:>>\s*)?(?:please\s+)?(?:register|rsvp|ticket)[^\]]*\]\([^)]+\)', '', text, flags=re.I)
    # Convert remaining markdown links [label](url) -> label
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # Strip any remaining unclosed or broken brackets
    text = re.sub(r'\[[^\]]*\]?', ' ', text)
    # Strip HTML tags
    text = re.sub(r'<[^>]+>', ' ', text)
    # Clean unescaped iCal backslashes
    text = text.replace(r'\,', ',').replace(r'\;', ';').replace(r'\n', ' ')
    text = html.unescape(text)
    # Strip markdown emphasis
    text = text.replace("***", "").replace("**", "").replace("__", "").replace("`", "")
    # Normalize whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:250] if text else None


# --- NYC Broadway Lotteries ---
# --- NYC Broadway Lotteries ---
LUCKYSEAT_FALLBACK_SHOWS = [
    {
        "name": "Hadestown",
        "venue": "Walter Kerr Theatre",
        "price": 49.0,
        "url": "https://www.luckyseat.com/shows/hadestown-newyork",
    },
    {
        "name": "The Book of Mormon",
        "venue": "Eugene O'Neill Theatre",
        "price": 49.0,
        "url": "https://www.luckyseat.com/shows/thebookofmormon-newyork",
    },
    {
        "name": "Other Desert Cities",
        "venue": "Hudson Theatre",
        "price": 49.0,
        "url": "https://www.luckyseat.com/shows/otherdesertcities-newyork-2026Sep",
    },
    {
        "name": "Paranormal Activity",
        "venue": "August Wilson Theatre",
        "price": 40.0,
        "url": "https://www.luckyseat.com/shows/paranormalactivity-newyork-2026Jul",
    },
    {
        "name": "Pre-Existing Condition",
        "venue": "Greenwich House Theater",
        "price": 39.0,
        "url": "https://www.luckyseat.com/shows/pre-existingcondition-newyork-2026Oct",
    },
    {
        "name": "Friends! The Musical Parody",
        "venue": "The Theater Center",
        "price": 39.0,
        "url": "https://www.luckyseat.com/shows/friends!themusicalparodynewyork-newyork-2025Apr",
    },
    {
        "name": "Perfect Crime",
        "venue": "The Theater Center",
        "price": 39.0,
        "url": "https://www.luckyseat.com/shows/perfectcrime-newyork-2025Apr",
    },
]

_luckyseat_cache = {"ts": 0, "data": None}
LUCKYSEAT_CACHE_FILE = os.path.join(CACHE_DIR, "luckyseat_shows.json")
LUCKYSEAT_COMMITTED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "luckyseat_shows.json")


def fetch_luckyseat_nyc():
    """Fetch LuckySeat Broadway lotteries for NYC.
    Cached for 15 min with multi-tier disk and hardcoded fallbacks so Cloudflare blocks never wipe listings."""
    if _luckyseat_cache["data"] is not None and time.time() - _luckyseat_cache["ts"] < CACHE_SECONDS:
        return _luckyseat_cache["data"]

    disk_data = None
    for candidate_path in (LUCKYSEAT_CACHE_FILE, LUCKYSEAT_COMMITTED_FILE):
        if os.path.exists(candidate_path):
            try:
                with open(candidate_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list) and len(data) > 0:
                        disk_data = data
                        break
            except Exception:
                pass

    shows = []
    try:
        headers = {
            "User-Agent": UA_CHROME,
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.luckyseat.com/",
            "Origin": "https://www.luckyseat.com",
            "Accept-Language": "en-US,en;q=0.9",
        }
        resp = _SESSION.get(
            "https://www.luckyseat.com/api/showmanagement/getshowlist",
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        raw_shows = resp.json()
        if isinstance(raw_shows, list) and len(raw_shows) > 0:
            for s in raw_shows:
                city = (s.get("city") or "").lower()
                if "new york" not in city and "broadway" not in city and "ny" not in city:
                    continue
                if not s.get("isActive") or s.get("isTempClosed"):
                    continue
                shows.append({
                    "name": s.get("showName"),
                    "venue": s.get("eventLocation"),
                    "price": s.get("priceAndFeesTotal"),
                    "url": f"https://www.luckyseat.com/shows/{s.get('showAlias')}" if s.get("showAlias") else "https://www.luckyseat.com/",
                })
            if shows:
                for save_path in (LUCKYSEAT_CACHE_FILE, LUCKYSEAT_COMMITTED_FILE):
                    try:
                        os.makedirs(os.path.dirname(save_path), exist_ok=True)
                        with open(save_path, "w", encoding="utf-8") as f:
                            json.dump(shows, f, indent=2)
                    except Exception:
                        pass
    except Exception:
        pass

    if not shows and disk_data:
        shows = disk_data

    if not shows:
        try:
            events_json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")
            if os.path.exists(events_json_path):
                with open(events_json_path, "r", encoding="utf-8") as f:
                    candidate = json.load(f).get("luckyseat")
                    if isinstance(candidate, list) and len(candidate) > 0:
                        shows = candidate
        except Exception:
            pass

    if not shows:
        shows = list(LUCKYSEAT_FALLBACK_SHOWS)

    _luckyseat_cache["data"] = shows
    _luckyseat_cache["ts"] = time.time()
    return shows


# --- Scrapers ---

_JS_STR = r'"((?:[^"\\]|\\.)*)"'
_DONYC_EVENT_RE = re.compile(
    r'\{id:(\d+),type:"event",(?:[a-z_]+:(?:null|true|false|\d+|"(?:[^"\\]|\\.)*"),){0,6}?title:' + _JS_STR + r',permalink:' + _JS_STR + r'(.*?)venue:\{id:\d+,title:' + _JS_STR
    + r'(?:,district_id:[^,]*,district_name:(?:' + _JS_STR + r'|null))?(?:,area_id:[^,]*,area_name:(?:' + _JS_STR + r'|null))?',
    re.S,
)


def _js_unquote(s):
    try:
        return json.loads(f'"{s}"')
    except ValueError:
        return s


def _extract_image_url(val):
    """Return a clean http(s) image URL from a string, JSON-LD list, or dict."""
    if not val:
        return None
    if isinstance(val, str):
        u = val.strip()
        return u if u.startswith(("http://", "https://")) else None
    if isinstance(val, list):
        for item in val:
            u = _extract_image_url(item)
            if u:
                return u
        return None
    if isinstance(val, dict):
        for k in ("url", "contentUrl", "src", "landscape", "square", "portrait"):
            u = _extract_image_url(val.get(k))
            if u:
                return u
        orig = val.get("original")
        if isinstance(orig, dict):
            return _extract_image_url(orig.get("url"))
    return None


def _parse_donyc_svelte(page, now):
    """DoNYC's 2026 SvelteKit pages embed their event list as a JS object literal
    (id, title, permalink, tz_adjusted_begin_time, category, genres, venue{title, district})."""
    venue_site = None
    detail_at = page.find("detail:{")
    m = re.search(r'social_links:\[(.*?)\]', page[detail_at:], re.S) if detail_at >= 0 else None
    if m:
        w = re.search(r'label:"Website",href:' + _JS_STR, m.group(1))
        if w and w.group(1).startswith("http"):
            venue_site = _js_unquote(w.group(1))
    events, seen = [], set()
    for em in _DONYC_EVENT_RE.finditer(page):
        _id, title, permalink, body, venue, district, area = em.groups()
        name = re.sub(r"\s{2,}", " ", html.unescape(_js_unquote(title))).strip()
        t = re.search(r'tz_adjusted_begin_time:"([^"]+)"', body)
        if not name or not t:
            continue
        try:
            dt = datetime.fromisoformat(t.group(1)).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now:
            continue
        venue_name = _js_unquote(venue)
        key = (name.lower(), dt.date().isoformat(), venue_name.lower())
        if key in seen:
            continue
        seen.add(key)
        url = venue_site or f"https://www.google.com/search?q={quote_plus(f'{name} {venue_name} NYC')}"
        ev = {"name": name, "date": dt.isoformat(), "url": url, "venue": venue_name, "price": None,
              "_donyc_path": _js_unquote(permalink)}
        cat = re.search(r'category:"([^"]*)"', body)
        genres = re.findall(_JS_STR, (re.search(r'genres:\[(.*?)\]', body) or [None, ""])[1] or "")
        if cat:
            dcat = cat.group(1).lower()
            mapped = {"music": "music", "comedy": "comedy", "nightlife": "clubbing", "theatre": "theater", "theater": "theater",
                      "film": "film", "art": "art", "arts": "art", "food & drink": "food", "sports": "sports",
                      "outdoors": "outdoors", "dance": "dance", "family": "family", "books": "books"}.get(dcat)
            if mapped:
                ev["category"] = mapped
        if genres:
            g = next((map_native_genre(_js_unquote(x)) for x in genres if map_native_genre(_js_unquote(x))), None)
            if g:
                ev["genre"] = g
        if district:
            ev["neighborhood"] = _js_unquote(district)
        borough = _donyc_pin_borough(venue_name, _donyc_area_borough(_js_unquote(area) if area else ""))
        if borough:
            ev["borough"] = borough
        img_m = re.search(r'(?:image|poster|thumbnail|photo_url):"(https?://[^"]+)"', body)
        if img_m:
            ev["image"] = _js_unquote(img_m.group(1))
        events.append(ev)
    return events


_DONYC_MANHATTAN_AREAS = ("manhattan", "east village", "noho", "chelsea", "upper west side", "upper east side",
                          "greenwich village", "harlem", "washington heights", "soho", "tribeca", "lower east side",
                          "midtown", "flatiron", "gramercy", "murray hill", "inwood", "financial district")


def _donyc_pin_borough(venue_name, area_borough):
    """DoNYC files some venues under the wrong borough: Elsewhere (Bushwick) as Queens, UBS Arena
    (Elmont, outside the city) as Queens. When its area names a borough and our venue pin puts the
    venue somewhere else, the pin wins ("other" outside the city). Area labels that are already
    "other" or missing are left alone: a pin for a common name ("Grace Church") could be the wrong one."""
    if area_borough in (None, "other"):
        return area_borough
    geo = venues_geo.resolve_event_geo({"venue": venue_name or ""})
    if not geo or geo.get("lat") is None:
        return area_borough
    return nyc_geo.borough_at(geo["lat"], geo["lng"]) or "other"


def _donyc_area_borough(area):
    """DoNYC's venue area ("Brooklyn", "Midtown Manhattan", "East Village / NoHo", "New Jersey")
    as a borough key, "other" for outside the city, or None."""
    a = (area or "").strip().lower()
    if not a:
        return None
    if a in ("brooklyn", "queens"):
        return a
    if a in ("the bronx", "bronx"):
        return "bronx"
    if a == "staten island":
        return "staten_island"
    if any(k in a for k in _DONYC_MANHATTAN_AREAS):
        return "manhattan"
    if any(k in a for k in ("new jersey", "long island", "westchester", "connecticut", "hudson valley")):
        return "other"
    return None


# DoNYC's list pages have no prices or ticket links, and there's no batch request for them: each
# event has its own small data file. Only events no other source lists are looked up, soonest
# first, and each answer is kept for days, so a run fetches little beyond what's new.
DONYC_DETAILS_PATH = os.path.join(CACHE_DIR, "_donyc_details.json")
DONYC_DETAILS_PER_RUN = 300
DONYC_DETAIL_TTL = 5 * 86400
_DONYC_PRICE_RE = re.compile(r"\$\s?\d+(?:[.,]\d+)*(?:\s*[-\u2013]\s*\$?\s?\d+(?:[.,]\d+)*)?")


def _donyc_detail(path, ua, host="donyc.com"):
    """{"url", "info", "free", "sold_out"} from an event's data file, or None if it has none.
    host: another DoStuff city site (do312.com for Chicago)."""
    resp = _SESSION.get(f"https://{host}{path}/__data.json", headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    nodes = [n for n in resp.json().get("nodes") or [] if n and n.get("type") == "data"]
    data = nodes[-1].get("data") if nodes else None
    event = next((x for x in data or [] if isinstance(x, dict) and "buy_tickets" in x), None)
    if not event:
        return None

    def value(key):  # SvelteKit flattens the page's data: a field holds the index of its value
        i = event.get(key)
        return data[i] if isinstance(i, int) and 0 <= i < len(data) else None

    url = value("buy_tickets")
    return {"url": url if isinstance(url, str) and url.startswith("http") else None,
            "info": value("ticket_info") if isinstance(value("ticket_info"), str) else None,
            "free": value("free_event") is True, "sold_out": value("tickets_sold_out") is True}


_SLUG_FILLER = frozenset((
    "tickets", "ticket", "event", "events", "show", "shows", "live", "night", "with", "presents",
    "january", "february", "march", "april", "june", "july", "august", "september", "october",
    "november", "december", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "brooklyn", "york", "manhattan", "queens", "bronx", "staten", "island", "nyc",
))


def _slug_contradicts_title(url, name):
    """True when a link's page name is about something else: doNYC has paired Film Forum's
    "threeASFOUR: FULL CIRCLE Q&A" with .../events/event/the-flowers-of-st-francis-november-26.
    Only a wordy slug (two or more real words) that shares none of them with the title counts."""
    slug = urlparse(url or "").path.rstrip("/").rsplit("/", 1)[-1].lower()
    words = set(re.findall(r"[a-z]{4,}", slug)) - _SLUG_FILLER
    if len(words) < 2:
        return False
    title = set(re.findall(r"[a-z]{4,}", (name or "").lower()))
    return not words & title


# doNYC lists Jazz at Lincoln Center (Dizzy's, Rose Theater, Appel Room) tickets as
# jazz.org/<production>/<performance>, which 404s; the same path works on ticketing.jazz.org.
_JAZZ_ORG_TICKET_RE = re.compile(r"^https?://(?:www\.)?jazz\.org/(\d+(?:/\d+)?/?(?:[?#].*)?)$")


def _fix_ticket_link(url):
    """A ticket link with a known dead pattern rewritten to the page that works."""
    m = _JAZZ_ORG_TICKET_RE.match(url or "")
    return f"https://ticketing.jazz.org/{m.group(1)}" if m else url


def _apply_donyc_detail(e, detail):
    if (detail.get("url") and "donyc.com" not in detail["url"]
            and not _slug_contradicts_title(detail["url"], e.get("name"))):
        e["url"] = e["ticket_url"] = _fix_ticket_link(detail["url"])
    if not e.get("price"):
        m = _DONYC_PRICE_RE.search(detail.get("info") or "")
        e["price"] = "Free" if detail.get("free") else (m.group(0).replace(" ", "") if m else None)
    if detail.get("sold_out"):
        e["sold_out"] = True


def _enrich_donyc_events(results, ua=None, limit=None, path=None):
    """Give DoNYC-only events their real ticket link and price. Runs once, after every source."""
    ua = ua or UA_CHROME
    limit = DONYC_DETAILS_PER_RUN if limit is None else limit
    path = path or DONYC_DETAILS_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    key = lambda e: ((e.get("name") or "").strip().lower(), (e.get("date") or "")[:10])
    is_donyc = lambda r: "donyc.com" in (r.get("url") or "")
    elsewhere = {key(e) for r in results if not is_donyc(r) for e in r.get("events") or []}
    by_path, wanted = {}, []
    for r in results:
        if not is_donyc(r):
            continue
        for e in r.get("events") or []:
            p = e.get("_donyc_path")
            if not p:
                continue
            by_path.setdefault(p, []).append(e)
            fresh = now - (cache.get(p) or {}).get("ts", 0) < DONYC_DETAIL_TTL
            if not fresh and key(e) not in elsewhere and len(by_path[p]) == 1:
                wanted.append((e.get("date") or "", p))
    fetched = 0
    for _when, p in sorted(wanted)[:limit]:
        if _past_run_deadline():
            break
        try:
            cache[p] = dict(_donyc_detail(p, ua) or {}, ts=now)
            fetched += 1
        except SiteRefused:
            break
        except Exception:
            continue  # asked again next run
    applied = 0
    for p, events in by_path.items():
        detail = cache.get(p)
        for e in events:
            e.pop("_donyc_path", None)
            if detail and (detail.get("url") or detail.get("info") or detail.get("free") or detail.get("sold_out")):
                _apply_donyc_detail(e, detail)
                applied += 1
    cache = {p: d for p, d in cache.items() if now - d.get("ts", 0) < 3 * DONYC_DETAIL_TTL}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass
    print(f"DoNYC details: {fetched} fetched, {applied} events improved, {max(len(wanted) - fetched, 0)} left for later runs")
    return fetched


# Feeds whose listings give only a date while each event's own page has the start time in its
# JSON-LD. DanceUS lists ~230 classes and socials a run, all at midnight ("Time TBA") otherwise.
EVENT_TIME_HOSTS = ("danceus.org",)
EVENT_TIMES_PATH = os.path.join(CACHE_DIR, "_event_times.json")
EVENT_TIMES_PER_RUN = 300
EVENT_TIME_TTL = 7 * 86400
_JSONLD_START_RE = re.compile(r'"startDate"\s*:\s*"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)"')


def _event_page_start(url, ua):
    """The first timed JSON-LD startDate on an event's page, as an ISO string, or None."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    if resp.status_code in (403, 429):
        raise SiteRefused(url)
    resp.raise_for_status()
    m = _JSONLD_START_RE.search(resp.text)
    return m.group(1) if m else None


def _local_midnight(date_str):
    try:
        t = datetime.fromisoformat(str(date_str).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=EASTERN)
    t = t.astimezone(EASTERN)
    return t if (t.hour, t.minute) == (0, 0) else None


def _enrich_event_times(results, ua=None, limit=None, path=None, fetch=None):
    """Give date-only events from EVENT_TIME_HOSTS the start time on their own page.
    A page time is used when it falls on the listed day, or on the same weekday (a weekly
    class whose page has rolled on to its next session). Runs once, after every source."""
    ua = ua or UA_CHROME
    limit = EVENT_TIMES_PER_RUN if limit is None else limit
    path = path or EVENT_TIMES_PATH
    fetch = fetch or _event_page_start
    try:
        with open(path, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    today = datetime.now(EASTERN).date()
    todo = []
    for r in results:
        for e in r.get("events") or []:
            url = e.get("url") or ""
            day = _local_midnight(e.get("date"))
            if day and day.date() >= today and any(h in _host_of(url) for h in EVENT_TIME_HOSTS):
                todo.append((day, url, e))
    fetched = applied = 0
    for day, url, _e in sorted(todo, key=lambda x: x[0]):
        if fetched >= limit:
            break
        if url in cache and now - cache[url].get("ts", 0) < EVENT_TIME_TTL:
            continue
        if _past_run_deadline():
            break
        try:
            cache[url] = {"start": fetch(url, ua), "ts": now}
            fetched += 1
        except SiteRefused:
            break
        except Exception:
            continue  # asked again next run
    for day, url, e in todo:
        start = (cache.get(url) or {}).get("start")
        if not start:
            continue
        try:
            t = datetime.fromisoformat(start.replace("Z", "+00:00"))
        except ValueError:
            continue
        t = (t if t.tzinfo else t.replace(tzinfo=EASTERN)).astimezone(EASTERN)
        if t.weekday() == day.weekday() and (t.hour, t.minute) != (0, 0):
            on_day = day.replace(hour=t.hour, minute=t.minute, second=0)
            e["date"] = on_day.astimezone(timezone.utc).isoformat()
            applied += 1
    cache = {u: d for u, d in cache.items() if now - d.get("ts", 0) < 3 * EVENT_TIME_TTL}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass
    print(f"Event times: {fetched} pages fetched, {applied} of {len(todo)} date-only events timed")
    return applied


# --- Lead sources -> primary pages ------------------------------------------------------------
# Aggregators (DoNYC, The Skint, Greenpointers, NYC for FREE) mostly point at the organiser's own page.
# Those pages publish what the lead often lacks: the start time, ticket price, street address and
# coordinates. This pass reads them (schema.org Event data, or a Fever plan page) and fills the gaps.
# Ticketing and social hosts we already cover directly, or that refuse scripts, are skipped.
PRIMARY_LEAD_SOURCES = ("DoNYC", "The Skint", "Greenpointers", "NYC for FREE")
PRIMARY_SKIP_HOSTS = (
    "instagram.com", "facebook.com", "fb.me", "twitter.com", "x.com", "tiktok.com", "youtube.com", "youtu.be", "linktr.ee",
    "bit.ly", "forms.gle", "google.com", "eventbrite.com", "meetup.com", "dice.fm", "ra.co", "ticketmaster.com",
    "seatgeek.com", "partiful.com", "lu.ma", "allevents.in", "songkick.com", "kyd.to", "tixr.com", "axs.com",
    "etix.com", "ticketweb.com", "donyc.com", "theskint.com", "secretnyc.co", "nycforfree.co", "venmo.com", "paypal.com",
)
PRIMARY_PAGES_PATH = os.path.join(CACHE_DIR, "_primary_pages.json")
PRIMARY_PAGES_PER_RUN = 150
PRIMARY_PAGES_TTL = 5 * 86400
_VAGUE_PRICES = {"", "check link", "special offer", "free / various", "various", "varies", "see link", "tbd"}


def _primary_candidate(url):
    host = _host_of(url or "").removeprefix("www.")
    return bool(host) and (url or "").startswith("http") and not _host_matches(host, PRIMARY_SKIP_HOSTS)


def _primary_page_entries(url, ua):
    """What an event's own page publishes, as compact entries: the Fever plan's next session, or every
    schema.org Event on the page (a venue calendar lists several, so callers match on the day)."""
    status, text = fetch_text(url, headers={"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"})
    if _FEVER_MID_RE.match(url):
        fever = _fever_plan_event(text, url)
        return [fever] if fever else []
    entries = []
    for ev in _extract_jsonld_events(BeautifulSoup(text, "html.parser"), url):
        entry = _jsonld_event_to_entry(ev, url)
        if not entry or not entry.get("name"):
            continue
        end = _local_iso_to_utc(ev.get("endDate"))
        if end:
            entry["end"] = end.isoformat()
        entries.append(entry)
        if len(entries) >= 12:
            break
    return entries


def _enrich_from_primary_pages(results, ua=None, limit=None, path=None, fetch=None):
    """Fill gaps in lead-source listings from the primary page their link points at. A page entry is used
    only when it is on the listing's day; it supplies a start time when the lead gave none (midnight, or a
    time it guessed), a price when the lead's is vague or missing, and the address, coordinates, end time and
    description when missing. Names, venues and links stay as the lead gave them."""
    ua = ua or UA_CHROME
    limit = PRIMARY_PAGES_PER_RUN if limit is None else limit
    path = path or PRIMARY_PAGES_PATH
    fetch = fetch or _primary_page_entries
    try:
        with open(path, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now, today = time.time(), datetime.now(EASTERN).date()
    todo = []
    for r in results:
        if not str(r.get("venue") or "").startswith(PRIMARY_LEAD_SOURCES):
            continue
        for e in r.get("events") or []:
            url = (e.get("url") or "").split("#")[0]
            try:
                when = datetime.fromisoformat(e["date"]).astimezone(EASTERN) if e.get("date") else None
            except (TypeError, ValueError):
                when = None
            if when and when.date() >= today and _primary_candidate(url):
                todo.append((when, url, e))
    todo.sort(key=lambda x: x[0])
    to_fetch, seen_urls = [], set()
    for _when, url, _e in todo:
        if len(to_fetch) >= limit:
            break
        if url in seen_urls or (url in cache and now - cache[url].get("ts", 0) < PRIMARY_PAGES_TTL):
            continue
        seen_urls.add(url)
        to_fetch.append(url)

    def _get_one(url):
        if _past_run_deadline():
            return url, None, False
        try:
            return url, fetch(url, ua), False
        except SiteRefused:
            return url, [], True
        except Exception:
            return url, None, False

    fetched = applied = 0
    workers = 8 if fetch is _primary_page_entries and len(to_fetch) > 1 else 1
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            fetch_results = list(ex.map(_get_one, to_fetch))
    else:
        fetch_results = [_get_one(u) for u in to_fetch]
    for url, entries, refused in fetch_results:
        if refused:
            cache[url] = {"ts": now, "entries": []}
        elif entries is not None:
            cache[url] = {"ts": now, "entries": entries}
            fetched += 1
    for when, url, e in todo:
        entries = [x for x in (cache.get(url) or {}).get("entries") or [] if x.get("date")]
        same_day = []
        for x in entries:
            try:
                t = datetime.fromisoformat(x["date"]).astimezone(EASTERN)
            except ValueError:
                continue
            if t.date() == when.date():
                same_day.append((abs((t - when).total_seconds()), t, x))
        if not same_day:
            continue
        _gap, t, x = min(same_day, key=lambda y: y[0])
        changed = False
        if (when.hour, when.minute) == (0, 0) or e.get("_time_guess"):
            if (t.hour, t.minute) != (0, 0) and (t != when):
                e["date"] = t.astimezone(timezone.utc).isoformat()
                changed = True
            e.pop("_time_guess", None)
        if x.get("price") and str(e.get("price") or "").strip().lower() in _VAGUE_PRICES:
            e["price"] = x["price"]
            changed = True
        for key in ("address", "lat", "lng", "end", "description"):
            if x.get(key) and not e.get(key):
                e[key] = x[key]
                changed = True
        if not e.get("venue") and x.get("venue"):
            e["venue"] = x["venue"]
            changed = True
        applied += changed
    cache = {u: d for u, d in cache.items() if now - d.get("ts", 0) < 3 * PRIMARY_PAGES_TTL}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass
    print(f"Primary pages: {fetched} fetched, {applied} of {len(todo)} lead listings enriched")
    return applied


# --- AllEvents -> the seller's own page -------------------------------------------------------
# AllEvents is mostly a middleman: its event pages carry the real ticket link (wrapped in an affiliate
# redirect) and say where the event came from ('event_origin': 'eventbrite'). Linking to the seller gives
# us the real price and sold-out state (Eventbrite's event API) and lets duplicates merge on one URL.
ALLEVENTS_LINKS_PATH = os.path.join(CACHE_DIR, "_allevents_links.json")
EVENTBRITE_EVENTS_PATH = os.path.join(CACHE_DIR, "_eventbrite_events.json")
ALLEVENTS_PAGES_PER_RUN = 200
ALLEVENTS_REFUSAL_RETRIES = 3
ALLEVENTS_REFUSAL_BACKOFF = 60
# AllEvents imports resale listings (event_origin "ticket-network", "vividseats"), whose dates and times
# are often wrong (John Scofield a day early). The direct sources list the real show.
_ALLEVENTS_RESALE_ORIGINS = ("ticket-network", "ticketnetwork", "vividseats", "vivid-seats", "stubhub", "tickpick",
                             "seatgeek", "gametime", "viagogo")
EVENTBRITE_DETAILS_PER_RUN = 150
ALLEVENTS_LINK_TTL = 14 * 86400
EVENTBRITE_DETAIL_TTL = 2 * 86400
# Never a destination: AllEvents/Facebook themselves.
_NOT_A_SELLER_HOSTS = ("allevents.in", "facebook.com", "fb.me")
# Resale marketplaces AllEvents' affiliate links often wrap. Used directly (unwrapped, no tracking) when there
# is nothing better, but any primary seller ranks above them.
_RESALE_HOSTS = ("vividseats.com", "ticketnetwork.com", "stubhub.com", "tickpick.com", "gametime.co", "viagogo.com",
                 "ticketsmarter.com", "razorgator.com", "ticketliquidator.com", "seatgeek.com", "ticketsatwork.com", "ticketcity.com",
                 "edgetix.us", "boxofficeticketsales.com", "onlineseats.com", "ticketsonsale.com", "ticketclub.com")
_EB_EVENT_ID_RE = re.compile(r"eventbrite\.[a-z.]+/e/(?:[^/?#]*-)?(\d{9,})")
# AllEvents files an Eventbrite import under the Eventbrite id with "10000" in front
# (allevents.in/new-york/gratitude-through-music/100002000600156924 is eventbrite.com/e/2000600156924),
# so most listings can be relinked without reading their page.
_ALLEVENTS_EB_ID_RE = re.compile(r"allevents\.in/.+/10000([1-9]\d{10,13})/?(?:[?#].*)?$")
# Member organizations' own chapter events (a sorority's bowling night): not public events.
_MEMBER_ORG_RE = re.compile(r"\b(?:sorority|fraternity)\b|\balumn(?:ae|i)\s+chapter\b", re.I)


def allevents_eventbrite_url(url):
    """The Eventbrite page an AllEvents listing was imported from, when its id says so; else None."""
    m = _ALLEVENTS_EB_ID_RE.search(url or "")
    return f"https://www.eventbrite.com/e/{m.group(1)}" if m else None


def _allevents_host(page):
    """The organizer AllEvents names in the event page's JSON-LD, or None."""
    m = re.search(r'"organizer":\s*\[?\s*\{[^{}]*?"name":\s*"((?:[^"\\]|\\.)*)"', page or "")
    if not m:
        return None
    try:
        return json.loads(f'"{m.group(1)}"').strip() or None
    except ValueError:
        return m.group(1).strip() or None
_TICKET_TRACKING_RE = re.compile(r"^(utm_|fbclid|gclid|mc_|aff|affiliate|ref$|ref_|source$|_ga|igshid|aff$)", re.I)


def _clean_ticket_url(url):
    """The seller's URL without tracking. Eventbrite event URLs lose their query entirely."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host.startswith("eventbrite.") and "/e/" in parsed.path:
        return urlunparse(("https", "www.eventbrite.com", parsed.path.rstrip("/"), "", "", ""))
    query = [(k, v) for k, v in parse_qsl(parsed.query) if not _TICKET_TRACKING_RE.match(k)]
    return urlunparse(parsed._replace(query=urlencode(query), fragment=""))


def _allevents_ticket_link(page):
    """(origin, seller's URL or None) from an AllEvents event page. The ticket URL sits in an affiliate
    wrapper (...&u=https%3A%2F%2Fwww.eventbrite.com%2Fe%2F...); Facebook and AllEvents' own pages don't count."""
    origin = re.search(r"'event_origin':\s*'([^']*)'", page)
    candidates = []
    ext = re.search(r"external_ticket_url'\]\s*=\s*\"([^\"]+)\"", page)
    if ext:
        candidates.append(ext.group(1).replace("\\/", "/"))
    candidates.extend(unquote(m) for m in re.findall(r"[?&]u=(https?%3A%2F%2F[^\"'&\s<>]+)", page))
    seen, real = set(), []
    for raw in candidates:
        wrapped = parse_qs(urlparse(raw).query).get("u")
        url = unquote(wrapped[0]) if wrapped and wrapped[0].startswith("http") else raw
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not url.startswith("http") or not host or url in seen or _host_matches(host, _NOT_A_SELLER_HOSTS):
            continue
        if _host_matches(host, _RESALE_HOSTS):
            continue  # resale marketplaces relist with their own (often wrong) dates and markups
        seen.add(url)
        real.append(_clean_ticket_url(url))
    # Eventbrite first (price and sold-out come from its API), other primary sellers next.
    real.sort(key=lambda u: 0 if "eventbrite." in u else 1)
    return (origin.group(1) if origin else None), (real[0] if real else None)


def _eventbrite_event_details(event_id, ua):
    """Price text and sold-out flag for one Eventbrite event from the public v3 API."""
    resp = _SESSION.get(f"https://www.eventbrite.com/api/v3/events/{event_id}/?expand=ticket_availability,organizer",
                        headers={"User-Agent": ua, "Accept": "application/json"}, timeout=12)
    resp.raise_for_status()
    ev = resp.json()
    return {"price": _eb_price(ev), **_eb_availability(ev), "status": ev.get("status"), "organizer_id": ev.get("organizer_id"),
            "organizer_name": ((ev.get("organizer") or {}).get("name") or "").strip() or None,
            "category_id": ev.get("category_id")}


def _resolve_allevents_links(results, ua=None, page_limit=None, detail_limit=None, links_path=None, details_path=None,
                             fetch=None, details=None):
    """Point AllEvents listings at the seller's own page when AllEvents says where the event came from, and
    take price and sold-out from Eventbrite when that's the seller. Soonest events first, within a per-run
    budget; answers are cached (links two weeks, Eventbrite details two days). Runs after every source."""
    ua = ua or UA_CHROME
    page_limit = ALLEVENTS_PAGES_PER_RUN if page_limit is None else page_limit
    detail_limit = EVENTBRITE_DETAILS_PER_RUN if detail_limit is None else detail_limit
    links_path, details_path = links_path or ALLEVENTS_LINKS_PATH, details_path or EVENTBRITE_EVENTS_PATH
    fetch = fetch or (lambda url: fetch_text(url, headers={"User-Agent": ua})[1])
    details = details or _eventbrite_event_details

    def _load(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    links, eb = _load(links_path), _load(details_path)
    now, today = time.time(), datetime.now(EASTERN).date()
    todo = []
    for r in results:
        if not str(r.get("venue") or "").startswith("AllEvents"):
            continue
        for e in r.get("events") or []:
            url = e.get("url") or ""
            try:
                when = datetime.fromisoformat(e["date"]).astimezone(EASTERN) if e.get("date") else None
            except (TypeError, ValueError):
                when = None
            if when and when.date() >= today and _host_of(url).removeprefix("www.") == "allevents.in":
                todo.append((when, url, e))
    todo.sort(key=lambda x: x[0])

    pages = refusals = derived = 0
    for _when, url, _e in todo:
        if url in links and now - links[url].get("ts", 0) < ALLEVENTS_LINK_TTL:
            continue
        eb_url = allevents_eventbrite_url(url)
        if eb_url:  # no page read needed; the Eventbrite API gives price, sold-out and organizer
            links[url] = {"ts": now, "origin": "eventbrite", "ticket": eb_url}
            derived += 1
            continue
        if pages >= page_limit or refusals > ALLEVENTS_REFUSAL_RETRIES or _past_run_deadline():
            continue  # ids can still be relinked without a page read
        try:
            page = fetch(url)
            origin, ticket = _allevents_ticket_link(page)
            links[url] = {"ts": now, "origin": origin, "ticket": ticket, "host": _allevents_host(page)}
            pages += 1
        except SiteRefused:
            # AllEvents rate-limits after ~150 pages; one refusal used to end relinking for the
            # run, so most listings never got a seller link. Back off and resume a few times.
            refusals += 1
            if refusals > ALLEVENTS_REFUSAL_RETRIES or _past_run_deadline():
                continue  # stop reading pages; ids can still be relinked
            time.sleep(ALLEVENTS_REFUSAL_BACKOFF)
            HOST_GATE.refused.pop(_host_of(url), None)
            continue
        except Exception:
            continue

    fetched = 0
    for _when, url, _e in todo:
        match = _EB_EVENT_ID_RE.search((links.get(url) or {}).get("ticket") or "")
        if not match or fetched >= detail_limit:
            continue
        event_id = match.group(1)
        if event_id in eb and now - eb[event_id].get("ts", 0) < EVENTBRITE_DETAIL_TTL:
            continue
        if _past_run_deadline():
            break
        try:
            if fetched:
                time.sleep(EVENTBRITE_API_GAP)
            eb[event_id] = {**details(event_id, ua), "ts": now}
            fetched += 1
        except SiteRefused:
            break
        except Exception:
            continue

    def _host_name(url):
        rec = links.get(url) or {}
        match = _EB_EVENT_ID_RE.search(rec.get("ticket") or "")
        return rec.get("host") or ((eb.get(match.group(1)) or {}).get("organizer_name") if match else None) or ""

    resale = {id(e) for _w, url, e in todo if (links.get(url) or {}).get("origin") in _ALLEVENTS_RESALE_ORIGINS}
    members = {id(e) for _w, url, e in todo if _MEMBER_ORG_RE.search(_host_name(url))}
    resale |= members
    if resale:
        for r in results:
            if str(r.get("venue") or "").startswith("AllEvents"):
                r["events"] = [e for e in r.get("events") or [] if id(e) not in resale]
        todo = [t for t in todo if id(t[2]) not in resale]
    relinked = priced = soldout = 0
    for _when, url, e in todo:
        ticket = (links.get(url) or {}).get("ticket")
        if not ticket or _host_matches((urlparse(ticket).hostname or "").lower().removeprefix("www."), _RESALE_HOSTS):
            continue  # links cached before resale sellers were refused
        e["_allevents_url"] = url
        e["url"] = ticket
        relinked += 1
        match = _EB_EVENT_ID_RE.search(ticket)
        info = eb.get(match.group(1)) if match else None
        if not info or info.get("status") in ("canceled", "cancelled"):
            continue
        if info.get("price") and info["price"] != e.get("price"):
            e["price"] = info["price"]
            priced += 1
        if _apply_sold_out(e, info):
            soldout += 1
    for path, data, ttl in ((links_path, links, ALLEVENTS_LINK_TTL), (details_path, eb, EVENTBRITE_DETAIL_TTL)):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in data.items() if now - v.get("ts", 0) < 3 * ttl}, f)
        except OSError:
            pass
    if resale:
        print(f"AllEvents: dropped {len(resale) - len(members)} listings imported from resale sites, "
              f"{len(members)} member-organization events (sororities, fraternities)")
    print(f"AllEvents links: {derived} relinked from Eventbrite ids, {pages} pages read, {fetched} Eventbrite events checked; "
          f"{relinked} of {len(todo)} listings relinked, {priced} priced, {soldout} sold out")
    return relinked


DISCOVERED_ORGANIZERS_PATH = os.path.join(CACHE_DIR, "_eventbrite_discovered_organizers.json")
DISCOVER_NEW_PER_RUN = 25
DISCOVER_MAX_TRACKED = 400
DISCOVER_REJECT_TTL = 30 * 86400


def _discover_eventbrite_organizers(results, details_path=None, path=None, scrape=None, max_new=None, max_total=None,
                                    tracked=None, sleep=time.sleep):
    """Follow the organizers behind Eventbrite events we saw through other sources (AllEvents): once an
    organizer has 2+ upcoming NYC events it is read directly from then on, in this and later runs
    (the file lives in the cached venue folder), without anyone editing eventbrite_organizers.json.
    `scrape(v)` runs one source (default _scrape_one) and returns its result dict; results gain one
    entry per tracked discovered organizer. Rejected organizers are not retried for 30 days."""
    details_path = details_path or EVENTBRITE_EVENTS_PATH
    path = path or DISCOVERED_ORGANIZERS_PATH
    scrape = scrape or _scrape_one
    max_new = DISCOVER_NEW_PER_RUN if max_new is None else max_new
    max_total = DISCOVER_MAX_TRACKED if max_total is None else max_total
    now = time.time()

    def _load(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    eb, found = _load(details_path), _load(path)
    if tracked is None:
        # Listed, excluded, or awaiting review in eventbrite_organizers.json: never auto-followed.
        tracked = {oid for _k, oid, _n, _c in _load_eventbrite_organizers()}
        try:
            with open(EVENTBRITE_ORGANIZERS_FILE, "r", encoding="utf-8") as f:
                listed = json.load(f)
            tracked |= {str(x.get("id")) for key in ("excluded", "pending") for x in listed.get(key) or []}
        except (OSError, ValueError):
            pass
    cats = {}
    for r in results:
        for e in r.get("events") or []:
            m = _EB_EVENT_ID_RE.search(e.get("url") or "")
            if m:
                cats.setdefault(m.group(1), e.get("category"))

    # organizer id -> (name, a category from one of its events)
    candidates = {}
    for event_id, info in eb.items():
        oid = str(info.get("organizer_id") or "")
        if oid.isdigit() and oid not in tracked and oid not in candidates:
            candidates[oid] = (info.get("organizer_name"), cats.get(event_id))

    def _source(oid, name, cat):
        return {"name": name or f"Eventbrite organizer {oid}", "url": f"https://www.eventbrite.com/api/v3/organizers/{oid}/events/",
                "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": cat or "community"}

    def _hold(oid, name, events):
        """Vendor-looking organizers (vendor_signals) are not published; they are rechecked after
        DISCOVER_REJECT_TTL, or approved by adding them to eventbrite_organizers.json."""
        reasons = vendor_signals(name, [e.get("name") for e in events])
        if reasons:
            found[oid] = {"status": "held", "name": name, "reasons": reasons, "ts": now}
            held.append(f"{name} ({oid}): {'; '.join(reasons)}")
        return bool(reasons)

    added = tried = 0
    held = []
    # An organizer later listed or excluded in the JSON file is no longer followed from here.
    kept = [oid for oid, rec in found.items() if rec.get("status") == "ok" and oid not in tracked]
    for oid, (name, cat) in sorted(candidates.items()):
        rec = found.get(oid)
        if rec and (rec.get("status") == "ok" or now - rec.get("ts", 0) < DISCOVER_REJECT_TTL):
            continue
        if tried >= max_new or len(kept) >= max_total or _past_run_deadline():
            break
        if tried:
            sleep(EVENTBRITE_API_GAP)
        tried += 1
        res = scrape(_source(oid, name, cat))
        if res.get("error") and not res.get("events"):
            continue  # transient: try again next run
        if len(res.get("events") or []) >= 2:
            if _hold(oid, res["venue"], res["events"]):
                continue
            found[oid] = {"status": "ok", "name": res["venue"], "category": cat or "community", "ts": now}
            kept.append(oid)
            added += 1
        else:
            found[oid] = {"status": "rejected", "ts": now}

    live = 0
    for oid in kept:
        rec = found[oid]
        res = scrape(_source(oid, rec.get("name"), rec.get("category")))
        if not res.get("cached"):
            sleep(EVENTBRITE_API_GAP)  # a live fetch: keep to the Eventbrite lane's pace
        if res.get("events") and not _hold(oid, rec.get("name") or res.get("venue"), res["events"]):
            results.append(res)
            live += len(res["events"])
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in found.items() if v.get("status") == "ok" or now - v.get("ts", 0) < DISCOVER_REJECT_TTL}, f)
    except OSError:
        pass
    tracked_now = sum(1 for oid in kept if found[oid].get("status") == "ok")
    print(f"Eventbrite organizers followed from AllEvents: {added} new of {tried} tried; {tracked_now} tracked, {live} events")
    for line in held:
        print(f"  held for review (looks like a vendor): {line}")
    return added


def _report_pin_disagreements(results, limit=10):
    """Print the curated venue pins that listings from two or more feeds contradict (a stale
    address, a second location sharing one name). The pins are hand-kept, so this only reports;
    fix them in venues_geo.py. scripts/audit_venue_pins.py prints the full list from events.json."""
    import venues_geo
    rows = venues_geo.audit_venue_pins(results)
    if not rows:
        return rows
    print(f"venue pins the feeds disagree with: {len(rows)}")
    for r in rows[:limit]:
        ex = r["examples"][0]
        print(f"  {r['venue']} (pin: {r['address']}): {r['listings']} listings from {', '.join(r['sources'][:4])}; "
              f"e.g. {ex['name']!r}: {ex['why']}")
    return rows


def _report_allevents_overlap(results):
    """How much of AllEvents the direct sources already cover, by Eventbrite event id, so AllEvents can
    be dropped once its listings mostly come from elsewhere (followed organizers, venue feeds)."""
    direct, ae = set(), []
    for r in results:
        is_ae = str(r.get("venue") or "").startswith("AllEvents")
        for e in r.get("events") or []:
            m = _EB_EVENT_ID_RE.search(e.get("url") or "")
            if is_ae:
                ae.append(m.group(1) if m else None)
            elif m:
                direct.add(m.group(1))
    eb_ids = [i for i in ae if i]
    covered = sum(1 for i in eb_ids if i in direct)
    print(f"AllEvents overlap: {len(ae)} listings, {len(eb_ids)} on Eventbrite, "
          f"{covered} of those also from a direct Eventbrite source; {len(ae) - len(eb_ids)} not on Eventbrite")
    return covered, len(eb_ids), len(ae)


def scrape_donyc(url, ua):
    """DoNYC venue & category scraper. Reads the event list embedded in the SvelteKit page;
    falls back to the older Schema.org microdata markup. Links the venue's own website (or a
    search) rather than doNYC, until _enrich_donyc_events finds the event's ticket link. A venue
    page stops at the next 10 events, so a venue with its own readable calendar shouldn't use this.
    """
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        page = resp.text
    except Exception:
        return []
    svelte_events = _parse_donyc_svelte(page, datetime.now(timezone.utc))
    if svelte_events or "__sveltekit" in page:
        return svelte_events
    soup = BeautifulSoup(page, "html.parser")
    events = []
    now = datetime.now(timezone.utc)
    seen = set()

    # Discover official venue website if available on venue landing page
    venue_site = None
    site_el = soup.select_one(".ds-detail-website a, [itemprop='sameAs']")
    if site_el and site_el.get("href"):
        cand_site = site_el["href"].strip()
        if cand_site.startswith("http") and not any(d in cand_site for d in ["donyc.com", "doubleclick.net"]):
            venue_site = cand_site

    for card in soup.select('[itemprop="event"]'):
        name_el = card.find(itemprop="name")
        date_el = card.find(itemprop="startDate")
        loc_el = card.find(itemprop="location")
        if not name_el or not date_el:
            continue
        name = name_el.get_text(strip=True)
        iso = date_el.get("content", "")
        iso = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso)
        try:
            dt = datetime.fromisoformat(iso).astimezone(timezone.utc)
        except (ValueError, AttributeError):
            continue
        if dt < now:
            continue
        venue_name = None
        if loc_el:
            vn = loc_el.find(itemprop="name")
            venue_name = vn.get_text(strip=True) if vn else None

        # Extract direct ticketing/source link
        ticket_url = None
        offer_el = card.find(itemprop="offers")
        tix_btn = card.select_one(".ds-buy-tix, a[class*='buy-tix'], a[class*='ticket']")
        raw_tix = ""
        if offer_el:
            meta_url = offer_el.find("meta", itemprop="url")
            if meta_url and meta_url.get("content"):
                raw_tix = meta_url.get("content")
        if not raw_tix and tix_btn:
            raw_tix = tix_btn.get("href") or ""

        if raw_tix:
            try:
                parsed = urlparse(raw_tix)
                qs = parse_qs(parsed.query)
                for dest_key in ("u", "url", "redirect", "dest", "target"):
                    if dest_key in qs and qs[dest_key] and qs[dest_key][0].startswith("http"):
                        raw_tix = qs[dest_key][0]
                        parsed = urlparse(raw_tix)
                        qs = parse_qs(parsed.query)
                        break
                clean_qs = {k: v for k, v in qs.items() if not k.startswith("utm_") and k not in ("cid", "pid", "SharedId")}
                new_q = urlencode(clean_qs, doseq=True)
                cleaned = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_q, parsed.fragment))
                if cleaned.startswith("http") and not any(d in cleaned for d in ["donyc.com", "doubleclick.net"]):
                    ticket_url = cleaned
            except Exception:
                if raw_tix.startswith("http") and not any(d in raw_tix for d in ["donyc.com", "doubleclick.net"]):
                    ticket_url = raw_tix

        # Direct reference priority: direct ticket link > venue official website > search link
        primary_url = ticket_url or venue_site
        if not primary_url:
            v_label = venue_name or ""
            q_str = f"{name} {v_label} NYC".strip()
            primary_url = f"https://www.google.com/search?q={quote_plus(q_str)}"

        key = (name.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        ev_dict = {
            "name": name,
            "date": dt.isoformat(),
            "url": primary_url,
            "venue": venue_name,
            "price": None,
        }
        if ticket_url:
            ev_dict["ticket_url"] = ticket_url
        events.append(ev_dict)
    return events


def scrape_donyc_calendar(url, ua):
    """DoNYC citywide day listings (~20 events/page, up to ~16 pages on a weekend): up to 24 pages
    a day for the next two weeks and 16 after (stops at the first empty page). Three pages in
    flight with light pacing."""
    from concurrent.futures import ThreadPoolExecutor
    now = datetime.now(EASTERN)
    jobs = []
    for i in range(HORIZON_DAYS):
        d = now.date() + timedelta(days=i)
        jobs.append((f"https://donyc.com/events/{d.year}/{d.month:02d}/{d.day:02d}", 24 if i < 14 else 16))

    def day(job):
        base, max_pages = job
        out = []
        for page in range(1, max_pages + 1):
            time.sleep(0.3)  # gentle pacing; DoStuff's origin returns 521s under bursts
            try:
                got = scrape_donyc(base if page == 1 else f"{base}?page={page}", ua)
            except Exception:
                break
            if not got:
                break
            out.extend(got)
        return out

    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for day_events in ex.map(day, jobs):
            for e in day_events:
                key = (e["name"].lower(), (e.get("date") or "")[:10], (e.get("venue") or "").lower())
                if key not in seen:
                    seen.add(key)
                    events.append(e)
    return events


_PERMIT_TYPES = ("Parade", "Athletic Race / Tour", "Single Block Festival", "Street Festival", "Block Party")


def scrape_nyc_permitted_events(url, ua):
    """NYC Open Data "NYC Permitted Event Information" (tvpp-9vvx): parades, races, street and
    block festivals. Other permit types are lawn closures, field bookings and filming."""
    now = datetime.now(EASTERN)
    where = (f"start_date_time >= '{now.strftime('%Y-%m-%dT00:00:00')}' AND start_date_time < "
             f"'{(now + timedelta(days=HORIZON_DAYS)).strftime('%Y-%m-%dT00:00:00')}' AND event_type in ("
             + ",".join(f"'{t}'" for t in _PERMIT_TYPES) + ")")
    resp = _SESSION.get(url, params={"$where": where, "$order": "start_date_time", "$limit": 2000},
                        headers={"User-Agent": ua, "Accept": "application/json"}, timeout=30)
    resp.raise_for_status()
    events, seen = [], set()
    for row in resp.json():
        name = re.sub(r"\s+", " ", (row.get("event_name") or "")).strip()
        start = row.get("start_date_time")
        if not name or not start or name.lower() in ("closed", "n/a"):
            continue
        if name.isupper():
            name = name.title()
        try:
            dt = datetime.fromisoformat(start).replace(tzinfo=EASTERN)
        except ValueError:
            continue
        key = (name.lower(), dt.date())
        if key in seen:  # one permit row per street segment
            continue
        seen.add(key)
        loc = re.sub(r"\s+", " ", (row.get("event_location") or "")).split(",")[0].strip()
        borough = (row.get("event_borough") or "").strip()
        etype = row.get("event_type") or ""
        cat = "sports" if etype == "Athletic Race / Tour" else "community"
        events.append({
            "name": name,
            "date": dt.isoformat(),
            "url": f"https://www.google.com/search?q={quote_plus(f'{name} {borough} NYC')}",
            "venue": f"{loc.title()}, {borough}" if loc else borough or "New York",
            "price": "Free",
            "category": guess_category(name, cat),
            "description": f"{etype} (NYC event permit)",
        })
    return events


def scrape_the_skint(url, ua):
    """The Skint — NYC's legendary daily free and cheap cultural events blog."""
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    try:
        resp = _SESSION.get("https://theskint.com/feed/", headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content, "html.parser")
    except Exception:
        return events

    day_map = {
        "mon": 0, "monday": 0,
        "tue": 1, "tues": 1, "tuesday": 1,
        "wed": 2, "wednesday": 2,
        "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
        "fri": 4, "friday": 4,
        "sat": 5, "saturday": 5,
        "sun": 6, "sunday": 6,
    }

    def _parse_time(time_str):
        m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_str, re.I)
        if not m:
            m_range = re.search(r"(\d{1,2})\s*-\s*\d{1,2}\s*(am|pm)", time_str, re.I)
            if m_range:
                hour = int(m_range.group(1))
                ampm = m_range.group(2).lower()
                if ampm == "pm" and hour != 12 and hour < 8:
                    hour += 12
                return hour, 0
            return 19, 0
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        ampm = m.group(3).lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        return hour, minute

    def _clean_title(t):
        t = (t or "").strip()
        t = re.sub(r"^(?:►\s*)?(?:the\s+)?", "", t, flags=re.I)
        t = t.rstrip(" :.-")
        if not t:
            return ""
        return t[:1].upper() + t[1:]

    def _extract_venue(rest, ev_title):
        low_t = ev_title.lower()
        low_r = rest.lower()
        if "tompkins square" in low_t or "tompkins square" in low_r:
            return "Tompkins Square Park (East Village)"
        if "washington square" in low_t or "washington square" in low_r:
            return "Garibaldi Plaza, Washington Square Park (Greenwich Village)"
        if "carl schurz" in low_t or "carl schurz" in low_r:
            return "Carl Schurz Park (Upper East Side)"
        if "smorgasburg" in low_t or "smorgasburg" in low_r:
            return "Smorgasburg (Williamsburg / Prospect Park)"
        if "gowanus open studios" in low_t:
            return "Gowanus Open Studios (Gowanus)"
        if "metropolitan pavilion" in low_r:
            return "Metropolitan Pavilion (Chelsea)"
        if "industry city" in low_r:
            return "Industry City (Sunset Park)"
        if "royal palms" in low_r:
            return "Royal Palms Shuffleboard Club (Gowanus)"
        if "littlefield" in low_r:
            return "Littlefield (Gowanus)"
        if "caveat" in low_r:
            return "Caveat (Lower East Side)"
        if "p+t knitwear" in low_r or "p&t knitwear" in low_r:
            return "P&T Knitwear (Lower East Side)"
        if "pete’s candy store" in low_r or "petes candy store" in low_r:
            return "Pete's Candy Store (Williamsburg)"
        if "halyards" in low_r:
            return "Halyards (Gowanus)"
        if "union hall" in low_r:
            return "Union Hall (Park Slope)"
        if "young ethel" in low_r:
            return "Young Ethel's (Park Slope)"
        if "the brick theater" in low_r or "brick theater" in low_r:
            return "The Brick Theater (Williamsburg)"
        if "mayday space" in low_r:
            return "Mayday Space (Bushwick)"
        if "cloud city" in low_r:
            return "Cloud City (Williamsburg)"
        if "secret pour" in low_r:
            return "Secret Pour (Bushwick)"
        if "cobra club" in low_r:
            return "The Cobra Club (Bushwick)"
        if "lucky 13 saloon" in low_r:
            return "Lucky 13 Saloon (Gowanus)"
        if "culture lab" in low_r:
            return "Culture Lab LIC (Long Island City)"
        if "sisters" in low_r:
            return "Sisters (Clinton Hill)"
        if "hudson yards" in low_r:
            return "Hudson Yards Public Square & Gardens"
        if "100 sutton" in low_r:
            return "100 Sutton (Greenpoint)"
        if "st. marks theatre" in low_r or "under st. marks" in low_r:
            return "Under St. Marks Theatre (East Village)"
        if "kgb bar" in low_r or "red room" in low_r:
            return "The Red Room at KGB Bar (East Village)"
        if "maria hernandez park" in low_r:
            return "Maria Hernandez Park (Bushwick)"
        if "coney island usa" in low_r or "freak bar" in low_r:
            return "Freak Bar at Coney Island USA"
        if "old stone house" in low_r:
            return "Old Stone House (Park Slope)"
        if "fashion industries" in low_r:
            return "High School of Fashion Industries (Chelsea)"
        if "st. mary the virgin" in low_r:
            return "Church of St. Mary the Virgin (Midtown)"
        if "tishman auditorium" in low_r or "new school" in low_r:
            return "The New School Tishman Auditorium (Greenwich Village)"
        if "open house new york" in low_t:
            return "Citywide (300+ Locations Across NYC)"
        if "flop house" in low_t or "flop house" in low_r:
            return "Flop House Comedy Club (Williamsburg / East Village)"
        if "hoboken" in low_t or "hoboken" in low_r:
            return "Church Square Park (Hoboken, NJ)"
        if "disability pride" in low_t:
            return "Madison Sq Park to Union Sq Park"
        if "brownstone boys" in low_t:
            return "375 Vanderbilt Ave (Clinton Hill)"
        if "muddy paws" in low_t:
            return "W 54th St between 9th & 10th Ave (Hell's Kitchen)"
        if "brooklyn navy yard" in low_t:
            return "Brooklyn Navy Yard (Building 77)"
        if "moving body" in low_t:
            return "Lincoln Center (David Rubenstein Atrium)"
        if "howl-o-ween" in low_t and "smith st" in low_r:
            return "Smith St & Union St (Carroll Gardens)"
        if "smith street neighbors" in low_t:
            return "Smith St between Bergen & Union (Carroll Gardens)"
        if "good neighbors bake sale" in low_t:
            return "Index Space (Greenpoint)"
        if "objects of times past" in low_t:
            return "432 E 9th St (East Village)"
        if "indigenous peoples" in low_t:
            return "Madison Ave & 23rd St to Broadway & 17th St (Flatiron)"
        if "church of sweden" in low_t or "church of sweden" in low_r or "julmarknad" in low_t:
            return "Church of Sweden (5 E 48th St)"
        if "norwegian seamen" in low_t or "norwegian seamen" in low_r or "julemarked" in low_t:
            return "Norwegian Seamen's Church (317 E 52nd St)"
        if "danish seamen" in low_t or "danish seamen" in low_r or "julebazar" in low_t:
            return "Danish Seamen's Church (102 Willow St)"
        if "moravian" in low_t or "moravian" in low_r:
            return "Vanderbilt Moravian Church (2205 Richmond Rd)"
        if "historic richmond town" in low_t or "historic richmond town" in low_r:
            return "Historic Richmond Town (441 Clarke Ave)"
        if "bartow-pell" in low_t or "bartow-pell" in low_r:
            return "Bartow-Pell Mansion Museum (895 Shore Rd)"
        if "poe park" in low_t or "poe park" in low_r:
            return "Poe Park Visitor Center (2640 Grand Concourse)"
        if "queens county farm" in low_t or "queens county farm" in low_r:
            return "Queens County Farm Museum (73-50 Little Neck Pkwy)"
        if "flushing town hall" in low_t or "flushing town hall" in low_r:
            return "Flushing Town Hall (137-35 Northern Blvd)"
        if "brooklyn borough hall" in low_t or "brooklyn borough hall" in low_r:
            return "Brooklyn Borough Hall Plaza (209 Joralemon St)"
        if "34th street" in low_t or "herald square" in low_t or "herald square" in low_r:
            return "Herald Square Plaza (Broadway & W 34th St)"
        if "st. john the divine" in low_t or "st. john the divine" in low_r:
            return "Cathedral of St. John the Divine (1047 Amsterdam Ave)"
        if "japan village" in low_t or "industry city" in low_t or "industry city" in low_r:
            return "Industry City / Japan Village (934 3rd Ave)"
        if "bohemian hall" in low_r or "astoria market" in low_t:
            return "Bohemian Hall & Beer Garden (29-19 24th Ave)"
        if "empire outlets" in low_t or "empire outlets" in low_r:
            return "Empire Outlets (55 Richmond Ter)"
        if "snug harbor" in low_t or "snug harbor" in low_r:
            return "Snug Harbor Cultural Center (1000 Richmond Ter)"
        if "bronx night market" in low_t or "fordham plaza" in low_r:
            return "1 Fordham Plaza (Bronx)"

        m = re.search(r"([A-Za-z0-9\s&’'\.-]+?)\s*\(([^)]+)\)", rest)
        if m:
            cand_v = m.group(1).strip()
            cand_hood = m.group(2).strip()
            if not any(skip in cand_v.lower() for skip in ("weather", "note", "save", "reg", "weather permitting", "doors")):
                cand_v = re.sub(r"^.*?\b(?:at|in|inside)\s+", "", cand_v, flags=re.I).strip()
                if len(cand_v) > 3 and not cand_v.lower().startswith("the line"):
                    return f"{cand_v} ({cand_hood})"
                elif cand_hood:
                    return f"NYC ({cand_hood})"

        m_at = re.search(r"\b(?:at|@)\s+([A-Z0-9][A-Za-z0-9\s&’'\.-]+?)(?:\.|\,|\;|$)", rest)
        if m_at:
            v = m_at.group(1).strip()
            if len(v) > 3:
                return v

        m_title_at = re.search(r"\b(?:at|@|in)\s+([A-Z0-9][A-Za-z0-9\s&’'\.-]+?)(?:\s*\(|$)", ev_title)
        if m_title_at:
            v = m_title_at.group(1).strip()
            if len(v) > 3:
                return v

        return "New York City"

    for item in soup.find_all("item")[:10]:
        post_title = item.find("title").get_text(strip=True) if item.find("title") else ""
        pub_el = item.find("pubdate") or item.find("pubDate")
        pub_str = pub_el.get_text(strip=True) if pub_el else ""
        try:
            pub_dt = datetime.strptime(pub_str[:16], "%a, %d %b %Y").replace(tzinfo=EASTERN)
        except Exception:
            pub_dt = now

        encoded = item.find("content:encoded")
        if not encoded:
            continue

        body_soup = BeautifulSoup(encoded.text, "html.parser")
        current_day = None

        if "SPONSORED" in post_title.upper() and not any(k in post_title.upper() for k in ("WEEKEND", "TUES-THURS", "MON-WED")):
            links = [a.get("href") for a in body_soup.find_all("a") if a.get("href") and not a.get("href").startswith("mailto:") and "buymeacoffee" not in a.get("href")]
            if links:
                ev_name = _clean_title(post_title.replace("(SPONSORED)", "").strip())
                ev_link = links[0]
                text_content = body_soup.get_text(" ", strip=True)
                venue = _extract_venue(text_content, ev_name)
                price = "Special Offer"
                m_p = re.search(r"(\$\d+(?:\.\d+)?|\bfree\b)", text_content, re.I)
                if m_p:
                    price = m_p.group(1).capitalize()
                cat = "theater" if any(w in ev_name.lower() for w in ("broadway", "play", "theater", "theatre")) else "community"
                key = (ev_name.lower(), pub_dt.strftime("%Y-%m-%d"))
                if key not in seen:
                    seen.add(key)
                    events.append({
                        "name": ev_name,
                        "date": pub_dt.astimezone(timezone.utc).isoformat(),
                        "venue": venue,
                        "url": ev_link,
                        "price": price,
                        "category": cat
                    })
            continue

        for el in body_soup.find_all(["p", "div", "h2", "h3", "h4"]):
            txt = el.get_text(" ", strip=True)
            lower_txt = txt.lower()

            if lower_txt in ("friday", "saturday", "sunday", "monday", "tuesday", "wednesday", "thursday"):
                current_day = lower_txt[:3]
                continue

            m_bullet = re.match(
                r"^(?:►\s*)?(?:sponsored\s*:\s*)?(fri|sat|sun|mon|tue|wed|thu|friday|saturday|sunday|monday)"
                r"(?:\s*(?:thru|\+|-)\s*(?:fri|sat|sun|mon|tue|wed|thu|friday|saturday|sunday|monday|[0-9/]+))?"
                r"\s*(.*?):(.*)$",
                txt, re.I
            )
            if not m_bullet and not ("►" in txt):
                continue

            day_prefix = None
            time_part = ""
            rest = ""

            if m_bullet:
                day_prefix = m_bullet.group(1).lower()[:3]
                time_part = m_bullet.group(2).strip()
                rest = m_bullet.group(3).strip()
            else:
                parts = txt.split(":", 2)
                if len(parts) >= 2:
                    time_part = parts[0].replace("►", "").strip()
                    rest = ":".join(parts[1:]).strip()

            event_day = day_prefix or current_day
            if not event_day:
                for d_cand in ("sat", "sun", "fri", "mon", "tue", "wed", "thu"):
                    if d_cand in time_part.lower():
                        event_day = d_cand
                        break

            if event_day in day_map:
                target_weekday = day_map[event_day]
                diff = (target_weekday - pub_dt.weekday()) % 7
                event_date = (pub_dt + timedelta(days=diff)).date()
            else:
                event_date = pub_dt.date()

            hour, minute = _parse_time(time_part)
            dt = datetime(event_date.year, event_date.month, event_date.day, hour, minute, tzinfo=EASTERN)
            time_guessed = not re.search(r"\d{1,2}(?::\d{2})?\s*(?:am|pm)|\d{1,2}\s*-\s*\d{1,2}\s*(?:am|pm)", time_part, re.I)

            b_tags = [b.get_text(strip=True) for b in el.find_all("b") if b.get_text(strip=True).lower() not in (">>", "here", "saturday", "sunday", "monday", "friday", "ongoing", "sponsored")]
            if b_tags:
                ev_title = b_tags[0]
                if any(hdr in ev_title.lower() for hdr in ("halloween dog parades", "cultural fests", "ongoing")):
                    if len(b_tags) > 1:
                        ev_title = b_tags[1]
            else:
                ev_title = rest.split(":")[0].strip()

            if not ev_title or len(ev_title) < 3 or any(hdr in ev_title.lower() for hdr in ("halloween dog parades", "cultural fests", "roundup of", "buymeacoffee")):
                continue

            ev_title = _clean_title(ev_title)

            links = [a.get("href") for a in el.find_all("a") if a.get("href") and not a.get("href").startswith("mailto:") and "buymeacoffee" not in a.get("href")]
            ev_link = links[-1] if links else "https://theskint.com"

            price = "Free / Cheap"
            m_price = re.search(r"(\$\d+(?:-\d+)?(?:\s*(?:adv|door|general|students))?|free\s*admission|free\b)", rest, re.I)
            if m_price:
                price = m_price.group(1).capitalize()

            cat = "community"
            low = (ev_title + " " + rest).lower()
            if any(w in low for w in ("comedy", "stand up", "standup", "improv", "comic")):
                cat = "comedy"
            elif any(w in low for w in ("concert", "music", "orchestra", "synth", "band", "quartet")):
                cat = "music"
            elif any(w in low for w in ("film", "movie", "screening", "cinema")):
                cat = "film"
            elif any(w in low for w in ("theatre", "theater", "musical", "play")):
                cat = "theater"
            elif any(w in low for w in ("dance party", "dj", "nightclub")):
                cat = "nightlife"
            elif any(w in low for w in ("art", "market", "bazaar", "parade", "contest", "expo", "festival")):
                cat = "community"

            venue = _extract_venue(rest, ev_title)

            days_to_add = [dt]
            if "sat + sun" in lower_txt or "sat and sun" in lower_txt:
                sun_dt = dt + timedelta(days=1)
                days_to_add.append(sun_dt)

            for event_dt in days_to_add:
                key = (ev_title.lower(), event_dt.strftime("%Y-%m-%d"))
                if key not in seen:
                    seen.add(key)
                    events.append({
                        "name": ev_title,
                        "date": event_dt.astimezone(timezone.utc).isoformat(),
                        "venue": venue,
                        "url": ev_link,
                        "price": price,
                        "category": cat,
                        **({"_time_guess": True} if time_guessed else {}),
                    })

    return events


_SKINT_THRU_RE = re.compile(r"(?:(?:sun|mon|tue|wed|thu|fri|sat)[a-z]*\s+)?(?:thru|through|until)\s+(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", re.I)
_SKINT_AREAS = (r"les|ues|uws|lic|midtown(?: east| west)?|chelsea|soho|noho|nolita|tribeca|fidi|financial district|east village|west village|"
                r"greenwich village|meatpacking district|gramercy|flatiron|murray hill|kips bay|hell.s kitchen|harlem|east harlem|"
                r"washington heights|inwood|upper east side|upper west side|lincoln center|astoria|long island city|flushing|"
                r"jackson heights|forest hills|williamsburg|greenpoint|bushwick|bed-stuy|crown heights|prospect heights|park slope|"
                r"gowanus|red hook|carroll gardens|cobble hill|dumbo|brooklyn heights|fort greene|clinton hill|sunset park|bay ridge|"
                r"coney island|brooklyn|queens|bronx|staten island|manhattan|battery park|chinatown|little italy|union square|"
                r"columbus circle|times square|central park|riverside|morningside heights|sugar hill|ridgewood|sunnyside")
_SMALL_WORDS = {"a", "an", "the", "and", "or", "of", "at", "in", "on", "for", "to", "with", "de", "la", "vs"}


def _skint_title(text):
    """The Skint writes in lowercase; give names and venues capitals (small words stay lower, "les" -> "LES")."""
    words = re.split(r"(\s+)", text.strip())
    out, first = [], True
    for w in words:
        core = re.sub(r"^\W+", "", w)
        if not core or w.isspace():
            out.append(w)
            continue
        if re.fullmatch(r"\(?[a-z]{2,4}\)?", w) and w.strip("()") in {"les", "uws", "ues", "lic", "bam", "nyc", "dumbo"}:
            out.append(w.upper())
        elif core.lower() in _SMALL_WORDS and not first:
            out.append(w)
        else:
            i = len(w) - len(core)
            out.append(w[:i] + core[:1].upper() + core[1:])
        first = False
    return "".join(out)


def scrape_skint_ongoing(url, ua):
    """The Skint's "ongoing events" roundup: holiday markets, rinks, film series and exhibitions that run
    "thru 12/24". They have no day of their own, so they go in "On view now" until their last day. Each
    item's >> link is the organiser's own page. Sponsored rows and items with no end date are skipped."""
    soup = fetch_soup(url, ua)
    body = soup.find(class_=re.compile("entry-content|post-content")) or soup.find("article") or soup
    today = datetime.now(EASTERN).date()
    events, seen, section = [], set(), None
    for p in body.find_all(["h1", "h2", "h3", "h4", "p"]):
        text = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
        if not text or text.lower().startswith("sponsored"):
            continue
        if not _SKINT_THRU_RE.search(text):
            if len(text) < 110:  # a section heading ("holiday markets :", "ice skating! ...")
                low = text.lower()
                section = "markets" if re.search(r"market|fair", low) else "outdoors" if re.search(r"skating|rink", low) else None
            continue
        chunks = [c.strip() for c in text.split("\u25ba") if c.strip()] if text.count("\u25ba") > 1 else [text]
        arrows = [a["href"] for a in p.find_all("a", href=True) if a.get_text(strip=True) == ">>"]
        anchors = [a["href"] for a in p.find_all("a", href=True)]
        for i, chunk in enumerate(chunks):
            m = _SKINT_THRU_RE.search(chunk)
            if not m:
                continue
            try:
                year = int(m.group(3)) if m.group(3) else today.year
                year += 2000 if year < 100 else 0
                end = datetime(year, int(m.group(1)), int(m.group(2))).date()
                if not m.group(3) and end < today - timedelta(days=30):
                    end = end.replace(year=year + 1)
            except ValueError:
                continue
            if end < today:
                continue
            after = chunk[m.end():]
            lead = re.match(r"^\s*\)?\s*(?:\([^)]*\))?\s*:\s*(.+)$", after, re.S)
            if lead:  # "thru 12/24 (sundays 4-7pm): name : description"
                parts = lead.group(1).split(" : ", 1)
                name, desc = parts[0], (parts[1] if len(parts) > 1 else "")
            else:  # "domino park in williamsburg (thru 2/21/2027) >>"
                name, desc = re.sub(r"\(\s*$", "", chunk[:m.start()]).strip(" :(>"), ""
            name = re.sub(r"\s*>>\s*$", "", name).strip(" :>")
            if len(name) < 4 or (name.lower(), end) in seen:
                continue
            seen.add((name.lower(), end))
            link = arrows[i] if len(chunks) > 1 and len(arrows) == len(chunks) else (anchors[0] if len(chunks) == 1 and anchors else None)
            venue = None
            areas = list(re.finditer(r"\((" + _SKINT_AREAS + r")\)", desc, re.I))
            if areas:  # "..., and more. metrograph (les), $18." -> the words just before the (area)
                before = re.split(r"(?<!\bst)[.;:!?]\s+|,\s+", desc[:areas[-1].start()].strip(), flags=re.I)[-1].strip(" ,.")
                before = re.split(r"\s+at\s+", before, flags=re.I)[-1].strip() if " at " in before.lower() else before
                if 2 < len(before) < 55:
                    venue = _skint_title(f"{before} ({areas[-1].group(1).strip()})")
            price_m = re.search(r"\$\d+(?:\.\d+)?", desc)
            price = price_m.group(0) if price_m else ("Free" if re.search(r"\bfree\b", desc, re.I) else None)
            museumish = bool(re.search(r"museum|gallery|exhibit|whitney|moma|met\b", f"{desc} {name}", re.I))
            cat = guess_category(name, "art" if museumish else "community", venue=venue)
            if museumish and cat != "film":
                cat = "art"
            event = {"name": _skint_title(name), "date": None, "ends": end.isoformat(), "url": link or url, "venue": venue,
                     "price": price, "category": cat if museumish else (section or cat), "_exhibition": True,
                     "description": clean_description(re.sub(r"\s*>>\s*$", "", desc)[:300]) if desc else f"On through {end.strftime('%B')} {end.day}."}
            events.append({k: v for k, v in event.items() if v not in (None, "") or k == "date"})
    return events


_SECRET_SKIP_HOSTS = ("secretnyc.co", "instagram.com", "facebook.com", "whatsapp.com", "twitter.com", "x.com",
                      "tiktok.com", "youtube.com", "youtu.be", "pinterest.com", "linkedin.com", "threads.net",
                      "goo.gl", "maps.app.goo.gl", "google.com", "apple.com", "spotify.com", "flodesk.com")
_SECRET_TICKET_HOSTS = ("feverup.com", "eventbrite.com", "ticketmaster.com", "dice.fm", "seatgeek.com", "axs.com",
                        "etix.com", "tixr.com", "universe.com", "ticketweb.com", "lunatickets.com")


def _host_matches(host, names):
    return any(host == n or host.endswith("." + n) for n in names)


def _secret_direct_link(hrefs):
    """The best outside link among a Secret NYC section's hrefs: ticket platforms (Fever above all) win over
    other sites; social, maps, legal pages and Secret NYC itself never count. Tracking params are dropped.
    Returns None when the section has no usable link, so callers keep the Secret NYC article URL."""
    ticket, other = [], []
    for href in hrefs:
        if not href or not href.startswith("http"):
            continue
        parsed = urlparse(href)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if not host or _host_matches(host, _SECRET_SKIP_HOSTS) or "/legal/" in parsed.path:
            continue
        query = [(k, v) for k, v in parse_qsl(parsed.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "mc_"))]
        clean = urlunparse(parsed._replace(query=urlencode(query), fragment=""))
        (ticket if _host_matches(host, _SECRET_TICKET_HOSTS) else other).append(clean)
    if ticket:
        return ticket[0]
    return other[0] if other else None


def _secret_section_links(heading_row, stop_class="module-heading-row"):
    """Every href in the elements following a Secret NYC heading row, up to the next heading row."""
    hrefs = []
    curr = heading_row.find_next_sibling() if heading_row is not None else None
    while curr is not None and stop_class not in (curr.get("class") or []):
        if getattr(curr, "find_all", None):
            hrefs.extend(a["href"] for a in curr.find_all("a", href=True))
            if curr.name == "a" and curr.get("href"):
                hrefs.append(curr["href"])
        curr = curr.find_next_sibling()
    return hrefs


_FEVER_MID_RE = re.compile(r"^https?://(?:www\.)?feverup\.com/(?:[a-z]{2}(?:-[a-z]{2})?/(?:[a-z-]+/)?)?m/(\d+)", re.I)
_FEVER_HEADERS = {"Accept-Language": "en-US,en;q=0.9"}


def _fever_plan_event(text, url):
    """One listing from a Fever plan page (feverup.com/m/ID): the plan's real name, place, address and
    coordinates, next session (exact start/end) and cheapest ticket, all read from the page's embedded app
    state. Plans outside New York, or without an upcoming session, give None."""
    m = re.search(r'<script id="serverapp-state"[^>]*>(.*?)</script>', text, re.S)
    if not m:
        return None
    try:
        state = json.loads(m.group(1))
    except ValueError:
        return None
    plan = next((v for k, v in state.items() if k.startswith("immersive-plan-detail:") and isinstance(v, dict) and v.get("name")), None)
    if not plan:
        return None

    def _when(raw):
        try:
            return datetime.fromisoformat(str(raw)).astimezone(timezone.utc)
        except (TypeError, ValueError):
            return None

    now = datetime.now(timezone.utc)
    starts, ends = [], {}

    def _sessions(node):
        if isinstance(node, dict):
            if node.get("starts_at_iso"):
                yield node
            for child in node.values():
                yield from _sessions(child)
        elif isinstance(node, list):
            for child in node:
                yield from _sessions(child)

    for key, value in state.items():
        if "Session" in key:
            for sess in _sessions(value):
                start = _when(sess.get("starts_at_iso"))
                if start and start > now - timedelta(hours=1):
                    starts.append(start)
                    if _when(sess.get("ends_at_iso")):
                        ends[start] = _when(sess.get("ends_at_iso"))
    start = min(starts) if starts else None
    if start is None:
        first = _when(plan.get("firstActiveSessionDate"))
        start = first if first and first > now else None
    last = _when(plan.get("lastActiveSessionDate"))
    if start is None:
        return None

    prices = [v.get("minTicketPrice") for key, val in state.items() if key.startswith("PlanService.getPlanAvailability")
              for v in (val.get("dates") or {}).values() if isinstance(v, dict) and v.get("minTicketPrice") is not None]
    for offer in re.findall(r'"price"\s*:\s*([\d.]+)', json.dumps(state.get("immersive-plan-ld") or {})):
        prices.append(float(offer))
    price = None
    if prices:
        low = min(float(x) for x in prices)
        price = f"From ${low:.0f}" if low > 0 else "Free"

    place = plan.get("defaultPlace") if isinstance(plan.get("defaultPlace"), dict) else {}
    try:
        if not nyc_geo.in_nyc(float(place["latitude"]), float(place["longitude"])):
            return None  # Fever's "New York" market reaches Yorktown, Hoboken, Long Island
    except (KeyError, TypeError, ValueError):
        if not re.match(r"(new-york|brooklyn|queens|bronx|staten)", str(plan.get("citySlug") or "").lower()):
            return None  # no coordinates to check: trust only the city slug (Brooklyn has its own market)
    if _FEVER_ATTRACTION_RE.search(str(plan["name"])) or _OUT_OF_CITY_RE.search(str(plan["name"])):
        return None  # open-all-day attractions (museums, observation decks, passes) aren't dated events
    if _fever_stale_holiday(str(plan["name"]), start):
        return None
    address = (place.get("address") or "").strip()
    if address and not re.search(r"\bNY\b|New York", address):
        address += ", NY"
    desc = clean_description(BeautifulSoup(str(plan.get("description") or ""), "html.parser").get_text(" ", strip=True)[:600])
    if last and (last - start).days >= 2:
        local_last = last.astimezone(EASTERN)
        desc = f"Runs through {local_last.strftime('%B')} {local_last.day}. {desc}".strip()
    mid = _FEVER_MID_RE.match(url)
    event = {
        "name": html.unescape(str(plan["name"])).strip(), "date": start.isoformat(),
        "venue": (place.get("name") or "").strip() or None, "address": address or None, "price": price,
        "url": f"https://feverup.com/m/{mid.group(1)}" if mid else url, "description": desc,
    }
    end = ends.get(start)
    if end:
        event["end"] = end.isoformat()
    # Other days with tickets on sale (the availability calendar), so one card can say "more dates"
    # instead of the same plan filling every day of the listing.
    first_day = start.astimezone(EASTERN).date().isoformat()
    days = sorted({str(d)[:10] for key, val in state.items() if key.startswith("PlanService.getPlanAvailability")
                   for d in (val.get("dates") or {}) if re.match(r"\d{4}-\d{2}-\d{2}$", str(d)[:10]) and str(d)[:10] > first_day})
    if days:
        event["more_dates"] = days[:30]
    try:
        event["lat"], event["lng"] = float(place["latitude"]), float(place["longitude"])
    except (KeyError, TypeError, ValueError):
        pass
    return {k: v for k, v in event.items() if v not in (None, "")}


def scrape_fever_plan(url, ua):
    """A single Fever plan page (feverup.com/m/ID) as one listing -- the source's own page, not an article about it."""
    _status, text = fetch_text(url, headers={"User-Agent": ua, **_FEVER_HEADERS})
    event = _fever_plan_event(text, url)
    return [event] if event else []


_SECRET_GUIDE_RE = re.compile(r"/(best-things-to-do|things-to-do)[a-z0-9-]*/?$", re.I)


def scrape_secret_nyc(url, ua):
    """Secret NYC as a lead source, never as an event: its roundups and guides are read only for the
    outside links they carry. Fever plan links become listings from Fever's own page (real name, venue,
    session time and price); other links count only when that page publishes schema.org Event data.
    Headlines with no linked event page produce nothing."""
    links, fever, articles = [], {}, []
    feed_ok = False
    try:
        resp = _SESSION.get("https://secretnyc.co/feed/", headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        for item in BeautifulSoup(resp.content, "html.parser").find_all("item")[:12]:
            enc = item.find("content:encoded")
            if enc:
                links.extend(a["href"] for a in BeautifulSoup(enc.text, "html.parser").find_all("a", href=True))
            post = item.find("link").get_text(strip=True) if item.find("link") else ""  # <link> parses as a void tag
            guid = item.find("guid")
            post = post or (guid.get_text(strip=True) if guid else "")
            if post.startswith("https://secretnyc.co/"):
                articles.append(post)  # the feed drops embedded ticket buttons; the page keeps them
        feed_ok = True
    except Exception:
        pass
    try:  # evergreen seasonal guides ("Best things to do in NYC this December") fall out of the feed
        home = fetch_soup(url, ua)
        guides = []
        for a in home.find_all("a", href=True):
            href = urljoin(url, a["href"]).split("#")[0].split("?")[0]
            if href.startswith("https://secretnyc.co/") and _SECRET_GUIDE_RE.search(href) and href not in guides:
                guides.append(href)
        today = datetime.now(EASTERN)
        for ahead in (0, 1):  # the monthly guide, which is only on the homepage some weeks
            month = (today.month - 1 + ahead) % 12 + 1
            year = today.year + (today.month - 1 + ahead) // 12
            guides.append(f"https://secretnyc.co/best-things-to-do-nyc-{datetime(year, month, 1).strftime('%B').lower()}-{year}/")
        articles.extend(sorted(dict.fromkeys(guides), key=lambda g: "/best-things-to-do" not in g)[:8])
    except Exception:
        pass
    for article in dict.fromkeys(articles):
        try:
            links.extend(a["href"] for a in fetch_soup(article, ua).find_all("a", href=True))
            feed_ok = True
        except Exception:
            continue

    others = []
    for href in links:
        href = (href or "").split("#")[0]
        hit = _FEVER_MID_RE.match(href)
        if hit:
            fever.setdefault(hit.group(1), f"https://feverup.com/m/{hit.group(1)}")
        elif "feverup.com" not in href:
            direct = _secret_direct_link([href])
            if direct and direct not in others:
                others.append(direct)

    events = []
    for plan_url in list(fever.values())[:40]:
        try:
            events.extend(scrape_fever_plan(plan_url, ua))
        except Exception:
            continue
    for page in others[:25]:
        try:
            events.extend([e for e in scrape_jsonld(page, ua)[:5] if not _OUT_OF_CITY_RE.search(f"{e.get('venue') or ''} {e.get('address') or ''}")])
        except Exception:
            continue
    if not events and not feed_ok:
        raise RuntimeError("Secret NYC feed and guides unreachable")
    return _dedupe_future(events)


def scrape_greenpointers(url, ua):
    """Greenpointers — local North Brooklyn community events, pop-ups, and weekly happenings."""
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    try:
        resp = _SESSION.get("https://greenpointers.com/category/events/", headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content, "html.parser")
    except Exception:
        return events

    for art in soup.find_all("article")[:10]:
        h_el = art.find(["h1", "h2", "h3"])
        if not h_el:
            continue
        title = h_el.get_text(strip=True)
        a_el = art.find("a")
        link = a_el.get("href") if a_el else "https://greenpointers.com"
        time_el = art.find("time")
        date_str = time_el.get("datetime") if time_el else ""
        
        dt = now
        m = re.search(r"\((\d{1,2})/(\d{1,2})\s*-\s*(\d{1,2})\)", title)
        if m:
            mo = int(m.group(1))
            start_d = int(m.group(2))
            end_d = int(m.group(3))
            start_date = datetime(now.year, mo, start_d).date()
            end_date = datetime(now.year, mo, end_d).date()
            if start_date <= now.date() <= end_date:
                dt = now
            elif now.date() <= start_date:
                dt = datetime(now.year, mo, start_d, 12, 0, tzinfo=EASTERN)
            else:
                continue
        elif date_str:
            try:
                art_dt = datetime.fromisoformat(date_str).astimezone(EASTERN)
                if art_dt.date() >= now.date():
                    dt = art_dt
                elif (now.date() - art_dt.date()).days <= 3:
                    dt = now
                else:
                    continue
            except Exception:
                dt = now

        venue = "Greenpoint & Williamsburg (Brooklyn)"
        low = title.lower()
        if "hotel" in low or "moxy" in low:
            venue = "Moxy Hotel (Williamsburg)"
        elif "park" in low or "mcgolrick" in low:
            venue = "McGolrick Park (Greenpoint)"
        elif "mccarren" in low:
            venue = "McCarren Park (Greenpoint / Williamsburg)"

        cat = "community"
        if any(k in low for k in ("dance party", "dj", "concert", "music")):
            cat = "music"
        elif any(k in low for k in ("market", "fair", "pierogi", "food", "pumpkin")):
            cat = "community"

        key = (title.lower(), dt.strftime("%Y-%m-%d"))
        if key not in seen:
            seen.add(key)
            ev_obj = {
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "venue": venue,
                "url": link,
                "price": "Free / Various",
                "category": cat
            }
            if _is_within_horizon(ev_obj):
                events.append(ev_obj)

    return events


def scrape_flophouse(url, ua):
    """Flop House Comedy Club — Williamsburg & East Village intimate indie comedy showcases via official JSON API."""
    events = []
    seen = set()
    venue_endpoints = [
        ("Flop House Comedy (Williamsburg)", "362 Grand St, Brooklyn, NY", "d4746cdc-a0b5-45ce-b897-afcb896b1851"),
        ("Flop House Comedy (East Village)", "201 Allen St, New York, NY", "d2a2a158-e9fa-4b6e-af68-a8bd9b57a375"),
    ]
    for loc_name, addr, vid in venue_endpoints:
        endpoint = f"https://flophousecomedy.com/venues/{vid}_events.json"
        try:
            resp = _SESSION.get(endpoint, headers={"User-Agent": ua}, timeout=10)
            if not resp.ok:
                continue
            data = resp.json()
            for show_item in data:
                show_info = show_item.get("show") or {}
                title = (show_info.get("title") or "Flop House Comedy").replace("^", "'")
                desc = show_info.get("description") or ""
                show_img = _extract_image_url(show_info.get("squareImageUrl") or show_info.get("imageUrl") or show_info.get("image"))
                for ev in show_item.get("events") or []:
                    start_ms = ev.get("startTime")
                    if not start_ms:
                        continue
                    dt = datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc)
                    eb_id = ev.get("eventbriteId")
                    ticket_url = f"https://www.eventbrite.com/e/tickets-{eb_id}" if eb_id else "https://flophousecomedy.com/"
                    key = (title.lower(), dt.strftime("%Y-%m-%dT%H"))
                    if key not in seen:
                        seen.add(key)
                        ev_obj = {
                            "name": title,
                            "date": dt.isoformat(),
                            "venue": loc_name,
                            "url": ticket_url,
                            "price": "$15 - $20",
                            "category": "comedy",
                        }
                        if show_img:
                            ev_obj["image"] = show_img
                        if _is_within_horizon(ev_obj):
                            events.append(ev_obj)
        except Exception:
            continue
    return events


def scrape_sesh_comedy(url, ua):
    """Sesh Comedy — Lower East Side / Chinatown live stand-up comedy club & speakeasy."""
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    try:
        resp = _SESSION.get("https://seshcomedy.com/showcases.php", headers={"User-Agent": ua}, timeout=25)
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}")
        soup = BeautifulSoup(resp.content, "html.parser")
    except Exception:
        raise

    for card in soup.find_all("div", class_="show"):
        title = card.get("data-title") or ""
        when_str = card.get("data-when") or ""
        rel_url = card.get("data-url") or ""
        is_sold_out = card.get("data-soldout") == "true" or "sold out" in title.lower()

        if not title or not when_str:
            continue

        m = re.search(r"([A-Za-z]+),\s+([A-Za-z]+)\s+(\d{1,2})\s*—\s*(\d{1,2}):(\d{2})\s*(AM|PM)", when_str, re.I)
        if m:
            mo_str = m.group(2)[:3].lower()
            day = int(m.group(3))
            hr = int(m.group(4))
            mn = int(m.group(5))
            ampm = m.group(6).upper()
            if ampm == "PM" and hr != 12:
                hr += 12
            elif ampm == "AM" and hr == 12:
                hr = 0
            try:
                mo_num = datetime.strptime(mo_str, "%b").month
                dt = datetime(now.year, mo_num, day, hr, mn, tzinfo=EASTERN)
            except Exception:
                continue
        else:
            continue

        clean_title = re.sub(r"^\d+/\d+\s*", "", title).strip()
        ev_url = f"https://seshcomedy.com/{rel_url}" if rel_url else "https://seshcomedy.com/"
        key = (clean_title.lower(), dt.strftime("%Y-%m-%dT%H"))
        if key not in seen:
            seen.add(key)
            ev_obj = {
                "name": clean_title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "venue": "Sesh Comedy (Chinatown / LES)",
                "url": ev_url,
                "price": "$20.00 – $30.00 (BYOB)",
                "category": "comedy",
            }
            if is_sold_out:
                ev_obj["sold_out"] = True
            if _is_within_horizon(ev_obj):
                events.append(ev_obj)

    return events


# Add-on products Ticketmaster lists as events.
_TM_NON_EVENT_RE = re.compile(r"general admission|flex(i)?ticket|flex(ible)? (entry|admission)|\bparking\b|\bupgrade\b|vip package|hospitality package|suite rental|gift card|souvenir|merch(andise)? (pre-?order|bundle)|fast lane|premium seating add", re.I)


# Venues that sell through their own box office (La MaMa: OvationTix). Ticketmaster and SeatGeek list their
# performances as resale shells ("Tickets for this event are not currently available"), but with the right dates
# and times, so the listings are kept with the resale link and price swapped for the venue's own page. When the
# venue's own source has the show's page, group_by_date links that instead (template._link_runs_to_showtimes).
_BOX_OFFICE_VENUES = {"la mama": "https://lamama.org/now-playing/"}


def _box_office_page(vname):
    low = (vname or "").lower()
    return next((url for needle, url in _BOX_OFFICE_VENUES.items() if needle in low), None)


def _use_box_office(ev, vname):
    """A resale listing at a box-office venue, pointed at the venue: its page, no resale price."""
    page = _box_office_page(vname)
    if page:
        ev.update({"url": page, "price": None, "ticket_url": None, "_box_office": True})
        ev["name"] = re.sub(r"\s+-\s+New York$", "", ev.get("name") or "")
    return ev


def scrape_ticketmaster_nyc(_url, _ua):
    """Ticketmaster Discovery API for NYC venues (MSG, Barclays, Webster Hall, Bowery, etc.)."""
    api_key = os.environ.get("TICKETMASTER_API_KEY") or "oo1qd0wzLe7WJpm61ALQuUCTMXGK7U5z"
    events = []
    seen = set()
    # One query per local day: the Discovery API stops deep paging at 1,000 results, and NYC
    # has ~170 Ticketmaster events a day (5,900 over the horizon), so a single date-sorted
    # query only ever reached the next couple of days.
    today = datetime.now(EASTERN).replace(hour=0, minute=0, second=0, microsecond=0)
    windows = []
    for i in range(HORIZON_DAYS):
        start = max(today + timedelta(days=i), datetime.now(EASTERN))
        end = today + timedelta(days=i + 1)
        windows.append((start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    failures = 0
    for win_start, win_end in windows:
        try:
            # Busy days (Saturdays in December) pass 200 events, so read every page of the day.
            batch, page = [], 0
            while True:
                resp = _SESSION.get(
                    "https://app.ticketmaster.com/discovery/v2/events.json",
                    params={
                        "apikey": api_key,
                        # Centered on the city, not City Hall: 12 miles from City Hall left out
                        # Staten Island Mall, Tottenville and the north Bronx. Borough polygons
                        # below drop what the wider circle takes in from NJ, Westchester and LI.
                        "latlong": "40.68,-73.97",
                        "radius": 20,
                        "unit": "miles",
                        "size": 200,
                        "page": page,
                        "sort": "date,asc",
                        "startDateTime": win_start,
                        "endDateTime": win_end,
                    },
                    timeout=15,
                )
                if resp.status_code == 429:
                    time.sleep(1.5)
                    resp = _SESSION.get(resp.url, timeout=15)
                resp.raise_for_status()
                body = resp.json()
                batch += body.get("_embedded", {}).get("events", [])
                time.sleep(0.25)  # Discovery API allows 5 requests/second
                total = (body.get("page") or {}).get("totalElements") or 0
                page += 1
                if page * 200 >= min(total, 1000):  # the API won't page past 1,000 results
                    break
            for ev in batch:
                name = ev.get("name")
                if is_closed_show(name) or _TM_NON_EVENT_RE.search(name or ""):
                    continue
                status_code = (ev.get("dates", {}).get("status", {}) or {}).get("code", "").lower()
                if status_code in ("cancelled", "canceled", "postponed"):
                    continue
                start = ev.get("dates", {}).get("start", {})
                iso = start.get("dateTime")
                if not iso and start.get("localDate"):
                    try:
                        iso = datetime.fromisoformat(f"{start['localDate']}T19:00:00").replace(
                            tzinfo=EASTERN,
                        ).astimezone(timezone.utc).isoformat()
                    except ValueError:
                        iso = None
                venues = ev.get("_embedded", {}).get("venues") or []
                vobj = venues[0] if venues else {}
                vname = vobj.get("name") or "NYC Venue"
                city_name = (vobj.get("city") or {}).get("name") or ""
                state_code = (vobj.get("state") or {}).get("stateCode") or ""
                if state_code and state_code != "NY":
                    continue  # the radius reaches New Jersey; also drops stray out-of-market listings
                loc = vobj.get("location") or {}
                try:
                    if loc.get("latitude") and not nyc_geo.in_nyc(float(loc["latitude"]), float(loc["longitude"])):
                        continue  # Westchester, Long Island
                except (TypeError, ValueError):
                    pass
                if "museum" in vname.lower() and "museum" in (name or "").lower() \
                        and not re.search(r"workshop|tour|talk|class|concert|party|night|lecture|screening", name, re.I):
                    continue  # the museum's own timed-entry ticket, not an event
                if city_name and city_name.lower() not in vname.lower():
                    venue = f"{vname} ({city_name}, {state_code})" if state_code else f"{vname} ({city_name})"
                else:
                    venue = vname

                lat = None
                lng = None
                loc_coords = vobj.get("location")
                if isinstance(loc_coords, dict) and loc_coords.get("latitude") and loc_coords.get("longitude"):
                    try:
                        lat = float(loc_coords["latitude"])
                        lng = float(loc_coords["longitude"])
                    except Exception:
                        pass

                price = None
                prs = ev.get("priceRanges") or []
                if prs:
                    price = _format_price_range(prs[0].get("min") or None, prs[0].get("max") or None, prs[0].get("currency", "USD"))

                cat = "music"
                v_low = venue.lower()
                if any(cv in v_low for cv in COMEDY_VENUES):
                    cat = "comedy"
                elif any(bt in v_low for bt in BROADWAY_THEATRES) and not any(k in v_low for k in ["comedy", "film", "cinema"]):
                    cat = "theater"
                else:
                    for c in ev.get("classifications") or []:
                        seg = (c.get("segment") or {}).get("name", "").lower()
                        gnr = (c.get("genre") or {}).get("name", "").lower()
                        sub = (c.get("subGenre") or {}).get("name", "").lower()
                        combined = f"{seg} {gnr} {sub}"
                        if any(k in combined for k in ["theatre", "theater", "broadway", "musical", "play", "cabaret", "drama"]):
                            cat = "theater"
                            break
                        elif "comedy" in combined or "stand-up" in combined:
                            cat = "comedy"
                            break
                        elif "sport" in combined:
                            cat = "sports"
                            break
                        elif "dance" in combined:
                            cat = "dance"
                            break
                        elif "film" in combined or "movie" in combined:
                            cat = "film"
                            break
                        elif "art" in combined:
                            cat = "art"
                            break

                key = (ev.get("name", "").lower(), (iso or "")[:10])
                if key in seen:
                    continue
                seen.add(key)

                imgs = ev.get("images") or []
                best_img = next(
                    (im.get("url") for im in imgs if im.get("ratio") in ("16_9", "4_3", "3_2") and (im.get("width") or 0) >= 500 and im.get("url")),
                    None,
                ) or next((im.get("url") for im in imgs if im.get("url")), None)

                ev_dict = {
                    "name": ev.get("name"),
                    "date": iso,
                    "time_unknown": _tm_time_unknown(start),
                    "image": best_img,
                    "url": ev.get("url"),
                    "venue": venue,
                    "lat": lat,
                    "lng": lng,
                    "price": price,
                    "category": guess_category(ev.get("name"), cat, venue=venue),
                    "genre": _tm_native_genre(ev),
                }
                ev_dict.update(_tm_sales_info(ev))
                events.append(_use_box_office(ev_dict, vname))
        except Exception as exc:
            failures += 1
            print(f"  Ticketmaster window {win_start} failed: {exc}")
            if failures >= 3:
                if not events:
                    raise
                break
    return events


def _tm_native_genre(ev):
    for c in ev.get("classifications") or []:
        if ((c.get("segment") or {}).get("name") or "").lower() != "music":
            continue
        for key in ("subGenre", "genre"):
            g = map_native_genre((c.get(key) or {}).get("name"))
            if g:
                return g
    return None


def scrape_carnegie_hall_tm(_url, _ua):
    """Ticketmaster Discovery API for Carnegie Hall (Stern Auditorium, Zankel Hall, Weill Recital Hall)."""
    key = os.environ.get("TICKETMASTER_API_KEY") or "oo1qd0wzLe7WJpm61ALQuUCTMXGK7U5z"
    events = []
    seen = set()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        resp = _SESSION.get(
            "https://app.ticketmaster.com/discovery/v2/events.json",
            params={
                "apikey": key,
                "venueId": "KovZpZA1dnJA,ZFr9jZ7kvA,ZFr9jZ117e,ZFr9jZ1kvA",
                "size": 100,
                "sort": "date,asc",
                "startDateTime": now_str,
            },
            timeout=15,
        )
        resp.raise_for_status()
        batch = resp.json().get("_embedded", {}).get("events", [])
        for ev in batch:
            name = ev.get("name")
            if not name or is_closed_show(name):
                continue
            status_code = (ev.get("dates", {}).get("status", {}) or {}).get("code", "").lower()
            if status_code in ("cancelled", "canceled", "postponed"):
                continue
            start = ev.get("dates", {}).get("start", {})
            iso = start.get("dateTime")
            if not iso and start.get("localDate"):
                try:
                    iso = datetime.fromisoformat(f"{start['localDate']}T20:00:00").replace(
                        tzinfo=EASTERN,
                    ).astimezone(timezone.utc).isoformat()
                except ValueError:
                    iso = None
            if not iso:
                continue

            venues = ev.get("_embedded", {}).get("venues") or []
            vobj = venues[0] if venues else {}
            vname = vobj.get("name") or "Carnegie Hall"
            if "carnegie hall" not in vname.lower():
                vname = f"{vname} at Carnegie Hall"

            lat = 40.7651
            lng = -73.9799
            loc_coords = vobj.get("location")
            if isinstance(loc_coords, dict) and loc_coords.get("latitude") and loc_coords.get("longitude"):
                try:
                    lat = float(loc_coords["latitude"])
                    lng = float(loc_coords["longitude"])
                except Exception:
                    pass

            price = None
            prs = ev.get("priceRanges") or []
            if prs:
                price = _format_price_range(prs[0].get("min") or None, prs[0].get("max") or None, prs[0].get("currency", "USD"))

            key_tup = (name.lower(), iso[:10])
            if key_tup in seen:
                continue
            seen.add(key_tup)

            cat = "music"
            for c in ev.get("classifications") or []:
                seg = (c.get("segment") or {}).get("name", "").lower()
                gnr = (c.get("genre") or {}).get("name", "").lower()
                if "comedy" in seg or "comedy" in gnr:
                    cat = "comedy"
                    break
                elif "theatre" in seg or "theater" in seg or "theatre" in gnr or "theater" in gnr:
                    cat = "theater"
                    break

            events.append({
                "name": name,
                "date": iso,
                "time_unknown": _tm_time_unknown(start),
                "url": ev.get("url") or "https://www.carnegiehall.org/",
                "venue": vname,
                "lat": lat,
                "lng": lng,
                "price": price,
                "category": guess_category(name, cat, venue=vname),
            })
    except Exception as exc:
        print(f"Error scraping Carnegie Hall TM: {exc}")
    return events


CARNEGIE_CALENDAR_URL = "https://www.carnegiehall.org/calendar"
CARNEGIE_SITEMAP_URL = "https://www.carnegiehall.org/sitemap.xml"
# One page per performance: /Calendar/2026/12/07/Leslie-Odom-Jr-0800PM (sub-pages like
# .../Text-Notifications are skipped by the anchored end).
_CARNEGIE_CAL_RE = re.compile(
    r"^https?://(?:www\.)?carnegiehall\.org/calendar/(\d{4})/(\d{2})/(\d{2})/([^/?#]+?)-(\d{2})(\d{2})(AM|PM)/?$", re.I)
_CARNEGIE_TITLE_STOP = {"the", "and", "with", "for", "of", "in", "at", "an", "a", "jr", "sr", "piano", "concert",
                        "recital", "presents", "carnegie", "hall", "new", "york", "nyc", "evening"}


# Rentals for music-competition winners and award ceremonies (several a week): not concerts a
# reader would pick, and the hall's own page is all there is about them.
_CARNEGIE_RENTAL_RE = re.compile(r"(?i)\b(?:competition|winners?\s+recital|awards?\s+ceremony|honor\s+society)\b")


def _carnegie_slug_title(slug):
    """'Bravitalia---I-Talenti-Musicali-Italiani' -> 'Bravitalia – I Talenti Musicali Italiani'."""
    t = re.sub(r"-{2,}", " – ", unquote(slug))
    return re.sub(r"\s+", " ", t.replace("-", " ")).strip()


def _carnegie_words(title):
    t = unicodedata.normalize("NFKD", html.unescape(title or "")).encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 2} - _CARNEGIE_TITLE_STOP


def _carnegie_pages(ua, days=180):
    """Every upcoming performance page in Carnegie Hall's public sitemap (robots.txt allows it; the
    event pages themselves sit behind bot protection, so the sitemap is how a script sees them)."""
    status, text = fetch_text(CARNEGIE_SITEMAP_URL, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    if status != 200 or not text:
        return []
    today = datetime.now(EASTERN).date()
    out, seen = [], set()
    for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", text):
        loc = html.unescape(loc)
        m = _CARNEGIE_CAL_RE.match(loc)
        if not m:
            continue
        y, mo, d, slug, hh, mm, ap = m.groups()
        try:
            day = date(int(y), int(mo), int(d))
        except ValueError:
            continue
        if not (today <= day <= today + timedelta(days=days)) or loc.lower() in seen:
            continue
        seen.add(loc.lower())
        hour = int(hh) % 12 + (12 if ap.upper() == "PM" else 0)
        start = datetime(day.year, day.month, day.day, hour, int(mm), tzinfo=EASTERN)
        out.append({"title": _carnegie_slug_title(slug), "start": start, "url": loc})
    return out


def scrape_carnegie_hall(url, ua):
    """Carnegie Hall, linked to carnegiehall.org. Carnegie sells its own tickets: the Ticketmaster
    pages its Discovery listings point at are dead ("Page not found"), so every card links the
    performance's own page from the public sitemap. Ticketmaster still supplies the proper title
    (punctuation the URL slug drops), the hall name and a price where it matches a page."""
    pages = _carnegie_pages(ua)
    tm = scrape_carnegie_hall_tm(url, ua)

    def _tm_start(ev):
        try:
            return datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            return None

    by_start = collections.defaultdict(list)
    for ev in tm:
        st = _tm_start(ev)
        if st:
            by_start[st.astimezone(timezone.utc)].append(ev)
    used = set()
    events = []
    for p in pages:
        if _CARNEGIE_RENTAL_RE.search(p["title"]):
            continue
        start_utc = p["start"].astimezone(timezone.utc)
        cands = [ev for ev in by_start.get(start_utc, []) if id(ev) not in used]
        words = _carnegie_words(p["title"])
        match = next((ev for ev in cands if words & _carnegie_words(ev["name"])), None)
        if match is None and len(cands) == 1 and sum(1 for q in pages if q["start"] == p["start"]) == 1:
            match = cands[0]  # the only show at that hour on both lists
        if match is not None:
            used.add(id(match))
        name = match["name"] if match else p["title"]
        venue = match["venue"] if match else "Carnegie Hall"
        events.append({
            "name": name,
            "date": start_utc.isoformat(),
            "url": p["url"],
            "venue": venue,
            "address": "881 7th Ave, New York, NY 10019",
            "lat": 40.7651,
            "lng": -73.9799,
            "price": match.get("price") if match else None,
            "category": match["category"] if match else guess_category(name, "music", venue=venue),
        })
    # Listed by Ticketmaster but not (yet) in the sitemap: keep the show, but on Carnegie's calendar
    for ev in tm:
        if id(ev) in used:
            continue
        events.append({**ev, "url": CARNEGIE_CALENDAR_URL, "address": "881 7th Ave, New York, NY 10019"})
    return events


# --- JamBase venue pages (third-party concert directory, low tier) ----------------------------
# Only for rooms our own sources cover thinly. Its show pages are a listing guide, so each card
# links the ticket seller JamBase names (the venue's site, TicketWeb, VenuePilot, ...), and in
# merges JamBase ranks below every other listing (template._merge_duplicates).
JAMBASE_NYC_VENUES = (
    "knockdown-center", "tv-eye", "market-hotel", "hammerstein-ballroom", "bowery-palace",
    "city-winery-new-york", "joes-pub", "sony-hall", "kings-theatre", "united-palace-theatre", "drom",
)
_AFFILIATE_HOST_RE = re.compile(r"(?i)(?:^|\.)(?:evyy\.net|sjv\.io|pxf\.io|prf\.hn|go2cloud\.org|7eer\.net|ojrq\.net)$")
_JAMBASE_TITLE_TAIL_RE = re.compile(r"\s+-\s+[^-]+\s+-\s+.+?\s+-\s+[A-Z][a-z]{2} \d{1,2}, \d{4}\s*$")


def _unwrap_ticket_link(url):
    """The seller's own URL: unwrap affiliate redirects (?u=<real url>) and drop utm_* tags."""
    if not url:
        return url
    p = urlparse(url)
    if _AFFILIATE_HOST_RE.search(p.netloc or ""):
        inner = parse_qs(p.query).get("u") or parse_qs(p.query).get("url")
        if inner and inner[0].startswith("http"):
            return _unwrap_ticket_link(inner[0])
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if not k.lower().startswith("utm_") and "jambase" not in v.lower()]  # cid=usaffjambase, aff=...jambase
    return urlunparse(p._replace(query=urlencode(q)))


def _jambase_ticket_url(ev):
    offers = ev.get("offers") or []
    if isinstance(offers, dict):
        offers = [offers]
    offers = [o for o in offers if isinstance(o, dict) and str(o.get("url") or "").startswith("http")]
    primary = next((o for o in offers if str(o.get("category") or "").lower() == "primary"), None)
    pick = primary or (offers[0] if offers else None)
    if not pick:
        return None
    url = _unwrap_ticket_link(pick["url"])
    # A bare homepage isn't this show's page: JamBase's own show page is the better pointer then
    return url if urlparse(url).path.strip("/") else None


def scrape_jambase_venues(_url, ua, venues=JAMBASE_NYC_VENUES, pause=1.0):
    events, seen = [], set()
    now = datetime.now(timezone.utc)
    for i, slug in enumerate(venues):
        if i and pause:
            time.sleep(pause)  # one venue page a second
        page = f"https://www.jambase.com/venue/{slug}"
        try:
            status, text = fetch_text(page, headers={"User-Agent": ua or UA_CHROME, "Accept-Language": "en-US,en;q=0.9"})
        except Exception as exc:
            print(f"JamBase {slug}: {exc}")
            continue
        if status != 200 or not text:
            continue
        soup = BeautifulSoup(text, "html.parser")
        for ev in _extract_jsonld_events(soup, page):
            loc = ev.get("location") or {}
            addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
            if isinstance(addr, dict) and (addr.get("addressRegion") or "NY").upper() not in ("NY", "NEW YORK"):
                continue
            entry = _jsonld_event_to_entry(ev, page)
            if not entry or not entry.get("name"):
                continue
            try:
                if datetime.fromisoformat(entry["date"]) < now:
                    continue
            except ValueError:
                continue
            entry["name"] = _JAMBASE_TITLE_TAIL_RE.sub("", entry["name"]).strip()
            show_page = entry.get("url")
            entry["url"] = _jambase_ticket_url(ev) or show_page
            key = (entry["name"].lower(), entry["date"][:10], (entry.get("venue") or "").lower())
            if key in seen:
                continue
            seen.add(key)
            entry["category"] = guess_category(entry["name"], "music", venue=entry.get("venue"))
            entry.pop("description", None)  # JamBase boilerplate, not the show's own copy
            events.append(entry)
    return events


_STAND_SHOW_RE = re.compile(r"/shows/show/\d+/(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})\d{2}")


def _stand_cards(soup, base, skip_west):
    """Show cards on thestandnyc.com / thestandwest.com: links to /shows/show/<id>/<date-time-slug>."""
    out = []
    for a in soup.find_all("a", href=_STAND_SHOW_RE):
        title = a.get_text(" ", strip=True)
        if not title or title.lower() in ("book now", "more info", "buy tickets", "tickets"):
            continue
        row = a.find_parent(class_="show_row")
        if skip_west and row and "held at the stand west" in row.get_text(" ", strip=True).lower():
            continue
        y, mo, d, h, mi = map(int, _STAND_SHOW_RE.search(a["href"]).groups())
        try:
            dt = datetime(y, mo, d, h, mi, tzinfo=EASTERN)
        except ValueError:
            continue
        href = re.sub(r"(?<!:)//+", "/", urljoin(base, a["href"].strip()))
        out.append((title, dt.astimezone(timezone.utc).isoformat(), href))
    return out


def scrape_the_stand_nyc(url, ua, days=None):
    """The Stand (Union Square). /shows only shows ~3 days, so walk the per-day pages
    (/shows/YYYY-MM-DD). Cards flagged 'held at The Stand West' are left to that room's source."""
    days = days or HORIZON_DAYS
    today = datetime.now(EASTERN).date()
    urls = [f"https://thestandnyc.com/shows/{today + timedelta(days=i)}" for i in range(days)]

    def _day(u):
        return _stand_cards(fetch_soup(u, ua), "https://thestandnyc.com/", skip_west=True)

    events = [{
        "name": t, "date": iso, "url": href, "venue": "The Stand NYC",
        "address": "116 E 16th St, New York, NY 10003",
        "lat": 40.7358, "lng": -73.9877, "price": None, "category": "comedy",
    } for (t, iso, href) in _fetch_many(urls, _day, workers=6)]
    return _dedupe_future(events)


def scrape_the_stand_west(url, ua):
    """The Stand West (407 W 15th St, Chelsea Market), which opened Nov 2026: /shows lists every on-sale show."""
    soup = fetch_soup(url, ua)
    events = [{
        "name": t, "date": iso, "url": href, "venue": "The Stand West",
        "address": "407 W 15th St, New York, NY 10011", "price": None, "category": "comedy",
    } for (t, iso, href) in _stand_cards(soup, "https://thestandwest.com/", skip_west=False)]
    return _dedupe_future(events)


def scrape_elsewhere_brooklyn(url, ua):
    """Elsewhere Brooklyn — multi-room live music, rooftop, and club schedules."""
    try:
        resp = _SESSION.get(url or "https://www.elsewherebrooklyn.com/calendar", headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        articles = soup.find_all("article", class_=lambda c: c and "listing-compact" in c)
        events = []
        now = datetime.now(timezone.utc)
        current_year = datetime.now(EASTERN).year

        for a in articles:
            text = a.get_text(separator=" | ", strip=True)
            parts = [p.strip() for p in text.split(" | ")]
            date_str = None
            time_str = None
            title = None
            room = None

            for p in parts:
                m_date = re.search(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun),\s+([A-Za-z]+)\s+(\d{1,2})", p)
                if m_date:
                    date_str = p
                elif re.search(r"\b\d{1,2}:\d{2}\s*(?:AM|PM)\b", p, re.I):
                    time_str = p
                elif any(r in p.lower() for r in ["rooftop", "the hall", "zone one", "full venue"]):
                    room = p

            if len(parts) >= 2:
                title = parts[1]
            if not title or not date_str:
                continue

            time_clean = time_str if time_str else "8:00 PM"
            try:
                m_d = re.search(r"([A-Za-z]+)\s+(\d{1,2})", date_str)
                month_name, day_num = m_d.group(1), int(m_d.group(2))
                dt_raw = datetime.strptime(f"{month_name} {day_num} {current_year} {time_clean}", "%b %d %Y %I:%M %p")
                dt = dt_raw.replace(tzinfo=EASTERN).astimezone(timezone.utc)
                if dt < now:
                    continue
            except Exception:
                continue

            btn = a.find("a", href=True)
            link = btn["href"] if btn else "https://www.elsewherebrooklyn.com/calendar"
            if not link.startswith("http"):
                link = f"https://www.elsewherebrooklyn.com{link}"

            venue_label = f"Elsewhere Brooklyn ({room})" if room else "Elsewhere Brooklyn"
            events.append({
                "name": title,
                "date": dt.isoformat(),
                "url": link,
                "venue": venue_label,
                "lat": 40.7093,
                "lng": -73.9232,
                "price": None,
                "category": "clubbing",
            })
        return events
    except Exception:
        return []


def scrape_bell_house(url, ua):
    """The Bell House — Gowanus live music, podcast tapings, comedy showcases via Schema.org JSON-LD."""
    events = []
    now = datetime.now(timezone.utc)
    seen = set()
    try:
        resp = _SESSION.get(url or "https://www.thebellhouseny.com/shows", headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for s in soup.find_all("script", type="application/ld+json"):
            if not s.string:
                continue
            try:
                data = json.loads(s.string)
                if data.get("@type") in ("MusicEvent", "Event", "ComedyEvent"):
                    name = data.get("name")
                    start = data.get("startDate")
                    event_url = data.get("url") or "https://www.thebellhouseny.com/shows"
                    if not name or not start:
                        continue
                    dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
                    if dt < now:
                        continue
                    key = (name.lower(), dt.date().isoformat())
                    if key in seen:
                        continue
                    seen.add(key)
                    ev_dict = {
                        "name": name,
                        "date": dt.isoformat(),
                        "url": event_url,
                        "venue": "The Bell House",
                        "lat": 40.6738,
                        "lng": -73.9897,
                        "price": None,
                        "category": guess_category(name, "comedy", venue="The Bell House"),
                    }
                    img_url = _extract_image_url(data.get("image"))
                    if img_url:
                        ev_dict["image"] = img_url
                    events.append(ev_dict)
            except Exception:
                continue
    except Exception:
        pass
    return events


def scrape_tiny_cupboard(url, ua):
    """The Tiny Cupboard — Bushwick indie comedy club & board game bar via Schema.org JSON-LD."""
    events = []
    now = datetime.now(timezone.utc)
    seen = set()
    try:
        resp = _SESSION.get(url or "https://www.thetinycupboard.com/calendar", headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for s in soup.find_all("script", type="application/ld+json"):
            if not s.string:
                continue
            try:
                data = json.loads(s.string)
                items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
                for it in items:
                    if it.get("@type") in ("ComedyEvent", "Event", "MusicEvent"):
                        name = it.get("name")
                        start = it.get("startDate")
                        event_url = it.get("url") or "https://www.thetinycupboard.com/calendar"
                        if not name or not start:
                            continue
                        dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
                        if dt < now:
                            continue
                        key = (name.lower(), dt.isoformat())
                        if key in seen:
                            continue
                        seen.add(key)
                        ev_dict = {
                            "name": name,
                            "date": dt.isoformat(),
                            "url": event_url,
                            "venue": "The Tiny Cupboard",
                            "lat": 40.6865,
                            "lng": -73.9098,
                            "price": None,
                            "category": "comedy",
                        }
                        img_url = _extract_image_url(it.get("image"))
                        if img_url:
                            ev_dict["image"] = img_url
                        events.append(ev_dict)
            except Exception:
                continue
    except Exception:
        pass
    return events


def scrape_seatgeek_nyc(_url, _ua):
    """SeatGeek Discovery API for NYC — Broadway shows, major concerts, comedy, sports."""
    cid = os.environ.get("SEATGEEK_CLIENT_ID") or "MTg5NjE5MzZ8MTc3NjcwMTYxNS4yODM3MDE3"
    events = []
    seen = set()
    # One query per local day (see scrape_ticketmaster_nyc): two date-sorted pages of 100
    # only ever reached about a day ahead.
    today = datetime.now(EASTERN).replace(hour=0, minute=0, second=0, microsecond=0)
    windows = []
    for i in range(HORIZON_DAYS):
        start = max(today + timedelta(days=i), datetime.now(EASTERN))
        windows.append((start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                        (today + timedelta(days=i + 1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")))
    failures = 0
    for win_start, win_end in windows:
        try:
            resp = _SESSION.get(
                "https://api.seatgeek.com/2/events",
                params={
                    "client_id": cid,
                    "lat": 40.7128,
                    "lon": -74.0060,
                    "range": "12mi",
                    "per_page": 200,
                    "sort": "datetime_local.asc",
                    "datetime_utc.gte": win_start,
                    "datetime_utc.lt": win_end,
                },
                timeout=15,
            )
            resp.raise_for_status()
            batch = resp.json().get("events", [])
            time.sleep(0.2)
            if not batch:
                continue
            for ev in batch:
                title = ev.get("title")
                iso = ev.get("datetime_utc")
                if not title or not iso:
                    continue
                if is_closed_show(title):
                    continue
                status = (ev.get("status") or "").lower()
                if status in ("cancelled", "canceled", "postponed"):
                    continue
                if not iso.endswith("Z") and "+" not in iso:
                    iso = iso + "Z"
                stats = ev.get("stats") or {}
                lo = stats.get("lowest_price")
                hi = stats.get("highest_price")
                price = _format_price_range(lo, hi) if lo else None
                v_obj = ev.get("venue") or {}
                vname = v_obj.get("name") or "NYC Venue"
                city = v_obj.get("city")
                state = v_obj.get("state")
                if state and state != "NY":
                    continue
                venue = f"{vname} ({city}, {state})" if city and city.lower() not in vname.lower() else vname
                v_loc = v_obj.get("location") or {}
                lat = v_loc.get("lat")
                lng = v_loc.get("lon")

                tax_names = [t.get("name", "").lower() for t in ev.get("taxonomies", [])]
                ev_type = (ev.get("type") or "").lower()
                all_tags = set(tax_names + [ev_type])
                cat = "music"
                v_low = venue.lower()
                if any(cv in v_low for cv in COMEDY_VENUES):
                    cat = "comedy"
                elif any(bt in v_low for bt in BROADWAY_THEATRES) and not any(k in v_low for k in ["comedy", "film", "cinema"]):
                    cat = "theater"
                elif any(s in all_tags for s in ["theater", "broadway", "musical", "play", "comedy_club"]):
                    if "comedy" in all_tags:
                        cat = "comedy"
                    else:
                        cat = "theater"
                elif any(s in all_tags for s in ["sports", "nba", "mlb", "nhl", "nfl", "soccer", "basketball", "baseball", "hockey"]):
                    cat = "sports"
                elif any(s in all_tags for s in ["concert", "music_festival"]):
                    cat = "music"

                key = (title.lower(), iso[:10])
                if key in seen:
                    continue
                seen.add(key)
                events.append(_use_box_office({
                    "name": title,
                    "date": iso,
                    "time_unknown": bool(ev.get("time_tbd") or ev.get("date_tbd")),  # SeatGeek parks these at 3:30AM
                    "url": ev.get("url"),
                    "venue": venue,
                    "lat": lat,
                    "lng": lng,
                    "price": price,
                    "category": guess_category(title, cat, venue=venue),
                    "genre": next((g for p in ev.get("performers") or [] for gn in (p.get("genres") or []) for g in [map_native_genre(gn.get("name"))] if g), None),
                }, vname))
        except Exception as exc:
            failures += 1
            print(f"  SeatGeek window {win_start} failed: {exc}")
            if failures >= 3:
                if not events:
                    raise
                break
    return events


def scrape_resident_advisor(url, ua):
    """Resident Advisor GraphQL API — underground electronic music, DJ sets & nightlife across NYC clubs."""
    now = datetime.now(timezone.utc)
    today_str = now.strftime("%Y-%m-%dT00:00:00.000Z")
    month_str = (now + timedelta(days=HORIZON_DAYS)).strftime("%Y-%m-%dT23:59:59.999Z")

    query = '''
    query GetEvents($pageSize: Int, $page: Int, $filters: FilterInputDtoInput) {
      eventListings(pageSize: $pageSize, page: $page, filters: $filters) {
        totalResults
        data {
          event {
            id
            title
            startTime
            cost
            contentUrl
            venue {
              id
              name
              address
              website
              contentUrl
              location {
                latitude
                longitude
              }
            }
          }
        }
      }
    }
    '''
    headers = {
        "User-Agent": ua or UA_CHROME,
        "Content-Type": "application/json",
        "Referer": "https://ra.co/events/us/newyorkcity"
    }
    events = []
    seen = set()
    # RA caps pageSize at 100; NYC typically has 500-750 listings over the horizon.
    for page in range(1, 10):
        try:
            r = _SESSION.post(
                "https://ra.co/graphql",
                json={
                    "query": query,
                    "variables": {
                        "pageSize": 100,
                        "page": page,
                        "filters": {
                            "areas": {"eq": 8},
                            "listingDate": {"gte": today_str, "lte": month_str}
                        }
                    }
                },
                headers=headers,
                timeout=15
            )
            r.raise_for_status()
            data = r.json().get("data", {}).get("eventListings", {})
            items = data.get("data") or []
            if not items:
                break
            for item in items:
                ev = item.get("event") or {}
                title = (ev.get("title") or "").strip()
                start = ev.get("startTime")
                if not title or not start:
                    continue
                v_obj = ev.get("venue") or {}
                vname = (v_obj.get("name") or "").strip() or "NYC Nightclub"
                vaddr = (v_obj.get("address") or "").strip()
                loc = v_obj.get("location") or {}
                vlat = loc.get("latitude")
                vlng = loc.get("longitude")
                vwebsite = (v_obj.get("website") or "").strip()
                vcurl = (v_obj.get("contentUrl") or "").strip()

                venue = vname

                cost = (ev.get("cost") or "").strip()
                if cost in ["0", "0.00", "0.0", "Free", "free", "Free RSVP"]:
                    price = "Free"
                elif cost and cost.lower() != "null":
                    price = cost if cost.startswith("$") else f"${cost}"
                else:
                    price = None

                content_url = ev.get("contentUrl") or ""
                ev_url = f"https://ra.co{content_url}" if content_url.startswith("/") else (content_url or "https://ra.co/events/us/newyorkcity")

                # RA startTime is the venue's local wall-clock time with no offset
                # ("2026-11-05T22:00:00.000"); treating it as UTC shifted every party 5h early.
                try:
                    dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=EASTERN)
                    iso = dt.astimezone(timezone.utc).isoformat()
                except ValueError:
                    continue

                key = (title.lower(), iso[:10])
                if key in seen:
                    continue
                seen.add(key)

                entry = {
                    "name": title,
                    "date": iso,
                    "url": ev_url,
                    "venue": venue,
                    "price": price,
                    "category": guess_category(title, "clubbing"),
                }
                if vaddr:
                    entry["address"] = vaddr.replace(";", ",")
                if vlat and vlng and abs(vlat) > 1:
                    entry["lat"] = vlat
                    entry["lng"] = vlng
                if vwebsite:
                    entry["venue_url"] = vwebsite
                elif vcurl:
                    entry["venue_url"] = f"https://ra.co{vcurl}" if vcurl.startswith("/") else vcurl
                events.append(entry)
            if page * 100 >= (data.get("totalResults") or 0):
                break
        except Exception:
            break
    return events


DICE_NYC_BASE = "https://dice.fm/browse/new_york-5bbf4db0f06331478e9b2c59"
# Each Dice browse filter server-renders a different ~25-event slice of the NYC listings.
DICE_NYC_FILTERS = (
    "", "/music/gig", "/music/dj", "/music/party", "/culture/film", "/culture/comedy",
    "/culture/social", "/culture/theatre", "/culture/sport", "/culture/talks", "/culture/art",
    "/culture/foodanddrink", "/culture/wellbeing", "/culture/workshop",
)


def _dice_page_props(page_url, ua):
    resp = _SESSION.get(page_url, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    resp.raise_for_status()
    tag = BeautifulSoup(resp.text, "html.parser").find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return {}
    return json.loads(tag.string).get("props", {}).get("pageProps", {}) or {}


def _dice_events_from_page(page_url, ua):
    return _dice_page_props(page_url, ua).get("events") or []


DICE_MAX_GENRE_PAGES = 70


def _dice_genre_suffixes(ua, base=None):
    """Genre sub-pages (/music/gig/jazz, /music/dj/techno, ...) listed by each primary page's
    secondaryFilters; each browse page only carries ~24 events, so genres widen coverage.
    base: another city's browse URL (default NYC)."""
    base = base or DICE_NYC_BASE
    out = []
    for primary in ("/music/gig", "/music/dj", "/music/party", "/culture/comedy", "/culture/social"):
        try:
            props = _dice_page_props(base + primary, ua)
        except Exception:
            continue
        for f in props.get("secondaryFilters") or []:
            link = f.get("activateLink") or ""
            m = re.search(r"/browse/[^/]+(/.+)$", link)
            if m and m.group(1) not in out and m.group(1) not in DICE_NYC_FILTERS:
                out.append(m.group(1))
    return out[:DICE_MAX_GENRE_PAGES]


def _dice_entry(ev, default_cat, fallback_url):
    """One event from a DICE page's data, or None if it has no name or start."""
    name = (ev.get("name") or "").strip()
    start = (ev.get("dates") or {}).get("event_start_date")
    if not name or not start:
        return None
    try:
        iso = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None
    venues = ev.get("venues") or []
    vobj = venues[0] if venues else {}
    vname = (vobj.get("name") or "NYC Venue").strip()
    vcity_raw = vobj.get("city")
    vcity = (vcity_raw.get("name") or "").strip() if isinstance(vcity_raw, dict) else (vcity_raw or "").strip()
    venue = f"{vname} ({vcity})" if vcity and vcity.lower() not in vname.lower() else vname
    price = None
    pr_obj = ev.get("price") or {}
    amt = pr_obj.get("amount") if pr_obj.get("amount") is not None else pr_obj.get("amount_from")
    if amt in (0, "0"):
        price = "Free"
    elif isinstance(amt, (int, float)) and amt > 0:
        price = f"${amt / 100:.2f}".replace(".00", "")  # Dice prices are in cents
    # Browse payloads carry only the event id; dice.fm/event/<id> redirects to the event page.
    ev_key = ev.get("perm_name") or ev.get("id")
    entry = {
        "name": name,
        "date": iso,
        "url": f"https://dice.fm/event/{ev_key}" if ev_key else fallback_url,
        "venue": venue,
        "price": price,
        "category": guess_category(name, default_cat, venue=venue),
    }
    if vobj.get("address"):
        entry["address"] = vobj["address"]
    img_url = _extract_image_url(ev.get("images") or ev.get("image"))
    if img_url:
        entry["image"] = img_url
    return entry


def scrape_dice_nyc(url, ua):
    """Dice.fm — NYC gigs, DJ sets, parties, comedy, film, talks, and social events
    (one request per browse filter)."""
    events = []
    seen = set()
    suffixes = list(DICE_NYC_FILTERS) + _dice_genre_suffixes(ua)

    def _fetch(suffix):
        try:
            return suffix, _dice_events_from_page(DICE_NYC_BASE + suffix, ua)
        except Exception:
            return suffix, []

    with ThreadPoolExecutor(max_workers=4) as ex:
        pages = list(ex.map(_fetch, suffixes))
    for suffix, raw_events in pages:
        for ev in raw_events:
            default_cat = "comedy" if "comedy" in suffix else "film" if "film" in suffix else "theater" if "theatre" in suffix else "music"
            entry = _dice_entry(ev, default_cat, DICE_NYC_BASE + suffix)
            if not entry:
                continue
            key = (entry["name"].lower(), entry["date"][:10])
            if key in seen:
                continue
            seen.add(key)
            events.append(entry)
        time.sleep(0.2)
    return events


def scrape_dice_venue(url, ua):
    """A venue's DICE page (dice.fm/venue/xanadu-5knl): its next 30 events, each with price, address
    and ticket link. Busy rooms outrun the citywide browse pages, which carry ~25 events each."""
    profile = _dice_page_props(url, ua).get("profile") or {}
    events, seen = [], set()
    for section in profile.get("sections") or []:
        for ev in section.get("events") or []:
            entry = _dice_entry(ev, "music", url)
            if entry and entry["url"] not in seen:
                seen.add(entry["url"])
                events.append(entry)
    return events


# Rooms that sell through DICE: (name, dice.fm/venue/ path). A path comes from any of the venue's
# event pages. DoNYC stops at each venue's next 10 events and has no prices.
DICE_VENUE_PAGES = (
    ('Purgatory', 'purgatory-kmwp'),
    ('Public Records', 'public-records-w2qg'),
    ('ALPHAVILLE', 'alphaville-a6kq'),
    ('Xanadu', 'xanadu-5knl'),
    ('Cassette', 'cassette-922xo'),
    ('Saint Vitus', 'saint-vitus-rgrv'),
    ('The Sultan Room', 'the-sultan-room-e27w'),
    ('Union Pool', 'union-pool-nbvl'),
    ("C'mon Everybody", 'cmon-everybody-ad2x'),
    ('House of Yes', 'house-of-yes-aw6d'),
    ('Sleepwalk', 'sleepwalk-dqgv'),
    ('Brooklyn Music Kitchen', 'brooklyn-music-kitchen-rqyr'),
    ('Seventh Heaven Bar & Karaoke', 'seventh-heaven-bar--karaoke-dkkwg'),
    ('DROM', 'drom-megw'),
    ('Somewhere Nowhere NYC', 'somewhere-nowhere-nyc-g2k2'),
    ('Gold Sounds', 'gold-sounds-y3qr'),
    ('Signal', 'signal-8ee9w'),
    ('Pianos: Showroom', 'pianos-showroom-bpxm'),
    ('Rough Trade Below', 'rough-trade-below-eoklo'),
    ('Ernest Records', 'ernest-records-bopm'),
    ('Church of our Saviour', 'church-of-our-saviour-v37rd'),
    ('Knockdown Center', 'knockdown-center-e776'),
    ('Deluxx Fluxx', 'deluxx-fluxx-ynmp'),
    ('Mercer Labs', 'mercer-labs-mxebv'),
    ('Desert 5 Spot NY', 'desert-5-spot-ny-pyy5w'),
    ('Los Depressos', 'los-depressos-rympq'),
    ('pinkFROG cafe', 'pinkfrog-cafe-bbm7m'),
    ('SILO Brooklyn', 'silo-brooklyn-eb72'),
    ('1 Hotel Brooklyn Bridge', '1-hotel-brooklyn-bridge-pwpy'),
    ('Acoustik Garden Lounge', 'acoustik-garden-lounge-2wwpa'),
    ("Baby's All Right", 'babys-all-right-g7qb'),
    ('ArtSpace', 'artspace-26xm'),
    ('The Chocolate Factory', 'the-chocolate-factory-23vo'),
    ('Baci Studio', 'baci-studio-yok6x'),
    ('The Gin Mill Speakeasy', 'the-gin-mill-speakeasy-l8exr'),
    ('Paragon', 'paragon-n958'),
    ('The Delancey', 'the-delancey-dvd6'),
    ("Althea's Hideaway NYC", 'altheas-hideaway-nyc-6yxb'),
    ('LISTEN', 'listen-e8aw'),
    ("Harriet's Lounge - 1 Hotel", 'harriets-lounge---1-hotel-dda6'),
    ('Paramount Times Square in Generator Hotel', 'paramount-times-square-in-generator-hotel-g5eq6'),
    ('Berlin Under A', 'berlin-nyc-e27w'),
    ('Pianos NYC', 'pianos-new-york-e27w'),
    ('Basement NY', 'basement-e776'),
    ('Marquee New York', 'marquee-new-york-qqwy'),
    # dice.fm/venue/<numeric id> serves the venue page too (found by scripts/discover_venues.py)
    ('99 Scott', '2202'),
    ('Marquee Skydeck at Edge', '18245'),
    ('The Onyx Room at House of Yes', '14518'),
    ('NIKU X Rooftop', '20417'),
    ('Slate NY', '5747'),
    ('Magic Hour Rooftop', '15526'),
)


def scrape_tablelist(url, ua):
    """Tablelist Next.js ticketing embed for nightclubs."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return []
    try:
        data = json.loads(tag.string)
    except Exception:
        return []
    props = data.get("props", {}).get("pageProps", {})
    venue_info = props.get("venue", {})
    default_venue = venue_info.get("name") or "Nightclub"
    raw_events = props.get("events", {}).get("data", [])
    events = []
    for item in raw_events:
        name = item.get("name")
        start = item.get("dateStart")
        if not name or not start:
            continue
        try:
            dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
            iso = dt.isoformat()
        except Exception:
            iso = None
        vname = item.get("venueName") or default_venue
        events.append({
            "name": name,
            "date": iso,
            "url": item.get("externalSellingLink") or url,
            "venue": vname,
            "price": None,
            "category": "clubbing",
        })
    return events


def scrape_viewcy(url, ua, venue=None, address=None, category="theater"):
    """Viewcy API scraper used by venues like The Red Pavilion, Barbès, and Close Up."""
    events = []
    now = datetime.now(timezone.utc)
    base_url = url.split("?")[0]
    for page in range(1, 5):
        try:
            resp = _SESSION.get(f"{base_url}?page={page}", headers={"User-Agent": ua}, timeout=12)
            if not resp.ok:
                break
            data = resp.json()
            courses = data.get("data") or []
            if not courses:
                break
            for c in courses:
                c_name = (c.get("name") or "").strip()
                c_url = c.get("url") or ""
                tickets = c.get("tickets") or []
                min_price = None
                for t in tickets:
                    p_str = t.get("price")
                    if p_str:
                        try:
                            val = float(p_str)
                            if min_price is None or val < min_price:
                                min_price = val
                        except ValueError:
                            pass
                price_display = f"${min_price:.2f}" if min_price else None

                for ev in c.get("events") or []:
                    starts_at = ev.get("starts_at")
                    if not starts_at:
                        continue
                    try:
                        dt = datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
                    except Exception:
                        continue
                    if dt < now:
                        continue
                    t_url = ev.get("book_url") or c_url
                    events.append({
                        "name": c_name,
                        "date": dt.isoformat(),
                        "url": t_url,
                        "venue": venue or "The Red Pavilion",
                        "address": address or "1241 Flushing Ave, Brooklyn, NY 11237",
                        "price": price_display,
                        "category": category,
                    })
            if not data.get("has_more") and len(courses) < 30:
                break
        except Exception:
            break
    return events


def scrape_nublu(url, ua, venue=None, address=None):
    """Nublu 151 — live jazz, avant-garde, electronic, and global sets on Ave C."""
    resp = _SESSION.get(url or "https://nublu.net/", headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    now = datetime.now(timezone.utc)
    for box in soup.select(".scheduler151"):
        box_id = box.get("id", "")
        digits = re.sub(r"\D", "", box_id)
        if not digits:
            continue
        try:
            ts = int(digits[-10:])
            day_dt = datetime.fromtimestamp(ts, EASTERN).date()
        except Exception:
            continue
        for p in box.select(".sch-body151 p"):
            p_soup = BeautifulSoup(str(p), "html.parser")
            for a in p_soup.find_all("a", href=True):
                t_link = a["href"]
                prev = a.previous_sibling
                prev_text = ""
                while prev:
                    if isinstance(prev, str):
                        prev_text = prev.strip() + " " + prev_text
                    elif prev.name != "a":
                        prev_text = prev.get_text(" ", strip=True) + " " + prev_text
                    else:
                        break
                    prev = prev.previous_sibling
                m_t = re.search(r"(\d{1,2}(?::\d{2})?\s*(?:am|pm)|midnight)", prev_text, re.I)
                clean_name = re.sub(r"^\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm)|midnight)[\s-]*", "", prev_text, flags=re.I).strip()
                clean_name = re.sub(r"\s{2,}", " ", clean_name).strip()
                if not clean_name:
                    clean_name = "Live at Nublu"
                hr, mn = 20, 0
                if m_t:
                    t_str = m_t.group(1).lower()
                    if "midnight" in t_str:
                        hr, mn = 23, 59
                    else:
                        m_hm = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", t_str)
                        if m_hm:
                            hr = int(m_hm.group(1))
                            mn = int(m_hm.group(2) or 0)
                            if m_hm.group(3) == "pm" and hr != 12:
                                hr += 12
                            elif m_hm.group(3) == "am" and hr == 12:
                                hr = 0
                try:
                    dt = datetime(day_dt.year, day_dt.month, day_dt.day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
                except Exception:
                    continue
                if dt < now:
                    continue
                events.append({
                    "name": clean_name[:90],
                    "date": dt.isoformat(),
                    "url": t_link,
                    "venue": venue or "Nublu 151",
                    "address": address or "151 Avenue C, New York, NY 10009",
                    "price": None,
                    "category": "music",
                    "time_unknown": not m_t,  # 8PM is a guess when the card gives no time
                })
    return events


def scrape_silvana(url, ua, venue=None, address=None):
    """Silvana Harlem — subterranean music venue, cafe & cultural hub."""
    resp = _SESSION.get(url or "https://www.silvana-nyc.com/", headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    now = datetime.now(timezone.utc)
    cur_year = datetime.now(EASTERN).year
    items = soup.select(".wixui-repeater__item")
    for item in items:
        text = item.get_text(" | ", strip=True)
        a = item.find("a", href=True)
        if not a or "/event/" not in a["href"]:
            continue
        parts = [p.strip() for p in text.split(" | ") if p.strip()]
        m_date = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s*(\d{4})?", text)
        m_time = re.search(r"(\d{1,2}(?::\d{2})?\s*(?:am|pm))\s*-\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm))?", text, re.I)
        if m_date and parts:
            title = parts[0]
            month_str, day_str, yr_str = m_date.groups()
            year = int(yr_str) if yr_str else cur_year
            try:
                mo = datetime.strptime(month_str[:3], "%b").month
                day = int(day_str)
                hr, mn = 20, 0
                if m_time:
                    t1 = m_time.group(1).lower()
                    m_hm = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", t1)
                    if m_hm:
                        hr = int(m_hm.group(1))
                        mn = int(m_hm.group(2) or 0)
                        if m_hm.group(3) == "pm" and hr != 12:
                            hr += 12
                        elif m_hm.group(3) == "am" and hr == 12:
                            hr = 0
                dt_local = datetime(year, mo, day, hr, mn, tzinfo=EASTERN)
                if m_time and 0 <= hr < 4:
                    # Late-night/midnight sets (12am-3:59am) listed under date D happen on the night of D.
                    dt_local += timedelta(days=1)
                dt = dt_local.astimezone(timezone.utc)
                if dt < now:
                    continue
                events.append({
                    "name": title,
                    "date": dt.isoformat(),
                    "url": a["href"],
                    "venue": venue or "Silvana NYC",
                    "address": address or "300 W 116th St, New York, NY 10026",
                    "price": "Free",
                    "category": "music",
                    "time_unknown": not m_time,
                })
            except Exception:
                pass
    seen, out = set(), []
    for e in events:
        k = (e["name"].lower(), e["date"][:10])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


def scrape_shrine_harlem(url, ua, venue=None, address=None):
    """Shrine Harlem — iconic live music venue, afrobeats, funk, jazz & reggae."""
    resp = _SESSION.get(url or "https://www.shrinenyc.com/calendar_main.php", headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    now = datetime.now(timezone.utc)
    now_et = datetime.now(EASTERN)
    cur_year, cur_month = now_et.year, now_et.month
    set_re = re.compile(
        r"^(\d{1,2}(?::\d{2})?\s*(?:am|pm)?\s*(?:-\s*(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)|close))?)\s*:\s*(.+)$",
        re.I,
    )
    for td in soup.find_all("td"):
        lines = [ln.strip() for ln in td.get_text("\n").splitlines() if ln.strip()]
        if not lines:
            continue
        m_day = re.search(
            r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\b",
            lines[0],
        )
        if not m_day:
            continue
        month_name = m_day.group(1)
        day_num = int(m_day.group(2))
        try:
            mo = datetime.strptime(month_name[:3], "%b").month
            yr = cur_year + (1 if mo < cur_month - 2 else 0)
        except Exception:
            continue
        for ln in lines[1:]:
            m_set = set_re.match(ln)
            if not m_set:
                continue
            t_range, artist = m_set.group(1), m_set.group(2)
            artist_clean = re.sub(
                r"images/\S+|\S+\.(?:jpg|png|gif)|\b(?:https?://|www\.)\S+|\S+\.(?:com|org|net|bandcamp)\S*",
                "",
                artist,
            ).strip()
            artist_clean = re.sub(r"\s{2,}", " ", artist_clean).strip(" -|:")
            if not artist_clean or len(artist_clean) < 3 or "happy hour" in artist_clean.lower():
                continue
            m_start = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t_range, re.I)
            if not m_start:
                continue
            try:
                hr = int(m_start.group(1))
                mn = int(m_start.group(2) or 0)
                ampm = (m_start.group(3) or "").lower()
                if not ampm:
                    # e.g. "8-10pm" -> infer from range end or default evening
                    m_end_ap = re.search(r"-\s*\d{1,2}(?::\d{2})?\s*(am|pm)", t_range, re.I)
                    if m_end_ap:
                        ampm = m_end_ap.group(1).lower()
                    else:
                        ampm = "am" if hr in (12, 1, 2, 3, 4) else "pm"
                if ampm == "pm" and hr != 12:
                    hr += 12
                elif ampm == "am" and hr == 12:
                    # Midnight set listed under that evening's calendar cell (e.g. "12am: DJ Dakar")
                    hr, mn = 23, 59
                dt = datetime(yr, mo, day_num, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
                if dt < now:
                    continue
                price = admission_price(ln) or (
                    "No Cover" if re.search(r"\bno\s+cover\b", ln, re.I) else None
                )
                events.append({
                    "name": artist_clean[:90],
                    "date": dt.isoformat(),
                    "url": "https://www.shrinenyc.com/calendar_main.php",
                    "venue": venue or "Shrine Harlem",
                    "address": address or "2271 Adam Clayton Powell Jr Blvd, New York, NY 10030",
                    "price": price,
                    "category": "music",
                })
            except Exception:
                pass
    seen, out = set(), []
    for e in events:
        k = (e["name"].lower(), e["date"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


def _with_support(title, support):
    """"Sweet Pill" + "Heart to Gold, Stereosity" -> "Sweet Pill with Heart to Gold, Stereosity".

    Takes a string or a list of acts; skips acts already named in the title, and leaves very
    long lineups off rather than make an unreadable title. "X with Y" keeps the head title
    "x", so it still merges with other sources' plain "X" listing."""
    if isinstance(support, str):
        support = [a for a in re.split(r"\s*,\s*", support)]
    low = (title or "").lower()
    acts, seen = [], set()
    for a in support or []:
        a = re.sub(r"\s+", " ", html.unescape(a or "")).strip()
        a = re.sub(r"^(?:with|w/|feat\.?|featuring|special guests?:?)\s+", "", a, flags=re.I)
        a = re.sub(r"\s+(?:opening|opens|to open)$", "", a, flags=re.I).strip()
        if a and a.lower() not in low and a.lower() not in seen:
            seen.add(a.lower())
            acts.append(a)
    if not acts:
        return title
    full = f"{title} with {', '.join(acts)}"
    return full if len(full) <= 100 else title


def scrape_bowery_presents(url, ua):
    """The Bowery Presents — direct AEG feeds for Webster Hall, Brooklyn Steel, Terminal 5, MHOW, Racket, etc."""
    urls = [
        "https://aegwebprod.blob.core.windows.net/json/resources/8/events/208lbnmkq5/events.json",
        "https://aegwebprod.blob.core.windows.net/json/resources/8/events/7301mbln09/events.json",
    ]
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    nyc_venues = {
        "brooklyn steel", "terminal 5", "webster hall", "music hall of williamsburg",
        "racket", "bowery ballroom", "mercury lounge", "kings theatre", "the meadows",
        "brooklyn monarch", "under the k bridge park", "forest hills stadium", "the town hall",
    }
    for u in urls:
        try:
            resp = _SESSION.get(u, headers={"User-Agent": ua}, timeout=15)
            if resp.status_code != 200:
                continue
            data = resp.json()
            for ev in data.get("events", []):
                v = ev.get("venue") or {}
                v_title = (v.get("title") or "").strip()
                v_addr = (v.get("address_line") or "").strip()
                city = (v.get("city") or "").strip().lower()
                state = (v.get("state") or "").strip().upper()
                if state != "NY" and not any(nv in v_title.lower() for nv in nyc_venues):
                    continue
                if any(up in v_addr.lower() or up in city for up in ["hudson", "orchard park", "buffalo", "canandaigua", "patchogue"]):
                    continue
                iso = ev.get("eventDateTimeISO")
                if not iso or iso == "TBD":
                    continue
                try:
                    dt = datetime.fromisoformat(iso).astimezone(timezone.utc)
                except ValueError:
                    continue
                if dt < now:
                    continue
                title_obj = ev.get("title") or {}
                name = (title_obj.get("headlinersText") or title_obj.get("eventTitleText") or "Live in Concert").strip()
                name = _with_support(name, title_obj.get("supportingText") or "")
                ticketing = ev.get("ticketing") or {}
                t_url = ticketing.get("eventUrl") or ticketing.get("url") or ticketing.get("ticketURL") or "https://www.bowerypresents.com/"
                price = None
                p_low = ev.get("ticketPriceLow")
                if p_low and p_low != "$0":
                    price = p_low
                k = (name.lower(), dt.isoformat(), v_title.lower())
                if k not in seen:
                    seen.add(k)
                    ev_dict = {
                        "name": name[:100],
                        "date": dt.isoformat(),
                        "url": t_url,
                        "venue": v_title,
                        "address": v_addr,
                        "price": price,
                        "category": "music",
                    }
                    ev_dict.update(_aeg_sales_info(ev, now=now))
                    events.append(ev_dict)
        except Exception:
            pass
    return events


def _tm_sales_info(ev, now=None):
    """Extract upcoming/recent public on-sale and presale info from a Ticketmaster Discovery event."""
    sales = ev.get("sales") or {}
    pub = sales.get("public") or {}
    pub_start = pub.get("startDateTime")
    if not pub_start or pub.get("startTBD"):
        return {}
    now_utc = now or datetime.now(timezone.utc)
    try:
        pub_dt = datetime.fromisoformat(pub_start.replace("Z", "+00:00"))
    except Exception:
        return {}
    if (now_utc - pub_dt).total_seconds() > 3 * 86400:
        return {}
    out = {"onsale": pub_start}
    presales = sales.get("presales") or []
    valid_starts = []
    for p in presales:
        ps = p.get("startDateTime")
        pe = p.get("endDateTime")
        if not ps:
            continue
        try:
            ps_dt = datetime.fromisoformat(ps.replace("Z", "+00:00"))
            pe_dt = datetime.fromisoformat(pe.replace("Z", "+00:00")) if pe else None
        except Exception:
            continue
        if pe_dt is None or pe_dt > now_utc:
            valid_starts.append((ps_dt, ps))
    if valid_starts:
        valid_starts.sort(key=lambda x: x[0])
        out["presale"] = valid_starts[0][1]
    if presales:
        out["presale_count"] = len(presales)
    return out


def _aeg_sales_info(ev, now=None):
    """Extract upcoming/recent AXS/AEG public on-sale and presale info from a Bowery Presents event."""
    now_utc = now or datetime.now(timezone.utc)
    ons_raw = ev.get("onsaleDateTimeUTC") or ev.get("onsaleDateTime")
    if not ons_raw:
        return {}
    try:
        ons_dt = datetime.fromisoformat(str(ons_raw).replace("Z", "+00:00"))
        if ons_dt.tzinfo is None:
            ons_dt = ons_dt.replace(tzinfo=timezone.utc if ev.get("onsaleDateTimeUTC") else EASTERN)
        ons_utc = ons_dt.astimezone(timezone.utc)
    except Exception:
        return {}
    if (now_utc - ons_utc).total_seconds() > 3 * 86400:
        return {}
    out = {"onsale": ons_utc.strftime("%Y-%m-%dT%H:%M:%SZ")}
    pre_raw = ev.get("presaleDateTimeUTC") or ev.get("presaleDateTime")
    pre_end_raw = ev.get("presaleEndDateTimeUTC") or ev.get("presaleEndDateTime")
    if pre_raw:
        try:
            pre_dt = datetime.fromisoformat(str(pre_raw).replace("Z", "+00:00"))
            if pre_dt.tzinfo is None:
                pre_dt = pre_dt.replace(tzinfo=timezone.utc if ev.get("presaleDateTimeUTC") else EASTERN)
            pre_utc = pre_dt.astimezone(timezone.utc)
            end_utc = None
            if pre_end_raw:
                end_dt = datetime.fromisoformat(str(pre_end_raw).replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc if ev.get("presaleEndDateTimeUTC") else EASTERN)
                end_utc = end_dt.astimezone(timezone.utc)
            if end_utc is None or end_utc > now_utc:
                out["presale"] = pre_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                out["presale_count"] = 1
        except Exception:
            pass
    return out


def scrape_alamo_drafthouse(url, ua):
    """Alamo Drafthouse NYC: Movie Parties, Q&As, special events and repertory showings as
    calendar events; normal first-run showtimes folded per film/cinema/day as `film_only`."""
    u = url or "https://drafthouse.com/s/mother/v2/schedule/market/nyc"
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    try:
        resp = _SESSION.get(u, headers={"User-Agent": ua}, timeout=15)
        if resp.status_code != 200:
            return []
        data = resp.json().get("data") or {}
        p_map = {}
        for p in data.get("presentations", []):
            slug = p.get("slug")
            title = p.get("show", {}).get("title") if isinstance(p.get("show"), dict) else p.get("title")
            if not slug or not title:
                continue
            attrs = p.get("presentationAttributeSlugs") or []
            et = p.get("eventType")
            et_title = et.get("title") if isinstance(et, dict) else ""
            # Skip regular theatrical releases; keep Movie Parties, Q&As, Special Events, and Alamo Exclusives.
            is_special = bool(et or p.get("event") or ("alamo-exclusive" in attrs) or ("first-run" not in attrs))
            if is_special and et_title and et_title.lower() not in title.lower() and et_title.lower() != "special event":
                title = f"{title} ({et_title})"
            show = p.get("show") if isinstance(p.get("show"), dict) else {}
            image = ((show.get("landscapeHeroImage") or {}).get("uri")
                     or (show.get("portraitHeroImage") or {}).get("uri") or "")
            p_map[slug] = (title, is_special, image if image.startswith("http") else "")
        c_map = {}
        for m in (data.get("market") or []):
            for c in m.get("cinemas", []):
                c_id = c.get("id")
                c_name = f"Alamo Drafthouse ({c.get('name')})"
                c_addr = f"{c.get('street1', '')}, {c.get('city', '')}, {c.get('state', '')} {c.get('postalCode', '')}".strip(", ")
                c_map[c_id] = (c_name, c_addr)
        regular_rows = {}
        for s in data.get("sessions", []):
            p_slug = s.get("presentationSlug")
            c_id = s.get("cinemaId")
            show_time = s.get("showTimeClt")
            if not p_slug or not c_id or not show_time or p_slug not in p_map:
                continue
            title, is_special, image = p_map[p_slug]
            c_info = c_map.get(c_id) or ("Alamo Drafthouse NYC", "New York, NY")
            if not is_special:
                try:
                    local = datetime.fromisoformat(show_time).replace(tzinfo=EASTERN)
                except ValueError:
                    continue
                regular_rows.setdefault(c_info, []).append({
                    "title": title, "dt": local, "regular": True, "image": image,
                    "url": f"https://drafthouse.com/nyc/show/{p_slug}?cinemaId={c_id}"})
                continue
            try:
                dt = datetime.fromisoformat(show_time).replace(tzinfo=EASTERN).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now:
                continue
            t_url = f"https://drafthouse.com/nyc/show/{p_slug}?cinemaId={c_id}"
            k = (title.lower(), dt.isoformat(), c_id)
            if k not in seen:
                seen.add(k)
                events.append({
                    "name": title[:90],
                    "date": dt.isoformat(),
                    "url": t_url,
                    "venue": c_info[0],
                    "address": c_info[1],
                    "price": None,
                    "category": "film",
                    **({"image": image} if image else {}),
                })
        for (c_name, c_addr), rows in regular_rows.items():
            events.extend(_cinema_listings(rows, c_name, c_addr))
    except Exception:
        pass
    return events


def scrape_bluenote(url, ua, venue=None, address=None):
    """Blue Note Jazz Club NYC — official show list with TicketWeb direct ticketing."""
    u = url or "https://www.bluenotejazz.com/nyc/shows?list_view"
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    cur_year = datetime.now(EASTERN).year
    try:
        resp = _SESSION.get(u, headers={"User-Agent": ua}, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for sg in soup.select("li.show-group"):
            h2 = sg.find("h2")
            if not h2:
                continue
            title = h2.get_text(" ", strip=True)
            for ev in sg.select("li.event"):
                t_tag = ev.find("time")
                if not t_tag:
                    continue
                day_el = t_tag.find(class_="day")
                time_el = t_tag.find(class_="time")
                if not day_el or not time_el:
                    continue
                day_text = day_el.get_text(" ", strip=True)
                time_text = time_el.get_text(" ", strip=True)
                buy_a = ev.find("a", href=True)
                t_url = buy_a["href"] if buy_a else "https://www.bluenotejazz.com/nyc/shows/"
                m_dt = re.search(r"([A-Za-z]+)\s+(\d{1,2})", day_text)
                m_tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)", time_text, re.I)
                if m_dt and m_tm:
                    mo_str, d_str = m_dt.groups()
                    hr, mn, ampm = int(m_tm.group(1)), int(m_tm.group(2)), m_tm.group(3).lower()
                    if ampm == "pm" and hr != 12:
                        hr += 12
                    elif ampm == "am" and hr == 12:
                        hr = 0
                    try:
                        mo = datetime.strptime(mo_str[:3], "%b").month
                        year = cur_year if mo >= datetime.now(EASTERN).month - 1 else cur_year + 1
                        dt = datetime(year, mo, int(d_str), hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
                    except Exception:
                        continue
                    if dt < now:
                        continue
                    k = (title.lower(), dt.isoformat())
                    if k not in seen:
                        seen.add(k)
                        events.append({
                            "name": title[:90],
                            "date": dt.isoformat(),
                            "url": t_url,
                            "venue": venue or "Blue Note Jazz Club",
                            "address": address or "131 W 3rd St, New York, NY 10012",
                            "price": None,
                            "category": "music",
                        })
    except Exception:
        pass
    return events


def scrape_brooklyn_bowl(url, ua, venue=None, address=None):
    """Brooklyn Bowl — direct calendar with official Ticketmaster ticket links."""
    u = url or "https://brooklyn.brooklynbowl.com/shows/all"
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    cur_year = datetime.now(EASTERN).year
    try:
        resp = _SESSION.get(u, headers={"User-Agent": ua}, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for item in soup.select("div.eventItem"):
            text = item.get_text(" ", strip=True)
            if "closed today" in text.lower():
                continue
            title_el = item.find("h3") or item.find("h2") or item.find(class_="title")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title or "vip bowling" in title.lower() or is_placeholder_or_closed_event(title):
                continue
            t_link = item.find("a", class_="tickets")
            if not t_link:
                t_link = item.find("a", href=re.compile(r"/events/detail/"))
            t_url = t_link["href"] if t_link else "https://brooklyn.brooklynbowl.com/shows"
            m_date = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})\b", text)
            m_time = re.search(r"Show:\s*(\d{1,2}):(\d{2})\s*(AM|PM)", text, re.I)
            if not m_time:
                m_time = re.search(r"Doors:\s*(\d{1,2}):(\d{2})\s*(AM|PM)", text, re.I)
            if m_date:
                try:
                    mo = datetime.strptime(m_date.group(1), "%b").month
                    d = int(m_date.group(2))
                    hr, mn = 20, 0
                    if m_time:
                        hr, mn, ampm = int(m_time.group(1)), int(m_time.group(2)), m_time.group(3).upper()
                        if ampm == "PM" and hr != 12:
                            hr += 12
                        elif ampm == "AM" and hr == 12:
                            hr = 0
                    year = cur_year if mo >= datetime.now(EASTERN).month - 1 else cur_year + 1
                    dt = datetime(year, mo, d, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
                except Exception:
                    continue
                if dt < now:
                    continue
                k = (title.lower(), dt.isoformat())
                if k not in seen:
                    seen.add(k)
                    events.append({
                        "name": title[:90],
                        "date": dt.isoformat(),
                        "url": t_url,
                        "venue": venue or "Brooklyn Bowl",
                        "address": address or "61 Wythe Ave, Brooklyn, NY 11249",
                        "price": None,
                        "category": "music",
                        "time_unknown": not m_time,
                    })
    except Exception:
        pass
    return events


def scrape_new_school(url, ua):
    """The New School & Mannes School of Music official Algolia events index."""
    app_id = "4EP54XKZTA"
    api_key = "2a974f71b015b640c6e692026dddf92c"
    index = "tns_events"
    now_ms = int(time.time() * 1000)
    api_url = f"https://{app_id}-dsn.algolia.net/1/indexes/{index}/query"
    headers = {
        "X-Algolia-Application-Id": app_id,
        "X-Algolia-API-Key": api_key,
        "Content-Type": "application/json",
        "User-Agent": ua or UA_CHROME,
    }
    payload = {"params": f"hitsPerPage=100&filters=(tns_dates>={now_ms})"}
    try:
        resp = _SESSION.post(api_url, headers=headers, json=payload, timeout=12)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    events = []
    seen = set()
    now_utc = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
    for h in data.get("hits", []):
        title = (h.get("title") or "").strip()
        first_date = h.get("first_date")
        if not title or not first_date:
            continue
        try:
            dt = datetime.fromisoformat(first_date.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now_utc:
            # Recurring / multi-day series keep their original first_date; advance to the next upcoming tns_dates entry.
            future_ts = [ts for ts in (h.get("tns_dates") or []) if isinstance(ts, (int, float)) and ts >= now_ms]
            if future_ts:
                dt = datetime.fromtimestamp(min(future_ts) / 1000.0, tz=timezone.utc)
        iso = dt.isoformat()
        link = h.get("localist_url") or h.get("url") or url or "https://events.newschool.edu/"
        loc = h.get("location_name") or "The New School"
        venue_name = f"The New School - {loc}" if "new school" not in loc.lower() else loc
        addr = h.get("address") or "66 W 12th St, New York, NY 10011"
        key = (title.lower(), iso[:10])
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:90],
            "date": iso,
            "url": link,
            "venue": venue_name,
            "price": "Free" if h.get("free") else None,
            "category": "music" if any(w in title.lower() for w in ["mannes", "concert", "recital", "jazz", "orchestra", "piano", "trio", "quartet"]) else "community",
            "description": h.get("description"),
            "address": addr,
        })
    return events


def scrape_nitehawk_cinema(url, ua):
    """Nitehawk Cinema (Williamsburg & Prospect Park) direct showtimes and ticketing."""
    base_url = url or "https://nitehawkcinema.com/williamsburg/"
    try:
        resp = _SESSION.get(base_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        resp.raise_for_status()
    except Exception:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    date_links = [a.get("href") for a in soup.find_all("a") if a.get("href") and re.search(r"/\d{4}-\d{2}-\d{2}/\d+/", a.get("href"))]
    if not date_links:
        date_links = [base_url]
    else:
        date_links = list(dict.fromkeys(date_links))[:7]

    venue_name = "Nitehawk Cinema Williamsburg" if "williamsburg" in base_url else "Nitehawk Cinema Prospect Park"
    address = "136 Metropolitan Ave, Brooklyn, NY 11249" if "williamsburg" in base_url else "188 Prospect Park West, Brooklyn, NY 11215"

    events = []
    seen = set()
    regular_rows = []
    for durl in date_links:
        m_date = re.search(r"/(\d{4}-\d{2}-\d{2})/", durl)
        day_str = m_date.group(1) if m_date else datetime.now(EASTERN).strftime("%Y-%m-%d")
        try:
            r_day = _SESSION.get(durl, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if r_day.status_code != 200:
                continue
            s_day = BeautifulSoup(r_day.text, "html.parser")
        except Exception:
            continue

        for sc in s_day.select(".show-container"):
            pills = [
                p.get_text(" ", strip=True)
                for p in sc.select(".pill-container a.pill")
                if p.get_text(" ", strip=True).lower() not in ("all ages", "open captions", "oc")
            ]
            m_a = sc.find("a", href=lambda h: h and "/movies/" in h)
            title = m_a.text.strip() if m_a else None
            if not title:
                continue
            # Untagged showings are the regular run (/film/ only); Brunch, 35mm, Q&As etc. are specials.
            tag_label = pills[0] if pills else None
            for btn in sc.select(".showtime-button-row a"):
                time_txt = btn.text.strip().split("\n")[0].strip()
                tix_url = btn.get("href") or durl
                if tix_url.startswith("/"):
                    tix_url = f"https://nitehawkcinema.com{tix_url}"
                m_time = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)", time_txt, re.IGNORECASE)
                if not m_time:
                    continue
                hr = int(m_time.group(1))
                mn = int(m_time.group(2))
                merid = m_time.group(3).lower()
                if merid == "pm" and hr < 12:
                    hr += 12
                elif merid == "am" and hr == 12:
                    hr = 0
                try:
                    y, m, d = [int(x) for x in day_str.split("-")]
                    dt = datetime(y, m, d, hr, mn, tzinfo=EASTERN)
                    iso = dt.astimezone(timezone.utc).isoformat()
                except Exception:
                    continue
                if not tag_label:
                    continue  # the regular run comes from the movie pages below
                key = (title.lower(), iso)
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": f"{title} ({tag_label})",
                    "date": iso,
                    "url": tix_url,
                    "venue": venue_name,
                    "address": address,
                    "price": None,
                    "category": "film",
                })
    # Every showtime of every film: each movie page carries ScreeningEvent JSON-LD for its whole
    # run. Repertory ticket types mark revival screenings; the rest are the regular run.
    special_urls = {e["url"] for e in events}
    movie_urls = list(dict.fromkeys(
        a["href"] for a in soup.find_all("a", href=True)
        if re.search(r"/movies/[\w-]+/?$", a["href"]) and base_url.rstrip("/") in a["href"]))[:30]
    for murl in movie_urls:
        time.sleep(0.5)
        try:
            r_m = _SESSION.get(murl, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if r_m.status_code != 200:
                continue
        except Exception:
            continue
        for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', r_m.text, re.S):
            try:
                data = json.loads(block)
            except ValueError:
                continue
            graph = data.get("@graph", [data]) if isinstance(data, dict) else []
            film = next((g.get("name") for g in graph if g.get("@type") == "Movie"), None)
            for g in graph:
                if g.get("@type") != "ScreeningEvent" or not g.get("startDate") or g.get("url") in special_urls:
                    continue
                try:
                    dt = datetime.fromisoformat(g["startDate"])
                except ValueError:
                    continue
                offers = " ".join(o.get("name") or "" for o in g.get("offers") or [] if isinstance(o, dict))
                rep_show = "repertory" in offers.lower()
                regular_rows.append({"title": film or re.sub(r"\s+-\s+\d.*$", "", g.get("name") or ""),
                                     "dt": dt, "url": g.get("url") or murl, "regular": not rep_show,
                                     "note": "repertory" if rep_show else ""})
    return events + _cinema_listings(regular_rows, venue_name, address)


def scrape_apollo_theater(url, ua):
    """Apollo Theater — official Webflow calendar for the Mainstage and Victoria Theater."""
    u = url or "https://www.apollotheater.org/calendar/"
    try:
        resp = _SESSION.get(u, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return []

    events = []
    seen = set()
    for item in soup.select(".w-dyn-item"):
        a = item.find("a", href=lambda h: h and "/event/" in h)
        if not a:
            continue
        link = a["href"]
        if not link.startswith("http"):
            link = f"https://www.apollotheater.org{link}"
        txt = item.get_text(separator=" | ", strip=True)
        m_date = re.search(r"\b(202\d-\d{2}-\d{2})\b", txt)
        if not m_date:
            continue
        date_str = m_date.group(1)
        m_time = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(AM|PM)\b", txt, re.IGNORECASE)
        hr, mn = 19, 30
        if m_time:
            hr = int(m_time.group(1))
            mn = int(m_time.group(2)) if m_time.group(2) else 0
            merid = m_time.group(3).lower()
            if merid == "pm" and hr < 12:
                hr += 12
            elif merid == "am" and hr == 12:
                hr = 0
        try:
            y, m, d = [int(x) for x in date_str.split("-")]
            dt = datetime(y, m, d, hr, mn, tzinfo=EASTERN)
            iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue

        t_el = item.select_one(".header-slider_title, h2, h3, h4, h1")
        title = t_el.text.strip() if t_el else None
        if not title or re.match(r"^\d{4}-\d{2}", title):
            slug = a["href"].strip("/").split("/")[-1]
            title = slug.replace("apollo-music-cafe-", "").replace("-", " ").title()
        if not title:
            continue
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:90],
            "date": iso,
            "url": link,
            "venue": "Apollo Theater",
            "address": "253 W 125th St, New York, NY 10027",
            "price": None,
            "category": "theater",
        })
    return events


def scrape_tv_eye(url, ua, venue="TV Eye", address="1647 George St, Ridgewood, NY 11385"):
    """TV Eye Ridgewood (and other SeeTickets/Eventim white-label venue calendars)."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return []

    today = datetime.now(EASTERN).date()
    events = []
    seen = set()
    for ev in soup.select(".search-event"):
        name_el = ev.select_one(".hover-name") or ev.select_one(".event-name")
        date_el = ev.select_one(".hover-date")
        btn = ev.find("a", href=re.compile(r"/event/"))
        if not name_el or not date_el or not btn:
            continue
        title = name_el.get_text(" ", strip=True)
        tix = urljoin(url, btn["href"])
        d_txt = date_el.get_text(" ", strip=True).split(",")[-1].strip()
        m = re.search(r"([a-zA-Z]+)\s+(\d{1,2})", d_txt)
        if not m:
            continue
        try:
            mon_s = m.group(1)[:3]
            dt_naive = datetime.strptime(f"{mon_s} {m.group(2)} {today.year}", "%b %d %Y")
            d = dt_naive.date()
            if d < today:
                d = dt_naive.replace(year=today.year + 1).date()
            dt = datetime(d.year, d.month, d.day, 20, 0, tzinfo=EASTERN)
            iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:90],
            "date": iso,
            "url": tix,
            "venue": venue,
            "address": address,
            "category": "music",
            "price": None,
            "time_unknown": True,
        })
    return events


_LPR_INHOUSE_SPACE_RE = re.compile(r"(?i)\b(?:main\s+space|gallery|lpr|le\s+poisson\s+rouge|poisson\s+rouge)\b")


def scrape_le_poisson_rouge(url, ua):
    """Le Poisson Rouge (LPR) Greenwich Village direct concert calendar."""
    events = []
    seen = set()
    today = datetime.now(EASTERN).date()
    for page in range(1, 4):
        purl = url if page == 1 else f"{url.rstrip('/')}/page/{page}/"
        try:
            resp = _SESSION.get(purl, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
        except Exception:
            break
        cards = soup.select(".event")
        if not cards:
            break
        for c in cards:
            # Skip offsite "LPR Presents" shows at other venues (including out-of-state CA tour dates).
            space_el = c.select_one(".spaceTitle") or c.select_one(".event_space")
            space_txt = space_el.get_text(" ", strip=True) if space_el else ""
            if space_txt and not _LPR_INHOUSE_SPACE_RE.search(space_txt):
                continue
            title_el = c.select_one(".black_visible") or c.select_one(".entry-title")
            if not title_el:
                continue
            title = title_el.text.strip()
            if not title:
                continue
            date_el = c.select_one(".date")
            time_el = c.select_one(".time")
            link_el = c.select_one(".buy_now_link a") or c.select_one(".eventSingleLink") or c.select_one("a[href]")
            tix_url = link_el.get("href") if link_el else purl

            d_txt = date_el.text.strip() if date_el else ""
            t_txt = time_el.text.strip() if time_el else "19:00"
            m_date = re.search(r"([a-zA-Z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})?", d_txt)
            if not m_date:
                continue
            m_str, d_str = m_date.group(1), m_date.group(2)
            y_str = m_date.group(3) or str(today.year)
            try:
                dt_naive = datetime.strptime(f"{m_str[:3]} {d_str} {y_str}", "%b %d %Y")
                d = dt_naive.date()
                if d < today and not m_date.group(3):
                    d = dt_naive.replace(year=today.year + 1).date()
            except Exception:
                continue
            m_time = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)?", t_txt, re.IGNORECASE)
            hr, mn = 19, 0
            if m_time:
                hr, mn = int(m_time.group(1)), int(m_time.group(2))
                merid = (m_time.group(3) or "").lower()
                if merid == "pm" and hr < 12:
                    hr += 12
                elif merid == "am" and hr == 12:
                    hr = 0
            dt = datetime(d.year, d.month, d.day, hr, mn, tzinfo=EASTERN)
            iso = dt.astimezone(timezone.utc).isoformat()
            key = (title.lower(), iso)
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:90],
                "date": iso,
                "url": tix_url,
                "venue": "Le Poisson Rouge",
                "address": "158 Bleecker St, New York, NY 10012",
                "category": "music",
                "price": None,
                "time_unknown": not m_time,
            })
    return events


def parse_palladium_times_square(html, today=None):
    """Event cards on palladiumtimessquare.com/event_cat/upcoming-events/: title link, "MM/DD/YYYY"
    date and a "Doors: 6:00 pm" line (the only time it gives), plus a one-paragraph excerpt."""
    soup = BeautifulSoup(html, "html.parser")
    today = today or datetime.now(EASTERN).date()
    events, seen = [], set()
    for box in soup.select(".event-list-box-in"):
        a = box.select_one("h3 a[href]")
        date_el = box.select_one(".event-date")
        if not (a and date_el):
            continue
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        title = re.sub(r"^[^:]{3,40}\bPresents?:\s*", "", title)  # "Sean Healy Presents: ..."
        txt = date_el.get_text(" ", strip=True)
        m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", txt)
        if not (title and m):
            continue
        try:
            d = date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            continue
        if d < today:
            continue
        hr, mn = 19, 0
        t = re.search(r"Doors:\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)", txt, re.I)
        if t:
            hr, mn = int(t.group(1)) % 12 + (12 if t.group(3).lower() == "pm" else 0), int(t.group(2) or 0)
        iso = datetime(d.year, d.month, d.day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
        if (a["href"], iso) in seen:
            continue
        seen.add((a["href"], iso))
        ex = box.select_one(".event-list-box-excerpt")
        desc = re.sub(r"\s+", " ", ex.get_text(" ", strip=True)).strip() if ex else ""
        events.append({
            "name": title[:90], "date": iso, "url": a["href"],
            "venue": "Palladium Times Square", "address": "1515 Broadway, New York, NY 10036",
            "category": "music", "price": None, "description": desc[:300] or None,
            "time_unknown": not t,
        })
    return events


def scrape_palladium_times_square(url, ua):
    """Palladium Times Square's own calendar: concerts mostly not on the aggregators."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        resp.raise_for_status()
    except Exception:
        return []
    return parse_palladium_times_square(resp.text)


def scrape_nyc_ballet(url, ua):
    """New York City Ballet official season schedule and direct tickets."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=12)
        resp.raise_for_status()
        raw = resp.json()
    except Exception:
        return []

    events = []
    seen = set()
    records = raw if isinstance(raw, list) else []
    for item in records:
        title = item.get("title") or item.get("season_page_title")
        dt_str = item.get("perf_date")
        if not title or not dt_str:
            continue
        try:
            dt = datetime.fromisoformat(dt_str)
            iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
        tix = item.get("booking_link") or item.get("event_link") or "https://www.nycballet.com/"
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:90],
            "date": iso,
            "url": tix,
            "venue": "David H. Koch Theater (Lincoln Center)",
            "address": "20 Lincoln Center Plaza, New York, NY 10023",
            "category": "theater",
            "price": None,
        })
    return events


def scrape_arlenes_grocery(url, ua):
    """Arlene's Grocery live rock, indie & karaoke calendar via Afton Tickets API."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=12)
        resp.raise_for_status()
        raw = resp.json()
    except Exception:
        return []

    events = []
    seen = set()
    records = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    for item in records:
        title = item.get("event_name")
        dt_raw = item.get("start_time")
        if not title or not dt_raw:
            continue
        try:
            dt_local = datetime.strptime(dt_raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=EASTERN)
            iso = dt_local.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
        tix = item.get("buy_ticket_url") or "https://www.arlenesgrocerynyc.com/"
        min_p = item.get("min_price")
        price = f"${min_p}" if min_p is not None else None
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:90],
            "date": iso,
            "url": tix,
            "venue": "Arlene's Grocery",
            "address": "95 Stanton St, New York, NY 10002",
            "category": "music",
            "price": price,
        })
    return events


def _parse_eventbrite_server_data(page_html):
    """Exact start times from Eventbrite's embedded window.__SERVER_DATA__, keyed by event id.

    Discovery-page JSON-LD only carries a date ("2026-11-22"), which used to be stored as
    midnight UTC, i.e. 7-8pm the *previous* evening in New York. The server state has the
    real local start_date + start_time + timezone."""
    m = re.search(r'window\.__SERVER_DATA__\s*=\s*(\{.*?\});\s*(?:window\.|</script>)', page_html, re.DOTALL)
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
    except Exception:
        return {}
    out = {}
    stack = [data]
    while stack:
        obj = stack.pop()
        if isinstance(obj, list):
            stack.extend(obj)
            continue
        if not isinstance(obj, dict):
            continue
        eid = obj.get("eventbrite_event_id") or (obj.get("id") if obj.get("start_date") and obj.get("start_time") else None)
        if eid and obj.get("start_date"):
            try:
                tz = ZoneInfo(obj.get("timezone") or "America/New_York")
            except Exception:
                tz = EASTERN
            try:
                local = datetime.strptime(f"{obj['start_date']} {obj.get('start_time') or '19:00'}", "%Y-%m-%d %H:%M")
                out[str(eid)] = local.replace(tzinfo=tz).astimezone(timezone.utc)
            except (ValueError, TypeError):
                pass
        for v in obj.values():
            if isinstance(v, (dict, list)):
                stack.append(v)
    return out


def _eventbrite_event_id(event_url):
    m = re.search(r"-(\d{9,14})(?:[/?#]|$)", event_url or "") or re.search(r"/e/(\d{9,14})", event_url or "")
    return m.group(1) if m else None


def scrape_eventbrite_jsonld(url, ua):
    """Scrape Eventbrite search and organizer pages using Schema.org ItemList JSON-LD, with
    exact start times from the embedded server state."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    headers = {
        "User-Agent": ua or UA_CHROME,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Sec-Ch-Ua": '"Chromium";v="124", "Google Chrome";v="124"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"macOS"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }
    page = ""
    for attempt in range(2):
        _status, page = fetch_text(url, headers=headers, timeout=12, max_seconds=25)
        if "application/ld+json" in page or "__SERVER_DATA__" in page:
            break
        time.sleep(3 + attempt * 4)  # throttled / challenge page: back off once and retry
    else:
        # Raise instead of returning [] so the pipeline reports it and keeps the last good
        # data visibly ("serving stale cache") rather than silently.
        raise RuntimeError("Eventbrite returned a page without event data (likely rate-limited)")
    exact_starts = _parse_eventbrite_server_data(page)
    soup = BeautifulSoup(page, "html.parser")
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            data = json.loads(s.string)
            items_to_check = []
            if isinstance(data, dict):
                if data.get("@type") == "ItemList":
                    items_to_check.append(data)
                elif "@graph" in data and isinstance(data["@graph"], list):
                    for g in data["@graph"]:
                        if isinstance(g, dict) and g.get("@type") == "ItemList":
                            items_to_check.append(g)
            elif isinstance(data, list):
                for g in data:
                    if isinstance(g, dict) and g.get("@type") == "ItemList":
                        items_to_check.append(g)

            for d_item in items_to_check:
                for el in d_item.get("itemListElement", []):
                    item = el.get("item", {}) if isinstance(el, dict) else {}
                    if not item and isinstance(el, dict) and el.get("@type") == "Event":
                        item = el
                    name = item.get("name")
                    start = item.get("startDate")
                    event_url = item.get("url") or url
                    if not name or not start:
                        continue
                    exact = exact_starts.get(_eventbrite_event_id(event_url) or "")
                    try:
                        if exact is not None:
                            dt = exact
                        elif "T" in start:
                            dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
                        else:
                            # Date-only with no server state: assume a 7pm Eastern start on that
                            # date rather than midnight (which renders as the prior evening).
                            dt = datetime.fromisoformat(f"{start}T19:00:00").replace(tzinfo=EASTERN).astimezone(timezone.utc)
                    except Exception:
                        continue
                    if dt < now:
                        continue
                    key = (name.lower(), dt.date().isoformat())
                    if key in seen:
                        continue
                    seen.add(key)

                    offers = item.get("offers")
                    price = None
                    if isinstance(offers, dict):
                        p = offers.get("price") or offers.get("lowPrice")
                        if p is not None:
                            price = "Free" if str(p) in ("0", "0.0", "0.00") else f"${p}"
                    elif isinstance(offers, list) and offers:
                        p = offers[0].get("price") or offers[0].get("lowPrice")
                        if p is not None:
                            price = "Free" if str(p) in ("0", "0.0", "0.00") else f"${p}"

                    loc = item.get("location", {})
                    vname = None
                    lat = None
                    lng = None
                    addr_str = None
                    neigh_str = None
                    if isinstance(loc, dict):
                        vname = loc.get("name")
                        geo = loc.get("geo")
                        if isinstance(geo, dict):
                            lat = geo.get("latitude")
                            lng = geo.get("longitude")
                        addr = loc.get("address")
                        if isinstance(addr, dict):
                            street = addr.get("streetAddress", "")
                            city = addr.get("addressLocality", "")
                            region = addr.get("addressRegion", "")
                            addr_str = f"{street}, {city}, {region}".strip(", ")
                            neigh_str = city

                    ev_dict = {
                        "name": name,
                        "date": dt.isoformat(),
                        "url": event_url,
                        "venue": vname,
                        "price": price,
                    }
                    if lat is not None and lng is not None:
                        ev_dict["lat"] = lat
                        ev_dict["lng"] = lng
                    if addr_str:
                        ev_dict["address"] = addr_str
                    if neigh_str:
                        ev_dict["neighborhood"] = neigh_str
                    img_url = _extract_image_url(item.get("image"))
                    if img_url:
                        ev_dict["image"] = img_url
                    events.append(ev_dict)
        except Exception:
            continue
    return events


_EB_API_RE = re.compile(r"/(organizers|venues)/(\d{6,14})")
_NYC_CITIES = {"new york", "manhattan", "brooklyn", "queens", "bronx", "the bronx", "staten island",
               "long island city", "astoria", "flushing", "jamaica", "ridgewood", "forest hills",
               "jackson heights", "elmhurst", "woodside", "sunnyside", "corona", "bayside",
               "far rockaway", "rockaway beach", "rockaway park", "arverne", "maspeth",
               "middle village", "glendale", "richmond hill", "ozone park", "howard beach",
               "fresh meadows", "kew gardens", "rego park", "whitestone", "college point",
               "east elmhurst", "woodhaven", "south ozone park", "springfield gardens",
               "saint albans", "st. albans", "hollis", "queens village", "bellerose",
               "little neck", "douglaston", "oakland gardens", "cambria heights", "laurelton",
               "rosedale", "new york city", "nyc"}


def _eb_venue_in_nyc(vobj):
    """True when an Eventbrite API venue is in the five boroughs (organizers also tour and
    stream). Coordinates win; otherwise fall back to the city name."""
    addr = (vobj or {}).get("address") or {}
    try:
        lat, lng = float(vobj.get("latitude") or addr.get("latitude")), float(vobj.get("longitude") or addr.get("longitude"))
        if lat or lng:
            return nyc_geo.in_nyc(lat, lng)  # borough polygons: a bbox also takes in Hoboken/Jersey City
    except (TypeError, ValueError):
        pass
    city = (addr.get("city") or "").strip().lower()
    return (addr.get("region") or "NY").upper() == "NY" and city in _NYC_CITIES


def _eb_end_utc(ev, start):
    """ISO end time (UTC) when Eventbrite lists one after the start, else None."""
    try:
        end = datetime.fromisoformat(((ev.get("end") or {}).get("utc") or "").replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None
    return end.isoformat() if end > start else None


def _eb_availability(ev):
    """{"sold_out", "waitlist", "series"} for one Eventbrite event. The price stays the ticket price:
    the page decides how to word a sold-out listing (a free RSVP that filled up isn't a sold-out show)."""
    ta = ev.get("ticket_availability") or {}
    sold_out = bool(ta.get("is_sold_out"))
    return {"sold_out": sold_out, "waitlist": sold_out and bool(ta.get("waitlist_available")),
            "series": bool(ev.get("is_series"))}


def _apply_sold_out(e, info):
    """Copy Eventbrite's sold-out flags onto a listing (only the true ones, so events.json stays small)."""
    if not info.get("sold_out"):
        return False
    e["sold_out"] = True
    for key in ("waitlist", "series"):
        if info.get(key):
            e[key] = True
    return True


def _eb_price(ev):
    if ev.get("is_free"):
        return "Free"
    ta = ev.get("ticket_availability") or {}
    lo = ((ta.get("minimum_ticket_price") or {}).get("major_value"))
    hi = ((ta.get("maximum_ticket_price") or {}).get("major_value"))
    try:
        lo_f = float(lo) if lo is not None else None
        hi_f = float(hi) if hi is not None else None
    except (TypeError, ValueError):
        return None
    if lo_f == 0 and not hi_f:
        return "Free"  # $0 RSVP tickets
    lo_s = ("Free" if lo_f == 0 else f"${lo_f:.2f}".replace(".00", "")) if lo_f is not None else None
    hi_s = f"${hi_f:.2f}".replace(".00", "") if hi_f is not None else None
    if lo_s and hi_s and lo_s != hi_s:
        return f"{lo_s} - {hi_s}"
    return lo_s


def scrape_eventbrite_organizer(url, ua, max_pages=4):
    """Upcoming events for one Eventbrite organizer or venue via the public v3 JSON endpoints
    (/organizers/{id}/events/ or /venues/{id}/events/).

    One request per 50 events instead of a search-page crawl: Eventbrite 405s search pages
    from CI runners but serves these. The request asks only for our horizon window
    (start_date.range_*), and pages are spaced EVENTBRITE_API_GAP seconds apart so a run
    never bursts. Online-only events and events outside the five boroughs are dropped."""
    m = _EB_API_RE.search(url or "")
    if not m:
        return []
    kind, obj_id = m.groups()
    now = datetime.now(timezone.utc)
    today = datetime.now(EASTERN).date()
    window_end = today + timedelta(days=HORIZON_DAYS + 1)
    api_url = (f"https://www.eventbrite.com/api/v3/{kind}/{obj_id}/events/"
               "?order_by=start_asc&status=live&expand=venue,ticket_availability"
               f"&start_date.range_start={today.isoformat()}T00:00:00"
               f"&start_date.range_end={window_end.isoformat()}T00:00:00")
    headers = {"User-Agent": ua or UA_CHROME, "Accept": "application/json"}
    events, seen = [], set()
    continuation = None
    for page_no in range(max_pages):
        if page_no:
            time.sleep(EVENTBRITE_API_GAP)
        target = api_url + (f"&continuation={continuation}" if continuation else "")
        resp = _SESSION.get(target, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        for ev in data.get("events") or []:
            name = ((ev.get("name") or {}).get("text") or "").strip()
            start = (ev.get("start") or {}).get("utc")
            if not name or not start:
                continue
            try:
                dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now or ev.get("online_event"):
                continue
            vobj = ev.get("venue") if isinstance(ev.get("venue"), dict) else None
            if vobj and not _eb_venue_in_nyc(vobj):
                continue
            key = (name.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            vname = address = lat = lng = None
            if vobj:
                vname = vobj.get("name")
                addr_obj = vobj.get("address") or {}
                address = addr_obj.get("localized_address_display")
                loc_disp = addr_obj.get("localized_area_display") or addr_obj.get("city")
                if vname and loc_disp and loc_disp.lower() not in vname.lower():
                    vname = f"{vname} ({loc_disp})"
                try:
                    lat = float(vobj.get("latitude") or addr_obj.get("latitude"))
                    lng = float(vobj.get("longitude") or addr_obj.get("longitude"))
                except (TypeError, ValueError):
                    lat = lng = None
            if not vname:
                m_at = re.search(r"\bat\s+([A-Z0-9][^|(,\n]+)", name)
                if m_at:
                    vname = m_at.group(1).strip()
            e = {
                "name": name,
                "date": dt.isoformat(),
                "end": _eb_end_utc(ev, dt),
                "url": ev.get("url") or f"https://www.eventbrite.com/o/{obj_id}",
                "venue": vname,
                "lat": lat,
                "lng": lng,
                "price": _eb_price(ev),
                "description": clean_description((ev.get("summary") or "").strip()),
            }
            if address:
                e["address"] = address
            img_url = _extract_image_url(ev.get("logo") or ev.get("image"))
            if img_url:
                e["image"] = img_url
            _apply_sold_out(e, _eb_availability(ev))
            events.append(e)
        pag = data.get("pagination") or {}
        continuation = pag.get("continuation")
        if not pag.get("has_more_items") or not continuation:
            break
    return events


def scrape_lincoln_square_bid(url, ua, max_pages=6):
    """Scrape official Lincoln Square BID & Columbus Circle district events."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    horizon = now + timedelta(days=14)
    time_re = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap]m)\b", re.I)

    def _parse_items(soup_fragment):
        found_in_horizon = 0
        for item in soup_fragment.select(".event-item"):
            title_el = item.select_one(".event-item-content h3 a")
            if not title_el:
                continue
            name = title_el.get_text(strip=True)
            ev_url = title_el.get("href") or url

            ps = item.select(".event-item-content p")
            date_text = ps[0].get_text(" ", strip=True) if ps else ""
            venue_text = ps[1].get_text(strip=True) if len(ps) > 1 else "Lincoln Square / Columbus Circle"

            matches = re.findall(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", date_text)
            if not matches:
                continue
            m_start = matches[0]
            s_m, s_d = int(m_start[0]), int(m_start[1])
            if m_start[2]:
                s_y = int(m_start[2])
            else:
                resolved = _resolve_year(s_m, s_d, today)
                if not resolved:
                    continue
                s_y = resolved.year

            times = time_re.findall(date_text)
            if times:
                sh, smi, sap = int(times[0][0]), int(times[0][1] or 0), times[0][2].lower()
                s_hour = sh % 12 + (12 if sap == "pm" else 0)
                s_min = smi
            else:
                s_hour, s_min = 12, 0

            try:
                start_dt = datetime(s_y, s_m, s_d, s_hour, s_min, tzinfo=EASTERN).astimezone(timezone.utc)
            except Exception:
                continue

            if len(matches) > 1:
                m_end = matches[1]
                e_m, e_d = int(m_end[0]), int(m_end[1])
                if m_end[2]:
                    e_y = int(m_end[2])
                else:
                    resolved_e = _resolve_year(e_m, e_d, today)
                    e_y = resolved_e.year if resolved_e else s_y
                e_hour, e_min = (23, 59)
                if len(times) > 1:
                    eh, emi, eap = int(times[-1][0]), int(times[-1][1] or 0), times[-1][2].lower()
                    e_hour = eh % 12 + (12 if eap == "pm" else 0)
                    e_min = emi
                try:
                    end_dt = datetime(e_y, e_m, e_d, e_hour, e_min, tzinfo=EASTERN).astimezone(timezone.utc)
                except Exception:
                    end_dt = start_dt
            elif len(times) > 1:
                eh, emi, eap = int(times[-1][0]), int(times[-1][1] or 0), times[-1][2].lower()
                e_hour = eh % 12 + (12 if eap == "pm" else 0)
                try:
                    end_dt = datetime(s_y, s_m, s_d, e_hour, emi, tzinfo=EASTERN).astimezone(timezone.utc)
                except Exception:
                    end_dt = start_dt
            elif not times:
                # All-day listing without a clock time: keep it valid until the end of that ET day.
                end_dt = datetime(s_y, s_m, s_d, 23, 59, tzinfo=EASTERN).astimezone(timezone.utc)
            else:
                end_dt = start_dt

            if end_dt < now:
                continue
            if start_dt >= now:
                ev_dt = start_dt
            else:
                # Ongoing multi-day event: anchor to today's ET date at the parsed start time (or noon if all-day)
                # rather than the scraper's wall-clock `now`.
                ev_dt = datetime(today.year, today.month, today.day, s_hour, s_min, tzinfo=EASTERN).astimezone(timezone.utc)
            if ev_dt > horizon:
                continue

            found_in_horizon += 1
            key = (name.lower(), ev_dt.isoformat()[:16])
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": name,
                "date": ev_dt.isoformat(),
                "url": ev_url,
                "venue": venue_text or "Lincoln Square / Columbus Circle",
                "price": "Free" if "free" in item.get("class", []) or mentions_free(name) else None,
                "category": "theater" if any(k in name.lower() for k in ["opera", "theatre", "theater", "play", "dance"]) else "art",
                "time_unknown": not bool(times),
            })
        return found_in_horizon

    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        _parse_items(soup)

        # Follow "Load more" AJAX pagination (admin-ajax.php?action=lincoln_archive) when present.
        root = soup.find(attrs={"data-archive": "events"})
        config = root.get("data-config") if root else None
        sig = root.get("data-signature") if root else None
        if config and sig and max_pages > 1:
            parsed = urlparse(url)
            ajax_url = f"{parsed.scheme}://{parsed.netloc}/wp-admin/admin-ajax.php"
            for page in range(2, max_pages + 1):
                try:
                    r_page = _SESSION.post(
                        ajax_url,
                        headers={"User-Agent": ua},
                        data={
                            "action": "lincoln_archive",
                            "config": config,
                            "signature": sig,
                            "filters": json.dumps({"categories": [], "start": "", "end": "", "page": page}),
                        },
                        timeout=12,
                    )
                    if r_page.status_code != 200:
                        break
                    payload = r_page.json()
                    data = payload.get("data") if isinstance(payload, dict) and payload.get("success") else None
                    if not isinstance(data, dict) or not data.get("html"):
                        break
                    frag = BeautifulSoup(data["html"], "html.parser")
                    added = _parse_items(frag)
                    total_pages = int(data.get("pages") or 1)
                    if page >= total_pages or (added == 0 and len(frag.select(".event-item")) > 0):
                        break
                except Exception:
                    break
    except Exception:
        pass
    return events


_PETES_DATE_RE = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:st|nd|rd|th)?", re.I)
_PETES_TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", re.I)


def parse_petes_candy_store(page_html, now=None):
    """Events from Pete's calendar page: a styledDate heading per day followed by that day's
    event blocks (the day wrappers nest, so each event takes the nearest heading above it);
    each event's own time is the first line under its title."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    soup = BeautifulSoup(page_html, "html.parser")
    events, seen = [], set()
    is_date = lambda c: c and "styledDate" in c
    for ev in soup.find_all("div", class_=lambda c: c and c.endswith("__event")):
        day = ev.find_previous("div", class_=is_date)
        m = day and _PETES_DATE_RE.search(day.get_text(" ", strip=True))
        if not m:
            continue
        d = _resolve_year(datetime.strptime(m.group(1)[:3], "%b").month, int(m.group(2)), today)
        if not d:
            continue
        content = ev.find("div", class_=lambda c: c and "styledContentContainer" in c)
        title_el = content and content.find(class_=lambda c: c and "styledTitle" in c)
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            continue
        first = content.find(class_=lambda c: c and "styledContent" in c and "Container" not in c)
        tm = _PETES_TIME_RE.search(first.get_text(" ", strip=True) if first else "")
        if tm:
            hour = int(tm.group(1)) % 12 + (12 if tm.group(3).lower() == "p" else 0)
            minute = int(tm.group(2) or 0)
        else:
            hour, minute = 20, 0
        dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
        if dt < now or (title.lower(), dt) in seen:
            continue
        seen.add((title.lower(), dt))
        events.append({
            "name": title,
            "date": dt.isoformat(),
            "url": "https://www.petescandystore.com/calendar/",
            "venue": "Pete's Candy Store",
            "price": "Free / 1-drink min",
            "category": "music",
        })
    return events


def scrape_petes_candy_store(url, ua):
    """Pete's Candy Store — iconic Williamsburg backroom music, open mics, & comedy."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
        resp.raise_for_status()
        return parse_petes_candy_store(resp.text)
    except Exception:
        return []


def _squarespace_price(item):
    """A price the listing states, or None. Being on a venue's calendar doesn't make an event free."""
    body = re.sub(r"<[^>]+>", " ", f"{item.get('excerpt') or ''} {item.get('body') or ''}")
    text = html.unescape(f"{item.get('title') or ''}\n{body}")
    return admission_price(text) or ("Free" if mentions_free(text) else None)


def scrape_squarespace_calendar(url, ua, venue=None, address=None, title_strip_re=None):
    """Squarespace native JSON calendar API scraper. title_strip_re: a regex for text a club puts
    before every title ("WED 8 & 9:30 - Band"), removed so the title matches other listings."""
    events = []
    now = datetime.now(timezone.utc)
    try:
        json_url = url if "format=json" in url else (url + ("&" if "?" in url else "?") + "format=json")
        resp = _SESSION.get(json_url, headers={"User-Agent": ua}, timeout=12)
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("upcoming", []) or data.get("items", []):
            title = html.unescape(item.get("title") or "").strip()
            if title_strip_re:
                title = " ".join(re.sub(title_strip_re, "", title, flags=re.I).split()) or title
            start_ms = item.get("startDate")
            if not title or not start_ms:
                continue
            try:
                dt = datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc)
                if dt < now:
                    continue
                iso = dt.isoformat()
            except Exception:
                continue
            full_url = item.get("fullUrl")
            if full_url and not full_url.startswith("http"):
                domain = "/".join(url.split("/")[:3])
                full_url = f"{domain}{full_url}"
            entry = {
                "name": title,
                "date": iso,
                "url": full_url or url,
                "venue": venue,
                "price": _squarespace_price(item),
                "category": "music",
            }
            if address:
                entry["address"] = address
            events.append(entry)
    except Exception:
        pass
    return events


_WEEKDAYS = {
    "monday": 0, "mondays": 0,
    "tuesday": 1, "tuesdays": 1,
    "wednesday": 2, "wednesdays": 2,
    "thursday": 3, "thursdays": 3,
    "friday": 4, "fridays": 4,
    "saturday": 5, "saturdays": 5,
    "sunday": 6, "sundays": 6,
}


TRIVIA_LINKS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trivia_links.json")
_TRIVIA_HOLIDAYS = {(12, 24), (12, 25), (12, 31), (1, 1)}   # bars often skip the quiz; the list wouldn't say
_TRIVIA_CITY_FIX = {"brookyln": "Brooklyn", "queents": "Queens", "astoria": "Astoria", "bronx": "Bronx",
                    "the bronx": "Bronx"}


def nyc_trivia_list_venues(ua):
    """Every venue on NYC Trivia List (nyctrivialist.com): name, day, time, dayNote, location, neighborhood,
    coordinates, slug. The list page carries the whole citywide list in its Next.js data, so one request."""
    try:
        resp = _SESSION.get("https://www.nyctrivialist.com/venues/brooklyn", headers={"User-Agent": ua}, timeout=20)
        resp.raise_for_status()
    except Exception:
        return []
    chunks = []
    for m in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)</script>", resp.text, re.S):
        try:
            a = json.loads(m.group(1))
        except ValueError:
            continue
        if len(a) > 1 and isinstance(a[1], str):
            chunks.append(a[1])
    data, dec, out, seen = "".join(chunks), json.JSONDecoder(), [], set()
    for m in re.finditer(r'\{"_id":"[0-9a-f-]{36}","coordinates"', data):
        try:
            v, _ = dec.raw_decode(data, m.start())
        except ValueError:
            continue
        if v.get("_id") not in seen and (v.get("slug") or {}).get("current"):
            seen.add(v["_id"])
            out.append(v)
    return out


def _trivia_dates(weekday, note, today, weeks):
    """Dates of a venue's quiz in the next `weeks` weeks. Weekly unless the note says otherwise: 'last Tuesday
    of the month' keeps the last one; monthly, every-other-week and 'check website' nights are skipped, since
    the list doesn't say which week."""
    note = (note or "").lower()
    if re.search(r"monthly|every other|biweekly|check (?:the )?website|cancel|paused|hiatus", note) \
            and not re.search(r"\blast\b", note):
        return []
    first = today + timedelta(days=(weekday - today.weekday()) % 7)
    days = [first + timedelta(weeks=i) for i in range(weeks)]
    if re.search(r"\blast\b", note):
        days = [d for d in days if (d + timedelta(days=7)).month != d.month]
    return [d for d in days if (d.month, d.day) not in _TRIVIA_HOLIDAYS]


def scrape_nyc_trivia_list(_url, ua, weeks=3):
    """Weekly pub quizzes from NYC Trivia List, ~300 bars citywide (Geeks Who Drink, Brainy Trivia...). The link
    is the quiz host's page for that bar or the bar's website from trivia_links.json (scripts/
    refresh_trivia_links.py), else NYC Trivia List's venue page."""
    try:
        with open(TRIVIA_LINKS_FILE, encoding="utf-8") as f:
            links = json.load(f)
    except (OSError, ValueError):
        links = {}
    today = datetime.now(EASTERN).date()
    events = []
    for v in nyc_trivia_list_venues(ua):
        weekday = _WEEKDAYS.get(((v.get("day") or {}).get("name") or "").lower())
        tm = re.match(r"\s*(\d{1,2})(?::(\d{2}))?\s*([ap])m", v.get("time") or "", re.I)
        name = " ".join((v.get("name") or "").split())
        if weekday is None or not tm or not name:
            continue
        hour = int(tm.group(1)) % 12 + (12 if tm.group(3).lower() == "p" else 0)
        loc = v.get("location") or {}
        city = loc.get("city") or ""
        city = _TRIVIA_CITY_FIX.get(city.lower(), city)
        address = ", ".join(x for x in (loc.get("street"), city, " ".join(x for x in ("NY", loc.get("zipcode")) if x)) if x)
        coords = v.get("coordinates") or {}
        slug = v["slug"]["current"]
        for d in _trivia_dates(weekday, v.get("dayNote"), today, weeks):
            dt = datetime(d.year, d.month, d.day, hour, int(tm.group(2) or 0), tzinfo=EASTERN)
            e = {"name": f"Trivia Night at {name}", "date": dt.astimezone(timezone.utc).isoformat(),
                 "url": links.get(slug) or f"https://www.nyctrivialist.com/venue/{slug}",
                 "venue": name, "address": address, "price": None, "category": "gaming"}
            if coords.get("lat") and coords.get("lng"):
                e["lat"], e["lng"] = coords["lat"], coords["lng"]
            hood = (v.get("neighborhood") or {}).get("name")
            if hood:
                e["neighborhood"] = hood
            events.append(e)
    return events


def scrape_nyc_trivia_league(_url, ua):
    """NYC Trivia League — 70+ neighborhood pubs & breweries across 5 boroughs."""
    events = []
    try:
        resp = _SESSION.post(
            "https://nyctrivialeague.com/jm-ajax/get_listings/",
            data={"per_page": 100, "page": 1},
            headers={"User-Agent": ua},
            timeout=12,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.json().get("html", ""), "html.parser")
        today = datetime.now(EASTERN).date()
        weeks = 2
        for a in soup.select("article"):
            title_el = a.select_one(".card__title")
            tagline_el = a.select_one(".card__tagline")
            link_el = a.select_one("a[href]")
            if not title_el or not tagline_el:
                continue
            bar_name = title_el.get_text(strip=True)
            tagline = tagline_el.get_text(strip=True)
            event_url = link_el.get("href") if link_el else "https://nyctrivialeague.com/"
            m_day = re.search(r"\b(mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b", tagline, re.IGNORECASE)
            m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", tagline, re.IGNORECASE)
            if not m_day:
                continue
            weekday = _WEEKDAYS.get(m_day.group(1).lower())
            if weekday is None:
                continue
            hour = 19
            minute = 0
            if m_time:
                hour = int(m_time.group(1))
                minute = int(m_time.group(2) or 0)
                ampm = m_time.group(3).lower()
                if ampm == "pm" and hour != 12:
                    hour += 12
                elif ampm == "am" and hour == 12:
                    hour = 0
            ahead = (weekday - today.weekday()) % 7
            first_day = today + timedelta(days=ahead)
            data_cat = (a.get("data-categories") or "").lower()
            lat_str = a.get("data-latitude")
            lng_str = a.get("data-longitude")
            borough_name = None
            if "brooklyn" in data_cat:
                borough_name = "Brooklyn"
            elif "queens" in data_cat:
                borough_name = "Queens"
            elif "manhattan" in data_cat:
                borough_name = "Manhattan"
            elif "bronx" in data_cat:
                borough_name = "The Bronx"
            elif "staten" in data_cat:
                borough_name = "Staten Island"

            venue_display = f"{bar_name} ({borough_name})" if borough_name else bar_name
            lat_val = None
            lng_val = None
            if lat_str and lng_str:
                try:
                    lat_val = float(lat_str)
                    lng_val = float(lng_str)
                except Exception:
                    pass

            is_bingo = "bingo" in tagline.lower()
            title_prefix = "Mixtape Bingo" if is_bingo else "NYC Trivia Night"
            full_title = f"{title_prefix} @ {bar_name}"
            for w in range(weeks):
                d = first_day + timedelta(weeks=w)
                dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)
                events.append({
                    "name": full_title,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": event_url,
                    "venue": venue_display,
                    "lat": lat_val,
                    "lng": lng_val,
                    "price": "Free / No Cover",
                    "category": "gaming",
                })
    except Exception:
        pass
    return events


_PARKS_PAID_RE = re.compile(r"(?i)\b(admission|tickets?|prices?|cost|fee|entry)\b[^.$\n]{0,40}\$\s?(\d+(?:\.\d{2})?)")


# Parks partner sites the feed lists as free although getting in costs money. Wave Hill's own
# event pages say "Cost: Free with admission to the grounds"; the Merchant's House sells every
# Christmas Carol seat, but only some of its feed descriptions carry the price.
_PARKS_ADMISSION_SITES = (
    (re.compile(r"(?i)\bwave hill\b"), "Free with admission to the grounds"),
    (re.compile(r"(?i)\bmerchant'?s house\b"), None),
)
_PARKS_WITH_ADMISSION_RE = re.compile(
    r"(?i)\bfree with (?:paid |general |museum )?admission\b|\bincluded with (?:paid |general )?admission\b|"
    r"\badmission to the grounds\b")


def _parks_price(description, site=""):
    """The feed calls itself free, but partner events (Snug Harbor's lantern festival, house
    museums) say "Admission: Ticket prices start at $18" in the description. "Free with
    admission" stays that way rather than turning into Free, and so do the partner sites in
    _PARKS_ADMISSION_SITES (matched against `site`: park, location and title). "Free" otherwise,
    and for a suggested donation."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(description or "")))
    m = _PARKS_PAID_RE.search(text)
    if not m:
        if _PARKS_WITH_ADMISSION_RE.search(text):
            return "Free with admission"
        for site_re, price in _PARKS_ADMISSION_SITES:
            if site_re.search(site or ""):
                return price
    if not m or re.search(r"(?i)suggested donation|donations? (are )?(welcome|appreciated)", text[max(0, m.start() - 30):m.end()]):
        return "Free"
    amount = m.group(2).removesuffix(".00")
    return f"From ${amount}" if re.search(r"(?i)\b(start|from|starting)\b", m.group(0)) else f"${amount}"


def _parks_place(entry, lat=None, lng=None, park=None):
    """Pin a Parks event and name its neighbourhood from the city's boundaries ("Crown Heights", not the
    feed's "Brooklyn"), so neighbourhood pages and roundups can find it. Coordinates come from the feed,
    else from the park's own pin."""
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        pin = nyc_geo.park_pin(park or "", entry.get("address") or "") if park else None
        if not pin:
            return entry
        lat, lng = pin[0], pin[1]
    hood = nyc_geo.neighborhood_at(lat, lng)
    if not hood:
        return entry
    entry.setdefault("lat", lat)
    entry.setdefault("lng", lng)
    entry["neighborhood"] = hood
    return entry


def scrape_nyc_parks(url, ua):
    """NYC Parks Department official XML feed — 800+ free public events across all 5 boroughs."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    ns = {"event": "http://www.nycgovparks.org/eventsrss_ns/"}
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item"):
            title_el = item.find("title")
            raw_title = title_el.text.strip() if title_el is not None and title_el.text else ""
            if not raw_title:
                continue
            title = html.unescape(raw_title)

            link_el = item.find("link")
            link = link_el.text.strip() if link_el is not None and link_el.text else "https://www.nycgovparks.org/events"

            startdate_el = item.find("event:startdate", ns)
            starttime_el = item.find("event:starttime", ns)
            park_el = item.find("event:parknames", ns)
            loc_el = item.find("event:location", ns)
            cat_el = item.find("event:categories", ns)

            startdate = startdate_el.text.strip() if startdate_el is not None and startdate_el.text else ""
            starttime = starttime_el.text.strip() if starttime_el is not None and starttime_el.text else "10:00 am"
            park = park_el.text.strip() if park_el is not None and park_el.text else "NYC Park"
            loc = loc_el.text.strip() if loc_el is not None and loc_el.text else park
            cats_raw = cat_el.text.strip() if cat_el is not None and cat_el.text else ""
            desc_el = item.find("description")
            price = _parks_price(desc_el.text if desc_el is not None else "", f"{park} {loc} {title}")

            if not startdate:
                continue

            m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", starttime, re.IGNORECASE)
            hour = 10
            minute = 0
            if m_time:
                hour = int(m_time.group(1))
                minute = int(m_time.group(2) or 0)
                ampm = m_time.group(3).lower()
                if ampm == "pm" and hour != 12:
                    hour += 12
                elif ampm == "am" and hour == 12:
                    hour = 0
            try:
                dt = datetime.fromisoformat(f"{startdate}T{hour:02d}:{minute:02d}:00").replace(tzinfo=EASTERN).astimezone(timezone.utc)
            except Exception:
                continue

            if dt < now:
                continue

            key = (title.lower(), startdate, park.lower())
            if key in seen:
                continue
            seen.add(key)

            venue_str = f"{park} ({loc})" if loc and loc != park and len(loc) < 40 else park

            cat_lower = (cats_raw + " " + title).lower()
            if any(w in cat_lower for w in ["salsa", "bachata", "tango", "swing dance", "social dance", "lindy hop", "ballroom"]):
                cat = "dance"
            elif any(w in cat_lower for w in ["concert", "music", "dance", "performance"]):
                cat = "music"
            elif any(w in cat_lower for w in ["art", "crafts", "exhibit", "gallery"]):
                cat = "art"
            elif any(w in cat_lower for w in ["fitness", "yoga", "run", "sport", "cardio", "zumba"]):
                cat = "sports"
            elif any(w in cat_lower for w in ["movie", "film", "cinema"]):
                cat = "film"
            elif any(w in cat_lower for w in ["talk", "lecture", "tour", "history", "book"]):
                cat = "community"
            else:
                cat = "outdoors"

            coord_el = item.find("event:coordinates", ns)
            lat = lng = None
            if coord_el is not None and coord_el.text:
                parts = coord_el.text.split(";")[0].split(",")
                if len(parts) == 2:
                    lat, lng = parts[0].strip(), parts[1].strip()
            events.append(_parks_place({
                "name": title,
                "date": dt.isoformat(),
                "url": link,
                "venue": venue_str,
                "price": price,
                "category": cat,
            }, lat, lng, park if park != "NYC Park" else None))
    except Exception:
        pass
    return events


# NYC Parks category listings (schema.org microdata, paginated /pN). The XML feed above is
# capped at the next 300 events (~9 days); these pages reach the full horizon. Class-heavy
# categories (Shape Up NYC, rec centers, kids, seniors, online) are deliberately left out.
NYC_PARKS_CATEGORIES = {
    "hiking": "outdoors", "urbanparkrangers": "outdoors", "birding": "outdoors",
    "nature": "outdoors", "wildlife": "outdoors", "astronomy": "outdoors",
    "kayaking": "outdoors", "waterfront": "outdoors", "tours": "outdoors",
    "outdoor-fitness": "sports", "concerts": "music", "dance": "dance",
    "film": "film", "theater": "theater", "festivals": "community",
    "kids": "family",
}


def scrape_nyc_parks_categories(url, ua, max_pages=4):
    """NYC Parks free hikes, ranger walks, birding, kayaking, concerts, dance, film, and
    festivals across all five boroughs."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    failures = []
    for slug, default_cat in NYC_PARKS_CATEGORIES.items():
        if len(failures) >= 3 and not events:
            break
        for page in range(1, max_pages + 1):
            page_url = f"https://www.nycgovparks.org/events/{slug}" + (f"/p{page}" if page > 1 else "")
            try:
                status, text = fetch_text(page_url, headers={"User-Agent": ua})
                if status == 202 or not text.strip():
                    # nycgovparks' WAF answers rapid crawls with an empty 202, not an error
                    raise RuntimeError(f"throttled (HTTP {status}, {len(text)} bytes)")
                soup = BeautifulSoup(text, "html.parser")
            except Exception as exc:
                failures.append(f"{slug}: {exc}")
                if len(failures) >= 3 and not events:
                    break  # stop hammering a throttled host; raise below
                break
            finally:
                time.sleep(0.6)
            rows = soup.select('div[itemtype="http://schema.org/Event"]')
            if not rows:
                break
            reached_horizon = False
            for row in rows:
                a = row.select_one('[itemprop="name"] a')
                start_el = row.select_one('meta[itemprop="startDate"]')
                if not a or not start_el:
                    continue
                dt = _local_iso_to_utc(start_el.get("content"))
                if dt is None or dt < now:
                    continue
                if dt > horizon:
                    reached_horizon = True
                    continue
                title = html.unescape(a.get_text(" ", strip=True))
                key = (title.lower(), dt.isoformat())
                if key in seen:
                    continue
                seen.add(key)
                loc = row.select_one('[itemprop="location"]')
                place = loc.select_one('[itemprop="name"]') if loc else None
                park = None
                if loc:
                    m_park = re.search(r"\(in ([^)]+)\)", loc.get_text(" ", strip=True))
                    park = m_park.group(1).strip() if m_park else None
                venue = place.get_text(" ", strip=True) if place else (park or "NYC Parks")
                if park and park.lower() not in venue.lower():
                    venue = f"{venue} ({park})"
                street = row.select_one('meta[itemprop="streetAddress"]')
                locality = row.select_one('[itemprop="addressLocality"]')
                address = ", ".join(x for x in (
                    street.get("content", "").strip() if street else "",
                    locality.get_text(strip=True) if locality else "",
                ) if x)
                desc_el = row.select_one('[itemprop="description"]')
                body = row.get_text(" ", strip=True)
                entry = {
                    "name": title,
                    "date": dt.isoformat(),
                    "url": urljoin("https://www.nycgovparks.org", a.get("href", "")),
                    "venue": venue,
                    "price": "Free" if re.search(r"\bFree!?\b", body) else None,
                    "category": guess_category(title, default_cat, venue=venue),
                    "description": clean_description(desc_el.get_text(" ", strip=True)) if desc_el else None,
                }
                if address:
                    entry["address"] = address
                if locality:
                    entry["neighborhood"] = locality.get_text(strip=True)
                events.append(_parks_place(entry, park=park or venue))
            if reached_horizon:
                break
            time.sleep(0.2)
    if not events and failures:
        raise RuntimeError(f"all NYC Parks category fetches failed ({len(failures)}), e.g. {failures[0]}")
    return events


def scrape_nyc_for_free(url, ua):
    """NYC for FREE — curated free pop-up experiences, brand activations, and giveaways."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    today = datetime.now(EASTERN).date()
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for item in soup.select(".w-dyn-item"):
            link_el = item.select_one("a[href^='/events/']")
            if not link_el:
                continue
            href = link_el.get("href")
            full_url = f"https://www.nycforfree.co{href}" if href.startswith("/") else href

            head = item.find(["h2", "h3", "h4", "h5"])
            title = head.get_text(strip=True) if head else ""
            if not title:
                parts = [p.strip() for p in link_el.get_text(separator="|").split("|") if p.strip()]
                if len(parts) >= 2:
                    title = parts[1]
                elif parts:
                    title = parts[0]
            if not title or len(title) < 4:
                continue

            raw_text = item.get_text(separator=" | ", strip=True)
            stamp_matches = re.findall(r"(\d{4}-\d{2}-\d{2})\|(\d{2}:\d{2})", raw_text)
            date_matches = re.findall(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(\d{4})", raw_text, re.IGNORECASE)

            time_m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", raw_text, re.IGNORECASE)
            hour = 12
            minute = 0
            if time_m:
                hour = int(time_m.group(1))
                minute = int(time_m.group(2) or 0)
                ampm = time_m.group(3).lower()
                if ampm == "pm" and hour != 12:
                    hour += 12
                elif ampm == "am" and hour == 12:
                    hour = 0

            addr_m = re.search(r"(\d+[^|]+(?:St|Ave|Rd|Blvd|Way|Dr|Lane|Place|Pl|Square|Sq|Parkway|Pkwy)[^|]*(?:NY|USA)?)", raw_text)
            venue = addr_m.group(1).strip() if addr_m else "NYC Pop-up / Experience"
            if len(venue) > 60:
                venue = venue[:60]

            target_dates = []
            if stamp_matches:
                for d_str, t_str in stamp_matches:
                    try:
                        th, tm = map(int, t_str.split(":"))
                        dt = datetime.fromisoformat(f"{d_str}T{th:02d}:{tm:02d}:00").replace(tzinfo=EASTERN).astimezone(timezone.utc)
                        if dt >= now:
                            target_dates.append(dt)
                    except Exception:
                        pass
            elif date_matches:
                parsed_d = []
                for m, d, y in date_matches:
                    try:
                        dt = datetime.strptime(f"{m} {d} {y}", "%B %d %Y").replace(tzinfo=EASTERN)
                        parsed_d.append(dt)
                    except Exception:
                        pass
                if len(parsed_d) >= 2:
                    start_d, end_d = parsed_d[0].date(), parsed_d[1].date()
                    if end_d >= today:
                        active_d = max(today, start_d)
                        dt = datetime(active_d.year, active_d.month, active_d.day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
                        target_dates.append(dt)
                elif len(parsed_d) == 1:
                    dt = datetime(parsed_d[0].year, parsed_d[0].month, parsed_d[0].day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
                    if dt >= now:
                        target_dates.append(dt)

            if not target_dates:
                continue

            for dt in target_dates:
                key = (title.lower(), dt.date().isoformat())
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title,
                    "date": dt.isoformat(),
                    "url": full_url,
                    "venue": venue,
                    "price": "Free",
                    "category": guess_category(title, "community"),
                })
    except Exception:
        pass
    return events


def scrape_skip_the_small_talk(url, ua):
    """Skip the Small Talk official NYC events calendar from their Squarespace store."""
    api_url = "https://www.skipthesmalltalk.com/store?format=json"
    headers = {"User-Agent": ua or UA_CHROME}
    events = []
    seen = set()
    now = datetime.now(EASTERN)

    try:
        resp = _SESSION.get(api_url, headers=headers, timeout=12)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    for it in data.get("items") or []:
        cats = it.get("categories") or []
        if "New York City" not in cats or "Online" in cats:
            continue
        raw_title = (it.get("title") or "").strip()
        if not raw_title or raw_title.startswith("[RESCHEDULED") or raw_title.startswith("[CANCELLED"):
            continue

        dm = re.search(r":\s*([A-Za-z]+,\s+[A-Za-z]+\s+\d{1,2},\s+\d{4})", raw_title)
        if not dm:
            dm = re.search(r"([A-Za-z]+,\s+[A-Za-z]+\s+\d{1,2},\s+\d{4})", raw_title)
        if not dm:
            continue
        date_str = dm.group(1)

        clean_title = raw_title[:dm.start()].strip().rstrip(":")
        if not clean_title:
            clean_title = raw_title

        excerpt = it.get("excerpt") or ""
        soup = BeautifulSoup(excerpt, "html.parser")
        text = soup.get_text(separator="\n")

        tm = re.search(r"EVENT START-END TIME\s*\|\s*(\d{1,2}):(\d{2})\s*(am|pm)", text, re.IGNORECASE)
        wm = re.search(r"WHERE\s*\|\s*(.+)", text, re.IGNORECASE)

        hour, minute = 19, 0
        if tm:
            h = int(tm.group(1))
            m = int(tm.group(2))
            ampm = tm.group(3).lower()
            if ampm == "pm" and h != 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0
            hour, minute = h, m

        try:
            dt_naive = datetime.strptime(date_str, "%A, %B %d, %Y")
            dt = dt_naive.replace(hour=hour, minute=minute, tzinfo=EASTERN)
        except Exception:
            continue

        if dt < now - timedelta(hours=3):
            continue

        venue = "Skip the Small Talk NYC"
        address = None
        if wm:
            raw_where = wm.group(1).split("(")[0].strip()
            parts = [p.strip() for p in raw_where.split(",") if p.strip()]
            if parts:
                venue = parts[0]
                address = raw_where

        price = "$15"
        cents = it.get("salePriceCents") or it.get("priceCents")
        if cents:
            price = f"${cents / 100:.2f}".rstrip("0").rstrip(".")
        else:
            vars_list = it.get("variants") or []
            if vars_list:
                vp = vars_list[0].get("salePrice") or vars_list[0].get("price")
                if vp:
                    price = f"${vp / 100:.2f}".rstrip("0").rstrip(".")

        full_url = "https://www.skipthesmalltalk.com" + it.get("fullUrl", "")
        key = (clean_title.lower(), dt.strftime("%Y-%m-%d"))
        if key in seen:
            continue
        seen.add(key)

        ev_dict = {
            "name": clean_title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": full_url,
            "venue": venue,
            "price": price,
            "category": "community",
            "description": f"Skip the Small Talk social connection event at {venue}. {price}.",
        }
        if address:
            ev_dict["address"] = address
        events.append(ev_dict)

    return events


def _meetup_venue_hidden(vname_raw, street):
    """Meetup hides the venue from non-members: the listing then only names the group."""
    v = (vname_raw or "").strip().lower()
    return not (street or "").strip() and (not v or v in ("none", "see event description", "view point", "null", "needs a location", "tbd", "tba"))


MEETUP_WINDOW_FULL = 28      # a search page carries ~30 events; at/above this the window is saturated
MEETUP_MAX_WINDOW_FETCHES = 12


def scrape_meetup_windows(url, ua):
    """A Meetup keyword search returns one page (~30 events), so search date windows (this
    week, next week, the week after, then to the horizon) and merge them. A window that
    comes back full is split in half (down to single days) so busy topics aren't capped;
    total fetches per topic are bounded by MEETUP_MAX_WINDOW_FETCHES."""
    from urllib.parse import quote as _q
    today = datetime.now(EASTERN).date()
    pending = [(0, 6), (7, 13), (14, 20), (21, HORIZON_DAYS)]
    events, seen = [], set()
    fetches = 0
    failures = []
    while pending and fetches < MEETUP_MAX_WINDOW_FETCHES:
        a, b = pending.pop(0)
        start = datetime.combine(today + timedelta(days=a), datetime.min.time()).strftime("%Y-%m-%dT00:00:00-05:00")
        end = datetime.combine(today + timedelta(days=b), datetime.min.time()).strftime("%Y-%m-%dT23:59:00-05:00")
        win = f"{url}&dateRange=custom&customStartDate={_q(start)}&customEndDate={_q(end)}"
        if fetches:
            time.sleep(0.4)  # pace window fetches; Meetup throttles bursts from CI
        fetches += 1
        try:
            got = scrape_meetup(win, ua)
        except Exception as exc:
            failures.append(str(exc)[:120])
            got = []
        for ev in got:
            key = ((ev.get("name") or "").lower(), (ev.get("date") or "")[:16])
            if key not in seen:
                seen.add(key)
                events.append(ev)
        if len(got) >= MEETUP_WINDOW_FULL and b > a:
            mid = (a + b) // 2
            pending.extend([(a, mid), (mid + 1, b)])
        if failures and len(failures) == fetches and fetches >= 2:
            break  # throttled; stop hitting Meetup for this topic
    if failures and not events:
        raise RuntimeError(f"all {len(failures)} Meetup window fetches failed: {failures[0]}")
    if failures:
        print(f"  Meetup: {len(failures)}/{fetches} windows failed for {url[:90]}: {failures[0]}")
    return events

# Meetup calls anything without a Meetup fee free, but many groups sell the actual tickets
# elsewhere ("Get tickets at eventbrite...", "*Paid Event* ($125 per guest)", "Two events for the
# price of one", "$12 suggested donation"). Free sign-ups elsewhere ("register here") don't count.
_MEETUP_PAID_RE = re.compile(
    r"(?i)\b(?:get (?:your )?tickets?|tickets? (?:at|here|required)|buy (?:your |a )?tickets?|"
    r"grab a ticket|need (?:a )?tickets?|purchase (?:a )?tickets?|paid event|price of|"
    r"rsvp here to secure|ticket price)\b|\$\s?\d|"
    r"eventbrite\.|evbuc\.com|leisurelyapp\.|newyorksocialnetwork\.com")


def meetup_paid_elsewhere(description):
    """True when a Meetup event's description says the tickets are paid or sold on another site."""
    return bool(_MEETUP_PAID_RE.search(description or ""))


def _meetup_price(base_price, name, description):
    """Resolve Meetup's default 'Free' when the listing names an admission price or sells tickets elsewhere."""
    if base_price != "Free":
        return base_price
    desc = description or ""
    extracted = admission_price(f"{name or ''} {desc}")
    if extracted:
        return extracted
    if meetup_paid_elsewhere(desc):
        return None
    return "Free"


def scrape_meetup(url, ua):
    """Meetup.com — in-person community events (search pages and direct group pages)."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    spam_words = [
        "zoom", "webinar", "virtual", "online event", "from home",
        "speed dating from home", "instant zoom", "match from home"
    ]
    try:
        resp = _SESSION.get(
            url,
            headers={
                "User-Agent": ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=25,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        def _format_meetup_venue(vname, street, city_hint, region_hint, org_name):
            vname = (vname or "").strip()
            street = (street or "").strip()
            city_hint = (city_hint or "").strip()
            region_hint = (region_hint or "").strip()
            org_name = (org_name or "").strip()

            full_addr_parts = [p for p in (street, city_hint, region_hint) if p]
            full_addr = ", ".join(full_addr_parts)

            invalid_v = not vname or vname.lower() in [
                "none", "see event description", "view point", "null", "needs a location", "tbd", "tba"
            ]
            if invalid_v:
                if street:
                    vname = f"{street}, {city_hint}" if city_hint and city_hint.lower() not in street.lower() else street
                elif org_name and city_hint:
                    vname = f"{org_name} ({city_hint})"
                elif org_name:
                    vname = org_name
                elif city_hint:
                    vname = f"NYC Meetup ({city_hint})"
                else:
                    vname = "NYC Community Location"
            else:
                if street and street.lower() not in vname.lower():
                    if city_hint and city_hint.lower() not in ("new york", "new york city", "nyc") and city_hint.lower() not in street.lower() and city_hint.lower() not in vname.lower():
                        vname = f"{vname} ({street}, {city_hint})"
                    else:
                        vname = f"{vname} ({street})"
                elif city_hint and city_hint.lower() not in ("new york", "new york city", "nyc") and city_hint.lower() not in vname.lower():
                    vname = f"{vname} ({city_hint})"

            if not full_addr and org_name:
                full_addr = org_name
            return vname, full_addr

        # 1. Parse Schema.org JSON-LD blocks
        for s in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(s.string)
                if not isinstance(data, list):
                    if isinstance(data, dict) and data.get("@type") == "Event":
                        data = [data]
                    else:
                        continue

                for ev in data:
                    if not isinstance(ev, dict) or ev.get("@type") != "Event":
                        continue

                    mode = (ev.get("eventAttendanceMode") or "").lower()
                    if "online" in mode:
                        continue

                    loc = ev.get("location", {})
                    if not isinstance(loc, dict) or loc.get("@type") == "VirtualLocation":
                        continue

                    name = (ev.get("name") or "").strip()
                    if not name:
                        continue

                    name_lower = name.lower()
                    if any(w in name_lower for w in spam_words):
                        continue

                    raw_date = ev.get("startDate")
                    if not raw_date:
                        continue
                    try:
                        dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(timezone.utc)
                    except Exception:
                        continue

                    if dt < now:
                        continue

                    key = (name_lower, dt.isoformat()[:10])
                    if key in seen:
                        continue
                    seen.add(key)

                    vname_raw = (loc.get("name") or "").strip()
                    addr = loc.get("address")
                    city_hint = ""
                    region_hint = ""
                    street = ""
                    if isinstance(addr, dict):
                        street = (addr.get("streetAddress") or "").strip()
                        city_hint = (addr.get("addressLocality") or "").strip()
                        region_hint = (addr.get("addressRegion") or "").strip()

                    org = ev.get("organizer")
                    org_name = org.get("name", "") if isinstance(org, dict) else ""
                    vname, full_addr = _format_meetup_venue(vname_raw, street, city_hint, region_hint, org_name)

                    lat = None
                    lng = None
                    geo = loc.get("geo")
                    if isinstance(geo, dict):
                        try:
                            lat = float(geo.get("latitude"))
                            lng = float(geo.get("longitude"))
                        except Exception:
                            pass

                    price = "Free"
                    offers = ev.get("offers")
                    if isinstance(offers, dict):
                        p = str(offers.get("price", "")).strip()
                        if p and p not in ["0", "0.00", "0.0"]:
                            price = f"${p}"
                    elif isinstance(offers, list) and offers:
                        p = str(offers[0].get("price", "")).strip()
                        if p and p not in ["0", "0.00", "0.0"]:
                            price = f"${p}"

                    price = _meetup_price(price, name, ev.get("description"))
                    desc = (ev.get("description") or "").strip()[:250]
                    event_url = ev.get("url") or url

                    events.append({
                        "name": name,
                        "date": dt.isoformat(),
                        "url": event_url,
                        "venue": vname,
                        "venue_unknown": _meetup_venue_hidden(vname_raw, street),
                        "address": full_addr,
                        "lat": lat,
                        "lng": lng,
                        "price": price,
                        "description": clean_description(desc),
                    })
            except Exception:
                pass

        # 2. Parse __NEXT_DATA__ Apollo state (captures group event pages & additional search results)
        nd = soup.find("script", id="__NEXT_DATA__")
        if nd and nd.string:
            try:
                apollo = json.loads(nd.string).get("props", {}).get("pageProps", {}).get("__APOLLO_STATE__", {})
                for k, ev in apollo.items():
                    if not k.startswith("Event:") or not isinstance(ev, dict):
                        continue
                    if ev.get("eventType") != "PHYSICAL":
                        continue

                    name = (ev.get("title") or "").strip()
                    if not name:
                        continue
                    name_lower = name.lower()
                    if any(w in name_lower for w in spam_words):
                        continue

                    raw_date = ev.get("dateTime")
                    if not raw_date:
                        continue
                    try:
                        dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(timezone.utc)
                    except Exception:
                        continue
                    if dt < now:
                        continue

                    key = (name_lower, dt.isoformat()[:10])
                    if key in seen:
                        continue
                    seen.add(key)

                    v_obj = ev.get("venue") or {}
                    if isinstance(v_obj, dict) and "__ref" in v_obj:
                        v_obj = apollo.get(v_obj["__ref"], {}) or {}
                    g_obj = ev.get("group") or {}
                    if isinstance(g_obj, dict) and "__ref" in g_obj:
                        g_obj = apollo.get(g_obj["__ref"], {}) or {}

                    vname_raw = (v_obj.get("name") or "").strip() if isinstance(v_obj, dict) else ""
                    street = (v_obj.get("address") or "").strip() if isinstance(v_obj, dict) else ""
                    city_hint = (v_obj.get("city") or "").strip() if isinstance(v_obj, dict) else ""
                    region_hint = (v_obj.get("state") or "").strip() if isinstance(v_obj, dict) else ""
                    org_name = (g_obj.get("name") or "").strip() if isinstance(g_obj, dict) else ""

                    vname, full_addr = _format_meetup_venue(vname_raw, street, city_hint, region_hint, org_name)

                    lat = None
                    lng = None
                    if isinstance(v_obj, dict):
                        try:
                            if v_obj.get("lat") is not None and v_obj.get("lng") is not None:
                                lat = float(v_obj["lat"])
                                lng = float(v_obj["lng"])
                            elif v_obj.get("lat") is not None and v_obj.get("lon") is not None:
                                lat = float(v_obj["lat"])
                                lng = float(v_obj["lon"])
                        except Exception:
                            pass

                    price = "Free"
                    fee = ev.get("feeSettings")
                    if isinstance(fee, dict) and fee.get("amount"):
                        price = f"${fee['amount']}"

                    price = _meetup_price(price, name, ev.get("description"))
                    desc = (ev.get("description") or "").strip()[:250]
                    event_url = ev.get("eventUrl") or url

                    events.append({
                        "name": name,
                        "date": dt.isoformat(),
                        "url": event_url,
                        "venue": vname,
                        "venue_unknown": _meetup_venue_hidden(vname_raw, street),
                        "address": full_addr,
                        "lat": lat,
                        "lng": lng,
                        "price": price,
                        "description": clean_description(desc),
                    })
            except Exception:
                pass
    except requests.exceptions.RequestException:
        raise  # 429/403/timeouts must not look like "no events" (callers serve stale cache)
    except Exception:
        pass
    return events



# Startup/tech events (mostly Luma): founders, VCs, AI, hackathons, demo/pitch nights.
TECH_EVENT_RE = re.compile(
    r"\b(?:startups?|founders?|co-?founder|vcs?|venture|investors?|fundrais\w*|pitch(?:es| night| showcase)?|"
    r"demo (?:day|night)|hackathon|hack night|ai|llms?|agents?|genai|gen ai|machine learning|ml|deep ?tech|"
    r"saas|devs?|developers?|engineers?|engineering|coding|code|software|product (?:managers?|teams?)|"
    r"robotics?|crypto|blockchain|web3|biotech|climate ?tech|accelerator|incubator|co-?working|"
    r"langchain|y ?combinator|cloud|agile|scrum|claude|chatgpt|openai|kubernetes|"
    r"data science|cybersecurity|infra|devops|b2b|gtm|life sciences|demo day|ecosystem)\b|"
    r"tech|robot",  # substrings: AgeTech, Health2Tech, TechWalk, TechCrunch, RoboNYC
    re.I,
)


def _luma_entry_to_event(entry, now, default_category="community"):
    """One Luma API entry ({event, calendar, hosts, ticket_info}) -> our event dict, or None."""
    ev = entry.get("event") or {}
    name = (ev.get("name") or "").strip()
    if not name or is_placeholder_or_closed_event(name):
        return None

    start_at = ev.get("start_at")
    if not start_at:
        return None
    try:
        dt = datetime.fromisoformat(start_at.replace("Z", "+00:00"))
        if dt.astimezone(timezone.utc) < now:
            return None
        iso_date = dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return None

    slug = ev.get("url") or ""
    link = slug if slug.startswith("http") else f"https://lu.ma/{slug}"

    geo = ev.get("geo_address_info") or {}
    cal = entry.get("calendar") or {}

    if geo.get("mode") == "shown" and (geo.get("address") or geo.get("short_address")):
        addr = geo.get("address") or geo.get("short_address")
        city = geo.get("city") or "New York"
        venue = addr if city.lower() in addr.lower() else f"{addr}, {city}"
    elif geo.get("sublocality") or geo.get("city"):
        subloc = geo.get("sublocality") or geo.get("city")
        venue = f"{subloc} (RSVP for address)"
    elif cal.get("name") and cal.get("name").lower() != "personal":
        venue = cal.get("name")
    else:
        venue = "New York"

    coord = ev.get("coordinate") or geo.get("place_coordinate") or {}
    lat = coord.get("latitude")
    lng = coord.get("longitude")
    address = geo.get("full_address") or geo.get("address") or ""
    neighborhood = geo.get("sublocality") or ""

    t_info = entry.get("ticket_info") or {}
    price = None
    if t_info.get("is_free"):
        price = "Free"
    elif t_info.get("price"):
        cents = t_info["price"].get("cents")
        if cents == 0:
            price = "Free"
        elif cents is not None:
            price = f"${cents / 100:.2f}".rstrip("0").rstrip(".")

    hosts = [h.get("name") for h in (entry.get("hosts") or []) if h.get("name")]
    cal_desc = cal.get("description_short")
    desc_parts = []
    if hosts:
        h_str = ", ".join(hosts[:3])
        desc_parts.append(f"Hosted by {h_str}")
    if cal_desc:
        desc_parts.append(cal_desc)
    desc = " • ".join(desc_parts)[:250] if desc_parts else None

    cat = guess_category(name, default_category, venue=venue)
    cal_name = ((entry.get("calendar") or {}).get("name") or "")
    if cat in ("community", "other") and (TECH_EVENT_RE.search(name) or TECH_EVENT_RE.search(cal_name)):
        cat = "tech"

    ev_dict = {
        "name": name,
        "date": iso_date,
        "url": link,
        "venue": venue,
        "price": price,
        "category": cat,
        "description": desc,
    }
    if lat is not None and lng is not None:
        ev_dict["lat"] = lat
        ev_dict["lng"] = lng
    if address:
        ev_dict["address"] = address
    if neighborhood:
        ev_dict["neighborhood"] = neighborhood
    cover = ev.get("cover_url") or ev.get("social_image_url")
    if isinstance(cover, str) and cover.startswith("http"):
        ev_dict["image"] = cover

    return ev_dict


# Luma calendars to follow. Seeded by hand; scrape_luma and other sources' lu.ma links add more
# (cached), so new NYC organizers on Luma get picked up without code changes.
LUMA_CALENDAR_SEEDS = {
    "cal-kg8nCyYpt6LUZ89": "Context Engineering Guild of New York City",
    "cal-v16GxkbCbT7bTxk": "Higgsfield AI",
    "cal-k16J0uoB4bUd2M9": "Databento",
    "cal-1o9fV45TOfLySKM": "Index Chinatown",
    "cal-bwxXhCsVdVffTmW": "ElevenLabs",
    "cal-qeFdfuQasKizGRs": "Protege",
    "cal-EDisCieHa0mXu0b": "AI After 5",
    "cal-m38PCKUwiKmJuxP": "AI/ML Lecture & Networking @ NYC",
    "cal-W5OAThppwsCAxK3": "New York Coworking Friends",
    "cal-cv816PW6bxfYMVP": "OpenRouter Events",
    "cal-DJ6HihLbtzG3aak": "Pensar",
    "cal-sU459DUvrKRvaSz": "Another World (629 Nostrand Ave, Crown Heights)",
    "cal-E52X2gCs1vqOHxD": "The Salon (Salon on Kingston, Crown Heights)",
    "cal-Q8l315UsVMWb6h6": "Reading Rhythms NYC (Kollectiv, Astoria)",
    "cal-XcMpy1tLcMbeoah": "letters for later (The Rabbit Books and Bar)",
}
LUMA_CALENDARS_CACHE_PATH = os.path.join(CACHE_DIR, "luma_calendars.json")
# Every calendar we know (seeds + discovered, ~370 in Dec 2026). Reading only the first 80 left
# ~450 NYC events a run unread; Luma answered 290 calendar requests at 4-6 threads without refusing.
LUMA_MAX_CALENDARS = 400
LUMA_LOCAL_CATEGORIES = {
    "cat-family": "Family", "cat-books": "Books", "cat-games": "Games", "cat-fooddrink": "Food & Drink",
    "cat-running": "Running", "cat-AzVAf6VmE9JEre4": "Arts & Culture", "cat-climate": "Climate",
    "cat-0Km9ZnuBjFAjwFl": "Fitness", "cat-C1VaNLnt25w9t6c": "Wellness",
    "cat-tech": "Tech", "cat-ai": "AI", "cat-crypto": "Crypto",
}
_LUMA_CATEGORY_DEFAULTS = {
    "cat-tech": "tech", "cat-ai": "tech", "cat-crypto": "tech",
    "cat-family": "family", "cat-books": "books", "cat-games": "gaming", "cat-fooddrink": "food",
    "cat-running": "sports", "cat-AzVAf6VmE9JEre4": "art", "cat-0Km9ZnuBjFAjwFl": "sports",
}
_NYC_CENTER = (40.7306, -73.9866)


def _load_luma_calendars():
    cals = dict(LUMA_CALENDAR_SEEDS)
    try:
        with open(LUMA_CALENDARS_CACHE_PATH) as f:
            cals.update(json.load(f).get("calendars") or {})
    except (OSError, ValueError):
        pass
    return cals


def _save_luma_calendars(cals, resolved_urls):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(LUMA_CALENDARS_CACHE_PATH, "w") as f:
            json.dump({"calendars": cals, "resolved_urls": sorted(resolved_urls)}, f)
    except OSError:
        pass


_LUMA_DISCOVERED = {}
_luma_tech_urls = set()


def _remember_luma_calendar(cal):
    cal = cal or {}
    api_id, name = cal.get("api_id"), (cal.get("name") or "").strip()
    if api_id and api_id.startswith("cal-") and name and name.lower() != "personal":
        _LUMA_DISCOVERED[api_id] = name


_NYC_HIDDEN_LOC_RE = re.compile(r"\b(new york|manhattan|brooklyn|queens|bronx|staten island|nyc|soho|tribeca|flatiron|midtown|williamsburg|dumbo|chelsea|east village|west village|lower east side)\b", re.I)
_ONLINE_LOC_RE = re.compile(r"\b(online|virtual|zoom|webinar|livestream|remote)\b", re.I)


def _near_nyc(ev, km=40):
    import math
    lat, lng = ev.get("lat"), ev.get("lng")
    if lat is None or lng is None:
        # Keep in-person NYC events whose exact street address is hidden until RSVP
        loc = f"{ev.get('venue') or ''} {ev.get('neighborhood') or ''} {ev.get('address') or ''}"
        if _ONLINE_LOC_RE.search(loc) or _ONLINE_LOC_RE.search(ev.get("name") or ""):
            return False
        return bool(_NYC_HIDDEN_LOC_RE.search(loc))
    dy = (float(lat) - _NYC_CENTER[0]) * 111.0
    dx = (float(lng) - _NYC_CENTER[1]) * 111.0 * math.cos(math.radians(_NYC_CENTER[0]))
    return math.hypot(dx, dy) <= km


def _luma_links_from_last_run():
    """lu.ma / luma.com event links any source published last run (e.g. Partiful, Do617, venues)."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return set()
    out = set()
    for v in data.get("venues") or []:
        for e in v.get("events") or []:
            for u in [e.get("url")] + [a.get("url") for a in e.get("_alt_sources") or []]:
                m = re.match(r"https?://(?:www\.)?(?:lu\.ma|luma\.com)/([A-Za-z0-9_-]+)/?$", (u or "").strip())
                if m and m.group(1) not in ("nyc", "discover", "home", "explore"):
                    out.add(m.group(1))
    return out


def scrape_luma_calendars(url, ua):
    """Upcoming NYC-area events from every Luma calendar we follow (seeds + discovered)."""
    from concurrent.futures import ThreadPoolExecutor
    headers = {"User-Agent": ua, "Accept": "application/json"}
    cals = _load_luma_calendars()
    cals.update(_LUMA_DISCOVERED)
    try:
        with open(LUMA_CALENDARS_CACHE_PATH) as f:
            resolved = set(json.load(f).get("resolved_urls") or [])
    except (OSError, ValueError):
        resolved = set()

    # Learn the calendar behind event links other sources published (capped per run)
    for slug in sorted(_luma_links_from_last_run() - resolved)[:25]:
        resolved.add(slug)
        try:
            d = _SESSION.get(f"https://api.lu.ma/url?url={slug}", headers=headers, timeout=10).json().get("data") or {}
        except Exception:
            continue
        cal = d.get("calendar") or {}
        if cal.get("api_id") and cal.get("name") and cal["name"].lower() != "personal":
            cals[cal["api_id"]] = cal["name"]

    now = datetime.now(timezone.utc)

    def fetch(cal_id):
        try:
            r = _SESSION.get("https://api.lu.ma/calendar/get-items",
                             params={"calendar_api_id": cal_id, "period": "future", "pagination_limit": 50},
                             headers=headers, timeout=15)
            r.raise_for_status()
            return r.json().get("entries") or []
        except Exception:
            return []

    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=6) as ex:
        for entries in ex.map(fetch, list(cals)[:LUMA_MAX_CALENDARS]):
            cal_events = []
            for entry in entries:
                ev = _luma_entry_to_event(entry, now)
                if not ev or not _near_nyc(ev):
                    continue
                key = (ev["name"].lower(), ev["date"][:16])
                if key not in seen:
                    seen.add(key)
                    cal_events.append(ev)
            # A mostly-tech organizer's other events (mixers, lunches, info sessions) are tech too
            if cal_events and sum(e["category"] == "tech" for e in cal_events) * 2 >= len(cal_events):
                for e in cal_events:
                    if e["category"] in ("community", "other"):
                        e["category"] = "tech"
            events.extend(cal_events)
    _save_luma_calendars(cals, resolved)
    return events


def scrape_luma(url, ua):
    """Scrape curated NYC tech, AI, startup, and community events from Luma."""
    api_url = "https://api.lu.ma/discover/get-paginated-events?discover_place_api_id=discplace-Izx1rQVSh8njYpP"
    headers = {
        "User-Agent": ua,
        "Accept": "application/json",
    }
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    cursor = None

    for _ in range(12):
        req_url = api_url
        if cursor:
            req_url += f"&pagination_cursor={cursor}"
        try:
            resp = _SESSION.get(req_url, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            break

        entries = data.get("entries") or []
        for entry in entries:
            ev_dict = _luma_entry_to_event(entry, now)
            if not ev_dict:
                continue
            key = (ev_dict["name"].lower(), ev_dict["date"][:10])
            if key in seen:
                continue
            seen.add(key)
            _remember_luma_calendar(entry.get("calendar"))
            events.append(ev_dict)

        if not data.get("has_more") or not data.get("next_cursor"):
            break
        cursor = data.get("next_cursor")

    # Category feeds by coordinates reach well past the ~22 curated "NYC" picks. Tech/AI/crypto
    # (~150 startup events a fortnight) go to the default-off "Tech & Startups" bucket.
    for cat_id in LUMA_LOCAL_CATEGORIES:
        cursor = None
        for _ in range(6):
            q = (f"https://api.lu.ma/discover/get-paginated-events?latitude={_NYC_CENTER[0]}"
                 f"&longitude={_NYC_CENTER[1]}&pagination_limit=50&discover_category_api_id={cat_id}")
            if cursor:
                q += f"&pagination_cursor={cursor}"
            try:
                data = _SESSION.get(q, headers=headers, timeout=15).json()
            except Exception:
                break
            for entry in data.get("entries") or []:
                ev_dict = _luma_entry_to_event(entry, now, _LUMA_CATEGORY_DEFAULTS.get(cat_id, "community"))
                if ev_dict and cat_id in ("cat-tech", "cat-ai", "cat-crypto"):
                    _luma_tech_urls.add(ev_dict["url"])  # tech even if first seen in another feed
                if not ev_dict or not _near_nyc(ev_dict) or re.match(r"\s*private event\b", ev_dict["name"], re.I):
                    continue
                key = (ev_dict["name"].lower(), ev_dict["date"][:10])
                if key in seen:
                    continue
                seen.add(key)
                _remember_luma_calendar(entry.get("calendar"))
                events.append(ev_dict)
            if not data.get("has_more") or not data.get("next_cursor"):
                break
            cursor = data["next_cursor"]

    for ev_dict in events:
        if ev_dict.get("category") in ("community", "other") and ev_dict["url"] in _luma_tech_urls:
            ev_dict["category"] = "tech"
    _luma_tech_urls.clear()

    if _LUMA_DISCOVERED:  # persist so scrape_luma_calendars follows them (it may run concurrently)
        try:
            with open(LUMA_CALENDARS_CACHE_PATH) as f:
                cached = json.load(f)
        except (OSError, ValueError):
            cached = {}
        cals = {**(cached.get("calendars") or {}), **_LUMA_DISCOVERED}
        _save_luma_calendars(cals, set(cached.get("resolved_urls") or []))
    return events


def scrape_thisweekinswingnyc(url, ua):
    """This Week in Swing NYC — comprehensive weekly calendar of Lindy Hop, Swing, Balboa & Blues dances."""
    events = []
    now = datetime.now(timezone.utc)
    now_eastern = datetime.now(EASTERN)
    min_date = now_eastern.date() - timedelta(days=1)

    month_map = {
        "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
        "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12
    }

    known_venues = [
        (["frim fram", "ysbd", "you should be dancing", "saturday night swings", "white heat"], "You Should Be Dancing (YSBD)"),
        (["midtown swings", "danznik"], "Danznik Studios"),
        (["back room"], "The Back Room"),
        (["gotham jazz", "somewhere nowhere"], "Somewhere Nowhere NYC"),
        (["terra blues"], "Terra Blues"),
        (["friday night blues", "hungarian house"], "Hungarian House (Blues Dance NY)"),
        (["swing remix", "good shepherd"], "Good Shepherd Church"),
        (["the keep", "positively swingin"], "The Keep (Bushwick)"),
        (["young ethel"], "Young Ethel's (South Brooklyn)"),
        (["the box house", "box house hotel"], "The Box House Hotel (Greenpoint)"),
        (["the last word", "astoria swing"], "The Last Word (Astoria)"),
        (["harlem swing dance", "street dance"], "Harlem Swing Dance Society"),
        (["connolly", "sock hop"], "Connolly's Pub (Times Square)"),
        (["kilowatt", "lindy lab"], "Kilowatt Dance Studio"),
        (["mehanata", "jazz on ludlow"], "Mehanata (Lower East Side)"),
        (["pangea"], "Pangea (East Village)"),
        (["estonian house", "shanghai mermaid"], "Estonian House (Murray Hill)"),
        (["mona"], "Mona's (East Village)"),
        (["ripley-grier", "queer jazz"], "Ripley-Grier Studios"),
        (["prince george ballroom"], "Prince George Ballroom"),
        (["the dl"], "The DL Rooftop"),
        (["transit museum", "subway swing"], "New York Transit Museum"),
        (["sara d roosevelt", "chinatown swing"], "Sara D. Roosevelt Park"),
        (["java street"], "Java Street Community Garden"),
        (["central park swings"], "Central Park (King Jagiello Plaza)"),
    ]

    try:
        resp = _SESSION.get(
            url,
            headers={
                "User-Agent": ua,
                "Accept": "application/json, text/html, */*",
            },
            timeout=15,
        )
        resp.raise_for_status()

        posts = []
        try:
            posts = resp.json()
            if not isinstance(posts, list):
                posts = [posts]
        except Exception:
            posts = []

        date_regex = re.compile(
            r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+([A-Za-z]+)\s+(\d{1,2})(?:[a-z]{2})?(?:,?\s*(\d{4}))?(?:\s*[-–].*)?$",
            re.I,
        )

        for post in posts:
            post_url = post.get("link") or "https://thisweekinswingnyc.com/"
            content_html = post.get("content", {}).get("rendered", "")
            if not content_html:
                continue
            soup = BeautifulSoup(content_html, "html.parser")
            text = soup.get_text("\n")
            lines = [l.strip() for l in text.split("\n") if l.strip()]

            sections = []
            cur_date_info = None
            cur_lines = []

            for line in lines:
                m = date_regex.match(line)
                if m:
                    if cur_date_info and cur_lines:
                        if len(cur_lines) == 1 and len(cur_lines[0]) < 80 and not any(k in cur_lines[0].lower() for k in ["cancelled", "postponed"]):
                            saved_title = cur_lines[0]
                        else:
                            saved_title = None
                            sections.append((cur_date_info, cur_lines))
                    else:
                        saved_title = None

                    day_name, mon_name, day_num, yr = m.group(1), m.group(2).lower(), int(m.group(3)), m.group(4)
                    year = int(yr) if yr else now_eastern.year
                    if mon_name in month_map:
                        mon = month_map[mon_name]
                        if mon < 10 and year == now_eastern.year and now_eastern.month >= 10:
                            year = now_eastern.year + 1
                        cur_date_info = (year, mon, day_num, day_name)
                        cur_lines = [saved_title] if saved_title else []
                    else:
                        cur_lines.append(line)
                else:
                    if cur_date_info:
                        cur_lines.append(line)
            if cur_date_info and cur_lines:
                sections.append((cur_date_info, cur_lines))

            for (year, mon, day_num, day_name), blines in sections:
                if not blines:
                    continue
                title = blines[0]
                full_text = " ".join(blines)
                if "this event has been postponed" in full_text.lower() or "no fram" in full_text.lower():
                    continue
                if len(title) > 90 or title.lower().startswith("eileen") or title.lower().startswith("many thanks"):
                    continue
                if re.search(r"^\d+\s+[A-Za-z]|^\d+:\d+", title):
                    if len(blines) > 1 and len(blines[1]) < 80:
                        title = blines[1]

                time_m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", full_text, re.I)
                hr, mn = 19, 0
                if time_m:
                    hr = int(time_m.group(1))
                    mn = int(time_m.group(2) or 0)
                    ampm = time_m.group(3).lower()
                    if ampm == "pm" and hr < 12:
                        hr += 12
                    elif ampm == "am" and hr == 12:
                        hr = 0

                try:
                    event_date = datetime(year, mon, day_num, hr, mn, tzinfo=EASTERN)
                except ValueError:
                    continue

                if event_date.date() < min_date:
                    continue

                venue = None
                for patterns, vname in known_venues:
                    if any(p in title.lower() for p in patterns) or any(p in full_text.lower() for p in patterns):
                        venue = vname
                        break
                if not venue:
                    venue = "This Week in Swing NYC"

                price = None
                m_price = re.search(r"(\$\d+(?:\s*[-–/]\s*\$?\d+)?|\bfree\b|no cover)", full_text, re.I)
                if m_price:
                    price = m_price.group(1).title()

                desc = " ".join(blines[1:5])[:250]
                dt_utc = event_date.astimezone(timezone.utc)

                events.append({
                    "name": title,
                    "date": dt_utc.isoformat(),
                    "url": post_url,
                    "venue": venue,
                    "price": price,
                    "description": desc,
                    "category": "dance",
                    "time_unknown": not time_m,  # 7PM is a guess when the post gives no time
                })
    except Exception:
        pass
    return events


def scrape_sobs(url, ua):
    """S.O.B.'s (Sounds of Brazil) — Direct official calendar scraper from sobs.com/calendar/."""
    events = []
    seen = set()
    month_map = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12
    }
    now = datetime.now(EASTERN)
    urls = [url or "https://sobs.com/calendar/"]
    if now.day >= 15:
        next_month = now.month % 12 + 1
        next_year = now.year + (1 if now.month == 12 else 0)
        urls.append(f"https://sobs.com/calendar/?dir=next&view=grid&month={next_year}{next_month:02d}")

    for target_url in urls:
        try:
            resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select(".ecard")
            for card in cards:
                titu_el = card.select_one(".ecard_titu")
                if not titu_el:
                    continue
                title = titu_el.get_text(strip=True)
                if not title:
                    continue

                event_url = card.get("data-link") or ""
                link_el = card.select_one("a.btn-line, a[href*='/events/']")
                if not event_url and link_el:
                    event_url = link_el.get("href") or ""

                date_el = card.select_one(".ecard_date")
                time_el = card.select_one(".ecard_time")
                date_text = date_el.get_text(strip=True) if date_el else ""
                time_text = time_el.get_text(strip=True) if time_el else ""

                m_date = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2})(?:,?\s*(\d{4}))?", date_text)
                if not m_date:
                    continue
                mon_str = m_date.group(1).lower()[:3]
                if mon_str not in month_map:
                    continue
                month = month_map[mon_str]
                day = int(m_date.group(2))
                year = int(m_date.group(3)) if m_date.group(3) else now.year

                hr, mn = 20, 0
                m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_text, re.I)
                if m_time:
                    hr = int(m_time.group(1))
                    mn = int(m_time.group(2) or 0)
                    ampm = m_time.group(3).lower()
                    if ampm == "pm" and hr < 12:
                        hr += 12
                    elif ampm == "am" and hr == 12:
                        hr = 0

                try:
                    dt = datetime(year, month, day, hr, mn, tzinfo=EASTERN)
                except ValueError:
                    continue

                dt_utc = dt.astimezone(timezone.utc)
                key = (title.lower(), dt_utc.date().isoformat())
                if key in seen:
                    continue
                seen.add(key)

                img_el = card.select_one(".ecard-image")
                img_url = ""
                if img_el and "background-image" in img_el.get("style", ""):
                    m_img = re.search(r"url\(([^)]+)\)", img_el.get("style", ""))
                    if m_img:
                        img_url = m_img.group(1).strip("'\"")

                events.append({
                    "name": title,
                    "date": dt_utc.isoformat(),
                    "url": event_url or "https://sobs.com/calendar/",
                    "time_unknown": not m_time,
                    "venue": "S.O.B.'s",
                    "lat": 40.7282,
                    "lng": -74.0049,
                    "price": None,
                    "image": img_url or None,
                    "category": guess_category(title, "music", venue="S.O.B.'s"),
                })
        except Exception:
            continue
    return events


def scrape_warsaw(url, ua):
    """Warsaw Brooklyn — Live Nation venue direct JSON-LD scraper from warsawconcerts.com."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    target_url = url or "https://www.warsawconcerts.com/"
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for s in soup.find_all("script", type="application/ld+json"):
            if not s.string:
                continue
            try:
                data = json.loads(s.string)
                items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
                for it in items:
                    if it.get("@type") in ("Event", "MusicEvent"):
                        name = (it.get("name") or "").strip()
                        start = it.get("startDate")
                        event_url = it.get("url") or target_url
                        if not name or not start:
                            continue
                        dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            # "2026-12-17T19:00:00" is New York time. Left naive, astimezone() used the
                            # server's zone, so on CI (UTC) every Warsaw show was listed 5 hours early.
                            dt = dt.replace(tzinfo=EASTERN)
                        dt = dt.astimezone(timezone.utc)
                        if dt < now:
                            continue
                        key = (name.lower(), dt.date().isoformat())
                        if key in seen:
                            continue
                        seen.add(key)

                        img = it.get("image")
                        if isinstance(img, list) and img:
                            img = img[0]
                        elif isinstance(img, dict):
                            img = img.get("url")

                        events.append({
                            "name": name,
                            "date": dt.isoformat(),
                            "url": event_url,
                            "venue": "Warsaw Brooklyn",
                            "lat": 40.7224,
                            "lng": -73.9489,
                            "price": None,
                            "image": img if isinstance(img, str) else None,
                            "category": "music"
                        })
            except Exception:
                continue
    except Exception:
        pass
    return events


def scrape_diwali_times_square(url, ua):
    """Diwali at Times Square — Official flagship cultural festival scraper."""
    events = []
    target_url = url or "https://diwalitimessquare.com/"
    now = datetime.now(timezone.utc)
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        text = soup.get_text()

        m_date = re.search(r"Event Date\s*([A-Za-z]+ \d{1,2}, \d{4})", text)
        if not m_date:
            m_date = re.search(r"(?:returns|back on)\s*([A-Za-z]+ \d{1,2},? \d{4})", text, re.I)

        if m_date:
            raw_date = m_date.group(1).replace(",", "")
            dt_date = datetime.strptime(raw_date, "%B %d %Y").date()
            event_dt = datetime(dt_date.year, dt_date.month, dt_date.day, 13, 0, tzinfo=EASTERN).astimezone(timezone.utc)
            if event_dt >= now - timedelta(days=1):
                og_img = soup.find("meta", property="og:image")
                img_url = og_img.get("content") if og_img else None

                events.append({
                    "name": f"Diwali at Times Square {dt_date.year} (Free Cultural Festival)",
                    "date": event_dt.isoformat(),
                    "url": target_url,
                    "venue": "Times Square (46th-48th St)",
                    "price": "Free",
                    "category": "community",
                    "image": img_url,
                    "lat": 40.7589,
                    "lng": -73.9851,
                    "address": "Broadway between 46th & 48th St, Times Square, New York, NY",
                    "neighborhood": "Times Square",
                    "description": "The largest Diwali festival outside India featuring cultural performances, Diwali Bazaar, Kids Zone, live concerts, and the signature Diya lighting countdown on One Times Square.",
                })
    except Exception as e:
        print(f"Error scraping Diwali at Times Square: {e}")
    return events


def scrape_clearview_festivals(url, ua):
    """Clearview Festival Productions — Official NYC weekend street fairs and avenue festivals."""
    events = []
    target_url = url or "https://vendors.clearviewfestival.com"
    now = datetime.now(timezone.utc)
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        sponsors = soup.select("span.sponsor")
        for sp in sponsors:
            text = sp.get_text(strip=True)
            m = re.match(r"(\d{1,2}/\d{1,2}/\d{4})\s+(.+)", text)
            if not m:
                continue
            d_str, name = m.group(1), m.group(2).strip()
            # Skip non-NYC suburban events if any (e.g. Islip Long Island)
            if any(suburb in name.lower() for suburb in ("islip", "huntington", "smithtown", "oyster bay", "patchogue")):
                continue

            tr = sp.find_parent("tr")
            venue_parts = []
            if tr:
                cur = tr.find_next_sibling("tr")
                for _ in range(2):
                    if cur:
                        td = cur.find("td", class_="uctest")
                        if td:
                            venue_parts.append(td.get_text(" ", strip=True))
                        cur = cur.find_next_sibling("tr")
            street = venue_parts[0] if len(venue_parts) > 0 else ""
            cross = venue_parts[1] if len(venue_parts) > 1 else ""
            loc_str = f"{street} ({cross})".strip(" ()") or "NYC Street Fair"

            dt_date = datetime.strptime(d_str, "%m/%d/%Y").date()
            # NYC street fairs run ~10:00 AM - 6:00 PM Eastern
            event_dt = datetime(dt_date.year, dt_date.month, dt_date.day, 10, 0, tzinfo=EASTERN).astimezone(timezone.utc)
            if event_dt < now - timedelta(days=1):
                continue

            lat, lng, neigh, borough = None, None, "", "other"
            low_loc = f"{name} {street} {cross}".lower()
            if "broadway" in low_loc and ("96" in low_loc or "106" in low_loc):
                lat, lng, neigh, borough = 40.7975, -73.9698, "Upper West Side", "manhattan"
            elif "broadway" in low_loc and ("110" in low_loc or "116" in low_loc):
                lat, lng, neigh, borough = 40.8068, -73.9645, "Morningside Heights", "manhattan"
            elif "jerome" in low_loc or "mosholu" in low_loc:
                lat, lng, neigh, borough = 40.8795, -73.8845, "Bedford Park / Norwood", "bronx"
            elif "rego park" in low_loc or "63rd dr" in low_loc:
                lat, lng, neigh, borough = 40.7295, -73.8615, "Rego Park", "queens"
            elif "8th ave" in low_loc or "eighth ave" in low_loc:
                lat, lng, neigh, borough = 40.7455, -73.9985, "Chelsea", "manhattan"
            elif "3rd ave" in low_loc or "third ave" in low_loc:
                lat, lng, neigh, borough = 40.7685, -73.9595, "Upper East Side", "manhattan"
            elif "columbus" in low_loc:
                lat, lng, neigh, borough = 40.7815, -73.9775, "Upper West Side", "manhattan"

            events.append({
                "name": f"{name} (NYC Street Fair)",
                "date": event_dt.isoformat(),
                "url": "https://www.clearviewfestival.com",
                "venue": f"{name} ({street})",
                "price": "Free",
                "category": "community",
                "lat": lat,
                "lng": lng,
                "address": loc_str,
                "neighborhood": neigh,
                "city": borough,
                "description": f"Outdoor NYC street fair on {street} between {cross}. Free and open to the public featuring local food, merchandise, artisans, and family activities.",
            })
    except Exception as e:
        print(f"Error scraping Clearview festivals: {e}")
    return events



def scrape_miller_theatre(url, ua):
    """Miller Theatre at Columbia University — Official performing arts and concert calendar."""
    events = []
    target_url = url or "https://www.millertheatre.com/events"
    now_utc = datetime.now(timezone.utc)
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        import html as html_lib
        m = re.search(r"<events\s+:events=\"([^\"]+)\"", resp.text)
        if not m:
            return []
        raw_json = html_lib.unescape(m.group(1))
        items = json.loads(raw_json)
        for it in items:
            t = (it.get("title") or "").strip()
            sub = (it.get("subtitle") or "").strip()
            name = f"{t}: {sub}" if sub else t
            if not name:
                continue
            ev_url = it.get("url") or target_url
            price = it.get("price") or "$30"
            cat_obj = it.get("category") or {}
            cat_name = (cat_obj.get("title") or "music").lower()
            category = "music"
            if "jazz" in cat_name:
                category = "music"
            elif "opera" in cat_name or "theatre" in cat_name:
                category = "theater"
            elif "community" in cat_name:
                category = "community"

            unix_ts = it.get("date", {}).get("unix")
            if not unix_ts:
                continue
            try:
                dt = datetime.fromtimestamp(int(unix_ts), tz=timezone.utc)
            except Exception:
                continue
            if dt < now_utc - timedelta(hours=6):
                continue

            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": "Miller Theatre at Columbia University",
                "price": price,
                "category": category,
                "lat": 40.8082,
                "lng": -73.9634,
                "address": "2960 Broadway, New York, NY",
                "neighborhood": "Morningside Heights",
                "description": f"Live performance at Columbia University's Miller Theatre ({cat_obj.get('title') or 'Concert'}). {price}.",
            })
    except Exception as e:
        print(f"Error scraping Miller Theatre: {e}")
    return events


_BOLETOS_DATE_RE = re.compile(r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,\s+([A-Z][a-z]+ \d{1,2}, \d{4})")
_BOLETOS_TIME_RE = re.compile(r"Show:\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)", re.I)
_BOLETOS_CITIES = ("new york", "bronx", "queens", "brooklyn", "staten island")
_BOLETOS_NYC_RE = re.compile(r"(?i)\b(?:new york|bronx|queens|brooklyn|staten island|manhattan|flushing|jamaica|corona|astoria)\b[^,]*,?\s*(?:ny|nueva york)\b|\bny,?\s*1[01]\d{3}\b")


def scrape_boletosexpress(url, ua):
    """Boletos Express: Latin concerts, bachata/merengue/regional Mexican nights and church concerts at
    Bronx, Queens and Upper Manhattan venues, sold nowhere else we read. The city page lists cards with
    title, date, door/show times and 'Venue, City, ST'; only New York City venues are kept. Each
    borough has its own (unlinked) city page, so all of them are read."""
    now = datetime.now(EASTERN)
    events, seen = [], set()
    cards = []
    for i, city in enumerate(_BOLETOS_CITIES):
        if i:
            time.sleep(1)
        status, page = fetch_text(f"{url.split('?')[0]}?city={quote_plus(city)}", headers={"User-Agent": ua or UA_CHROME})
        if status == 200 and page:
            cards.extend(BeautifulSoup(page, "html.parser").select(".eventsCards .card"))
    for card in cards:
        a = card.select_one(".card-title a")
        text = card.select_one(".card-text")
        if not a or not text:
            continue
        paras = [p.get_text(" ", strip=True) for p in text.find_all("p")]
        when = " ".join(paras[:1])
        m = _BOLETOS_DATE_RE.search(when)
        if not m:
            continue
        try:
            day = datetime.strptime(m.group(1), "%B %d, %Y")
        except ValueError:
            continue
        hour, minute = 20, 0
        t = _BOLETOS_TIME_RE.search(when)
        if t:
            hour = int(t.group(1)) % 12 + (12 if t.group(3).lower() == "pm" else 0)
            minute = int(t.group(2) or 0)
        dt = datetime(day.year, day.month, day.day, hour, minute, tzinfo=EASTERN)
        location = next((p for p in paras[1:] if p), "")
        if dt < now or not _BOLETOS_NYC_RE.search(location):
            continue
        link = urljoin("https://www.boletosexpress.com/", a.get("href") or "")
        name = a.get_text(" ", strip=True)
        if (name, dt) in seen:
            continue
        seen.add((name, dt))
        label = (card.select_one(".musicLabel").get_text(strip=True) if card.select_one(".musicLabel") else "").lower()
        loc_parts = [p.strip() for p in location.split(",") if p.strip()]
        venue = loc_parts[0] if loc_parts else location.strip() or "New York, NY"
        entry = {"name": name, "date": dt.isoformat(), "url": link, "venue": venue, "address": location,
                 "price": None, "category": "clubbing" if "party" in label or "fiesta" in name.lower() else "music"}
        if not t:
            entry["time_unknown"] = True
        events.append(entry)
    return events


def scrape_the_stone(url, ua):
    """The Stone at The New School — Official experimental music calendar curated by John Zorn."""
    events = []
    target_url = url or "http://thestonenyc.com/calendar.php"
    now = datetime.now(EASTERN)
    current_year = now.year
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        header = soup.find("span", class_="header")
        if header:
            m_yr = re.search(r"(\d{4})", header.get_text())
            if m_yr:
                current_year = int(m_yr.group(1))

        for d_el in soup.find_all("span", class_="date"):
            txt = d_el.get_text(strip=True)
            m = re.match(r"(\d{1,2})/(\d{1,2})", txt)
            if not m:
                continue
            month, day = int(m.group(1)), int(m.group(2))
            curr = d_el.next_sibling
            title = None
            time_str = "8:30 pm"
            musicians = ""
            while curr:
                if getattr(curr, "name", None) == "span":
                    cls = curr.get("class", [])
                    if "date" in cls:
                        break
                    if "time" in cls:
                        time_str = curr.get_text(strip=True)
                    elif "calendarname" in cls:
                        title = curr.get_text(strip=True)
                    elif "text" in cls and not musicians:
                        musicians = curr.get_text(strip=True)
                curr = curr.next_sibling
            if not title:
                continue

            hour, minute = 20, 30
            tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_str, re.I)
            if tm:
                h = int(tm.group(1))
                minute = int(tm.group(2) or 0)
                ampm = tm.group(3).lower()
                if ampm == "pm" and h != 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                hour = h

            try:
                dt = datetime(current_year, month, day, hour, minute, tzinfo=EASTERN)
            except Exception:
                continue

            name = f"{title} ({musicians[:40]})" if musicians else title
            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": target_url,
                "venue": "The Stone (The New School)",
                "price": "$20",
                "category": "music",
                "lat": 40.7355,
                "lng": -73.9961,
                "address": "55 W 13th St, New York, NY",
                "neighborhood": "Greenwich Village",
            })
    except Exception as e:
        print(f"Error scraping The Stone: {e}")
    return events


def scrape_grand_bazaar_nyc(url, ua):
    """Grand Bazaar NYC — Official weekly curated artisanal and street market on Upper West Side."""
    events = []
    target_url = url or "https://grandbazaarnyc.org/events/"
    now = datetime.now(EASTERN)
    month_map = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    mon_pat = r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
    seen = set()
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=re.compile(r"/events/[^/]+")):
            href = a["href"]
            if not href.startswith("http"):
                href = f"https://grandbazaarnyc.org{href}"
            date_el = a.select_one(".date-second")
            title_el = a.find("h3")
            mon_str = day_str = title = None
            if date_el and title_el:
                # /events/ archive card: <span class="date-second">12 December</span> + <h3>Title</h3>
                dm = re.search(rf"(\d{{1,2}})\s+({mon_pat})|({mon_pat})\s+(\d{{1,2}})", date_el.get_text(" ", strip=True), re.I)
                if dm:
                    day_str = dm.group(1) or dm.group(4)
                    mon_str = dm.group(2) or dm.group(3)
                    title = title_el.get_text(" ", strip=True)
            else:
                txt = a.get_text(" ", strip=True)
                m = re.search(rf"({mon_pat})\s*(\d{{1,2}})\s*(.+)", txt, re.I)
                if m:
                    mon_str, day_str, title = m.group(1), m.group(2), m.group(3).strip()
            if not (mon_str and day_str and title):
                continue
            if is_placeholder_or_closed_event(title) or re.search(r"\bclosed\b", title, re.I):
                continue
            month = month_map.get(mon_str.lower()[:3])
            if not month:
                continue
            day = int(day_str)
            resolved = _resolve_year(month, day, now.date())
            if not resolved:
                continue
            try:
                dt = datetime(resolved.year, resolved.month, resolved.day, 10, 0, tzinfo=EASTERN)
            except Exception:
                continue
            key = (title.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": f"Grand Bazaar NYC: {title}",
                "date": dt.isoformat(),
                "url": href,
                "venue": "Grand Bazaar NYC (Upper West Side)",
                "price": "Free",
                "category": "community",
                "lat": 40.7806,
                "lng": -73.9767,
                "address": "100 W 77th St at Columbus Ave, New York, NY",
                "neighborhood": "Upper West Side",
            })
    except Exception as e:
        print(f"Error scraping Grand Bazaar NYC: {e}")
    return events


_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_BOROUGH_KEYS = {"Manhattan": "manhattan", "Brooklyn": "brooklyn", "Queens": "queens", "The Bronx": "bronx", "Staten Island": "staten_island"}


def _parse_clock(s):
    m = re.match(r"\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)", s or "", re.I)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower()
    h = h % 12 + (12 if ap == "pm" else 0)
    return h, mi


def _recurring_market_events(name, venue, address, lat, lng, url, schedules, desc, borough_key=None, weeks=None):
    """schedules: [(weekday, 'h:mm am - h:mm pm', (start_date, end_date) or None)] -> dated events."""
    today = datetime.now(EASTERN).date()
    horizon = today + timedelta(days=HORIZON_DAYS if weeks is None else weeks * 7)
    events = []
    for weekday, hours, span in schedules:
        parts = [p.strip() for p in re.split(r"\s*[-–]\s*", hours or "")]
        start_c = _parse_clock(parts[0]) if parts else None
        end_c = _parse_clock(parts[1]) if len(parts) > 1 else None
        if not start_c:
            continue
        d = today + timedelta(days=(weekday - today.weekday()) % 7)
        while d <= horizon:
            if not span or (span[0] <= d <= span[1]):
                st = datetime(d.year, d.month, d.day, start_c[0], start_c[1], tzinfo=EASTERN)
                ev = {
                    "name": name, "date": st.astimezone(timezone.utc).isoformat(), "url": url, "venue": venue,
                    "address": address, "price": "Free entry", "category": "markets", "lat": lat, "lng": lng,
                    "description": desc,
                }
                if end_c:
                    ev["end"] = datetime(d.year, d.month, d.day, end_c[0], end_c[1], tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
                if borough_key:
                    ev["city"] = borough_key
                events.append(ev)
            d += timedelta(days=7)
    return events


# Snapshot of grownyc.org/locations (checked 2026-11-11): the site refuses our scraper, so the
# directory is kept here. Format: (lat, lng, page, "Borough|Name|Active|Year Round/Seasonal|(dates)|Day|hours...")
_GROWNYC_GREENMARKETS = (
    [40.8460446, -73.9382003, "https://grownyc.org/locations/175th-street-greenmarket/", "Manhattan|175th Street Greenmarket|Active|Seasonal|(June 25 to November 19)|Thursday|8:00 am - 4:00 pm|View Location"],
    [40.6413808, -74.018832, "https://grownyc.org/locations/4th-ave-sunset-park-greenmarket/", "Brooklyn|4th Ave Sunset Park Greenmarket|Active|Seasonal|(July 11 to November 21)|Saturday|8:00 am - 3:00 pm|View Location"],
    [40.7691895, -73.988401, "https://grownyc.org/locations/57th-street-greenmarket/", "Manhattan|57th Street Greenmarket|Active|Seasonal|(June 6 to November 21)|Saturday|8:00 am - 4:00 pm|View Location"],
    [40.78073, -73.976196, "https://grownyc.org/locations/79th-street-greenmarket/", "Manhattan|79th Street Greenmarket|Active|Year Round|Sunday|9:00 am - 4:00 pm|Clothing Collection|Sunday|9:00 am - 12:00 pm|View Location"],
    [40.6460793, -74.0022318, "https://grownyc.org/locations/7th-ave-sunset-park-greenmarket/", "Brooklyn|7th Ave Sunset Park Greenmarket|Active|Year Round|Saturday|8:00 am - 3:00 pm|View Location"],
    [40.774165, -73.9505242, "https://grownyc.org/locations/82nd-street-greenmarket/", "Manhattan|82nd Street Greenmarket|Active|Year Round|Saturday|9:00 am - 2:30 pm|View Location"],
    [40.7940732, -73.9682346, "https://grownyc.org/locations/97th-street-greenmarket/", "Manhattan|97th Street Greenmarket|Active|Year Round|Friday|8:00 am - 2:00 pm|View Location"],
    [40.737174, -74.005665, "https://grownyc.org/locations/abingdon-square-greenmarket/", "Manhattan|Abingdon Square Greenmarket|Active|Year Round|Saturday|8:00 am - 2:00 pm|View Location"],
    [40.661087, -73.9794466, "https://grownyc.org/locations/bartel-pritchard-square-greenmarket/", "Brooklyn|Bartel-Pritchard Square Greenmarket|Active|Year Round|Wednesday|8:00 am - 2:00 pm|Seasonal|(May 10 to December 20)|Sunday|9:00 am - 2:00 pm|Clothing Collection|Sunday|9:00 am - 2:00 pm|View Location"],
    [40.6175637, -74.0345495, "https://grownyc.org/locations/bay-ridge-greenmarket/", "Brooklyn|Bay Ridge Greenmarket|Active|Seasonal|(May 2 to December 19)|Saturday|8:00 am - 2:00 pm|View Location"],
    [40.6096105, -73.9996635, "https://grownyc.org/locations/bensonhurst-greenmarket/", "Brooklyn|Bensonhurst Greenmarket|Active|Seasonal|(June 7 to November 29)|Sunday|9:00 am - 3:00 pm|View Location"],
    [40.6331388, -73.9926851, "https://grownyc.org/locations/boro-park-greenmarket/", "Brooklyn|Boro Park Greenmarket|Active|Seasonal|(July 9 to November 19)|Thursday|8:00 am - 2:00 pm|View Location"],
    [40.704738, -74.013422, "https://grownyc.org/locations/bowling-green-greenmarket/", "Manhattan|Bowling Green Greenmarket|Active|Seasonal|(May 5 to November 24)|Tuesday|8:00 am - 3:00 pm|View Location"],
    [40.827536, -73.922859, "https://grownyc.org/locations/bronx-borough-hall-greenmarket/", "The Bronx|Bronx Borough Hall Greenmarket|Active|Seasonal|(June 2 to November 24)|Tuesday|8:00 am - 4:00 pm|View Location"],
    [40.6936479, -73.9903083, "https://grownyc.org/locations/brooklyn-borough-hall-greenmarket-2/", "Brooklyn|Brooklyn Borough Hall Greenmarket|Active|Year Round|Tuesday|8:00 am - 3:00 pm|Saturday|8:00 am - 3:00 pm|View Location"],
    [40.680761, -73.99552, "https://grownyc.org/locations/carroll-gardens-greenmarket/", "Brooklyn|Carroll Gardens Greenmarket|Active|Year Round|Sunday|8:00 am - 2:00 pm|Clothing Collection|Sunday|8:00 am - 1:30 pm|View Location"],
    [40.71389, -74.006446, "https://grownyc.org/locations/city-hall-greenmarket/", "Manhattan|City Hall Greenmarket|Active|Seasonal|(May 5 to November 24)|Tuesday|8:00 am - 4:00 pm|View Location"],
    [40.807125, -73.9643892, "https://grownyc.org/locations/columbia-greenmarket-2/", "Manhattan|Columbia Greenmarket|Active|Year Round|Thursday|8:00 am - 4:00 pm|Sunday|8:00 am - 4:00 pm|View Location"],
    [40.7498199, -73.8622093, "https://grownyc.org/locations/corona-greenmarket/", "Queens|Corona Greenmarket|Active|Seasonal|(June 12 to November 20)|Friday|8:00 am - 3:00 pm|View Location"],
    [40.6407362, -73.9657967, "https://grownyc.org/locations/cortelyou-greenmarket/", "Brooklyn|Cortelyou Greenmarket|Active|Year Round|Sunday|8:00 am - 2:00 pm|Clothing Collection|Sunday|8:00 am - 2:00 pm|View Location"],
    [40.752817, -73.969781, "https://grownyc.org/locations/dag-hammarskjold-plaza-greenmarket/", "Manhattan|Dag Hammarskjold Plaza Greenmarket|Active|Year Round|Wednesday|8:00 am - 3:00 pm|View Location"],
    [40.7145, -73.9677778, "https://grownyc.org/locations/domino-park-greenmarket/", "Brooklyn|Domino Park Greenmarket|Active|Seasonal|(June 14 to November 22)|Sunday|8:00 am - 3:00 pm|View Location"],
    [40.745817, -73.8856207, "https://grownyc.org/locations/elmhurst-hospital-greenmarket/", "Queens|Elmhurst Greenmarket|Active|Seasonal|(June 9 to November 24)|Tuesday|8:00 am - 3:00 pm|View Location"],
    [40.7580094, -73.825188, "https://grownyc.org/locations/flushing-greenmarket/", "Queens|Flushing Greenmarket|Active|Seasonal|(July 8 to November 25)|Wednesday|8:00 am - 3:00 pm|View Location"],
    [40.72192, -73.84678, "https://grownyc.org/locations/forest-hills-greenmarket/", "Queens|Forest Hills Greenmarket|Active|Year Round|Sunday|8:00 am - 2:00 pm|Compost|Sunday|8:00 am - 2:00 pm|View Location"],
    [40.6898023, -73.9734314, "https://grownyc.org/locations/fort-greene-greenmarket/", "Brooklyn|Fort Greene Greenmarket|Active|Year Round|Saturday|8:00 am - 3:00 pm|Compost|Saturday|8:00 am - 1:30 pm|Clothing Collection|Saturday|8:00 am - 1:30 pm|View Location"],
    [40.842314, -73.942341, "https://grownyc.org/locations/fort-washington-greenmarket/", "Manhattan|Fort Washington Greenmarket|Active|Seasonal|(June 2 to December 15)|Tuesday|8:00 am - 4:00 pm|View Location"],
    [40.6726, -73.9699, "https://grownyc.org/locations/grand-army-plaza-greenmarket/", "Brooklyn|Grand Army Plaza Greenmarket|Active|Year Round|Saturday|8:00 am - 4:00 pm|Clothing Collection|Saturday|8:00 am - 2:00 pm|View Location"],
    [40.7456014, -73.947097, "https://grownyc.org/locations/greenmarket-at-moma-ps1/", "Queens|Greenmarket at MoMA PS1|Active|Seasonal|(September 12 to November 21)|Saturday|8:00 am - 3:00 pm|View Location"],
    [40.8692114, -73.9204072, "https://grownyc.org/locations/inwood-greenmarket/", "Manhattan|Inwood Greenmarket|Active|Year Round|Saturday|8:00 am - 3:00 pm|View Location"],
    [40.753607, -73.887668, "https://grownyc.org/locations/jackson-heights-greenmarket/", "Queens|Jackson Heights Greenmarket|Active|Year Round|Sunday|8:00 am - 3:00 pm|View Location"],
    [40.8178607, -73.9247682, "https://grownyc.org/locations/lincoln-hospital-greenmarket/", "The Bronx|Lincoln Hospital Greenmarket|Active|Seasonal|(June 23 to November 24)|Tuesday|8:00 am - 3:00 pm|Friday|8:00 am - 3:00 pm|View Location"],
    [40.7198753, -73.9525719, "https://grownyc.org/locations/mccarren-park-greenmarket/", "Brooklyn|McCarren Park Greenmarket|Active|Year Round|Saturday|8:00 am - 3:00 pm|Compost|Saturday|8:00 am - 1:30 pm|Clothing Collection|Saturday|8:30 am - 1:00 pm|View Location"],
    [40.789044, -73.952689, "https://grownyc.org/locations/mount-sinai-greenmarket/", "Manhattan|Mount Sinai Greenmarket|Active|Seasonal|(June 17 to November 25)|Wednesday|8:00 am - 3:00 pm|View Location"],
    [40.8327609, -73.8644037, "https://grownyc.org/locations/parkchester-greenmarket/", "The Bronx|Parkchester Greenmarket|Active|Seasonal|(June 12 to November 20)|Friday|8:00 am - 3:00 pm|View Location"],
    [40.864376, -73.8954979, "https://grownyc.org/locations/poe-park-greenmarket/", "The Bronx|Poe Park Greenmarket|Active|Seasonal|(June 23 to November 24)|Tuesday|8:00 am - 3:00 pm|View Location"],
    [40.7806111, -73.9512042, "https://grownyc.org/locations/ruppert-park-greenmarket/", "Manhattan|Ruppert Park Greenmarket|Active|Seasonal|(June 7 to December 13)|Sunday|9:00 am - 3:00 pm|View Location"],
    [40.6417524, -74.0778464, "https://grownyc.org/locations/st-george-greenmarket/", "Staten Island|St. George Greenmarket|Active|Year Round|Saturday|8:00 am - 1:00 pm|View Location"],
    [40.5837228, -74.1619524, "https://grownyc.org/locations/staten-island-mall-greenmarket/", "Staten Island|Staten Island Mall Greenmarket|Active|Seasonal|(June 6 to November 21)|Saturday|8:00 am - 2:00 pm|View Location"],
    [40.7315, -73.9808749, "https://grownyc.org/locations/stuyvesant-town-greenmarket/", "Manhattan|Stuyvesant Town Greenmarket|Active|Seasonal|(May 10 to December 13)|Sunday|9:30 am - 4:00 pm|View Location"],
    [40.747069, -73.921303, "https://grownyc.org/locations/sunnyside-greenmarket/", "Queens|Sunnyside Greenmarket|Active|Year Round|Saturday|8:00 am - 3:00 pm|Clothing Collection|Saturday|9:30 am - 12:30 pm|View Location"],
    [40.7260529, -73.9833121, "https://grownyc.org/locations/tompkins-square-greenmarket/", "Manhattan|Tompkins Square Greenmarket|Active|Year Round|Sunday|9:00 am - 4:00 pm|Compost|Sunday|9:00 am - 5:00 pm|Clothing Collection|Sunday|9:00 am - 1:00 pm|View Location"],
    [40.716953, -74.010875, "https://grownyc.org/locations/tribeca-greenmarket/", "Manhattan|Tribeca Greenmarket|Active|Year Round|Saturday|8:00 am - 2:00 pm|Clothing Collection|Saturday|8:30 am - 1:30 pm|View Location"],
    [40.773667, -73.982056, "https://grownyc.org/locations/tucker-square-greenmarket/", "Manhattan|Tucker Square Greenmarket|Active|Year Round|Thursday|8:00 am - 4:00 pm|Saturday|8:00 am - 4:00 pm|View Location"],
    [40.736855, -73.990343, "https://grownyc.org/locations/union-square-greenmarket/", "Manhattan|Union Square Greenmarket|Active|Year Round|Monday|8:00 am - 6:00 pm|Wednesday|8:00 am - 6:00 pm|Friday|8:00 am - 6:00 pm|Saturday|8:00 am - 6:00 pm|Compost|Monday|8:00 am - 5:00 pm|Wednesday|8:00 am - 5:00 pm|Friday|8:00 am - 5:00 pm|Saturday|8:00 am - 5:00 pm|View Location"],
)


def scrape_grownyc_greenmarkets(url, ua):
    """Every active GrowNYC Greenmarket in the five boroughs with its weekdays, hours and season
    (from the snapshot above; grownyc.org blocks automated requests)."""
    today = datetime.now(EASTERN).date()
    months = {m: i + 1 for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july",
                                              "august", "september", "october", "november", "december"))}

    def span_of(text):
        m = re.match(r"\(\s*([A-Za-z]+)\s+(\d{1,2})\s+to\s+([A-Za-z]+)\s+(\d{1,2})\s*\)", text)
        if not m or m.group(1).lower() not in months or m.group(3).lower() not in months:
            return None
        return (date(today.year, months[m.group(1).lower()], int(m.group(2))),
                date(today.year, months[m.group(3).lower()], int(m.group(4))))

    events = []
    for lat, lng, page, row in _GROWNYC_GREENMARKETS:
        toks = row.split("|")
        link = {"href": page}
        name = toks[1]
        span, schedules, i = None, [], 2
        while i < len(toks):
            t = toks[i]
            if t in ("Compost", "Clothing Collection", "View Location"):
                break
            if t == "Year Round":
                span = None
            elif t == "Seasonal" and i + 1 < len(toks):
                span = span_of(toks[i + 1])
                i += 1
            elif t.lower() in _WEEKDAYS and i + 1 < len(toks) and _parse_clock(toks[i + 1]):
                schedules.append((_WEEKDAYS[t.lower()], toks[i + 1], span))
                i += 1
            i += 1
        events += _recurring_market_events(
            name, name, f"{name}, {toks[0]}, NY", lat, lng, link["href"] if link else "https://www.grownyc.org/greenmarket",
            schedules, f"GrowNYC farmers market in {toks[0]}: fresh produce, baked goods, dairy and more from regional farms.",
            borough_key=_BOROUGH_KEYS[toks[0]])
    return events


# Down to Earth Markets' New York City farmers markets (downtoearthmarkets.com/farmers-markets)
_DOWN_TO_EARTH_MARKETS = (
    ("McGolrick Park Farmers Market", "Greenpoint", "brooklyn", "McGolrick Park, Driggs Ave & Nassau Ave, Brooklyn, NY 11222", 40.7354, -73.9515, 6, "9:00 am - 2:00 pm"),
    ("Park Slope Farmers Market", "Park Slope", "brooklyn", "4th St off 5th Ave (Washington Park), Brooklyn, NY 11215", 40.6727, -73.9855, 6, "9:00 am - 2:00 pm"),
    ("Battery Park City Farmers Market", "Battery Park City", "manhattan", "River Terrace between Murray St & North End Ave, New York, NY 10282", 40.7149, -74.0165, 6, "9:00 am - 2:00 pm"),
    ("Chelsea Farmers Market", "Chelsea", "manhattan", "W 23rd St off 9th Ave, New York, NY 10011", 40.7466, -73.9988, 5, "9:00 am - 2:00 pm"),
    ("Morningside Park Farmers Market", "Morningside Heights", "manhattan", "W 110th St & Manhattan Ave, New York, NY 10025", 40.8008, -73.9598, 5, "9:00 am - 2:00 pm"),
    ("Cunningham Park Farmers Market", "Fresh Meadows", "queens", "Union Turnpike near the tennis courts, Fresh Meadows, NY 11366", 40.7260, -73.7704, 6, "9:00 am - 2:00 pm"),
)


def scrape_down_to_earth_markets(url, ua):
    """Down to Earth Markets' weekly NYC farmers markets (hours as published on their site)."""
    events = []
    for name, hood, city, addr, lat, lng, weekday, hours in _DOWN_TO_EARTH_MARKETS:
        events += _recurring_market_events(
            name, name, addr, lat, lng, "https://downtoearthmarkets.com/farmers-markets/", [(weekday, hours, None)],
            f"Down to Earth Markets weekly farmers market in {hood}: local farmers, bakers and food vendors.", borough_key=city)
    return events


def scrape_queens_night_market(url, ua):
    """Queens Night Market — Official open-air Saturday food and cultural market at Flushing Meadows Corona Park."""
    events = []
    target_url = url or "https://queensnightmarket.com/"
    now = datetime.now(EASTERN)
    month_map = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        txt = soup.get_text(" ", strip=True)
        m = re.search(r"NEXT NIGHT MARKET:\s*(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s*(\d{1,2})", txt, re.I)
        if m:
            mon = month_map.get(m.group(1).lower()[:3])
            day = int(m.group(2))
            yr = now.year
            try:
                dt = datetime(yr, mon, day, 16, 0, tzinfo=EASTERN)
                if dt >= now - timedelta(hours=12):
                    events.append({
                        "name": "Queens Night Market (Flushing Meadows Corona Park)",
                        "date": dt.isoformat(),
                        "url": target_url,
                        "venue": "New York Hall of Science (Flushing Meadows)",
                        "price": "Free",
                        "category": "food",
                        "lat": 40.7476,
                        "lng": -73.8519,
                        "address": "47-01 111th St, Queens, NY",
                        "neighborhood": "Flushing Meadows",
                        "description": "NYC's flagship family-friendly outdoor night market featuring 100+ independent food vendors, cultural performances, and games.",
                    })
            except Exception:
                pass
    except Exception as e:
        print(f"Error scraping Queens Night Market: {e}")
    return events


def scrape_bryant_park(url, ua):
    """Bryant Park Events — Official calendar of activities, concerts, classes, and celebrations."""
    events = []
    target_url = url or "https://bryantpark.org/calendar/month"
    now = datetime.now(EASTERN)
    seen = set()
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=re.compile(r"/calendar/event/[^/]+/\d{4}-\d{2}-\d{2}")):
            href = a["href"]
            # Month/week links nest a <span>8:00am-11:59pm</span> inside the <a>; separate title & time.
            time_span = a.find("span")
            time_text = time_span.get_text(" ", strip=True) if time_span else ""
            if time_span:
                name = " ".join(s.strip() for s in a.find_all(string=True, recursive=False) if s.strip())
                if not name:
                    name = a.get_text(" ", strip=True).replace(time_text, "").strip()
            else:
                name = a.get_text(strip=True)
            if not name or len(name) < 3 or name in ("Learn More", "Details", "View"):
                continue
            m = re.search(r"(\d{4}-\d{2}-\d{2})", href)
            if not m:
                continue
            date_str = m.group(1)
            full_url = f"https://bryantpark.org{href}" if href.startswith("/") else href
            start_c = _parse_clock(re.split(r"\s*[-–]\s*", time_text)[0]) if time_text else None
            hour, minute = start_c if start_c else (12, 0)
            key = (name.lower(), date_str, hour, minute)
            if key in seen:
                continue
            seen.add(key)
            try:
                y, mo, da = (int(p) for p in date_str.split("-"))
                dt = datetime(y, mo, da, hour, minute, tzinfo=EASTERN)
                if dt.date() >= now.date():
                    events.append({
                        "name": f"Bryant Park: {name}",
                        "date": dt.isoformat(),
                        "url": full_url,
                        "venue": "Bryant Park (Midtown Manhattan)",
                        "price": "Free",
                        "category": "outdoors",
                        "lat": 40.7536,
                        "lng": -73.9832,
                        "address": "Bryant Park, New York, NY",
                        "neighborhood": "Midtown",
                        "time_unknown": not bool(start_c),
                    })
            except Exception:
                continue
    except Exception as e:
        print(f"Error scraping Bryant Park: {e}")
    return events


def scrape_symphony_space(url, ua):
    """Symphony Space — Official Upper West Side theater, literature, and concert calendar."""
    events = []
    target_url = url or "https://www.symphonyspace.org/events"
    month_map = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    seen = set()
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.select("a[href*='/events/']"):
            href = a.get("href", "")
            txt = a.get_text(" ", strip=True)
            if not href or href.endswith("/events") or "/calendar" in href:
                continue
            m = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2}),?\s+(\d{4})(?:\s*\|\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm))?", txt, re.I)
            if not m:
                continue
            mon = month_map.get(m.group(1).lower()[:3])
            if not mon:
                continue
            day = int(m.group(2))
            yr = int(m.group(3))
            hour = 19
            minute = 30
            if m.group(4):
                h = int(m.group(4))
                minute = int(m.group(5) or 0)
                ampm = (m.group(6) or "pm").lower()
                if ampm == "pm" and h != 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                hour = h

            title = txt[:m.start()].strip()
            title = re.sub(r"^Symphony Space\s*", "", title)
            title = re.sub(r"^(Revelry|Broadway on Screen|Theater on Screen|Artists in Exile|Silent Clowns Film Series|Selected Shorts Pop-Up):\s*", "", title)
            if not title:
                continue

            try:
                dt = datetime(yr, mon, day, hour, minute, tzinfo=EASTERN)
            except Exception:
                continue

            full_url = href if href.startswith("http") else f"https://www.symphonyspace.org{href}"
            key = (title.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title,
                "date": dt.isoformat(),
                "url": full_url,
                "venue": "Symphony Space (Upper West Side)",
                "price": None,
                "category": "theater",
                "lat": 40.7946,
                "lng": -73.9723,
                "address": "2537 Broadway, New York, NY",
                "neighborhood": "Upper West Side",
            })
    except Exception as e:
        print(f"Error scraping Symphony Space: {e}")
    return events


# SmallsLIVE runs one calendar for three rooms; each card says which ("Live at Mezzrow").
_SMALLSLIVE_ROOMS = {
    "smalls": {"venue": "Smalls Jazz Club (West Village)", "lat": 40.7344, "lng": -74.0033,
               "address": "183 W 10th St, New York, NY", "neighborhood": "Greenwich Village"},
    "mezzrow": {"venue": "Mezzrow", "address": "163 W 10th St, New York, NY 10014", "neighborhood": "Greenwich Village",
                "lat": 40.7346, "lng": -74.0019},
    # Hell's Kitchen (TicketWeb's pin). Without its own pin the listing took Smalls' from the source
    # name, landed "far" from the guide's copy of the same show and never merged with it.
    "jazzcultural": {"venue": "Jazzcultural", "lat": 40.7608, "lng": -73.9897, "neighborhood": "Hell's Kitchen"},
}


def _smalls_card(a):
    """The card around one show link: the nearest ancestor holding exactly one room label (a
    carousel row holds several shows, and reading its text mixes up their dates and rooms)."""
    p = a
    for _ in range(10):
        p = p.parent
        if p is None:
            return None, None
        labels = p.select(".venue")
        if len(labels) == 1:
            room = next((k for k in _SMALLSLIVE_ROOMS if k in labels[0].get_text(" ", strip=True).lower()), None)
            return p, room
        if len(labels) > 1:
            return None, None
    return None, None


_SMALLSLIVE_UPCOMING = "https://www.smallslive.com/search/upcoming-ajax/?"
_CLOCK_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*([AP])\.?M\b", re.I)
_MONTHS3 = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _set_clock(text):
    """(hour, minute) of the first "7:30 PM" / "9PM" in text, or None."""
    m = _CLOCK_RE.search(text or "")
    if not m or not 1 <= int(m.group(1)) <= 12:
        return None
    return int(m.group(1)) % 12 + (12 if m.group(3).upper() == "P" else 0), int(m.group(2) or 0)


def _parse_smalls_upcoming(template_html):
    """Shows from SmallsLIVE's schedule (the HTML its upcoming-ajax call returns): one block per
    day ("Nov. 23, 2026"), one group per room, each show "7:30 PM & 9:00 PM" + title."""
    soup = BeautifulSoup(template_html or "", "html.parser")
    events, seen = [], set()
    for day_el in soup.select(".day-list"):
        head = day_el.select_one(".title1[data-date]")
        parts = re.findall(r"[A-Za-z]+|\d+", head.get("data-date") if head else "")
        if len(parts) != 3 or parts[0][:3].lower() not in _MONTHS3:
            continue
        try:
            day = date(int(parts[2]), _MONTHS3[parts[0][:3].lower()], int(parts[1]))
        except ValueError:
            continue
        for group in day_el.select(".venue-group"):
            label = group.find("div").get_text(" ", strip=True).lower() if group.find("div") else ""
            room = next((k for k in _SMALLSLIVE_ROOMS if k in label.replace(" ", "")), None)
            if not room:
                continue
            for a in group.select(".day-event a[href]"):
                title_el = a.select_one(".day_event_title")
                title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
                when = _set_clock(a.get_text(" ", strip=True))
                if not title or not when:
                    continue
                show_day = day + timedelta(days=1) if when[0] < 5 else day  # a 12:30 AM set is the next morning
                dt = datetime(show_day.year, show_day.month, show_day.day, when[0], when[1], tzinfo=EASTERN)
                key = (a["href"], dt)
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": f"Smalls Jazz: {title}" if room == "smalls" else title,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": urljoin("https://www.smallslive.com/", a["href"]),
                    "price": None,
                    "category": "music",
                    **_SMALLSLIVE_ROOMS[room],
                })
    return events


def scrape_smalls_live(url, ua):
    """Smalls Jazz Club, Mezzrow & Jazzcultural — the SmallsLIVE schedule, each show at its own room.
    The schedule call the site's own calendar makes covers the next ~15 days; the home page (a
    few days) is the fallback."""
    try:
        resp = _SESSION.get(_SMALLSLIVE_UPCOMING, headers={"User-Agent": ua or UA_CHROME, "X-Requested-With": "XMLHttpRequest"},
                            timeout=15)
        if resp.status_code == 200:
            now = datetime.now(timezone.utc)
            upcoming = [e for e in _parse_smalls_upcoming((resp.json() or {}).get("template"))
                        if datetime.fromisoformat(e["date"]) > now - timedelta(hours=3)]
            if upcoming:
                return upcoming
    except SiteRefused:
        raise
    except Exception as e:
        print(f"SmallsLIVE schedule call failed, reading the home page: {e}")
    events = []
    target_url = url or "https://www.smallslive.com/"
    now = datetime.now(EASTERN)
    month_map = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    seen = set()
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=re.compile(r"/events/\d+-")):
            href = a["href"]
            parent, room = _smalls_card(a)
            if parent is None:
                continue  # no single room label around it: can't tell where (or when) it is
            txt = parent.get_text(" | ", strip=True)
            slug = re.sub(r"^/events/\d+-", "", href).rstrip("/").replace("-", " ").title()

            m_date = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})", txt, re.I)
            m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)", txt, re.I)

            if m_date:
                mon = month_map.get(m_date.group(1).lower()[:3], now.month)
                day = int(m_date.group(2))
                yr = now.year
            else:
                mon = now.month
                day = now.day
                yr = now.year

            hour, minute = 19, 30
            if m_time:
                h = int(m_time.group(1))
                minute = int(m_time.group(2) or 0)
                ampm = m_time.group(3).lower()
                if ampm == "pm" and h != 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                hour = h

            try:
                dt = datetime(yr, mon, day, hour, minute, tzinfo=EASTERN)
            except Exception:
                continue

            full_url = f"https://www.smallslive.com{href}" if href.startswith("/") else href
            key = (slug.lower(), dt.date().isoformat())
            if key in seen:
                continue
            seen.add(key)
            place = _SMALLSLIVE_ROOMS.get(room or "smalls")
            events.append({
                "name": f"Smalls Jazz: {slug}" if (room or "smalls") == "smalls" else slug,
                "date": dt.isoformat(),
                "url": full_url,
                "price": "$25",
                "category": "music",
                **place,
            })
    except Exception as e:
        print(f"Error scraping Smalls Live: {e}")
    return events


# --- Jazz rooms that only reached the site through the Hot House guide ------------------------
# Each reads the club's own calendar so the card links the club (or its ticket page), not the guide.

def _venue_entry(name, dt, url, venue, address=None, price=None, **extra):
    entry = {"name": name, "date": dt.astimezone(timezone.utc).isoformat(), "url": url, "venue": venue,
             "price": price, "category": "music"}
    if address:
        entry["address"] = address
    entry.update({k: v for k, v in extra.items() if v is not None})
    return entry


_ROXY_TITLE_TRIM_RE = re.compile(r"^\s*Roxy Bar Presents:\s*|\s+LIVE\s+at\s+(?:the\s+)?Roxy Bar\s*$", re.I)


def scrape_roxy_bar(url, ua, venue="Roxy Bar", address=None):
    """Roxy Bar (Roxy Hotel, Tribeca): server-rendered schedule cards. The card's data-datetime is an
    hour off in winter, so the printed date and first set time are read instead."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select("article.event_card"):
        title_el, date_el = card.select_one(".event__title"), card.select_one(".event__date")
        times = card.select(".event__times span")
        link = card.select_one("a.event__cta[href*='/events/']")
        if not title_el or not date_el:
            continue
        try:
            day = datetime.strptime(" ".join(date_el.get_text(" ", strip=True).split()), "%A, %B %d, %Y")
        except ValueError:
            continue
        when = _set_clock(times[0].get_text(" ", strip=True) if times else "")
        if not when:
            continue
        dt = day.replace(hour=when[0], minute=when[1], tzinfo=EASTERN)
        name = _ROXY_TITLE_TRIM_RE.sub("", " ".join(title_el.get_text(" ", strip=True).split())).strip()
        if not name or dt < now or (name.lower(), dt) in seen:
            continue
        seen.add((name.lower(), dt))
        events.append(_venue_entry(name, dt, link["href"] if link else url, venue, address))
    return events


def scrape_arthurs_tavern(url, ua, venue="Arthur's Tavern", address=None, price=None):
    """Arthur's Tavern (West Village): the /events/ page lists every set for the next few weeks, each
    with a link carrying its date (…/?id=9458&date=2026-11-19&begin=17:00:00) and a printed
    "November 19, 05:00 pm". The printed time is the one the club shows; the link's begin= is
    sometimes a copy of another set's."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for a in soup.find_all("a", href=re.compile(r"/events/[^/?]+/?\?.*\bdate=\d{4}-\d{2}-\d{2}")):
        card = a
        for _ in range(6):
            card = card.parent
            if card is None or card.find("h3"):
                break
        if card is None or not card.find("h3"):
            continue
        name = " ".join(card.find("h3").get_text(" ", strip=True).split())
        q = parse_qs(urlparse(a["href"]).query)
        try:
            day = datetime.strptime(q["date"][0], "%Y-%m-%d")
        except (KeyError, ValueError):
            continue
        label = next((el.get_text(" ", strip=True) for el in card.select(".elementor-heading-title")
                      if re.search(r"\b\d{1,2}:\d{2}\s*[ap]m\b", el.get_text(" ", strip=True), re.I)), "")
        when = _set_clock(label) or (lambda b: (int(b[:2]), int(b[3:5])) if re.match(r"\d{2}:\d{2}", b) else None)(q.get("begin", [""])[0])
        if not name or not when:
            continue
        dt = day.replace(hour=when[0], minute=when[1], tzinfo=EASTERN)
        if dt < now or (name.lower(), dt) in seen:
            continue
        seen.add((name.lower(), dt))
        events.append(_venue_entry(name, dt, a["href"], venue, address, price))
    return events


# --- Venues found through their booking feeds (Ornithology's SpotHopper, The Carlyle's events JSON) ---

def scrape_spothopper_events(url, ua, spot_id=None, venue=None, address=None, events_url=None):
    """Venues whose site runs on SpotHopper (Ornithology Jazz Club, Cafe Ornithology): the events page
    loads /api/spots/<id>/events, one entry per set with a local date + "HH:MM" start_time."""
    resp = _SESSION.get(f"https://www.spothopperapp.com/api/spots/{spot_id}/events",
                        headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    return _parse_spothopper_events(resp.json(), venue, address, events_url or url)


def _parse_spothopper_events(data, venue, address, link):
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for ev in (data or {}).get("events") or []:
        if ev.get("show_on_website") is False or ev.get("is_template") or ev.get("all_day"):
            continue
        name = " ".join(html.unescape(ev.get("name") or "").split())
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", ev.get("event_date") or "")
        t = re.match(r"(\d{1,2}):(\d{2})$", ev.get("start_time") or "")
        if not name or not m or not t:
            continue
        dt = datetime(int(m[1]), int(m[2]), int(m[3]), int(t[1]), int(t[2]), tzinfo=EASTERN)
        if dt < now or (name.lower(), dt) in seen:
            continue
        seen.add((name.lower(), dt))
        lineup = " ".join((ev.get("text") or "").split())
        events.append(_venue_entry(name, dt, link, venue, address, description=lineup or None))
    return events


_CARLYLE_EVENTS_JSON = ("https://www.rosewoodhotels.com/content/dam/rosewoodhotels/json/the-carlyle-new-york/"
                        "experiences/en/rosewood-event-experiences.json")
# "November 23 - 25, 2026", "December 18 - December 31, 2026", "Sunday, November 22"
_CARLYLE_RANGE_RE = re.compile(r"(?:[A-Z][a-z]+day,\s+)?([A-Z][a-z]+)\s+(\d{1,2})(?:\s*[-–]\s*(?:([A-Z][a-z]+)\s+)?(\d{1,2}))?(?:,\s*(\d{4}))?")


def _carlyle_nights(entry):
    """Every show date of a Café Carlyle run. The display text names the real nights ("November
    23 - 25, 2026 and November 27 - 28, 2026", skipping Thanksgiving); fall back to start-end dates."""
    try:
        first = datetime.strptime(entry.get("startDate") or "", "%Y-%m-%d").date()
        last = datetime.strptime(entry.get("endDate") or "", "%Y-%m-%d").date()
    except ValueError:
        return []
    if (last - first).days > 60:
        return []  # "until 9999": a standing offer, not a run of shows
    nights = []
    for m in _CARLYLE_RANGE_RE.finditer(entry.get("occurrenceDisplayText") or ""):
        year = int(m[5]) if m[5] else first.year
        try:
            a = datetime.strptime(f"{m[1]} {m[2]} {year}", "%B %d %Y").date()
            b = datetime.strptime(f"{m[3] or m[1]} {m[4] or m[2]} {year}", "%B %d %Y").date()
        except ValueError:
            continue
        nights += [a + timedelta(days=i) for i in range((b - a).days + 1)]
    nights = sorted({d for d in nights if first <= d <= last})
    return nights or [first + timedelta(days=i) for i in range((last - first).days + 1)]


def scrape_cafe_carlyle(url, ua, venue="Café Carlyle", address=None):
    """Café Carlyle (The Carlyle hotel): the hotel's events calendar reads one JSON file. Each Café
    Carlyle run is one entry (artist, dates, "Performances begin at 8:45 pm"); one card per night."""
    resp = _SESSION.get(_CARLYLE_EVENTS_JSON, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    return _parse_cafe_carlyle(resp.json(), venue, address)


def _parse_cafe_carlyle(data, venue, address):
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    events, seen = [], set()
    for entry in (data or {}).get("eventExperiences") or []:
        if str(entry.get("hidden")).lower() == "true" or not (entry.get("location") or "").strip().lower().startswith(("café carlyle", "cafe carlyle")):
            continue
        name = re.sub(r"\s+at\s+Caf[ée] Carlyle\s*$", "", " ".join((entry.get("name") or "").split()), flags=re.I)
        show = re.search(r"perform\w*\s+(?:begins?\s+)?(?:at\s+)?(\d{1,2}(?::\d{2})?\s*[ap]\.?m)", entry.get("time") or "", re.I)
        when = _clock(show[1] if show else (entry.get("time") or ""))
        if not name or not when:
            continue
        link = urljoin("https://www.rosewoodhotels.com/en/", (entry.get("detailsCta") or "").lstrip("/")) if entry.get("detailsCta") else _CARLYLE_EVENTS_JSON
        for night in _carlyle_nights(entry):
            dt = datetime(night.year, night.month, night.day, when[0], when[1], tzinfo=EASTERN)
            if dt < now or dt > horizon or (name.lower(), dt) in seen:
                continue
            seen.add((name.lower(), dt))
            events.append(_venue_entry(name, dt, link, venue, address))
    return events


# --- Venues whose sites read their own event APIs (found by scripts/discover_venues.py's render step) ---

# Red Eye sells its own nights through redeyetickets.com, which also lists other cities' and Fire
# Island parties. Nude/fetish nights are left out, as with adults-only revues elsewhere.
_REDEYE_ADULT_RE = re.compile(r"(?i)\bnaked\b|\bnude\b|underwear|jockstrap|\bfist|\bslut|\bxxx|\bxxtra\b|fetish")
_REDEYE_CATEGORIES = (("comedy", "comedy"), ("film", "film"), ("drag", "theater"), ("theater", "theater"),
                      ("musical", "theater"), ("salsa", "dance"), ("dance-class", "dance"))
_NYC_ZIP_RE = re.compile(r"^(?:10[0-4]\d\d|11[1-46]\d\d|1100[45])$")


def scrape_redeye_tickets(url, ua):
    """Red Eye NY (355 W 41st St) and the rooms it runs: redeyetickets.com's public events API,
    soonest first. Only New York City addresses are kept."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=15)
    resp.raise_for_status()
    return _parse_redeye_events(resp.json())


def _parse_redeye_events(data, now=None):
    now = now or datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    events, seen = [], set()
    for ev in (data or {}).get("data") or []:
        name = " ".join((ev.get("name") or "").split())
        if (not name or ev.get("private_event") or ev.get("status") not in (None, "approved")
                or not _NYC_ZIP_RE.match(str(ev.get("venue_postal_code") or ev.get("venue_zip") or ""))
                or _REDEYE_ADULT_RE.search(name)):
            continue
        try:
            dt = datetime.fromisoformat((ev.get("first_performance_start_at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt < now or dt > horizon or (name.lower(), dt) in seen:
            continue
        seen.add((name.lower(), dt))
        tags = {str(t).lower() for t in ev.get("tags") or []}
        category = next((c for tag, c in _REDEYE_CATEGORIES if tag in tags), "clubbing")
        desc = BeautifulSoup(ev.get("description") or "", "html.parser").get_text(" ", strip=True)[:400] or None
        address = ", ".join(x for x in (ev.get("venue_address_line_1"), ev.get("venue_city") or ev.get("venue_locality"),
                                        f"{ev.get('venue_state') or 'NY'} {ev.get('venue_postal_code') or ''}".strip()) if x)
        entry = _venue_entry(name, dt, f"https://redeyetickets.com/events/{ev.get('slug')}", ev.get("venue") or "Red Eye NY",
                             address, description=desc)
        entry["category"] = category
        events.append(entry)
    return events


def scrape_honeys(url, ua, venue="Honey's", address="93 Scott Ave, Brooklyn, NY 11237"):
    """Honey's (Bushwick mead bar and club): its site reads backend.honeys.nyc/api/events/, past and
    upcoming together; each event links to wherever it sells (RA, Posh, Partiful)."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=15)
    resp.raise_for_status()
    return _parse_honeys_events(resp.json(), venue, address)


def _parse_honeys_events(data, venue, address, now=None):
    now = now or datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    events, seen = [], set()
    for ev in data if isinstance(data, list) else []:
        name = " ".join((ev.get("name") or "").split())
        if not name or ev.get("hasEventPassed") or ev.get("visible") is False or (ev.get("visibility") or "public") != "public":
            continue
        try:
            dt = datetime.fromisoformat((ev.get("dateTime") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt < now or dt > horizon or (name.lower(), dt) in seen:
            continue
        seen.add((name.lower(), dt))
        desc = " ".join((ev.get("description") or "").split())[:400] or None
        link = ev.get("ticketUrl") or f"https://honeys.nyc/events/{ev.get('slug') or ''}".rstrip("/")
        entry = _venue_entry(name, dt, link, venue, address, description=desc)
        entry["category"] = "clubbing"
        events.append(entry)
    return events


# "WED 8 & 9:30 - ", "TUES 8-11pm ", "Sat 6-7:30 - ", "Fri " before a band name (Bar Bayeux)
_DAY_AND_SET_TIMES_PREFIX = (r"^\s*(?:mon|tues?|wed|thurs?|fri|sat|sun)[a-z]*\.?\s+"
                             r"(?:\d[\d:]*\s*(?:[ap]m)?\s*(?:[&\-–]\s*\d[\d:]*\s*(?:[ap]m)?\s*)?)?(?:[-–]\s*)?")
_ELFSIGHT_DAYS = {"mo": 0, "tu": 1, "we": 2, "th": 3, "fr": 4, "sa": 5, "su": 6}


def _elfsight_dates(ev, first, last):
    """Dates in [first, last] on which an Elfsight Event Calendar entry happens. Handles single
    dates and the repeat rules the widget offers: daily / weekly (on given weekdays) / monthly (same
    date or same nth weekday) / yearly, every N, ending never, on a date or after N times."""
    try:
        start = date.fromisoformat(ev["start"]["date"])
    except (KeyError, TypeError, ValueError):
        return []
    period = ev.get("repeatPeriod") or "noRepeat"
    if period == "noRepeat":
        return [start] if first <= start <= last else []
    freq, interval = ev.get("repeatFrequency") or "weekly", max(1, int(ev.get("repeatInterval") or 1))
    days = {_ELFSIGHT_DAYS[d] for d in ev.get("repeatWeeklyOnDays") or [] if d in _ELFSIGHT_DAYS}
    nth = False
    if period in ("daily",):
        freq, interval = "daily", 1
    elif period in ("weekly", "weeklyOn"):
        freq, interval, days = "weekly", 1, {start.weekday()}
    elif period in ("weekdays", "everyWeekday"):
        freq, interval, days = "weekly", 1, {0, 1, 2, 3, 4}
    elif period in ("monthly", "sameDayInMonth"):
        freq, interval = "monthly", 1
    elif period == "nthDayInMonth":
        freq, interval, nth = "monthly", 1, True
    elif period in ("yearly", "annually"):
        freq, interval = "yearly", 1
    elif period == "custom":
        nth = ev.get("repeatMonthlyOnDay") == "nthDay"
    else:
        return [start] if first <= start <= last else []
    if freq == "weekly" and not days:
        days = {start.weekday()}
    ends, until, max_count = ev.get("repeatEnds") or "never", last, None
    if ends == "onDate":
        try:
            until = min(last, date.fromisoformat((ev.get("repeatEndsDate") or {}).get("date")))
        except (TypeError, ValueError):
            pass
    elif ends == "after":
        max_count = max(1, int(ev.get("repeatEndsOccurrences") or 1))
    out, count, d = [], 0, start
    week0 = start - timedelta(days=start.weekday())
    while d <= until:
        months = (d.year - start.year) * 12 + d.month - start.month
        if freq == "daily":
            hit = (d - start).days % interval == 0
        elif freq == "weekly":
            hit = d.weekday() in days and ((d - week0).days // 7) % interval == 0
        elif freq == "monthly":
            if nth:
                hit = (d.weekday() == start.weekday() and (d.day - 1) // 7 == (start.day - 1) // 7
                       and months % interval == 0)
            else:
                hit = d.day == start.day and months % interval == 0
        else:
            hit = (d.month, d.day) == (start.month, start.day) and (d.year - start.year) % interval == 0
        if hit:
            count += 1
            if max_count and count > max_count:
                break
            if d >= first:
                out.append(d)
        d += timedelta(days=1)
    return out


def scrape_elfsight_calendar(url, ua, widget_id=None, venue=None, address=None, lat=None, lng=None,
                             location_names=None, days=35, tz=None):
    """An Elfsight Event Calendar widget, read from the same public settings call the widget makes
    in the browser (core.service.elfsight.com/p/boot). Repeating entries are expanded over the next
    `days`; dates the club skipped are left out. `location_names` maps the widget's location names
    to ours (one widget covering two rooms); otherwise every entry is at `venue`. tz: the club's
    zone, for entries that name none (Eastern by default)."""
    home_tz = tz or EASTERN
    resp = _SESSION.get("https://core.service.elfsight.com/p/boot/", params={"page": url.split("#")[0], "w": widget_id},
                        headers={"User-Agent": ua or UA_CHROME, "Referer": url.split("#")[0]}, timeout=20)
    resp.raise_for_status()
    widget = (((resp.json() or {}).get("data") or {}).get("widgets") or {}).get(widget_id) or {}
    settings = (widget.get("data") or {}).get("settings") or {}
    if not settings.get("events") and widget.get("status") != 1:
        raise RuntimeError(f"Elfsight widget {widget_id} not served")
    places = {loc.get("id"): loc for loc in settings.get("locations") or [] if isinstance(loc, dict)}
    today = datetime.now(home_tz).date()
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for ev in settings.get("events") or []:
        name = html.unescape(" ".join(str(ev.get("name") or "").split()))
        if not name or ev.get("isAllDay") or re.search(r"\bclosed\b", name, re.I):
            continue  # "CLOSED FOR PRIVATE EVENT"
        tz = home_tz
        try:
            tz = ZoneInfo(ev["timeZone"]) if ev.get("timeZone") else home_tz
        except Exception:
            pass
        hh, mm = (int(x) for x in ((ev.get("start") or {}).get("time") or "20:00").split(":")[:2])
        skipped = {int(x.get("originalDate") or 0) for x in ev.get("exceptions") or [] if x.get("type") == "skip"}
        place_venue, place_address = venue, address
        loc_ids = ev.get("location") or []
        if location_names and loc_ids and loc_ids[0] in places:
            loc = places[loc_ids[0]]
            place_venue = location_names.get((loc.get("name") or "").strip().lower())
            if not place_venue:
                continue  # a room this source doesn't cover
            place_address = loc.get("address") or address
        link = next((a.get("link", {}).get("value") for a in ev.get("actions") or []
                     if isinstance(a, dict) and isinstance(a.get("link"), dict) and str(a["link"].get("value", "")).startswith("http")), None)
        for d in _elfsight_dates(ev, today, today + timedelta(days=days)):
            dt = datetime(d.year, d.month, d.day, hh, mm, tzinfo=tz)
            if int(dt.timestamp() * 1000) in skipped or dt < now or (name.lower(), dt, place_venue) in seen:
                continue
            seen.add((name.lower(), dt, place_venue))
            events.append(_venue_entry(name, dt, url, place_venue, place_address, lat=lat, lng=lng,
                                       ticket_url=link if link and "opentable" not in link and "reserv" not in link else None))
    return events


def scrape_aman_jazz_club(url, ua, venue="The Jazz Club at Aman New York", address=None):
    """The Jazz Club at Aman New York: the programming page's Next.js data holds one entry per night,
    each with its sets ("18:30 - 20:30", performer). Each set is a listing under the performer's name."""
    soup = fetch_soup(url, ua)
    tag = soup.find("script", id="__NEXT_DATA__")
    text = tag.string if tag and tag.string else ""
    at = text.find('"acf_fc_layout":"events_list"')
    start = text.find('"events":[', at) if at >= 0 else -1
    if start < 0:
        raise RuntimeError("Aman programming list not found")
    nights, _end = json.JSONDecoder().raw_decode(text, start + len('"events":'))
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for night in nights:
        info = ((night.get("acf") or {}).get("information") or {}).get("times") or {}
        try:
            day = date.fromisoformat(info.get("date") or "")
        except ValueError:
            continue
        for s in info.get("times") or []:
            name = " ".join(str(s.get("textLeft") or "").split())
            m = re.match(r"\s*(\d{1,2}):(\d{2})", s.get("timeInText") or "")
            if not name or not m:
                continue  # "Closed in observance of Thanksgiving"
            hour, minute = int(m.group(1)), int(m.group(2))
            show_day = day + timedelta(days=1) if hour < 5 else day
            dt = datetime(show_day.year, show_day.month, show_day.day, hour, minute, tzinfo=EASTERN)
            if dt < now or (name.lower(), dt) in seen:
                continue
            seen.add((name.lower(), dt))
            events.append(_venue_entry(name, dt, night.get("link") or url, venue, address))
    return events


_BENTO_DATE_PREFIX_RE = re.compile(r"^\s*(?:[A-Z][a-z]{2,8}\.?\s+\d{1,2})\s*[|:\-–]\s*")


def scrape_bentobox_events(url, ua, venue=None, address=None):
    """A BentoBox restaurant site's events page: links to /event/… pages whose JSON-LD has the date
    (no time). Titles carry the date ("Nov 23 | Band"), which is dropped."""
    events = scrape_jsonld_crawl(url, ua, link_re=r"^/event/[^/]+/?$", max_pages=30, venue=venue, address=address)
    for e in events:
        e["name"] = _BENTO_DATE_PREFIX_RE.sub("", e["name"]).strip() or e["name"]
        e["category"] = "music"
    return events

# --- Jazz rooms, second round (Hot House copies of Winnie's, Five Spot, Cellar Dog) ------------

def scrape_ra_venue(url, ua, venue=None, address=None):
    """Resident Advisor single-club scraper via ra.co/graphql (e.g. Le Bain, The Monster)."""
    m = re.search(r"/clubs/(\d+)", url or "")
    if not m:
        return []
    club_id = m.group(1)
    query = """
    query GetVenueEvents($id: ID!) {
      venue(id: $id) {
        name
        address
        events(type: LATEST, limit: 30) {
          id
          title
          date
          startTime
          endTime
          cost
          contentUrl
        }
      }
    }
    """
    resp = _SESSION.post(
        "https://ra.co/graphql",
        json={"query": query, "variables": {"id": club_id}},
        headers={
            "User-Agent": ua or UA_CHROME,
            "Content-Type": "application/json",
            "Referer": url,
        },
        timeout=15,
    )
    resp.raise_for_status()
    vdata = ((resp.json() or {}).get("data") or {}).get("venue") or {}
    vname = venue or vdata.get("name")
    vaddr = address or vdata.get("address")
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for ev in vdata.get("events") or []:
        title = (ev.get("title") or "").strip()
        raw_dt = ev.get("startTime") or ev.get("date")
        if not title or not raw_dt:
            continue
        dt = _local_iso_to_utc(raw_dt)
        if dt is None or dt < now:
            continue
        ev_url = urljoin("https://ra.co", ev["contentUrl"]) if ev.get("contentUrl") else url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        price = None
        cost = (ev.get("cost") or "").strip()
        if cost:
            if cost.lower() in ("0", "free", "$0"):
                price = "Free"
            elif re.fullmatch(r"\d+(?:\.\d{1,2})?", cost):
                price = f"${cost}"
            else:
                price = cost
        e = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": vname,
            "price": price,
            "category": "clubbing",
            "genre": "electronic",
        }
        if vaddr:
            e["address"] = vaddr
        events.append(e)
    return events



def scrape_tickeri_venue(url, ua, venue=None, address=None, only_nyc=False):
    """Tickeri venue or search page: Next.js __NEXT_DATA__ apolloState Event:*."""
    soup = fetch_soup(url, ua)
    nd = soup.find("script", id="__NEXT_DATA__")
    if not nd or not nd.string:
        return []
    try:
        data = json.loads(nd.string)
    except ValueError:
        return []
    apollo = ((data.get("props") or {}).get("pageProps") or {}).get("apolloState") or {}
    now = datetime.now(timezone.utc)
    nyc_cities = {
        "new york", "bronx", "the bronx", "brooklyn", "queens", "staten island", "manhattan",
        "woodside", "astoria", "long island city", "flushing", "jamaica", "inwood", "harlem",
        "corona", "jackson heights", "elmhurst", "ridgewood", "bushwick", "williamsburg",
    }
    events, seen = [], set()
    for k, ev in apollo.items():
        if not k.startswith("Event:") or not isinstance(ev, dict):
            continue
        if (ev.get("status") or "").upper() in ("CANCELLED", "CANCELED", "ENDED"):
            continue
        title = html.unescape((ev.get("name") or "").strip())
        ed = ev.get("eventDate") or {}
        raw_dt = ed.get("doorTime") or ed.get("startTime")
        if not title or not raw_dt:
            continue
        dt = _local_iso_to_utc(raw_dt)
        if dt is None or dt < now:
            continue
        ev_venue = venue
        ev_addr = address
        vref = (ev.get("venue") or {}).get("__ref") if isinstance(ev.get("venue"), dict) else None
        vobj = apollo.get(vref) if vref else None
        if isinstance(vobj, dict):
            vaddr = vobj.get("address") or {}
            city = (vaddr.get("city") or "").strip()
            state = (vaddr.get("regionShort") or vaddr.get("state") or "").strip().upper()
            if only_nyc and (state != "NY" or city.lower() not in nyc_cities):
                continue
            if not ev_venue:
                ev_venue = (vobj.get("name") or "").strip() or None
            if not ev_addr:
                parts = [p for p in (vaddr.get("street"), city, state, vaddr.get("postal")) if p]
                ev_addr = ", ".join(parts) if parts else None
        elif only_nyc:
            continue
        ev_url = ev.get("url") or url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        price = None
        pr = (ev.get("ticketPriceRange") or {}).get("min") or {}
        if pr.get("major") is not None:
            try:
                pnum = float(pr["major"])
                price = "Free" if pnum == 0 else f"${int(pnum) if pnum.is_integer() else pnum}"
            except (TypeError, ValueError):
                pass
        e = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": ev_venue,
            "price": price,
            "category": "music",
        }
        if ev_addr:
            e["address"] = ev_addr
        events.append(e)
    return events



def scrape_lucindas(url, ua, venue="Lucinda's", address="169 Avenue A, New York, NY 10009"):
    """Lucinda's (East Village): TicketWeb WordPress cards on the homepage."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    events, seen = [], set()
    for card in soup.select(".flexmedia--artistevents-wrap"):
        title_el = card.select_one(".artisteventsname")
        time_el = card.select_one(".artisteventstime")
        link_el = card.select_one(".eventinfo a[href]") or card.find("a", href=True)
        if not title_el or not time_el:
            continue
        title = html.unescape(title_el.get_text(" ", strip=True))
        t_txt = time_el.get_text(" ", strip=True)
        # e.g. "Nov 24 @ 08:00 PM"
        m = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2})\s*(?:@\s*(\d{1,2})(?::(\d{2}))?\s*([AP]M))?", t_txt, re.I)
        if not m:
            continue
        try:
            mo = datetime.strptime(m.group(1)[:3], "%b").month
            day = int(m.group(2))
            yr = today.year + (1 if mo < today.month - 2 else 0)
            hr = int(m.group(3)) if m.group(3) else 20
            mn = int(m.group(4) or 0)
            ap = (m.group(5) or "PM").upper()
            if ap == "PM" and hr != 12:
                hr += 12
            elif ap == "AM" and hr == 12:
                hr = 0
            dt = datetime(yr, mo, day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue
        if dt < now:
            continue
        ev_url = urljoin(url, link_el["href"]) if link_el else url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "music",
        })
    return events



def scrape_retroclubnyc(url, ua, venue="Retroclubnyc", address="9 E 45th St, New York, NY 10017"):
    """Retroclubnyc (Midtown): WordPress Tribe JSON-LD with UTC-labeled local wall-clock times."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for ev in _extract_jsonld_events(soup, url):
        title = html.unescape((ev.get("name") or "").strip())
        raw_dt = ev.get("startDate")
        if not title or not raw_dt:
            continue
        # Site emits local NYC wall-clock time tagged as +00:00 (e.g. 22:00:00+00:00 for 10pm)
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})", str(raw_dt))
        if not m:
            continue
        try:
            dt = datetime(
                int(m.group(1)), int(m.group(2)), int(m.group(3)),
                int(m.group(4)), int(m.group(5)), tzinfo=EASTERN,
            ).astimezone(timezone.utc)
        except ValueError:
            continue
        if dt < now:
            continue
        ev_url = ev.get("url") or url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "clubbing",
        })
    return events



def scrape_wild_east_brewing(url, ua, venue="Wild East Brewing Co.", address="623 Sackett St, Brooklyn, NY 11217"):
    """Wild East Brewing Co. (Gowanus): plain-text TAPROOM EVENTS list on the homepage."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    events, seen = [], set()
    cur_year = today.year
    in_events = False
    month_yr_re = re.compile(
        r"^(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})$",
        re.I,
    )
    line_re = re.compile(
        r"^(?:Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat|Sun)[a-z]*\.?,?\s+"
        r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s*[:\-–]\s*(.+)$",
        re.I,
    )
    for el in soup.find_all(["h1", "h2", "h3", "p"]):
        txt = el.get_text(" ", strip=True)
        if not txt:
            continue
        if el.name in ("h1", "h2"):
            if "taproom events" in txt.lower():
                in_events = True
                continue
            elif in_events:
                break
        if not in_events:
            continue
        if el.name == "h3":
            mm = month_yr_re.match(txt)
            if mm:
                cur_year = int(mm.group(2))
            continue
        if el.name == "p":
            ml = line_re.match(txt)
            if not ml:
                continue
            mon_s, day_s, rest = ml.group(1), ml.group(2), ml.group(3).strip()
            try:
                mo = datetime.strptime(mon_s[:3], "%b").month
                day = int(day_s)
            except ValueError:
                continue
            # Extract start time if present (e.g. "from 7-10pm" or "at 8pm")
            hr, mn = 19, 0
            mt = re.search(
                r"\b(?:from|at)\s+(\d{1,2})(?::(\d{2}))?\s*(?:(am|pm))?(?:\s*[-–]\s*\d{1,2}(?::\d{2})?\s*(am|pm))?",
                rest,
                re.I,
            )
            if mt:
                hr = int(mt.group(1))
                mn = int(mt.group(2) or 0)
                ap = (mt.group(3) or mt.group(4) or "pm").lower()
                if ap == "pm" and hr != 12:
                    hr += 12
                elif ap == "am" and hr == 12:
                    hr = 0
            try:
                dt = datetime(cur_year, mo, day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now:
                continue
            title = re.split(r"\s+(?:from|at)\s+\d{1,2}|\.\s+Free\b", rest, maxsplit=1, flags=re.I)[0].strip(" .")
            if not title:
                title = rest[:90]
            price = "Free" if re.search(r"\bfree\b", rest, re.I) else None
            a = el.find("a", href=True)
            ev_url = urljoin(url, a["href"]) if a and a["href"].startswith(("http", "/")) else url
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue,
                "address": address,
                "price": price,
                "category": "comedy" if "comedy" in title.lower() else "community",
            })
    return events



def scrape_blend_lounge(url, ua, venue="Blend Lounge", address="127-07 Atlantic Ave, Richmond Hill, NY 11419"):
    """Blend Lounge (Richmond Hill, Queens): upcoming schedule cards on /event/."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for box in soup.select(".short-content"):
        h4 = box.select_one("h4.event-name")
        if not h4:
            continue
        title = html.unescape(h4.get_text(" ", strip=True))
        txt = box.get_text("\n", strip=True)
        md = re.search(r"Date:\s*([A-Za-z]+\s+\d{1,2},\s*\d{4})", txt, re.I)
        if not md:
            continue
        try:
            d = datetime.strptime(md.group(1).strip(), "%B %d, %Y").date()
        except ValueError:
            continue
        hr, mn = 22, 0
        mt = re.search(r"Time:\s*(\d{1,2})(?::(\d{2}))?\s*([ap]m)", txt, re.I)
        if mt:
            hr = int(mt.group(1))
            mn = int(mt.group(2) or 0)
            ap = mt.group(3).lower()
            if ap == "pm" and hr != 12:
                hr += 12
            elif ap == "am" and hr == 12:
                hr = 0
        dt = datetime(d.year, d.month, d.day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
        if dt < now:
            continue
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "clubbing",
        })
    return events



def scrape_joyces_tavern(url, ua, venue="Joyce's Tavern", address="3823 Richmond Ave, Staten Island, NY 10312"):
    """Joyce's Tavern (Great Kills, Staten Island): live music schedule on /live-music/."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    events, seen = [], set()
    for card in soup.select("div.section-group.section-group-c2.section-cls-display-rows"):
        desc_el = card.select_one("div.module-alias-loopDescription")
        if not desc_el:
            continue
        desc_txt = re.sub(r"\s+:", ":", desc_el.get_text(" ", strip=True))
        # Artist name is in the card text outside loopDescription
        all_txt = [t.strip() for t in card.stripped_strings]
        desc_parts = set(desc_el.stripped_strings)
        title_parts = [t for t in all_txt if t not in desc_parts]
        title = " ".join(title_parts).strip()
        if not title:
            continue
        m = re.search(
            r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s+(\d{1,2})(?::(\d{2}))?\s*([ap]m)\b",
            desc_txt,
            re.I,
        )
        if not m:
            continue
        try:
            mo = datetime.strptime(m.group(1)[:3], "%b").month
            day = int(m.group(2))
            yr = today.year + (1 if mo < today.month - 2 else 0)
            hr = int(m.group(3))
            mn = int(m.group(4) or 0)
            ap = m.group(5).lower()
            if ap == "pm" and hr != 12:
                hr += 12
            elif ap == "am" and hr == 12:
                hr = 0
            dt = datetime(yr, mo, day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue
        if dt < now:
            continue
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "music",
        })
    return events



def scrape_bravo_pizza(url, ua, venue="Bravo Pizza and Sports Bar", address="413 New Dorp Ln, Staten Island, NY 10306"):
    """Bravo Pizza and Sports Bar (New Dorp, Staten Island): JSON-LD @graph on /events,
    dropping closure notices and attaching per-date /events/live-* detail URLs."""
    soup = fetch_soup(url, ua)
    date_links = {}
    for a in soup.find_all("a", href=re.compile(r"/events/live-.*(\d{4}-\d{2}-\d{2})")):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", a["href"])
        if m:
            date_links[m.group(1)] = urljoin(url, a["href"])
    events = scrape_jsonld(url, ua, venue=venue, address=address)
    out = []
    for e in events:
        if re.search(r"\bclosed\b", e.get("name") or "", re.I):
            continue
        d_est = datetime.fromisoformat(e["date"]).astimezone(EASTERN).strftime("%Y-%m-%d")
        if e.get("url") == url and d_est in date_links:
            e["url"] = date_links[d_est]
        out.append(e)
    return out



def scrape_nybg(url, ua, venue="New York Botanical Garden", address="2900 Southern Blvd, Bronx, NY 10458"):
    """New York Botanical Garden (Bronx): rolling 7-day Bootstrap tab panes on /whats-on/."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    soup = BeautifulSoup(resp.text, "html.parser")
    today = datetime.now(EASTERN).date()
    events, seen = [], set()
    skip_re = re.compile(r"bloomberg_connects|nybg-at-home|at-home-for-kids", re.I)
    for tab in soup.select('a[href^="#nav-"], button[data-bs-target^="#nav-"], button[data-target^="#nav-"]'):
        pane_id = (tab.get("href") or tab.get("data-bs-target") or tab.get("data-target") or "").lstrip("#")
        m = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b", tab.get_text(" ", strip=True), re.I)
        if not pane_id or not m:
            continue
        pane = soup.find(id=pane_id)
        if not pane:
            continue
        try:
            mo = datetime.strptime(m.group(1)[:3], "%b").month
            day = int(m.group(2))
            yr = today.year + (1 if mo < today.month - 2 else 0)
            dt = datetime(yr, mo, day, 10, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue
        for a in pane.find_all("a", href=True):
            href = urljoin(url, a["href"])
            if "/event/" not in href or skip_re.search(href):
                continue
            title = html.unescape(a.get_text(" ", strip=True))
            if not title or len(title) < 3 or skip_re.search(title):
                continue
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": href,
                "venue": venue,
                "address": address,
                "price": None,
                "category": "outdoors",
            })
    return events



def scrape_bronx_river_alliance(url, ua, venue="Bronx River Alliance", address="1490 Sheridan Blvd, Bronx, NY 10459"):
    """Bronx River Alliance (Bronx): upcoming calendar cards on /visit-the-river/calendar."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    events, seen = [], set()
    for card in soup.select("div.blog_news"):
        d_el = card.select_one(".newa_date")
        a = card.select_one("h4 a[href]")
        if not d_el or not a:
            continue
        title = html.unescape(a.get_text(" ", strip=True))
        href = urljoin(url, a["href"])
        m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})", d_el.get_text(" ", strip=True))
        if not m:
            continue
        try:
            day = int(m.group(1))
            mo = datetime.strptime(m.group(2)[:3], "%b").month
            yr = today.year + (1 if mo < today.month - 2 else 0)
            dt = datetime(yr, mo, day, 10, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue
        if dt.date() < today:
            continue
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": href,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "outdoors",
        })
    return events



def scrape_bronx_music_hall(url, ua, venue="Bronx Music Hall", address="438 E 163rd St, Bronx, NY 10451"):
    """Bronx Music Hall / BMHC (Melrose, Bronx): upcoming .bmh-card-body cards on homepage."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for body in soup.select(".bmh-card-body"):
        d_el = body.select_one(".bmh-card-date")
        t_el = body.select_one(".bmh-card-title")
        if not d_el or not t_el:
            continue
        title = html.unescape(t_el.get_text(" ", strip=True))
        d_txt = d_el.get_text(" ", strip=True)
        m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})(?:.*?(\d{1,2})(?::(\d{2}))?\s*([AP]M))?", d_txt, re.I)
        if not m:
            continue
        try:
            mo = datetime.strptime(m.group(1)[:3], "%b").month
            day, yr = int(m.group(2)), int(m.group(3))
            hr = int(m.group(4)) if m.group(4) else 19
            mn = int(m.group(5) or 0)
            ap = (m.group(6) or "PM").upper()
            if ap == "PM" and hr != 12:
                hr += 12
            elif ap == "AM" and hr == 12:
                hr = 0
            dt = datetime(yr, mo, day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue
        if dt < now:
            continue
        a = (body.parent.find("a", href=True) if body.parent else None) or body.find("a", href=True)
        ev_url = urljoin(url, a["href"]) if a else url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "music",
        })
    return events



def scrape_united_palace(url, ua, venue="United Palace", address="4140 Broadway, New York, NY 10033"):
    """United Palace (Washington Heights): BoletosExpress storefront event cards."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for card in soup.select("div.event"):
        name_el = card.select_one(".event-name")
        dt_el = card.select_one(".event-date-time")
        if not name_el or not dt_el:
            continue
        title = html.unescape(name_el.get_text(" ", strip=True))
        d_txt = dt_el.get_text(" ", strip=True)
        m_d = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", d_txt)
        if not m_d:
            continue
        # Prefer Show time over Doors time
        m_t = re.search(r"Show:\s*(\d{1,2})(?::(\d{2}))?\s*([ap]m)", d_txt, re.I) or re.search(
            r"(\d{1,2})(?::(\d{2}))?\s*([ap]m)", d_txt, re.I
        )
        try:
            mo = datetime.strptime(m_d.group(1)[:3], "%b").month
            day, yr = int(m_d.group(2)), int(m_d.group(3))
            hr = int(m_t.group(1)) if m_t else 20
            mn = int(m_t.group(2) or 0) if m_t else 0
            ap = (m_t.group(3) if m_t else "pm").lower()
            if ap == "pm" and hr != 12:
                hr += 12
            elif ap == "am" and hr == 12:
                hr = 0
            dt = datetime(yr, mo, day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue
        if dt < now:
            continue
        href = None
        a = card.find("a", href=True)
        if a:
            href = a["href"]
        elif card.get("onclick"):
            mo_c = re.search(r"location\.href='([^']+)'", card["onclick"])
            if mo_c:
                href = mo_c.group(1)
        ev_url = urljoin(url, href) if href else url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": "music",
        })
    return events



def scrape_an_beal_bocht(url, ua, venue="An Beal Bocht Cafe", address="445 W 238th St, Bronx, NY 10463"):
    """An Beal Bocht Cafe (Riverdale, Bronx): Squarespace calendar dropping closure notices."""
    return [
        e for e in scrape_squarespace_calendar(url, ua, venue=venue, address=address)
        if not re.search(r"\bclosed\b", e.get("name") or "", re.I)
    ]



def scrape_word_up_books(url, ua, venue="Word Up Community Bookshop", address="2113 Amsterdam Ave, New York, NY 10032"):
    """Word Up Community Bookshop (Washington Heights): public Google Calendar iCal,
    filtering out internal store-hours, closures, cleaning, and promo notices."""
    events = scrape_ical(url, ua)
    drop_re = re.compile(
        r"\b(closed|closes at|cleaning|staff meeting|30% off|store hours|private event)\b|^word up & recirculation$",
        re.I,
    )
    out = []
    for e in events:
        if drop_re.search((e.get("name") or "").strip()):
            continue
        e["venue"] = e.get("venue") or venue
        e.setdefault("address", address)
        e["url"] = e.get("url") or "https://wordupbooks.com/about-events"
        e["category"] = "books"
        out.append(e)
    return out



def scrape_squarespace_months(url, ua, collection_id, venue=None, address=None, category="film"):
    """Squarespace GetItemsByMonth API across current + next month (for calendars whose
    ?format=json only returns the current month, e.g. Maysles Documentary Center)."""
    origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    months = [(today.month, today.year)]
    nm = 1 if today.month == 12 else today.month + 1
    ny = today.year + 1 if today.month == 12 else today.year
    months.append((nm, ny))
    events, seen = [], set()
    for mo, yr in months:
        api = f"{origin}/api/open/GetItemsByMonth?month={mo:02d}-{yr}&collectionId={collection_id}"
        try:
            resp = _SESSION.get(api, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            resp.raise_for_status()
            items = resp.json()
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for it in items:
            title = html.unescape((it.get("title") or "").strip())
            sc = it.get("structuredContent") or {}
            start_ms = sc.get("startDate") or it.get("startDate")
            if not title or not start_ms:
                continue
            if re.search(r"\bclosed\b", title, re.I):
                continue
            try:
                dt = datetime.fromtimestamp(float(start_ms) / 1000.0, tz=timezone.utc)
            except (TypeError, ValueError):
                continue
            if dt < now:
                continue
            ev_url = urljoin(origin, it.get("fullUrl") or "") or url
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            e = {
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": venue,
                "price": None,
                "category": category,
            }
            if address:
                e["address"] = address
            events.append(e)
    return events



def scrape_jmih(url, ua, venue="National Jazz Museum in Harlem", address="58 W 129th St, New York, NY 10027"):
    """National Jazz Museum in Harlem: custom WordPress /calendar/list/ table."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    events, seen = [], set()
    for tr in soup.find_all("tr"):
        txt = tr.get_text(" ", strip=True)
        m_my = re.search(
            r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})\b",
            txt,
        )
        if not m_my:
            continue
        mo = datetime.strptime(m_my.group(1)[:3], "%b").month
        yr = int(m_my.group(2))
        for item in tr.select("div.event-item"):
            a = item.find("a", href=lambda h: h and "/event/" in h and h != "/event/")
            if not a:
                continue
            title = html.unescape(a.get_text(" ", strip=True))
            href = urljoin(url, a["href"])
            m_day = re.match(r"\s*(\d{1,2})\b", item.get_text(" ", strip=True))
            if not m_day:
                continue
            try:
                day = int(m_day.group(1))
                dt = datetime(yr, mo, day, 18, 0, tzinfo=EASTERN).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt.date() < today:
                continue
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": href,
                "venue": venue,
                "address": address,
                "price": None,
                "category": "music",
            })
    return events



def scrape_heylo_club(url, ua, community_id, api_key, venue=None, address=None, category="fitness"):
    """Heylo run-club embed API (e.g. Harlem Run)."""
    resp = _SESSION.post(
        "https://us-central1-piccup-82257.cloudfunctions.net/events-fetchEmbedUpcomingEvents",
        json={"communityId": community_id, "apiKey": api_key},
        headers={"User-Agent": ua or UA_CHROME, "Content-Type": "application/json"},
        timeout=15,
    )
    resp.raise_for_status()
    rows = (resp.json() or {}).get("result") or []
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for ev in rows:
        title = html.unescape((ev.get("name") or "").strip())
        ts = ev.get("timestamp")
        if not title or not ts:
            continue
        try:
            dt = datetime.fromtimestamp(float(ts) / 1000.0, tz=timezone.utc)
        except (TypeError, ValueError):
            continue
        if dt < now:
            continue
        ev_url = urljoin("https://www.heylo.com", ev["deepLink"]) if ev.get("deepLink") else url
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        e = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue,
            "price": "Free",
            "category": category,
        }
        if address:
            e["address"] = address
        events.append(e)
    return events



def scrape_davis_center(url, ua, venue="Davis Center at the Harlem Meer", address="1067 Fifth Ave, New York, NY 10029"):
    """Davis Center at the Harlem Meer (Central Park Conservancy): 2-week HTML calendar."""
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    events, seen = [], set()
    for week_offset in (0, 7):
        d_q = (today + timedelta(days=week_offset)).isoformat()
        page_url = f"{url}?view=week&date={d_q}"
        try:
            soup = fetch_soup(page_url, ua)
        except Exception:
            continue
        cur_date = None
        for el in soup.find_all(["h2", "article"]):
            if el.name == "h2":
                m = re.search(
                    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})\b",
                    el.get_text(" ", strip=True),
                    re.I,
                )
                if m and "–" not in el.get_text():
                    try:
                        mo = datetime.strptime(m.group(1)[:3], "%b").month
                        day = int(m.group(2))
                        yr = today.year + (1 if mo < today.month - 2 else 0)
                        cur_date = date(yr, mo, day)
                    except ValueError:
                        cur_date = None
                continue
            if el.name == "article" and "tour-card" in (el.get("class") or []) and cur_date:
                a = el.find("a", href=True)
                if not a:
                    continue
                txt = el.get_text(" | ", strip=True)
                # Extract start time e.g. "7:00am" or "5:00pm"
                mt = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap]m)", txt, re.I)
                hr, mn = 12, 0
                if mt:
                    hr = int(mt.group(1))
                    mn = int(mt.group(2) or 0)
                    ap = mt.group(3).lower()
                    if ap == "pm" and hr != 12:
                        hr += 12
                    elif ap == "am" and hr == 12:
                        hr = 0
                dt = datetime(cur_date.year, cur_date.month, cur_date.day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc)
                if dt < now:
                    continue
                h3 = el.find(["h3", "h4"])
                title = html.unescape((h3.get_text(" ", strip=True) if h3 else a.get_text(" ", strip=True)).strip())
                if not title or title.lower() in ("register", "learn more"):
                    continue
                ev_url = urljoin(url, a["href"])
                key = (title.lower(), dt.isoformat())
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title[:120],
                    "date": dt.isoformat(),
                    "url": ev_url,
                    "venue": venue,
                    "address": address,
                    "price": None,
                    "category": "outdoors",
                })
    return events



def scrape_nyc_bird_alliance(url, ua):
    """NYC Bird Alliance (NeonCRM Vercel proxy): reads pagination.totalPages and fetches final 2 pages."""
    resp = _SESSION.get(f"{url}?pageSize=200&page=1", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    tp = ((resp.json() or {}).get("pagination") or {}).get("totalPages") or 1
    now = datetime.now(timezone.utc)
    today_s = now.astimezone(EASTERN).strftime("%Y-%m-%d")
    events, seen = [], set()
    for pg in range(max(1, tp - 1), tp + 1):
        try:
            r = _SESSION.get(f"{url}?pageSize=200&page={pg}", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
            r.raise_for_status()
            rows = (r.json() or {}).get("events") or []
        except Exception:
            continue
        for ev in rows:
            sd = (ev.get("startDate") or "").strip()
            title = html.unescape((ev.get("name") or "").strip())
            if not title or not sd or sd < today_s:
                continue
            st = (ev.get("startTime") or "09:00:00").strip()
            try:
                y, mo, d = (int(x) for x in sd.split("-")[:3])
                hms = [int(x) for x in st.split(":")[:2]]
                dt = datetime(y, mo, d, hms[0], hms[1], tzinfo=EASTERN).astimezone(timezone.utc)
            except Exception:
                continue
            if dt < now:
                continue
            ev_url = ev.get("url") or f"https://nycbirdalliance.app.neoncrm.com/np/clients/nycbirdalliance/event.jsp?event={ev.get('id')}"
            vname = (ev.get("locationName") or "").strip() or "NYC Bird Alliance"
            key = (title.lower(), dt.isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title[:120],
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": vname,
                "price": "Free" if ev.get("isFree") else None,
                "category": "outdoors",
            })
    return events



def scrape_winnies_jazz(url, ua, venue="Winnie's Jazz Club", address=None):
    """Winnie's Jazz Club (Midtown): The Events Calendar REST API. Its events carry no venue record,
    so the club's name and address are filled in; start_date is the music time (doors are earlier)."""
    events = scrape_tribe_events_api(url, ua)
    for e in events:
        e["venue"] = venue
        e["category"] = "music"
        if address:
            e["address"] = address
    return events


_FIVE_SPOT_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_FIVE_SPOT_DAY_RE = re.compile(r"^([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})\s*\([A-Za-z]+\.?\)\s*\[(.+?)\]\s*(.*)$", re.I)
_FIVE_SPOT_WEEKLY_RE = re.compile(r"^EVERY\s+(MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)S?\s*\[(.+?)\]\s*(.*)$", re.I)
_FIVE_SPOT_DATED_TIME_RE = re.compile(r"(Starting\s+)?([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})\s*:\s*(\d{1,2}(?::\d{2})?\s*[AP]\.?M)", re.I)


def _five_spot_date(mon, day, today):
    month = _FIVE_SPOT_MONTHS.get(mon[:3].lower())
    if not month:
        return None
    year = today.year + (1 if month < today.month - 2 else 0)  # December page listing January shows
    try:
        return date(year, month, int(day))
    except ValueError:
        return None


def _five_spot_title(raw, extra=""):
    # "JUAN CHIAVASSA 'Three on Three' Album Release Show": capitalise only the all-caps words
    title = re.sub(r"\b[A-Z][A-Z'’]+\b", lambda m: m.group(0)[0] + m.group(0)[1:].lower(), " ".join(raw.split()))
    extra = " ".join(extra.split())
    if extra and not extra.isupper():
        title = f"{title} {extra}"
    return title


def scrape_five_spot(url, ua, venue="Five Spot Jazz", address=None):
    """Five Spot Jazz (East Village): the /upcomingshows page is Squarespace text blocks, one per
    night: "NOV 24 (TUE.) [MARCELLO CARDILLO QUINTET]", the lineup, then "8PM-10PM (Doors Open:
    5:30PM)" and a Resy button for that date. A weekly residency is written "EVERY MONDAY [NAME]"
    with "Nov 23: 8:00 PM … | Starting Nov 30: 7:00 PM …"; it is listed on each of those weekdays up
    to the last dated show."""
    soup = fetch_soup(url, ua)
    root = soup.find("main") or soup
    blocks = []
    for el in root.find_all(["p", "h1", "h2", "h3", "h4", "a"]):
        if el.name == "a":
            if "resy.com" in el.get("href", ""):
                blocks.append(("resy", el["href"]))
        else:
            blocks.append(("text", " ".join(el.get_text(" ", strip=True).split())))
    today = datetime.now(EASTERN).date()
    now = datetime.now(timezone.utc)
    shows, weekly = [], []
    for i, (kind, text) in enumerate(blocks):
        if kind != "text":
            continue
        m = _FIVE_SPOT_DAY_RE.match(text)
        w = None if m else _FIVE_SPOT_WEEKLY_RE.match(text)
        if not m and not w:
            continue
        when, resy = None, None
        for kind2, text2 in blocks[i + 1:i + 8]:
            if kind2 == "text" and (_FIVE_SPOT_DAY_RE.match(text2) or _FIVE_SPOT_WEEKLY_RE.match(text2)):
                break
            if kind2 == "resy":
                resy = resy or text2
            elif m and when is None and not text2.lower().startswith("doors"):
                when = _set_clock(text2.split("(")[0])
            elif w and when is None and _FIVE_SPOT_DATED_TIME_RE.search(text2):
                when = text2
        if m:
            day = _five_spot_date(m.group(1), m.group(2), today)
            if day and when:
                link = resy if resy and f"date={day.isoformat()}" in resy else url
                shows.append((day, when, _five_spot_title(m.group(3), m.group(4)), link))
        elif when:
            weekly.append((_WEEKDAYS[w.group(1).lower()], _five_spot_title(w.group(2), w.group(3)), when))
    last = max((s[0] for s in shows), default=today + timedelta(days=13))
    for weekday, title, times in weekly:
        fixed, starting = {}, []
        for st, mon, dd, clock in _FIVE_SPOT_DATED_TIME_RE.findall(times):
            day = _five_spot_date(mon, dd, today)
            if day:
                (starting.append((day, _set_clock(clock))) if st else fixed.__setitem__(day, _set_clock(clock)))
        day = today + timedelta(days=(weekday - today.weekday()) % 7)
        while day <= last:
            hm = fixed.get(day) or next((c for d0, c in sorted(starting, reverse=True) if day >= d0), None)
            if hm:
                shows.append((day, hm, title, f"https://resy.com/cities/new-york-ny/venues/five-spot-jazz?date={day.isoformat()}&seats=2"))
            day += timedelta(days=7)
    events, seen = [], set()
    for day, (hh, mm), title, link in sorted(shows):
        dt = datetime(day.year, day.month, day.day, hh, mm, tzinfo=EASTERN)
        if dt < now - timedelta(hours=2) or (title.lower(), dt) in seen:
            continue
        seen.add((title.lower(), dt))
        events.append(_venue_entry(title, dt, link, venue, address))
    return events


# --- Cinema showtimes -----------------------------------------------------------------------
# Regular showtimes become one listing per film, per cinema, per day, with every start time in
# `showtimes` and `film_only` set: they fill the /film/ page without crowding the main calendar.
# Special screenings (Q&As, 35mm, premieres, repertory series) stay ordinary events.

def _cinema_listings(rows, venue, address, lat=None, lng=None, price=None, borough=None):
    """rows: dicts with title, dt (aware), url, regular (bool), optional note/description.
    Regular rows are folded per (title, day); the rest become one event per showing."""
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    base = {"venue": venue, "address": address, "price": price, "category": "film"}
    if lat is not None and lng is not None:
        base.update(lat=lat, lng=lng)
    if borough:
        base["borough"] = borough
    events, folded, seen = [], {}, set()
    for r in sorted(rows, key=lambda r: r["dt"]):
        dt = r["dt"].astimezone(timezone.utc)
        if dt < now - timedelta(hours=3) or dt > horizon:
            continue
        title = re.sub(r"\s+", " ", html.unescape(r["title"] or "")).strip()
        if not title:
            continue
        note = (r.get("note") or "").strip()
        if r.get("regular") and not _SPECIAL_MOVIE_RE.search(f"{title} {note}"):
            key = (title.lower(), r["dt"].astimezone(EASTERN).date())
            ev = folded.get(key)
            if ev is None:
                ev = folded[key] = dict(base, name=title, date=dt.isoformat(), url=r.get("url"),
                                        film_only=True, showtimes=[])
                if r.get("description"):
                    ev["description"] = r["description"]
                events.append(ev)
            if r.get("image") and not ev.get("image"):
                ev["image"] = r["image"]
            iso = dt.isoformat()
            if iso not in ev["showtimes"]:
                ev["showtimes"].append(iso)
            continue
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        ev = dict(base, name=title, date=dt.isoformat(), url=r.get("url"))
        if r.get("image"):
            ev["image"] = r["image"]
        if note:
            ev["film_note"] = note
        if r.get("description"):
            ev["description"] = r["description"]
        events.append(ev)
    return events


# Chain cinemas (AMC, Regal, Angelika) from Google's showtimes box through SerpApi (SERPAPI_KEY): one
# search per cinema, twice a week, kept in serpapi_showtimes.json so daily builds reuse it
# (serpapi_showtimes.py has the schedule and the budget guards shared with the Boston site).
SERPAPI_SHOWTIMES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "serpapi_showtimes.json")
SERPAPI_LOCATION = "New York, New York, United States"
SERPAPI_CINEMAS = (
    {"name": "AMC Empire 25", "address": "234 W 42nd St, New York, NY 10036",
     "url": "https://www.amctheatres.com/movie-theatres/new-york-city/amc-empire-25"},
    {"name": "AMC Lincoln Square 13", "address": "1998 Broadway, New York, NY 10023",
     "url": "https://www.amctheatres.com/movie-theatres/new-york-city/amc-lincoln-square-13"},
    {"name": "AMC 34th Street 14", "address": "312 W 34th St, New York, NY 10001",
     "url": "https://www.amctheatres.com/movie-theatres/new-york-city/amc-34th-street-14"},
    {"name": "AMC Kips Bay 15", "address": "570 2nd Ave, New York, NY 10016",
     "url": "https://www.amctheatres.com/movie-theatres/new-york-city/amc-kips-bay-15"},
    {"name": "AMC 19th St. East 6", "address": "890 Broadway, New York, NY 10003",
     "url": "https://www.amctheatres.com/movie-theatres/new-york-city/amc-19th-st-east-6"},
    {"name": "AMC 84th Street 6", "address": "2310 Broadway, New York, NY 10024",
     "url": "https://www.amctheatres.com/movie-theatres/new-york-city/amc-84th-street-6"},
    {"name": "Regal Union Square", "address": "850 Broadway, New York, NY 10003", "url": "https://www.regmovies.com/"},
    {"name": "Regal Essex Crossing", "address": "115 Delancey St, New York, NY 10002", "url": "https://www.regmovies.com/"},
    {"name": "Regal Times Square", "address": "247 W 42nd St, New York, NY 10036", "url": "https://www.regmovies.com/"},
    {"name": "Regal Battery Park", "address": "102 North End Ave, New York, NY 10282", "url": "https://www.regmovies.com/"},
    {"name": "Angelika Film Center", "address": "18 W Houston St, New York, NY 10012",
     "url": "https://angelikafilmcenter.com/nyc", "query": "Angelika Film Center New York showtimes"},
    {"name": "Village East by Angelika", "address": "181 2nd Ave, New York, NY 10003",
     "url": "https://angelikafilmcenter.com/villageeast"},
)


def scrape_serpapi_showtimes(url, ua, path=None, now=None):
    """Chain cinemas from the SerpApi snapshot, refreshing it first when a refresh is due."""
    import serpapi_showtimes as sst
    path = path or SERPAPI_SHOWTIMES_FILE
    snap = sst.refresh(list(SERPAPI_CINEMAS), path, SERPAPI_LOCATION, EASTERN, now=now)
    by_cinema = {}
    for r in sst.snapshot_rows(snap, SERPAPI_CINEMAS, now=now):
        by_cinema.setdefault(r["theatre"], []).append(dict(r, regular=True))
    addresses = {c["name"]: c["address"] for c in SERPAPI_CINEMAS}
    events = []
    for name, rows in by_cinema.items():
        events += _cinema_listings(rows, name, addresses[name], borough="manhattan")
    return events


def _day_from_month_day(day_of_month, today=None):
    """The next date (today or later, within ~5 weeks) falling on this day of the month."""
    today = today or datetime.now(EASTERN).date()
    for add in range(0, 40):
        d = today + timedelta(days=add)
        if d.day == day_of_month:
            return d
    return None


def _clock(text, ampm=None):
    """'7.30pm' / '7:30 PM' / '12:30' -> (hour, minute) in 24h, or None. Bare times with no
    am/pm are cinema times: 12 is noon and 1-9 are evening."""
    m = re.search(r"(\d{1,2})[:.](\d{2})\s*([ap])?\.?\s*m?\.?", text or "", re.I)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    ap = (m.group(3) or ampm or "").lower()
    if ap == "p" and h != 12:
        h += 12
    elif ap == "a" and h == 12:
        h = 0
    elif not ap and 1 <= h <= 9:
        h += 12
    if h > 23 or mi > 59:
        return None
    return h, mi


def scrape_film_forum(url, ua):
    """Film Forum: the week's showtime grid on /films/now_playing (one tab per day, today first,
    the day of the month in a comment) plus its special events. New releases are regular runs;
    films in a repertory series (a series link above the title) are special screenings."""
    target_url = url or "https://filmforum.org/films/now_playing"
    rows = []
    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        # The page's film thumbnails, by the film page they link to (only some films have one)
        images = {}
        for img in soup.select("a[href] img[src*='client-uploads']"):
            images.setdefault(img.find_parent("a", href=True)["href"], urljoin(target_url, img["src"]))
        for tab in soup.select("div[id^=tabs-]"):
            m = re.match(r"\s*<!--\s*(\d{1,2})\s*-->", tab.decode_contents())
            if not m:
                continue
            day = _day_from_month_day(int(m.group(1)))
            if not day:
                continue
            for p in tab.find_all("p"):
                strong = p.find("strong")
                link = strong.find("a", href=True) if strong else None
                if not link:
                    continue
                series = [a.get_text(" ", strip=True) for a in p.find_all("a", href=re.compile(r"/series/"))]
                times = [s.get_text(" ", strip=True) for s in p.find_all("span")]
                clocks = [_clock(t) for t in times]
                for i, (raw, c) in enumerate(zip(times, clocks)):
                    if not c:
                        continue
                    h, mi = c
                    # A bare 10:00/11:00 is a morning show when later times follow it, else a late show
                    if h in (10, 11) and not any(x for x in clocks[i + 1:]):
                        h += 12
                    rows.append({
                        "title": link.get_text(" ", strip=True), "url": link["href"],
                        "image": images.get(link["href"], ""),
                        "dt": datetime(day.year, day.month, day.day, h, mi, tzinfo=EASTERN),
                        "regular": not series,
                        "note": " ".join(series + (["open captions"] if "(OC)" in raw else [])),
                    })
    except Exception as e:
        print(f"Error scraping Film Forum: {e}")
    events = _cinema_listings(rows, "Film Forum", "209 W Houston St, New York, NY 10014",
                              40.7283, -74.0039, price="$17", borough="manhattan")
    for e in events:
        e["neighborhood"] = "Greenwich Village"
    return events


def scrape_quad_cinema(url, ua):
    """Quad Cinema (34 W 13th St): the homepage's day-by-day Now Playing grid. Films tied to a
    program (a repertory series) are special screenings; the rest are regular runs."""
    rows = []
    try:
        resp = _SESSION.get(url or "https://quadcinema.com/", headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for wrap in soup.select("div.day-wrap"):
            m = re.search(r"\bdate-(\d{1,2})\b", " ".join(wrap.get("class") or []))
            day = _day_from_month_day(int(m.group(1))) if m else None
            if not day:
                continue
            for item in wrap.select(".grid-item"):
                a = item.select_one("h4 a[href]")
                if not a:
                    continue
                program = [x.get_text(" ", strip=True) for x in item.select(".related-program a")]
                for li in item.select("ul.showtimes-list li"):
                    c = _clock(li.get_text(" ", strip=True))
                    if not c:
                        continue
                    rows.append({"title": a.get_text(" ", strip=True), "url": a["href"],
                                 "dt": datetime(day.year, day.month, day.day, c[0], c[1], tzinfo=EASTERN),
                                 "regular": not program, "note": " ".join(program)})
    except Exception as e:
        print(f"Error scraping Quad Cinema: {e}")
    return _cinema_listings(rows, "Quad Cinema", "34 W 13th St, New York, NY 10011", 40.7357, -73.9963,
                            borough="manhattan")


def scrape_showtimes_rel_grid(url, ua, venue=None, address=None, lat=None, lng=None, borough=None):
    """Cinemas on the 'Now-Playing' site platform (Cinemart): /showtimes/ lists two weeks of
    showtimes as <span class="movie-time-selection" rel="ID|YYYYMMDDHHMM|..."> under each film."""
    rows = []
    base = re.match(r"https?://[^/]+", url).group(0)
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for li in soup.select(".shows-list li"):
            t = li.select_one("a.ttl")
            if not t:
                continue
            title = t.get_text(" ", strip=True)
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            # "MOVIE OPEN CAPTION (ON-SCREEN SUBTITLES)" is the same film with captions
            captions = re.search(r"(?i)\s*open caption.*$", title)
            if captions:
                title = title[:captions.start()].strip()
            for span in li.select("span.movie-time-selection[rel]"):
                m = re.search(r"\|(\d{12})\|", span["rel"])
                if not m:
                    continue
                dt = datetime.strptime(m.group(1), "%Y%m%d%H%M").replace(tzinfo=EASTERN)
                rows.append({"title": title, "dt": dt, "regular": True,
                             "url": f"{base}/Now-Playing/{slug}.html#tickets"})
    except Exception as e:
        print(f"Error scraping {venue}: {e}")
    return _cinema_listings(rows, venue, address, lat, lng, borough=borough)



def scrape_veezi_sessions(url, ua, venue=None, address=None, lat=None, lng=None, borough=None, regular=False):
    """A Veezi box office's public sessions page (ticketing.*.veezi.com/sessions/?siteToken=...):
    each .film lists dates ('Monday 23, November') and times linking to the purchase page."""
    rows = []
    today = datetime.now(EASTERN).date()
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for film in soup.select("div.film"):
            h = film.select_one("h3.title")
            if not h:
                continue
            title = h.get_text(" ", strip=True)
            for dc in film.select(".date-container"):
                m = re.search(r"(\d{1,2}),?\s+([A-Za-z]+)", dc.select_one(".date").get_text(" ", strip=True) if dc.select_one(".date") else "")
                if not m:
                    continue
                try:
                    mon = datetime.strptime(m.group(2)[:3], "%b").month
                except ValueError:
                    continue
                year = today.year + (1 if mon < today.month - 6 else 0)
                for a in dc.select("ul.session-times a"):
                    c = _clock(a.get_text(" ", strip=True))
                    if c:
                        rows.append({"title": title, "url": a.get("href") or url, "regular": regular,
                                     "dt": datetime(year, mon, int(m.group(1)), c[0], c[1], tzinfo=EASTERN)})
    except Exception as e:
        print(f"Error scraping {venue}: {e}")
    return _cinema_listings(rows, venue, address, lat, lng, borough=borough)


def scrape_anthology_calendar(url, ua):
    """Anthology Film Archives: the monthly calendar grid (td.calendar_day > span.day + li.calendar_event
    '3:30 PM <a>TITLE</a>'), this month and next."""
    rows = []
    now = datetime.now(EASTERN)
    months = [(now.year, now.month)]
    months.append((now.year + (now.month == 12), now.month % 12 + 1))
    for year, month in months:
        page = f"https://www.anthologyfilmarchives.org/film_screenings/calendar?month={month}&year={year}"
        try:
            resp = _SESSION.get(page, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for td in soup.select("td.calendar_day"):
                d = td.select_one("span.day")
                if not d or not d.get_text(strip=True).isdigit():
                    continue
                day = int(d.get_text(strip=True))
                for li in td.select("li.calendar_event"):
                    a = li.find("a", href=True)
                    c = _clock(li.get_text(" ", strip=True))
                    if not a or not c:
                        continue
                    title = a.get_text(" ", strip=True)
                    try:
                        dt = datetime(year, month, day, c[0], c[1], tzinfo=EASTERN)
                    except ValueError:
                        continue
                    rows.append({"title": title, "dt": dt, "regular": False,
                                 "url": "https://www.anthologyfilmarchives.org" + a["href"] if a["href"].startswith("/") else a["href"]})
        except Exception as e:
            print(f"Error scraping Anthology Film Archives: {e}")
    return _cinema_listings(rows, "Anthology Film Archives", "32 2nd Ave, New York, NY 10003", 40.7245, -73.9905,
                            borough="manhattan")


def scrape_qed_astoria(url, ua):
    """Scrape Q.E.D. Astoria's Evey Events calendar JSON API."""
    events = []
    seen = set()
    now_et = datetime.now(EASTERN)
    start_str = now_et.strftime("%Y-%m-%d")
    end_str = (now_et + timedelta(days=HORIZON_DAYS)).strftime("%Y-%m-%d")
    api_url = (
        f"https://api.eveyevents.com/production-v2/storefront/calendar"
        f"?shop=qed-astoria.myshopify.com&startDate={start_str}&endDate={end_str}&currentDate={start_str}&lang=en"
    )
    try:
        resp = _SESSION.get(api_url, headers={"User-Agent": ua}, timeout=12)
        resp.raise_for_status()
        data = resp.json()

        sched = data.get("schedule", []) if isinstance(data, dict) else []
        for item in sched:
            raw_title = (item.get("title") or "").strip()
            title = html.unescape(raw_title)
            if not title or is_placeholder_or_closed_event(title):
                continue
            start_iso = item.get("start")
            if not start_iso:
                continue
            try:
                dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
            except Exception:
                continue

            key = (title.lower(), dt.strftime("%Y-%m-%d %H:%M"))
            if key in seen:
                continue
            seen.add(key)

            ev_url = (item.get("url") or "https://qedastoria.com/apps/events/calendar").strip()
            if ev_url.startswith("http://qedastoria.com"):
                ev_url = "https://" + ev_url[len("http://"):]

            src_data = item.get("source_data") or {}
            min_p = src_data.get("min_price")
            max_p = src_data.get("max_price")
            price = None
            if mentions_free(title):
                price = "Free"
            elif min_p is not None:
                try:
                    fmin = float(min_p)
                    fmax = float(max_p) if max_p is not None else fmin
                    price = "Free" if fmax == 0 else _format_price_range(fmin, fmax)
                except Exception:
                    pass

            desc_html = src_data.get("description") or ""
            desc = ""
            if desc_html:
                desc = BeautifulSoup(desc_html, "html.parser").get_text(" ", strip=True)[:240]

            ev_dict = {
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": ev_url,
                "venue": "Q.E.D. Astoria",
                "price": price,
                "category": guess_category(f"{title} {desc}", "comedy"),
                "description": desc,
                "lat": 40.7749,
                "lng": -73.9118,
                "address": "27-16 23rd Ave, Queens, NY",
                "neighborhood": "Astoria",
            }
            img_url = _extract_image_url(item.get("image") or src_data.get("image") or src_data.get("featured_image"))
            if img_url:
                ev_dict["image"] = img_url
            events.append(ev_dict)
        drop_overlapping_shifted_ends(events, tz=feed_tz)
    except Exception as e:
        print(f"Error scraping Q.E.D. Astoria: {e}")
    return events


_TRIBE_VENUE_DEFAULTS = {
    "green-wood.com": ("Green-Wood Cemetery", "500 25th St, Brooklyn, NY", "Greenwood Heights", 40.6584, -73.9944, "outdoors"),
    "bargemusic.org": ("Bargemusic", "Fulton Ferry Landing, Brooklyn, NY", "DUMBO", 40.7036, -73.9945, "music"),
    "statenislandmuseum.org": ("Staten Island Museum", "1000 Richmond Terrace, Staten Island, NY", "Snug Harbor", 40.6437, -74.1027, "art"),
    "cmom.org": ("Children's Museum of Manhattan", "212 W 83rd St, New York, NY", "Upper West Side", 40.7857, -73.9773, "family"),
    "sichildrensmuseum.org": ("Staten Island Children's Museum", "1000 Richmond Terrace, Staten Island, NY", "Snug Harbor", 40.6437, -74.1027, "family"),
    "nycchildrenstheater.org": ("New York City Children's Theater", None, None, None, None, "family"),
    "posterhouse.org": ("Poster House", "119 W 23rd St, New York, NY", "Chelsea", 40.7431, -73.9939, "art"),
    "mocanyc.org": ("Museum of Chinese in America", "215 Centre St, New York, NY", "Chinatown", 40.7194, -73.9993, "art"),
    "riversideparknyc.org": ("Riverside Park Conservancy", None, "Upper West Side", None, None, "outdoors"),
    "zincbar.com": ("Zinc Bar", "82 W 3rd St, New York, NY 10012", "Greenwich Village", 40.7297, -73.9990, "music"),
    "prospectpark.org": ("Prospect Park", None, "Prospect Park", None, None, "outdoors"),
    "stannswarehouse.org": ("St. Ann's Warehouse", "45 Water St, Brooklyn, NY 11201", "DUMBO", 40.7038, -73.9915, "theater"),
    "flatironnomad.nyc": ("Flatiron NoMad Partnership", None, "Flatiron", None, None, "community"),
    "nytransitmuseum.org": ("New York Transit Museum", "99 Schermerhorn St, Brooklyn, NY 11201", "Downtown Brooklyn", 40.6905, -73.9900, "family"),
    "scandinaviahouse.org": ("Scandinavia House", "58 Park Ave, New York, NY 10016", "Murray Hill", 40.7492, -73.9802, "art"),
    "ukrainianinstitute.org": ("Ukrainian Institute of America", "2 E 79th St, New York, NY 10075", "Upper East Side", 40.7774, -73.9637, "art"),
    "societyillustrators.org": ("Society of Illustrators", "128 E 63rd St, New York, NY 10065", "Upper East Side", 40.7648, -73.9645, "art"),
    "explorers.org": ("The Explorers Club", "46 E 70th St, New York, NY 10021", "Upper East Side", 40.7703, -73.9653, "community"),
    "comedyvillage.com": ("Comedy Village", "352 W 44th St, New York, NY", "Hell's Kitchen", 40.7593, -73.9905, "comedy"),
    "movingimage.org": ("Museum of the Moving Image", "36-01 35th Ave, Queens, NY", "Astoria", 40.7563, -73.9239, "film"),
    "queensbotanical.org": ("Queens Botanical Garden", "43-50 Main St, Queens, NY", "Flushing", 40.7510, -73.8290, "outdoors"),
    "queensfarm.org": ("Queens County Farm Museum", "73-50 Little Neck Pkwy, Queens, NY", "Floral Park / Glen Oaks", 40.7478, -73.7244, "outdoors"),
    "louisarmstronghouse.org": ("Louis Armstrong House Museum", "34-56 107th St, Queens, NY", "Corona", 40.7556, -73.8614, "music"),
    "oberon.nyc": ("Oberon", "196 N 10th St, Brooklyn, NY 11211", "Williamsburg", 40.7185, -73.9562, "clubbing"),
    "rwnewyork.com": ("Resorts World New York City", "110-00 Rockaway Blvd, Jamaica, NY 11420", "South Ozone Park", 40.6725, -73.8318, "music"),
    "vancortlandt.org": ("Van Cortlandt Park", "80 Van Cortlandt Park South, Bronx, NY 10463", "Riverdale / Kingsbridge", 40.8972, -73.8861, "outdoors"),
    "forttryonparktrust.org": ("Fort Tryon Park", "Margaret Corbin Circle, New York, NY 10040", "Washington Heights", 40.8626, -73.9313, "outdoors"),
    "randallsisland.org": ("Randall's Island Park", "20 Randall's Island Park, New York, NY 10035", "Randall's Island", 40.7932, -73.9213, "outdoors"),
}


def _tribe_item_tz(item):
    """The event's own IANA timezone from a Tribe API item, or None.

    UTC / bare offsets are skipped: a site left on WordPress's UTC default still types
    local wall-clock times, so its start_date is local and its utc_start_date is wrong."""
    name = str(item.get("timezone") or "").strip()
    if "/" not in name or name.startswith("Etc/") or name.upper().startswith("UTC"):
        return None
    try:
        return ZoneInfo(name)
    except Exception:
        return None


def _tribe_item_dt(item, field, fallback_tz):
    """Parse a Tribe item's start/end into an aware datetime in the event's local zone.

    Prefers utc_<field> when the item names a real timezone; otherwise the naive <field>
    is read as wall-clock time in that zone, or in fallback_tz (Eastern for NYC feeds)."""
    item_tz = _tribe_item_tz(item)
    local_tz = item_tz or fallback_tz
    utc_str = item.get(f"utc_{field}") or ""
    if item_tz and utc_str:
        try:
            return datetime.strptime(utc_str[:19], "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=timezone.utc).astimezone(local_tz)
        except ValueError:
            pass
    raw = item.get(field) or ""
    return datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=local_tz)


# Neighbourhood calendars (business improvement districts) that list other venues' events with no
# venue record, naming the venue in the title instead: "The Jazz Gallery: Hannah Marks".
_TRIBE_TITLE_VENUE_HOSTS = ("flatironnomad.nyc",)


def _venue_from_title_prefix(title):
    """'The Jazz Gallery: Hannah Marks' -> ('The Jazz Gallery', 'Hannah Marks'). None when the part
    before the colon reads as a title rather than a place ("New Year's Eve at The Maze: ...")."""
    m = re.match(r"^\s*([^:|]{3,60}?)\s*:\s+(\S.*)$", title or "")
    if not m:
        return None
    venue, rest = m.group(1).strip(), m.group(2).strip()
    # A producer ("Living Room Production's: Twelfth Night") is not a place.
    if len(venue.split()) > 7 or re.search(r"(?i)\bat\b|\beve\b|\bpresents?\b|\bday\b|['\u2019]s$", venue):
        return None
    return venue, rest


_TITLE_AT_VENUE_RE = re.compile(r"\bat\s+([A-Z][^:|—–]{2,50}?)(?=\s*(?:[:|—–]|$))")


def _venue_from_title_or_at(title):
    """Extract (venue, clean_title) from a BID title that names the venue either as a prefix
    ('The Jazz Gallery: Hannah Marks') or after 'at' ('New Year's Eve at The Maze: ...',
    'A Midnight Affair | New Year's Eve at ZOI Mediterranean NoMad')."""
    split = _venue_from_title_prefix(title)
    if split:
        return split
    m = _TITLE_AT_VENUE_RE.search(title or "")
    if m:
        venue = m.group(1).strip(" .,-")
        if 2 <= len(venue) <= 50 and len(venue.split()) <= 7 \
                and not re.search(r"(?i)\b(home|night|noon|midnight|pm|am)\b", venue):
            return venue, title
    return None


def drop_overlapping_shifted_ends(events, tz=EASTERN):
    """Strip bogus multi-day 'end' timestamps from recurring Tribe/calendar events whose series
    duration leaked onto every occurrence (e.g. bxtimes 'Free Balance & Fall-Risk Screenings'
    emitted Dec 9->13 and Dec 10->14; peoplesforum classes emitted Dec 15->Feb 1 and Dec 22->Feb 8).
    Separate non-overlapping weekend runs (Dec 11-13 and Dec 18-20) are left alone."""
    groups = {}
    for ev in events:
        raw_s, raw_e = ev.get("date"), ev.get("end")
        if not raw_s or not raw_e or not isinstance(raw_s, str) or not isinstance(raw_e, str):
            continue
        try:
            sd = datetime.fromisoformat(raw_s.replace("Z", "+00:00"))
            ed = datetime.fromisoformat(raw_e.replace("Z", "+00:00"))
            sd = (sd if sd.tzinfo else sd.replace(tzinfo=tz)).astimezone(tz)
            ed = (ed if ed.tzinfo else ed.replace(tzinfo=tz)).astimezone(tz)
        except ValueError:
            continue
        if ed - sd < timedelta(hours=16) or ed.date() <= sd.date():
            continue
        key = ((ev.get("name") or "").strip().lower(), (ev.get("venue") or "").strip().lower())
        groups.setdefault(key, []).append((sd.date(), ed.date(), ev))

    for items in groups.values():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: (x[0], x[1]))
        has_overlapping_shift = any(
            items[i + 1][0] <= items[i][1] and items[i + 1][1] > items[i][1]
            for i in range(len(items) - 1)
        )
        if has_overlapping_shift:
            for _, _, ev in items:
                ev.pop("end", None)
    return events


def scrape_tribe_events_api(url, ua, only_nyc=False, max_pages=4, tz=None, add_start_date=True):
    """Scrape WordPress Tribe Events v1 REST API endpoints (/wp-json/tribe/events/v1/events).

    only_nyc: multi-city chains (e.g. Sid Gold's) -- keep events whose venue address is in NYC.
    tz: the feed's home timezone (default Eastern), used when an item names none of its own."""
    events = []
    seen = set()
    feed_tz = tz or EASTERN
    now_et = datetime.now(feed_tz)
    req_url = url
    if add_start_date and "start_date=" not in req_url:
        sep = "&" if "?" in req_url else "?"
        req_url = f"{req_url}{sep}start_date={now_et.strftime('%Y-%m-%d')}"

    # Unknown domains take venue/address from each event's own venue record (the old
    # "Queens Cultural Center" fallback mislabeled Brooklyn and Staten Island sources).
    default_vname = None
    default_addr = None
    default_hood = None
    default_lat = None
    default_lng = None
    default_cat = "community"
    for dom, meta in _TRIBE_VENUE_DEFAULTS.items():
        if dom in url:
            default_vname, default_addr, default_hood, default_lat, default_lng, default_cat = meta
            break

    try:
        raw_events = []
        for _page in range(max_pages):  # the API caps per_page at 50; follow next_rest_url for busy calendars
            resp = _SESSION.get(req_url, headers={"User-Agent": ua}, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                break
            raw_events.extend(data.get("events") or [])
            req_url = data.get("next_rest_url")
            if not req_url:
                break
        for item in raw_events:
            raw_title = item.get("title") or ""
            title = BeautifulSoup(html.unescape(raw_title), "html.parser").get_text(" ", strip=True)
            title = re.sub(r"\s*\(in (NYC|LA|New York)\)\s*$", "", title)  # Comedy Bureau suffixes
            if not title or is_placeholder_or_closed_event(title):
                continue

            if not (item.get("start_date") or ""):
                continue
            try:
                dt = _tribe_item_dt(item, "start_date", feed_tz)
            except Exception:
                continue
            if dt.hour == 0 and dt.minute == 0:
                # "All day" listings often give the real time in the text (Zinc Bar: "Showtimes: 7:00 PM")
                found = time_from_text(f"{title} {item.get('description') or ''}")
                if found:
                    dt = dt.replace(hour=found[0], minute=found[1])

            key = (title.lower(), dt.strftime("%Y-%m-%d %H:%M"))
            if key in seen:
                continue
            seen.add(key)

            ev_url = (item.get("url") or url).strip()
            cost = BeautifulSoup(html.unescape(str(item.get("cost") or "")), "html.parser").get_text(" ", strip=True)
            if cost.lower() in ("free", "$0", "0", "$0.00"):  # "Free with admission" stays as written
                price = "Free"
            else:
                price = cost or None

            desc_raw = item.get("excerpt") or item.get("description") or ""
            desc = clean_description(desc_raw)
            full_desc = BeautifulSoup(
                html.unescape(f"{item.get('excerpt') or ''} {item.get('description') or ''}"),
                "html.parser",
            ).get_text(" ", strip=True)
            if price in ("Free", None):
                paid = admission_price(full_desc)
                if paid:
                    price = paid
                elif price == "Free":
                    if re.search(r"\b(?:free\s+with|included\s+with|price\s+of)\s+(?:paid\s+|general\s+|museum\s+)?admission\b", full_desc, re.I):
                        price = "With museum admission"
                    elif re.search(r"\b(?:members?[- ]only|member[- ]exclusive|free\s+(?:for|to)\s+members)\b", f"{title} {full_desc}", re.I):
                        price = None

            v_obj = item.get("venue") if isinstance(item.get("venue"), dict) else {}
            v_name = default_vname
            ev_addr, ev_lat, ev_lng = default_addr, default_lat, default_lng
            if not v_obj.get("venue") and any(dom in url for dom in _TRIBE_TITLE_VENUE_HOSTS):
                split = _venue_from_title_or_at(title)
                if split:
                    v_name, title = split
            if v_obj.get("venue"):
                cand_v = BeautifulSoup(html.unescape(v_obj["venue"]), "html.parser").get_text(" ", strip=True)
                if cand_v.lower() == "unnamed venue":
                    # The plugin's placeholder record: the calendar doesn't say where (United Irish
                    # Cultural Center's off-site talks and Zoom meetings). A one-venue feed keeps its
                    # own venue; otherwise there is no place to show.
                    if not default_vname:
                        continue
                    cand_v = ""
                if not default_vname:
                    v_name = cand_v or None
                elif cand_v and re.sub(r"\W", "", default_vname.lower()) not in re.sub(r"\W", "", cand_v.lower()) \
                        and cand_v.lower() not in ("various", "online", "tbd", "tba"):
                    v_name = f"{default_vname} ({cand_v})"
            if not default_addr and v_obj.get("address"):
                tail = " ".join(x for x in (v_obj.get("stateprovince") or v_obj.get("state") or "NY", v_obj.get("zip") or "") if x)
                ev_addr = ", ".join(x for x in (html.unescape(v_obj["address"]).strip(), v_obj.get("city") or "", tail) if x)
            if default_lat is None:
                try:
                    ev_lat, ev_lng = float(v_obj["geo_lat"]), float(v_obj["geo_lng"])
                except (KeyError, TypeError, ValueError):
                    ev_lat = ev_lng = None

            ev_dict = {
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": ev_url,
                "venue": v_name,
                "price": price,
                "category": guess_category(f"{title} {desc}", default_cat, venue=v_name or default_vname),
                "description": desc,
            }
            if only_nyc and not re.search(r"\b(New York|Brooklyn|Queens|Bronx|Staten Island|NY 1[01]\d{3})\b", f"{ev_addr or ''} {v_name or ''}"):
                continue
            try:
                end_dt = _tribe_item_dt(item, "end_date", feed_tz)
                if end_dt > dt:
                    ev_dict["end"] = end_dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
            if ev_addr:
                ev_dict["address"] = ev_addr
            if default_hood:
                ev_dict["neighborhood"] = default_hood
            if ev_lat is not None and ev_lng is not None:
                ev_dict["lat"] = ev_lat
                ev_dict["lng"] = ev_lng
            events.append(ev_dict)
        drop_overlapping_shifted_ends(events, tz=feed_tz)
    except Exception as e:
        print(f"Error scraping Tribe Events API ({url}): {e}")
    return events


def scrape_queens_theatre(url, ua):
    """Scrape Queens Theatre in Flushing Meadows Corona Park (https://queenstheatre.org/events/)."""
    events = []
    seen = set()
    now_et = datetime.now(EASTERN)

    def _parse_qt_dt(date_text, time_text):
        # e.g. date_text="Thu Oct  29" or "Oct 29", time_text="8:00 PM"
        m_d = re.search(r"([A-Za-z]{3})\s+(\d{1,2})", date_text or "")
        if not m_d:
            return None
        mon_str, day_str = m_d.group(1), m_d.group(2)
        hour, minute = 19, 30
        m_t = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)", time_text or "", re.I)
        if m_t:
            hour = int(m_t.group(1))
            minute = int(m_t.group(2))
            ampm = m_t.group(3).upper()
            if ampm == "PM" and hour != 12:
                hour += 12
            elif ampm == "AM" and hour == 12:
                hour = 0
        try:
            cand = datetime.strptime(f"{now_et.year} {mon_str} {int(day_str)}", "%Y %b %d")
            if cand.date() < (now_et.date() - timedelta(days=30)):
                cand = datetime.strptime(f"{now_et.year + 1} {mon_str} {int(day_str)}", "%Y %b %d")
            return datetime(cand.year, cand.month, cand.day, hour, minute, tzinfo=EASTERN)
        except Exception:
            return None

    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for wrapper in soup.select(".listItemWrapper"):
            a_desc = wrapper.select_one("a.desc")
            if not a_desc:
                continue
            t_el = a_desc.select_one("h3.title")
            if not t_el:
                continue
            title = t_el.get_text(" ", strip=True)
            if not title or is_placeholder_or_closed_event(title):
                continue

            sub_el = a_desc.select_one(".subtitle")
            subtitle = sub_el.get_text(" ", strip=True) if sub_el else ""
            href = a_desc.get("href") or "/events/"
            ev_url = urljoin("https://queenstheatre.org", href)

            genres = " ".join(g.get_text(" ", strip=True) for g in wrapper.select(".genres__link"))
            cat = guess_category(f"{title} {subtitle} {genres}", "theater")

            # Check if multi-date subshows exist via button[aria-controls]
            btn = wrapper.select_one("button[aria-controls]")
            sub_id = btn.get("aria-controls") if btn else None
            sub_container = soup.find(id=sub_id) if sub_id else None
            sub_items = sub_container.select("li.subshow") if sub_container else []

            dt_list = []
            if sub_items:
                for sub in sub_items:
                    d_el = sub.select_one(".date .start")
                    tm_el = sub.select_one(".time .start")
                    dt_val = _parse_qt_dt(
                        d_el.get_text(" ", strip=True) if d_el else "",
                        tm_el.get_text(" ", strip=True) if tm_el else "",
                    )
                    if dt_val:
                        dt_list.append(dt_val)
            if not dt_list:
                d_el = a_desc.select_one(".top-date .start")
                tm_el = a_desc.select_one(".top-date .time")
                dt_val = _parse_qt_dt(
                    d_el.get_text(" ", strip=True) if d_el else "",
                    tm_el.get_text(" ", strip=True) if tm_el else "",
                )
                if dt_val:
                    dt_list.append(dt_val)

            for dt in dt_list:
                key = (title.lower(), dt.strftime("%Y-%m-%d %H:%M"))
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": ev_url,
                    "venue": "Queens Theatre",
                    "price": None,
                    "category": cat,
                    "description": subtitle,
                    "lat": 40.7443,
                    "lng": -73.8444,
                    "address": "14 United Nations Ave S, Flushing Meadows Corona Park, Queens, NY",
                    "neighborhood": "Flushing Meadows",
                })
    except Exception as e:
        print(f"Error scraping Queens Theatre: {e}")
    return events


def scrape_brooklyn_brainery(url, ua):
    """Scrape in-person community classes and workshops from Brooklyn Brainery (Prospect Heights, Brooklyn)."""
    events = []
    seen = set()
    ny_tz = ZoneInfo("America/New_York")
    now = datetime.now(ny_tz)
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for info in soup.select("div.course-info"):
            h3 = info.find("h3")
            p = info.find("p")
            if not h3 or not p:
                continue
            a = h3.find("a", href=True)
            if not a:
                continue
            title = (a.get_text(" ", strip=True) or "").strip()
            href = a["href"]
            if not title or "online" in title.lower() or "-online" in href.lower():
                continue

            dt_text = p.get_text(" ", strip=True)
            m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)", dt_text, re.I)
            if not m:
                continue
            mon_str, day_str, hr_str, min_str, ampm = m.groups()
            try:
                mon_num = datetime.strptime(mon_str[:3], "%b").month
            except ValueError:
                continue
            hr = int(hr_str)
            mn = int(min_str or 0)
            if ampm.lower() == "pm" and hr != 12:
                hr += 12
            elif ampm.lower() == "am" and hr == 12:
                hr = 0
            yr = now.year
            try:
                dt = datetime(yr, mon_num, int(day_str), hr, mn, tzinfo=ny_tz)
                if (now - dt).days > 60:
                    dt = datetime(yr + 1, mon_num, int(day_str), hr, mn, tzinfo=ny_tz)
            except ValueError:
                continue
            if dt < now:
                continue

            iso_dt = dt.astimezone(timezone.utc).isoformat()
            key = (title.lower(), iso_dt[:10])
            if key in seen:
                continue
            seen.add(key)

            ev_url = href if href.startswith("http") else f"https://brooklynbrainery.com{href}"
            events.append({
                "name": title,
                "date": iso_dt,
                "url": ev_url,
                "venue": "Brooklyn Brainery",
                "address": "190 Underhill Ave, Brooklyn, NY 11238",
                "neighborhood": "Prospect Heights",
                "lat": 40.6761,
                "lng": -73.9652,
                "price": None,
                "category": "community",
            })
    except Exception as e:
        print(f"Error scraping Brooklyn Brainery: {e}")
    return events


# --- Curated Recurring NYC Events ---
# --- Generic feed engines (ported from Boston events + new high-yield NYC aggregators) ---

def _local_iso_to_utc(raw, tz=EASTERN, assume_local_tz=False):
    """Parse an ISO timestamp; naive values are the venue's local wall-clock time.
    When assume_local_tz=True, a +00:00/Z offset is treated as a misconfigured local timestamp."""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        # Some sites write a 12-hour clock after the T: "2026-11-20T7:00 PM" (Muse Paintbar)
        m = re.match(r"^\s*(\d{4}-\d{2}-\d{2})T(\d{1,2}):(\d{2})\s*([AP])\.?M\.?\s*$", str(raw), re.I)
        if not m:
            return None
        hour = int(m.group(2)) % 12 + (12 if m.group(4).upper() == "P" else 0)
        try:
            dt = datetime.fromisoformat(f"{m.group(1)}T{hour:02d}:{m.group(3)}")
        except ValueError:
            return None
    if dt.tzinfo is None or (assume_local_tz and dt.utcoffset() == timedelta(0)):
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def _jsonld_address(loc):
    """Flatten a schema.org Place address into 'street, locality, region zip'."""
    if not isinstance(loc, dict):
        return ""
    addr = loc.get("address")
    if isinstance(addr, str):
        return addr.strip()
    if not isinstance(addr, dict):
        return ""
    street = (addr.get("streetAddress") or "").strip()
    city = (addr.get("addressLocality") or "").strip()
    region = (addr.get("addressRegion") or "").strip()
    postal = (addr.get("postalCode") or "").strip()
    tail = " ".join(p for p in (region, postal) if p)
    return ", ".join(p for p in (street, city, tail) if p)


def _extract_jsonld_events(soup, base_url=None):
    """Walk JSON-LD blocks and yield schema.org Event dicts (handles ItemList/@graph wrappers
    and Event subtypes like MusicEvent, ComedyEvent, TheaterEvent)."""
    for block in soup.find_all("script", type="application/ld+json"):
        raw = block.get_text() or ""
        try:
            d = json.loads(raw.strip(), strict=False)
        except Exception:
            continue
        stack = [d]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type")
                types = t if isinstance(t, list) else [t]
                if any(isinstance(x, str) and x.endswith("Event") for x in types) and node.get("startDate"):
                    yield node
                    continue
                for v in node.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)


_BOROUGH_ONLY_VENUES = {"manhattan", "brooklyn", "queens", "bronx", "the bronx", "staten island"}
_TITLE_AT_PLACE_RE = re.compile(r"\bat\s+([^|–—•]{3,80})$", re.I)


def _jsonld_event_to_entry(ev, base_url=None, assume_local_tz=False):
    dt = _local_iso_to_utc(ev.get("startDate"), assume_local_tz=assume_local_tz)
    if dt is None:
        return None
    mode = str(ev.get("eventAttendanceMode") or "").lower()
    loc = ev.get("location") or {}
    if isinstance(loc, list):
        loc = next((x for x in loc if isinstance(x, dict) and x.get("@type") != "VirtualLocation"), {})
    if "online" in mode and "mixed" not in mode:
        return None
    if isinstance(loc, dict) and loc.get("@type") == "VirtualLocation":
        return None
    status = str(ev.get("eventStatus") or "").lower()
    if "cancelled" in status or "canceled" in status:
        return None
    venue = (loc.get("name") if isinstance(loc, dict) else None) or None
    offers = ev.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    url = ev.get("url") or (offers.get("url") if isinstance(offers, dict) else None) or base_url
    if url and base_url:
        url = urljoin(base_url, url)
    price = None
    if isinstance(offers, dict):
        def _num(x):
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        lo, hi = _num(offers.get("lowPrice") if offers.get("lowPrice") is not None else offers.get("price")), _num(offers.get("highPrice"))
        if lo == 0 and not hi:
            price = "Free"
        elif lo or hi:
            price = _format_price_range(lo or None, hi, offers.get("priceCurrency") or "USD")
    entry = {
        "name": html.unescape(str(ev.get("name") or "")).strip(),
        "date": dt.isoformat(),
        "url": url,
        "venue": html.unescape(venue).strip() if venue else None,
        "price": price,
    }
    if entry["venue"] and entry["venue"].lower() in _BOROUGH_ONLY_VENUES:
        m_place = _TITLE_AT_PLACE_RE.search(entry["name"])
        if m_place:
            place = m_place.group(1).strip(" .,-")
            if place and place.lower() not in _BOROUGH_ONLY_VENUES:
                entry["borough"] = entry["venue"].lower().replace("the ", "")
                entry["venue"] = place
    address = _jsonld_address(loc)
    if address:
        entry["address"] = address
    geo = loc.get("geo") if isinstance(loc, dict) else None
    if isinstance(geo, dict):
        try:
            entry["lat"], entry["lng"] = float(geo["latitude"]), float(geo["longitude"])
        except (KeyError, TypeError, ValueError):
            pass
    end = _local_iso_to_utc(ev.get("endDate"), assume_local_tz=assume_local_tz)
    if end is not None and end > dt:
        entry["end"] = end.isoformat()  # lets a multi-day festival show on each day it runs
    desc = ev.get("description")
    if isinstance(desc, str) and desc.strip():
        entry["description"] = clean_description(html.unescape(desc[:600]))
        if entry["price"] == "Free":
            paid = admission_price(entry["description"])
            if paid:
                entry["price"] = paid
    img_url = _extract_image_url(ev.get("image"))
    if img_url:
        entry["image"] = img_url
    return entry


_TEXT_TIME_RE = re.compile(
    r"(?:showtimes?|shows?|starts?(?:ing)?|begins?|doors?|\bat\b|\bfrom\b|@)\W{0,4}(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", re.I)


def time_from_text(text):
    """(hour, minute) of the first stated start time ("Showtimes: 7:00 PM", "every Friday at
    6:00pm"), or None. For feeds that publish a date but put the time in prose."""
    plain = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    m = _TEXT_TIME_RE.search(plain)
    if not m:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    minute = int(m.group(2) or 0)
    return (hour, minute) if int(m.group(1)) in range(1, 13) and minute < 60 else None


def _title_key(title):
    return re.sub(r"[^a-z0-9]+", "", html.unescape(title or "").lower())


def _allevents_id(url):
    m = re.search(r"/(\d{9,})(?:[/?#]|$)", url or "")
    return m.group(1) if m else None


_ALLEVENTS_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_ALLEVENTS_CARD_RE = re.compile(r"(\d{1,2}) ([A-Za-z]{3})(?:, \d{4})?\s*[-•]\s*(\d{1,2}):(\d{2})\s*([AP]M)")


def _allevents_card_times(soup):
    """AllEvents' JSON-LD has dates only, but its cards print the time ("Fri, 06 Nov • 07:30 PM").
    Returns {event id or title key: ((month, day), (hour, minute))}; 12:00 AM means "not set"."""
    out = {}
    for el in soup.select("div.date, div.event-date-v3"):
        m = _ALLEVENTS_CARD_RE.search(el.get_text(" ", strip=True))
        if not m or m.group(2).lower() not in _ALLEVENTS_MONTHS:
            continue
        hour = int(m.group(3)) % 12 + (12 if m.group(5) == "PM" else 0)
        if hour == 0 and m.group(4) == "00":
            continue
        when = ((_ALLEVENTS_MONTHS[m.group(2).lower()], int(m.group(1))), (hour, int(m.group(4))))
        card = el
        for _ in range(6):
            card = card.parent
            if card is None:
                break
            title_el = card.select_one(".title a[href], h3.event-title-v3")
            if title_el:
                out[_title_key(title_el.get_text(" ", strip=True))] = when
                eid = _allevents_id(title_el.get("href"))
                if eid:
                    out[eid] = when
                break
    return out


def scrape_jsonld(url, ua, venue_prefix=None, address_fallback=None, venue=None, address=None, assume_local_tz=False, drop_zero_price=False):
    """Generic schema.org JSON-LD Event scraper for any page that embeds Events.

    venue_prefix / address_fallback: for campuses whose JSON-LD names only the room
    ("Stage One", address "NY") -> "Wagner College (Stage One)" at the campus address.
    venue / address: one-location pages whose JSON-LD names a neighborhood, not the place
    ("NYC - Tribeca", "New York  NY").
    assume_local_tz: treat +00:00/Z offsets as misconfigured local Eastern wall-clock times."""
    soup = fetch_soup(url, ua)
    events = []
    seen = {}
    now = datetime.now(timezone.utc)
    card_times = _allevents_card_times(soup) if "allevents.in" in url else {}
    for ev in _extract_jsonld_events(soup, url):
        entry = _jsonld_event_to_entry(ev, url, assume_local_tz=assume_local_tz)
        if not entry or not entry.get("name"):
            continue
        local = datetime.fromisoformat(entry["date"]).astimezone(EASTERN)
        if local.hour == 0 and local.minute == 0:
            # Date-only feed: take the time from the listing card or the text if there is one.
            hit = (card_times.get(_allevents_id(entry.get("url"))) or card_times.get(_title_key(entry["name"]))
                   if card_times else None)
            found = hit[1] if hit and hit[0] == (local.month, local.day) else None
            found = found or time_from_text(f"{entry['name']} {ev.get('description') or ''}")
            if found:
                local = local.replace(hour=found[0], minute=found[1])
                entry["date"] = local.astimezone(timezone.utc).isoformat()
            else:
                entry["time_unknown"] = True
                if local.date() == now.astimezone(EASTERN).date():
                    entry.setdefault("_keep_today", True)
        if entry["date"] < now.isoformat() and not entry.pop("_keep_today", False):
            continue
        if venue_prefix:
            v = entry.get("venue")
            entry["venue"] = f"{venue_prefix} ({v})" if v and venue_prefix.lower() not in v.lower() else (v or venue_prefix)
        if address_fallback and len(entry.get("address") or "") < 12:
            entry["address"] = address_fallback
        if venue:
            entry["venue"] = venue
        if address:
            entry["address"] = address
        if drop_zero_price and entry.get("price") == "Free":
            entry["price"] = None
        key = (entry["name"].lower(), entry["date"])
        if key in seen:
            _widen_price(seen[key], entry.get("price"))
            continue
        seen[key] = entry
        events.append(entry)
    return events


def _widen_price(entry, other):
    """One show listed once per ticket tier (VIP $55 / table $45 / rail $35): show the range."""
    prices = [str(p or "").strip() for p in (entry.get("price"), other)]
    if all(re.fullmatch(r"\$\d+(?:\.\d+)?(?:\s*[-–]\s*\$?\d+(?:\.\d+)?)?", p) for p in prices):
        amounts = [float(x) for p in prices for x in re.findall(r"\d+(?:\.\d+)?", p)]
        lo, hi = min(amounts), max(amounts)
        entry["price"] = _format_price_range(lo, hi if hi > lo else None)


def scrape_jsonld_crawl(url, ua, link_re=r"^/shows/[^/?#]+$", max_pages=150, venue=None, address=None):
    """Crawl a listing page's detail links and read the schema.org Event JSON-LD on each.

    For sites whose listing is client-rendered but whose per-show pages are server-rendered
    (e.g. West Side Comedy Club's Punchup-powered Nuxt site). venue / address: as scrape_jsonld."""
    soup = fetch_soup(url, ua)
    pat = re.compile(link_re)
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].split("#")[0]
        path = urlparse(urljoin(url, href)).path if href.startswith("http") else href
        if pat.search(path):
            full = urljoin(url, href)
            if full not in links:
                links.append(full)
    links = links[:max_pages]

    def _one(link):
        try:
            return scrape_jsonld(link, ua, venue=venue, address=address)
        except Exception:
            return []

    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=8) as ex:
        for batch in ex.map(_one, links):
            for e in batch:
                key = (e["name"].lower(), e["date"])
                if key not in seen:
                    seen.add(key)
                    events.append(e)
    return events


JUILLIARD_ADDRESS = "60 Lincoln Center Plaza, New York, NY 10023"
_JUILLIARD_ELSEWHERE = (  # performances the calendar lists off campus: (name needle, venue, address)
    ("saint thomas church", "Saint Thomas Church", "1 W 53rd St, New York, NY 10019"),
)


def scrape_juilliard(url, ua, pages=3):
    """Juilliard's public performance calendar: recitals, chamber music, orchestras, Rush Hour shows.

    The listing is server-rendered (20 a page, ?page=N) and each event page carries MusicEvent
    JSON-LD without a location, so venue and address are set here; the listing's filter query is
    stripped from links. Most of these are free; prices aren't on the JSON-LD, so none is guessed."""
    events, seen = [], set()
    for n in range(pages):
        page_url = url if n == 0 else f"{url}?page={n}"
        try:
            batch = scrape_jsonld_crawl(page_url, ua, link_re=r"^(https://www\.juilliard\.edu)?/event/\d+/",
                                        max_pages=25, venue="The Juilliard School", address=JUILLIARD_ADDRESS)
        except Exception:
            if n == 0:
                raise
            break
        new = 0
        for e in batch:
            e["url"] = (e.get("url") or "").split("?")[0]
            key = (e["url"], e.get("date"))
            if key in seen:
                continue
            seen.add(key)
            low = (e.get("name") or "").lower()
            for needle, venue, address in _JUILLIARD_ELSEWHERE:
                if needle in low:
                    e["venue"], e["address"] = venue, address
            events.append(e)
            new += 1
        if not new:
            break
        time.sleep(1)
    return events


def scrape_venuepilot(url, ua, account_id=None, tz=None):
    """VenuePilot's public widget GraphQL feed (the calendar widget clubs embed on their sites).

    `url` is the club's own site; the account id comes from its `venuepilotSettings.accountIds`."""
    if account_id is None:
        status, text = fetch_text(url, headers={"User-Agent": ua})
        m = re.search(r"accountIds\s*:\s*\[\s*(\d+)", text)
        if not m:
            return []
        account_id = int(m.group(1))
    tz = tz or EASTERN
    today = datetime.now(tz).date().isoformat()
    query = (
        "query($ids:[Int!],$start:String){ paginatedEvents(arguments:{accountIds:$ids, startDate:$start, limit:500})"
        " { collection { id name date startTime status ticketsUrl description"
        " venue { name street1 city state postal } } } }"
    )
    resp = _SESSION.post(
        "https://www.venuepilot.co/graphql",
        json={"query": query, "variables": {"ids": [account_id], "start": today}},
        headers={"User-Agent": ua, "Content-Type": "application/json"},
        timeout=20,
    )
    resp.raise_for_status()
    rows = (((resp.json() or {}).get("data") or {}).get("paginatedEvents") or {}).get("collection") or []
    now = datetime.now(timezone.utc)
    events = []
    for r in rows:
        if not r.get("name") or not r.get("date"):
            continue
        if str(r.get("status") or "").lower() in ("cancelled", "canceled", "postponed"):
            continue
        dt = _local_iso_to_utc(f"{r['date']}T{r.get('startTime') or '20:00:00'}", tz)
        if dt is None or dt < now:
            continue
        venue = r.get("venue") or {}
        entry = {
            "name": html.unescape(r["name"]).strip(),
            "date": dt.isoformat(),
            "url": r.get("ticketsUrl") or url,
            "venue": (venue.get("name") or "").strip() or None,
            "price": None,
        }
        street = (venue.get("street1") or "").strip()
        if street:
            tail = " ".join(str(x) for x in (venue.get("state"), venue.get("postal")) if x)
            entry["address"] = ", ".join(p for p in (street, venue.get("city") or "", tail) if p)
        desc = r.get("description")
        if desc:
            text_desc = BeautifulSoup(desc, "html.parser").get_text(" ", strip=True)
            if text_desc:
                entry["description"] = clean_description(text_desc[:600])
        events.append(entry)
    return events


def _next_months(n=2):
    """(year, month) for this month and the following n-1 months, Eastern time."""
    d = datetime.now(EASTERN)
    y, m = d.year, d.month
    out = []
    for _ in range(n):
        out.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def _show_clock(text, default=(20, 0)):
    """'7:30pm' / '9 PM' / '6:00pm - $10' -> (hour, minute)."""
    m = re.search(r"(\d{1,2})(?::(\d\d))?\s*([ap])\.?m", text or "", re.I)
    if not m:
        return default
    return int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2) or 0)


def _fetch_many(urls, fn, workers=6):
    """Run fn(url) over urls in parallel, skipping failures."""
    def _one(u):
        try:
            return fn(u) or []
        except Exception as e:
            print(f"  fetch failed {u}: {e}")
            return []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return [e for batch in ex.map(_one, urls) for e in batch]


def _dedupe_future(events, grace_hours=3):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=grace_hours)).isoformat()
    seen, out = set(), []
    for e in sorted(events, key=lambda x: x["date"]):
        key = (e["name"].lower(), e["date"])
        if e["date"] < cutoff or key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def scrape_jsonld_paged(url, ua, pages=4, param="page"):
    """JSON-LD listing paged with ?page=N (AllEvents category pages); stops at the first page
    that adds nothing new."""
    events, seen = [], set()
    sep = "&" if "?" in url else "?"
    for n in range(1, pages + 1):
        target = url if n == 1 else f"{url}{sep}{param}={n}"
        try:
            batch = scrape_jsonld(target, ua)
        except Exception:
            if n == 1:
                raise
            break
        fresh = [e for e in batch if (e["name"].lower(), e["date"]) not in seen]
        if not fresh:
            break
        for e in fresh:
            seen.add((e["name"].lower(), e["date"]))
        events.extend(fresh)
    return events


# AllEvents' topic pages, read as ONE source. They used to be 33 separate feeds, each stamping
# its topic on every listing; now the topic is only a fallback for titles that say nothing.
ALLEVENTS_CATEGORY_PAGES = (
    ("new%20york/music", "music"), ("new%20york/comedy", "comedy"), ("new%20york/parties", "clubbing"),
    ("new%20york/kids", "family"), ("new%20york/family", "family"), ("new%20york/sports", "sports"),
    ("new%20york/fitness", "sports"), ("new%20york/workshops", "community"), ("new%20york/dance", "dance"),
    ("new%20york/art", "art"), ("new%20york/theatre", "theater"), ("new%20york/food-drinks", "food"),
    ("new%20york/festivals", "community"), ("new%20york/health-wellness", "community"), ("new%20york/yoga", "sports"),
    ("new%20york/dating", "community"), ("new%20york/lgbt", "community"), ("new%20york/free", "community"),
    ("new%20york/performances", "theater"), ("new%20york/exhibitions", "art"), ("new%20york/meetups", "community"),
    ("new%20york/community", "community"), ("new%20york/spirituality", "community"), ("new%20york/books", "books"),
    ("new%20york/film", "film"), ("new%20york/gaming", "gaming"), ("new%20york/classes", "community"),
    ("brooklyn/kids", "community"), ("brooklyn/family", "community"), ("queens/kids", "community"),
    ("queens/family", "community"), ("staten%20island/family", "community"), ("bronx/family", "community"),
)


def scrape_allevents_categories(url, ua, pages=4, category_pages=ALLEVENTS_CATEGORY_PAGES):
    """Every AllEvents topic page for NYC as one feed, each listing once. A page that fails or
    times out is skipped; if AllEvents refuses us the pages read so far are kept."""
    base = (url or "https://allevents.in").rstrip("/")
    events, seen, failed = [], set(), 0
    for path, topic in category_pages:
        try:
            batch = scrape_jsonld_paged(f"{base}/{path}", ua, pages=pages)
        except SiteRefused:
            break
        except Exception:
            failed += 1
            continue
        for e in batch:
            key = e.get("url") or (e["name"].lower(), e["date"])
            if key in seen:
                continue
            seen.add(key)
            by_title = guess_category(e.get("name"), "community", venue=e.get("venue"))
            e["category"] = by_title if by_title != "community" else topic
            events.append(e)
    if not events and failed:
        raise RuntimeError(f"all {failed} AllEvents topic pages failed")
    return events


def scrape_jsonld_months(url, ua, months=2):
    """JSON-LD calendar paged by month at `<url>/YYYY-MM` (New York Comedy Club's /calendar).

    NYCC's JSON-LD reports its $0 military/student/Broadway-stub tier as the show's only Offer,
    so a $0 price there is not free admission and is dropped."""
    base = url.rstrip("/")
    urls = [base] + [f"{base}/{y}-{m:02d}" for (y, m) in _next_months(months)[1:]]
    events = _dedupe_future(_fetch_many(urls, lambda u: scrape_jsonld(u, ua), workers=3))
    for e in events:
        if e.get("price") == "Free":
            e["price"] = None
    return events


_MAGNET_ADDRESS = "254 W 29th St, New York, NY 10001"


def scrape_magnet_theater(url, ua, months=2):
    """Magnet Theater month grid (/calendar/month/?date=YYYY-MM-01): day cells holding
    `.an-event` blocks with '7:30pm - $10' and a /show/<id> link."""
    base = url.split("?")[0]

    def _month(args):
        y, m = args
        soup = fetch_soup(f"{base}?date={y}-{m:02d}-01", ua)
        out = []
        for td in soup.find_all("td"):
            day_el = td.find("strong", class_="date")
            day_txt = day_el.get_text(strip=True) if day_el else ""
            if not day_txt.isdigit():
                continue
            for ev in td.select(".an-event"):
                a = ev.find("a", href=True)
                title_el = ev.select_one(".summary") or a
                if not a or not title_el:
                    continue
                name = title_el.get_text(" ", strip=True)
                t_el = ev.select_one(".time")
                t_txt = t_el.get_text(" ", strip=True) if t_el else ""
                hh, mm = _show_clock(t_txt)
                try:
                    local = datetime(y, m, int(day_txt), hh, mm, tzinfo=EASTERN)
                except ValueError:
                    continue
                guessed = not _has_clock(t_txt)
                pm = re.search(r"\$\s?(\d+(?:\.\d\d)?)", t_txt)
                price = None
                if pm:
                    price = "Free" if float(pm.group(1)) == 0 else f"${pm.group(1)}"
                elif mentions_free(t_txt):
                    price = "Free"
                out.append({
                    "name": name, "date": local.astimezone(timezone.utc).isoformat(),
                    "url": urljoin(base, a["href"]), "venue": "Magnet Theater",
                    "address": _MAGNET_ADDRESS, "price": price, "time_unknown": guessed,
                })
        return out

    events = []
    for ym in _next_months(months):
        try:
            events.extend(_month(ym))
        except Exception as e:
            print(f"  Magnet month {ym} failed: {e}")
    return _dedupe_future(events)


def scrape_pit_calendar(url, ua, months=2):
    """The PIT (People's Improv Theater) month calendar (/calendar/?month=November+2026).
    Day cells are `div.day` with id='day-<unix midnight ET>'; each `li.event` has a title,
    link, and one or more `.performance` rows with time and room."""
    base = url.split("?")[0]

    def _month(args):
        y, m = args
        label = datetime(y, m, 1).strftime("%B+%Y")
        soup = fetch_soup(f"{base}?month={label}", ua)
        out = []
        for day in soup.find_all("div", id=re.compile(r"^day-\d+$")):
            try:
                d = datetime.fromtimestamp(int(day["id"][4:]), EASTERN).date()
            except (ValueError, OSError):
                continue
            for li in day.select("li.event"):
                a = li.find("a", href=True)
                t_el = li.select_one(".event__title")
                if not a or not t_el:
                    continue
                name = t_el.get_text(" ", strip=True)
                for perf in li.select("li.performance") or [li]:
                    tm = perf.select_one(".action__time")
                    hh, mm = _show_clock(tm.get_text(" ", strip=True) if tm else "")
                    room_el = perf.select_one(".venue__title")
                    room = room_el.get_text(" ", strip=True) if room_el else "The PIT"
                    local = datetime(d.year, d.month, d.day, hh, mm, tzinfo=EASTERN)
                    out.append({
                        "name": name, "date": local.astimezone(timezone.utc).isoformat(),
                        "url": a["href"], "venue": room if "pit" in room.lower() else f"The PIT ({room})",
                        "address": "154 W 29th St, New York, NY 10001", "price": None,
                        "time_unknown": not _has_clock(tm.get_text(" ", strip=True) if tm else ""),
                    })
        return out

    events = []
    for ym in _next_months(months):
        try:
            events.extend(_month(ym))
        except Exception as e:
            print(f"  PIT month {ym} failed: {e}")
    return _dedupe_future(events)


_IMPROV_ROOMS = {"brooklyn": ("Brooklyn Improv", "64 N 9th St, Brooklyn, NY 11249")}
_IMPROV_CLOCK_RE = re.compile(r"\d{1,2}(?::\d\d)?\s*[ap]\.?m", re.I)


def _improv_show_starts(url, ua):
    """Every performance time on an Improv show page (its JSON-LD startDate values)."""
    try:
        _status, text = fetch_text(url, headers={"User-Agent": ua})
    except Exception:
        return []
    out = []
    for iso in dict.fromkeys(re.findall(r'"startDate"\s*:\s*"([^"]+)"', text or "")):
        try:
            dt = datetime.fromisoformat(iso)
        except ValueError:
            continue
        out.append(dt if dt.tzinfo else dt.replace(tzinfo=EASTERN))
    return out


def scrape_improv_calendar(url, ua, months=3):
    """Improv chain club calendar (improv.com/<club>/calendar/<mon-yyyy>/): `a.item` cards with
    month/day in a <dl>, an <h3> title, one or more show times, and the room ('@ The Lab')."""
    m_club = re.search(r"improv\.com/([a-z-]+)/", url)
    club = m_club.group(1) if m_club else "brooklyn"
    venue_name, address = _IMPROV_ROOMS.get(club, (f"Improv {club.title()}", None))
    base = f"https://improv.com/{club}/calendar/"
    show_starts = {}  # one fetch per show page, though its run spans several cards and months

    def _month(args):
        y, m = args
        soup = fetch_soup(f"{base}{datetime(y, m, 1).strftime('%b').lower()}-{y}/", ua)
        out = []
        for a in soup.select("a.item"):
            dt_el, dd_el, h3 = a.select_one(".maindate dt"), a.select_one(".maindate dd"), a.find("h3")
            if not (dt_el and dd_el and h3):
                continue
            try:
                mon = datetime.strptime(dt_el.get_text(strip=True)[:3], "%b").month
                day = int(re.match(r"\d+", dd_el.get_text(strip=True)).group(0))
            except (ValueError, AttributeError):
                continue
            year = y + 1 if mon < m and m == 12 else y
            room_el = a.select_one(".city")
            room = room_el.get_text(" ", strip=True).lstrip("@ ").strip() if room_el else ""
            times = [s.get_text(strip=True) for s in a.select(".times span")] or [""]
            href = urljoin(base, a.get("href") or "")
            starts = []
            if not all(_IMPROV_CLOCK_RE.search(t) for t in times):
                # A run of dates on one card ("28-29 Sat-Sun", "2 shows") has no clock times: the
                # show's own page lists every performance (JSON-LD startDate) at its real time.
                if href not in show_starts:
                    show_starts[href] = _improv_show_starts(href, ua)
                starts = show_starts[href]
                if not starts:
                    continue
            else:
                for t in times:
                    hh, mm = _show_clock(t)
                    try:
                        starts.append(datetime(year, mon, day, hh, mm, tzinfo=EASTERN))
                    except ValueError:
                        continue
            for local in starts:
                e = {
                    "name": h3.get_text(" ", strip=True), "date": local.astimezone(timezone.utc).isoformat(),
                    "url": href,
                    "venue": f"{venue_name} ({room})" if room else venue_name, "price": None,
                }
                if address:
                    e["address"] = address
                if "sold out" in a.get_text(" ", strip=True).lower():
                    e["sold_out"] = True
                out.append(e)
        return out

    return _dedupe_future(_fetch_many(_next_months(months), _month, workers=3))


def _next_f_text(html_text):
    """Concatenate a Next.js app-router page's self.__next_f flight chunks into one string."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', html_text, re.S)
    out = []
    for c in chunks:
        try:
            out.append(json.loads(f'"{c}"'))
        except ValueError:
            continue
    return "".join(out)


def scrape_punchup_venue(url, ua):
    """Punchup venue page (punchup.live/venue/<slug>): show objects with title, local `datetime`,
    venue and ticket_link live in the Next.js flight data."""
    _status, text = fetch_text(url, headers={"User-Agent": ua})
    flight = _next_f_text(text)
    dec = json.JSONDecoder()
    events = []
    for m in re.finditer(r'\{\s*"id"\s*:\s*"[0-9a-f-]{36}"', flight):
        try:
            obj, _ = dec.raw_decode(flight, m.start())
        except ValueError:
            continue
        if not isinstance(obj, dict) or not obj.get("datetime") or not obj.get("title"):
            continue
        dt = _local_iso_to_utc(obj["datetime"])
        if dt is None:
            continue
        e = {
            "name": html.unescape(obj["title"]).strip(), "date": dt.isoformat(),
            "url": obj.get("ticket_link") or url, "venue": obj.get("venue") or None, "price": None,
        }
        if obj.get("metadata_text"):
            e["description"] = clean_description(str(obj["metadata_text"])[:600])
        if obj.get("is_sold_out"):
            e["sold_out"] = True
        events.append(e)
    return _dedupe_future(events)


def scrape_wix_events(url, ua, venue=None, address=None, event_path="/event-details/"):
    """Wix Events widget: the page's warmup data embeds {"events":{"events":[...]}} with
    title, slug, scheduling.config.startDate (UTC) and a location."""
    _status, text = fetch_text(url, headers={"User-Agent": ua})
    dec = json.JSONDecoder()
    origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
    events = []
    for m in re.finditer(r'\{\s*"events"\s*:\s*\{\s*"events"\s*:\s*\[', text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        for ev in (obj.get("events") or {}).get("events") or []:
            cfg = ((ev.get("scheduling") or {}).get("config") or {})
            if cfg.get("scheduleTbd") or not cfg.get("startDate") or not ev.get("title") \
                    or re.fullmatch(r"(museum |general |daily )?admission( tickets?)?", ev["title"].strip(), re.I):
                continue
            dt = _local_iso_to_utc(cfg["startDate"])
            if dt is None:
                continue
            loc = ev.get("location") or {}
            e = {
                "name": html.unescape(ev["title"]).strip(), "date": dt.isoformat(),
                "url": f"{origin}{event_path}{ev['slug']}" if ev.get("slug") else url,
                "venue": venue or loc.get("name") or None, "price": None,
            }
            if address:
                e["address"] = address
            elif loc.get("address"):
                e["address"] = loc["address"].replace(", USA", "")
            coords = loc.get("coordinates") or {}
            if coords.get("lat") and coords.get("lng"):
                e["lat"], e["lng"] = float(coords["lat"]), float(coords["lng"])
            if ev.get("description"):
                e["description"] = clean_description(str(ev["description"])[:600])
            events.append(e)
    return _dedupe_future(events)


_MONTHS_RE = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_CARD_DATE_RE = re.compile(_MONTHS_RE + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d))?", re.I)
_CARD_NUMDATE_RE = re.compile(r"\b(1[0-2]|0?[1-9])/([0-3]?\d)(?:/(20\d\d|\d\d))?\b")
_CARD_TIME_RE = re.compile(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?\s?m\.?\b", re.I)
# "5:30–8:30 p.m.": a range whose start has no a.m./p.m. of its own
_CARD_RANGE_RE = re.compile(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*(?:[–—-]|to)\s*(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?\s?m\.?\b", re.I)


def _card_time(text):
    """(hour, minute) of the first clock time in a card, or None. In a range like '5:30–8:30 p.m.' the start
    takes the end's a.m./p.m. (5:30 p.m., not the 8:30 end), or the other one when the start is the larger
    number ('11–1 p.m.' starts at 11 a.m.)."""
    tm = _CARD_TIME_RE.search(text)
    rg = _CARD_RANGE_RE.search(text)
    if rg and re.search(_MONTHS_RE + r"\.?\s*$|/\s*$", text[:rg.start()], re.I):
        rg = None   # 'Dec 3 - 7 pm' is a date, then a time
    if rg and (not tm or rg.start() <= tm.start()):
        sh, eh = int(rg.group(1)) % 12, int(rg.group(3)) % 12
        pm = rg.group(5).lower() == "p"
        if sh > eh:
            pm = not pm
        return sh + (12 if pm else 0), int(rg.group(2) or 0)
    if tm:
        return int(tm.group(1)) % 12 + (12 if tm.group(3).lower() == "p" else 0), int(tm.group(2) or 0)
    return None
_CARD_DEAD_TITLES = re.compile(r"cancel+ed|postponed|\bclosed\b|closure|deadline|sold out\b.*waitlist", re.I)
_CARD_SKIP_TITLES = re.compile(r"^\W*(this class has \d+ more|team building|private events?|gift cards?|select seats|show page|now playing|on-sale|best availability|applications? open|today$|ics$|google calendar|contact\b|join our|subscribe|home\b|current\b|featured events|events at|buy|get|book|more|learn|read|view|see|details|tickets?|register|rsvp|info|share|add to|sign up|reserve|calendar|next|previous|load more|\W*$)", re.I)


def _card_date(text, today):
    """First month-day (or m/d) date in text -> date, inferring the year when absent."""
    m = _CARD_DATE_RE.search(text)
    if m:
        mon = datetime.strptime(m.group(1)[:3].title(), "%b").month
        day, year = int(m.group(2)), int(m.group(3)) if m.group(3) else None
    else:
        m = _CARD_NUMDATE_RE.search(text)
        if not m:
            return None
        mon, day = int(m.group(1)), int(m.group(2))
        year = int(m.group(3)) if m.group(3) else None
        if year and year < 100:
            year += 2000
    try:
        if year:
            return datetime(year, mon, day).date()
        d = datetime(today.year, mon, day).date()
        return datetime(today.year + 1, mon, day).date() if d < today - timedelta(days=60) else d
    except ValueError:
        return None


def _title_from_slug(path):
    """'/events/elektra-2026-11-10-730-pm/seats' -> 'Elektra' (last meaningful path segment,
    minus dates, times and numeric ids)."""
    segs = [x for x in path.strip("/").split("/") if x and not re.fullmatch(r"seats|tickets|buy|info|\d+", x, re.I)]
    if len(segs) < 2:
        return ""
    slug = re.sub(r"-?20\d\d-\d\d-\d\d.*$|-\d{3,}.*$", "", segs[-1])
    return " ".join(w.capitalize() for w in slug.split("-") if w)


def scrape_html_cards(url, ua, link_re=None, max_up=5, require_time=False, venue=None, address=None,
                      pages=1, page_path="page/{n}/", tz=None):
    """Heuristic listing parser for server-rendered calendars with no structured data.

    For each in-site link, climb to the nearest ancestor block (<= max_up levels) whose text
    holds a date; take the title from the block's heading (or the link text) and the first
    clock time in the block (noon placeholder when there is none). Ranges like 'Oct 26 -
    Nov 9' keep their first date, so ongoing exhibitions are filtered by the date check.

    pages > 1 follows paginated listings (WordPress /page/2/, Birdland shows ~15 sets a page)
    until a page adds nothing new or passes the horizon. tz: the calendar's zone (Eastern by default)."""
    zone = tz or EASTERN
    if pages > 1:
        events, seen = [], set()
        horizon = (datetime.now(zone) + timedelta(days=HORIZON_DAYS)).date().isoformat()
        for n in range(1, pages + 1):
            page_url = url if n == 1 else urljoin(url if url.endswith("/") else url + "/", page_path.format(n=n))
            try:
                batch = scrape_html_cards(page_url, ua, link_re, max_up, require_time, venue, address, tz=tz)
            except Exception:
                if n == 1:
                    raise
                break
            new = [e for e in batch if (e["name"], e["date"]) not in seen]
            seen.update((e["name"], e["date"]) for e in new)
            events.extend(new)
            if not new or min(str(e["date"]) for e in new) > horizon:
                break
            time.sleep(0.5)
        return events
    soup = fetch_soup(url, ua)
    host = urlparse(url).netloc.replace("www.", "")
    pat = re.compile(link_re) if link_re else None
    today = datetime.now(zone).date()
    events, seen_blocks = [], set()
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"].split("#")[0])
        p = urlparse(href)
        if p.netloc.replace("www.", "") != host or href.rstrip("/") == url.rstrip("/"):
            continue
        if pat and not pat.search(p.path):
            continue
        block = a
        found = None
        for _ in range(max_up):
            block = block.parent
            if block is None or block.name in ("body", "html", "main"):
                break
            text = block.get_text(" ", strip=True)
            if len(text) > 1200:
                break
            d = _card_date(text, today)
            if d:
                found = (block, text, d)
                break
        if not found:
            continue
        block, text, d = found
        if id(block) in seen_blocks:
            continue
        heading = block.find(re.compile(r"^h[1-6]$")) or block.find(class_=re.compile(r"title|name|heading", re.I))
        title = (heading.get_text(" ", strip=True) if heading else "") or a.get_text(" ", strip=True)
        if not title or _CARD_SKIP_TITLES.match(title) or _CARD_DATE_RE.fullmatch(title.strip()):
            title = a.get("aria-label") or a.get("title") or ""
            title = re.sub(r"^(buy tickets for|more information about|tickets for)\s+", "", title, flags=re.I)
        title = title.strip()
        if (not title or _CARD_SKIP_TITLES.match(title)) and pat:
            title = _title_from_slug(p.path)
        if (len(title) < 3 or _CARD_SKIP_TITLES.match(title) or _CARD_DEAD_TITLES.search(title)
                or _CARD_DATE_RE.match(title) or re.match(r"^(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", title, re.I)
                or re.fullmatch(r"(\d{1,2}\+|all ages|pg(-13)?|r|nc-17|g|nr)", title, re.I)):
            continue
        seen_blocks.add(id(block))
        tm = _card_time(text)
        if require_time and not tm:
            continue
        hh, mm = tm or (12, 0)
        local = datetime(d.year, d.month, d.day, hh, mm, tzinfo=zone)
        e = {"name": title[:200], "date": local.astimezone(timezone.utc).isoformat(), "url": href, "venue": venue, "price": None}
        if not tm:
            e["time_unknown"] = True  # noon is a placeholder; _fill_missing_times reads the event's page
        if address:
            e["address"] = address
        if (mentions_free(text) and not re.search(r"\$\s?\d", text)
                and not re.search(
                    r"\b(?:free\s+with|included\s+with|price\s+of)\s+(?:paid\s+|general\s+|museum\s+)?admission\b|"
                    r"\b(?:members?[- ]only|member[- ]exclusive)\b|"
                    r"\b(?:free\s+(?:for|to)\s+(?:ages|kids|children|members|students|seniors|veterans|youth|under)|"
                    r"(?:kids|children|youth)\b[^.\n]{0,25}\b(?:always\s+)?free)\b",
                    text, re.I,
                )):
            e["price"] = "Free"
        events.append(e)
    return _dedupe_future(events)


_OUT_OF_CITY_RE = re.compile(r"\b(westchester|new jersey|nj\b|american dream|long island|hoboken|jersey city|yonkers|connecticut|hamptons|newark)\b", re.I)


# Day-ticket attractions rather than dated events.
_FEVER_ATTRACTION_RE = re.compile(
    r"citypass|\bpass\b|entry ticket|admission|observ|summit one|edge nyc|top of the rock|empire state|"
    r"one world|skip[- ]the[- ]line|museum|exhibition|gallery|sightseeing|hop-on|gift card|membership|"
    r"walking tour|guided .*?walk|food walk|crime .*?walk|mafia walk|ghosts?:|escape game|"
    r"day tour|day trip|bus tour|shopping day|off[- ]?broadway show ticket|broadway show ticket|\bshow ticket\b|"
    r"bike (?:the|through|tour|rental)|ebike|e-?bike|scooter rental|"
    r"\b(?:food|night|comedy|photography|cocktail|bike|roll)\s+tour\b|pub crawl|rock junket|"
    r"\b(?:dinner|brunch|sunset|night|lady liberty)\s+cruise\b|"
    r"\baquarium\b|\bguggenheim\b|historical society|\briseny\b|\bon broadway\b",
    re.I,
)


FEVER_PLANS_PATH = os.path.join(CACHE_DIR, "_fever_plans.json")
_FEVER_NO_PLACE_RE = re.compile(r"secret location|location (?:tba|tbd|revealed)|to be announced|^(?:new york|nyc|manhattan|brooklyn)$", re.I)
FEVER_PLANS_TTL = 2 * 86400
FEVER_PLANS_PER_RUN = 40


# Fever listings worth showing alongside everything else: concerts in real halls and churches.
# The rest (immersive "experiences", brunch and class deals, mini golf, magic and murder-mystery
# dinners) read like ads, so they go in the opt-in "experiences" category.
_FEVER_KEEP_RE = re.compile(r"^candlelight\b|^luminiscence\b|^broadway sings\b|\bballet of lights\b", re.I)
_CRUISE_RE = re.compile(r"\b(?:cruise|yacht|boat party|harbor sail|sail(?:ing)? (?:party|tour))\b", re.I)


# Day tickets every source lists, re-dated daily: observation-deck shows, building and stadium
# tours, holiday pop-up bars sold by the time slot, and standing donation drives. They go in the
# opt-in "experiences" bucket instead of reading as tonight's events (Percy Jackson at the Empire
# State Building deck turned up each morning, filed by AllEvents as clubbing).
_DAILY_ATTRACTION_RE = re.compile(
    r"\bobservation\s+deck\b|\b(?:one\s+world|empire\s+state)\s+observatory\b|\btop\s+of\s+the\s+rock\b|\bsummit\s+one\b|"
    r"(?:^|\bat\s+)edge\s+nyc\b|"
    r"\b(?:stadium|arena|music\s+hall|center)\s+tours\b|\bstadium\s+tour\s+(?:experience|ticket)|\bmuseum\s+tour\b(?=\s*$)|\bclassic\s+tour\s+at\b|\bvip\s+tours\b|"
    r"\btour\s+experience\b|\btours\s+of\s+(?:carnegie|radio\s+city|lincoln|the\s+met\b)|"
    r"\b(?:christmas|holiday|xmas|santa'?s?)\s+(?:pop[- ]?up\s+)?bar\b(?!\s*(?:crawl|hop|night|party|takeover))|\bpop[- ]?up\s+(?:christmas|holiday)\s+bar\b|"
    r"\bmiracle\s+on\s+\w+\s+street\b|\bsippin'?\s+santa\b|\bfoxtail'?.?s\s+holiday\s+hideaway\b|"
    r"^le\s+carrousel\b|\bglimpse\s+of\s+greatness\b|"
    r"\b(?:coat|clothing|toy|food|book|blood)\s+drive\b|\bgiving\s+tuesday\b|\bgive\s+the\s+gift\s+of\b",
    re.I,
)
# A party or show that also collects coats/toys is still a night out.
_DRIVE_BUT_EVENT_RE = re.compile(r"\b(?:party|concert|show|gala|night|jam|social|mixer|crawl|rave|raiser|vs\.?|game|basketball|football|hockey|match|"
    r"giveaway|festival|fair|screening|reading|workshop|class|brunch|dinner|celebration|feat|ft|slamboree|event|networking|hangout|dance|potluck)\b", re.I)


def is_daily_attraction(name):
    """A day ticket or standing campaign re-listed every day, not a dated event."""
    name = name or ""
    m = _DAILY_ATTRACTION_RE.search(name)
    if not m:
        return False
    if re.search(r"(?i)drive|giving|gift", m.group(0)) and _DRIVE_BUT_EVENT_RE.search(name):
        return False
    return True


# Santa visits at malls and stores are a kids' stop, not a night out: Kids & Family (opt-in).
_SANTA_VISIT_RE = re.compile(
    r"\b(?:photos?|pictures?|selfies?|visit|breakfast|cookies|brunch|skate|storytime)\s+(?:with|w/)\s+santa\b|"
    r"\bsanta\s+(?:photos?|snow\s+show)\b|\bmeet\s+santa\b|\bhere\s+comes\s+santa\b|\bdear\s+santa\b|"
    r"\bsanta\s+and\s+his\s+elf\b", re.I)


def is_santa_visit(name):
    return bool(_SANTA_VISIT_RE.search(name or ""))


# Paid classes from studios and vendors that run the same session most days: Classes & Services.
# One-off workshops (wreath making, fix-your-bike nights) keep their category.
_PAID_CLASS_RE = re.compile(
    r"\b(?:cocktail|sundae|ice\s+cream|wine(?:\s+tasting)?|cake\s+decorating|mosaic\s+pottery|dumplings?|pasta|sushi)\s+(?:class|workshop)\b|"
    r"\btasting\s+class\b|\bin-person\s+class:|\brunway\s+walking\s+class\b|\bcomp\s+card\b|\bexam\s+prep\b|"
    r"\bcertification\s+program\b|\binfo(?:rmation)?\s+session\b", re.I)


def is_paid_class(name):
    return bool(_PAID_CLASS_RE.search(name or ""))


# Tour-operator trips sold from the city ("Philadelphia Christmas Village Bus Trip from NYC").
# A Meetup or Partiful group's own trip ("DAY Trip to Philly!", a hiking weekend) is a real outing.
_COMMERCIAL_TRIP_RE = re.compile(r"\b(?:bus|day)\s+trip\s+from\s+(?:nyc|new\s+york|brooklyn|manhattan|queens)\b", re.I)
_TRIP_RE = re.compile(r"\btrip\b", re.I)


def is_commercial_trip(name, source=""):
    if re.search(r"(?i)\bmeetup\b|partiful", source or ""):
        return False
    return bool(_COMMERCIAL_TRIP_RE.search(name or ""))


# A gallery show listed as a new event every day ("Proximity Exhibition", "On display | ...",
# "... Run of Show"): it belongs in "On view now", once. Openings, tours, talks and group
# outings to a show are dated events and stay.
_GALLERY_RUN_RE = re.compile(r"\b(?:exhibition|exhibit|on\s+display|on\s+view|run\s+of\s+show)\b", re.I)
_GALLERY_EVENT_RE = re.compile(
    r"\b(?:opening|reception|closing|tours?|walkthrough|walk-through|talk|party|launch|night|workshop|brunch|"
    r"performance|celebration|events?|field\s*trip|panel|screening|preview|meetup|visit(?!\s+the\s+exhibition)|bake-?off)\b", re.I)


def is_gallery_run(name, source=""):
    name = name or ""
    if re.search(r"(?i)\bmeetup\b|partiful|posh", source or ""):
        return False  # a group visiting a show on a set day
    return bool(_GALLERY_RUN_RE.search(name)) and not _GALLERY_EVENT_RE.search(name)


def fever_category(name):
    """The category for a Fever listing, or None to keep the usual guess (concert series)."""
    if _CRUISE_RE.search(name or ""):
        return "cruises"
    if _FEVER_KEEP_RE.search((name or "").strip()):
        return None
    return "experiences"


def _fever_stale_holiday(name, when):
    """Fever keeps selling "Halloween" yacht parties into November: a holiday-named plan whose
    session is weeks past the holiday is a recycled listing, not a holiday event."""
    local = when.astimezone(EASTERN)
    if re.search(r"halloween", name, re.I):
        return not (local.month == 10 or (local.month == 11 and local.day <= 2))
    if re.search(r"christmas|xmas|navide[nñ]o|holiday", name, re.I):
        return local.month not in (11, 12)
    return False


def scrape_fever(url, ua, plans_path=None, per_run=None):
    """Fever city page (feverup.com/en/new-york). Its plan cards give only a name, price and next date
    (local wall-clock time despite the +00:00 suffix) -- no venue, so a card alone maps to nowhere.
    Each plan's own page (feverup.com/m/ID, cached for FEVER_PLANS_TTL, FEVER_PLANS_PER_RUN fetches a
    run) supplies the real venue, address, coordinates and other dates; plans whose page gives no
    place in the city are dropped, and plans not fetched yet wait for a later run."""
    _status, text = fetch_text(url, headers={"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"})
    path = plans_path or FEVER_PLANS_PATH
    per_run = FEVER_PLANS_PER_RUN if per_run is None else per_run
    try:
        with open(path, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    cards = {}
    for m in re.finditer(r'<a [^>]*data-plan-id="(\d+)"[^>]*>', text):
        tag = m.group(0)

        def attr(k):
            mm = re.search(k + r'="([^"]*)"', tag)
            return html.unescape(mm.group(1)) if mm else None

        name, when = attr("data-plan-name"), attr("data-plan-date")
        if not name or not when or m.group(1) in cards or _OUT_OF_CITY_RE.search(name) or _FEVER_ATTRACTION_RE.search(name):
            continue
        if "T00:00:00" in when and "candlelight" not in name.lower():
            continue  # date-only Fever tours/experiences with no real start time
        dt = _local_iso_to_utc(when[:19])
        if dt is None or _fever_stale_holiday(name, dt):
            continue
        price = attr("data-plan-price")
        try:
            price = f"From ${float(price):.0f}" if price and float(price) > 0 else ("Free" if price else None)
        except ValueError:
            price = None
        cards[m.group(1)] = {"name": name.strip(), "date": dt, "price": price}

    fetched = 0
    for mid in sorted(cards, key=lambda k: cards[k]["date"]):
        if mid in cache and now - cache[mid].get("ts", 0) < FEVER_PLANS_TTL:
            continue
        if fetched >= per_run:
            break
        plan_url = f"https://feverup.com/m/{mid}"
        try:
            _s, page = fetch_text(plan_url, headers={"User-Agent": ua, **_FEVER_HEADERS})
            cache[mid] = {"ts": now, "event": _fever_plan_event(page, plan_url)}
            fetched += 1
        except SiteRefused:
            break
        except Exception:
            continue  # asked again next run

    events = []
    for mid, card in cards.items():
        plan = (cache.get(mid) or {}).get("event")
        if not plan or plan.get("lat") is None or not plan.get("venue") or _FEVER_NO_PLACE_RE.search(plan["venue"]):
            continue  # no real place: don't pin it on Fever's office (or a "secret location")
        e = dict(plan)
        start = card["date"]  # the city page is fresher than a cached plan page
        e["date"] = start.isoformat()
        if e.get("end"):
            try:
                if datetime.fromisoformat(e["end"]) <= start:
                    e.pop("end")
            except ValueError:
                e.pop("end")
        day = start.astimezone(EASTERN).date().isoformat()
        more = [d for d in plan.get("more_dates") or [] if d > day]
        if more:
            e["more_dates"] = more
        else:
            e.pop("more_dates", None)
        if card["price"] and not e.get("price"):
            e["price"] = card["price"]
        e["url"] = f"https://feverup.com/m/{mid}"
        events.append(e)
    cache = {k: v for k, v in cache.items() if now - v.get("ts", 0) < 3 * FEVER_PLANS_TTL}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass
    print(f"Fever: {len(cards)} plans, {fetched} plan pages fetched, {len(events)} listed with a real venue")
    return _dedupe_future(events)


_VV_RANGE_RE = re.compile(
    r"^(?P<m1>January|February|March|April|May|June|July|August|September|October|November|December) (?P<d1>\d{1,2})"
    r"\s*[-\u2010-\u2015\u2011]\s*(?:(?P<m2>January|February|March|April|May|June|July|August|September|October|November|December) )?(?P<d2>\d{1,2})$")


def scrape_village_vanguard(url, ua):
    """Village Vanguard: the front page lists week-long residencies ("Tyshawn Sorey | November
    10 - November 15", sidemen on a following "with ..." line) plus the Vanguard Jazz Orchestra
    every Monday. Residencies become one listing per night (sets at 8 and 10 PM)."""
    _status, text = fetch_text(url, headers={"User-Agent": ua})
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", text, flags=re.S)
    tokens = [html.unescape(t).strip() for t in re.split(r"<[^>]+>", body)]
    tokens = [t for t in tokens if t and t not in ("|", "\u2014", "\u201c", "\u201d", "&nbsp;", "\xa0")]
    today = datetime.now(EASTERN).date()
    venue, address = "Village Vanguard", "178 7th Ave S, New York, NY 10014"
    events, seen = [], set()

    def _date(mon, day):
        m = datetime.strptime(mon[:3], "%b").month
        d = datetime(today.year, m, int(day)).date()
        return datetime(today.year + 1, m, int(day)).date() if d < today - timedelta(days=60) else d

    for i, tok in enumerate(tokens):
        m = _VV_RANGE_RE.match(tok.replace("\u2011", "-"))
        if not m:
            continue
        artist = ""
        for prev in reversed(tokens[max(0, i - 4):i]):
            if prev.lower().startswith("with ") or len(prev) < 3 or prev.startswith(("\u2014", "-")):
                continue
            artist = prev
            break
        if not artist or "coming soon" in artist.lower() or artist.upper() == "TICKETS":
            continue
        start = _date(m.group("m1"), m.group("d1"))
        end = _date(m.group("m2") or m.group("m1"), m.group("d2"))
        if end < start:  # "December 29 - January 3"
            end = datetime(start.year + 1, end.month, end.day).date()
        d = start
        while d <= end and (d - start).days < 10:
            local = datetime(d.year, d.month, d.day, 20, 0, tzinfo=EASTERN)
            if local >= datetime.now(EASTERN) - timedelta(hours=3) and (artist, d) not in seen:
                seen.add((artist, d))
                events.append({"name": artist, "date": local.astimezone(timezone.utc).isoformat(), "url": url,
                               "venue": venue, "address": address, "price": None,
                               "description": "Sets at 8 PM and 10 PM."})
            d += timedelta(days=1)
    if any("every monday" in t.lower() for t in tokens):
        d = today + timedelta(days=(0 - today.weekday()) % 7)
        while d <= today + timedelta(days=HORIZON_DAYS):
            local = datetime(d.year, d.month, d.day, 20, 0, tzinfo=EASTERN)
            events.append({"name": "Vanguard Jazz Orchestra", "date": local.astimezone(timezone.utc).isoformat(),
                           "url": url, "venue": venue, "address": address, "price": None,
                           "description": "Every Monday night, sets at 8 PM and 10 PM."})
            d += timedelta(days=7)
    return _dedupe_future(events)


def scrape_turntable(url, ua, venue=None, address=None):
    """TurnTable Tickets (jazz-club ticketing, e.g. tickets.smokejazz.com): the public calendar
    reads /api/performance/?start_date=&end_date=, which takes page_size."""
    origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
    today = datetime.now(EASTERN).date()
    resp = _SESSION.get(
        f"{origin}/api/performance/",
        params={"start_date": today.isoformat(), "end_date": (today + timedelta(days=HORIZON_DAYS)).isoformat(), "page_size": 200},
        headers={"User-Agent": ua, "Accept": "application/json"}, timeout=15,
    )
    resp.raise_for_status()
    events = []
    for r in (resp.json() or {}).get("results") or []:
        show = r.get("show") or {}
        name = (show.get("name") or "").strip()
        dt = _local_iso_to_utc(r.get("datetime"))
        if not name or dt is None or str(r.get("availability_state") or "").lower() in ("cancelled", "canceled"):
            continue
        local_day = dt.astimezone(EASTERN).date().isoformat()
        e = {"name": html.unescape(name), "date": dt.isoformat(), "venue": venue, "price": None,
             "url": f"{origin}/shows/{r.get('show_id') or show.get('id')}/{local_day}"}
        if address:
            e["address"] = address
        if r.get("sold") or "sold" in str(r.get("availability_state") or "").lower():
            e["sold_out"] = True
        events.append(e)
    return _dedupe_future(events)


# --- Barbès / Close Up (Viewcy), Dizzy's (jazz.org JSON-LD), Fiction, Eris Evolution: found by a Gemini pass (PR #152) ---

_MONTH_ABBR = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_WEEKDAY_IDX = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}


_CLOCK_12H_RE = re.compile(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*(am|pm)\b", re.I)


def _has_clock(text):
    """True when text states a 12-hour clock time, i.e. the default of a clock parser wasn't used."""
    return bool(_CLOCK_12H_RE.search(text or ""))


def _tm_time_unknown(start):
    """Ticketmaster's start block has no dateTime (or says TBA) when only the day is known."""
    return bool(not start.get("dateTime") or start.get("timeTBA") or start.get("noSpecificTime"))


def _parse_12h_time(text, default=(20, 0)):
    """Extract the first 12-hour clock time (e.g. '8PM', '06:30 PM') from text."""
    m = _CLOCK_12H_RE.search(text)
    if not m:
        return default
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = m.group(3).lower()
    if ampm == "pm" and hour != 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    return (hour, minute)


def _resolve_year(month, day, today):
    """Resolve a month/day without a year relative to today, rolling into next year if needed."""
    year = today.year
    try:
        cand = date(year, month, day)
    except ValueError:
        return None
    if (today - cand).days > 60:
        try:
            cand = date(year + 1, month, day)
        except ValueError:
            return None
    return cand


def _decode_js_single_quoted(s):
    """Decode a JS single-quoted string literal into a Python string."""
    out = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt == "'":
                out.append("'")
            elif nxt == '"':
                out.append('\\"')
            elif nxt in ("\\", "/", "b", "f", "n", "r", "t", "u"):
                out.append("\\" + nxt)
            else:
                out.append(nxt)
            i += 2
        elif ch == '"':
            out.append('\\"')
            i += 1
        else:
            out.append(ch)
            i += 1
    return json.loads('"' + "".join(out) + '"')


_FICTION_SKIP_RE = re.compile(
    r"^(happy\s+thanksgiving|merry\s+christmas|happy\s+new\s+year|happy\s+holidays|"
    r"closed|private\s+(?:event|party)|no\s+(?:jazz|music|show)|tbd|tba)$",
    re.I,
)


def scrape_fiction_bk(url, ua, venue="Fiction Bar/Cafe", address="308 Hooper St, Brooklyn, NY 11211"):
    """Fiction Bar/Cafe (Williamsburg): embeds a monthly Canva jazz calendar on /jazz-calendar.
    Reads the Canva bootstrap JSON and aligns each band text box with its calendar day cell."""
    _status, page_html = fetch_text(url, headers={"User-Agent": ua}, timeout=15)
    soup = BeautifulSoup(page_html, "html.parser")
    page_text = soup.get_text(" ", strip=True)
    hour, minute = _parse_12h_time(
        re.search(r"sets?\s+at\s+[^|\n]+", page_text, re.I).group(0)
        if re.search(r"sets?\s+at\s+[^|\n]+", page_text, re.I) else "",
        default=(21, 0),
    )
    price = "Free" if re.search(r"free\s+admission|no\s+cover", page_text, re.I) else None

    iframe = soup.find("iframe", src=re.compile(r"canva\.com/design/", re.I))
    if not iframe or not iframe.get("src"):
        return []
    _status, canva_html = fetch_text(iframe["src"], headers={"User-Agent": ua}, timeout=15)
    m = re.search(r"window\['bootstrap'\]\s*=\s*JSON\.parse\('((?:[^'\\]|\\.)*)'\)", canva_html, re.S)
    if not m:
        return []
    try:
        boot = json.loads(_decode_js_single_quoted(m.group(1)))
    except Exception:
        return []

    nodes = []
    def _walk(obj):
        if isinstance(obj, dict):
            if "A" in obj and "B" in obj and isinstance(obj.get("a"), dict):
                c = obj["a"].get("C")
                if isinstance(c, dict) and isinstance(c.get("A"), list):
                    txt = re.sub(r"\s+", " ", "".join(str(x) for x in c["A"])).strip()
                    if txt:
                        try:
                            nodes.append({
                                "y": float(obj["A"]),
                                "x": float(obj["B"]),
                                "w": float(obj.get("D") or 0),
                                "h": float(obj.get("C") or 0),
                                "text": txt,
                            })
                        except (TypeError, ValueError):
                            pass
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)
    _walk(boot)

    today = datetime.now(EASTERN).date()
    month_num = None
    year_num = None
    days = []
    bands = []
    for nd in nodes:
        t = nd["text"]
        tl = t.lower()
        if tl in _MONTH_ABBR and len(tl) >= 3:
            month_num = _MONTH_ABBR[tl]
        elif re.fullmatch(r"20\d{2}", t):
            year_num = int(t)
        elif tl in _WEEKDAY_IDX:
            continue
        elif re.fullmatch(r"\d{1,2}", t) and 1 <= int(t) <= 31:
            days.append((int(t), nd))
        else:
            bands.append(nd)

    if not month_num or not days:
        return []
    if not year_num:
        year_num = today.year

    events = []
    for b in bands:
        if _FICTION_SKIP_RE.match(b["text"]):
            continue
        bcx = b["x"] + b["w"] / 2.0
        by = b["y"]
        best_day = None
        best_score = 1e9
        for dnum, dnd in days:
            dcx = dnd["x"] + dnd["w"] / 2.0
            dx = abs(bcx - dcx)
            y_diff = by - dnd["y"]
            if dx <= max(dnd["w"], b["w"], 120.0) * 0.65 and -10.0 <= y_diff <= 220.0:
                score = dx * 2.0 + abs(y_diff)
                if score < best_score:
                    best_score = score
                    best_day = dnum
        if best_day is None:
            continue
        try:
            dt = datetime(year_num, month_num, best_day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
        except ValueError:
            continue
        events.append({
            "name": html.unescape(b["text"]),
            "date": dt.isoformat(),
            "url": url,
            "venue": venue,
            "address": address,
            "price": price,
            "category": "music",
            "description": "Live jazz at 9:00 PM followed by open jam at 10:15 PM (free admission, 2-drink minimum).",
        })
    return _dedupe_future(events)


def scrape_midnight_blue(url, ua, venue="Midnight Blue", address="106 E 19th St, New York, NY 10003"):
    """Midnight Blue (Gramercy): discovers the weekly Carrd band schedule linked from
    midnightbluegramercy.com and parses nightly jazz sets, times, and cover fees."""
    schedule_url = url
    if "carrd.co" not in url.lower():
        try:
            home_soup = fetch_soup(url, ua=ua)
            link = home_soup.find("a", href=re.compile(r"carrd\.co", re.I))
            schedule_url = link["href"] if link and link.get("href") else "https://midnightblue-band-schedule.carrd.co/"
        except Exception:
            schedule_url = "https://midnightblue-band-schedule.carrd.co/"

    soup = fetch_soup(schedule_url, ua=ua)
    home_sec = soup.find("section", id="home-section") or soup
    home_text = home_sec.get_text(" ", strip=True)

    # Parse week range like "Nov 18 - 21" or "Dec 30 - Jan 2"
    rm = re.search(
        r"\b(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\s*[-–—]\s*"
        r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+)?(\d{1,2})\b",
        home_text, re.I,
    )
    if not rm:
        return []

    today = datetime.now(EASTERN).date()
    m1 = _MONTH_ABBR.get(rm.group(1).lower().rstrip("."))
    d1 = int(rm.group(2))
    m2 = _MONTH_ABBR.get(rm.group(3).lower().rstrip(".")) if rm.group(3) else m1
    d2 = int(rm.group(4))
    start_d = _resolve_year(m1, d1, today)
    if not start_d:
        return []
    # Handle cross-year week ranges when today is early Jan and start_d is late Dec.
    if (start_d - today).days > 180:
        try:
            start_d = date(start_d.year - 1, m1, d1)
        except ValueError:
            return []
    end_year = start_d.year + (1 if m2 < m1 else 0)
    try:
        end_d = date(end_year, m2, d2)
    except ValueError:
        return []
    if end_d < start_d or (end_d - start_d).days > 14:
        return []

    wd_to_date = {}
    cur_d = start_d
    while cur_d <= end_d:
        wd_to_date[cur_d.weekday()] = cur_d
        cur_d += timedelta(days=1)

    # Extract cover fees by weekday (e.g., "WEDNESDAY ... Music fee $10", "THURSDAY to SATURDAY ... Music fee $20")
    fees = {}
    m_wed = re.search(r"wednesday[^$]{0,60}(\$\d+)", home_text, re.I)
    if m_wed:
        fees[2] = m_wed.group(1)
    m_ts = re.search(r"thursday\s*(?:to|-|–)\s*saturday[^$]{0,60}(\$\d+)", home_text, re.I)
    if m_ts:
        for wd in (3, 4, 5):
            fees[wd] = m_ts.group(1)

    time_range_re = re.compile(
        r"^(?:1[0-2]|[1-9])(?::[0-5]\d)?\s*(?:am|pm)\s*[-–—]\s*(?:(?:1[0-2]|[1-9])(?::[0-5]\d)?\s*(?:am|pm)|midnight)$",
        re.I,
    )
    ignore_lines = {"venmo", "tip on venmo", "arrow up", "back to home", "regular bar service"}

    events = []
    for sec in soup.find_all("section"):
        sid = (sec.get("id") or "").lower()
        if sid in ("home-section", "mon-tue-section", ""):
            continue
        sec_lines = [re.sub(r"\s+", " ", s).strip() for s in sec.stripped_strings]
        sec_lines = [s for s in sec_lines if s]
        if not sec_lines:
            continue
        wd = _WEEKDAY_IDX.get(sec_lines[0].lower())
        if wd is None or wd not in wd_to_date:
            continue
        ev_date = wd_to_date[wd]
        price = fees.get(wd)

        pending_times = []
        for line in sec_lines[1:]:
            ll = line.lower()
            if ll in ignore_lines or ll.startswith("jazz schedule resumes"):
                continue
            if time_range_re.match(line):
                pending_times.append(line)
            elif pending_times:
                hour, minute = _parse_12h_time(pending_times[0], default=(19, 0))
                dt = datetime(ev_date.year, ev_date.month, ev_date.day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
                sets_str = ", ".join(pending_times)
                events.append({
                    "name": html.unescape(line),
                    "date": dt.isoformat(),
                    "url": schedule_url,
                    "venue": venue,
                    "address": address,
                    "price": price,
                    "category": "music",
                    "description": f"Sets: {sets_str}",
                })
                pending_times = []

    return _dedupe_future(events)


def scrape_eris_evolution(url, ua, venue="Eris Evolution", address="167 Graham Ave, Brooklyn, NY 11206"):
    """Eris Evolution (Williamsburg — Mainstage & Deep Space): `<td class="event">` cells
    with `<b>Month Day, Year</b>, Time <font>[Comedy|Music]</font> <i>Title</i>`."""
    soup = fetch_soup(url, ua=ua)
    origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
    events = []
    for td in soup.select("td.event"):
        b_tag = td.find("b")
        i_tag = td.find("i")
        if not b_tag or not i_tag:
            continue
        title = re.sub(r"\s+", " ", i_tag.get_text(" ", strip=True)).strip()
        if not title or re.match(r"^(thanksgiving|christmas|holiday)\s+break$", title, re.I):
            continue
        date_txt = b_tag.get_text(" ", strip=True)
        dm = re.search(
            r"(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})",
            date_txt, re.I,
        )
        if not dm:
            continue
        mnum = _MONTH_ABBR.get(dm.group(1).lower().rstrip("."))
        if not mnum:
            continue
        try:
            d = date(int(dm.group(3)), mnum, int(dm.group(2)))
        except ValueError:
            continue
        full_txt = td.get_text(" ", strip=True)
        hour, minute = _parse_12h_time(full_txt, default=(19, 0))
        dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
        a = td.find("a", href=True)
        href = a["href"] if a else ""
        ev_url = f"{origin}{href}" if href.startswith("/") else (href or url)
        cat = "music" if "[music]" in full_txt.lower() else "comedy"
        events.append({
            "name": html.unescape(title),
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": venue,
            "address": address,
            "price": None,
            "category": cat,
            "time_unknown": not _has_clock(full_txt),
        })
    return _dedupe_future(events)


_PARKS_OD_CATEGORY_MAP = (
    (r"kids|family|teens|tots|children", "family"),
    (r"dance", "dance"),
    (r"fitness|shape up|sports|exercise|running|yoga|tennis|pickleball|swim", "sports"),
    (r"concert|music", "music"),
    (r"film|movie", "film"),
    (r"theater|theatre|performance", "theater"),
    (r"art|exhibit", "art"),
    (r"nature|hike|hiking|birding|wildlife|rangers|garden|tour|kayak|astronomy", "outdoors"),
    (r"festival|holiday|celebration", "community"),
)


def scrape_nyc_parks_opendata(url, ua):
    """NYC Open Data "NYC Parks Public Events - Upcoming 14 Days" (w3wp-dpdi): ~550 events with
    park, location, coordinates and categories. Served by Socrata, so it is not subject to the
    nycgovparks.org WAF that throttles page crawls."""
    resp = _SESSION.get(url, params={"$limit": 5000, "$order": "starttime"}, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    now = datetime.now(timezone.utc)
    events = []
    for r in resp.json() or []:
        title = html.unescape((r.get("title") or "").strip())
        dt = _local_iso_to_utc(r.get("starttime"))
        if not title or dt is None or dt < now - timedelta(hours=2):
            continue
        cats = (r.get("categories") or "").lower()
        cat = next((c for pat, c in _PARKS_OD_CATEGORY_MAP if re.search(pat, cats)), "outdoors")
        park = (r.get("parknames") or "").strip()
        loc = html.unescape((r.get("location") or park or "").strip())
        link = (r.get("link") or {}).get("url") if isinstance(r.get("link"), dict) else r.get("link")
        e = {
            "name": title, "date": dt.isoformat(), "url": (link or "https://www.nycgovparks.org/events").replace("http://", "https://"),
            "venue": loc or park or "NYC Parks", "category": guess_category(title, cat, venue=loc),
            "price": _parks_price(r.get("description") or "", f"{park} {loc} {title}"),
        }
        boro = {"M": "New York", "B": "Brooklyn", "Q": "Queens", "X": "Bronx", "R": "Staten Island"}.get(
            (r.get("parkids") or "?")[:1].upper(), "New York")
        if park:
            e["address"] = f"{park}, {boro}, NY"
        try:
            lat, lng = [float(x) for x in (r.get("coordinates") or "").split(",")[:2]]
            e["lat"], e["lng"] = lat, lng
        except ValueError:
            pass
        desc = r.get("description")
        if desc:
            e["description"] = clean_description(BeautifulSoup(desc, "html.parser").get_text(" ", strip=True)[:600])
        events.append(e)
    return events


def scrape_sidearm_home_games(url, ua, home_re="New York", school=None, borough="New York"):
    """College athletics (Sidearm Sports calendar.ashx iCal feed): keep home games -- "vs"
    in the title and a LOCATION in the school's NYC borough ("Bronx, N.Y., Rose Hill Gym")."""
    pat = re.compile(rf"^\s*(?:{home_re})\b", re.I)
    out = []
    for e in scrape_ical(url, ua):
        name = re.sub(r"\s+", " ", re.sub(r"^\[[A-Z]\]\s*", "", e.get("name") or "")).strip()
        loc = (e.get("address") or "").strip()
        if not re.search(r"\bvs\.?\b", name, re.I) or not pat.search(loc):
            continue
        facility = loc.split(",", 2)[2].strip() if loc.count(",") >= 2 else ""
        e["name"] = name
        e["url"] = html.unescape(e.get("url") or url)
        e["venue"] = f"{school} ({facility})" if school and facility else (facility or school)
        e["address"] = f"{facility + ', ' if facility else ''}{borough}, NY"
        e["category"] = "sports"
        out.append(e)
    return out


_DATED_SHOW_RE = re.compile(r"/shows/(\d{4})-(\d\d)-(\d\d)-(.+?)-(\d{1,2})(\d\d)-(am|pm)/?$", re.I)


def scrape_dated_show_links(url, ua, venue=None, address=None):
    """Comedy-club sites whose show URLs encode date and time
    (/shows/2026-11-05-mac-ohara-and-friends-900-pm/): Greenwich Village Comedy Club,
    Broadway Comedy Club. Title from the link text (minus a trailing "November 5th 9PM"),
    else the slug."""
    soup = fetch_soup(url, ua)
    texts = {}
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"].split("?")[0])
        if _DATED_SHOW_RE.search(urlparse(href).path):
            t = a.get_text(" ", strip=True)
            if t and not _CARD_SKIP_TITLES.match(t):
                texts.setdefault(href, []).append(t)
            else:
                texts.setdefault(href, [])
    events = []
    for href, cands in texts.items():
        m = _DATED_SHOW_RE.search(urlparse(href).path)
        y, mo, d, slug, hh, mm, ap = m.groups()
        hour = int(hh) % 12 + (12 if ap.lower() == "pm" else 0)
        try:
            local = datetime(int(y), int(mo), int(d), hour, int(mm), tzinfo=EASTERN)
        except ValueError:
            continue
        title = ""
        for t in sorted(cands, key=len):
            t = re.sub(r"\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(st|nd|rd|th)?\s+\d{1,2}(:\d\d)?\s*[AP]M\s*$", "", t, flags=re.I).strip()
            if len(t) >= 3:
                title = t
                break
        if not title:
            title = " ".join(w.capitalize() for w in slug.split("-"))
        e = {"name": title, "date": local.astimezone(timezone.utc).isoformat(), "url": href, "venue": venue, "price": None, "category": "comedy"}
        if address:
            e["address"] = address
        events.append(e)
    return _dedupe_future(events)


_ST_MARKS_ADDRESS = "12 St Marks Pl, New York, NY 10003"


def scrape_st_marks_comedy(url, ua):
    """St. Marks Comedy Club's Webflow calendar (/calendar). Each card links to Tixr and shows
    weekday / month / day / time but no year, so the year is inferred as the next occurrence."""
    soup = fetch_soup(url, ua)
    today = datetime.now(EASTERN).date()
    events, seen = [], set()
    for item in soup.select(".event-item"):
        a = item.find("a", href=True)
        title_el = item.select_one(".text-block-35") or item.select_one(".event-name")
        month_el = item.select_one(".custom-filter")
        day_el = item.select_one(".month.day.grid")
        time_el = item.select_one(".month.day.time")
        if not (a and title_el and month_el and day_el):
            continue
        name = title_el.get_text(" ", strip=True)
        try:
            month = datetime.strptime(month_el.get_text(strip=True)[:3], "%b").month
            day = int(day_el.get_text(strip=True))
        except ValueError:
            continue
        try:
            d = datetime(today.year, month, day).date()
            if d < today - timedelta(days=60):
                d = datetime(today.year + 1, month, day).date()  # e.g. a January show listed in November
        except ValueError:
            continue
        hh, mm = 20, 0
        t = time_el.get_text(" ", strip=True).lower() if time_el else ""
        tm = re.match(r"(\d{1,2})(?::(\d\d))?\s*([ap])m", t)
        if tm:
            hh = int(tm.group(1)) % 12 + (12 if tm.group(3) == "p" else 0)
            mm = int(tm.group(2) or 0)
        local = datetime(d.year, d.month, d.day, hh, mm, tzinfo=EASTERN)
        if local < datetime.now(EASTERN) - timedelta(hours=3):
            continue
        key = (name.lower(), local)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": name,
            "date": local.astimezone(timezone.utc).isoformat(),
            "url": a["href"],
            "venue": "St. Marks Comedy Club",
            "address": _ST_MARKS_ADDRESS,
            "price": None,
        })
    return events


def scrape_songkick_metro(url, ua, max_pages=25):
    """Songkick metro-area concert listings (50 per page, chronological JSON-LD MusicEvents with
    venue address and coordinates). Pages until the listing passes the horizon."""
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    base = url.split("?")[0]
    for page in range(1, max_pages + 1):
        try:
            soup = fetch_soup(f"{base}?page={page}" if page > 1 else base, ua)
        except Exception:
            break
        batch = list(_extract_jsonld_events(soup, base))
        if not batch:
            break
        past_horizon = False
        for ev in batch:
            entry = _jsonld_event_to_entry(ev, base)
            if not entry or not entry["name"]:
                continue
            dt = datetime.fromisoformat(entry["date"])
            if dt > horizon:
                past_horizon = True
                continue
            if dt < now - timedelta(hours=6):
                continue
            # "YEBBA @ Brooklyn Paramount" -> "YEBBA" (the venue is its own field)
            name = re.sub(r"\s+@\s+.+$", "", entry["name"]).strip() or entry["name"]
            entry["name"] = name
            entry["url"] = (entry.get("url") or base).split("?")[0]
            entry["category"] = "music"
            entry.pop("description", None)  # boilerplate "Artist at Venue at 2026-11-04T20:00:00-0500"
            key = (name.lower(), entry["date"][:13])
            if key in seen:
                continue
            seen.add(key)
            events.append(entry)
        if past_horizon:
            break
        time.sleep(0.4)
    return events


def scrape_eventbrite_pages(url, ua, pages=3):
    """Eventbrite topic/discovery page plus its next pages (?page=2..N); each page is ~20 events."""
    events = []
    seen = set()
    sep = "&" if "?" in url else "?"
    for page in range(1, pages + 1):
        target = url if page == 1 else f"{url}{sep}page={page}"
        try:
            batch = scrape_eventbrite_jsonld(target, ua)
        except Exception:
            if page == 1:
                raise
            break
        fresh = 0
        for e in batch:
            key = (e["name"].lower(), e.get("date"))
            if key in seen:
                continue
            seen.add(key)
            events.append(e)
            fresh += 1
        if not fresh:
            break
        time.sleep(5)
    return events


def _scrape_holiday_market(url, ua, name, default_venue, default_addr, schedule, desc, price="Free"):
    """Fetch detail page for an NYC holiday or Christmas market and emit scheduled dates
    with accurate start/end times, venue, address, description, and price."""
    ext_url = url
    p_desc = desc
    p_price = price
    venue = default_venue
    addr = default_addr
    try:
        soup = fetch_soup(url, ua or UA_CHROME, timeout=10)
        meta_desc = soup.find("meta", attrs={"property": "og:description"}) or soup.find("meta", attrs={"name": "description"})
        if meta_desc and meta_desc.get("content"):
            txt = re.sub(r"\s+", " ", meta_desc["content"]).strip()
            if len(txt) >= 40 and not p_desc:
                p_desc = txt[:300]
        loc = soup.find(attrs={"itemprop": "location"})
        if loc:
            v_el = loc.find(attrs={"itemprop": "name"})
            if v_el and v_el.get_text(strip=True):
                venue = v_el.get_text(strip=True)
            st_el = loc.find(attrs={"itemprop": "streetAddress"})
            ct_el = loc.find(attrs={"itemprop": "addressLocality"})
            if st_el or ct_el:
                parts = [p.get_text(strip=True) for p in (st_el, ct_el) if p and p.get_text(strip=True)]
                if parts:
                    addr = ", ".join(parts)
    except Exception:
        pass

    events = []
    for start_dt, end_dt in schedule:
        events.append({
            "name": name,
            "date": start_dt.astimezone(timezone.utc).isoformat(),
            "end": end_dt.astimezone(timezone.utc).isoformat(),
            "url": ext_url or url,
            "venue": venue,
            "address": addr,
            "price": p_price,
            "category": "markets",
            "description": p_desc,
        })
    return events


def scrape_bryant_park_winter_village(url, ua):
    """Bank of America Winter Village at Bryant Park — Oct 28, 2026 to Jan 3, 2027."""
    schedule = []
    cur = datetime(2026, 10, 28, tzinfo=EASTERN)
    end_d = datetime(2027, 1, 3, tzinfo=EASTERN)
    while cur <= end_d:
        open_h = 10 if cur.weekday() in (5, 6) else 11
        close_h = 16 if (cur.month == 12 and cur.day == 24) else 20
        schedule.append((cur.replace(hour=open_h, minute=0), cur.replace(hour=close_h, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Bank of America Winter Village at Bryant Park",
        default_venue="Bryant Park",
        default_addr="42nd St & 6th Ave, New York, NY 10018",
        schedule=schedule,
        desc="Over 180 custom-designed jewel box kiosks around Bryant Park's ice rink featuring local artisans, gifts, ornaments, and winter treats.",
        price="Free",
    )


def scrape_union_square_holiday_market(url, ua):
    """Union Square Holiday Market (Urbanspace) — Nov 12 to Dec 24, 2026 (closed Thanksgiving Nov 26)."""
    schedule = []
    cur = datetime(2026, 11, 12, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 24, tzinfo=EASTERN)
    while cur <= end_d:
        if (cur.month, cur.day) != (11, 26):
            wd = cur.weekday()
            open_h = 10 if wd == 5 else 11
            close_h = 16 if (cur.month, cur.day) == (12, 24) else (19 if wd == 6 else 20)
            schedule.append((cur.replace(hour=open_h, minute=0), cur.replace(hour=close_h, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Union Square Holiday Market",
        default_venue="Union Square Park",
        default_addr="E 14th St & Broadway, New York, NY 10003",
        schedule=schedule,
        desc="Urbanspace's flagship open-air European-style Christmas market at Union Square South with 185+ local makers, artists, and food stalls.",
        price="Free",
    )


def _parse_dance_nyc_detail(page_html):
    """Extract venue, company, and street address from a Dance/NYC event detail page."""
    soup = BeautifulSoup(page_html or "", "html.parser")
    box = soup.select_one(".event_details") or soup
    venue = company = location = address = None
    for p in box.find_all("p"):
        txt = p.get_text("\n", strip=True)
        if "Venue:" in txt or "Company:" in txt:
            m_v = re.search(r"Venue:\s*([^\n]+)", txt)
            m_c = re.search(r"Company:\s*([^\n]+)", txt)
            m_l = re.search(r"Location:\s*([^\n]+)", txt)
            if m_v:
                venue = m_v.group(1).strip()
            if m_c:
                company = m_c.group(1).strip()
            if m_l:
                location = m_l.group(1).strip()
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            if re.search(r",\s*NY\s*,?\s*\d{5}\b", ln) and "85 Delancey" not in txt:
                street = lines[i - 1] if i >= 1 and not lines[i - 1].startswith(("http", "Company:")) else ""
                if street and company and street.lower() == company.lower():
                    street = ""
                address = f"{street}, {ln}".strip(", ")
    return {"venue": venue or company, "company": company, "address": address or location}


def scrape_dance_nyc(url, ua, fetch_detail=None):
    """Dance/NYC Community Calendar — parses listing cards for organization/time and fetches
    one detail page per unique event slug for the venue name and street address."""
    u = url or "https://www.dance.nyc/for-audiences/community-calendar/"
    soup = fetch_soup(u, ua)
    fetch_detail = fetch_detail or (lambda du: fetch_text(du, headers={"User-Agent": ua or UA_CHROME})[1])
    raw_items = []
    slug_urls = {}
    for card in soup.select("div.event"):
        a = next((x for x in card.select("a[href*='/community-calendar/view/']") if x.get_text(strip=True)), None)
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        href = a.get("href") or ""
        ev_url = urljoin("https://www.dance.nyc", href)
        m_url = re.search(r"/community-calendar/view/([^/]+)/(\d{4}-\d{2}-\d{2})/?", ev_url)
        if not m_url:
            continue
        slug, day_str = m_url.group(1), m_url.group(2)
        slug_urls.setdefault(slug, ev_url)
        time_el = card.select_one(".event_time")
        time_txt = time_el.get_text(" ", strip=True) if time_el else ""
        org = None
        p = card.select_one(".event_details p") or card.find("p")
        if p:
            lines = [ln.strip() for ln in p.get_text("\n", strip=True).splitlines() if ln.strip()]
            if lines:
                org = lines[0]
        raw_items.append((slug, day_str, time_txt, title, ev_url, org))

    details = {}
    for slug, du in list(slug_urls.items())[:40]:
        try:
            details[slug] = _parse_dance_nyc_detail(fetch_detail(du))
        except SiteRefused:
            break
        except Exception:
            details[slug] = {}

    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    for slug, day_str, time_txt, title, ev_url, org in raw_items:
        det = details.get(slug) or {}
        venue = det.get("venue") or org
        addr = det.get("address")
        if venue and re.match(r"^(?:zoom|online)\b", venue.strip(), re.I):
            continue
        if addr and re.match(r"^(?:zoom|online)\b", addr.strip(), re.I):
            continue
        m_t = re.search(r"(\d{1,2}):(\d{2})\s*([ap]m)", time_txt, re.I)
        try:
            y, m, d = (int(x) for x in day_str.split("-"))
            if m_t:
                hh = int(m_t.group(1)) % 12 + (12 if m_t.group(3).lower() == "pm" else 0)
                mm = int(m_t.group(2))
                dt = datetime(y, m, d, hh, mm, tzinfo=EASTERN).astimezone(timezone.utc)
                time_unk = False
            else:
                dt = datetime(y, m, d, 0, 0, tzinfo=EASTERN).astimezone(timezone.utc)
                time_unk = True
        except ValueError:
            continue
        if dt < now and not time_unk:
            continue
        iso = dt.isoformat()
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        ev = {
            "name": title,
            "date": iso,
            "url": ev_url,
            "venue": venue,
            "address": addr,
            "price": None,
            "category": "dance",
        }
        if time_unk:
            ev["time_unknown"] = True
        events.append(ev)
    return events


_NYC_PLACE_RE = re.compile(
    r"\b(?:new york|manhattan|brooklyn|queens|bronx|staten island|harlem|astoria|long island city|flushing|"
    r"ridgewood|jackson heights|forest hills|sunnyside|woodside|jamaica|bayside|greenpoint|williamsburg|bushwick)\b",
    re.I,
)


def _parse_ifpa_tournament(page_html):
    """Address, start time (h, m) or None, and website from an IFPA tournament page."""
    soup = BeautifulSoup(page_html or "", "html.parser")
    out = {"address": None, "hm": None, "website": None}
    for label in soup.find_all(["span", "b"]):
        key = label.get_text(strip=True).lower()
        box = label.find_parent("div")
        val = box.find("h6") if box else None
        if not val:
            continue
        text = " ".join(val.get_text(" ", strip=True).split())
        if key == "address":
            out["address"] = text
        elif key == "start time":
            m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m", text, re.I)
            hm = (int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2) or 0)) if m else None
            out["hm"] = hm if hm != (0, 0) else None  # "12:00 am" is the form's empty value
    site = soup.find("a", string=re.compile(r"^\s*Website\s*$", re.I))
    if site and (site.get("href") or "").startswith("http"):
        out["website"] = site["href"]
    return out


def scrape_ifpa_nearby(url, ua, fetch_detail=None, max_details=40):
    """IFPA pinball tournaments near NYC (the calendar's "near location" search). The listing gives
    name, city and date; each tournament's page gives the street address and, sometimes, a start time."""
    fetch_detail = fetch_detail or (lambda u: fetch_text(u, headers={"User-Agent": ua or UA_CHROME})[1])
    soup = fetch_soup(url, ua or UA_CHROME)
    today = datetime.now(EASTERN).date()
    rows = []
    for item in soup.select("[id^=search_result_]"):
        a = item.select_one("h5 a[href*='tournaments/view.php']")
        line = item.select_one("p.mb-1 small")
        if not a or not line:
            continue
        parts = [p.strip() for p in line.get_text(" ", strip=True).split("|")]
        place = parts[0] if parts else ""
        if not _NYC_PLACE_RE.search(place):
            continue
        m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", " ".join(parts[1:]))
        if not m:
            continue
        try:
            day = datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
        except ValueError:
            continue
        if day < today:
            continue
        rows.append((day, a.get_text(" ", strip=True), urljoin("https://www.ifpapinball.com/", a["href"]), place))
    rows.sort()
    events = []
    for i, (day, name, t_url, place) in enumerate(rows):
        info = {}
        if i < max_details:
            try:
                info = _parse_ifpa_tournament(fetch_detail(t_url))
            except SiteRefused:
                max_details = i
            except Exception:
                info = {}
        hh, mm = info.get("hm") or (0, 0)
        dt = datetime(day.year, day.month, day.day, hh, mm, tzinfo=EASTERN)
        addr = (info.get("address") or place).replace(", United States", "")
        street = re.split(r",?\s+(?:New York|Brooklyn|Queens|Bronx|Staten Island)\b", addr)[0].strip(" ,")
        if not re.search(r"\b\d+[A-Za-z-]*\s+[A-Za-z]", street):  # no street address given (a ZIP isn't one): "(@ Red Hook)" in the name, else the borough
            at = re.search(r"@\s*([^)]+)", name)
            street = at.group(1).strip() if at else place.split(",")[0].strip()
        ev = {
            "name": name if re.search(r"pinball", name, re.I) else f"{name} (pinball tournament)",
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": t_url,
            "venue": street or place,
            "address": addr,
            "price": None,
            "category": "gaming",
        }
        if not info.get("hm"):
            ev["time_unknown"] = True
        events.append(ev)
    return events


_HOTHOUSE_NYC_RE = re.compile(r"manhattan|brooklyn|queens|bronx|staten island|harlem|village|alphabet city|soho|tribeca|chelsea", re.I)


def _hothouse_venue(name):
    """Hot House files venues as "Django (The)"; show them as "The Django"."""
    name = " ".join((name or "").split())
    m = re.match(r"^(.*?)\s*\((The)\)(.*)$", name)
    return f"The {m.group(1)}{m.group(3)}".strip() if m else name


def _parse_hothouse_day(html_text, day):
    """Events from one day of Hot House's calendar (the HTML its calendar-filter-artist call returns)."""
    soup = BeautifulSoup(html_text or "", "html.parser")
    events, seen = [], set()
    for box in soup.select(".hhj-sbox"):
        title = box.select_one(".hhj-sinfo h3")
        paras = box.select(".hhj-sinfo p")
        if not title or not paras:
            continue
        hood = paras[0].get_text(" ", strip=True)
        if not _HOTHOUSE_NYC_RE.search(hood):
            continue
        venue_a = box.select_one(".hhj-sinfo a.loca-map:not(.web-link)")
        venue = _hothouse_venue(venue_a.get_text(" ", strip=True) if venue_a else "")
        times = box.select(".hhj-sdate h6")
        m = re.search(r"(\d{1,2}):(\d{2})\s*([AP])M", times[-1].get_text(" ", strip=True) if times else "", re.I)
        if m:
            hh, mm = int(m.group(1)) % 12 + (12 if m.group(3).upper() == "P" else 0), int(m.group(2))
        else:
            hh = mm = 0
        link = box.find_parent().select_one("a.online-btn[href*='event_detail']") if box.find_parent() else None
        name = " ".join(title.get_text(" ", strip=True).split())
        key = (name.lower(), venue.lower(), hh, mm)
        if key in seen:
            continue
        seen.add(key)
        price_el = box.select_one(".event-cost p")
        price = price_el.get_text(" ", strip=True) if price_el else ""
        if re.match(r"(?i)free", price):
            price = "Free"
        dt = datetime(day.year, day.month, day.day, hh, mm, tzinfo=EASTERN)
        ev = {
            "name": name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": link["href"] if link else "https://www.hothousejazz.com/calendar",
            "venue": venue,
            "price": price or None,
            "category": "music",
        }
        if not m:
            ev["time_unknown"] = True
        events.append(ev)
    return events


def scrape_hothouse_jazz(url, ua, days=14, post=None):
    """Hot House Jazz Guide: NYC jazz listings, one calendar call per day (venues outside the five
    boroughs, which the guide also covers, are skipped)."""
    post = post or (lambda day_iso: _SESSION.post(
        "https://www.hothousejazz.com/calendar-filter-artist",
        data={"venue": "", "location": "", "Selected_Date_": day_iso, "selected_date": day_iso},
        headers={"User-Agent": ua or UA_CHROME, "X-Requested-With": "XMLHttpRequest"}, timeout=30).json())
    today = datetime.now(EASTERN).date()
    now = datetime.now(timezone.utc)
    events = []
    for i in range(days):
        day = today + timedelta(days=i)
        try:
            data = post(day.isoformat())
        except SiteRefused:
            break
        except Exception:
            continue
        for ev in _parse_hothouse_day((data or {}).get("data"), day):
            if ev.get("time_unknown") or datetime.fromisoformat(ev["date"]) >= now:
                events.append(ev)
    return events


_POSH_NO_PLACE_RE = re.compile(
    r"^\s*$|^(?:virtual|online|zoom|tba|tbd|no location|location (?:given|sent|revealed|tba)|secret location|private location|"
    r"address (?:sent|given|after)|dm for|\d{1,2}:\d{2})\b|\b(?:location given day of|sent (?:after|upon) (?:purchase|rsvp))\b",
    re.I)
# "Long Island City" is Queens and Elizabeth Street is Manhattan, so neither name alone means out of town.
_NOT_NYC_PLACE_RE = re.compile(r"\b(?:jersey city|hoboken|newark|paterson|weehawken|union city|yonkers|"
                               r"long branch|asbury park|nj|n\.j\.|new jersey|westchester|long island(?! city))\b", re.I)
POSH_PER_GROUP_DAY = 2


def scrape_posh_nyc(url, ua, get=None, max_pages=120):
    """Posh (posh.vip) parties near NYC from its explore API, this month's window. Skips listings with no
    real venue (virtual, "location given day of"), New Jersey ones, organizers that look like vendors
    (vendor_signals: boat cruises, the same promo repeated), and keeps at most two a day per organizer."""
    def _get(params):
        resp = _SESSION.get(url, params=params, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"},
                            timeout=20)
        resp.raise_for_status()
        return resp.json()

    get = get or _get
    raw, cursor = [], None
    for _ in range(max_pages):
        params = {"lat": 40.7128, "lng": -74.006, "timezone": "America/New_York", "when": "This Month"}
        if cursor is not None:
            params["cursor"] = cursor
        try:
            data = get(params)
        except Exception as exc:
            if not raw:
                raise  # nothing fetched: _scrape_one serves the last run's list
            # Keep the pages we have; flagging the host makes _scrape_one add last run's listings
            # for the rest instead of saving a short list.
            HOST_GATE.refuse(_host_of(url), f"failed after {len(raw)} listings: {type(exc).__name__}")
            break
        raw.extend(data.get("events") or [])
        cursor = data.get("nextCursor")
        if cursor is None:
            break
    return _posh_events_from_raw(raw)


# Posh refuses datacenter IPs (403 from GitHub Actions on the first request), so CI reads a
# snapshot taken from a home connection by scripts/snapshot_posh.py, run Mondays and Thursdays by launchd.
POSH_SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "posh_snapshot.json")
POSH_SNAPSHOT_MAX_AGE_DAYS = 7
POSH_SNAPSHOT_FIELDS = ("url", "title", "venueName", "startDate", "timezone", "groupName", "minTicketPrice")


def scrape_posh_snapshot(url, ua, path=None):
    """Posh NYC parties from the committed snapshot (see POSH_SNAPSHOT_FILE). A snapshot older than
    a week is reported as an error, so the source health summary shows the Mac job has stopped."""
    with open(path or POSH_SNAPSHOT_FILE, encoding="utf-8") as fh:
        snap = json.load(fh)
    taken = datetime.fromisoformat(str(snap.get("fetched_at")).replace("Z", "+00:00"))
    age = datetime.now(timezone.utc) - taken
    if age > timedelta(days=POSH_SNAPSHOT_MAX_AGE_DAYS):
        raise RuntimeError(f"Posh snapshot is {age.days} days old (scripts/snapshot_posh.py hasn't run)")
    return _posh_events_from_raw(snap.get("events") or [])


def _posh_events_from_raw(raw):
    """Posh explore-API listings -> events (shared by the live reader and the snapshot)."""
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=HORIZON_DAYS)
    by_group = collections.defaultdict(list)
    seen = set()
    for e in raw:
        slug = (e.get("url") or "").strip()
        venue = " ".join((e.get("venueName") or "").split())
        try:
            start = datetime.fromisoformat(str(e.get("startDate")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if not slug or slug in seen or not (now <= start <= horizon):
            continue
        if (e.get("timezone") or "America/New_York") != "America/New_York":
            continue
        if _POSH_NO_PLACE_RE.search(venue) or _NOT_NYC_PLACE_RE.search(venue):
            continue
        seen.add(slug)
        by_group[(e.get("groupName") or "").strip()].append((start, slug, venue, e))
    events = []
    for group, items in by_group.items():
        if group and vendor_signals(group, [it[3].get("title") for it in items]):
            continue
        per_day = collections.Counter()
        for start, slug, venue, e in sorted(items, key=lambda it: it[0]):
            day = start.astimezone(EASTERN).date()
            per_day[day] += 1
            if per_day[day] > POSH_PER_GROUP_DAY:
                continue
            try:
                p = None if e.get("minTicketPrice") is None else float(e["minTicketPrice"])
            except (TypeError, ValueError):
                p = None
            # The explore API only gives the cheapest ticket tier, and on Posh a $0 tier is usually
            # "Ladies free w/ RSVP" or "Free before 11pm" next to a paid general admission. So $0 says
            # nothing about what most people pay: leave the price blank rather than call it free.
            price = None if not p else f"${p:g}+"
            events.append({
                "name": " ".join((e.get("title") or "").split()),
                "date": start.isoformat(),
                "url": f"https://posh.vip/e/{slug}",
                "venue": venue,
                "price": price,
                "category": "party",
            })
    return events


def scrape_columbus_circle_holiday_market(url, ua):
    """Columbus Circle Holiday Market (Urbanspace) — Dec 1 to Dec 31, 2026 (closed Dec 25)."""
    schedule = []
    cur = datetime(2026, 12, 1, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 31, tzinfo=EASTERN)
    while cur <= end_d:
        if (cur.month, cur.day) != (12, 25):
            wd = cur.weekday()
            open_h = 10 if wd in (4, 5, 6) else 11
            close_h = 16 if (cur.month, cur.day) == (12, 24) else (20 if wd in (4, 5, 6) else 19)
            schedule.append((cur.replace(hour=open_h, minute=0), cur.replace(hour=close_h, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Columbus Circle Holiday Market",
        default_venue="Columbus Circle",
        default_addr="59th St & Central Park West, New York, NY 10019",
        schedule=schedule,
        desc="Open-air holiday market at the southwest entrance to Central Park with 100+ artisan booths, handcrafted gifts, glühwein, and hot chocolate.",
        price="Free",
    )


def scrape_grand_central_holiday_fair(url, ua):
    """Grand Central Holiday Fair in Vanderbilt Hall — Nov 9 to Dec 24, 2026 (closed Nov 26)."""
    schedule = []
    cur = datetime(2026, 11, 9, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 24, tzinfo=EASTERN)
    while cur <= end_d:
        if (cur.month, cur.day) != (11, 26):
            wd = cur.weekday()
            christmas_week = cur.month == 12 and 17 <= cur.day <= 23  # 10AM-8PM every day
            open_h = 11 if (wd == 6 and not christmas_week) else 10
            if christmas_week:
                close_h = 20
            else:
                close_h = 18 if (wd == 6 or (cur.month, cur.day) == (12, 24)) else 19
            schedule.append((cur.replace(hour=open_h, minute=0), cur.replace(hour=close_h, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Grand Central Holiday Fair",
        default_venue="Grand Central Terminal (Vanderbilt Hall)",
        default_addr="89 E 42nd St, New York, NY 10017",
        schedule=schedule,
        desc="NYC's longest-running indoor holiday fair inside historic Vanderbilt Hall at Grand Central Terminal, featuring 36+ curated local artisans.",
        price="Free",
    )


def scrape_macys_holiday_square(url, ua):
    """Macy's Holiday Square Market (Urbanspace Herald Square) — Nov 12, 2026 to Jan 2, 2027."""
    schedule = []
    cur = datetime(2026, 11, 12, tzinfo=EASTERN)
    end_d = datetime(2027, 1, 2, tzinfo=EASTERN)
    while cur <= end_d:
        if (cur.month, cur.day) not in ((11, 26), (12, 25)):
            close_h = 16 if (cur.month, cur.day) == (12, 24) else 20
            schedule.append((cur.replace(hour=11, minute=0), cur.replace(hour=close_h, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Macy's Holiday Square Market (Herald Square)",
        default_venue="Herald Square",
        default_addr="Broadway between 32nd & 36th St, New York, NY 10001",
        schedule=schedule,
        desc="Open-air Urbanspace holiday market along Broadway in Herald Square outside Macy's flagship store with festive food stalls and gift vendors.",
        price="Free",
    )


def scrape_oculus_holiday_market(url, ua):
    """Holiday Market at The Oculus (Westfield World Trade Center) — Nov 20, 2026 to Jan 2, 2027."""
    schedule = []
    cur = datetime(2026, 11, 20, tzinfo=EASTERN)
    end_d = datetime(2027, 1, 2, tzinfo=EASTERN)
    while cur <= end_d:
        if (cur.month, cur.day) != (12, 25):
            open_h = 11 if cur.weekday() == 6 else 10
            close_h = 19 if cur.weekday() == 6 else 20
            schedule.append((cur.replace(hour=open_h, minute=0), cur.replace(hour=close_h, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Holiday Market at The Oculus",
        default_venue="The Oculus at World Trade Center",
        default_addr="185 Greenwich St, New York, NY 10007",
        schedule=schedule,
        desc="Indoor winter village and holiday shopping market on the main floor of The Oculus in Lower Manhattan with 20+ curated gift shops and photo ops.",
        price="Free",
    )


def scrape_fad_market_empire_stores(url, ua):
    """FAD Market Holiday Pop-Up at Empire Stores in DUMBO — Daily Nov 30 to Dec 20, 2026."""
    schedule = []
    cur = datetime(2026, 11, 30, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 20, tzinfo=EASTERN)
    while cur <= end_d:
        schedule.append((cur.replace(hour=11, minute=0), cur.replace(hour=18, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="FAD Market Holiday Pop-Up at Empire Stores",
        default_venue="Empire Stores",
        default_addr="55 Water St, Brooklyn, NY 11201",
        schedule=schedule,
        desc="FAD Market's DUMBO waterfront holiday market inside historic Empire Stores, showcasing rotating independent makers, jewelry, apparel, and home goods.",
        price="Free",
    )


def scrape_fad_market_cobble_hill(url, ua):
    """FAD Market Holiday Pop-Up at St. Paul's Church in Cobble Hill — Dec weekends."""
    days = [(2026, 12, 5), (2026, 12, 6), (2026, 12, 12), (2026, 12, 13), (2026, 12, 19), (2026, 12, 20)]
    schedule = [
        (datetime(y, m, d, 11, 0, tzinfo=EASTERN), datetime(y, m, d, 18, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="FAD Market Holiday Pop-Up at St. Paul's (Cobble Hill)",
        default_venue="St. Paul's Church Cobble Hill",
        default_addr="190 Court St, Brooklyn, NY 11201",
        schedule=schedule,
        desc="Weekend holiday makers market in Cobble Hill featuring 50+ independent designers, small-batch foods, ceramics, and handcrafted gifts.",
        price="Free",
    )


def scrape_fad_market_invisible_dog(url, ua):
    """FAD Market Holiday Pop-Up at The Invisible Dog Art Center in Boerum Hill — Dec weekends."""
    days = [(2026, 12, 5), (2026, 12, 6), (2026, 12, 12), (2026, 12, 13), (2026, 12, 19), (2026, 12, 20)]
    schedule = [
        (datetime(y, m, d, 11, 0, tzinfo=EASTERN), datetime(y, m, d, 18, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="FAD Market Holiday Pop-Up at The Invisible Dog",
        default_venue="The Invisible Dog Art Center",
        default_addr="51 Bergen St, Brooklyn, NY 11201",
        schedule=schedule,
        desc="Curated fashion, art, and design holiday market inside Boerum Hill's historic factory-turned-art-center with 50+ local makers.",
        price="Free",
    )


def scrape_wallabout_wonderland(url, ua):
    """Wallabout Wonderland Holiday Market at Brooklyn Navy Yard (Duggal Greenhouse)."""
    schedule = [
        (datetime(2026, 12, 5, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 17, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 6, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 17, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Wallabout Wonderland Holiday Market at Brooklyn Navy Yard",
        default_venue="Brooklyn Navy Yard (Duggal Greenhouse)",
        default_addr="63 Flushing Ave, Brooklyn, NY 11205",
        schedule=schedule,
        desc="Annual Brooklyn Navy Yard holiday bazaar with 150+ local Brooklyn vendors, food trucks, family workshops, and DJ sets inside the Duggal Greenhouse.",
        price="Free",
    )


def scrape_brooklyn_flea_holiday_dumbo(url, ua):
    """Brooklyn Flea Holiday Market under the DUMBO Archway — Sat & Sun Nov 14 to Dec 20, 2026."""
    schedule = []
    cur = datetime(2026, 11, 14, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 20, tzinfo=EASTERN)
    while cur <= end_d:
        if cur.weekday() in (5, 6):
            schedule.append((cur.replace(hour=10, minute=0), cur.replace(hour=17, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Brooklyn Flea Holiday Market at DUMBO Archway",
        default_venue="Brooklyn Flea (DUMBO Archway)",
        default_addr="80 Pearl St, Brooklyn, NY 11201",
        schedule=schedule,
        desc="Weekend vintage, antique, and artisan holiday market under the Manhattan Bridge Archway in DUMBO with 50+ collectors and makers.",
        price="Free",
    )


def scrape_chelsea_flea_holiday(url, ua):
    """Chelsea Flea Holiday Market — Sat & Sun Nov 14 to Dec 20, 2026."""
    schedule = []
    cur = datetime(2026, 11, 14, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 20, tzinfo=EASTERN)
    while cur <= end_d:
        if cur.weekday() in (5, 6):
            schedule.append((cur.replace(hour=8, minute=0), cur.replace(hour=16, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Chelsea Flea Holiday Market",
        default_venue="Chelsea Flea",
        default_addr="29 W 25th St, New York, NY 10001",
        schedule=schedule,
        desc="Open-air weekend holiday flea market in Chelsea with 50+ antique dealers, vintage fashion vendors, and local makers.",
        price="Free",
    )


def scrape_grand_bazaar_holiday(url, ua):
    """Grand Bazaar NYC Holiday Market on the Upper West Side — Sundays Nov 29 to Dec 20, 2026."""
    days = [(2026, 11, 29), (2026, 12, 6), (2026, 12, 13), (2026, 12, 20)]
    schedule = [
        (datetime(y, m, d, 10, 0, tzinfo=EASTERN), datetime(y, m, d, 17, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Grand Bazaar NYC Holiday Market",
        default_venue="Grand Bazaar NYC",
        default_addr="100 W 77th St, New York, NY 10024",
        schedule=schedule,
        desc="Indoor and outdoor Sunday holiday bazaar on the Upper West Side featuring 150+ hand-picked artisans, vintage dealers, and artisanal food stalls.",
        price="Free",
    )


def scrape_japan_fes(url, ua):
    """JAPAN Fes NYC — Scrapes the official season schedule from japanfes.com."""
    year = datetime.now(EASTERN).year
    target_url = f"https://www.japanfes.com/{year}"
    try:
        soup = fetch_soup(target_url, ua)
    except Exception:
        try:
            soup = fetch_soup("https://www.japanfes.com/events", ua)
        except Exception:
            return []

    events = []
    seen = set()
    mon_map = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }

    for a in soup.find_all("a"):
        txt = a.get_text(" ", strip=True)
        m = re.match(
            r"(?i)(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s*\|\s*JAPAN Fes New York\s*@\s*([^→\n]+)",
            txt,
        )
        if not m:
            continue
        mon_str, day_str, neighborhood = m.groups()
        neighborhood = re.sub(r"(?i)\s*read\s*more.*", "", neighborhood).strip()
        mon = mon_map.get(mon_str[:3].lower())
        if not mon:
            continue
        day = int(day_str)
        event_key = (year, mon, day, neighborhood.lower())
        if event_key in seen:
            continue
        seen.add(event_key)

        link = a.get("href", "")
        if link and not link.startswith("http"):
            link = "https://www.japanfes.com" + link

        try:
            dt = datetime(year, mon, day, 10, 0, tzinfo=EASTERN)
            end_dt = datetime(year, mon, day, 18, 0, tzinfo=EASTERN)
        except ValueError:
            continue

        venue_name = f"JAPAN Fes NYC ({neighborhood})"
        events.append({
            "name": venue_name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "end": end_dt.astimezone(timezone.utc).isoformat(),
            "venue": "W 40th St (5th to 6th Ave)" if "midtwon" in neighborhood.lower() or "midtown" in neighborhood.lower() else venue_name,
            "url": link or target_url,
            "price": "Free",
            "category": "food",
            "description": "NYC's premier outdoor Japanese street food festival featuring 800+ vendors throughout the season with authentic ramen, wagyu, takoyaki, matcha treats, and street specialties.",
        })
    return events


def scrape_livewhale_json(url, ua, default_venue="NYU", default_address="60 Washington Sq S, New York, NY 10012", default_category="community"):
    """LiveWhale /live/json/events/paginate/50 feed (used by NYU Events & Kimmel Center)."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=15)
    resp.raise_for_status()
    payload = resp.json()
    items = payload.get("data") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    for item in items or []:
        title = html.unescape((item.get("title") or "").strip())
        raw_dt = (item.get("date_utc") or "").strip()
        if not title or not raw_dt:
            continue
        if is_standing_exhibit({"name": title, "url": item.get("url") or ""}):
            continue
        try:
            dt = datetime.fromisoformat(raw_dt.replace(" ", "T")).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if dt < now:
            continue
        ev_url = item.get("url") or url
        loc = html.unescape((item.get("location") or "").strip()) or default_venue
        if re.search(r"(?i)\b(online|virtual|zoom)\b", loc):
            continue
        cost = html.unescape(str(item.get("cost") or "")).strip()
        price = "Free" if cost.lower() in ("free", "0", "$0") else (cost or None)
        iso = dt.isoformat()
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title,
            "date": iso,
            "url": ev_url,
            "venue": loc,
            "address": default_address,
            "price": price,
            "category": guess_category(title, default_category, venue=loc),
        })
    return events


def scrape_the_town_hall(url, ua):
    """The Town Hall (123 W 43rd St) — parses Next.js RSC event payload on /events."""
    u = url or "https://www.thetownhall.org/events"
    resp = _SESSION.get(u, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', resp.text, re.S)
    parts = []
    for c in chunks:
        try:
            parts.append(json.loads(f'"{c}"'))
        except ValueError:
            continue
    blob = "".join(parts)
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    pat = re.compile(
        # Titles may hold escaped quotes: JOHN SCOFIELD'S \"ELECTROSPECTIVE\"
        r'"title":\{"rendered":"((?:[^"\\]|\\.)+)"\},"slug":"([^"]+)","meta_box":\{"ticketmaster_id":[^}]*"dates":(\[[^\]]+\])'
    )
    for m in pat.finditer(blob):
        raw_title, slug, dates_json = m.groups()
        try:
            raw_title = json.loads(f'"{raw_title}"')
        except ValueError:
            pass
        title = html.unescape(raw_title).strip()
        if not title or "town hall caf" in title.lower():
            continue
        try:
            dates = json.loads(dates_json)
        except ValueError:
            continue
        ev_url = f"https://www.thetownhall.org/event/{slug}"
        for d_obj in dates:
            raw_dt = (d_obj.get("date") or "").strip()
            if not raw_dt:
                continue
            try:
                dt = datetime.fromisoformat(raw_dt).replace(tzinfo=EASTERN).astimezone(timezone.utc)
            except ValueError:
                continue
            if dt < now:
                continue
            iso = dt.isoformat()
            key = (title.lower(), iso)
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title,
                "date": iso,
                "url": ev_url,
                "venue": "The Town Hall",
                "address": "123 W 43rd St, New York, NY 10036",
                "price": None,
                "category": guess_category(title, "music", venue="The Town Hall"),
            })
    return events


# Annual conventions and expos (ported from Boston): one small site each, read for the next
# edition's dates and, when the site lists them, each day's hours ("Saturday 10am - 7pm").
# Keyed by the page read first; "pages" are all read and their text joined. The Javits Center's
# own calendar refuses scripts (HTTP 429), so each show's site is read instead.
JAVITS = ("Javits Center", "429 11th Ave, New York, NY 10001")
CONVENTION_SITES = {
    "https://www.newyorkcomiccon.com/": {
        "name": "New York Comic Con", "pages": ["https://www.newyorkcomiccon.com/"],
        "venue": JAVITS[0], "address": JAVITS[1], "category": "art",
        "description": "The East Coast's biggest pop-culture convention: comics, film and TV panels, cosplay, artist alley and exclusives across the Javits Center.",
    },
    "https://animenyc.com/faq/": {
        "name": "Anime NYC", "pages": ["https://animenyc.com/faq/"],
        "venue": JAVITS[0], "address": JAVITS[1], "category": "art",
        "description": "The East Coast's biggest anime convention: premieres, guests from Japan, concerts, cosplay and a huge exhibit hall at the Javits Center.",
    },
    "https://www.nyboatshow.com/show-info": {
        "name": "New York Boat Show", "pages": ["https://www.nyboatshow.com/show-info"],
        "venue": JAVITS[0], "address": JAVITS[1], "category": "community",
        "description": "Hundreds of boats, from paddleboards to yachts, plus seminars and gear at the Javits Center.",
    },
}

_CON_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
# "October 08 - 11, 2026", "AUG. 26-29, 2027", "January 20-24, 2027", "March 30 - April 2, 2027"
_CON_RANGE_RE = re.compile(
    rf"\b({_CON_MONTH})\s+(\d{{1,2}})\s*(?:[-–—]|to|through|thru)\s*(?:({_CON_MONTH})\s+)?(\d{{1,2}}),?\s*(20\d\d)\b",
    re.I)
_CON_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_CON_DAY = r"(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?"
_CON_CLOCK = r"(\d{1,2})(?::(\d\d))?\s*([ap])\.?\s*m\.?"
_CON_HOURS_RE = re.compile(
    rf"\b{_CON_DAY}(?:\s*(?:[-–]|through|thru|to)\s*{_CON_DAY})?\s*:?\s*{_CON_CLOCK}\s*(?:[-–—]|to)\s*{_CON_CLOCK}",
    re.I)


def _con_month(word):
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(word[:3].lower()) + 1


def _con_minutes(h, m, ap):
    return int(h) % 12 * 60 + (720 if ap.lower() == "p" else 0) + int(m or 0)


def parse_convention_text(text, today=None):
    """(first_day, last_day, {weekday: (open_min, close_min)}) for the next edition named in a
    convention site's text, or None. The run is the first date range that hasn't ended yet."""
    today = today or datetime.now(EASTERN).date()
    run = None
    for m in _CON_RANGE_RE.finditer(text):
        mon1, d1, mon2, d2, yr = m.groups()
        try:
            start = date(int(yr), _con_month(mon1), int(d1))
            end = date(int(yr), _con_month(mon2 or mon1), int(d2))
        except ValueError:
            continue
        if end < start:
            end = date(end.year + 1, end.month, end.day)
        if end >= today and (end - start).days <= 10:
            run = (start, end)
            break
    if not run:
        return None
    hours = {}
    for m in _CON_HOURS_RE.finditer(text):
        day1, day2, h1, m1, a1, h2, m2, a2 = m.groups()
        i, j = _CON_DAYS.index(day1[:3].lower()), _CON_DAYS.index((day2 or day1)[:3].lower())
        opens, closes = _con_minutes(h1, m1, a1), _con_minutes(h2, m2, a2)
        if closes <= opens:
            continue
        for k in range(i, (j if j >= i else j + 7) + 1):
            hours.setdefault(k % 7, (opens, closes))  # first listing wins (the page's main hours box)
    return run[0], run[1], hours


def scrape_convention_site(url, ua):
    """The next edition of a convention as one listing from opening day to the last day's close,
    which the calendar shows on each day ("thru Sun Oct 10" / "Final day")."""
    conf = CONVENTION_SITES.get(url)
    if not conf:
        return []
    texts = []
    for page in conf["pages"]:
        try:
            texts.append(fetch_soup(page, ua).get_text(" "))
        except Exception as err:
            if page == url:
                raise
            print(f"  convention page skipped ({page}): {err}")
    parsed = parse_convention_text(re.sub(r"\s+", " ", " ".join(texts)))
    if not parsed:
        return []
    first, last, hours = parsed
    opens, _ = hours.get(first.weekday(), (10 * 60, 0))
    _, closes = hours.get(last.weekday(), (0, 18 * 60))
    start = datetime(first.year, first.month, first.day, tzinfo=EASTERN) + timedelta(minutes=opens)
    end = datetime(last.year, last.month, last.day, tzinfo=EASTERN) + timedelta(minutes=closes)
    ev = {
        "name": conf["name"], "venue": conf["venue"], "address": conf["address"], "url": url,
        "category": conf["category"], "price": None, "description": conf.get("description"),
        "date": start.isoformat(), "end": end.isoformat(),
    }
    if first.weekday() not in hours:
        ev["time_unknown"] = True  # the site gave dates but no hours
    return [ev]


def scrape_ny_tattoo_convention(url, ua):
    """The New York Tattoo Convention (Duggal Greenhouse): one event per day, using the per-day
    hours and the schema.org Festival block on the official site, so next year's dates are picked up."""
    soup = fetch_soup(url, ua)
    html = str(soup)
    text = soup.get_text(" ", strip=True)
    start = end = None
    for blob in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.S):
        try:
            data = json.loads(blob)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") in ("Festival", "Event") and data.get("startDate"):
            start, end = data["startDate"][:10], (data.get("endDate") or data["startDate"])[:10]
            break
    if not start:
        return []
    tix = "https://www.thenewyorktattooconvention.com/"
    hours = {}
    for m in re.finditer(r"(?i)(Friday|Saturday|Sunday|Thursday)\s+[A-Za-z]+\s+(\d{1,2})\s+(\d{1,2}):(\d\d)\s*([ap])m?\s*(?:to|-|–)\s*(\d{1,2}):(\d\d)\s*([ap])m?", text):
        _, d, h1, m1, a1, h2, m2, a2 = m.groups()
        def _h(h, ap):
            h = int(h) % 12
            return h + (12 if ap.lower() == "p" else 0)
        hours[int(d)] = (_h(h1, a1), int(m1), _h(h2, a2), int(m2))
    events = []
    day = datetime.strptime(start, "%Y-%m-%d").date()
    last = datetime.strptime(end, "%Y-%m-%d").date()
    while day <= last:
        h1, m1, h2, m2 = hours.get(day.day, (11, 0, 20, 0))
        dt = datetime(day.year, day.month, day.day, h1, m1, tzinfo=EASTERN)
        en = datetime(day.year, day.month, day.day, h2, m2, tzinfo=EASTERN)
        events.append({
            "name": f"The New York Tattoo Convention {day.year} ({day.strftime('%A')})",
            "date": dt.astimezone(timezone.utc).isoformat(),
            "end": en.astimezone(timezone.utc).isoformat(),
            "venue": "Duggal Greenhouse (Brooklyn Navy Yard)",
            "address": "63 Flushing Ave, Brooklyn, NY 11205",
            "url": tix,
            "price": "",
            "category": "art",
            "description": "320+ tattoo artists, 20+ vendors, live music, burlesque, drag, food trucks and a full bar at the Brooklyn Navy Yard.",
        })
        day += timedelta(days=1)
    return events


def scrape_renegade_craft_fair_nyc(url, ua):
    """Renegade Craft Fair NYC Winter & Holiday Editions at Metropolitan Pavilion."""
    year = datetime.now(EASTERN).year
    try:
        soup = fetch_soup(url, ua)
        text = soup.get_text(" ", strip=True)
        mon_map = {"november": 11, "nov": 11, "december": 12, "dec": 12, "spring": 5, "fall": 9}
        pairs = re.findall(r"(?i)(November|December|Nov|Dec)\s+(\d{1,2})\s*[\+\-–&]\s*(\d{1,2})", text)
        schedule = []
        for mon_name, d1, d2 in pairs:
            m = mon_map.get(mon_name.lower())
            if m:
                for d in (int(d1), int(d2)):
                    try:
                        schedule.append((
                            datetime(year, m, d, 11, 0, tzinfo=EASTERN),
                            datetime(year, m, d, 17, 0, tzinfo=EASTERN)
                        ))
                    except ValueError:
                        pass
        if schedule:
            return _scrape_holiday_market(
                url, ua,
                name="Renegade Craft Fair NYC Holiday Market",
                default_venue="Metropolitan Pavilion",
                default_addr="125 W 18th St, New York, NY 10011",
                schedule=schedule,
                desc="Curated indie craft and design fair at Chelsea's Metropolitan Pavilion with 170+ contemporary makers, ceramics, prints, jewelry, and apothecary goods.",
                price="Free",
            )
    except Exception:
        pass
    # Fallback to standard annual weekend dates if remote page markup shifts
    days = [(year, 11, 14), (year, 11, 15), (year, 12, 5), (year, 12, 6)]
    schedule = [
        (datetime(y, m, d, 11, 0, tzinfo=EASTERN), datetime(y, m, d, 17, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Renegade Craft Fair NYC Holiday Market",
        default_venue="Metropolitan Pavilion",
        default_addr="125 W 18th St, New York, NY 10011",
        schedule=schedule,
        desc="Curated indie craft and design fair at Chelsea's Metropolitan Pavilion with 170+ contemporary makers, ceramics, prints, jewelry, and apothecary goods.",
        price="Free",
    )


def scrape_crafts_at_the_cathedral(url, ua):
    """Crafts at the Cathedral Holiday Fair at Cathedral of St. John the Divine."""
    schedule = [
        (datetime(2026, 12, 4, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 4, 19, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 5, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 18, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 6, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 17, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Crafts at the Cathedral Holiday Fair",
        default_venue="Cathedral of St. John the Divine",
        default_addr="1047 Amsterdam Ave, New York, NY 10025",
        schedule=schedule,
        desc="Fine craft and holiday artisan fair inside the nave of the Cathedral of St. John the Divine in Morningside Heights with 70+ juried makers.",
        price="$10",
    )


def scrape_oddities_flea_holiday(url, ua):
    """The Oddities Flea Market: Holiday Edition at Metropolitan Pavilion."""
    schedule = [
        (datetime(2026, 12, 12, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 18, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 13, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 18, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="The Oddities Flea Market: Holiday Edition",
        default_venue="Metropolitan Pavilion",
        default_addr="125 W 18th St, New York, NY 10011",
        schedule=schedule,
        desc="Three floors of curiosities, macabre art, dark jewelry, natural history specimens, and unusual holiday gifts at the Metropolitan Pavilion.",
        price="$25",
    )


def scrape_church_of_sweden_julbutik(url, ua):
    """Church of Sweden Christmas Market (Julbutik) in Midtown — Wed–Sun Nov 20 to Dec 20, 2026."""
    schedule = []
    cur = datetime(2026, 11, 20, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 20, tzinfo=EASTERN)
    while cur <= end_d:
        if cur.weekday() in (2, 3, 4, 5, 6) and (cur.month, cur.day) != (11, 26):
            schedule.append((cur.replace(hour=12, minute=0), cur.replace(hour=18, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Church of Sweden Christmas Market (Julbutik)",
        default_venue="Church of Sweden New York",
        default_addr="5 E 48th St, New York, NY 10017",
        schedule=schedule,
        desc="Traditional Swedish Julbutik Christmas bazaar in Midtown with Scandinavian crafts, Dala horses, ornaments, lingonberry treats, glögg, and cardamom buns.",
        price="Free",
    )


def scrape_norwegian_seamens_julemarked(url, ua):
    """Norwegian Seamen's Church Annual Christmas Market (Julemarked) in Turtle Bay."""
    days = [(2026, 11, 19), (2026, 11, 20), (2026, 11, 21), (2026, 11, 22)]
    schedule = [
        (datetime(y, m, d, 12, 0, tzinfo=EASTERN), datetime(y, m, d, 19, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Norwegian Seamen's Church Christmas Market (Julemarked)",
        default_venue="Norwegian Seamen's Church",
        default_addr="317 E 52nd St, New York, NY 10022",
        schedule=schedule,
        desc="Annual Norwegian Julemarked Christmas fair in Midtown East with Nordic knitwear, trolls, chocolates, open-faced sandwiches, and fresh heart waffles.",
        price="Free",
    )


def scrape_harlem_night_market(url, ua):
    """Harlem Night Market Holiday Edition at La Marqueta — Saturdays Dec 5, 12, 19, 2026."""
    days = [(2026, 12, 5), (2026, 12, 12), (2026, 12, 19)]
    schedule = [
        (datetime(y, m, d, 15, 0, tzinfo=EASTERN), datetime(y, m, d, 19, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Harlem Night Market Holiday Edition at La Marqueta",
        default_venue="La Marqueta",
        default_addr="1590 Park Ave, New York, NY 10029",
        schedule=schedule,
        desc="East Harlem's festive holiday night market under the Park Avenue viaduct at La Marqueta with 50+ Uptown makers, food vendors, DJs, and trolley rides.",
        price="Free",
    )


def scrape_mcny_holiday_market(url, ua):
    """Museum of the City of New York x Brooklyn Pop-Up Holiday Market."""
    schedule = [
        (datetime(2026, 12, 5, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 17, 30, tzinfo=EASTERN)),
        (datetime(2026, 12, 6, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 17, 30, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Museum of the City of New York Holiday Artisans Market",
        default_venue="Museum of the City of New York",
        default_addr="1220 5th Ave, New York, NY 10029",
        schedule=schedule,
        desc="Brooklyn Pop-Up's holiday artisan fair inside the Museum of the City of New York on Fifth Avenue with 30+ local designers, artists, and makers.",
        price="Free",
    )


def scrape_williamsburg_winter_village(url, ua):
    """Williamsburg Winter Village Holiday Market at Bk Backyard Bar — Dec weekends."""
    days = [(2026, 12, 5), (2026, 12, 6), (2026, 12, 12), (2026, 12, 13), (2026, 12, 19), (2026, 12, 20)]
    schedule = [
        (datetime(y, m, d, 12, 0, tzinfo=EASTERN), datetime(y, m, d, 18, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Williamsburg Winter Village Holiday Market at Bk Backyard",
        default_venue="Bk Backyard Bar",
        default_addr="151 Banker St, Brooklyn, NY 11222",
        schedule=schedule,
        desc="Festive Williamsburg winter village with 25+ local vendor booths, holiday trees, spiked hot cocoa, mulled wine, and curling lanes.",
        price="Free",
    )


def scrape_city_point_holiday_market(url, ua):
    """City Point Holiday Market & BKLYN Holiday-Topia in Downtown Brooklyn."""
    days = [
        (2026, 11, 28), (2026, 11, 29),
        (2026, 12, 5), (2026, 12, 6),
        (2026, 12, 12), (2026, 12, 13),
        (2026, 12, 19), (2026, 12, 20),
    ]
    schedule = [
        (datetime(y, m, d, 11, 0, tzinfo=EASTERN), datetime(y, m, d, 18, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="City Point Holiday Market & BKLYN Holiday-Topia",
        default_venue="City Point",
        default_addr="445 Albee Square W, Brooklyn, NY 11201",
        schedule=schedule,
        desc="Downtown Brooklyn weekend holiday craft market and family celebration at City Point and DeKalb Market Hall with Brooklyn makers and holiday activities.",
        price="Free",
    )


def scrape_arts_gowanus_holiday_bazaar(url, ua):
    """Arts Gowanus Holiday Art Bazaar — Dec 9 to Dec 13, 2026."""
    days = [(2026, 12, 9), (2026, 12, 10), (2026, 12, 11), (2026, 12, 12), (2026, 12, 13)]
    schedule = [
        (datetime(y, m, d, 12, 0, tzinfo=EASTERN), datetime(y, m, d, 18, 0, tzinfo=EASTERN))
        for y, m, d in days
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Arts Gowanus Holiday Art Bazaar",
        default_venue="Arts Gowanus",
        default_addr="540 President St, Brooklyn, NY 11215",
        schedule=schedule,
        desc="Five-day Gowanus holiday art market produced with Brooklyn Pop-Up, featuring original affordable artwork, prints, ceramics, and gifts by local artists.",
        price="Free",
    )


def scrape_red_hook_holiday_market(url, ua):
    """Red Hook Holiday Market at Hook Studio — Dec 12 & 13, 2026."""
    schedule = [
        (datetime(2026, 12, 12, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 18, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 13, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 18, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Red Hook Holiday Market at Hook Studio",
        default_venue="Hook Studio",
        default_addr="161 Dikeman St, Brooklyn, NY 11231",
        schedule=schedule,
        desc="Waterfront neighborhood holiday market at Hook Studio in Red Hook featuring 50+ Brooklyn artisans, woodworkers, ceramicists, and local food purveyors.",
        price="Free",
    )


def scrape_made_bush_terminal_holiday(url, ua):
    """MADE Bush Terminal Holiday Market in Sunset Park — Dec 19 & 20, 2026."""
    schedule = [
        (datetime(2026, 12, 19, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 19, 18, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 20, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 20, 18, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="MADE Bush Terminal Holiday Market",
        default_venue="MADE Bush Terminal",
        default_addr="43 51st St, Brooklyn, NY 11232",
        schedule=schedule,
        desc="Sunset Park waterfront holiday makers market at MADE Bush Terminal with 60+ local vendors, live music, and family craft stations.",
        price="Free",
    )


def scrape_artists_and_fleas_holiday(url, ua):
    """Artists & Fleas Williamsburg Holiday Market — Sat & Sun Nov 14 to Dec 20, 2026."""
    schedule = []
    cur = datetime(2026, 11, 14, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 20, tzinfo=EASTERN)
    while cur <= end_d:
        if cur.weekday() in (5, 6):
            schedule.append((cur.replace(hour=11, minute=0), cur.replace(hour=18, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Artists & Fleas Williamsburg Holiday Market",
        default_venue="Artists & Fleas Williamsburg",
        default_addr="70 N 7th St, Brooklyn, NY 11249",
        schedule=schedule,
        desc="Weekend indoor holiday edition of Williamsburg's iconic maker and vintage market with 50+ independent designers, collectors, and gift booths.",
        price="Free",
    )


def scrape_astoria_holiday_market(url, ua):
    """Astoria Market Holiday Artisan Fair at Bohemian Hall & Beer Garden — Sundays Dec 6 & 13, 2026."""
    schedule = [
        (datetime(2026, 12, 6, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 18, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 13, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 18, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Astoria Market Holiday Artisan Fair at Bohemian Hall",
        default_venue="Bohemian Hall & Beer Garden",
        default_addr="29-19 24th Ave, Astoria, NY 11102",
        schedule=schedule,
        desc="Queens' beloved holiday artisan market inside the main hall of Bohemian Hall & Beer Garden with handmade gifts, baked goods, vintage finds, and mulled wine.",
        price="Free",
    )


def scrape_queens_craft_brigade_holiday(url, ua):
    """Queens Craft Brigade Holiday Market in Astoria — Sun Dec 6, 2026."""
    schedule = [
        (datetime(2026, 12, 6, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 17, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Queens Craft Brigade Holiday Market",
        default_venue="Katch Astoria",
        default_addr="31-19 Newtown Ave, Astoria, NY 11102",
        schedule=schedule,
        desc="Monthly Queens makers market's annual holiday edition in Astoria featuring 30+ Queens-based artists, illustrators, jewelers, and crafters.",
        price="Free",
    )


def scrape_culture_lab_lic_holiday_market(url, ua):
    """Culture Lab LIC Holiday Art & Makers Market — Thu–Sun Nov 19 to Dec 13, 2026."""
    schedule = []
    cur = datetime(2026, 11, 19, tzinfo=EASTERN)
    end_d = datetime(2026, 12, 13, tzinfo=EASTERN)
    while cur <= end_d:
        if cur.weekday() in (3, 4, 5, 6) and (cur.month, cur.day) != (11, 26):
            open_h = 14 if cur.weekday() in (5, 6) else 17
            schedule.append((cur.replace(hour=open_h, minute=0), cur.replace(hour=21, minute=0)))
        cur += timedelta(days=1)
    return _scrape_holiday_market(
        url, ua,
        name="Culture Lab LIC Holiday Art & Makers Market",
        default_venue="Culture Lab LIC",
        default_addr="5-25 46th Ave, Long Island City, NY 11101",
        schedule=schedule,
        desc="Long Island City gallery and holiday makers market featuring affordable fine art, ceramics, prints, and handmade gifts by Queens artists.",
        price="Free",
    )


def scrape_snug_harbor_holiday_hop(url, ua):
    """Snug Harbor Holiday Hop & Artisans Market on Staten Island — Sat Dec 5, 2026."""
    schedule = [
        (datetime(2026, 12, 5, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 16, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Snug Harbor Holiday Hop & Artisans Market",
        default_venue="Snug Harbor Cultural Center",
        default_addr="1000 Richmond Terrace, Staten Island, NY 10301",
        schedule=schedule,
        desc="Campus-wide Staten Island holiday market across Snug Harbor Cultural Center & Botanical Garden with 50+ local artisans, Staten Island Museum's Edible Island Market, and festive music.",
        price="Free",
    )


def scrape_bartow_pell_holiday_bazaar(url, ua):
    """Bartow-Pell Mansion Holiday Family Day & Bazaar in the Bronx — Sat Dec 5, 2026."""
    schedule = [
        (datetime(2026, 12, 5, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 15, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Bartow-Pell Mansion Holiday Bazaar",
        default_venue="Bartow-Pell Mansion Museum",
        default_addr="895 Shore Rd, Bronx, NY 10464",
        schedule=schedule,
        desc="Historic Pelham Bay Park mansion decorated for the holidays with local artisan gift vendors, seasonal treats, and family activities.",
        price="Free",
    )


def scrape_wave_hill_holiday_market(url, ua):
    """Wave Hill Holiday Workshop & Artisans Market in Riverdale (Bronx) — Dec 5 & 6, 2026."""
    schedule = [
        (datetime(2026, 12, 5, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 16, 0, tzinfo=EASTERN)),
        (datetime(2026, 12, 6, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 16, 0, tzinfo=EASTERN)),
    ]
    return _scrape_holiday_market(
        url, ua,
        name="Wave Hill Holiday Artisans Market",
        default_venue="Wave Hill",
        default_addr="4900 Independence Ave, Bronx, NY 10471",
        schedule=schedule,
        desc="Holiday shopping market and wreath-making weekend overlooking the Hudson River and Palisades at Wave Hill in Riverdale.",
        price="Free",
    )


PARTIFUL_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "partiful_sources.json")


# Each explore page shows ~16 events; the category/date facets surface different ones (16 -> ~90).
PARTIFUL_NYC_FACETS = ("parties", "live-music", "lgbtq", "fall", "tomorrow", "today", "food", "popups",
                       "free-events", "this-weekend", "run-clubs", "trivia")


def _get_partiful_targets(primary_url):
    targets = [primary_url] if primary_url else []
    if primary_url and "/explore/l/nyc/" in primary_url:
        targets += [f"https://partiful.com/explore/l/nyc/{f}" for f in PARTIFUL_NYC_FACETS]
    if os.path.exists(PARTIFUL_SOURCES_FILE):
        try:
            with open(PARTIFUL_SOURCES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for u in data if isinstance(data, list) else []:
                if isinstance(u, str) and u.startswith("https://partiful.com/") and u not in targets:
                    targets.append(u)
        except Exception:
            pass
    return targets


def _partiful_price(ev):
    """A cover the host names in the description ("21+, $10 CASH ONLY cover"), or "Free" if they
    say so. Otherwise unknown: being public on Partiful doesn't make an event free."""
    text = f"{ev.get('title') or ''}\n{ev.get('description') or ''}"
    return admission_price(text) or ("Free" if mentions_free(text) else None)


def _partiful_entry(ev, fallback_url):
    title = (ev.get("title") or "").strip()
    start_iso = ev.get("startDate")
    if not title or not start_iso or is_placeholder_or_closed_event(title):
        return None
    dt = _local_iso_to_utc(start_iso)
    if dt is None:
        return None
    loc = ev.get("locationInfo") or {}
    maps = loc.get("mapsInfo") or {}
    addr_lines = maps.get("addressLines")
    first_addr = str(addr_lines[0]).strip() if isinstance(addr_lines, list) and addr_lines and str(addr_lines[0]).strip() else ""
    vname = (
        loc.get("displayName")
        or maps.get("name")
        or first_addr
        or loc.get("neighborhood")
        or loc.get("approximateLocation")
        or maps.get("approximateLocation")
        or "New York"
    )
    entry = {
        "name": html.unescape(title)[:160],
        "date": dt.isoformat(),
        "url": f"https://partiful.com/e/{ev['id']}" if ev.get("id") else fallback_url,
        "venue": vname,
        "price": _partiful_price(ev),
        "category": guess_category(title, "community", venue=vname),
    }
    if isinstance(addr_lines, list) and addr_lines:
        entry["address"] = ", ".join(str(x) for x in addr_lines)
    if loc.get("neighborhood"):
        entry["neighborhood"] = loc["neighborhood"]
    elif not entry.get("address") and loc.get("approximateLocation"):
        entry["neighborhood"] = loc["approximateLocation"]
    return entry


def scrape_partiful(url, ua):
    """Partiful public NYC events: the city explore feed, plus organizer profiles and single
    event pages listed in partiful_sources.json."""
    headers = {"User-Agent": ua or UA_CHROME, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    for target_url in _get_partiful_targets(url):
        try:
            r = _SESSION.get(target_url, headers=headers, timeout=12)
            if r.status_code != 200:
                continue
            tag = BeautifulSoup(r.text, "html.parser").select_one("script#__NEXT_DATA__")
            props = json.loads(tag.string).get("props", {}).get("pageProps", {}) if tag and tag.string else {}
        except Exception:
            continue
        raw = [(it.get("item") or {}).get("event") or {} for it in props.get("items") or []]  # explore feed
        if isinstance(props.get("event"), dict):
            raw.append(props["event"])  # single event page
        raw.extend(props.get("initialPublishedEvents") or [])  # organizer profile
        for ev in raw:
            entry = _partiful_entry(ev, target_url)
            if not entry or entry["date"] < now.isoformat():
                continue
            key = (entry["name"].lower(), entry["date"][:10])
            if key in seen:
                continue
            seen.add(key)
            events.append(entry)
    return events


def _ical_events(text):
    events = []
    current = None
    in_alarm = False
    lines = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
        elif line == "BEGIN:VALARM":
            in_alarm = True
        elif line == "END:VALARM":
            in_alarm = False
        elif current is not None and not in_alarm and ":" in line:
            head, _, val = line.partition(":")
            current.setdefault(head.split(";")[0].upper(), []).append((head, val))
    return events


def _ical_parse_dt(head, value, default_tz=None):
    """default_tz: the zone for dates and floating times (the site's city; Eastern by default)."""
    default_tz = default_tz or EASTERN
    params = head.split(";")[1:]
    value = value.strip()
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=default_tz)
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    tz = default_tz
    for p in params:
        if p.upper().startswith("TZID="):
            try:
                tz = ZoneInfo(p[5:].strip('"'))
            except Exception:
                tz = default_tz
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz)


def _ical_text(event, key):
    vals = event.get(key)
    if not vals:
        return ""
    return vals[0][1].replace("\\n", " ").replace("\\,", ",").replace("\\;", ";").strip()


def scrape_ical(url, ua, tz=None):
    """Public iCal (.ics) feed — Google Calendar, Squarespace, WordPress, etc. Expands RRULEs
    over the horizon and honors EXDATE / RECURRENCE-ID overrides and cancellations.
    tz: zone for floating times and all-day dates (Eastern by default)."""
    from dateutil.rrule import rrulestr

    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "text/calendar,*/*"}, timeout=15)
    if resp.status_code in (429, 403):
        return []
    resp.raise_for_status()
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=HORIZON_DAYS)
    vevents = _ical_events(resp.text)
    overridden = {}
    for ev in vevents:
        if "RECURRENCE-ID" in ev:
            try:
                rid = _ical_parse_dt(*ev["RECURRENCE-ID"][0], default_tz=tz)
            except ValueError:
                continue
            overridden.setdefault(_ical_text(ev, "UID"), set()).add(rid.astimezone(timezone.utc))
    events = []
    for ev in vevents:
        summary = _ical_text(ev, "SUMMARY")
        if not summary or "DTSTART" not in ev or _ical_text(ev, "STATUS").upper() == "CANCELLED":
            continue
        try:
            start = _ical_parse_dt(*ev["DTSTART"][0], default_tz=tz)
        except ValueError:
            continue
        starts = [start]
        if "RRULE" in ev and "RECURRENCE-ID" not in ev:
            excluded = set(overridden.get(_ical_text(ev, "UID"), ()))
            for head, val in ev.get("EXDATE", []):
                for part in val.split(","):
                    try:
                        excluded.add(_ical_parse_dt(head, part, default_tz=tz).astimezone(timezone.utc))
                    except ValueError:
                        continue
            try:
                rule = rrulestr(ev["RRULE"][0][1], dtstart=start)
                starts = rule.between(now.astimezone(start.tzinfo), cutoff.astimezone(start.tzinfo), inc=True)
            except (ValueError, TypeError):
                pass
            starts = [d for d in starts if d.astimezone(timezone.utc) not in excluded]
        event_url = _ical_text(ev, "URL")
        if not event_url.startswith("http") or "google.com/calendar" in event_url or event_url.endswith(".ics"):
            event_url = url
        desc = clean_description(re.sub(r"<[^>]+>", " ", _ical_text(ev, "DESCRIPTION")))
        price = "Free" if re.search(r"\bfree\b", summary, re.I) else None
        location = _ical_text(ev, "LOCATION")
        all_day = len(ev["DTSTART"][0][1].strip()) == 8  # DTSTART;VALUE=DATE: a date with no hour
        for dt in starts:
            dt_utc = dt.astimezone(timezone.utc)
            if dt_utc < now or dt_utc > cutoff:
                continue
            entry = {
                "name": summary,
                "date": dt_utc.isoformat(),
                "url": event_url,
                "venue": None,
                "price": price,
                "description": desc,
            }
            if all_day:
                entry["time_unknown"] = True
            if location:
                entry["address"] = location
                # "City Vineyard, 233 West Street" in City Winery's feed is its Pier 26 sister venue,
                # not a room at Pier 57: name it so the card doesn't take the feed's own venue pin.
                place = location.split(",")[0].strip()
                if place and venues_geo._curated(place.lower()):
                    entry["venue"] = place
            events.append(entry)
    return events


MANUAL_RECURRING_EVENTS = [
    ("Grand Bazaar NYC", "https://grandbazaarnyc.org/", "community", [
        ("Grand Bazaar NYC (Upper West Side)", "https://grandbazaarnyc.org/", 6, 10, 0, "Free"),
    ]),
    ("Brooklyn Flea (DUMBO Archway)", "https://brooklynflea.com/", "community", [
        ("Brooklyn Flea @ DUMBO Archway", "https://brooklynflea.com/", 5, 10, 0, "Free"),
        ("Brooklyn Flea @ DUMBO Archway", "https://brooklynflea.com/", 6, 10, 0, "Free"),
    ]),
    ("Smorgasburg NYC", "https://www.smorgasburg.com/", "food", [
        ("Smorgasburg Williamsburg", "https://www.smorgasburg.com/", 5, 11, 0, "Free entry"),
        ("Smorgasburg Prospect Park", "https://www.smorgasburg.com/", 6, 11, 0, "Free entry"),
    ]),
    ("Comedy Cellar", "https://www.comedycellar.com/new-york-line-up/", "comedy", [
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 0, 20, 0),
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 1, 20, 0),
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 2, 20, 0),
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 3, 20, 0),
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 4, 20, 0),
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 5, 20, 0),
        ("Comedy Cellar Showcase", "https://www.comedycellar.com/new-york-line-up/", 6, 20, 0),
    ]),
    ("Gotham Comedy Club", "https://www.gothamcomedyclub.com/", "comedy", [
        ("Gotham Comedy Live Showcase", "https://www.gothamcomedyclub.com/", 3, 20, 0),
        ("Gotham All-Stars Showcase", "https://www.gothamcomedyclub.com/", 4, 20, 0),
        ("Gotham All-Stars Showcase", "https://www.gothamcomedyclub.com/", 5, 20, 0),
        ("Gotham All-Stars Showcase", "https://www.gothamcomedyclub.com/", 6, 19, 30),
    ]),
    ("Gonzalez y Gonzalez", "https://www.gygnyc.com/", "dance", [
        ("Live Salsa Band & Dance Party", "https://www.gygnyc.com/", 3, 21, 0, "Free Lesson"),
        ("Live Salsa Band & Dance Party", "https://www.gygnyc.com/", 4, 21, 0, "Live Band"),
        ("Live Salsa Band & Dance Party", "https://www.gygnyc.com/", 5, 21, 0, "Live Band"),
    ]),
    ("Taj Lounge (OOO)", "https://www.ooonewyork.com/", "dance", [
        ("Taj Monday Night Salsa & Bachata Social", "https://www.ooonewyork.com/", 0, 19, 0, "Dance Lesson & Social"),
    ]),
    ("Club Cache", "https://www.instagram.com/clubcachenyc/", "dance", [
        ("Club Cache Thursday Salsa & Bachata Social", "https://www.instagram.com/clubcachenyc/", 3, 20, 0, "Dance Class & Social"),
        ("Club Cache Saturday Latin Dance Party", "https://www.instagram.com/clubcachenyc/", 5, 20, 0, "Dance Class & Social"),
    ]),
    ("Iguana NYC", "https://www.iguananewyork.com/", "dance", [
        ("Iguana Latin Dance & Salsa Lounge", "https://www.iguananewyork.com/", 2, 20, 0, "No Cover / Latin Lounge"),
        ("Iguana Latin Dance & Salsa Lounge", "https://www.iguananewyork.com/", 3, 20, 0, "No Cover / Latin Lounge"),
        ("Iguana Latin Dance & Salsa Lounge", "https://www.iguananewyork.com/", 4, 20, 0, "Latin Dance Upstairs"),
        ("Iguana Latin Dance & Salsa Lounge", "https://www.iguananewyork.com/", 5, 20, 0, "Latin Dance Upstairs"),
    ]),
    ("S.O.B.'s (Sounds of Brazil)", "https://sobs.com/", "dance", [
        ("Live Salsa Orchestra & Latin Dance Party", "https://sobs.com/", 4, 22, 0, "Live Band & Dancing"),
        ("Live Salsa Orchestra & Latin Dance Party", "https://sobs.com/", 5, 22, 0, "Live Band & Dancing"),
    ]),
    ("Cucala Dance Company", "https://www.cucaladance.com/", "dance", [
        ("Friday Night Salsa Social & Workshops", "https://www.cucaladance.com/", 4, 20, 0, "Dance Lesson & Social"),
    ]),
    ("Salsa Salsa Dance Studios", "https://www.instagram.com/salsasalsanyc/", "dance", [
        ("Brooklyn Salsa Social & Practice Party", "https://www.instagram.com/salsasalsanyc/", 4, 20, 0, "Practice Social"),
    ]),
    ("Washington Square Park (Garibaldi Plaza)", "https://www.nycgovparks.org/events/dance", "dance", [
        ("Garibaldi Plaza Salsa Social (Free Lesson & Open Dance)", "https://www.nycgovparks.org/events/dance", 2, 18, 0, "Free", (5, 9)),
        ("Washington Square Park Sunday Salsa & Latin Social", "https://www.nycgovparks.org/events/dance", 6, 16, 0, "Free", (5, 9)),
    ]),
    ("Hudson River Park (Pier 45 & Pier 76)", "https://hudsonriverpark.org/event-series/dance-in-hrpk/", "dance", [
        ("Sunset Salsa with Talía Castro-Pozo @ Pier 45", "https://hudsonriverpark.org/event-series/dance-in-hrpk/", 3, 18, 30, "Free", (6, 9)),
        ("Sunset Salsa @ Pier 76 (Waterfront Social & Lesson)", "https://hudsonriverpark.org/event-series/dance-in-hrpk/", 1, 18, 30, "Free", (6, 9)),
    ]),
    ("Bryant Park", "https://bryantpark.org/activities/dance-party", "dance", [
        ("Bryant Park Dance Party (Live Band & Outdoor Salsa)", "https://bryantpark.org/activities/dance-party", 2, 18, 0, "Free", (5, 7)),
    ]),
    ("Bella Abzug Park (Hudson Yards)", "https://www.somoslatindance.com/palacallenyc", "dance", [
        ("Pa' La Calle NYC Latin Dance Social (Intro Lesson & Open Dancing)", "https://www.somoslatindance.com/palacallenyc", 6, 16, 0, "Free", (6, 9)),
    ]),
    ("Vanderbilt Open Streets (Brooklyn)", "https://www.instagram.com/salsasalsanyc/", "dance", [
        ("Salsa Salsa on Vanderbilt Open Streets (Free Class & Social)", "https://www.instagram.com/salsasalsanyc/", 5, 17, 0, "Free", (5, 9)),
    ]),
    ("Abolitionist Place Park (Downtown Brooklyn)", "https://www.instagram.com/salsasalsanyc/", "dance", [
        ("Abolitionist Place Park Outdoor Salsa & Bachata Social", "https://www.instagram.com/salsasalsanyc/", 6, 16, 0, "Free", (6, 9)),
    ]),
    ("Hunters Point South Park (Long Island City)", "https://www.hunterspointparks.org/", "dance", [
        ("Hunters Point Waterfront Salsa Social (Free Lesson & Sunset Dance)", "https://www.hunterspointparks.org/", 6, 17, 0, "Free", (6, 9)),
    ]),
    ("Domino Park (Williamsburg Waterfront)", "https://www.dominopark.com/", "dance", [
        ("Domino Park Waterfront Latin & Salsa Social", "https://www.dominopark.com/", 5, 17, 0, "Free", (6, 9)),
    ]),
    ("The Back Room", "https://www.backroomnyc.com/", "dance", [
        ("Monday Night Live Jazz & Swing Dancing", "https://www.backroomnyc.com/", 0, 20, 30, "No Cover"),
    ]),
    ("You Should Be Dancing (YSBD)", "https://www.instagram.com/youshouldbedancingnyc/", "dance", [
        ("Frim Fram Jam (Intro Swing Lesson & Social Dance)", "http://www.frimframjam.com/", 3, 20, 30, "$15–$25"),
        ("Saturday Night Swings (Live Big Band & Lesson)", "https://www.instagram.com/youshouldbedancingnyc/", 5, 19, 15, "$25–$30"),
        ("Social Swing Dance & Practice Session", "https://www.instagram.com/youshouldbedancingnyc/", 1, 19, 0, "$5"),
    ]),
    ("Danznik Studios", "https://midtownswings.com/", "dance", [
        ("Midtown Swings (Intro Lindy Hop & DJ Social)", "https://midtownswings.com/", 1, 21, 0, "$15–$25"),
    ]),
    ("The Keep (Bushwick)", "https://thisweekinswingnyc.com/", "dance", [
        ("Positively Swingin' (Live Band & Warm-up Lesson)", "https://thisweekinswingnyc.com/", 2, 19, 30, "No Cover"),
    ]),
    ("Hungarian House (Blues Dance NY)", "https://www.bluesdancenewyork.com/", "dance", [
        ("Friday Night Blues (Live Blues Band & Lesson)", "https://www.bluesdancenewyork.com/", 4, 20, 0, "$20–$35"),
    ]),
    ("Somewhere Nowhere NYC", "https://prohibitionproductions.com/gothamjazz", "dance", [
        ("Gotham Jazz (Live Hot Toddies Band, Dance Lesson & Burlesque)", "https://prohibitionproductions.com/gothamjazz", 2, 19, 15, "Free RSVP"),
    ]),
    ("Harlem Swing Dance Society", "http://www.theharlemswingdancesociety.org/", "dance", [
        ("Street Dance Harlem (Free Lindy Hop Lesson & Social)", "http://www.theharlemswingdancesociety.org/", 5, 15, 0, "Free"),
    ]),
    ("Terra Blues", "https://www.terrablues.com/", "dance", [
        ("Terra Blues Meet-up (Live Blues Band & Dancing)", "https://www.terrablues.com/", 0, 21, 30, "$20"),
    ]),
    ("Good Shepherd Church", "https://swingremix.com/", "dance", [
        ("Swing Remix Big Band Dance & Workshop", "https://swingremix.com/", 5, 19, 30, "$20–$30"),
    ]),
    ("Connolly's Pub (Times Square)", "https://thisweekinswingnyc.com/", "dance", [
        ("Sock Hop Sundays (50s/60s Rock-n-Roll & Swing Dance)", "https://thisweekinswingnyc.com/", 6, 18, 0, "$25"),
    ]),
    ("Kilowatt Dance Studio", "https://thisweekinswingnyc.com/", "dance", [
        ("Lindy Lab (Self-Directed Practice Session)", "https://thisweekinswingnyc.com/", 5, 17, 0, "Free"),
    ]),
    ("The Last Word (Astoria)", "https://thisweekinswingnyc.com/", "dance", [
        ("Astoria Swing Dance (Free Lesson & DJ Social)", "https://thisweekinswingnyc.com/", 3, 19, 30, "Free"),
    ]),
    ("Mehanata (Lower East Side)", "https://thisweekinswingnyc.com/", "dance", [
        ("Jazz on Ludlow (Swing Lesson & Live Band)", "https://thisweekinswingnyc.com/", 6, 18, 30, "No Cover"),
    ]),
    ("Pieces Bar", "https://www.piecesbar.com/", "theater", [
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 0, 21, 0, "No Cover"),
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 1, 21, 0, "No Cover"),
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 2, 21, 0, "No Cover"),
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 3, 21, 0, "No Cover"),
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 4, 21, 0, "No Cover"),
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 5, 21, 0, "No Cover"),
        ("Nightly West Village Drag Show", "https://www.piecesbar.com/", 6, 21, 0, "No Cover"),
    ]),
    ("The Stonewall Inn", "https://thestonewallinnnyc.com/", "theater", [
        ("Stonewall Upstairs Drag & Cabaret", "https://thestonewallinnnyc.com/", 4, 22, 0, "$5–$10"),
        ("Stonewall Upstairs Drag & Cabaret", "https://thestonewallinnnyc.com/", 5, 22, 0, "$5–$10"),
    ]),
    ("Mona's", "https://www.facebook.com/monasbar/", "music", [
        ("Monday Night Irish Trad Music Session", "https://www.facebook.com/monasbar/", 0, 21, 0, "Free"),
        ("Mona's Tuesday Night Hot Jazz & Swing Jam", "https://www.facebook.com/MonasTuesdayJazz", 1, 21, 0, "No Cover"),
    ]),
    ("Bossa Nova Civic Club", "https://www.instagram.com/bossanovacivicclub/", "clubbing", [
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 0, 22, 0, "Free before 11PM"),
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 1, 22, 0, "Free before 11PM"),
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 2, 22, 0, "Free before 11PM"),
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 3, 22, 0, "Free before 11PM"),
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 4, 22, 0, "Free before 11PM"),
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 5, 22, 0, "Free before 11PM"),
        ("Techno & House Sessions (Free Before 11PM)", "https://www.instagram.com/bossanovacivicclub/", 6, 22, 0, "Free before 11PM"),
    ]),
    ("Jupiter Disco", "https://www.jupiterdisco.com/", "clubbing", [
        ("Analog Synth & Underground DJ Night", "https://www.jupiterdisco.com/", 3, 20, 0, "No Cover"),
        ("Analog Synth & Underground DJ Night", "https://www.jupiterdisco.com/", 4, 20, 0, "No Cover"),
        ("Analog Synth & Underground DJ Night", "https://www.jupiterdisco.com/", 5, 20, 0, "No Cover"),
        ("Analog Synth & Underground DJ Night", "https://www.jupiterdisco.com/", 6, 20, 0, "No Cover"),
    ]),

    # === NEIGHBORHOOD RUN CLUBS & SOCIAL WALKS ===
    ("North Brooklyn Runners", "https://northbrooklynrunners.org/", "sports", [
        ("NBR McCarren Park Track Tuesday Workout", "https://northbrooklynrunners.org/", 1, 19, 0, "Free"),
        ("NBR Williamsburg Bridge Run & Social", "https://northbrooklynrunners.org/", 3, 19, 0, "Free"),
        ("NBR Saturday Morning Long Run @ McCarren", "https://northbrooklynrunners.org/", 5, 8, 30, "Free"),
    ]),
    ("Midnight Runners NYC", "https://www.midnightrunners.com/cities/new-york", "sports", [
        ("Midnight Runners 10K Music Run & Social (Tuesday Night)", "https://www.midnightrunners.com/cities/new-york", 1, 19, 0, "Free"),
    ]),
    ("City Girls Who Walk NYC", "https://www.instagram.com/citygirlswhowalk/", "outdoors", [
        ("City Girls Who Walk Sunday Central Park Social Walk", "https://www.instagram.com/citygirlswhowalk/", 6, 12, 0, "Free"),
    ]),
    ("Queens Distance Runners", "https://qdrunners.org/", "sports", [
        ("Queens Distance Runners Monday 5K (Travers Park)", "https://qdrunners.org/", 0, 18, 0, "Free"),
        ("QDR Track Tuesday @ Astoria Park Track", "https://qdrunners.org/", 1, 19, 0, "Free"),
        ("Jackson Heights Community Run", "https://qdrunners.org/", 2, 18, 30, "Free"),
        ("QDR Saturday Morning Queens Social Run", "https://qdrunners.org/", 5, 8, 0, "Free"),
    ]),
    ("Crown Heights Run Club", "https://www.instagram.com/crownheightsrunclub/", "sports", [
        ("Crown Heights Tuesday Prospect Park Loop Run", "https://www.instagram.com/crownheightsrunclub/", 1, 18, 30, "Free"),
        ("Crown Heights Saturday Morning Community Run", "https://www.instagram.com/crownheightsrunclub/", 5, 9, 0, "Free"),
    ]),
    ("Chinatown Runners", "https://www.instagram.com/chinatownrunners/", "sports", [
        ("Chinatown Runners Thursday Evening Social Run", "https://www.instagram.com/chinatownrunners/", 3, 18, 30, "Free"),
    ]),

    # === INDEPENDENT BOOKSHOP BOOK CLUBS & READING CIRCLES ===
    ("The Strand Book Store", "https://www.strandbooks.com/events", "books", [
        ("Strand Fiction & Non-Fiction Book Club", "https://www.strandbooks.com/events", 2, 19, 0, "Free RSVP"),
    ]),
    ("Books Are Magic", "https://www.booksaremagic.net/events", "books", [
        ("Books Are Magic Monthly Book Club (Cobble Hill)", "https://www.booksaremagic.net/events", 2, 19, 0, "Free RSVP"),
        ("Speculative Fiction Book Club (Montague)", "https://www.booksaremagic.net/events", 3, 19, 0, "Free RSVP"),
    ]),
    ("Greenlight Bookstore", "https://www.greenlightbookstore.com/events", "books", [
        ("Greenlight Fiction Book Club (Fort Greene)", "https://www.greenlightbookstore.com/events", 1, 19, 30, "Free"),
        ("Greenlight Non-Fiction Book Club (Fort Greene)", "https://www.greenlightbookstore.com/events", 3, 19, 30, "Free"),
    ]),
    ("The Astoria Bookshop", "https://astoriabookshop.com/events", "books", [
        ("Astoria Bookshop General Fiction Book Club", "https://astoriabookshop.com/events", 1, 19, 0, "Free"),
        ("Astoria Bookshop Feminist Book Club", "https://astoriabookshop.com/events", 3, 19, 0, "Free"),
    ]),
    ("Community Bookstore", "https://www.communitybookstore.net/events", "books", [
        ("Park Slope Community Book Club", "https://www.communitybookstore.net/events", 1, 19, 30, "Free"),
    ]),
    ("Yu & Me Books", "https://www.yuandmebooks.com/events", "books", [
        ("Yu & Me Community Book Club & Discussion", "https://www.yuandmebooks.com/events", 2, 18, 30, "Free RSVP"),
    ]),
    ("Bluestockings Cooperative", "https://bluestockings.com/events/", "books", [
        ("Bluestockings Queer & Feminist Reading Group", "https://bluestockings.com/events/", 3, 19, 0, "Free / Donation"),
    ]),

    # === BOARD GAME CLUBS, D&D & CHESS ===
    ("Hex & Company", "https://www.hexnyc.com/", "gaming", [
        ("Monday Night Open Board Game Social @ Hex & Co", "https://www.hexnyc.com/", 0, 18, 30, "$10 Game Pass"),
        ("D&D Adventurers League Night", "https://www.hexnyc.com/", 2, 18, 30, "$15"),
        ("Open Tabletop & RPG Social Night", "https://www.hexnyc.com/", 3, 18, 30, "$10"),
    ]),
    ("The Uncommons", "https://uncommonsnyc.com/", "gaming", [
        ("Casual Open Board Games & Social Night", "https://uncommonsnyc.com/", 1, 18, 0, "$10"),
        ("Magic: The Gathering Commander Night", "https://uncommonsnyc.com/", 3, 18, 30, "$10"),
    ]),
    ("The Brooklyn Strategist", "https://www.thebrooklynstrategist.com/", "gaming", [
        ("Adult Board Game Social Night", "https://www.thebrooklynstrategist.com/", 2, 19, 0, "$10"),
        ("Dungeons & Dragons Campaign Night", "https://www.thebrooklynstrategist.com/", 3, 19, 0, "$15"),
        ("Brooklyn Chess Club Open Play", "https://www.thebrooklynstrategist.com/", 4, 18, 30, "$10"),
    ]),
    ("Sip & Play", "https://www.sipnplaynyc.com/", "gaming", [
        ("Boba & Board Games Social Mixer", "https://www.sipnplaynyc.com/", 2, 18, 30, "$10"),
        ("D&D One-Shot Adventures @ Sip & Play", "https://www.sipnplaynyc.com/", 3, 19, 0, "$15"),
    ]),
    ("Washington Square Park", "https://www.nycgovparks.org/parks/washington-square-park", "gaming", [
        ("Washington Square Park Speed Chess & Casual Open Play", "https://www.nycgovparks.org/parks/washington-square-park", 5, 12, 0, "Free"),
        ("Washington Square Park Speed Chess & Casual Open Play", "https://www.nycgovparks.org/parks/washington-square-park", 6, 12, 0, "Free"),
    ]),
    ("Bryant Park", "https://bryantpark.org/activities/games", "gaming", [
        ("Bryant Park Outdoor Board Games & Ping Pong", "https://bryantpark.org/activities/games", 1, 12, 0, "Free"),
        ("Bryant Park Outdoor Board Games & Ping Pong", "https://bryantpark.org/activities/games", 3, 12, 0, "Free"),
        ("Bryant Park Outdoor Board Games & Ping Pong", "https://bryantpark.org/activities/games", 5, 12, 0, "Free"),
    ]),

    # === NYC PUB TRIVIA NIGHTS ===
    ("Pete's Candy Store", "https://www.petescandystore.com/", "gaming", [
        ("Pete's Quizzical Trivia Night (Williamsburg)", "https://www.petescandystore.com/", 2, 19, 30, "Free"),
    ]),
    ("The Craic", "https://www.thecraicbrooklyn.com/", "gaming", [
        ("The Craic Irish Pub Trivia Night (Williamsburg)", "https://www.thecraicbrooklyn.com/", 1, 20, 0, "Free"),
    ]),
    ("Sunswick 35/35", "https://www.sunswick3535bar.com/", "gaming", [
        ("Astoria Craft Beer Trivia @ Sunswick 35/35", "https://www.sunswick3535bar.com/", 2, 19, 30, "Free"),
    ]),
    ("The Boobie Trap", "https://www.instagram.com/theboobietrapbushwick/", "gaming", [
        ("Bushwick Monday Night Bar Trivia", "https://www.instagram.com/theboobietrapbushwick/", 0, 20, 0, "Free"),
    ]),
    ("The Dead Poet", "https://www.thedeadpoet.com/", "gaming", [
        ("Upper West Side Literary & Pop Trivia", "https://www.thedeadpoet.com/", 0, 20, 0, "Free"),
    ]),
    ("Slattery's Midtown Pub", "https://slatterysmidtownpub.com/", "gaming", [
        ("Midtown Thursday Pop Culture Trivia", "https://slatterysmidtownpub.com/", 3, 20, 0, "Free"),
    ]),

    # === TRADITIONAL IRISH SESSIONS & OPEN JAZZ JAMS ===
    ("The 11th St Bar", "https://11thstbar.com/", "music", [
        ("Sunday Night Traditional Irish Session (since 2006)", "https://11thstbar.com/", 6, 21, 0, "Free"),
    ]),
    ("Paddy Reilly's Music Bar", "https://paddyreillysmusicbar.us/", "music", [
        ("Thursday Night Live Irish Music Session", "https://paddyreillysmusicbar.us/", 3, 21, 0, "Free"),
        ("Sunday Afternoon Traditional Irish Session", "https://paddyreillysmusicbar.us/", 6, 17, 0, "Free"),
    ]),
    ("Hartley's", "https://hartleysbrooklyn.com/", "music", [
        ("Hartley's Sunday Traditional Irish Session (Clinton Hill)", "https://hartleysbrooklyn.com/", 6, 17, 0, "Free"),
    ]),
    ("An Beal Bocht Cafe", "https://anbealbochtcafe.com/", "music", [
        ("Sunday Traditional Irish Music Session (Riverdale)", "https://anbealbochtcafe.com/", 6, 16, 0, "Free"),
        ("Wednesday Night Open Mic Night", "https://anbealbochtcafe.com/", 2, 20, 0, "Free"),
    ]),
    ("The Ear Inn", "https://theearinn.com/", "music", [
        ("The EarRegulars Classic Sunday Jazz Session", "https://theearinn.com/", 6, 20, 0, "No Cover"),
        ("Wednesday Night Live Roots & Blues @ The Ear", "https://theearinn.com/", 2, 20, 0, "No Cover"),
    ]),
    # Arthur's Tavern: read from its own calendar now (scrape_arthurs_tavern), with each night's bands.

    # === GROWNYC NEIGHBORHOOD GREENMARKETS ===

    # === QUEENS NEIGHBORHOOD SPOTS: LIVE MUSIC, BREWERIES, COMEDY, BOOKSHOPS & OPEN STREETS ===
    ("Terraza 7", "https://terraza7.com/", "music", [
        ("Terraza 7 Open Mic Poetry & Acoustic Jam (Elmhurst / Jackson Heights)", "https://terraza7.com/", 1, 20, 0, "$10"),
        ("Terraza 7 Afro-Colombian & Latin Jazz Night", "https://terraza7.com/", 4, 21, 0, "$15–$20"),
        ("Terraza 7 Live Cumbia & Latin Folklore Night", "https://terraza7.com/", 5, 21, 0, "$15–$20"),
        ("Terraza 7 Sunday Jazz Jam Session", "https://terraza7.com/", 6, 20, 30, "$15"),
    ]),
    ("Bohemian Hall & Beer Garden", "https://bohemianhall.com/", "community", [
        ("Bohemian Hall Beer Garden Trivia Night (Astoria)", "https://bohemianhall.com/", 3, 19, 30, "Free"),
        ("Bohemian Hall Weekend Live Music in the Garden", "https://bohemianhall.com/", 5, 18, 0, "Free entry"),
        ("Bohemian Hall Sunday Beer Garden Hang & Acoustic Music", "https://bohemianhall.com/", 6, 15, 0, "Free entry"),
    ]),
    ("Grove 34", "https://www.grove34.com/", "comedy", [
        ("Grove 34 Astoria Stand-Up Comedy Showcase", "https://www.grove34.com/", 3, 20, 0, "$12–$15"),
        ("Grove 34 Friday Night Astoria Headliner Comedy", "https://www.grove34.com/", 4, 20, 0, "$15–$20"),
        ("Grove 34 Saturday Night Astoria Stand-Up & Improv", "https://www.grove34.com/", 5, 20, 0, "$15–$20"),
    ]),
    ("Fifth Hammer Brewing Co.", "https://www.fifthhammerbrewing.com/", "gaming", [
        ("Fifth Hammer LIC Taproom Run Club (Long Island City)", "https://www.fifthhammerbrewing.com/", 1, 19, 0, "Free"),
        ("Fifth Hammer Brewing Wednesday Taproom Trivia (LIC)", "https://www.fifthhammerbrewing.com/", 2, 19, 0, "Free"),
        ("Fifth Hammer Thursday Live Taproom Jazz & Funk Jam", "https://www.fifthhammerbrewing.com/", 3, 19, 0, "Free"),
    ]),
    ("Focal Point Beer Co.", "https://www.focalpointbeer.com/", "gaming", [
        ("Focal Point Beer Co. Taproom Trivia Night (Long Island City)", "https://www.focalpointbeer.com/", 3, 19, 0, "Free"),
    ]),
    ("SingleCut Beersmiths QNS", "https://singlecut.com/", "gaming", [
        ("SingleCut Beersmiths Rock & Pop Culture Trivia (Astoria)", "https://singlecut.com/", 3, 19, 30, "Free"),
        ("SingleCut QNS Saturday Taproom Live Vinyl & Bands", "https://singlecut.com/", 5, 17, 0, "Free"),
    ]),
    ("Alewife Brewing", "https://www.alewife.beer/", "gaming", [
        ("Alewife Brewing Sunnyside Taproom Trivia Night", "https://www.alewife.beer/", 2, 19, 0, "Free"),
        ("Alewife Brewing Friday Live Music & Craft Beer Night (Sunnyside)", "https://www.alewife.beer/", 4, 19, 30, "Free"),
    ]),
    ("Bar Freda", "https://www.instagram.com/barfredanyc/", "comedy", [
        ("Bar Freda Ridgewood Stand-Up Comedy & Drink Specials", "https://www.instagram.com/barfredanyc/", 2, 20, 0, "Free"),
        ("Bar Freda Ridgewood Underground DJ & Dance Party", "https://www.instagram.com/barfredanyc/", 4, 22, 0, "No Cover / $10"),
        ("Bar Freda Ridgewood Karaoke & Late Night Party", "https://www.instagram.com/barfredanyc/", 6, 21, 0, "Free"),
    ]),
    ("Nowadays", "https://nowadays.nyc/", "clubbing", [
        ("Nowadays Nonstop Saturday Night Dance Marathon (Ridgewood)", "https://nowadays.nyc/", 5, 22, 0, "$20–$30"),
        ("Mister Sunday @ Nowadays Backyard (Ridgewood)", "https://nowadays.nyc/", 6, 15, 0, "$20–$30"),
    ]),
    ("The Windjammer", "https://www.instagram.com/thewindjammerny/", "music", [
        ("The Windjammer Ridgewood Indie & Punk Showcase", "https://www.instagram.com/thewindjammerny/", 4, 20, 30, "$10–$15"),
        ("The Windjammer Ridgewood Late-Night Karaoke", "https://www.instagram.com/thewindjammerny/", 6, 21, 30, "Free"),
    ]),
    ("Albatross Bar", "https://www.albatrossastoria.com/", "theater", [
        ("Albatross Astoria Drag Bingo & Trivia Night", "https://www.albatrossastoria.com/", 3, 20, 30, "Free"),
        ("Albatross Astoria Weekend Drag Show & Karaoke", "https://www.albatrossastoria.com/", 4, 21, 30, "No Cover"),
        ("Albatross Astoria Saturday Night Drag Spectacular", "https://www.albatrossastoria.com/", 5, 22, 0, "No Cover"),
    ]),
    ("Donovan's Pub", "https://donovansny.com/", "music", [
        ("Woodside Traditional Irish Music & Pub Session @ Donovan's", "https://donovansny.com/", 3, 20, 0, "Free"),
    ]),
    ("The Wolfhound", "https://wolfhoundbar.com/", "gaming", [
        ("The Wolfhound Astoria Pub Trivia Night", "https://wolfhoundbar.com/", 1, 20, 0, "Free"),
        ("The Wolfhound Live Irish & Indie Music Night (Astoria)", "https://wolfhoundbar.com/", 5, 21, 0, "No Cover"),
    ]),
    ("The World's Borough Bookshop", "https://www.theworldsboroughbookshop.com/", "books", [
        ("World's Borough Bookshop Jackson Heights Reading Group", "https://www.theworldsboroughbookshop.com/", 3, 19, 0, "Free RSVP"),
        ("Saturday Bilingual Storytime & Author Talk @ World's Borough Bookshop", "https://www.theworldsboroughbookshop.com/", 5, 11, 0, "Free"),
    ]),
    ("Topos Bookstore Cafe", "https://www.toposbookstore.com/", "books", [
        ("Topos Bookstore Ridgewood Poetry & Author Reading Night", "https://www.toposbookstore.com/", 3, 19, 30, "Free"),
    ]),
    ("34th Avenue Open Street", "https://34aveopenstreets.com/", "community", [
        ("34th Ave Open Street Community Zumba & Fitness (Jackson Heights)", "https://34aveopenstreets.com/", 5, 10, 30, "Free"),
        ("34th Ave Open Street Chess, Crafts & Family Programming", "https://34aveopenstreets.com/", 6, 12, 0, "Free"),
    ]),
    ("31st Avenue Open Street", "https://31staveopenstreet.org/", "community", [
        ("31st Ave Open Street Astoria Weekend Market & Lawn Games", "https://31staveopenstreet.org/", 5, 12, 0, "Free"),
        ("31st Ave Open Street Astoria Community Music & Social", "https://31staveopenstreet.org/", 6, 13, 0, "Free"),
    ]),
    ("Woodside-Sunnyside Runners", "https://www.woodsidesunnysiderunners.com/", "sports", [
        ("Woodside-Sunnyside Runners Tuesday Evening Group Run", "https://www.woodsidesunnysiderunners.com/", 1, 19, 0, "Free"),
        ("Woodside-Sunnyside Runners Thursday Skillman Ave Social Run", "https://www.woodsidesunnysiderunners.com/", 3, 19, 0, "Free"),
        ("Woodside-Sunnyside Runners Saturday Morning Queens Bridge Run", "https://www.woodsidesunnysiderunners.com/", 5, 8, 30, "Free"),
    ]),
    ("Hellgate Road Runners", "https://www.hrronline.org/", "sports", [
        ("Hellgate Road Runners Astoria Park Evening Workout", "https://www.hrronline.org/", 2, 19, 0, "Free"),
        ("Hellgate Road Runners Saturday Astoria Park Long Run", "https://www.hrronline.org/", 5, 8, 0, "Free"),
    ]),
    ("Rockaway Track Club", "https://www.rockawaytc.org/", "sports", [
        ("Rockaway Beach Boardwalk Saturday Morning 5K & Social Run", "https://www.rockawaytc.org/", 5, 8, 30, "Free"),
    ]),
    ("NYC Resistor", "https://www.nycresistor.com/", "community", [
        ("NYC Resistor Hackerspace Public Craft Night (Boerum Hill)", "https://www.nycresistor.com/", 0, 19, 0, "Free"),
        ("NYC Resistor Open Make & Electronics Night (Brooklyn)", "https://www.nycresistor.com/", 3, 19, 0, "Free"),
    ]),
    ("Twenty Sided Store", "https://twentysidedstore.com/", "gaming", [
        ("Twenty Sided Store Williamsburg Board Game & RPG Meetup", "https://twentysidedstore.com/", 2, 18, 30, "$10"),
        ("Twenty Sided Store Friday Night Magic & Tabletop Social", "https://twentysidedstore.com/", 4, 18, 30, "$10–$15"),
        ("Twenty Sided Store Weekend Dungeons & Dragons One-Shots", "https://twentysidedstore.com/", 5, 13, 0, "$15"),
    ]),
    ("Nook", "https://www.nookbk.com/", "gaming", [
        ("Nook Bushwick Community Board Game & Chess Meetup", "https://www.nookbk.com/", 1, 19, 0, "Free"),
        ("Nook Bushwick Neighborhood Trivia Night", "https://www.nookbk.com/", 2, 20, 0, "Free"),
    ]),
    ("McCarren Parkhouse", "https://www.mccarrenparkhouse.com/", "gaming", [
        ("North Brooklyn Chess Club Meetup @ McCarren Parkhouse", "https://www.mccarrenparkhouse.com/", 2, 18, 0, "Free"),
        ("McCarren Parkhouse Williamsburg Social Run & Coffee Club", "https://www.mccarrenparkhouse.com/", 5, 9, 30, "Free"),
    ]),
    ("The Center for Fiction", "https://centerforfiction.org/", "books", [
        ("Center for Fiction Fort Greene Literary Discussion & Reading", "https://centerforfiction.org/", 1, 19, 0, "Free RSVP"),
        ("Center for Fiction Bookstore Cafe Community Writing & Reading", "https://centerforfiction.org/", 3, 19, 0, "Free RSVP"),
    ]),
    ("Kew & Willow Books", "https://www.kewandwillow.com/", "books", [
        ("Kew & Willow Books Queens Indie Book Club Meetup (Kew Gardens)", "https://www.kewandwillow.com/", 2, 19, 0, "Free"),
    ]),
    ("Astoria Food Pantry", "https://www.astoriafoodpantry.com/", "gaming", [
        ("Astoria Food Pantry Thursday Community Board Game Night", "https://www.astoriafoodpantry.com/", 3, 18, 45, "Free"),
    ]),
    ("Cobblestones Pub", "https://cobblestonespub.com/", "gaming", [
        ("Queens Board Gamers Weekly Game Night @ Cobblestones Pub (Forest Hills)", "https://cobblestonespub.com/", 1, 18, 0, "Free"),
    ]),
    ("Downtown Galway Hooker", "https://www.meetup.com/nycboardgames/events/", "gaming", [
        ("NYC 20s & 30s Weekly Board Game Night @ Downtown Galway Hooker (West Village)", "https://www.meetup.com/nycboardgames/events/", 1, 18, 30, "Free"),
    ]),
    ("Cellar Dog", "https://www.cellardog.net/", "gaming", [
        ("Cellar Dog West Village Live Jazz, Billiards, Ping Pong, Chess & Board Games", "https://www.cellardog.net/", 1, 19, 0, "$5–$10"),
        ("Cellar Dog West Village Live Jazz, Billiards, Ping Pong, Chess & Board Games", "https://www.cellardog.net/", 3, 19, 0, "$5–$10"),
        ("Cellar Dog West Village Weekend Jazz & Games Hall", "https://www.cellardog.net/", 4, 20, 0, "$10"),
        ("Cellar Dog West Village Saturday Night Jazz & Games Hall", "https://www.cellardog.net/", 5, 20, 0, "$10"),
    ]),
    ("Royal Palms Shuffleboard Club", "https://www.royalpalmsshuffle.com/", "gaming", [
        ("Royal Palms Gowanus Shuffleboard, Board Games & Food Truck Night", "https://www.royalpalmsshuffle.com/", 2, 18, 0, "Free entry"),
        ("Royal Palms Gowanus Friday Shuffleboard & DJ Social", "https://www.royalpalmsshuffle.com/", 4, 19, 0, "Free entry"),
        ("Royal Palms Gowanus Weekend Shuffleboard & Board Games", "https://www.royalpalmsshuffle.com/", 5, 14, 0, "Free entry"),
    ]),
    ("Barcade Brooklyn", "https://barcade.com/brooklyn/", "gaming", [
        ("Barcade Williamsburg Classic Arcade & Pinball Social Night", "https://barcade.com/brooklyn/", 2, 19, 0, "No Cover"),
        ("Barcade Williamsburg Friday Retro Arcade & Craft Beer Night", "https://barcade.com/brooklyn/", 4, 20, 0, "No Cover"),
    ]),
    ("Barcade Chelsea", "https://barcade.com/", "gaming", [
        ("Barcade Chelsea Classic Arcade & Pinball Night", "https://barcade.com/", 3, 19, 0, "No Cover"),
    ]),
    ("Jackbar", "https://www.jackbarbrooklyn.com/", "gaming", [
        ("Jackbar Williamsburg Weekly Pinball Tournament & League Night", "https://www.jackbarbrooklyn.com/", 1, 19, 30, "No Cover"),
        ("Jackbar Williamsburg Friday Night Pinball & Craft Beer", "https://www.jackbarbrooklyn.com/", 4, 20, 0, "No Cover"),
    ]),
    ("Sunshine Laundromat & Pinball", "https://www.sunshinelaundromat.com/", "gaming", [
        ("Sunshine Laundromat Greenpoint Speakeasy Pinball & Craft Beer Night", "https://www.sunshinelaundromat.com/", 3, 19, 30, "No Cover"),
        ("Sunshine Laundromat Greenpoint Weekend Pinball Speakeasy", "https://www.sunshinelaundromat.com/", 5, 19, 0, "No Cover"),
    ]),
    ("Break Bar & Billiards", "https://www.break-ny.com/", "gaming", [
        ("Break Bar Astoria Pub Trivia, Billiards, Ping Pong & Board Games", "https://www.break-ny.com/", 2, 20, 0, "Free"),
        ("Break Bar Astoria Weekend Billiards, Ping Pong & Arcade Social", "https://www.break-ny.com/", 4, 20, 0, "Free entry"),
    ]),
    ("Pig Beach BBQ Queens", "https://www.pigbeachnyc.com/", "gaming", [
        ("Pig Beach BBQ Astoria Beer Garden Trivia & Game Night", "https://www.pigbeachnyc.com/", 3, 19, 0, "Free"),
    ]),
    ("Chilo's", "https://www.chilosbk.com/", "gaming", [
        ("Chilo's Bed-Stuy Mezcal, Tacos & Trivia Night", "https://www.chilosbk.com/", 2, 19, 30, "Free"),
        ("Chilo's Bed-Stuy Lotería & Patio Social Night", "https://www.chilosbk.com/", 3, 19, 30, "Free"),
    ]),
    ("Grace Church", "https://gracechurchnyc.org/music/bach-at-noon/", "music", [
        ("Bach at Noon (Free Organ Meditation)", "https://gracechurchnyc.org/music/bach-at-noon/", 1, 12, 20, "Free", (9, 5)),
        ("Bach at Noon (Free Organ Meditation)", "https://gracechurchnyc.org/music/bach-at-noon/", 2, 12, 20, "Free", (9, 5)),
        ("Bach at Noon (Free Organ Meditation)", "https://gracechurchnyc.org/music/bach-at-noon/", 3, 12, 20, "Free", (9, 5)),
        ("Bach at Noon (Free Organ Meditation)", "https://gracechurchnyc.org/music/bach-at-noon/", 4, 12, 20, "Free", (9, 5)),
    ]),
    ("The Juilliard School", "https://www.juilliard.edu/stage-beyond/performance-calendar", "music", [
        ("Wednesdays at One: Music for Piano & Chamber Ensembles", "https://www.juilliard.edu/stage-beyond/performance-calendar", 2, 13, 0, "Free", (9, 5)),
    ]),
    ("The PIT Loft", "https://thepit-nyc.com/", "comedy", [
        ("The Wednesday Show MIC (Open Variety & Comedy Mic)", "https://thepit-nyc.com/", 2, 16, 0, "Free"),
    ]),
    ("Museum of the City of New York", "https://www.mcny.org/", "art", [
        ("Free Late-Night Wednesday at MCNY (Pop-Up Bar & Galleries)", "https://www.mcny.org/", 2, 17, 0, "Free"),
    ]),
    ("Whitney Museum of American Art", "https://whitney.org/visit/free-days-and-nights", "art", [
        ("Whitney Free Friday Nights (5–10 PM)", "https://whitney.org/visit/free-days-and-nights", 4, 17, 0, "Free"),
    ]),
    ("Snug Harbor Cultural Center", "https://snug-harbor.org/support/volunteer/", "outdoors", [
        ("Heritage Farm Stewardship Volunteer Morning", "https://snug-harbor.org/support/volunteer/", 5, 9, 0, "Free"),
    ]),
    ("Tomi Jazz", "https://www.tomijazz.com/", "music", [
        ("Live Jazz at Tomi Jazz Speakeasy", "https://www.tomijazz.com/", 2, 18, 0, "$10–$15"),
        ("Live Jazz at Tomi Jazz Speakeasy (Late Set)", "https://www.tomijazz.com/", 2, 21, 0, "$10–$15"),
        ("Live Jazz at Tomi Jazz Speakeasy", "https://www.tomijazz.com/", 3, 18, 0, "$10–$15"),
        ("Live Jazz at Tomi Jazz Speakeasy", "https://www.tomijazz.com/", 4, 17, 30, "$15"),
        ("Live Jazz at Tomi Jazz Speakeasy", "https://www.tomijazz.com/", 5, 17, 30, "$15"),
    ]),
    ("Squarrel Cafe", "https://www.squarrelcafe.com/", "gaming", [
        ("D&D One-Shot Night & Board Games @ Squarrel Cafe (Brooklyn)", "https://www.squarrelcafe.com/", 2, 18, 0, "$10"),
    ]),
    ("Gamestoria", "https://gamestoria.com/", "gaming", [
        ("Gamestoria Astoria Wednesday Dungeons & Dragons Campaign Night", "https://gamestoria.com/", 2, 19, 0, "$10–$15"),
    ]),
    ("Black Cat LES", "https://www.eventbrite.com/d/ny--new-york/baby-shoes/", "comedy", [
        ("Baby Shoes Stand-Up Comedy Show @ Black Cat LES", "https://www.eventbrite.com/d/ny--new-york/baby-shoes/", 2, 19, 0, "Free"),
    ]),
    ("Kills Boro Brewing Company", "https://www.killsboro.com/events", "music", [
        ("Lofi Jazz Night @ Kills Boro Brewing Taproom (Staten Island)", "https://www.killsboro.com/events", 2, 19, 0, "Free"),
    ]),
    ("David Rubenstein Atrium", "https://www.lincolncenter.org/series/atrium-presents", "music", [
        ("David Rubenstein Atrium Free Live Performance @ Lincoln Center", "https://www.lincolncenter.org/series/atrium-presents", 2, 19, 30, "Free"),
        ("David Rubenstein Atrium Free Live Performance @ Lincoln Center", "https://www.lincolncenter.org/series/atrium-presents", 3, 19, 30, "Free"),
    ]),
    ("Brooklyn Music Kitchen", "https://www.brooklynmusickitchen.com/", "music", [
        ("Legendary Locals Open Mic with Live House Band @ Brooklyn Music Kitchen", "https://www.brooklynmusickitchen.com/", 2, 20, 0, "Free / $10"),
    ]),
    ("Sanger Hall", "https://sangerhall.com/", "film", [
        ("Sunnyside Horror Society Cult Movie Screening @ Sanger Hall (Queens)", "https://sangerhall.com/", 2, 20, 0, "Free"),
    ]),
    ("Prohibition", "https://prohibition.net/", "music", [
        ("Live Music at Prohibition Supper Club (Upper West Side)", "https://prohibition.net/", 2, 20, 30, "Free entry"),
        ("Live Music at Prohibition Supper Club (Upper West Side)", "https://prohibition.net/", 3, 20, 30, "Free entry"),
        ("Live Music at Prohibition Supper Club (Upper West Side)", "https://prohibition.net/", 4, 21, 0, "Free entry"),
        ("Live Music at Prohibition Supper Club (Upper West Side)", "https://prohibition.net/", 5, 21, 0, "Free entry"),
    ]),
]

ANNUAL_LANDMARK_EVENTS = [
    {
        "name": "Zombie Disco Block Party @ Elizabeth Street Garden",
        "date": "2026-10-30T18:30:00-04:00",
        "venue": "Elizabeth Street Garden (211 Elizabeth St)",
        "url": "https://www.elizabethstreetgarden.com/",
        "price": "Free",
        "category": "party",
        "description": "Annual outdoor Halloween-season community block party on Elizabeth Street outside Elizabeth Street Garden with DJs, open dance floors, and costumes.",
    },
    {
        "name": "Brooklyn FAM: Festival of Arts & Music",
        "date": "2026-11-01T11:00:00-05:00",
        "venue": "Prospect Park Boathouse (Brooklyn)",
        "url": "https://www.prospectpark.org/",
        "price": "Free",
        "category": "community",
        "description": "Annual free family-friendly festival featuring live music and dance performances, interactive workshops, and public art celebrating diverse diasporic voices.",
    },
    {
        "name": "53rd Annual Village Halloween Parade",
        "date": "2026-10-31T19:00:00-04:00",
        "venue": "Greenwich Village (6th Ave & Spring St)",
        "url": "https://halloween-nyc.com/",
        "price": "Free",
        "category": "party",
        "description": "NYC's iconic world-famous Halloween parade along 6th Avenue from Spring St to 16th St. Costumed participants join open marching.",
    },
    {
        "name": "IAAC Literary Festival 2026 (Day 1)",
        "date": "2026-11-14T10:00:00-05:00",
        "venue": "Bohemian National Hall",
        "address": "321 E 73rd St, New York, NY 10021",
        "lat": 40.7692,
        "lng": -73.9575,
        "url": "https://iaac.us/iaac-literary-festival-2026/",
        "price": "Free",
        "category": "books",
        "description": "The Indo-American Arts Council's annual celebration of South Asian literature, poetry, and storytelling featuring renowned authors, discussions, book signings, and panels.",
    },
    {
        "name": "Great Ginkgo Tree Celebration",
        "date": "2026-11-14T11:00:00-05:00",
        "venue": "Isham Park (Inwood)",
        "address": "Broadway & Isham St, New York, NY 10034",
        "lat": 40.8687,
        "lng": -73.9213,
        "url": "https://www.nycgovparks.org/events/2026/11/14/great-ginkgo-tree-celebration",
        "price": "Free",
        "category": "outdoors",
        "description": "Celebrate Isham Park's historic Great Ginkgo tree with nature walks, autumn craft activities, live music, hot cider, and community storytelling in Inwood.",
    },
    {
        "name": "IAAC Literary Festival 2026 (Day 2)",
        "date": "2026-11-15T11:00:00-05:00",
        "venue": "Bohemian National Hall",
        "address": "321 E 73rd St, New York, NY 10021",
        "lat": 40.7692,
        "lng": -73.9575,
        "url": "https://iaac.us/iaac-literary-festival-2026/",
        "price": "Free",
        "category": "books",
        "description": "Day 2 of Indo-American Arts Council's celebration of South Asian literature, poetry readings, and author conversations at Bohemian National Hall.",
    },
    {
        "name": "Tibet Film Festival: Zine-Making Workshop",
        "date": "2026-11-15T11:00:00-05:00",
        "venue": "Tibet House US",
        "address": "22 W 15th St, New York, NY 10011",
        "lat": 40.7371,
        "lng": -73.9937,
        "url": "https://tibetfilmfestival.org/",
        "price": "Free",
        "category": "film",
        "description": "Hands-on creative zine-making workshop exploring Tibetan diaspora stories, memory, and visual culture at Tibet House US.",
    },
    {
        "name": "Tibet Film Festival: Shorts + My Sweet Pala",
        "date": "2026-11-15T14:00:00-05:00",
        "venue": "Tibet House US",
        "address": "22 W 15th St, New York, NY 10011",
        "lat": 40.7371,
        "lng": -73.9937,
        "url": "https://tibetfilmfestival.org/",
        "price": "$15",
        "category": "film",
        "description": "Curated showcase of Tibetan short films followed by the feature presentation of My Sweet Pala and filmmaker discussion at Tibet House US.",
    },
    {
        "name": "Rock Without Borders x Gladiolus Showcase",
        "date": "2026-11-15T18:00:00-05:00",
        "venue": "The Delancey",
        "address": "168 Delancey St, New York, NY 10002",
        "lat": 40.7186,
        "lng": -73.9868,
        "url": "https://thedelancey.com/",
        "price": "$10",
        "category": "music",
        "description": "Rock Without Borders and Gladiolus live indie rock and alternative band showcase across multiple floors at The Delancey in the Lower East Side.",
    },
    {
        "name": "100th Annual Macy's Thanksgiving Day Parade",
        "date": "2026-11-28T08:30:00-05:00",  # moved from Thu Nov 26 for the storm (first postponement ever)
        "venue": "Upper West Side to Herald Square (6th Ave)",
        "url": "https://www.macys.com/s/parade/",
        "price": "Free",
        "category": "community",
        "description": "The 100th Macy's Thanksgiving Day Parade, moved from Thanksgiving to Saturday Nov 28 because of the storm, stepping off at 77th & Central Park West down to 34th St.",
    },
    {
        "name": "Rockefeller Center Christmas Tree Lighting Ceremony",
        "date": "2026-12-02T19:00:00-05:00",
        "venue": "Rockefeller Plaza",
        "url": "https://www.rockefellercenter.com/events/rockefeller-center-christmas-tree-lighting/",
        "price": "Free",
        "category": "community",
        "description": "Live musical performances and the ceremonial lighting of the world-famous Rockefeller Center Christmas Tree.",
    },
    {
        "name": "Times Square New Year's Eve Ball Drop & Celebration",
        "date": "2026-12-31T18:00:00-05:00",
        "venue": "Times Square Plaza",
        "url": "https://www.timessquarenyc.org/events/new-years-eve",
        "price": "Free",
        "category": "party",
        "description": "The global New Year's Eve celebration featuring live star performances, commercial hourly countdowns, and the midnight crystal ball drop.",
    },
    {
        "name": "Lunar New Year Chinatown Firecracker Ceremony & Cultural Festival",
        "date": "2027-02-17T11:00:00-05:00",
        "venue": "Sara D. Roosevelt Park (Chinatown)",
        "url": "https://betterchinatown.com/",
        "price": "Free",
        "category": "community",
        "description": "Traditional firecrackers to ward off evil spirits, lion dance troupes, martial arts, and cultural performances welcoming the New Year.",
    },
    {
        "name": "266th New York City St. Patrick's Day Parade",
        "date": "2027-03-17T11:00:00-04:00",
        "venue": "Fifth Avenue (44th St to 79th St)",
        "url": "https://www.nycstpatricksparade.org/",
        "price": "Free",
        "category": "community",
        "description": "The world's oldest and largest civilian parade, marching up Fifth Avenue past St. Patrick's Cathedral with bands, bagpipes, and Irish societies.",
    },
    {
        "name": "Museum Mile Festival 2027",
        "date": "2027-06-08T18:00:00-04:00",
        "venue": "Fifth Avenue (82nd St to 110th St)",
        "url": "https://www.museummilefestival.org/",
        "price": "Free",
        "category": "art",
        "description": "Fifth Avenue is closed to traffic for 28 blocks as 8 world-class museums (The Met, Guggenheim, Cooper Hewitt, El Museo, etc.) open free to the public.",
    },
    {
        "name": "45th Annual Coney Island Mermaid Parade",
        "date": "2027-06-19T13:00:00-04:00",
        "venue": "Coney Island (Surf Ave)",
        "url": "https://www.coneyisland.com/mermaidparade",
        "price": "Free",
        "category": "party",
        "description": "The nation's largest art parade celebrating marine mythology and artistic self-expression on the historic Coney Island Boardwalk.",
    },
    {
        "name": "NYC Pride March 2027",
        "date": "2027-06-27T12:00:00-04:00",
        "venue": "Fifth Avenue & Greenwich Village",
        "url": "https://www.nycpride.org/",
        "price": "Free",
        "category": "community",
        "description": "The monumental annual civil rights march from 25th St down 5th Ave past the Stonewall National Monument to 16th St.",
    },
]


# Events a weather call or the like moved after the feeds listed them: every source's listing of
# the event itself (an exact title, so viewing parties and brunches aren't dragged along) on the
# old local date moves to the new start. Drop entries once the new date has passed.
MOVED_EVENTS = [
    (re.compile(r"^(?:the\s+)?(?:100th\s+)?(?:annual\s+)?macy[\u2019']?s\s+thanksgiving\s+day\s+parade(?:\s+2026)?$", re.I),
     date(2026, 11, 26), datetime(2026, 11, 28, 8, 30, tzinfo=EASTERN),
     "Moved from Thursday Nov 26 to Saturday Nov 28 because of the storm."),
]


def _apply_moved_events(results, moved=None):
    """Re-date listings of events that were moved (MOVED_EVENTS). Returns how many moved."""
    moved = MOVED_EVENTS if moved is None else moved
    n = 0
    for r in results:
        for e in r.get("events") or []:
            name = re.sub(r"\s+", " ", (e.get("name") or "")).strip()
            for name_re, old_day, new_start, note in moved:
                if not name_re.match(name):
                    continue
                try:
                    when = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
                except ValueError:
                    continue
                if (when if when.tzinfo else when.replace(tzinfo=EASTERN)).astimezone(EASTERN).date() != old_day:
                    continue
                e["date"] = new_start.astimezone(timezone.utc).isoformat()
                e.pop("end", None)  # the old end time belongs to the old date
                desc = e.get("description") or ""
                if note not in desc:
                    e["description"] = f"{note} {desc}".strip()
                n += 1
    return n


def _expand_manual_recurring(weeks=8):
    today = datetime.now(EASTERN).date()
    results = []
    for venue, venue_url, default_cat, items in MANUAL_RECURRING_EVENTS:
        events = []
        for item in items:
            name, url, weekday, hour, minute = item[:5]
            price = item[5] if len(item) > 5 else None
            season = item[6] if len(item) > 6 else None
            ahead = (weekday - today.weekday()) % 7
            first_day = today + timedelta(days=ahead)
            for w in range(weeks):
                d = first_day + timedelta(weeks=w)
                if season:
                    sm, em = season
                    if sm <= em and not (sm <= d.month <= em):
                        continue
                    if sm > em and not (d.month >= sm or d.month <= em):
                        continue
                dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)
                events.append({
                    "name": name,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": url,
                    "venue": venue,
                    "price": price,
                    "category": default_cat,
                })
        results.append({
            "venue": venue,
            "url": venue_url,
            "events": events,
            "error": None,
        })

    # Append upcoming landmark annual NYC events
    now_utc = datetime.now(timezone.utc)
    annual_evs = []
    for a in ANNUAL_LANDMARK_EVENTS:
        try:
            dt = datetime.fromisoformat(a["date"].replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=EASTERN)
            if dt.astimezone(timezone.utc) >= now_utc:
                annual_evs.append(a.copy())
        except Exception:
            continue
    if annual_evs:
        results.append({
            "venue": "NYC Landmark Celebrations & Annual Parades",
            "url": "https://www.nycgo.com/events/",
            "events": annual_evs,
            "error": None,
        })

    return results


# --- Registered Venues ---
# --- Museum exhibitions -------------------------------------------------------------------------
_EXHIBIT_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_EXHIBIT_DATE = r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d))?"
_EXHIBIT_DATE_RE = re.compile(_EXHIBIT_DATE, re.I)
_EXHIBIT_THROUGH_RE = re.compile(r"\b(?:through|thru|until|closes)\s+(?:\w+day,?\s+)?" + _EXHIBIT_DATE, re.I)
_EXHIBIT_NOISE_RE = re.compile(r"^(?:(?:on view|now on view|current|image|exhibition|get tickets|learn more|focus gallery)\b:?\s*)+", re.I)


def _exhibit_dates(text, today):
    """(start or None, end) from "Through January 24, 2027", "Oct. 15, 2026 – Jan. 11, 2027" or
    "October 29–December 6, 2026". (None, None) for "Opens March 12" and "Ongoing"."""
    text = (text or "").replace("\xa0", " ")

    def to_date(mon, day, year, fallback):
        try:
            return date(int(year or fallback), _EXHIBIT_MONTHS.index(mon.lower()[:3]) + 1, int(day))
        except ValueError:
            return None

    m = _EXHIBIT_THROUGH_RE.search(text)
    if m:
        end = to_date(m.group(1), m.group(2), m.group(3), today.year)
        if end and not m.group(3) and end < today:  # "Through January 18" seen in November
            end = end.replace(year=end.year + 1)
        return None, end
    found = _EXHIBIT_DATE_RE.findall(text[:160])
    if len(found) < 2 or re.match(r"\s*(?:opens|opening|coming|upcoming)\b", text[:text.lower().find(found[0][0])] or "", re.I):
        return None, None
    end = to_date(found[1][0], found[1][1], found[1][2] or found[0][2], today.year)
    if not end:
        return None, None
    start = to_date(found[0][0], found[0][1], found[0][2], end.year)
    return (start.replace(year=start.year - 1) if start and start > end else start), end


def _exhibit_title(a, box, text):
    heading = a.find(["h1", "h2", "h3", "h4"]) or box.find(["h1", "h2", "h3", "h4"])
    name = (heading or a).get_text(" ", strip=True).replace("\xa0", " ")
    name = re.sub(r"^read more about\s+", "", _EXHIBIT_NOISE_RE.sub("", name), flags=re.I)
    if not name:  # an image link: the title is in the card's text
        name = _EXHIBIT_NOISE_RE.sub("", text)
    # A card with no heading runs its title into the dates
    name = re.split(r"\s+(?:through|thru|until|opens|ongoing)\b|\s+" + _EXHIBIT_DATE, name, maxsplit=1, flags=re.I)[0]
    name = re.split(r"\s+read more about\b", name, maxsplit=1, flags=re.I)[0]
    words = name.split()
    half = len(words) // 2
    if half and len(words) % 2 == 0 and words[:half] == words[half:]:  # image alt text + title
        name = " ".join(words[:half])
    return re.sub(r"\s+", " ", name).strip(" .:|–—-")


def _exhibit_cards(soup, base, href_re):
    """(title, link, text) per exhibition link. Climbs to the nearest box with dates in it, and
    gives up at one that holds other exhibitions' links, whose dates aren't this one's."""
    for bad in soup(["script", "style", "nav", "footer"]):
        bad.decompose()
    rx = re.compile(href_re)
    seen = set()
    for a in soup.find_all("a", href=rx):
        link = urljoin(base, a["href"]).split("?")[0]
        if link in seen or link.rstrip("/") == base.rstrip("/"):
            continue
        box, text = a, ""
        while box is not None and box.name != "body":
            links = {urljoin(base, x["href"]).split("?")[0] for x in box.find_all("a", href=rx)}
            if len(links | {link}) > 1:
                break
            candidate = box.get_text(" ", strip=True).replace("\xa0", " ")
            if _EXHIBIT_DATE_RE.search(candidate):
                text = candidate
                break
            box = box.parent
        if text and len(text) < 600:
            seen.add(link)
            yield _exhibit_title(a, box, text), link, text


_EXHIBITION_PAGES = (  # venue, address, page, exhibition link pattern
    ("Whitney Museum of American Art", "99 Gansevoort St, New York, NY 10014", "https://whitney.org/exhibitions", r"/exhibitions/[a-z0-9-]+$"),
    ("Museum of the City of New York", "1220 5th Ave, New York, NY 10029", "https://www.mcny.org/exhibitions", r"/exhibition/[a-z0-9-]+"),
    ("The Jewish Museum", "1109 5th Ave, New York, NY 10128", "https://thejewishmuseum.org/exhibitions/", r"/exhibitions/[a-z0-9-]+"),
    ("Noguchi Museum", "9-01 33rd Rd, Queens, NY 11106", "https://www.noguchi.org/museum/exhibitions/current", r"/museum/exhibitions/view/"),
    ("The Studio Museum in Harlem", "144 W 125th St, New York, NY 10027", "https://www.studiomuseum.org/exhibitions", r"/exhibitions/[a-z0-9-]+"),
    ("International Center of Photography", "84 Ludlow St, New York, NY 10002", "https://www.icp.org/exhibitions", r"/exhibitions/[a-z0-9%-]+"),
    ("Museum of the Moving Image", "36-01 35th Ave, Queens, NY 11106", "https://movingimage.org/whats-on/exhibitions/", r"/event/[a-z0-9-]+"),
    ("The Bronx Museum of the Arts", "1040 Grand Concourse, Bronx, NY 10456", "https://bronxmuseum.org/exhibitions/", r"/exhibition/[a-z0-9-]+"),
    ("Neue Galerie", "1048 5th Ave, New York, NY 10028", "https://www.neuegalerie.org/exhibitions", r"/exhibitions/[a-z0-9-]+"),
)


def scrape_museum_exhibitions(url, ua):
    """What's on view at the museums whose exhibition pages can be read. These have no date of their
    own, so they go in the site's "On view now" section instead of on a day. Shows that haven't
    opened or have closed are left out."""
    today = datetime.now(EASTERN).date()
    events, errors = [], []
    for venue, address, page, href_re in _EXHIBITION_PAGES:
        try:
            soup = fetch_soup(page, ua)
        except Exception as ex:
            errors.append(f"{venue}: {ex}")
            continue
        for name, link, text in _exhibit_cards(soup, page, href_re):
            start, end = _exhibit_dates(text, today)
            if not name or not end or end < today or (start and start > today):
                continue
            events.append({"name": name, "date": None, "ends": end.isoformat(), "url": link, "venue": venue, "address": address,
                           "price": None, "category": "art", "_exhibition": True,
                           "description": f"Exhibition on view through {end.strftime('%B')} {end.day}, {end.year}."})
    if len(errors) == len(_EXHIBITION_PAGES):
        raise RuntimeError(errors[0][:200])
    return events


def scrape_bbg_lightscape(url, ua):
    """Lightscape at Brooklyn Botanic Garden, from BBG's own page. The page gives the run ("November 20,
    2026-January 3, 2027") and the ticket prices; entry is timed through the ticketing widget, so the
    listing carries no clock time. Before opening it sits on opening day; while it runs it goes in "On
    view now" until the last night."""
    soup = fetch_soup(url, ua)
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True).replace("\u2013", "-").replace("\u2014", "-"))
    m = re.search(r"([A-Z][a-z]+) (\d{1,2}), (\d{4})\s*-\s*([A-Z][a-z]+) (\d{1,2}), (\d{4})", text)
    if not m:
        raise RuntimeError("Lightscape dates not found on the page")
    try:
        start = datetime.strptime(" ".join(m.group(1, 2, 3)), "%B %d %Y").date()
        end = datetime.strptime(" ".join(m.group(4, 5, 6)), "%B %d %Y").date()
    except ValueError:
        raise RuntimeError("Lightscape dates not readable")
    today = datetime.now(EASTERN).date()
    if end < today:
        return []
    prices = [int(x) for x in re.findall(r"\bAdult \$(\d{2,3})\b", text)]
    event = {
        "name": "Lightscape at Brooklyn Botanic Garden", "url": url, "venue": "Brooklyn Botanic Garden",
        "address": "990 Washington Ave, Brooklyn, NY 11225", "category": "outdoors",
        "price": f"From ${min(prices)}" if prices else None,
        "description": f"After-dark illuminated trail through the Garden, {start.strftime('%B')} {start.day} - "
                       f"{end.strftime('%B')} {end.day}. Timed tickets.",
    }
    if start > today:
        event["date"] = datetime(start.year, start.month, start.day, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
    else:
        event.update({"date": None, "ends": end.isoformat(), "_exhibition": True})
    return [event]


_FULL_MONTHS_RE = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
_RUN_RE = re.compile(_FULL_MONTHS_RE + r"\s+(\d{1,2})(?:,\s*(\d{4}))?(?:\s*-\s*(?:" + _FULL_MONTHS_RE
                     + r"\s+)?(\d{1,2}))?(?:,\s*(\d{4}))?")


def _run_dates(text, today=None):
    """(start, end) dates from a show card's run: "December 4-20, 2026", "November 11-December 6",
    "December 3 - 6", "December 14". A missing year is the one that puts the run nearest today (a card
    for "January 14-17" seen in December is next year's)."""
    today = today or datetime.now(EASTERN).date()
    m = _RUN_RE.search((text or "").replace("\u2013", "-").replace("\u2014", "-"))
    if not m:
        return None
    m1, d1, y1, m2, d2, y2 = m.groups()
    year = int(y2 or y1 or 0)
    def make(mon, day, yr):
        return datetime.strptime(f"{mon} {day} {yr}", "%B %d %Y").date()
    try:
        if year:
            end = make(m2 or m1, d2 or d1, year)
            start = make(m1, d1, int(y1) if y1 else year)
            if start > end:  # "December 28-January 3, 2027"
                start = make(m1, d1, year - 1)
        else:
            end = make(m2 or m1, d2 or d1, today.year)
            if (today - end).days > 120:
                end = make(m2 or m1, d2 or d1, today.year + 1)
            start = make(m1, d1, end.year)
            if start > end:
                start = make(m1, d1, end.year - 1)
    except ValueError:
        return None
    return start, end


def scrape_lamama(url, ua, venue="La MaMa", address="66 E 4th St, New York, NY 10003"):
    """La MaMa's Now Playing page: one card per production with its run ("December 4-20, 2026") and a "More
    Information" link to the show's page. Performance times only live in the OvationTix box office, so like
    Lightscape a production sits on its opening day before it opens and in "On view now" while it runs."""
    soup = fetch_soup(url, ua)
    today = datetime.now(EASTERN).date()
    events, seen = [], set()
    for a in soup.find_all("a", href=True):
        if a.get_text(" ", strip=True).lower() != "more information":
            continue
        card = a
        for _ in range(4):
            card = card.parent
            if card is None or card.find(re.compile(r"^h[1-6]$")):
                break
        heading = card.find(re.compile(r"^h[1-6]$")) if card is not None else None
        if heading is None:
            continue
        name = heading.get_text(" ", strip=True)
        text = card.get_text(" ", strip=True)
        run = _run_dates(text, today)
        href = urljoin(url, a["href"])
        if not name or not run or href in seen:
            continue
        seen.add(href)
        start, end = run
        if end < today:
            continue
        img = card.find("img")
        image = (img.get("data-src") or img.get("src")) if img else None
        event = {"name": name, "url": href, "venue": venue, "address": address, "category": "theater",
                 "image": urljoin(url, image) if image and not image.startswith("data:") else None}
        if start > today:
            event["date"] = datetime(start.year, start.month, start.day, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
            if end > start:
                event["description"] = f"Runs {start.strftime('%B')} {start.day} - {end.strftime('%B')} {end.day}."
        else:
            event.update({"date": None, "ends": end.isoformat(), "_exhibition": True})
        events.append(event)
    if not events and not soup.find(string=re.compile("More Information", re.I)):
        raise RuntimeError("La MaMa: no show cards on the Now Playing page (layout changed?)")
    try:  # a transfer in its own run ("A VIEW FROM THE BRIDGE can be seen at La MaMa through February 2027")
        time.sleep(1)
        home = fetch_soup(urljoin(url, "/"), ua)
        events.extend(e for e in _lamama_banner_runs(str(home), venue, address, today) if e["url"] not in seen)
    except Exception as exc:  # noqa: BLE001 - the Now Playing cards are the main source
        print(f"La MaMa homepage: {exc}")
    return events


_HEADLINE_SMALL = {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}


def _headline_case(text):
    words = text.lower().split()
    return " ".join(w if i and w in _HEADLINE_SMALL else w[:1].upper() + w[1:] for i, w in enumerate(words))


def _lamama_banner_runs(page, venue, address, today):
    """Homepage banners for productions running at La MaMa but booked by someone else (not on Now Playing):
    "<TITLE> can be seen at La MaMa through <Month> [<Year>]", with the show's own site behind LEARN MORE."""
    events = []
    for m in re.finditer(r"([A-Z0-9][A-Z0-9 '’&:!,.\-]{2,80}?)\s+can be seen at La\s?MaMa through\s+" + _FULL_MONTHS_RE
                         + r"(?:\s+(\d{4}))?", page):
        name = _headline_case(m.group(1).strip(" ,.-"))
        month = datetime.strptime(m.group(2), "%B").month
        year = int(m.group(3)) if m.group(3) else (today.year + (month < today.month))
        last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
        if last < today:
            continue
        link = re.search(r'href="([^"]+)"[^>]*>\s*(?:<[^>]+>\s*)*LEARN MORE', page[m.end():m.end() + 4000], re.I)
        href = html.unescape(link.group(1)).split("?")[0] if link else "https://lamama.org/"
        events.append({"name": name, "url": href, "venue": venue, "address": address, "category": "theater",
                       "date": None, "ends": last.isoformat(), "_exhibition": True,
                       "description": f"Running at La MaMa through {m.group(2)} {year}."})
    return events


def scrape_holiday_display(url, ua, name, venue, address, start, end, description, price=None, category="art"):
    """A hand-maintained seasonal display (a museum's holiday tree and the like), for venues whose own
    sites block scripts (AMNH answers with a CAPTCHA, the Met with a Vercel security checkpoint), so
    nothing is fetched: the run comes from the source's kwargs and has to be updated each season.
    Before opening it sits on opening day; while it runs it goes in "On view now" until the last day;
    after that it returns nothing."""
    start_d, end_d = date.fromisoformat(start), date.fromisoformat(end)
    today = datetime.now(EASTERN).date()
    if end_d < today:
        return []
    event = {"name": name, "url": url, "venue": venue, "address": address, "category": category,
             "price": price, "description": description}
    if start_d > today:
        event["date"] = datetime(start_d.year, start_d.month, start_d.day, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
    else:
        event.update({"date": None, "ends": end_d.isoformat(), "_exhibition": True})
    return [event]


def scrape_seasonal_nights(url, ua, name, venue, address, start, end, description, open_time=None,
                           close_time=None, closed=(), weekdays=None, price=None, category="outdoors",
                           lat=None, lng=None, tz="America/New_York", days=45):
    """A hand-maintained seasonal run that is open on set days (a zoo's holiday lights each evening,
    a Christmas market, a weekends-only fair), listed once per open day so it lands on each day's page
    and in the per-day API files the weekend roundups read. Nothing is fetched: the run comes from the
    source's kwargs (dates checked on the venue's own site) and has to be updated each season.

    start/end: ISO dates of the run. open_time/close_time: "HH:MM" local, or None when the hours aren't
    published (the listing then sits at midnight, which reads as "time not known"). closed: ISO dates the
    run is dark. weekdays: open weekdays (Monday=0), or None for every day."""
    zone = ZoneInfo(tz)
    start_d, end_d = date.fromisoformat(start), date.fromisoformat(end)
    today = datetime.now(zone).date()
    dark = {date.fromisoformat(d) for d in closed}
    oh, om = (int(x) for x in (open_time or "00:00").split(":"))
    events = []
    day = max(start_d, today)
    while day <= min(end_d, today + timedelta(days=days)):
        if day not in dark and (weekdays is None or day.weekday() in weekdays):
            begin = datetime(day.year, day.month, day.day, oh, om, tzinfo=zone)
            ev = {"name": name, "url": url, "venue": venue, "address": address, "category": category,
                  "price": price, "description": description,
                  "date": begin.astimezone(timezone.utc).isoformat()}
            if not open_time:
                ev["_time_unknown"] = True
            if close_time:
                ch, cm = (int(x) for x in close_time.split(":"))
                ev["end"] = datetime(day.year, day.month, day.day, ch, cm, tzinfo=zone).astimezone(timezone.utc).isoformat()
            if lat is not None and lng is not None:
                ev["lat"], ev["lng"] = lat, lng
            events.append(ev)
        day += timedelta(days=1)
    return events


def _next_data(url, ua):
    """The __NEXT_DATA__ JSON a Next.js page embeds, or {}."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    return json.loads(m.group(1)) if m else {}


def scrape_studio_museum_events(url, ua, default_category="art"):
    """The Studio Museum in Harlem's programs (Studio Sunday, talks, art-making) from /events.

    The CMS stamps wall-clock New York times with a Pacific offset ("11:00:00-08:00" for an
    11 AM event), so the offset is dropped and the time is read as Eastern."""
    events = []
    try:
        items = (((_next_data(url, ua).get("props") or {}).get("pageProps") or {}).get("events") or {}).get("items") or []
    except Exception as e:
        print(f"Studio Museum fetch error: {e}")
        return events
    now = datetime.now(EASTERN)
    for it in items:
        title = (it.get("title") or "").strip()
        start = (it.get("dateStart") or "")[:19]
        if not title or not start:
            continue
        try:
            dt = datetime.fromisoformat(start).replace(tzinfo=EASTERN)
        except ValueError:
            continue
        end = (it.get("dateEnd") or "")[:19]
        if dt < now - timedelta(hours=6):
            continue
        addr = (it.get("address") or [{}])[0] or {}
        types = ", ".join(t.get("title") for t in it.get("types") or [] if t.get("title"))
        e = {
            "name": title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "venue": "The Studio Museum in Harlem",
            "address": "144 W 125th St, New York, NY 10027" if "125th" in (addr.get("addressAddress") or "125th")
                       else f"{addr.get('addressTitle', '')}, {addr.get('addressAddress', '')}".strip(", "),
            "url": f"https://www.studiomuseum.org/events/{it['slug']}" if it.get("slug") else url,
            "category": guess_category(f"{title} {types}", default_category, venue="The Studio Museum in Harlem"),
            "description": " · ".join(x for x in (it.get("dateText"), types) if x),
            "source": "The Studio Museum in Harlem",
        }
        if end:
            try:
                e["end"] = datetime.fromisoformat(end).replace(tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
        if re.search(r"\bfree\b", f"{title} {it.get('dateText') or ''}", re.I) or "studio sunday" in title.lower():
            e["price"] = "Free"
        events.append(e)
    return events


SECOND_CITY_NY = ("The Second City New York", "64 N 9th St, Brooklyn, NY 11249")


def scrape_second_city_ny(url, ua, default_category="comedy", max_shows=40):
    """The Second City's Williamsburg theater: list the New York shows, then read each show page's
    embedded ticketing data (base64 JSON) for every performance's UTC start, price and sell-out."""
    events = []
    try:
        listing = json.dumps(_next_data(url, ua))
    except Exception as e:
        print(f"Second City fetch error: {e}")
        return events
    uris = list(dict.fromkeys(re.findall(r'"uri":\s*"(/shows/new-york/[a-z0-9-]+/?)"', listing)))[:max_shows]
    now = datetime.now(timezone.utc)
    for uri in uris:
        show_url = "https://www.secondcity.com" + uri.rstrip("/")
        try:
            raw = json.dumps(_next_data(show_url, ua))
        except Exception as e:
            print(f"Second City show error {uri}: {e}")
            continue
        for b64 in re.findall(r'"patronticketData":\s*"([A-Za-z0-9+/=]+)"', raw):
            try:
                data = json.loads(base64.b64decode(b64 + "==="))
            except Exception:
                continue
            name = re.sub(r"\s*[-–]\s*NYC(?:\s*[-–]?\s*NYC)?\s*$", "", (data.get("name") or "").strip())
            for inst in data.get("instances") or []:
                iso = ((inst.get("formattedDates") or {}).get("ISO8601") or "").replace("Z", "+00:00")
                try:
                    dt = datetime.fromisoformat(iso)
                except ValueError:
                    continue
                if dt < now or not name:
                    continue
                prices = [lv.get("price") for a in inst.get("allocations") or [] for lv in a.get("levels") or []
                          if isinstance(lv.get("price"), (int, float))]
                low = min(prices) if prices else None
                e = {
                    "name": name,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "venue": SECOND_CITY_NY[0],
                    "address": SECOND_CITY_NY[1],
                    "url": show_url + "/",
                    "price": "Free" if low == 0 else (f"${low:g}" if low else None),
                    "category": guess_category(name, default_category, venue=SECOND_CITY_NY[0]),
                    "source": "The Second City New York",
                }
                if str(inst.get("soldOut")) in ("1", "True", "true") or inst.get("saleState") == "soldOut":
                    e["sold_out"] = True
                events.append(e)
    return events


_BLI_MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july",
                                           "august", "september", "october", "november", "december"), 1)}
_BLI_TIME = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[-–]\s*\d{1,2}(?::\d{2})?\s*(am|pm)"


def _bli_starts(text):
    """Start times ("1:30-3:30pm and 6-8pm") as (hour, minute) pairs; the am/pm of a range's
    start defaults to its end's."""
    out = []
    for m in re.finditer(_BLI_TIME, text, re.I):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        ap = (m.group(3) or m.group(4)).lower()
        if ap == "pm" and h != 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        out.append((h, mi))
    return out


def _bli_dates(text, today):
    """'November 28, December 5, 12, 19, and January 2' -> dates, carrying the month forward and
    rolling into next year for months already past."""
    out, month = [], None
    for tok in re.finditer(r"([A-Za-z]+)?\s*(\d{1,2})\b", text):
        word = (tok.group(1) or "").lower()
        if word in _BLI_MONTHS:
            month = _BLI_MONTHS[word]
        elif word and word not in ("and", "or"):
            continue
        if not month:
            continue
        year = today.year + (1 if month < today.month - 1 else 0)
        try:
            out.append(datetime(year, month, int(tok.group(2))).date())
        except ValueError:
            pass
    return out



# Brooklyn Public Library branches (NYC Open Data feuq-due4), keyed by the name BPL events use
# without " Library": pins events to the branch's neighbourhood.
BPL_BRANCHES = {
    "adams street": ("9 Adams Street, Brooklyn, NY 11201", 40.70330, -73.98966),
    "arlington": ("203 Arlington Avenue, Brooklyn, NY 11207", 40.68069, -73.88724),
    "bay ridge": ("7223 Ridge Boulevard, Brooklyn, NY 11209", 40.63363, -74.02954),
    "bedford": ("496 Franklin Avenue, Brooklyn, NY 11238", 40.68181, -73.95616),
    "borough park": ("1265 43rd Street, Brooklyn, NY 11219", 40.63889, -73.98900),
    "brighton beach": ("16 Brighton First Road, Brooklyn, NY 11235", 40.57611, -73.96677),
    "brooklyn heights": ("280 Cadman Plaza West, Brooklyn, NY 11201", 40.69568, -73.99135),
    "brower park": ("725 St. Marks Avenue, Brooklyn, NY 11216", 40.67537, -73.94857),
    "brownsville": ("61 Glenmore Avenue, Brooklyn, NY 11212", 40.67153, -73.90860),
    "bushwick": ("340 Bushwick Avenue, Brooklyn, NY 11206", 40.70456, -73.93962),
    "canarsie": ("1580 Rockaway Parkway, Brooklyn, NY 11236", 40.64221, -73.89952),
    "carroll gardens": ("396 Clinton Street, Brooklyn, NY 11231", 40.68321, -73.99802),
    "center for brooklyn history": ("128 Pierrepont Street, Brooklyn, NY 11201", 40.69483, -73.99247),
    "central": ("10 Grand Army Plaza, Brooklyn, NY 11238", 40.67234, -73.96822),
    "clarendon": ("2035 Nostrand Avenue, Brooklyn, NY 11210", 40.63574, -73.94763),
    "clinton hill": ("380 Washington Avenue, Brooklyn, NY 11238", 40.68738, -73.96603),
    "coney island": ("1901 Mermaid Avenue, Brooklyn, NY 11224", 40.57664, -73.98606),
    "cortelyou": ("1305 Cortelyou Road, Brooklyn, NY 11226", 40.64080, -73.96597),
    "crown heights": ("560 New York Avenue, Brooklyn, NY 11225", 40.66119, -73.94810),
    "cypress hills": ("1197 Sutter Avenue, Brooklyn, NY 11208", 40.67271, -73.87403),
    "dekalb": ("790 Bushwick Avenue, Brooklyn, NY 11221", 40.69482, -73.92840),
    "dyker": ("8202 13th Avenue, Brooklyn, NY 11228", 40.61631, -74.01199),
    "east flatbush": ("9612 Church Avenue, Brooklyn, NY 11212", 40.65571, -73.91494),
    "eastern parkway": ("1044 Eastern Parkway, Brooklyn, NY 11213", 40.66849, -73.93365),
    "flatbush": ("22 Linden Boulevard, Brooklyn, NY 11226", 40.65193, -73.95824),
    "flatlands": ("2065 Flatbush Avenue, Brooklyn, NY 11234", 40.61977, -73.93321),
    "fort hamilton": ("9424 Fourth Avenue, Brooklyn, NY 11209", 40.61637, -74.03137),
    "gerritsen beach": ("2808 Gerritsen Avenue, Brooklyn, NY 11229", 40.59137, -73.92394),
    "gravesend": ("303 Avenue X, Brooklyn, NY 11223", 40.59054, -73.97181),
    "greenpoint": ("107 Norman Avenue, Brooklyn, NY 11222", 40.72603, -73.95069),
    "highlawn": ("1664 West 13th Street, Brooklyn, NY 11223", 40.60569, -73.98625),
    "homecrest": ("2525 Coney Island Avenue, Brooklyn, NY 11223", 40.59524, -73.96060),
    "jamaica bay": ("9727 Seaview Avenue, Brooklyn, NY 11236", 40.63446, -73.88924),
    "kensington": ("4207 18th Avenue, Brooklyn, NY 11218", 40.63129, -73.97544),
    "kings bay": ("3650 Nostrand Avenue, Brooklyn, NY 11229", 40.59486, -73.94112),
    "kings highway": ("2115 Ocean Avenue, Brooklyn, NY 11229", 40.61026, -73.95311),
    "leonard": ("81 Devoe Street, Brooklyn, NY 11211", 40.71364, -73.94794),
    "macon": ("361 Lewis Avenue, Brooklyn, NY 11233", 40.68300, -73.93481),
    "mapleton": ("1702 60th Street, Brooklyn, NY 11204", 40.62309, -73.98944),
    "marcy": ("617 DeKalb Avenue, Brooklyn, NY 11216", 40.69162, -73.95128),
    "mckinley park": ("6802 Fort Hamilton Parkway, Brooklyn, NY 11219", 40.62919, -74.01184),
    "midwood": ("975 East 16th Street, Brooklyn, NY 11230", 40.62589, -73.96031),
    "mill basin": ("2385 Ralph Avenue, Brooklyn, NY 11234", 40.61987, -73.91702),
    "new lots": ("665 New Lots Avenue, Brooklyn, NY 11207", 40.66516, -73.88607),
    "new utrecht": ("1743 86th Street, Brooklyn, NY 11214", 40.60801, -74.00338),
    "pacific": ("25 Fourth Avenue, Brooklyn, NY 11217", 40.68347, -73.97858),
    "paerdegat": ("850 East 59th Street, Brooklyn, NY 11234", 40.63264, -73.91998),
    "park slope": ("431 6th Avenue, Brooklyn, NY 11215", 40.66824, -73.98346),
    "red hook": ("7 Wolcott Street, Brooklyn, NY 11231", 40.67524, -74.01034),
    "rugby": ("1000 Utica Avenue, Brooklyn, NY 11203", 40.64862, -73.93036),
    "ryder": ("5902 23rd Avenue, Brooklyn, NY 11204", 40.61588, -73.97597),
    "saratoga": ("8 Thomas S. Boyland Street, Brooklyn, NY 11233", 40.68481, -73.91513),
    "sheepshead bay": ("2636 East 14th Street, Brooklyn, NY 11235", 40.58701, -73.95537),
    "spring creek": ("12143 Flatlands Avenue, Brooklyn, NY 11207", 40.65321, -73.88587),
    "stone avenue": ("581 Mother Gaston Boulevard, Brooklyn, NY 11212", 40.66450, -73.90525),
    "sunset park": ("5108 4th Avenue, Brooklyn, NY 11220", 40.64591, -74.01363),
    "ulmer park": ("2602 Bath Avenue, Brooklyn, NY 11214", 40.59269, -73.98863),
    "walt whitman": ("93 Saint Edwards Street, Brooklyn, NY 11205", 40.69449, -73.97773),
    "washington irving": ("360 Irving Avenue, Brooklyn, NY 11237", 40.69750, -73.91220),
    "williamsburgh": ("240 Division Avenue, Brooklyn, NY 11211", 40.70693, -73.95755),
    "windsor terrace": ("160 East 5th Street, Brooklyn, NY 11218", 40.64875, -73.97676),
}
# Program types that are services or for babies/toddlers rather than things to go out to
_BPL_SKIP_TAGS = {
    "storytime", "first five years", "early literacy", "preschool", "toddler time", "babies & books",
    "homework help", "techknowledge", "computer basics", "career", "resume", "immigrant services",
    "esol", "welcome esol", "english conversation group", "saturday storytime", "preschool storytime",
    "multilingual storytime", "story play", "parents and caregivers", "benefit assistance", "social services",
}
_BPL_SKIP_TITLE_RE = re.compile(
    r"(?i)\b(?:story ?time|story play|toddler|bab(?:y|ies)|homework|tutor(?:ing)?|esol|english (?:class|conversation)"
    r"|citizenship|tax (?:help|prep)|tech help|ask a tech|tech time|computer basics|resume|job (?:search|support)"
    r"|career help|notary|pantry|care cabinet|narcan|study (?:hall|time|hour)|pen ?pal|walk-?in hours|office hours"
    r"|one-on-one|by appointment|social work|jasa|playtime|read and play|lunch|food distribution|closed\b"
    r"|grab[ -]*(?:&|and|n)?[ -]*go|bookmobile|counseling|clinic|information session|assistance|ged\b)"
)


def scrape_bpl_events(url, ua, days=HORIZON_DAYS, max_rows=4000):
    """Brooklyn Public Library calendar via the public Solr index behind discover.bklynlibrary.org
    (one request for every in-person event in the window). Services (tech help, ESOL, notary,
    homework help) and baby/toddler storytimes are left out; each event is pinned to its branch."""
    now = int(time.time())
    params = [
        ("fq", "ss_type:event"), ("fq", f"is_event_start_date:[{now - 3600} TO {now + days * 86400}]"),
        ("fq", "is_virtual:0"), ("fq", "is_event_canceled:0"), ("fq", "bs_deleted:false"),
        ("fq", "bs_suppressed:false"), ("rows", str(max_rows)), ("sort", "is_event_start_date asc"),
        ("fl", "id,ts_title,ts_body,ds_event_start_date,ds_event_end_date,ss_event_location,"
               "ts_event_location_master,tm_event_tags,ts_event_age,ss_image_url,ss_node_json"),
    ]
    resp = _SESSION.get(url or "https://discover.bklynlibrary.org/api/select/v2.php", params=params,
                        headers={"User-Agent": ua or UA_CHROME}, timeout=40)
    resp.raise_for_status()
    events, seen = [], set()
    for doc in resp.json().get("response", {}).get("docs", []):
        title = html.unescape(re.sub(r"\s+", " ", doc.get("ts_title") or "")).strip()
        start = doc.get("ds_event_start_date")
        if not title or not start:
            continue
        tags = {t.strip().lower() for t in doc.get("tm_event_tags") or []}
        if tags & _BPL_SKIP_TAGS or _BPL_SKIP_TITLE_RE.search(title):
            continue
        try:
            attrs = json.loads(doc.get("ss_node_json") or "null")["data"]["attributes"]
        except (TypeError, KeyError, ValueError):
            attrs = {}
        alias = ((attrs.get("path") or {}).get("alias") or "")
        if not alias.startswith("/calendar/"):
            continue
        dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        key = (title.lower(), dt.isoformat(), (doc.get("ss_event_location") or "").lower())
        if key in seen:
            continue
        seen.add(key)
        location = (doc.get("ts_event_location_master") or doc.get("ss_event_location") or "").strip()
        branch = re.sub(r"(?i)\s+library$", "", location.split(",")[0].strip())
        entry = {
            "name": title[:120],
            "date": dt.isoformat(),
            "url": "https://www.bklynlibrary.org" + alias,
            "venue": f"{branch} Library" if branch.lower() in BPL_BRANCHES else location or "Brooklyn Public Library",
            "price": "Free",
            "category": guess_category(title + " " + " ".join(sorted(tags)), "community", venue="Brooklyn Public Library"),
            "borough": "Brooklyn",
        }
        if branch.lower() == "central":
            entry["venue"] = "Brooklyn Central Library"
        end = doc.get("ds_event_end_date")
        if end and end != start:
            entry["end"] = datetime.fromisoformat(end.replace("Z", "+00:00")).isoformat()
        body = BeautifulSoup(doc.get("ts_body") or "", "html.parser").get_text(" ", strip=True)
        if body:
            entry["description"] = body[:400]
        if doc.get("ss_image_url"):
            entry["image"] = doc["ss_image_url"]
        offsite = attrs.get("field_event_offsite_address") or {}
        if attrs.get("field_event_offsite") and (offsite.get("address_line1") or "").strip():
            town = (offsite.get("locality") or "Brooklyn").strip().title()
            entry["address"] = f"{offsite['address_line1'].strip().rstrip('&, ')}, {town}, NY {(offsite.get('postal_code') or '').strip()}".strip()
            entry["venue"] = (offsite.get("organization") or location).strip() or entry["venue"]
            if town != "Brooklyn":
                entry.pop("borough")
        elif branch.lower() in BPL_BRANCHES:
            entry["address"], entry["lat"], entry["lng"] = BPL_BRANCHES[branch.lower()]
        else:
            entry["address"] = f"{location}, Brooklyn, NY" if location else "Brooklyn, NY"
        events.append(entry)
    return events


def scrape_bronx_little_italy(url, ua, default_category="community", max_pages=12):
    """Belmont BID (Arthur Avenue) events. Event pages publish their schedule as text:
    'Saturdays 1:30-3:30pm and 6-8pm: November 28, December 5, 12' or a time heading
    ('... from 12pm-2pm:') followed by date lines. Each slot becomes an event named after the
    sentence that introduces it ('The Jolly Holidays will be ...' -> 'The Jolly Holidays')."""
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        print(f"Bronx Little Italy fetch error: {e}")
        return events
    today = datetime.now(EASTERN).date()
    # Only this season's posts: their images live under wp-content/uploads/<this or last year>.
    cards = re.findall(r'<a href="(https://bronxlittleitaly\.com/events/[a-z0-9-]+/?)"[^>]*>\s*<div class="img-container">\s*'
                       r'<img src="[^"]*/uploads/(\d{4})/', resp.text)
    pages = [u for u, y in dict.fromkeys(cards) if int(y) >= today.year - (1 if today.month <= 2 else 0)][:max_pages]
    for page in pages:
        try:
            r = _SESSION.get(page, headers={"User-Agent": ua}, timeout=15)
            r.raise_for_status()
        except Exception as e:
            print(f"Bronx Little Italy page error {page}: {e}")
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        h1 = soup.find("h1")
        page_title = re.sub(r"\s*[-|].*$", "", (h1.get_text(" ", strip=True) if h1 else soup.title.get_text() if soup.title else "")).strip()
        lines = [l.strip() for l in soup.get_text("\n").splitlines() if l.strip()]
        subject, pending_times = None, None
        for line in lines:
            m = re.match(r"^(.{3,60}?)\s+(?:will|is|are)\b", line)
            if m:
                subject = m.group(1).strip()
            head = re.match(r"^(.*?):\s+(.+)$", line)  # "Saturdays 1:30-3:30pm and 6-8pm: November 28, ..."
            if head and _bli_starts(head.group(1)) and _bli_dates(head.group(2), today):
                slots, dates = _bli_starts(head.group(1)), _bli_dates(head.group(2), today)
                pending_times = None
            elif _bli_starts(line) and line.rstrip().endswith(":"):  # "... from 12pm-2pm:" then date lines
                pending_times = _bli_starts(line)
                continue
            elif pending_times and _bli_dates(line, today):
                slots, dates = pending_times, _bli_dates(line, today)
            else:
                continue
            name = f"{subject or page_title} on Arthur Avenue"
            for d in dates:
                for h, mi in slots:
                    dt = datetime(d.year, d.month, d.day, h, mi, tzinfo=EASTERN)
                    if dt.date() < today:
                        continue
                    events.append({
                        "name": name,
                        "date": dt.astimezone(timezone.utc).isoformat(),
                        "venue": "Arthur Avenue (Bronx Little Italy)",
                        "address": "Arthur Ave & E 187th St, Bronx, NY 10458",
                        "url": page,
                        "price": "Free",
                        "category": guess_category(f"{name} {page_title}", default_category, venue="Arthur Avenue"),
                        "description": f"{page_title}. Free; wander the neighborhood's shops and eateries.",
                        "source": "Bronx Little Italy (Belmont BID)",
                    })
    seen, out = set(), []
    for e in events:
        k = (e["name"], e["date"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


CAVEAT = ("Caveat", "21A Clinton St, New York, NY 10002")


def scrape_caveat(url, ua, default_category="comedy"):
    """Caveat (LES comedy, science and storytelling venue) from its own listings API."""
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        records = resp.json().get("records") or []
    except Exception as e:
        print(f"Caveat fetch error: {e}")
        return events
    now = datetime.now(timezone.utc)
    for rec in records:
        f = rec.get("fields") or rec
        name = (f.get("Event") or "").strip()
        start = (f.get("Event start date and time") or "").replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(start)
        except ValueError:
            continue
        if not name or dt < now - timedelta(hours=3):
            continue
        prices = [f.get(k) for k in ("Tickets advance", "Tickets door", "Tickets Livestream") if isinstance(f.get(k), (int, float))]
        low = min(prices) if prices else None
        e = {
            "name": name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "venue": CAVEAT[0],
            "address": CAVEAT[1],
            "url": f.get("Ticket URL") or f.get("Stellar URL") or "https://caveat.nyc/events",
            "price": "Free" if low == 0 else (f"${low:g}" if low else None),
            "category": guess_category(f"{name} {f.get('Short description') or ''}", default_category, venue=CAVEAT[0]),
            "description": (f.get("Short description") or "")[:300],
            "source": "Caveat",
        }
        if str(f.get("Sold out") or "").lower() in ("true", "1", "yes"):
            e["sold_out"] = True
        events.append(e)
    return events


def scrape_plentyofparties(url, ua, default_category="party"):
    """PlentyofParties (speed dating, singles and themed parties) from its events API. One API
    record covers what Eventbrite lists as up to four separate organizer feeds."""
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        items = resp.json()
    except Exception as e:
        print(f"PlentyofParties fetch error: {e}")
        return events
    now = datetime.now(EASTERN)
    for it in items if isinstance(items, list) else []:
        if it.get("isPrivate") or it.get("isClosed") or (it.get("event_city") or "NYC").upper() != "NYC":
            continue
        try:
            dt = datetime.fromisoformat(it.get("event_date") or "").replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if dt < now - timedelta(hours=3):
            continue
        v = it.get("venue") or {}
        addr = ", ".join(x.strip() for x in (v.get("venue_address"), v.get("venue_city"), "NY", (v.get("venue_zip_code") or "").strip()) if x and x.strip())
        name = (it.get("event_name_long") or it.get("event_name") or "").strip()
        venue = (v.get("venue_name") or "").strip() or "PlentyofParties"
        cost = it.get("event_cost")
        e = {
            "name": f"{name} @ {venue}" if venue and venue.lower() not in name.lower() else name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "venue": venue,
            "address": addr or None,
            "url": it.get("custom_url") or it.get("link") or "https://plentyofparties.com/events",
            "price": "Free" if cost == 0 else (f"${cost:g}" if isinstance(cost, (int, float)) else None),
            "category": guess_category(name, default_category, venue=venue),
            "description": " · ".join(x for x in (it.get("event_age_range"), it.get("event_notes")) if x),
            "source": "PlentyofParties",
        }
        if it.get("isSoldOut"):
            e["sold_out"] = True
        events.append(e)
    return events


def scrape_refuge(url, ua, default_category="clubbing"):
    """Refuge Hi-Def Dance Club (East Williamsburg) from its own events API."""
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        items = resp.json().get("events") or []
    except Exception as e:
        print(f"Refuge fetch error: {e}")
        return events
    now = datetime.now(timezone.utc)
    for it in items:
        try:
            dt = datetime.fromisoformat((it.get("start") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt < now - timedelta(hours=3):
            continue
        v = it.get("venue") if isinstance(it.get("venue"), dict) else {}
        lo, hi = it.get("minPrice"), it.get("maxPrice")
        e = {
            "name": (it.get("name") or "").strip(),
            "date": dt.isoformat(),
            "venue": v.get("name") or "Refuge",
            "address": v.get("address") or "366 Ten Eyck St, Brooklyn, NY 11206",
            "url": it.get("url") or "https://refuge.nyc/#/events",
            "price": (f"{lo}–{hi}" if lo and hi and lo != hi else lo) or None,
            "category": default_category,
            "description": (it.get("description") or "")[:300],
            "source": "Refuge",
        }
        if str(it.get("isSoldOut")).lower() == "true":
            e["sold_out"] = True
        if e["name"]:
            events.append(e)
    return events


def _js_object_list(text, var):
    """Entries of a hand-written `window.VAR = [ {key: "value", ...}, ... ];` list."""
    m = re.search(r"window\." + re.escape(var) + r"\s*=\s*\[(.*?)\];", text, re.S)
    if not m:
        return []
    out = []
    for obj in re.findall(r"\{(.*?)\}", m.group(1), re.S):
        out.append({k: v for k, v in re.findall(r'(\w+)\s*:\s*"((?:[^"\\]|\\.)*)"', obj)})
    return out


def _ampm_clock(text):
    """'10 PM' / '9:30 pm' -> (22, 0) / (21, 30), else None."""
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([AaPp])\.?\s*[Mm]", text or "")
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return h, int(m.group(2) or 0)


def scrape_delancey(url, ua, default_category="clubbing"):
    """The Delancey (LES rooftop and club): the venue keeps its nights in a hand-edited events.js
    (DELANCEY_EVENTS, local date + time; DELANCEY_GIGS, local ISO start)."""
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        print(f"Delancey fetch error: {e}")
        return events
    today = datetime.now(EASTERN).date()
    venue, addr = "The Delancey", "168 Delancey St, New York, NY 10002"
    for it in _js_object_list(resp.text, "DELANCEY_EVENTS"):
        hm = _ampm_clock(it.get("time"))
        try:
            d = date.fromisoformat(it.get("date") or "")
        except ValueError:
            continue
        if d < today or not it.get("title"):
            continue
        dt = datetime(d.year, d.month, d.day, *(hm or (21, 0)), tzinfo=EASTERN)
        if hm and hm[0] < 6:  # "1 AM" on a night's listing belongs to the next morning
            dt += timedelta(days=1)
        events.append({
            "name": html.unescape(it["title"]),
            "date": dt.astimezone(timezone.utc).isoformat(),
            "venue": venue, "address": addr,
            "url": it.get("link") or "https://thedelancey.com/events",
            "category": "music" if "band" in (it.get("type") or "").lower() else default_category,
            "description": " · ".join(x for x in (html.unescape(it.get("sub") or ""), it.get("room")) if x),
            "source": "The Delancey",
        })
    for it in _js_object_list(resp.text, "DELANCEY_GIGS"):
        try:
            dt = datetime.fromisoformat(it.get("start") or "").replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if dt.date() < today or not it.get("name"):
            continue
        price = re.search(r"\$\d+", it.get("cta") or "")
        events.append({
            "name": html.unescape(it["name"]),
            "date": dt.astimezone(timezone.utc).isoformat(),
            "venue": venue, "address": addr,
            "url": it.get("url") or "https://thedelancey.com/events",
            "price": price.group(0) if price else None,
            "category": "music",
            "source": "The Delancey",
        })
    return events


def scrape_eventscalendar_co(url, ua, venue=None, address=None, link=None, default_category="music", days=60):
    """Venues whose site embeds the eventscalendar.co widget over a Google Calendar (Sugar Mouse,
    Sour Mouse). `url` is the widget's broker URL (user, project and calendar ids). Recurring
    nights expand to hundreds of rows, so only the next `days` days are kept."""
    events = []
    now = datetime.now(timezone.utc)
    sep = "&" if "?" in url else "?"
    target = url if "from=" in url else f"{url}{sep}from={int(now.timestamp() * 1000)}"
    try:
        resp = _SESSION.get(target, headers={"User-Agent": ua}, timeout=20)
        resp.raise_for_status()
        items = resp.json().get("events") or []
    except Exception as e:
        print(f"eventscalendar.co fetch error ({venue}): {e}")
        return events
    horizon = now + timedelta(days=days)
    for it in items:
        if it.get("allday"):
            continue
        try:
            dt = datetime.fromisoformat(it.get("start_time") or "")
        except ValueError:
            continue
        if dt < now - timedelta(hours=3) or dt > horizon:
            continue
        title = html.unescape((it.get("title") or "").strip())
        if not title or re.search(r"\b(closed|private event|private party|buyout)\b", title, re.I):
            continue
        loc = (it.get("location") or "").strip()
        events.append({
            "name": title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "venue": venue or (loc.split(",")[0] if loc else None),
            "address": address or (", ".join(loc.split(",")[1:]).strip() or None),
            "url": link or url,
            "category": guess_category(title, default_category, venue=venue),
            "description": re.sub(r"<[^>]+>", " ", it.get("description") or "")[:300].strip(),
            "source": venue or "eventscalendar.co",
        })
    return events


def scrape_knickerbocker_jazz(url, ua, default_category="music"):
    """Scrape Knickerbocker Bar & Grill's dated weekend jazz schedule (/music)."""
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)  # polite gate (robots.txt, pacing)
        resp.raise_for_status()
    except Exception as e:
        print(f"Knickerbocker fetch error: {e}")
        return events
    soup = BeautifulSoup(resp.text, "html.parser")
    lines = [l.strip().strip("\u200b").strip() for l in soup.get_text("\n").splitlines()]
    lines = [l for l in lines if l]
    now = datetime.now(EASTERN)
    months = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
              "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12}
    day_re = re.compile(r"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+([A-Za-z]+)\s+(\d{1,2})$", re.I)
    i = 0
    while i < len(lines):
        m = day_re.match(lines[i])
        if m and m.group(1).lower() in months:
            mon = months[m.group(1).lower()]
            day = int(m.group(2))
            yr = now.year + (1 if mon < now.month - 1 else 0)
            musicians = []
            j = i + 1
            while j < len(lines) and j < i + 5 and not day_re.match(lines[j]) and lines[j].upper() != "LOCATION":
                if ":" in lines[j] and any(k in lines[j].lower() for k in ("piano", "bass", "guitar", "sax", "trumpet", "drums", "vocal")):
                    musicians.append(lines[j])
                j += 1
            if musicians:
                try:
                    dt = datetime(yr, mon, day, 21, 0, tzinfo=EASTERN)
                except ValueError:
                    i = j
                    continue
                if dt.date() >= now.date():
                    short_names = [x.split(":", 1)[1].strip() for x in musicians if ":" in x]
                    title = "Weekend Jazz: " + " & ".join(short_names)
                    events.append({
                        "name": title,
                        "date": dt.isoformat(),
                        "venue": "Knickerbocker Bar & Grill",
                        "address": "33 University Place, New York, NY 10003",
                        "url": url,
                        "price": "$3.50",
                        "category": default_category,
                        "description": " · ".join(musicians) + " (9PM–11PM, $3.50 music charge)",
                        "source": "Knickerbocker Bar & Grill",
                    })
            i = j
        else:
            i += 1
    return events


_ALL_VENUES = [
    # Megasites & Aggregators
    {"name": "DoNYC Citywide", "url": "https://donyc.com/events", "ua": UA_CHROME, "scraper": scrape_donyc_calendar, "default_category": None},
    {"name": "The Skint NYC", "url": "https://theskint.com/", "ua": UA_CHROME, "scraper": scrape_the_skint, "default_category": "community"},
    {"name": "The Skint NYC (Ongoing)", "url": "https://www.theskint.com/ongoing-events/", "ua": UA_CHROME, "scraper": scrape_skint_ongoing, "default_category": "community"},
    {"name": "Secret NYC", "url": "https://secretnyc.co/", "ua": UA_CHROME, "scraper": scrape_secret_nyc, "default_category": "community"},
    {"name": "Greenpointers Brooklyn", "url": "https://greenpointers.com/", "ua": UA_CHROME, "scraper": scrape_greenpointers, "default_category": "community"},
    {"name": "Ticketmaster NYC", "url": "https://www.ticketmaster.com/", "ua": UA_CHROME, "scraper": scrape_ticketmaster_nyc, "default_category": "music"},
    {"name": "SeatGeek NYC", "url": "https://api.seatgeek.com/2/events", "ua": UA_CHROME, "scraper": scrape_seatgeek_nyc, "default_category": None},
    {"name": "Resident Advisor NYC", "url": "https://ra.co/events/us/newyorkcity", "ua": UA_CHROME, "scraper": scrape_resident_advisor, "default_category": "clubbing"},
    {"name": "Dice.fm NYC", "url": "https://dice.fm/browse/new_york-5bbf4db0f06331478e9b2c59", "ua": UA_CHROME, "scraper": scrape_dice_nyc, "default_category": "music"},
    {"name": "Songkick NYC Concerts", "url": "https://www.songkick.com/metro-areas/7644-us-new-york-nyc", "ua": UA_CHROME, "scraper": scrape_songkick_metro, "default_category": "music"},
    {"name": "JamBase NYC", "url": "https://www.jambase.com/", "ua": UA_CHROME, "scraper": scrape_jambase_venues, "default_category": "music"},
    {"name": "Partiful NYC", "url": "https://partiful.com/explore/l/nyc/events", "ua": UA_CHROME, "scraper": scrape_partiful, "default_category": "community"},
    {"name": "NYC Parks Hikes, Rangers & Outdoor Programs", "url": "https://www.nycgovparks.org/events/hiking", "ua": UA_CHROME, "scraper": scrape_nyc_parks_categories, "default_category": "outdoors"},
    {"name": "Riverside Park Conservancy", "url": "https://riversideparknyc.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "outdoors"},
    {"name": "Prospect Park Alliance", "url": "https://www.prospectpark.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "outdoors"},

    # Brooklyn Music & Nightlife
    {"name": "Elsewhere Brooklyn", "url": "https://www.elsewherebrooklyn.com/calendar", "ua": UA_CHROME, "scraper": scrape_elsewhere_brooklyn, "default_category": "clubbing"},
    {"name": "The Bell House", "url": "https://www.thebellhouseny.com/shows", "ua": UA_CHROME, "scraper": scrape_bell_house, "default_category": "comedy"},
    {"name": "Littlefield Brooklyn", "url": "https://www.eventbrite.com/api/v3/organizers/18046024060/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Warsaw Brooklyn", "url": "https://www.warsawconcerts.com/", "ua": UA_CHROME, "scraper": scrape_warsaw, "default_category": "music"},
    # Brooklyn Paramount is a Live Nation room whose own domains 429 scripts; Ticketmaster NYC covers its full calendar.
    {"name": "The Broadway (Bushwick)", "url": "https://www.thebroadway.nyc/showcalendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "music"},
    {"name": "Mama Tried", "url": "https://mamatriedbk.com/upcoming-events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "music"},

    # Queens
    {"name": "Museum of the Moving Image", "url": "https://movingimage.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "film"},
    {"name": "Queens Botanical Garden", "url": "https://queensbotanical.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "outdoors"},
    {"name": "Queens County Farm Museum", "url": "https://www.queensfarm.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "outdoors"},
    {"name": "Comedy in Harlem", "url": "https://www.comedyinharlem.com/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "comedy"},
    {"name": "New York Comedy Club (all locations)", "url": "https://newyorkcomedyclub.com/calendar", "ua": UA_CHROME, "scraper": scrape_jsonld_months, "default_category": "comedy"},
    {"name": "Eastville Comedy Club", "url": "https://www.eastvillecomedy.com/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "comedy"},
    {"name": "Stand Up NY", "url": "https://standupny.com/", "ua": UA_CHROME, "scraper": scrape_venuepilot, "default_category": "comedy",
     "kwargs": {"account_id": 2535}},
    {"name": "West Side Comedy Club", "url": "https://westsidecomedyclub.com/shows", "ua": UA_CHROME, "scraper": scrape_jsonld_crawl, "default_category": "comedy"},
    {"name": "The Stand West", "url": "https://thestandwest.com/shows", "ua": UA_CHROME, "scraper": scrape_the_stand_west, "default_category": "comedy"},
    {"name": "The PIT (People's Improv Theater)", "url": "https://thepit-nyc.com/calendar/", "ua": UA_CHROME, "scraper": scrape_pit_calendar, "default_category": "comedy"},
    {"name": "Brooklyn Improv", "url": "https://improv.com/brooklyn/calendar/", "ua": UA_CHROME, "scraper": scrape_improv_calendar, "default_category": "comedy"},
    {"name": "Greenpoint Comedy Club", "url": "https://punchup.live/venue/greenpointcomedyclub", "ua": UA_CHROME, "scraper": scrape_punchup_venue, "default_category": "comedy"},
    {"name": "Muse Paintbar Tribeca", "url": "https://www.musepaintbar.com/events/tribeca/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "art",
     "kwargs": {"venue": "Muse Paintbar Tribeca", "address": "329 Greenwich St, New York, NY 10013"}},
    {"name": "Bushwick Comedy Club", "url": "https://www.bushwickcomedy.com/shows", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "comedy"},
    {"name": "Bushwick Comedy Club Open Mics", "url": "https://www.bushwickcomedy.com/open-mics", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "comedy"},
    {"name": "Comedy Village (Hell's Kitchen)", "url": "https://comedyvillage.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "comedy"},
    {"name": "St. Marks Comedy Club (calendar)", "url": "https://www.stmarkscomedyclub.com/calendar", "ua": UA_CHROME, "scraper": scrape_st_marks_comedy, "default_category": "comedy"},
    {"name": "Green-Wood Cemetery", "url": "https://www.green-wood.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "outdoors"},
    {"name": "Bargemusic", "url": "https://www.bargemusic.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music"},
    {"name": "Staten Island Museum", "url": "https://www.statenislandmuseum.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "art"},
    {"name": "Children's Museum of Manhattan", "url": "https://cmom.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "family"},
    {"name": "Staten Island Children's Museum", "url": "https://sichildrensmuseum.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "family"},
    {"name": "New York City Children's Theater", "url": "https://nycchildrenstheater.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "family"},
    {"name": "Poster House", "url": "https://posterhouse.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "art"},
    {"name": "Museum of Chinese in America", "url": "https://www.mocanyc.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "art"},
    {"name": "Whitney Museum of American Art", "url": "https://whitney.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "Whitney Museum", "address": "99 Gansevoort St, New York, NY 10014"}},
    {"name": "Brooklyn Botanic Garden", "url": "https://www.bbg.org/visit/calendar", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "outdoors", "kwargs": {"link_re": "/(event|classes)/", "venue": "Brooklyn Botanic Garden", "address": "990 Washington Ave, Brooklyn, NY 11225"}},
    {"name": "BBG Lightscape", "url": "https://www.bbg.org/lightscape", "ua": UA_CHROME, "scraper": scrape_bbg_lightscape, "default_category": "outdoors"},
    # Hand-maintained: both museums' sites block scripts. Update the dates each season.
    {"name": "AMNH Origami Holiday Tree", "url": "https://www.amnh.org/exhibitions/origami-holiday-tree", "ua": UA_CHROME, "scraper": scrape_holiday_display, "default_category": "art",
     "kwargs": {"name": "The Origami Holiday Tree", "venue": "American Museum of Natural History", "address": "200 Central Park West, New York, NY 10024",
                "start": "2026-11-23", "end": "2027-01-20", "price": "With museum admission",
                "description": "The Museum's holiday tree in the Futter Gallery, decorated with thousands of hand-folded origami models. Included with general admission."}},
    {"name": "Met Christmas Tree and Neapolitan Baroque Creche", "url": "https://www.metmuseum.org/exhibitions/christmas-tree-and-neapolitan-baroque-creche", "ua": UA_CHROME, "scraper": scrape_holiday_display, "default_category": "art",
     "kwargs": {"name": "Christmas Tree and Neapolitan Baroque Cr\u00e8che", "venue": "The Metropolitan Museum of Art", "address": "1000 5th Ave, New York, NY 10028",
                "start": "2026-11-24", "end": "2027-01-06", "price": "With museum admission",
                "description": "The Met's annual tree and 18th-century Neapolitan Nativity scene in the Medieval Sculpture Hall (Gallery 305), in front of the Valladolid Cathedral choir screen. Included with Museum admission."}},
    {"name": "Brooklyn Bridge Park (Official Calendar)", "url": "https://brooklynbridgepark.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "outdoors", "kwargs": {"link_re": "/event/", "venue": "Brooklyn Bridge Park", "address": "334 Furman St, Brooklyn, NY 11201"}},
    {"name": "Hudson Yards Events", "url": "https://www.hudsonyardsnewyork.com/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "community", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "Hudson Yards", "address": "20 Hudson Yards, New York, NY 10001"}},
    {"name": "Wave Hill", "url": "https://www.wavehill.org/calendar", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "outdoors", "kwargs": {"link_re": "^/calendar/[^/?]+$", "venue": "Wave Hill", "address": "4900 Independence Ave, Bronx, NY 10471"}},
    {"name": "Museum of the City of New York", "url": "https://www.mcny.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/event/", "venue": "Museum of the City of New York", "address": "1220 Fifth Ave, New York, NY 10029"}},
    {"name": "Cooper Hewitt", "url": "https://www.cooperhewitt.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "/event/", "venue": "Cooper Hewitt, Smithsonian Design Museum", "address": "2 E 91st St, New York, NY 10128"}},
    {"name": "Bronx Museum of the Arts", "url": "https://www.bronxmuseum.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/event/", "venue": "Bronx Museum of the Arts", "address": "1040 Grand Concourse, Bronx, NY 10456"}},
    {"name": "BAM (Brooklyn Academy of Music)", "url": "https://www.bam.org/calendar", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "theater", "kwargs": {"link_re": "^/(?!film/)[a-z-]+/20\\d\\d/[^/]+$", "venue": "BAM", "address": "30 Lafayette Ave, Brooklyn, NY 11217"}},
    {"name": "NYRR Races & Group Runs", "url": "https://www.nyrr.org/run/race-calendar", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "sports", "kwargs": {"link_re": "^/races-and-events/20\\d\\d/"}},
    {"name": "The Joyce Theater", "url": "https://www.joyce.org/performances", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "dance", "kwargs": {"link_re": "^/performances/[^/]+$", "venue": "The Joyce Theater", "address": "175 8th Ave, New York, NY 10011"}},
    {"name": "Seaport District Events", "url": "https://www.theseaport.nyc/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "community", "kwargs": {"link_re": "^/events/[^/]+/?$"}},
    {"name": "The Jewish Museum", "url": "https://thejewishmuseum.org/calendar", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/program/", "venue": "The Jewish Museum", "address": "1109 Fifth Ave, New York, NY 10128"}},
    # /calendar/ now redirects to the homepage (two cards); the season lives on Now Playing.
    {"name": "La MaMa", "url": "https://lamama.org/now-playing/", "ua": UA_CHROME, "scraper": scrape_lamama, "default_category": "theater"},
    {"name": "Zinc Bar (Jazz)", "url": "https://www.zincbar.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music"},
    {"name": "Trans-Pecos", "url": "https://www.thetranspecos.com/", "ua": UA_CHROME, "scraper": scrape_venuepilot, "default_category": "music"},
    {"name": "Starr Bar (own calendar)", "url": "https://www.starrbar.com/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "music"},
    {"name": "Bohemian Hall & Beer Garden (own calendar)", "url": "https://www.bohemianhall.com/events", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "community"},
    {"name": "Mercury Lounge (own calendar)", "url": "https://mercuryeastpresents.com/mercurylounge/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/tm-event/", "venue": "Mercury Lounge", "address": "217 E Houston St, New York, NY 10002", "pages": 5}},
    {"name": "Bowery Ballroom (own calendar)", "url": "https://mercuryeastpresents.com/boweryballroom/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/tm-event/", "venue": "Bowery Ballroom", "address": "6 Delancey St, New York, NY 10002", "pages": 5}},
    {"name": "Birdland Jazz Club", "url": "https://www.birdlandjazz.com/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/tm-event/", "venue": "Birdland", "address": "315 W 44th St, New York, NY 10036", "pages": 30}},
    {"name": "Roulette (own calendar)", "url": "https://roulette.org/calendar/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/event/", "venue": "Roulette", "address": "509 Atlantic Ave, Brooklyn, NY 11217"}},
    {"name": "Issue Project Room", "url": "https://issueprojectroom.org/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/event/", "venue": "ISSUE Project Room", "address": "22 Boerum Pl, Brooklyn, NY 11201"}},
    {"name": "amNY Community Calendar", "url": "https://events.amny.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Brooklyn Paper Community Calendar", "url": "https://events.brooklynpaper.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Bronx Times Community Calendar", "url": "https://events.bxtimes.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "QNS Queens Community Calendar", "url": "https://events.qns.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Fever NYC (Candlelight, Immersive & Experiences)", "url": "https://feverup.com/en/new-york", "ua": UA_CHROME, "scraper": scrape_fever, "default_category": "music"},
    {"name": "New York Theatre Guide", "url": "https://www.newyorktheatreguide.com/whats-on/all-shows", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "theater"},
    # AllEvents by place (the citywide pages and each borough's "all" page), plus its 33 topic
    # pages (music, theatre, kids, ...) read as a single source: see scrape_allevents_categories.
    {"name": "AllEvents NYC (by topic)", "url": "https://allevents.in", "ua": UA_CHROME, "scraper": scrape_allevents_categories, "default_category": "community"},
    {"name": "AllEvents NYC", "url": "https://allevents.in/new%20york", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 6}},
    {"name": "AllEvents NYC (All)", "url": "https://allevents.in/new%20york/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 12}},
    {"name": "Jacques Marchais Museum of Tibetan Art", "url": "https://www.tibetanmuseum.org/calendar", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "art"},
    {"name": "City Island Chamber Events", "url": "https://cityislandchamber.org/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "community"},
    {"name": "Uptown Grand Central (East Harlem)", "url": "https://www.uptowngrandcentral.org/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "community"},
    {"name": "Lewis Latimer House Museum", "url": "https://latimernow.org/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "art"},
    {"name": "Weeksville Heritage Center", "url": "https://www.weeksvillesociety.org/events", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "art"},
    {"name": "Bronx Arts Ensemble", "url": "https://bronxartsensemble.org/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "music"},
    {"name": "Historic Richmond Town", "url": "https://www.historicrichmondtown.org/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "family"},
    {"name": "King Manor Museum", "url": "https://kingmanor.org/events-1-1-1", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "art"},
    {"name": "JCC Manhattan", "url": "https://mmjccm.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "community", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "JCC Manhattan", "address": "334 Amsterdam Ave, New York, NY 10023"}},
    {"name": "Brooklyn Children's Museum", "url": "https://www.brooklynkids.org/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "family", "kwargs": {"link_re": "^/(events|programs)/[^/]+/?$", "venue": "Brooklyn Children's Museum", "address": "145 Brooklyn Ave, Brooklyn, NY 11213"}},
    {"name": "Flushing Town Hall (own calendar)", "url": "https://www.flushingtownhall.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/show-details/", "venue": "Flushing Town Hall", "address": "137-35 Northern Blvd, Flushing, NY 11354"}},
    {"name": "Snug Harbor Botanical Garden & Classes", "url": "https://www.snug-harbor.org/botanical-garden/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "outdoors", "kwargs": {"link_re": "^/(event|class)/", "venue": "Snug Harbor Cultural Center & Botanical Garden", "address": "1000 Richmond Terrace, Staten Island, NY 10301"}},
    {"name": "Pregones/PRTT", "url": "https://pregonesprtt.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "theater", "kwargs": {"venue": "Pregones Theater", "address": "575 Walton Ave, Bronx, NY 10451"}},
    {"name": "Juilliard Performance Calendar", "url": "https://www.juilliard.edu/stage-beyond/performance/calendar", "ua": UA_CHROME, "scraper": scrape_juilliard, "default_category": "classical"},
    {"name": "Lehman Center for the Performing Arts (own calendar)", "url": "https://www.lehmancenter.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "Lehman Center for the Performing Arts", "address": "250 Bedford Park Blvd W, Bronx, NY 10468"}},
    {"name": "New York Botanical Garden", "url": "https://www.nybg.org/whats-on/", "ua": UA_CHROME, "scraper": scrape_nybg, "default_category": "outdoors", "kwargs": {}},
    {"name": "Bartow-Pell Mansion Museum", "url": "https://www.bartowpellmansionmuseum.org/events.ics", "ua": UA_CURL, "scraper": scrape_ical, "default_category": "outdoors", "kwargs": {}},
    {"name": "Museum Exhibitions", "url": "https://whitney.org/exhibitions", "ua": UA_CHROME, "scraper": scrape_museum_exhibitions, "default_category": "art"},
    {"name": "Sid Gold's Request Room (Piano Karaoke)", "url": "https://www.sidgolds.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music", "kwargs": {"only_nyc": True}},
    {"name": "Feinstein's/54 Below", "url": "https://54below.org/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/events/(?!livestream)[^/]+/?$", "venue": "Feinstein's/54 Below", "address": "254 W 54th St, New York, NY 10019"}},
    {"name": "Metrograph", "url": "https://metrograph.com/calendar/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "film", "kwargs": {"link_re": "^/film/", "venue": "Metrograph", "address": "7 Ludlow St, New York, NY 10002"}},
    {"name": "IFC Center (own calendar)", "url": "https://www.ifccenter.com/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "film", "kwargs": {"link_re": "^/films/", "venue": "IFC Center", "address": "323 6th Ave, New York, NY 10014"}},
    {"name": "Anthology Film Archives", "url": "https://www.anthologyfilmarchives.org/film_screenings/calendar", "ua": UA_CHROME, "scraper": scrape_anthology_calendar, "default_category": "film"},
    {"name": "Quad Cinema", "url": "https://quadcinema.com/", "ua": UA_CHROME, "scraper": scrape_quad_cinema, "default_category": "film"},
    {"name": "Cinemart Cinemas (Forest Hills)", "url": "https://www.cinemartcinemas.com/showtimes/", "ua": UA_CHROME, "scraper": scrape_showtimes_rel_grid, "default_category": "film",
     "kwargs": {"venue": "Cinemart Cinemas", "address": "106-03 Metropolitan Ave, Forest Hills, NY 11375", "lat": 40.7099, "lng": -73.8459, "borough": "queens"}},
    {"name": "Syndicated Bar Theater Kitchen", "url": "https://ticketing.useast.veezi.com/sessions/?siteToken=dxdq5wzbef6bz2sjqt83ytzn1c", "ua": UA_CHROME, "scraper": scrape_veezi_sessions, "default_category": "film",
     "kwargs": {"venue": "Syndicated Bar Theater Kitchen", "address": "40 Bogart St, Brooklyn, NY 11206", "lat": 40.7051, "lng": -73.9338, "borough": "brooklyn"}},
    {"name": "Cinema Village", "url": "https://www.cinemavillage.com/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "film", "kwargs": {"link_re": "^/Now-Playing/", "venue": "Cinema Village", "address": "22 E 12th St, New York, NY 10003"}},
    {"name": "Roxy Cinema (Q&As & Events)", "url": "https://www.roxycinemanewyork.com/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "film", "kwargs": {"link_re": "^/events/[^/]+/?$", "venue": "Roxy Cinema", "address": "2 6th Ave, New York, NY 10013"}},
    {"name": "Rooftop Cinema Club (Midtown)", "url": "https://rooftopcinemaclub.com/new-york/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "film", "kwargs": {"link_re": "/screenings/", "venue": "Rooftop Cinema Club Midtown"}},
    {"name": "Japan Society Film", "url": "https://japansociety.org/film/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "film", "kwargs": {"link_re": "^/film/[^/]+/?$", "venue": "Japan Society", "address": "333 E 47th St, New York, NY 10017"}},
    {"name": "Film Noir Cinema", "url": "https://www.filmnoircinema.com/program", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "film"},
    {"name": "St. Ann's Warehouse", "url": "https://stannswarehouse.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "theater"},
    {"name": "The Brick Theater", "url": "https://www.bricktheater.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "theater"},
    {"name": "The Chain Theatre", "url": "https://www.chaintheatre.org/whats-on", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "theater"},
    {"name": "The Secret Theatre (LIC)", "url": "https://www.secrettheatre.com/shows-events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "theater"},
    {"name": "Kupferberg Center for the Arts", "url": "https://www.kupferbergcenter.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/event/", "venue": "Kupferberg Center for the Arts", "address": "65-30 Kissena Blvd, Flushing, NY 11367"}},
    {"name": "Theatre for a New Audience", "url": "https://www.tfana.org/current-season", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "theater", "kwargs": {"link_re": "^/events/", "venue": "Polonsky Shakespeare Center (TFANA)", "address": "262 Ashland Pl, Brooklyn, NY 11217"}},
    {"name": "Brooklyn Bird Club Trips", "url": "https://brooklynbirdclub.org/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "outdoors"},
    {"name": "Linnaean Society Bird Walks", "url": "https://linnaeannewyork.org/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "outdoors"},
    {"name": "NYCRUNS Races", "url": "https://nycruns.com/races", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "sports", "kwargs": {"link_re": "^/race/"}},
    {"name": "Transportation Alternatives (Rides & Walks)", "url": "https://transalt.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "outdoors", "kwargs": {"link_re": "^/events/[^/]+$"}},
    {"name": "Volo Sports NYC (Pickup Pickleball, Basketball, Volleyball)", "url": "https://www.volosports.com/new-york", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "sports", "kwargs": {"link_re": "^/d/"}},
    {"name": "The Comedy Bureau (NYC indie & bar shows)", "url": "https://thecomedybureau.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "comedy", "kwargs": {"only_nyc": True, "max_pages": 12}},
    {"name": "Myrtle Avenue (Fort Greene/Clinton Hill) Bar & Community Events", "url": "https://myrtleavenue.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Flatiron NoMad Partnership Events", "url": "https://flatironnomad.nyc/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Madison Avenue BID Events", "url": "https://www.madisonavenuebid.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Coney Island USA", "url": "https://www.coneyisland.com/event", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "theater"},
    {"name": "DanceUS: NYC Argentine Tango", "url": "https://www.danceus.org/events/argentine-tango/new-york-nyc-tango-calendar/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "DanceUS: NYC Salsa", "url": "https://www.danceus.org/events/salsa/new-york-ny-salsa-classes/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "DanceUS: NYC Swing", "url": "https://www.danceus.org/events/swing/new-york-nyc-swing-calendar/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "DanceUS: NYC Hip Hop", "url": "https://www.danceus.org/events/hip-hop/new-york-ny-hip-hop-classes/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "DanceUS: NYC Ballet", "url": "https://www.danceus.org/events/ballet/new-york-ny-ballet-classes/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "DanceUS: NYC Belly Dance", "url": "https://www.danceus.org/events/belly-dance/new-york-ny-belly-dance-classes/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "SalsaVida NYC Socials", "url": "https://www.salsavida.com/guides/new-york/calendar/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "dance"},
    {"name": "SalsaVida NYC Socials (list)", "url": "https://www.salsavida.com/guides/new-york/new-york-city/calendar/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "dance", "kwargs": {"link_re": "^/event/"}},
    {"name": "Dance/NYC Community Calendar", "url": "https://www.dance.nyc/for-audiences/community-calendar/", "ua": UA_CHROME, "scraper": scrape_dance_nyc, "default_category": "dance"},
    {"name": "IFPA Pinball Tournaments (NYC)", "url": "https://www.ifpapinball.com/calendar/search.php?type=near&latitude=40.7128&longitude=-74.0060&distance=15&distance_type=m", "ua": UA_CHROME, "scraper": scrape_ifpa_nearby, "default_category": "gaming"},
    {"name": "Posh NYC", "url": "https://posh.vip/", "ua": UA_CHROME, "scraper": scrape_posh_snapshot, "default_category": "party"},
    {"name": "Knickerbocker Bar & Grill (own calendar)", "url": "https://www.knickerbockerbarandgrill.com/music", "ua": UA_CHROME, "scraper": scrape_knickerbocker_jazz, "default_category": "music"},
    {"name": "The Studio Museum in Harlem (events)", "url": "https://www.studiomuseum.org/events", "ua": UA_CHROME, "scraper": scrape_studio_museum_events, "default_category": "art"},
    {"name": "The Second City New York (own calendar)", "url": "https://www.secondcity.com/shows/new-york", "ua": UA_CHROME, "scraper": scrape_second_city_ny, "default_category": "comedy"},
    {"name": "Bronx Little Italy / Arthur Avenue (Belmont BID)", "url": "https://bronxlittleitaly.com/events/", "ua": UA_CHROME, "scraper": scrape_bronx_little_italy, "default_category": "community"},
    {"name": "Brooklyn Public Library (own calendar)", "url": "https://discover.bklynlibrary.org/api/select/v2.php", "ua": UA_CHROME, "scraper": scrape_bpl_events, "default_category": "community"},
    # Organizers' own sites, replacing their Eventbrite feeds (Nov 2026 audit: same or more events).
    {"name": "THE DL (own calendar)", "url": "https://www.thedl-nyc.com/events", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "party"},
    {"name": "Mozart for Munchkins (own calendar)", "url": "https://mozartformunchkins.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "family"},
    {"name": "NY Minute Dating (own calendar)", "url": "https://www.nyminutedating.com/events", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "community"},
    {"name": "The Billie Holiday Theatre (own calendar)", "url": "https://thebillieholidaytheatre.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "theater"},
    {"name": "Jumpin Entertainment (own calendar)", "url": "https://jumpinentertainment.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "dance"},
    # Venues' own data feeds (Nov 2026 batch 1). Caveat, Refuge and PlentyofParties replace their
    # Eventbrite feeds; The Delancey and Sugar/Sour Mouse run alongside theirs (each lists some
    # ticketed nights only on Eventbrite) and duplicates merge.
    {"name": "Caveat (own calendar)", "url": "https://caveat.nyc/api/events/listings", "ua": UA_CHROME, "scraper": scrape_caveat, "default_category": "comedy"},
    {"name": "PlentyofParties (own calendar)", "url": "https://api.plentyofparties.com/api/POP/events?source=Default", "ua": UA_CHROME, "scraper": scrape_plentyofparties, "default_category": "party"},
    {"name": "Refuge (own calendar)", "url": "https://refuge.nyc/api/events", "ua": UA_CHROME, "scraper": scrape_refuge, "default_category": "clubbing"},
    {"name": "The Delancey (own calendar)", "url": "https://thedelancey.com/events.js", "ua": UA_CHROME, "scraper": scrape_delancey, "default_category": "clubbing"},
    {"name": "Sugar Mouse (own calendar)", "url": "https://broker.eventscalendar.co/api/google/next?count=500&user=user_kEoPpXv9Wv8W475oQKnyK&project=proj_lUVhYHVR9bmwEg4OG0qGf&calendar=d56c6ce412b1c23422d4410d97243a68f6750ca61a2c46472d4a6c4fe4fd9015%40group.calendar.google.com", "ua": UA_CHROME, "scraper": scrape_eventscalendar_co, "default_category": "music",
     "kwargs": {"venue": "Sugar Mouse", "address": "47 3rd Ave, New York, NY 10003", "link": "https://www.sugarmousenyc.com/events"}},
    {"name": "Sour Mouse (own calendar)", "url": "https://broker.eventscalendar.co/api/google/next?count=800&user=user_cSQw40zkNOHY8FsjTOyaR&project=proj_M9awxUFY6uvHHJg5dRFaP&calendar=4f9ai9hf6b57datt4i9hma5e3s%40group.calendar.google.com", "ua": UA_CHROME, "scraper": scrape_eventscalendar_co, "default_category": "music",
     "kwargs": {"venue": "Sour Mouse", "address": "110 Delancey St, New York, NY 10002", "link": "https://www.sourmousenyc.com/events"}},
    {"name": "New York Transit Museum", "url": "https://www.nytransitmuseum.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "family"},
    {"name": "Scandinavia House", "url": "https://www.scandinaviahouse.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "art"},
    {"name": "Ukrainian Institute of America", "url": "https://ukrainianinstitute.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "art"},
    {"name": "Austrian Cultural Forum", "url": "https://www.acfny.org/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "art"},
    {"name": "Fraunces Tavern Museum", "url": "https://www.frauncestavernmuseum.org/events-calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "art"},
    {"name": "The Poetry Project (St. Mark's Church)", "url": "https://www.poetryproject.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "books", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "The Poetry Project", "address": "131 E 10th St, New York, NY 10003"}},
    {"name": "Poetry Society of America", "url": "https://poetrysociety.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "books", "kwargs": {"link_re": "^/events/[^/]+$"}},
    {"name": "Printed Matter", "url": "https://www.printedmatter.org/programs/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/programs/events/\\d+", "venue": "Printed Matter", "address": "231 11th Ave, New York, NY 10001"}},
    {"name": "Noguchi Museum (own calendar)", "url": "https://www.noguchi.org/museum/calendar/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "/calendar/event/", "venue": "Noguchi Museum", "address": "9-01 33rd Rd, Long Island City, NY 11106"}},
    {"name": "Wagner College (Theatre, Music, Sports)", "url": "https://wagner.edu/newsroom/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "theater", "kwargs": {"venue_prefix": "Wagner College", "address_fallback": "1 Campus Rd, Staten Island, NY 10301"}},
    {"name": "National Lighthouse Museum", "url": "https://lighthousemuseum.org/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "family", "kwargs": {"venue_prefix": "National Lighthouse Museum", "address_fallback": "200 The Promenade at Lighthouse Point, Staten Island, NY 10301"}},
    {"name": "AllEvents: Bronx (all)", "url": "https://allevents.in/bronx/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 10}},
    {"name": "AllEvents: Staten Island (all)", "url": "https://allevents.in/staten%20island/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 10}},
    {"name": "AllEvents: Queens (all)", "url": "https://allevents.in/queens/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 10}},
    {"name": "AllEvents: Brooklyn (all)", "url": "https://allevents.in/brooklyn/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 10}},
    {"name": "AllEvents: Flushing (all)", "url": "https://allevents.in/flushing/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 4}},
    {"name": "AllEvents: Astoria (all)", "url": "https://allevents.in/astoria/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 4}},
    {"name": "AllEvents: Jamaica (Queens) (all)", "url": "https://allevents.in/jamaica/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 4}},
    {"name": "AllEvents: Long Island City (all)", "url": "https://allevents.in/long%20island%20city/all", "ua": UA_CHROME, "scraper": scrape_jsonld_paged, "default_category": "community", "kwargs": {"pages": 4}},
    {"name": "Village Vanguard", "url": "https://villagevanguard.com/", "ua": UA_CHROME, "scraper": scrape_village_vanguard, "default_category": "music"},
    {"name": "The Django (Jazz)", "url": "https://www.thedjangonyc.com/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/events/[^/]+", "venue": "The Django", "address": "2 6th Ave, New York, NY 10013"}},
    {"name": "Smoke Jazz Club", "url": "https://tickets.smokejazz.com/", "ua": UA_CHROME, "scraper": scrape_turntable, "default_category": "music", "kwargs": {"venue": "Smoke Jazz Club", "address": "2751 Broadway, New York, NY 10025"}},
    {"name": "NYC Parks Public Events (Open Data, 14 days)", "url": "https://data.cityofnewyork.us/resource/w3wp-dpdi.json", "ua": UA_CHROME, "scraper": scrape_nyc_parks_opendata, "default_category": "outdoors"},
    {"name": "St. Ann & the Holy Trinity (Brooklyn Heights)", "url": "https://www.stannholytrinity.org/eventsnew/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "music", "kwargs": {"venue_prefix": "St. Ann & the Holy Trinity", "address_fallback": "157 Montague St, Brooklyn, NY 11201"}},
    {"name": "Manhattan School of Music Performances", "url": "https://www.msmnyc.edu/performances/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/performances/[^/]+/?$", "venue": "Manhattan School of Music", "address": "120 Claremont Ave, New York, NY 10027"}},
    {"name": "New York Philharmonic", "url": "https://www.nyphil.org/concerts-tickets/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "^/concerts-tickets/\\d{4}/[^/]+$", "venue": "New York Philharmonic (David Geffen Hall)", "address": "10 Lincoln Center Plaza, New York, NY 10023"}},
    {"name": "Columbia Lions Home Games", "url": "https://gocolumbialions.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "New York", "school": "Columbia University", "borough": "New York"}},
    {"name": "Fordham Rams Home Games", "url": "https://fordhamsports.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "Bronx", "school": "Fordham University", "borough": "Bronx"}},
    {"name": "St. John's Red Storm Home Games", "url": "https://redstormsports.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "Queens|Jamaica", "school": "St. John's University", "borough": "Queens"}},
    {"name": "Wagner Seahawks Home Games", "url": "https://wagnerathletics.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "Staten Island", "school": "Wagner College", "borough": "Staten Island"}},
    {"name": "LIU Sharks Home Games (Brooklyn)", "url": "https://liuathletics.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "Brooklyn", "school": "LIU Brooklyn", "borough": "Brooklyn"}},
    {"name": "Manhattan Jaspers Home Games", "url": "https://gojaspers.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "Riverdale|Bronx", "school": "Manhattan University", "borough": "Bronx"}},
    {"name": "NYU Violets Home Games", "url": "https://gonyuathletics.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "New York", "school": "NYU", "borough": "New York"}},
    {"name": "Yeshiva Maccabees Home Games", "url": "https://yumacs.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "New York", "school": "Yeshiva University", "borough": "New York"}},
    {"name": "Mount Saint Vincent Dolphins Home Games", "url": "https://cmsvathletics.com/calendar.ashx/calendar.ics?sport_id=0", "ua": UA_CHROME, "scraper": scrape_sidearm_home_games, "default_category": "sports", "kwargs": {"home_re": "Riverdale|Bronx", "school": "College of Mount Saint Vincent", "borough": "Bronx"}},
    {"name": "Society of Illustrators", "url": "https://www.societyillustrators.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "art"},
    {"name": "CozyMeal NYC Cooking Classes", "url": "https://www.cozymeal.com/nyc/cooking-classes", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "food", "kwargs": {"link_re": "^/cooking-class/\\d+"}},
    {"name": "CourseHorse NYC Classes (pottery, cocktails, crafts)", "url": "https://coursehorse.com/nyc/classes", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "community", "kwargs": {"link_re": "^/nyc/classes/[^/]+/"}},
    {"name": "Chelsea Market Events", "url": "https://www.chelseamarket.com/events-all", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "food"},
    {"name": "Essex Market Events", "url": "https://www.essexmarket.nyc/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "food"},
    {"name": "Big Onion Walking Tours", "url": "https://bigonion.com/the-schedule/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "outdoors", "kwargs": {"drop_zero_price": True}},
    {"name": "The Explorers Club", "url": "https://www.explorers.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Municipal Art Society Tours & Talks", "url": "https://www.mas.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "outdoors"},
    {"name": "New York Society Library", "url": "https://www.nysoclib.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "books", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "New York Society Library", "address": "53 E 79th St, New York, NY 10075"}},
    {"name": "Cooper Union Public Programs", "url": "https://cooper.edu/events", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "community", "kwargs": {"link_re": "/events-and-exhibitions/events/", "venue": "The Cooper Union", "address": "7 E 7th St, New York, NY 10003"}},
    {"name": "Littlefield (own calendar)", "url": "https://littlefieldnyc.com/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "comedy", "kwargs": {"link_re": "^/event/", "venue": "Littlefield", "address": "635 Sackett St, Brooklyn, NY 11217"}},
    {"name": "Greenwich Village Comedy Club (own calendar)", "url": "https://www.greenwichvillagecomedyclub.com/", "ua": UA_CHROME, "scraper": scrape_dated_show_links, "default_category": "comedy", "kwargs": {"venue": "Greenwich Village Comedy Club", "address": "99 MacDougal St, New York, NY 10012"}},
    {"name": "Broadway Comedy Club (own calendar)", "url": "https://www.broadwaycomedyclub.com/", "ua": UA_CHROME, "scraper": scrape_dated_show_links, "default_category": "comedy", "kwargs": {"venue": "Broadway Comedy Club", "address": "318 W 53rd St, New York, NY 10019"}},
    {"name": "Brooklyn Comedy Collective (own calendar)", "url": "https://www.brooklyncc.com/show-schedule", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "comedy"},
    {"name": "Pioneer Works", "url": "https://pioneerworks.org/programs", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/programs/[^/]+$", "venue": "Pioneer Works", "address": "159 Pioneer St, Brooklyn, NY 11231"}},
    {"name": "Jackson Heights Insider (Queens events)", "url": "https://www.jacksonheightsinsider.com/events", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "community"},
    {"name": "Industry City", "url": "https://industrycity.com/events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "community", "kwargs": {"assume_local_tz": True}},
    {"name": "City Parks Foundation (SummerStage, Marionettes, Playgrounds)", "url": "https://cityparksfoundation.org/calendar/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "outdoors"},
    {"name": "Fort Greene Park Conservancy", "url": "https://www.fortgreenepark.org/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "outdoors"},
    {"name": "Pelham Bay Park Conservancy", "url": "https://www.pelhambaypark.org/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "outdoors"},
    {"name": "NYC Parades, Races & Street Festivals", "url": "https://data.cityofnewyork.us/resource/tvpp-9vvx.json", "ua": UA_CHROME, "scraper": scrape_nyc_permitted_events, "default_category": "community"},
    {"name": "Louis Armstrong House Museum", "url": "https://www.louisarmstronghouse.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music"},
    {"name": "Queens Theatre", "url": "https://queenstheatre.org/events/", "ua": UA_CHROME, "scraper": scrape_queens_theatre, "default_category": "theater"},
    {"name": "Grove 34 Astoria", "url": "https://www.eventbrite.com/api/v3/organizers/34913454313/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Culture Lab LIC", "url": "https://www.eventbrite.com/d/ny--new-york/culture-lab-lic/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},
    {"name": "Bohemian Hall & Beer Garden (Astoria)", "url": "https://www.eventbrite.com/d/ny--new-york/bohemian-hall/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Astoria Queens Events", "url": "https://www.eventbrite.com/d/ny--new-york/astoria-queens/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Long Island City Queens Events", "url": "https://www.eventbrite.com/d/ny--new-york/long-island-city/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Ridgewood Queens Events", "url": "https://www.eventbrite.com/d/ny--new-york/ridgewood-queens/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Jackson Heights & Elmhurst Events", "url": "https://www.eventbrite.com/d/ny--new-york/jackson-heights/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Sunnyside & Woodside Queens Events", "url": "https://www.eventbrite.com/d/ny--new-york/sunnyside-queens/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Forest Hills Queens Events", "url": "https://www.eventbrite.com/d/ny--new-york/forest-hills-queens/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},

    # Manhattan Music, Clubs & Comedy
    {"name": "Irving Plaza", "url": "https://www.irvingplaza.com/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "music"},
    {"name": "Brooklyn Music Kitchen", "url": "https://brooklynmusickitchen.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music"},
    {"name": "Sugar Mouse NYC", "url": "https://www.eventbrite.com/api/v3/organizers/121119407255/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "gaming"},
    {"name": "Carnegie Hall", "url": "https://www.carnegiehall.org/calendar", "ua": UA_CHROME, "scraper": scrape_carnegie_hall, "default_category": "music"},
    {"name": "Gramercy Theatre", "url": "http://thegramercytheatre.com/shows", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "music"},
    {"name": "Bryant Park NYC", "url": "https://bryantpark.org/calendar/month", "ua": UA_CHROME, "scraper": scrape_bryant_park, "default_category": "outdoors"},
    {"name": "The Stone", "url": "http://thestonenyc.com/calendar.php", "ua": UA_CHROME, "scraper": scrape_the_stone, "default_category": "music"},
    {"name": "Grand Bazaar NYC", "url": "https://grandbazaarnyc.org/events/", "ua": UA_CHROME, "scraper": scrape_grand_bazaar_nyc, "default_category": "community"},
    {"name": "Miller Theatre at Columbia University", "url": "https://www.millertheatre.com/events", "ua": UA_CHROME, "scraper": scrape_miller_theatre, "default_category": "music"},

    # Independent Bookstores & Literary Spaces
    {"name": "Strand Book Store", "url": "https://www.eventbrite.com/api/v3/organizers/30058841244/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "books"},
    {"name": "Books Are Magic", "url": "https://www.eventbrite.com/api/v3/organizers/17671794664/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "books"},
    {"name": "Greenlight Bookstore", "url": "https://www.eventbrite.com/api/v3/organizers/13064382976/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "books"},
    {"name": "P&T Knitwear Books & Podcasts", "url": "https://www.eventbrite.com/api/v3/organizers/41790821233/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "books"},
    {"name": "Housing Works Bookstore Cafe", "url": "https://www.eventbrite.com/api/v3/organizers/6548340747/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "books"},
    {"name": "McNally Jackson Books", "url": "https://www.eventbrite.com/d/ny--new-york/mcnally-jackson/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "books"},
    {"name": "Bluestockings Cooperative", "url": "https://www.eventbrite.com/d/ny--new-york/bluestockings/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "books"},

    # NYC Public Libraries (Free Marquee Author Talks & Community Series)
    {"name": "New York Public Library", "url": "https://www.eventbrite.com/d/ny--new-york/nypl/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Brooklyn Public Library", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-public-library/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Queens Public Library", "url": "https://www.eventbrite.com/d/ny--queens/queens-public-library/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},

    # Local Neighborhood Bars, Live Jams, Open Mics & Pub Trivia
    {"name": "Pete's Candy Store", "url": "https://www.petescandystore.com/calendar/", "ua": UA_CHROME, "scraper": scrape_petes_candy_store, "default_category": "music"},
    {"name": "Skinny Dennis", "url": "https://skinnydennisbrooklyn.com/calendar?format=json", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "music"},
    {"name": "NYC Trivia League", "url": "https://nyctrivialeague.com/jm-ajax/get_listings/", "ua": UA_CHROME, "scraper": scrape_nyc_trivia_league, "default_category": "gaming"},
    {"name": "NYC Trivia List", "url": "https://www.nyctrivialist.com/venues/brooklyn", "ua": UA_CHROME, "scraper": scrape_nyc_trivia_list, "default_category": "gaming"},

    # Indie Cinemas, Micro-Theaters & Film Programs
    {"name": "Film Forum", "url": "https://filmforum.org/films/now_playing", "ua": UA_CHROME, "scraper": scrape_film_forum, "default_category": "film"},
    {"name": "Cinema showtimes (SerpApi)", "url": "https://serpapi.com/showtimes-results", "ua": UA_CHROME,
     "scraper": scrape_serpapi_showtimes, "default_category": "film", "requires_env": "SERPAPI_KEY"},
    {"name": "NYC Indie Film & Screenings", "url": "https://www.eventbrite.com/d/ny--new-york/indie-film/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "film"},
    {"name": "Rooftop Films & Outdoor Cinema", "url": "https://www.eventbrite.com/d/ny--new-york/rooftop-films/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "film"},
    {"name": "Union Hall Brooklyn", "url": "https://www.eventbrite.com/api/v3/organizers/17899496497/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Smalls Jazz Club", "url": "https://www.smallslive.com/", "ua": UA_CHROME, "scraper": scrape_smalls_live, "default_category": "music"},

    # Legendary Greenwich Village & Lower East Side Music Halls
    {"name": "The Bitter End (Greenwich Village)", "url": "http://www.bitterend.com/", "ua": UA_CHROME, "scraper": scrape_venuepilot, "default_category": "music"},
    {"name": "Symphony Space (Upper West Side)", "url": "https://www.symphonyspace.org/events", "ua": UA_CHROME, "scraper": scrape_symphony_space, "default_category": "theater"},

    # Comedy Clubs & Queens Performance Spaces
    {"name": "The Stand NYC", "url": "https://thestandnyc.com/shows", "ua": UA_CHROME, "scraper": scrape_the_stand_nyc, "default_category": "comedy"},
    {"name": "Tight Pants Comedy", "url": "https://www.eventbrite.com/api/v3/organizers/58671695943/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Broadway Comedy Club", "url": "https://www.eventbrite.com/api/v3/organizers/20163541646/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Greenwich Village Comedy Club", "url": "https://www.eventbrite.com/api/v3/organizers/30712345978/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "The Grisly Pear Comedy Club (own calendar)", "url": "https://www.grislypearstandup.com/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "comedy"},  # both clubs; replaced the Eventbrite organizer feed (Nov 2026)
    {"name": "St. Marks Comedy Club", "url": "https://www.eventbrite.com/api/v3/organizers/34303274747/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Q.E.D. Astoria (Comedy & Arts)", "url": "https://qedastoria.com/apps/events/calendar", "ua": UA_CHROME, "scraper": scrape_qed_astoria, "default_category": "comedy"},
    {"name": "New York Comedy Club", "url": "https://www.eventbrite.com/d/ny--new-york/new-york-comedy-club/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "comedy"},
    {"name": "The Tiny Cupboard (Bushwick Rooftop Comedy)", "url": "https://www.thetinycupboard.com/calendar", "ua": UA_CHROME, "scraper": scrape_tiny_cupboard, "default_category": "comedy"},

    # Free Events Aggregators & Citywide Parks
    {"name": "NYC Parks Free Public Events", "url": "https://www.nycgovparks.org/xml/events_300_rss.xml", "ua": UA_CHROME, "scraper": scrape_nyc_parks, "default_category": "outdoors"},
    {"name": "Central Park Conservancy Events", "url": "https://www.eventbrite.com/d/ny--new-york/central-park/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "outdoors"},
    {"name": "Prospect Park Alliance Events", "url": "https://www.eventbrite.com/d/ny--brooklyn/prospect-park/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "outdoors"},
    {"name": "Brooklyn Bridge Park Events", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-bridge-park/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "outdoors"},
    {"name": "Hudson River Park Events", "url": "https://www.eventbrite.com/d/ny--new-york/hudson-river-park/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "outdoors"},
    {"name": "NYC for FREE (Pop-ups & Experiences)", "url": "https://www.nycforfree.co/events", "ua": UA_CHROME, "scraper": scrape_nyc_for_free, "default_category": "community"},
    {"name": "NYC Pop-Up Experiences & Activations", "url": "https://www.eventbrite.com/d/ny--new-york/pop-up/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Hudson Yards Events & Activations", "url": "https://www.eventbrite.com/d/ny--new-york/hudson-yards/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "The Shed (Hudson Yards)", "url": "https://www.eventbrite.com/d/ny--new-york/the-shed/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "Union Square Events & Gatherings", "url": "https://www.eventbrite.com/d/ny--new-york/union-square/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Lincoln Center Events & Tours", "url": "https://www.eventbrite.com/d/ny--new-york/lincoln-center/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "Jazz at Lincoln Center", "url": "https://www.eventbrite.com/d/ny--new-york/jazz-at-lincoln-center/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},
    {"name": "Meetup: NYC Hikes & Nature Walks", "url": "https://www.meetup.com/find/?keywords=hiking&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "outdoors"},
    {"name": "Meetup: Outdoor Hikes & Trails", "url": "https://www.meetup.com/find/?keywords=hike&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "outdoors"},
    {"name": "Meetup: NYC Running Clubs & 5K Socials", "url": "https://www.meetup.com/find/?keywords=running&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},

    # Fashion, Sample Sales, Talks & Social Connection
    {"name": "NYC Fashion Events & Sample Sales", "url": "https://www.eventbrite.com/d/ny--new-york/sample-sale/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Fashion Shows & Runway", "url": "https://www.eventbrite.com/d/ny--new-york/fashion-show/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Talks & Lectures", "url": "https://www.eventbrite.com/d/ny--new-york/talks/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Panel Discussions & Symposiums", "url": "https://www.eventbrite.com/d/ny--new-york/panel-discussion/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Skip the Small Talk NYC", "url": "https://www.skipthesmalltalk.com/store?format=json", "ua": UA_CHROME, "scraper": scrape_skip_the_small_talk, "default_category": "community"},

    # Literary Cafes, Book Bars, Breweries & Neighborhood Hubs
    {"name": "Bibliothèque Wine & Book Bar", "url": "https://www.eventbrite.com/d/ny--new-york/bibliotheque/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "books"},
    {"name": "Liz's Book Bar (Carroll Gardens)", "url": "https://www.eventbrite.com/d/ny--brooklyn/lizs-book-bar/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "books"},
    {"name": "Meetup: NYC Book Clubs & Literature Discussions", "url": "https://www.meetup.com/find/?keywords=book%20club&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: NYC Writers & Creative Storytelling", "url": "https://www.meetup.com/find/?keywords=writing&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Threes Brewing (Gowanus & Greenpoint)", "url": "https://www.eventbrite.com/d/ny--brooklyn/threes-brewing/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "food"},
    {"name": "Flop House Comedy Club", "url": "https://flophousecomedy.com/", "ua": UA_CHROME, "scraper": scrape_flophouse, "default_category": "comedy"},
    {"name": "Sesh Comedy (Chinatown / LES)", "url": "https://seshcomedy.com/showcases.php", "ua": UA_CHROME, "scraper": scrape_sesh_comedy, "default_category": "comedy"},

    # Super Smash Bros (SSB), Arcades & Tabletop Gaming
    {"name": "OS NYC (Super Smash Bros & Gaming)", "url": "https://www.os-nyc.com/events?format=json", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "gaming"},
    {"name": "Wonderville (Indie Arcade & Smashville)", "url": "https://www.wonderville.nyc/events?format=json", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "gaming"},
    {"name": "Hex & Company (Board Games & RPG)", "url": "https://www.eventbrite.com/d/ny--new-york/hex-and-company/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "The Uncommons (Board Game Cafe)", "url": "https://www.eventbrite.com/d/ny--new-york/the-uncommons/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "The Brooklyn Strategist", "url": "https://www.eventbrite.com/d/ny--brooklyn/the-brooklyn-strategist/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "Meetup: NYC Board Game Nights", "url": "https://www.meetup.com/find/?keywords=board%20games&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Tabletop & RPG Games", "url": "https://www.meetup.com/find/?keywords=tabletop%20games&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: NYC Bar Trivia Nights", "url": "https://www.meetup.com/find/?keywords=trivia&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: NYC Tech, AI & Developer Meetups", "url": "https://www.meetup.com/find/?keywords=tech&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "tech"},
    {"name": "Eventbrite: NYC Tech Events", "url": "https://www.eventbrite.com/d/ny--new-york/science-and-tech--events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "tech"},
    {"name": "Eventbrite: NYC AI & Startup Events", "url": "https://www.eventbrite.com/d/ny--new-york/artificial-intelligence/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "tech"},
    {"name": "Meetup: NYC AI & Machine Learning", "url": "https://www.meetup.com/find/?keywords=artificial%20intelligence&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "tech"},
    {"name": "Meetup: NYC Startups & Hackathons", "url": "https://www.meetup.com/find/?keywords=startup%20hackathon&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "tech"},
    {"name": "Luma NYC", "url": "https://lu.ma/nyc", "ua": UA_CHROME, "scraper": scrape_luma, "default_category": "community"},
    {"name": "Luma Calendars", "url": "https://lu.ma/discover", "ua": UA_CHROME, "scraper": scrape_luma_calendars, "default_category": "community"},
    {"name": "Meetup: NYC Language Exchange & Polyglot Socials", "url": "https://www.meetup.com/find/?keywords=language%20exchange&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},

    # Nightlife, Immersive Spectacle & Theatrical Circus
    {"name": "House of Yes (Brooklyn Spectacle)", "url": "https://www.eventbrite.com/d/ny--brooklyn/house-of-yes/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "The Slipper Room (NYC Burlesque)", "url": "http://www.slipperroom.com/", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "theater"},
    {"name": "NYC Burlesque Shows & Cabaret", "url": "https://www.eventbrite.com/d/ny--new-york/burlesque/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},

    # Art Galleries, Food Festivals & Community Learning
    {"name": "Chelsea Art Gallery Openings", "url": "https://www.eventbrite.com/d/ny--new-york/chelsea-art-gallery/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "art"},
    {"name": "Japan Fes NYC (Street Food)", "url": "https://www.eventbrite.com/d/ny--new-york/japan-fes/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "food"},
    {"name": "Midnight Runners NYC (Social Run Club)", "url": "https://www.eventbrite.com/d/ny--new-york/midnight-runners/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "sports"},
    {"name": "Brooklyn Brainery (Community Classes)", "url": "https://brooklynbrainery.com/courses", "ua": UA_CHROME, "scraper": scrape_brooklyn_brainery, "default_category": "community"},
    {"name": "Meetup: NYC Photography Walks & Photo Tours", "url": "https://www.meetup.com/find/?keywords=photography&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "art"},
    {"name": "Meetup: NYC Art Gallery Crawls & Openings", "url": "https://www.meetup.com/find/?keywords=art%20gallery&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "art"},

    # Long-Form Improv, Sketch & Alternative Comedy
    {"name": "Magnet Theater (Improv & Sketch)", "url": "https://magnettheater.com/calendar/month/", "ua": UA_CHROME, "scraper": scrape_magnet_theater, "default_category": "comedy"},
    {"name": "Asylum NYC (Alternative Comedy)", "url": "https://calendar.asylumnyc.com/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "comedy"},
    {"name": "Meetup: NYC Comedy, Improv & Open Mics", "url": "https://www.meetup.com/find/?keywords=improv&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "comedy"},

    # Historic Cultural Music Halls
    {"name": "S.O.B.'s (Sounds of Brazil)", "url": "https://sobs.com/calendar/", "ua": UA_CHROME, "scraper": scrape_sobs, "default_category": "music"},

    # Salsa, Bachata & Latin Social Dancing
    {"name": "NYC Salsa & Bachata Socials", "url": "https://www.eventbrite.com/d/ny--new-york/salsa-dancing/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "NYC Bachata & Latin Socials", "url": "https://www.eventbrite.com/d/ny--new-york/bachata/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Taj Lounge (Salsa & Latin Socials)", "url": "https://www.eventbrite.com/d/ny--new-york/taj-lounge-salsa/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Club Cache (Salsa & Bachata Socials)", "url": "https://www.eventbrite.com/d/ny--new-york/club-cache-salsa/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "NYC Salsa Socials & Dance Parties", "url": "https://www.eventbrite.com/d/ny--new-york/salsa-social/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Washington Square Park (Garibaldi Plaza Salsa)", "url": "https://www.eventbrite.com/d/ny--new-york/washington-square-park-salsa/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Hudson River Park (Sunset Salsa Pier 45 & 76)", "url": "https://www.eventbrite.com/d/ny--new-york/sunset-salsa/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Pa' La Calle NYC (Bella Abzug Park Salsa)", "url": "https://www.eventbrite.com/d/ny--new-york/pa-la-calle/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "NYC Outdoor Salsa & Latin Socials", "url": "https://www.eventbrite.com/d/ny--new-york/outdoor-salsa/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Meetup: NYC Social Dance & Salsa", "url": "https://www.meetup.com/find/?keywords=salsa%20dancing&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "dance"},

    # Swing Dancing, Lindy Hop & Blues
    {"name": "This Week in Swing NYC", "url": "https://thisweekinswingnyc.com/wp-json/wp/v2/posts?per_page=5", "ua": UA_CHROME, "scraper": scrape_thisweekinswingnyc, "default_category": "dance"},
    {"name": "NYC Swing Dancing & Lindy Hop", "url": "https://www.eventbrite.com/d/ny--new-york/swing-dancing/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Frim Fram Jam (YSBD Swing)", "url": "https://www.eventbrite.com/d/ny--new-york/frim-fram-jam/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Prohibition Productions (Gotham Jazz)", "url": "https://www.eventbrite.com/d/ny--new-york/prohibition-productions/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "dance"},
    {"name": "Meetup: NYC Swing Dancing", "url": "https://www.meetup.com/find/?keywords=swing%20dance&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "dance"},
    {"name": "Meetup: NYC Live Jazz & Acoustic Sessions", "url": "https://www.meetup.com/find/?keywords=jazz&location=us--ny--New%20York&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "music"},

    # Queer Nightlife, Drag Shows & Cabaret
    {"name": "NYC Drag Shows & Brunches", "url": "https://www.eventbrite.com/d/ny--new-york/drag-show/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "The Stonewall Inn (Events)", "url": "https://www.eventbrite.com/d/ny--new-york/the-stonewall-inn/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "Pieces Bar (West Village Drag)", "url": "https://www.eventbrite.com/d/ny--new-york/pieces-bar/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},

    # Video Games, Super Smash Bros Tournaments & Arcades
    {"name": "NYC Video Game Tournaments", "url": "https://www.eventbrite.com/d/ny--new-york/video-game-tournament/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "NYC Smash Bros Tournaments", "url": "https://www.eventbrite.com/d/ny--new-york/smash-bros/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "Barcade (Arcade & Craft Beer)", "url": "https://www.eventbrite.com/d/ny--new-york/barcade/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},

    # Neighborhood Bar Concerts, Live Music Bars & Pop Culture Pub Trivia
    {"name": "Our Wicked Lady (Bushwick Live Music)", "url": "https://www.eventbrite.com/d/ny--brooklyn/our-wicked-lady/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},
    {"name": "NYC Bar Concerts & Live Music", "url": "https://www.eventbrite.com/d/ny--new-york/live-music-bar/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},
    {"name": "Trivia A.D. (NYC Bar Trivia)", "url": "https://www.eventbrite.com/api/v3/organizers/4701927701/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "gaming"},

    # Free Club Guestlists, Rooftop Lounges & Nightlife RSVPs
    {"name": "NYC Free Club Guestlists", "url": "https://www.eventbrite.com/d/ny--new-york/free-guestlist/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "NYC Nightclub Guestlists", "url": "https://www.eventbrite.com/d/ny--new-york/nightclub-guestlist/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "NYC Free RSVP Nightlife", "url": "https://www.eventbrite.com/d/ny--new-york/free-rsvp-party/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "NYC Rooftop Club Parties", "url": "https://www.eventbrite.com/d/ny--new-york/rooftop-party/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "Somewhere Nowhere Rooftop Club", "url": "https://www.eventbrite.com/d/ny--new-york/somewhere-nowhere/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "The DL (LES Rooftop Club)", "url": "https://www.eventbrite.com/d/ny--new-york/the-dl/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "Harbor NYC Rooftop Club", "url": "https://www.eventbrite.com/d/ny--new-york/harbor-nyc/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "230 Fifth Rooftop Nightclub", "url": "https://www.eventbrite.com/api/v3/organizers/34430736779/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "clubbing"},
    {"name": "Slate NYC (Chelsea Lounge & Club)", "url": "https://www.eventbrite.com/d/ny--new-york/slate-nyc/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "Nebula NYC (Midtown Nightclub)", "url": "https://www.eventbrite.com/d/ny--new-york/nebula/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "clubbing"},
    {"name": "Superior Ingredients (Williamsburg)", "url": "https://www.si-bk.com/shows", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "clubbing"},

    # Free Street Fairs, Cultural Fests & Outdoor Celebrations
    {"name": "Diwali at Times Square Festival", "url": "https://diwalitimessquare.com/", "ua": UA_CHROME, "scraper": scrape_diwali_times_square, "default_category": "community"},
    {"name": "Clearview Festival Productions (NYC Street Fairs)", "url": "https://vendors.clearviewfestival.com", "ua": UA_CHROME, "scraper": scrape_clearview_festivals, "default_category": "community"},
    {"name": "Diwali & South Asian Cultural Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/diwali/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Holi & Spring Heritage Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/holi/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Lunar New Year & Asian Heritage Fests", "url": "https://www.eventbrite.com/d/ny--new-york/lunar-new-year/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Parades & Processions", "url": "https://www.eventbrite.com/d/ny--new-york/parade/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Latin & Caribbean Cultural Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/latin-festival/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Asia Society NYC Cultural Events", "url": "https://www.eventbrite.com/d/ny--new-york/asia-society/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "art"},
    {"name": "Japan Society NYC Cultural Programs", "url": "https://www.eventbrite.com/d/ny--new-york/japan-society/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "art"},
    {"name": "NYC Free Festivals & Celebrations", "url": "https://www.eventbrite.com/d/ny--new-york/free--festivals/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Street Fairs & Block Parties", "url": "https://www.eventbrite.com/d/ny--new-york/free--street-fair/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Free Community Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/free--community--events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Cultural & Heritage Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/cultural-festival/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Free Food & Night Markets", "url": "https://www.eventbrite.com/d/ny--new-york/free--food-and-drink--festivals/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "food"},
    {"name": "Brooklyn Free Festivals & Fairs", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-free-festivals/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Queens Free Festivals & Markets", "url": "https://www.eventbrite.com/d/ny--queens/queens-free-festivals/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Bronx Cultural & Community Events", "url": "https://www.eventbrite.com/d/ny--bronx/bronx-free-events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Night Markets & Bazaars", "url": "https://www.eventbrite.com/d/ny--new-york/night-market/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "food"},
    {"name": "Queens Night Market", "url": "https://queensnightmarket.com/", "ua": UA_CHROME, "scraper": scrape_queens_night_market, "default_category": "food"},
    {"name": "GrowNYC Greenmarkets (all boroughs)", "url": "https://www.grownyc.org/greenmarket/ourmarkets", "ua": UA_CHROME, "scraper": scrape_grownyc_greenmarkets, "default_category": "markets"},
    {"name": "Down to Earth Farmers Markets (NYC)", "url": "https://downtoearthmarkets.com/farmers-markets/", "ua": UA_CHROME, "scraper": scrape_down_to_earth_markets, "default_category": "markets"},
    {"name": "NYC Street Fairs & Avenue Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/street-fair/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Neighborhood Block Parties", "url": "https://www.eventbrite.com/d/ny--new-york/block-party/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Public Parties & Nightlife", "url": "https://www.eventbrite.com/d/ny--new-york/parties/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "party"},
    {"name": "NYC Halloween Celebrations & Parades", "url": "https://www.eventbrite.com/d/ny--new-york/halloween-parties/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "party"},
    {"name": "NYC Food & Wine Festivals", "url": "https://www.eventbrite.com/d/ny--new-york/food-festivals/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "food"},
    {"name": "NYC Art Festivals & Open Studios", "url": "https://www.eventbrite.com/d/ny--new-york/art-festivals/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "art"},
    {"name": "NYC Indie Craft Fairs & Pop-up Markets", "url": "https://www.eventbrite.com/d/ny--new-york/craft-fair/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},

    # Area BIDs, Public Conservancies & Government Feeds
    {"name": "Lincoln Square BID (Columbus Circle)", "url": "https://www.lincolnsquarebid.org/events", "ua": UA_CHROME, "scraper": scrape_lincoln_square_bid, "default_category": "art"},
    {"name": "Columbus Circle District Events", "url": "https://www.eventbrite.com/d/ny--new-york/columbus-circle/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Downtown Brooklyn Partnership", "url": "https://www.eventbrite.com/d/ny--brooklyn/downtown-brooklyn-partnership/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Meatpacking District Events", "url": "https://www.eventbrite.com/d/ny--new-york/meatpacking-district/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Governors Island Events", "url": "https://www.eventbrite.com/d/ny--new-york/governors-island/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "outdoors"},
    {"name": "Times Square District Events", "url": "https://www.eventbrite.com/d/ny--new-york/times-square/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Battery Park City Events", "url": "https://www.eventbrite.com/d/ny--new-york/battery-park-city/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "outdoors"},

    # Off-Broadway Theaters, Plays & Musicals
    {"name": "NYC Off-Broadway Shows", "url": "https://www.eventbrite.com/d/ny--new-york/off-broadway/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "NYC Musicals & Musical Theatre", "url": "https://www.eventbrite.com/d/ny--new-york/musical/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "NYC Plays & Drama", "url": "https://www.eventbrite.com/d/ny--new-york/plays/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "theater"},
    {"name": "NYC Improv & Alternative Comedy", "url": "https://www.eventbrite.com/d/ny--new-york/improv/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "comedy"},

    # Board Game Clubs, Tabletop RPGs & Social Meetups
    {"name": "Chess Place NYC", "url": "https://www.eventbrite.com/api/v3/organizers/115357260611/events/?order_by=start_asc&expand=venue", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "gaming"},
    {"name": "NYC Board Games & Tabletop", "url": "https://www.eventbrite.com/d/ny--new-york/board-games/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "Brooklyn Board Games & Socials", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-board-games/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "NYC Tabletop RPG & D&D", "url": "https://www.eventbrite.com/d/ny--new-york/tabletop/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "NYC Social Meetups & Mixers", "url": "https://www.eventbrite.com/d/ny--new-york/meetup/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "NYC Language Exchange & Culture Meetups", "url": "https://www.eventbrite.com/d/ny--new-york/language-exchange/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},

    # Live Jazz Clubs, Acoustic Sessions & Historic Bars
    {"name": "NYC Live Jazz Sessions", "url": "https://www.eventbrite.com/d/ny--new-york/jazz/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},
    {"name": "Brooklyn Live Jazz & Blues", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-jazz/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},
    {"name": "NYC Speakeasy & Acoustic Sessions", "url": "https://www.eventbrite.com/d/ny--new-york/acoustic/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "music"},

    # Brooklyn & Queens Local Meetups, Book Clubs, Board Games & Community Groups
    {"name": "Brooklyn Social Meetups & Mixers", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-meetup/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Brooklyn Book Clubs & Literary Nights", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-book-club/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "books"},
    {"name": "Brooklyn Run Clubs & Fitness Meetups", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-run-club/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "sports"},
    {"name": "Brooklyn Bar Trivia & Game Nights", "url": "https://www.eventbrite.com/d/ny--brooklyn/brooklyn-trivia/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "Queens Social Meetups & Mixers", "url": "https://www.eventbrite.com/d/ny--queens/queens-meetup/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "community"},
    {"name": "Queens Trivia & Game Nights", "url": "https://www.eventbrite.com/d/ny--queens/queens-trivia/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld, "default_category": "gaming"},
    {"name": "Meetup: Brooklyn Social & Neighborhood Mixers", "url": "https://www.meetup.com/find/?keywords=Brooklyn&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Brooklyn Book Clubs & Reading Groups", "url": "https://www.meetup.com/find/?keywords=Brooklyn%20book%20club&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: Brooklyn Board Games & Tabletop", "url": "https://www.meetup.com/find/?keywords=Brooklyn%20board%20games&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Brooklyn Running & Walking Clubs", "url": "https://www.meetup.com/find/?keywords=Brooklyn%20run&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: Brooklyn Tech, AI & Developers", "url": "https://www.meetup.com/find/?keywords=Brooklyn%20tech&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Williamsburg & Greenpoint Socials", "url": "https://www.meetup.com/find/?keywords=Williamsburg&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Park Slope & Prospect Park Community", "url": "https://www.meetup.com/find/?keywords=Park%20Slope&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Bushwick Creative & Social Meetups", "url": "https://www.meetup.com/find/?keywords=Bushwick&location=us--ny--Brooklyn&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Queens Neighborhood Socials & Mixers", "url": "https://www.meetup.com/find/?keywords=Queens&location=us--ny--Astoria&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Astoria Community & Social Meetups", "url": "https://www.meetup.com/find/?keywords=Astoria&location=us--ny--Astoria&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Flushing Tech, Food & Language Meetups", "url": "https://www.meetup.com/find/?keywords=Flushing&location=us--ny--Flushing&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Sunnyside, Woodside & Jackson Heights", "url": "https://www.meetup.com/find/?keywords=Sunnyside&location=us--ny--Sunnyside&source=EVENTS", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Queens Board Gamers Group", "url": "https://www.meetup.com/queens-board-gamers-group/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Tabletop Tuesday Sunnyside Game Night", "url": "https://www.meetup.com/tabletop-tuesday/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Prospect Park Board Gaming Club", "url": "https://www.meetup.com/prospect-park-board-gaming-club/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: The Brooklyn Board Games Group", "url": "https://www.meetup.com/the-brooklyn-board-games-meetup-group/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Brooklyn Strategist Evening Games", "url": "https://www.meetup.com/Brooklyn-Strategist-Evening-Events-Games-Meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Astoria Runners", "url": "https://www.meetup.com/astoriarunners/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: RUN LIC (Long Island City Runners)", "url": "https://www.meetup.com/longislandcity-runners/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: Woodside-Sunnyside Runners", "url": "https://www.meetup.com/woodside-sunnyside-runners/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: CALLEFUT Queens Soccer Community", "url": "https://www.meetup.com/new-york-nyc-soccer-meetup-group/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: Queens Futsal Club", "url": "https://www.meetup.com/queensfutsalclub/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: Brooklyn / Queens Coed Soccer Club", "url": "https://www.meetup.com/Bushwick-Inlet-Brooklyn-Coed-Soccer-Meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "sports"},
    {"name": "Meetup: Flushing Tech Hackathons & Meetups", "url": "https://www.meetup.com/flushingtech/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Astoria Tech Meetup", "url": "https://www.meetup.com/astoria-tech-meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Brooklyn Women's Writing Group", "url": "https://www.meetup.com/bkwomenswritinggroup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: Bushwick Writers Group", "url": "https://www.meetup.com/Bushwick-Writers-Meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: Forest Hills Book Group", "url": "https://www.meetup.com/forest-hills-book-group/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: Silent Book Club NYC & Brooklyn", "url": "https://www.meetup.com/silentbookclubnyc/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: Shut Up & Write! NYC (Brooklyn & Queens)", "url": "https://www.meetup.com/shutupandwritenyc/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "books"},
    {"name": "Meetup: Williamsburg French & Spanish Conversations", "url": "https://www.meetup.com/williamsburg-french-conversation-meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Conversation française à Brooklyn", "url": "https://www.meetup.com/conversation-francaise-a-brooklyn/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Brooklyn Traditional Slow Jam (Park Slope)", "url": "https://www.meetup.com/brooklyn-traditional-slow-jam/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "music"},
    {"name": "Meetup: Brooklyn Ethical Culture Community (Park Slope)", "url": "https://www.meetup.com/brooklyn-society-for-ethical-culture/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Mindful Astoria Meditation Community", "url": "https://www.meetup.com/Mindful-Astoria/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Friends from Bayside & Queens Socials", "url": "https://www.meetup.com/hangout-in-queens/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Cucala Dance LIC Salsa Classes & Socials", "url": "https://www.meetup.com/cucala-dance-company/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "dance"},
    {"name": "Meetup: NYC 20s & 30s Board Game Group", "url": "https://www.meetup.com/nycboardgames/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Borough Hoppers NYC", "url": "https://www.meetup.com/borough-hoppers/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup: Victory Pints Board Games & Beer", "url": "https://www.meetup.com/VictoryPints/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: NYC Social Board Game Events", "url": "https://www.meetup.com/nyc-social-board-game-events/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Tuesday Board Games NYC", "url": "https://www.meetup.com/tuesday-board-games/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Brooklyn Table-Top Games Meetup", "url": "https://www.meetup.com/Brooklyn-Table-Top-Games-Meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Astoria Board Game Club", "url": "https://www.meetup.com/astoria-board-game-club/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: New York LGBT Board Games Group", "url": "https://www.meetup.com/NYCgamers/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: Backgammon New York City (BGNYC)", "url": "https://www.meetup.com/backgammon-new-york-city-bgnyc/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "gaming"},
    {"name": "Meetup: NYC Foodies Club", "url": "https://www.meetup.com/nycfoodiesclub/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "food"},
    {"name": "Meetup: Exploring NYC History & Neighborhoods", "url": "https://www.meetup.com/exploring-nyc-history-and-neighborhoods/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "outdoors"},
    {"name": "Meetup: New York City Young Adults", "url": "https://www.meetup.com/new-york-city-young-adult-meet-up/events/", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
]

# --- Topic searches: in-person Meetup and Eventbrite listings by activity ---
# Each (label, query, default_category) becomes one source. Category is still inferred from
# each event's title first; the default only applies when nothing more specific matches.
_MEETUP_TOPICS = [
    # Running, hiking & outdoors
    ("Run Clubs", "run club", "sports"), ("Social Runs", "social run", "sports"),
    ("Trail Running", "trail running", "outdoors"), ("Outdoor Adventures", "outdoors", "outdoors"),
    ("Nature Walks", "nature walk", "outdoors"), ("Walking Groups", "walking", "outdoors"),
    ("Kayaking & Paddling", "kayaking", "outdoors"), ("Birding", "birding", "outdoors"),
    ("Camping", "camping", "outdoors"), ("Cycling", "cycling", "sports"), ("Bike Rides", "bike ride", "sports"),
    ("Rock Climbing", "rock climbing", "sports"), ("Bouldering", "bouldering", "sports"),
    ("Climbing", "climbing", "sports"), ("Skating", "skating", "sports"), ("Yoga", "yoga", "sports"),
    ("Pickleball", "pickleball", "sports"), ("Volleyball", "volleyball", "sports"), ("Tennis", "tennis", "sports"),
    # Dance, DJ & music
    ("Dance", "dance", "dance"), ("Bachata", "bachata", "dance"), ("Tango", "tango", "dance"),
    ("DJ Nights", "dj", "clubbing"), ("Techno", "techno", "clubbing"), ("House Music", "house music", "clubbing"),
    ("Dance Parties", "dance party", "clubbing"), ("Karaoke", "karaoke", "music"), ("Open Mics", "open mic", "music"),
    ("Music Jams", "music jam", "music"), ("Choirs & Singing", "choir", "music"),
    # Performance & arts
    ("Comedy", "comedy", "comedy"), ("Theater", "theater", "theater"), ("Poetry", "poetry", "books"),
    ("Film", "film", "film"), ("Drawing & Sketching", "drawing", "art"),
    # Social
    ("Make Friends", "make friends", "community"), ("New in Town", "new in town", "community"),
    ("20s & 30s", "20s 30s", "community"), ("Social Events", "social", "community"),
    ("Singles", "singles", "community"), ("LGBTQ+", "lgbtq", "community"), ("Volunteering", "volunteer", "community"),
    ("Meditation", "meditation", "community"), ("Chess", "chess", "gaming"),
    ("Happy Hours", "happy hour", "food"), ("Brunch", "brunch", "food"), ("Wine Tasting", "wine tasting", "food"),
    ("Foodies", "foodie", "food"),
    # Comedy & performance
    ("Stand-Up Comedy", "stand up comedy", "comedy"), ("Comedy Shows", "comedy show", "comedy"),
    ("Comedy Open Mics", "comedy open mic", "comedy"), ("Improv", "improv", "comedy"),
    ("Drag Shows", "drag show", "theater"), ("Storytelling", "storytelling", "books"),
    # Sports & games
    ("Pickleball Open Play", "pickleball open play", "sports"), ("Soccer", "soccer", "sports"),
    ("Basketball", "basketball", "sports"), ("Softball", "softball", "sports"), ("Ultimate Frisbee", "frisbee", "sports"),
    ("Kickball", "kickball", "sports"), ("Badminton", "badminton", "sports"), ("Table Tennis", "ping pong", "sports"),
    ("Swimming", "swimming", "sports"), ("Ice Skating", "ice skating", "sports"),
    ("Board Games", "board games", "gaming"), ("Trivia", "trivia", "gaming"), ("Dungeons & Dragons", "dungeons and dragons", "gaming"),
    ("Video Games", "video games", "gaming"), ("Mahjong", "mahjong", "gaming"), ("Poker", "poker", "gaming"),
    # Languages, books & learning
    ("Language Exchange", "language exchange", "community"), ("Spanish Conversation", "spanish", "community"),
    ("French Conversation", "french", "community"), ("Japanese Conversation", "japanese", "community"),
    ("Book Clubs", "book club", "books"), ("Writing Groups", "writing", "books"), ("History Walks", "history walk", "outdoors"),
    ("Architecture Tours", "architecture", "outdoors"), ("Museum Meetups", "museum", "art"), ("Astronomy", "astronomy", "outdoors"),
    # Arts & crafts
    ("Photography Walks", "photography", "art"), ("Crafts", "crafts", "art"), ("Knitting", "knitting", "art"),
    ("Pottery", "pottery", "art"), ("Sketching", "sketch", "art"),
    # Dance & music
    ("Salsa", "salsa", "dance"), ("Swing Dancing", "swing dance", "dance"), ("Line Dancing", "line dancing", "dance"),
    ("Ballroom", "ballroom", "dance"), ("K-Pop Dance", "kpop", "dance"), ("Jazz", "jazz", "music"),
    # Social
    ("Queer Socials", "queer", "community"), ("Women's Socials", "women social", "community"),
    ("Dog Meetups", "dog", "community"), ("Sound Baths", "sound bath", "community"), ("Food Tours", "food tour", "food"),
    ("Craft Beer", "craft beer", "food"),
    # Round 5: activities the site was thin on
    ("Bingo", "bingo", "gaming"), ("Drag Bingo", "drag bingo", "gaming"), ("Ping Pong", "table tennis", "sports"),
    ("Pilates", "pilates", "sports"), ("Outdoor Workouts", "outdoor workout", "sports"), ("Bootcamp", "bootcamp", "sports"),
    ("HIIT", "hiit", "sports"), ("Calisthenics", "calisthenics", "sports"), ("Boxing", "boxing", "sports"),
    ("Martial Arts", "martial arts", "sports"), ("Jiu Jitsu", "jiu jitsu", "sports"), ("Fencing", "fencing", "sports"),
    ("Archery", "archery", "sports"), ("Squash", "squash", "sports"), ("Golf", "golf", "sports"),
    ("Rowing", "rowing", "sports"), ("Sailing", "sailing", "outdoors"), ("Surfing", "surfing", "outdoors"),
    ("Hiking", "hiking", "outdoors"), ("Free Yoga", "free yoga", "sports"), ("Yoga in the Park", "yoga park", "sports"),
    ("Tai Chi", "tai chi", "sports"), ("Breathwork", "breathwork", "community"), ("Sauna & Cold Plunge", "sauna", "community"),
    ("Speed Dating", "speed dating", "community"), ("Dating", "dating", "community"), ("Gay Speed Dating", "lgbtq speed dating", "community"),
    ("Dinner Parties", "dinner party", "food"), ("Supper Clubs", "supper club", "food"), ("Cooking Classes", "cooking class", "food"),
    ("Coffee Meetups", "coffee", "food"), ("Picnics", "picnic", "outdoors"), ("Networking", "networking", "community"),
    ("Founders & Startups", "startup", "tech"), ("Professional Women", "women professionals", "community"),
    ("Expat Meetups", "expat", "community"), ("Parents & Kids", "parents", "family"), ("Family Activities", "family", "family"),
    ("Moms Groups", "moms", "family"),
    ("Dance Classes", "dance class", "dance"), ("Hip Hop Dance", "hip hop dance", "dance"), ("Contra Dance", "contra dance", "dance"),
    ("Folk Dance", "folk dance", "dance"), ("Belly Dance", "belly dance", "dance"), ("West Coast Swing", "west coast swing", "dance"),
    ("Kizomba", "kizomba", "dance"), ("Zouk", "zouk", "dance"), ("Ecstatic Dance", "ecstatic dance", "dance"),
    ("Pole Dance", "pole dance", "dance"), ("Roller Skating", "roller skating", "sports"),
    ("Figure Drawing", "figure drawing", "art"), ("Painting", "painting", "art"), ("Paint & Sip", "paint and sip", "art"),
    ("Improv Classes", "improv class", "comedy"), ("Acting", "acting", "theater"), ("Singing Lessons", "singing", "music"),
    ("Drum Circles", "drum circle", "music"), ("Silent Disco", "silent disco", "clubbing"), ("Raves", "rave", "clubbing"),
    ("Flea Markets", "flea market", "food"), ("Walking Tours", "walking tour", "outdoors"), ("Ghost Tours", "ghost tour", "outdoors"),
    ("Gardening", "gardening", "outdoors"), ("Beach Cleanups", "cleanup", "community"), ("Spirituality", "spiritual", "community"),
    ("Tarot & Astrology", "astrology", "community"), ("Magic: The Gathering", "magic the gathering", "gaming"),
    ("Escape Rooms", "escape room", "gaming"), ("Puzzle Hunts", "puzzle", "gaming"),
]

_EVENTBRITE_TOPICS = [
    # Running, hiking & active
    ("Run Clubs", "run-club", "sports"), ("Running Clubs", "running-club", "sports"), ("5K Races", "5k", "sports"),
    ("Hiking", "hiking", "outdoors"), ("Hikes", "hike", "outdoors"), ("Outdoor Adventures", "outdoor-adventure", "outdoors"),
    ("Walking Tours", "walking-tour", "outdoors"), ("Bike Rides", "bike-ride", "sports"), ("Cycling", "cycling", "sports"),
    ("Rock Climbing", "rock-climbing", "sports"), ("Roller Skating", "roller-skating", "sports"), ("Yoga", "yoga", "sports"),
    ("Pickleball", "pickleball", "sports"), ("Volleyball", "volleyball", "sports"), ("Kickball", "kickball", "sports"),
    # DJ, nightlife & parties
    ("DJ Sets", "dj", "clubbing"), ("Techno", "techno", "clubbing"), ("House Music", "house-music", "clubbing"),
    ("Dance Parties", "dance-party", "clubbing"), ("Day Parties", "day-party", "clubbing"), ("Raves", "rave", "clubbing"),
    ("Afrobeats", "afrobeats", "clubbing"), ("Reggaeton", "reggaeton", "clubbing"), ("Hip-Hop Parties", "hip-hop-party", "clubbing"),
    ("Latin Parties", "latin-party", "dance"), ("Silent Discos", "silent-disco", "clubbing"), ("Brunch Parties", "brunch-party", "food"),
    # Live music & performance
    ("Live Music", "live-music", "music"), ("Concerts", "concerts", "music"), ("Singer-Songwriters", "singer-songwriter", "music"),
    ("Karaoke", "karaoke", "music"), ("Open Mics", "open-mic", "music"), ("Poetry", "poetry", "books"),
    ("Comedy Shows", "comedy-show", "comedy"), ("Stand-Up Comedy", "stand-up-comedy", "comedy"),
    ("Theater", "theater", "theater"), ("Immersive Theater", "immersive-theater", "theater"), ("Cabaret", "cabaret", "theater"),
    ("Dance Performances", "dance-performance", "dance"), ("Film Screenings", "film-screening", "film"),
    # Arts & social
    ("Art Shows", "art-show", "art"), ("Gallery Openings", "gallery-opening", "art"), ("Paint & Sip", "paint-and-sip", "art"),
    ("Workshops", "workshops", "community"), ("Social Mixers", "social-mixer", "community"), ("Singles Events", "singles", "community"),
    ("Speed Dating", "speed-dating", "community"), ("Wine Tastings", "wine-tasting", "food"),
]

_TOPIC_GENERIC_WORDS = {
    "music", "party", "parties", "club", "clubs", "night", "nights", "show", "shows", "events", "social",
    "group", "groups", "rock", "live", "make", "friends", "town", "adventure", "adventures",
}


# Eventbrite organizers/venues read through their JSON feed (scrape_eventbrite_organizer)
# instead of search pages. The list lives in eventbrite_organizers.json and grows via
# scripts/discover_eventbrite.py, which crawls search pages slowly from a home connection.
EVENTBRITE_ORGANIZERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eventbrite_organizers.json")


# Signs that an Eventbrite organizer sells a product (a tour, a cruise, a daily happy hour, a
# class schedule) rather than putting on events: tour operators post the same 1-2 listings every
# day, which is exactly what made them look busy enough to discover. Used to hold new organizers
# for a human look instead of publishing them (both discovery paths); it also flags some real
# venues (a comedy club's nightly show), which is why it holds rather than drops.
_VENDOR_ORG_NAME_RE = re.compile(
    r"(?i)\btours?\b|guided\s*tours|\bcruises?\b|\bexperiences\b|pub crawls?|sightseeing|\battractions?\b")
_VENDOR_TITLE_RE = re.compile(
    r"(?i)\btours?\b|\bcruise\b|pub crawl|sightseeing|skyline|statue of liberty|\bhappy hour\b|\(daily\)|"
    r"\bclass(?:es)?\b|\blessons?\b")
VENDOR_MIN_EVENTS = 15
VENDOR_TOP2_SHARE = 0.6
VENDOR_TITLE_SHARE = 0.5


def vendor_signals(org_name, titles):
    """Reasons an organizer looks like a vendor rather than an event organizer ([] if none).
    `titles` are the names of its upcoming events."""
    reasons = []
    if _VENDOR_ORG_NAME_RE.search(org_name or ""):
        reasons.append("name says tours/cruises/experiences")
    titles = [t for t in titles or [] if t]
    if len(titles) >= VENDOR_MIN_EVENTS:
        norm = collections.Counter(re.sub(r"[^a-z ]", "", t.lower()).strip() for t in titles)
        top2 = sum(n for _t, n in norm.most_common(2)) / len(titles)
        vendorish = sum(1 for t in titles if _VENDOR_TITLE_RE.search(t)) / len(titles)
        if top2 >= VENDOR_TOP2_SHARE and vendorish >= VENDOR_TITLE_SHARE:
            reasons.append(f"same 1-2 listings repeated ({top2:.0%} of {len(titles)}), "
                           f"{vendorish:.0%} tours/cruises/classes/happy hours")
    return reasons


def _load_eventbrite_organizers(path=EVENTBRITE_ORGANIZERS_FILE):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for src in data.get("sources") or []:
        if str(src.get("id", "")).isdigit() and src.get("name") and src.get("kind") in ("organizer", "venue"):
            out.append((src["kind"], str(src["id"]), src["name"], src.get("category") or "community"))
    return out


MEETUP_GROUPS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "meetup_groups.json")


def _load_meetup_groups(path=MEETUP_GROUPS_FILE):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [(g["slug"], g.get("category") or "community") for g in data.get("groups") or []
            if re.fullmatch(r"[A-Za-z0-9_.\-]+", str(g.get("slug") or ""))]


def _topic_terms(query):
    """Words that make a title 'on topic' for a keyword search: the phrase itself plus its
    distinctive words with a light stem ("rock climbing" -> "rock climbing", "climb")."""
    phrase = re.sub(r"[-_]+", " ", query.lower()).strip()
    terms = {phrase}
    for w in phrase.split():
        if len(w) < 3 or w in _TOPIC_GENERIC_WORDS:
            continue
        terms.add(re.sub(r"(ing|ers|er|s)$", "", w) if len(w) > 5 else w)
    return tuple(sorted(terms))


# Venues found through DoNYC whose own calendars we can read directly (DoNYC venue pages
# were the only source for some of them).
_ALL_VENUES += [
    {"name": "Pangea (own calendar)", "url": "http://www.pangeanyc.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music"},
    {"name": "The Jazz Gallery", "url": "http://www.jazzgallery.org/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "music"},
    {"name": "230 Fifth (own calendar)", "url": "https://230-fifth.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "clubbing"},
    {"name": "Upper East Side Comedy Club (own calendar)", "url": "https://www.uppereastsidecomedyclub.com/comedy-shows-bedfordfalls-nyc", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "comedy"},
    {"name": "Keybar", "url": "http://keybar.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "music"},
    {"name": "Soho Live", "url": "https://www.soholivenyc.com/", "ua": UA_CHROME, "scraper": scrape_venuepilot, "default_category": "music"},
    {"name": "B Scene", "url": "https://www.bscenenyc.com/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "music"},
    {"name": "Gerald W. Lynch Theater (John Jay)", "url": "https://geraldwlynchtheater.com/calendar-events/", "ua": UA_CHROME, "scraper": scrape_jsonld, "default_category": "theater"},
    {"name": "Medgar Evers College Events", "url": "https://www.mec.cuny.edu/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api, "default_category": "community"},
    {"name": "Urbane Arts Club", "url": "https://www.urbanebrooklyn.com/upcoming-events", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "art"},
]

_ALL_VENUES += [
    {
        "name": f"Meetup: {label}",
        "url": f"https://www.meetup.com/find/?keywords={quote(query)}&location=us--ny--New%20York&source=EVENTS&eventType=inPerson",
        "ua": UA_CHROME, "scraper": scrape_meetup_windows, "default_category": cat, "topic_terms": _topic_terms(query),
    }
    for label, query, cat in _MEETUP_TOPICS
] + [
    {
        "name": f"Meetup group: {slug}",
        "url": f"https://www.meetup.com/{slug}/events/",
        "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": cat,
    }
    for slug, cat in _load_meetup_groups()
    if f"meetup.com/{slug.lower()}/" not in " ".join((x.get("url") or "").lower() for x in _ALL_VENUES)
] + [
    {
        "name": f"Eventbrite: {label}",
        "url": f"https://www.eventbrite.com/d/ny--new-york/{slug}/",
        "ua": UA_CHROME, "scraper": scrape_eventbrite_pages, "default_category": cat, "topic_terms": _topic_terms(slug),
    }
    for label, slug, cat in _EVENTBRITE_TOPICS
] + [
    {
        "name": name,
        "url": f"https://www.eventbrite.com/api/v3/{kind}s/{org_id}/events/",
        "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": cat,
    }
    for kind, org_id, name, cat in _load_eventbrite_organizers()
]

def _is_eventbrite_search(v):
    return "eventbrite.com/d/" in (v.get("url") or "")


# Eventbrite search pages 405 from CI runners, so the scrape no longer requests them; they
# are kept only as the starting points for scripts/discover_eventbrite.py, which turns what
# they list into organizer feeds.
EVENTBRITE_DISCOVERY_SEARCHES = [v["url"] for v in _ALL_VENUES if _is_eventbrite_search(v)]
# Venues read from their own calendars rather than DoNYC, which stops at each one's next 10 events.
DIRECT_CALENDARS = [
    {"name": "Terra Blues (own calendar)", "url": "https://www.terrablues.com/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "music", "kwargs": {"venue": "Terra Blues", "address": "149 Bleecker St, New York, NY 10012"}},
    {"name": "Club Cumming (own calendar)", "url": "https://clubcummingnyc.com/schedule", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "clubbing", "kwargs": {"venue": "Club Cumming", "address": "505 East 6th Street, New York, NY"}},
    {"name": "Nebula (own calendar)", "url": "https://www.nebulanewyork.com/events", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "clubbing", "kwargs": {"venue": "Nebula", "address": "135 W 41st St, New York, NY 10036"}},
    {"name": "The Paley Center (own calendar)", "url": "https://www.paleycenter.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "film", "kwargs": {"venue": "The Paley Center for Media", "address": "25 W 52nd St, New York, NY 10019"}},
    {"name": "The Sheen Center (own calendar)", "url": "https://www.sheencenter.org/events", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "theater", "kwargs": {"venue": "The Sheen Center", "address": "18 Bleecker St, New York, NY 10012"}},
    {"name": "The High Line (own calendar)", "url": "https://www.thehighline.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "outdoors", "kwargs": {"venue": "The High Line"}},
    # The site also lists tour stops in other cities; only its Lincoln Center pages are local.
    {"name": "Chamber Music Society (own calendar)", "url": "https://www.chambermusicsociety.org/our-concerts/at-alice-tully-hall/", "ua": UA_CHROME,
     "scraper": scrape_html_cards, "default_category": "music",
     "kwargs": {"venue": "Chamber Music Society of Lincoln Center", "link_re": r".*lincoln-center/"}},
    {"name": "Wonderville (own calendar)", "url": "https://www.wonderville.nyc/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "gaming", "kwargs": {"venue": "Wonderville", "address": "1186 Broadway, Brooklyn, NY 11221"}},
    {"name": "Mood Ring (own calendar)", "url": "https://www.moodringnyc.club/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "clubbing", "kwargs": {"venue": "Mood Ring", "address": "1194 Myrtle Ave, Brooklyn, NY 11221"}},
    {"name": "Friends and Lovers (own calendar)", "url": "https://www.fnlbk.com/upcoming", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "music", "kwargs": {"venue": "Friends and Lovers", "address": "641 Classon Ave, Brooklyn, NY 11238"}},
    {"name": "3 Dollar Bill (own calendar)", "url": "https://www.3dollarbillbk.com/rsvp", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "theater", "kwargs": {"venue": "3 Dollar Bill", "address": "260 Meserole St, Brooklyn, NY 11206"}},
    {"name": "The Red Pavilion (own calendar)", "url": "https://www.viewcy.com/api/v1/schools/theredpavilion/courses", "ua": UA_CHROME, "scraper": scrape_viewcy,
     "default_category": "theater", "kwargs": {"venue": "The Red Pavilion", "address": "1241 Flushing Ave, Brooklyn, NY 11237"}},
    {"name": "Bar LunÀtico (own calendar)", "url": "https://www.barlunatico.com/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "music", "kwargs": {"venue": "Bar LunÀtico", "address": "486 Halsey St, Brooklyn, NY 11233"}},
    # Jazz rooms that reached the site only through the Hot House guide (its link was the card's link)
    {"name": "Roxy Bar (own calendar)", "url": "https://www.roxybarnyc.com/events/", "ua": UA_CHROME, "scraper": scrape_roxy_bar,
     "default_category": "music", "kwargs": {"venue": "Roxy Bar", "address": "2 Avenue of the Americas, New York, NY 10013"}},
    {"name": "Arthur's Tavern (own calendar)", "url": "https://arthurstavern.nyc/events/", "ua": UA_CHROME, "scraper": scrape_arthurs_tavern,
     "default_category": "music", "kwargs": {"venue": "Arthur's Tavern", "address": "57 Grove St, New York, NY 10014", "price": "No Cover"}},
    {"name": "The Flatiron Room NoMad (own calendar)", "url": "https://www.theflatironroom.com/calendar#nomad", "ua": UA_CHROME, "scraper": scrape_elfsight_calendar,
     "default_category": "music", "kwargs": {"widget_id": "37a80710-aeb6-4589-8153-83f70b603bb0", "venue": "The Flatiron Room NoMad",
                                              "address": "37 W 26th St, New York, NY 10010", "lat": 40.7442, "lng": -73.9897}},
    {"name": "The Flatiron Room Murray Hill (own calendar)", "url": "https://www.theflatironroom.com/calendar#murrayhill", "ua": UA_CHROME, "scraper": scrape_elfsight_calendar,
     "default_category": "music", "kwargs": {"widget_id": "5047c4c3-5297-4ef7-8ce1-1ecbc66f0ade", "venue": "The Flatiron Room Murray Hill",
                                              "address": "9 E 37th St, New York, NY 10016", "lat": 40.7503, "lng": -73.9819}},
    {"name": "Red Rooster Harlem (own calendar)", "url": "https://www.redroosterharlem.com/music-schedule", "ua": UA_CHROME, "scraper": scrape_elfsight_calendar,
     "default_category": "music", "kwargs": {"widget_id": "22590b9f-1050-4fcc-bf49-b8448d12120a", "venue": "Red Rooster Harlem",
                                              "address": "310 Lenox Ave, New York, NY 10027", "lat": 40.8081, "lng": -73.9447,
                                              "location_names": {"red rooster harlem": "Red Rooster Harlem", "ginny's supper club": "Ginny's Supper Club"}}},
    {"name": "Bar Bayeux (own calendar)", "url": "https://www.barbayeux.com/jazz", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "music", "kwargs": {"venue": "Bar Bayeux", "address": "1066 Nostrand Ave, Brooklyn, NY 11225",
                                              "title_strip_re": _DAY_AND_SET_TIMES_PREFIX}},
    {"name": "The Pocket Jazz Club (own calendar)", "url": "https://thepocketnyc.com/calendar/list/", "ua": UA_CHROME, "scraper": scrape_jsonld_crawl,
     "default_category": "music", "kwargs": {"link_re": r"^/event/[^/]+/?$", "max_pages": 40, "venue": "The Pocket Jazz Club",
                                              "address": "130 W 46th St, New York, NY 10036"}},
    {"name": "The Jazz Club at Aman (own calendar)", "url": "https://www.thejazzclub.com/programming-schedule", "ua": UA_CHROME, "scraper": scrape_aman_jazz_club,
     "default_category": "music", "kwargs": {"venue": "The Jazz Club at Aman New York", "address": "730 Fifth Ave, New York, NY 10019"}},
    {"name": "The Rum House (own calendar)", "url": "https://www.therumhousenyc.com/events/", "ua": UA_CHROME, "scraper": scrape_bentobox_events,
     "default_category": "music", "kwargs": {"venue": "The Rum House", "address": "228 W 47th St, New York, NY 10036"}},
    {"name": "Ornithology Jazz Club (own calendar)", "url": "https://ornithologyjazzclub.com/brooklyn-bushwick-williamsburg-ornithology-jazz-club-events",
     "ua": UA_CHROME, "scraper": scrape_spothopper_events, "default_category": "music",
     "kwargs": {"spot_id": 491073, "venue": "Ornithology Jazz Club", "address": "6 Suydam St, Brooklyn, NY 11221"}},
    {"name": "Cafe Ornithology (own calendar)", "url": "https://cafeornithology.com/", "ua": UA_CHROME, "scraper": scrape_spothopper_events,
     "default_category": "music", "kwargs": {"spot_id": 492855, "venue": "Cafe Ornithology", "address": "1037 Broadway, Brooklyn, NY 11221"}},
    {"name": "Café Carlyle (own calendar)", "url": "https://www.rosewoodhotels.com/en/the-carlyle-new-york/experiences/calendar", "ua": UA_CHROME,
     "scraper": scrape_cafe_carlyle, "default_category": "music", "kwargs": {"venue": "Café Carlyle", "address": "35 E 76th St, New York, NY 10021"}},
    # Jazz rooms, second round
    {"name": "Winnie's Jazz Club (own calendar)", "url": "https://winniesjazzclub.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_winnies_jazz,
     "default_category": "music", "kwargs": {"venue": "Winnie's Jazz Club", "address": "63 W 38th St, New York, NY 10018"}},
    {"name": "Winnie's Jazz Club (Turntable tickets)", "url": "https://winnies-jazz.turntabletickets.com/", "ua": UA_CHROME, "scraper": scrape_turntable,
     "default_category": "music", "kwargs": {"venue": "Winnie's Jazz Club", "address": "63 W 38th St, New York, NY 10018"}},
    {"name": "Five Spot Jazz (own calendar)", "url": "https://www.fivespotjazz.com/upcomingshows", "ua": UA_CHROME, "scraper": scrape_five_spot,
     "default_category": "music", "kwargs": {"venue": "Five Spot Jazz", "address": "231 E 9th St, New York, NY 10003"}},
    {"name": "Cellar Dog (jazz calendar)", "url": "https://www.cellardog.net/calendar-link", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "music", "kwargs": {"venue": "Cellar Dog", "address": "75 Christopher St, New York, NY 10014"}},
    {"name": "Barbès (own calendar)", "url": "https://www.viewcy.com/api/v1/schools/barbes/courses", "ua": UA_CHROME, "scraper": scrape_viewcy,
     "default_category": "music", "kwargs": {"venue": "Barbès", "address": "376 9th St, Brooklyn, NY 11215", "category": "music"}},
    {"name": "Barzakh Café (own calendar)", "url": "https://www.viewcy.com/api/v1/schools/barzakhcafe/courses", "ua": UA_CHROME, "scraper": scrape_viewcy,
     "default_category": "music", "kwargs": {"venue": "Barzakh Café", "address": "147 Utica Ave, Brooklyn, NY 11213", "category": "music"}},
    {"name": "Close Up (own calendar)", "url": "https://www.viewcy.com/api/v1/schools/closeup/courses", "ua": UA_CHROME, "scraper": scrape_viewcy,
     "default_category": "music", "kwargs": {"venue": "Close Up", "address": "154 Orchard St, New York, NY 10002", "category": "music"}},
    {"name": "Dizzy's Club (own calendar)", "url": "https://jazz.org/dizzys/", "ua": UA_CURL, "scraper": scrape_jsonld,
     "default_category": "music", "kwargs": {"venue": "Dizzy's Club", "address": "10 Columbus Circle, New York, NY 10019"}},
    {"name": "Fiction Bar/Cafe (own calendar)", "url": "https://fictionbk.com/jazz-calendar", "ua": UA_CHROME, "scraper": scrape_fiction_bk,
     "default_category": "music", "kwargs": {"venue": "Fiction Bar/Cafe", "address": "308 Hooper St, Brooklyn, NY 11211"}},
    {"name": "Midnight Blue (own calendar)", "url": "https://www.midnightbluegramercy.com/", "ua": UA_CHROME, "scraper": scrape_midnight_blue,
     "default_category": "music", "kwargs": {"venue": "Midnight Blue", "address": "106 E 19th St, New York, NY 10003"}},
    {"name": "Eris Evolution (own calendar)", "url": "https://www.erisevolution.com/events/", "ua": UA_CHROME, "scraper": scrape_eris_evolution,
     "default_category": "comedy", "kwargs": {"venue": "Eris Evolution", "address": "167 Graham Ave, Brooklyn, NY 11206"}},
    {"name": "Nublu 151 (own calendar)", "url": "https://nublu.net/", "ua": UA_CHROME, "scraper": scrape_nublu,
     "default_category": "music", "kwargs": {"venue": "Nublu 151", "address": "151 Avenue C, New York, NY 10009"}},
    {"name": "Silvana NYC (own calendar)", "url": "https://www.silvana-nyc.com/", "ua": UA_CHROME, "scraper": scrape_silvana,
     "default_category": "music", "kwargs": {"venue": "Silvana NYC", "address": "300 W 116th St, New York, NY 10026"}},
    {"name": "Shrine Harlem (own calendar)", "url": "https://www.shrinenyc.com/calendar_main.php", "ua": UA_CHROME, "scraper": scrape_shrine_harlem,
     "default_category": "music", "kwargs": {"venue": "Shrine Harlem", "address": "2271 Adam Clayton Powell Jr Blvd, New York, NY 10030"}},
    {"name": "Blue Note Jazz Club (own calendar)", "url": "https://www.bluenotejazz.com/nyc/shows?list_view", "ua": UA_CHROME, "scraper": scrape_bluenote,
     "default_category": "music", "kwargs": {"venue": "Blue Note Jazz Club", "address": "131 W 3rd St, New York, NY 10012"}},
    {"name": "Brooklyn Bowl (own calendar)", "url": "https://brooklyn.brooklynbowl.com/shows/all", "ua": UA_CHROME, "scraper": scrape_brooklyn_bowl,
     "default_category": "music", "kwargs": {"venue": "Brooklyn Bowl", "address": "61 Wythe Ave, Brooklyn, NY 11249"}},
    {"name": "National Sawdust (own calendar)", "url": "https://www.nationalsawdust.org/performances", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "music", "kwargs": {"link_re": "^/event/[^/]+$", "venue": "National Sawdust", "address": "80 N 6th St, Brooklyn, NY 11249"}},
    {"name": "City Winery NYC (own calendar)", "url": "https://awsapi.citywinery.com/feeds/New%20York%20City/events.ics", "ua": UA_CHROME, "scraper": scrape_ical,
     "default_category": "music", "kwargs": {}},
    {"name": "Don't Tell Mama (own calendar)", "url": "https://shows.donttellmamanyc.com/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api,
     "default_category": "music", "kwargs": {}},
    {"name": "SoHo Playhouse (own calendar)", "url": "https://www.sohoplayhouse.com/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "theater", "kwargs": {"venue": "SoHo Playhouse", "address": "15 Vandam St, New York, NY 10013"}},
    {"name": "Kaufman Music Center (own calendar)", "url": "https://www.kaufmanmusiccenter.org/mch/buy-tickets/", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "music", "kwargs": {"link_re": "^/mch/event/", "venue": "Kaufman Music Center (Merkin Hall)", "address": "129 W 67th St, New York, NY 10023"}},
    {"name": "KGB Bar (own calendar)", "url": "https://kgbbar.com/", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "books", "kwargs": {"link_re": "^/(?:event)/", "venue": "KGB Bar", "address": "85 E 4th St, New York, NY 10003"}},
    {"name": "The Red Room at KGB Bar (own calendar)", "url": "https://redroomnyc.com/", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "music", "kwargs": {"link_re": "^/(?:event)/", "venue": "The Red Room at KGB Bar", "address": "85 E 4th St, New York, NY 10003"}},
    {"name": "MoMA PS1 (own calendar)", "url": "https://www.momaps1.org/en/programs/category/37-events?timeframe=upcoming", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "art", "kwargs": {"link_re": "/en/events/|/en/programs/", "venue": "MoMA PS1", "address": "22-25 Jackson Ave, Queens, NY 11101"}},
    {"name": "The New School & Mannes (own calendar)", "url": "https://events.newschool.edu/", "ua": UA_CHROME, "scraper": scrape_new_school,
     "default_category": "music", "kwargs": {}},
    {"name": "Nitehawk Cinema Williamsburg (own calendar)", "url": "https://nitehawkcinema.com/williamsburg/", "ua": UA_CHROME, "scraper": scrape_nitehawk_cinema,
     "default_category": "film", "kwargs": {}},
    {"name": "Nitehawk Cinema Prospect Park (own calendar)", "url": "https://nitehawkcinema.com/prospectpark/", "ua": UA_CHROME, "scraper": scrape_nitehawk_cinema,
     "default_category": "film", "kwargs": {}},
    {"name": "Apollo Theater (own calendar)", "url": "https://www.apollotheater.org/calendar/", "ua": UA_CHROME, "scraper": scrape_apollo_theater,
     "default_category": "theater", "kwargs": {}},
    {"name": "TV Eye (own calendar)", "url": "https://wl.seetickets.us/TVEye", "ua": UA_CHROME, "scraper": scrape_tv_eye,
     "default_category": "music", "kwargs": {}},
    {"name": "Le Poisson Rouge (own calendar)", "url": "https://lpr.com/", "ua": UA_CHROME, "scraper": scrape_le_poisson_rouge,
     "default_category": "music", "kwargs": {}},
    {"name": "New York City Ballet (own calendar)", "url": "https://www.nycballet.com/season-and-tickets/events/", "ua": UA_CHROME, "scraper": scrape_nyc_ballet,
     "default_category": "dance", "kwargs": {}},
    {"name": "Palladium Times Square (own calendar)", "url": "https://www.palladiumtimessquare.com/event_cat/upcoming-events/", "ua": UA_CHROME,
     "scraper": scrape_palladium_times_square, "default_category": "music", "kwargs": {}},
    {"name": "Arlene's Grocery (own calendar)", "url": "https://aftontickets.com/api/get-events?key=7ef789c3602916d884a0b4d41896d674", "ua": UA_CHROME, "scraper": scrape_arlenes_grocery,
     "default_category": "music", "kwargs": {}},
    {"name": "Film at Lincoln Center (own calendar)", "url": "https://www.filmlinc.org/now-playing/", "ua": UA_CHROME, "scraper": scrape_html_cards,
     "default_category": "film", "kwargs": {"link_re": "^/films/", "venue": "Film at Lincoln Center", "address": "165 W 65th St, New York, NY 10023"}},
    # Found by scripts/discover_venues.py (2026-11-25): venues listed only by aggregators
    {"name": "The People's Forum (own calendar)", "url": "https://peoplesforum.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME,
     "scraper": scrape_tribe_events_api, "default_category": "community", "kwargs": {}},
    {"name": "New York City Center (own calendar)", "url": "https://www.nycitycenter.org/", "ua": UA_CHROME, "scraper": scrape_jsonld_crawl,
     "default_category": "theater", "kwargs": {"link_re": r"^/events/\d{4}-\d{4}-[^/?#]+/?$", "max_pages": 30,
                                              "venue": "New York City Center", "address": "131 W 55th St, New York, NY 10019"}},
    {"name": "Stone Circle Theatre (own calendar)", "url": "https://stonecircletheatre.org/events", "ua": UA_CHROME, "scraper": scrape_jsonld_crawl,
     "default_category": "music", "kwargs": {"link_re": r"^/events/[^/?#.]+/?$", "max_pages": 40,
                                            "venue": "Stone Circle Theatre", "address": "59-14 70th Ave, Queens, NY 11385"}},
    {"name": "Red Eye NY (own calendar)", "url": "https://api.redeyetickets.com/api/v1/events?status=approved&paginate=true&page=1&per_page=100&sort=soonest",
     "ua": UA_CHROME, "scraper": scrape_redeye_tickets, "default_category": "clubbing", "kwargs": {}},
    {"name": "Honey's (own calendar)", "url": "https://backend.honeys.nyc/api/events/?preset=marketing", "ua": UA_CHROME,
     "scraper": scrape_honeys, "default_category": "clubbing", "kwargs": {}},
    # Direct venue, Uptown/Bronx, salsa, run-club & nightlife calendars (coverage audit)
    {"name": "Le Bain (RA)", "url": "https://ra.co/clubs/36873", "ua": UA_CHROME, "scraper": scrape_ra_venue,
     "default_category": "clubbing", "kwargs": {"venue": "Le Bain", "address": "444 W 13th St, New York, NY 10014"}},
    {"name": "The Monster (own calendar)", "url": "https://www.spunknyc.com/monster-reservations", "ua": UA_CHROME, "scraper": scrape_wix_events,
     "default_category": "clubbing", "kwargs": {"venue": "The Monster", "address": "80 Grove St, New York, NY 10014", "event_path": "/events/"}},
    {"name": "Baby's All Right (Eventim)", "url": "https://wl.eventim.us/BabysAllRightBrooklyn", "ua": UA_CHROME, "scraper": scrape_tv_eye,
     "default_category": "music", "kwargs": {"venue": "Baby's All Right", "address": "146 Broadway, Brooklyn, NY 11211"}},
    {"name": "Lucinda's (own calendar)", "url": "https://www.lucindasnyc.com/", "ua": UA_CHROME, "scraper": scrape_lucindas,
     "default_category": "music", "kwargs": {}},
    {"name": "Retroclubnyc (own calendar)", "url": "https://retroclubnyc.com/events/", "ua": UA_CHROME, "scraper": scrape_retroclubnyc,
     "default_category": "clubbing", "kwargs": {}},
    {"name": "Wild East Brewing Co. (own calendar)", "url": "https://www.wildeastbrewing.com/", "ua": UA_CHROME, "scraper": scrape_wild_east_brewing,
     "default_category": "community", "kwargs": {}},
    {"name": "Oberon (own calendar)", "url": "https://oberon.nyc/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api,
     "default_category": "clubbing", "kwargs": {}},
    {"name": "The Palace Woodside (Tickeri)", "url": "https://www.tickeri.com/venues/3b5f12b9-dce1-4a45-952e-e95b6f5f9c64", "ua": UA_CHROME, "scraper": scrape_tickeri_venue,
     "default_category": "music", "kwargs": {"venue": "The Palace", "address": "63-01 Roosevelt Ave, Woodside, NY 11377"}},
    {"name": "Blend Lounge (own calendar)", "url": "https://blendloungeny.com/event/", "ua": UA_CHROME, "scraper": scrape_blend_lounge,
     "default_category": "clubbing", "kwargs": {}},
    {"name": "Joyce's Tavern (own calendar)", "url": "https://www.joycestavern.com/live-music/", "ua": UA_CHROME, "scraper": scrape_joyces_tavern,
     "default_category": "music", "kwargs": {}},
    {"name": "Bravo Pizza and Sports Bar (own calendar)", "url": "https://bravopizzasi.com/events", "ua": UA_CHROME, "scraper": scrape_bravo_pizza,
     "default_category": "music", "kwargs": {}},
    {"name": "An Beal Bocht Cafe (own calendar)", "url": "https://www.anbealbochtcafe.com/events-programs", "ua": UA_CHROME,
     "scraper": scrape_an_beal_bocht,
     "default_category": "music", "kwargs": {"venue": "An Beal Bocht Cafe", "address": "445 W 238th St, Bronx, NY 10463"}},
    {"name": "Van Cortlandt Park Alliance (own calendar)", "url": "https://vancortlandt.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api,
     "default_category": "outdoors", "kwargs": {}},
    {"name": "Bronx River Alliance (own calendar)", "url": "https://bronxriver.org/visit-the-river/calendar", "ua": UA_CHROME, "scraper": scrape_bronx_river_alliance,
     "default_category": "outdoors", "kwargs": {}},
    {"name": "Bronx Music Hall (own calendar)", "url": "https://bronxmusichall.org/", "ua": UA_CHROME, "scraper": scrape_bronx_music_hall,
     "default_category": "music", "kwargs": {}},
    {"name": "Bronx Documentary Center (Eventbrite)", "url": "https://www.eventbrite.com/api/v3/organizers/30567192970/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer,
     "default_category": "film", "kwargs": {}},
    {"name": "NoMAA Uptown Arts Calendar (own calendar)", "url": "https://www.nomaanyc.org/events-calendar/", "ua": UA_CHROME, "scraper": scrape_jsonld,
     "default_category": "art", "kwargs": {}},
    {"name": "Word Up Community Bookshop (own calendar)", "url": "https://calendar.google.com/calendar/ical/5er15j631e9v4lr8nsd6rrm7kc%40group.calendar.google.com/public/basic.ics", "ua": UA_CHROME, "scraper": scrape_word_up_books,
     "default_category": "books", "kwargs": {}},
    {"name": "United Palace (own calendar)", "url": "https://unitedpalace.boletosexpress.com/", "ua": UA_CHROME, "scraper": scrape_united_palace,
     "default_category": "music", "kwargs": {}},
    {"name": "Maysles Documentary Center (own calendar)", "url": "https://www.maysles.org/calendar", "ua": UA_CHROME, "scraper": scrape_squarespace_months,
     "default_category": "film", "kwargs": {"collection_id": "56a277a8a12f44cbb9870c36", "venue": "Maysles Documentary Center", "address": "343 Lenox Ave, New York, NY 10027"}},
    {"name": "Morris-Jumel Mansion (Eventbrite)", "url": "https://www.eventbrite.com/api/v3/organizers/12776256108/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer,
     "default_category": "art", "kwargs": {}},
    {"name": "National Jazz Museum in Harlem (own calendar)", "url": "https://jmih.org/calendar/list/", "ua": UA_CHROME, "scraper": scrape_jmih,
     "default_category": "music", "kwargs": {}},
    {"name": "Sabaki Dance NYC (Salsa & Bachata)", "url": "https://sabaki.dance/events/New-York", "ua": UA_CHROME, "scraper": scrape_jsonld,
     "default_category": "dance", "kwargs": {}},
    {"name": "FindBachata NYC", "url": "https://findbachata.com/cities/new-york", "ua": UA_CHROME, "scraper": scrape_jsonld,
     "default_category": "dance", "kwargs": {}},
    {"name": "Joel Salsa NYC (Lessons)", "url": "https://joelsalsa.punchpass.com/classes", "ua": UA_CHROME, "scraper": scrape_jsonld,
     "default_category": "dance", "kwargs": {"venue": "Joel Salsa NYC", "address": "38 W 32nd St, New York, NY 10001"}},
    {"name": "Pride Salsa NYC (Lessons)", "url": "https://pridesalsa.punchpass.com/classes", "ua": UA_CHROME, "scraper": scrape_jsonld,
     "default_category": "dance", "kwargs": {"venue": "Pride Salsa NYC"}},
    {"name": "Somos Candela NYC (Lessons)", "url": "https://somoscandela.punchpass.com/classes", "ua": UA_CHROME, "scraper": scrape_jsonld,
     "default_category": "dance", "kwargs": {"venue": "Somos Candela NYC", "address": "500 8th Ave, New York, NY 10018"}},
    {"name": "Empire Dance Studio NYC / Empire Mambo", "url": "https://www.tickettailor.com/events/empiredancestudionyc", "ua": UA_CHROME, "scraper": scrape_jsonld_crawl,
     "default_category": "dance", "kwargs": {"link_re": r"/events/empiredancestudionyc/\d+", "max_pages": 15, "venue": "Empire Dance Studio NYC", "address": "224 W 35th St, New York, NY 10001"}},
    {"name": "Fort Tryon Park Trust (own calendar)", "url": "https://www.forttryonparktrust.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CURL, "scraper": scrape_tribe_events_api,
     "default_category": "outdoors", "kwargs": {"max_pages": 3, "add_start_date": False}},
    {"name": "Randall's Island Park Alliance (own calendar)", "url": "https://randallsisland.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_tribe_events_api,
     "default_category": "outdoors", "kwargs": {}},
    {"name": "Dyckman Run Club (own calendar)", "url": "https://www.dyckmanrunclub.org/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar,
     "default_category": "fitness", "kwargs": {"venue": "Dyckman Run Club", "address": "Quisqueya Plaza, Dyckman St & Broadway, New York, NY 10040"}},
    {"name": "Harlem Run (Heylo)", "url": "https://www.heylo.com/g/5b9db4eb-7d82-4461-a023-611fa585fd77", "ua": UA_CHROME, "scraper": scrape_heylo_club,
     "default_category": "fitness", "kwargs": {"community_id": "5b9db4eb-7d82-4461-a023-611fa585fd77", "api_key": "5a424074-c231-4e21-9c00-248fe6c1341f", "venue": "Harlem Run", "address": "18 Mt Morris Park W, New York, NY 10027"}},
    {"name": "Davis Center at the Harlem Meer (own calendar)", "url": "https://daviscenter.centralparknyc.org/calendar", "ua": UA_CHROME, "scraper": scrape_davis_center,
     "default_category": "outdoors", "kwargs": {}},
    {"name": "NYC Bird Alliance (own calendar)", "url": "https://neon-calendar-widget.vercel.app/api/events", "ua": UA_CHROME, "scraper": scrape_nyc_bird_alliance,
     "default_category": "outdoors", "kwargs": {}},
    {"name": "Tickeri Bronx Nightlife", "url": "https://www.tickeri.com/search?q=bronx", "ua": UA_CHROME, "scraper": scrape_tickeri_venue,
     "default_category": "music", "kwargs": {"only_nyc": True}},
    {"name": "Eventbrite: Harlem Nightlife", "url": "https://www.eventbrite.com/d/ny--new-york/harlem-nightlife/", "ua": UA_CHROME, "scraper": scrape_eventbrite_jsonld,
     "default_category": "clubbing", "kwargs": {}},
]
_ALL_VENUES += DIRECT_CALENDARS
_ALL_VENUES += [
    {"name": "The Bowery Presents (Direct AEG Feed)", "url": "https://www.bowerypresents.com/", "ua": UA_CHROME, "scraper": scrape_bowery_presents, "default_category": "music"},
    {"name": "Alamo Drafthouse NYC (Direct API)", "url": "https://drafthouse.com/s/mother/v2/schedule/market/nyc", "ua": UA_CHROME, "scraper": scrape_alamo_drafthouse, "default_category": "film"},
    # NYC Christmas & Holiday Markets (all 5 boroughs)
    {"name": "Bank of America Winter Village at Bryant Park", "url": "https://bryantpark.org/activities/holiday-shops", "ua": UA_CHROME, "scraper": scrape_bryant_park_winter_village, "default_category": "markets"},
    {"name": "Union Square Holiday Market (Urbanspace)", "url": "https://urbanspacemarkets.com/pages/union-square", "ua": UA_CHROME, "scraper": scrape_union_square_holiday_market, "default_category": "markets"},
    {"name": "Columbus Circle Holiday Market (Urbanspace)", "url": "https://urbanspacemarkets.com/pages/columbus-circle", "ua": UA_CHROME, "scraper": scrape_columbus_circle_holiday_market, "default_category": "markets"},
    {"name": "Grand Central Holiday Fair", "url": "https://grandcentralterminal.com/holiday-fair/", "ua": UA_CHROME, "scraper": scrape_grand_central_holiday_fair, "default_category": "markets"},
    {"name": "Macy's Holiday Square Market (Herald Square)", "url": "https://www.urbanspacemarkets.com/", "ua": UA_CHROME, "scraper": scrape_macys_holiday_square, "default_category": "markets"},
    {"name": "Holiday Market at The Oculus", "url": "https://www.officialworldtradecenter.com/", "ua": UA_CHROME, "scraper": scrape_oculus_holiday_market, "default_category": "markets"},
    {"name": "FAD Market Holiday Pop-Up at Empire Stores", "url": "https://fadmarket.co/empirestores-holiday-market", "ua": UA_CHROME, "scraper": scrape_fad_market_empire_stores, "default_category": "markets"},
    {"name": "FAD Market Holiday Pop-Up at St. Paul's (Cobble Hill)", "url": "https://fadmarket.co/cobble-hill-holiday-market", "ua": UA_CHROME, "scraper": scrape_fad_market_cobble_hill, "default_category": "markets"},
    {"name": "FAD Market Holiday Pop-Up at The Invisible Dog", "url": "https://fadmarket.co/", "ua": UA_CHROME, "scraper": scrape_fad_market_invisible_dog, "default_category": "markets"},
    {"name": "Wallabout Wonderland Holiday Market (Brooklyn Navy Yard)", "url": "https://www.brooklynnavyyard.org/", "ua": UA_CHROME, "scraper": scrape_wallabout_wonderland, "default_category": "markets"},
    {"name": "Brooklyn Flea Holiday Market at DUMBO Archway", "url": "https://brooklynflea.com/", "ua": UA_CHROME, "scraper": scrape_brooklyn_flea_holiday_dumbo, "default_category": "markets"},
    {"name": "Chelsea Flea Holiday Market", "url": "https://www.chelseaflea.com/", "ua": UA_CHROME, "scraper": scrape_chelsea_flea_holiday, "default_category": "markets"},
    {"name": "Grand Bazaar NYC Holiday Market", "url": "https://grandbazaarnyc.org/events/holiday-bazaar/", "ua": UA_CHROME, "scraper": scrape_grand_bazaar_holiday, "default_category": "markets"},
    {"name": "Renegade Craft Fair NYC Holiday Market", "url": "https://www.renegadecraft.com/city/new-york/", "ua": UA_CHROME, "scraper": scrape_renegade_craft_fair_nyc, "default_category": "markets"},
    {"name": "Crafts at the Cathedral Holiday Fair", "url": "https://www.stjohnthedivine.org/", "ua": UA_CHROME, "scraper": scrape_crafts_at_the_cathedral, "default_category": "markets"},
    {"name": "The Oddities Flea Market: Holiday Edition", "url": "https://www.theodditiesfleamarket.com/", "ua": UA_CHROME, "scraper": scrape_oddities_flea_holiday, "default_category": "markets"},
    {"name": "Church of Sweden Christmas Market (Julbutik)", "url": "https://www.svenskakyrkan.se/newyork", "ua": UA_CHROME, "scraper": scrape_church_of_sweden_julbutik, "default_category": "markets"},
    {"name": "Norwegian Seamen's Church Christmas Market (Julemarked)", "url": "https://www.sjomannskirken.no/new-york/", "ua": UA_CHROME, "scraper": scrape_norwegian_seamens_julemarked, "default_category": "markets"},
    {"name": "Harlem Night Market Holiday Edition at La Marqueta", "url": "https://www.eastharlemalliance.org/", "ua": UA_CHROME, "scraper": scrape_harlem_night_market, "default_category": "markets"},
    {"name": "Museum of the City of New York Holiday Artisans Market", "url": "https://www.brooklynpop-up.com/mcny-holiday-market", "ua": UA_CHROME, "scraper": scrape_mcny_holiday_market, "default_category": "markets"},
    {"name": "Williamsburg Winter Village Holiday Market at Bk Backyard", "url": "https://www.bkbackyardbar.com/", "ua": UA_CHROME, "scraper": scrape_williamsburg_winter_village, "default_category": "markets"},
    {"name": "City Point Holiday Market & BKLYN Holiday-Topia", "url": "https://www.citypointbrooklyn.com/", "ua": UA_CHROME, "scraper": scrape_city_point_holiday_market, "default_category": "markets"},
    {"name": "Arts Gowanus Holiday Art Bazaar", "url": "https://www.artsgowanus.org/", "ua": UA_CHROME, "scraper": scrape_arts_gowanus_holiday_bazaar, "default_category": "markets"},
    {"name": "Red Hook Holiday Market at Hook Studio", "url": "https://www.brooklynpop-up.com/red-hook-holiday-market", "ua": UA_CHROME, "scraper": scrape_red_hook_holiday_market, "default_category": "markets"},
    {"name": "MADE Bush Terminal Holiday Market", "url": "https://www.brooklynpop-up.com/made-bush-terminal-holiday-market", "ua": UA_CHROME, "scraper": scrape_made_bush_terminal_holiday, "default_category": "markets"},
    {"name": "Artists & Fleas Williamsburg Holiday Market", "url": "https://www.artistsandfleas.com/williamsburg/", "ua": UA_CHROME, "scraper": scrape_artists_and_fleas_holiday, "default_category": "markets"},
    {"name": "Astoria Market Holiday Artisan Fair at Bohemian Hall", "url": "https://www.astoriamarket.com/", "ua": UA_CHROME, "scraper": scrape_astoria_holiday_market, "default_category": "markets"},
    {"name": "Queens Craft Brigade Holiday Market", "url": "https://queenscraftbrigade.com/", "ua": UA_CHROME, "scraper": scrape_queens_craft_brigade_holiday, "default_category": "markets"},
    {"name": "Culture Lab LIC Holiday Art & Makers Market", "url": "https://www.culturelablic.org/", "ua": UA_CHROME, "scraper": scrape_culture_lab_lic_holiday_market, "default_category": "markets"},
    {"name": "Snug Harbor Holiday Hop & Artisans Market", "url": "https://snug-harbor.org/event/holiday-hop/", "ua": UA_CHROME, "scraper": scrape_snug_harbor_holiday_hop, "default_category": "markets"},
    {"name": "Bartow-Pell Mansion Holiday Bazaar", "url": "https://www.bartowpellmansionmuseum.org/events/holiday-family-day/", "ua": UA_CHROME, "scraper": scrape_bartow_pell_holiday_bazaar, "default_category": "markets"},
    {"name": "Wave Hill Holiday Artisans Market", "url": "https://www.wavehill.org/calendar/holiday-workshop-weekend", "ua": UA_CHROME, "scraper": scrape_wave_hill_holiday_market, "default_category": "markets"},
    {"name": "Boletos Express (Latin concerts, NYC)", "url": "https://www.boletosexpress.com/", "ua": UA_CHROME, "scraper": scrape_boletosexpress, "default_category": "music"},
    {"name": "Andrew Freedman Home", "url": "https://theafh.org/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "art", "kwargs": {"link_re": "^/events/[^/]+$", "venue": "Andrew Freedman Home", "address": "1125 Grand Concourse, Bronx, NY 10452"}},
    {"name": "Barnes & Noble Fifth Avenue", "url": "https://www.eventbrite.com/api/v3/organizers/61336640883/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "books"},
    {"name": "Comic Strip Live", "url": "https://www.eventbrite.com/api/v3/organizers/8100188167/events/?order_by=start_asc", "ua": UA_CHROME, "scraper": scrape_eventbrite_organizer, "default_category": "comedy"},
    {"name": "Lewis Latimer House", "url": "https://www.lewislatimerhouse.org/events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar, "default_category": "art"},
    {"name": "Melrose Ballroom", "url": "https://melroseballroomnyc.com/events/", "ua": UA_CHROME, "scraper": scrape_html_cards, "default_category": "music", "kwargs": {"link_re": "/event/|/events/", "venue": "Melrose Ballroom", "address": "36-08 33rd St, Astoria, NY 11106"}},
    {"name": "NYU Events (Kimmel Center)", "url": "https://events.nyu.edu/live/json/events/paginate/50", "ua": UA_CHROME, "scraper": scrape_livewhale_json, "default_category": "community"},
    {"name": "The Town Hall", "url": "https://www.thetownhall.org/events", "ua": UA_CHROME, "scraper": scrape_the_town_hall, "default_category": "music"},
    {"name": "The New York Tattoo Convention", "url": "https://thenewyorktattooconvention.com/", "ua": UA_CHROME, "scraper": scrape_ny_tattoo_convention, "default_category": "art"},
    {"name": "New York Comic Con", "url": "https://www.newyorkcomiccon.com/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "art"},
    {"name": "Anime NYC", "url": "https://animenyc.com/faq/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "art"},
    {"name": "New York Boat Show", "url": "https://www.nyboatshow.com/show-info", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "community"},
    {"name": "JAPAN Fes NYC", "url": "https://www.japanfes.com/events", "ua": UA_CHROME, "scraper": scrape_japan_fes, "default_category": "food"},
]
_existing_source_names = {v["name"].lower() for v in _ALL_VENUES}
_ALL_VENUES += [
    {"name": name if name.lower() not in _existing_source_names else f"{name} (DICE)",
     "url": f"https://dice.fm/venue/{path}", "ua": UA_CHROME, "scraper": scrape_dice_venue, "default_category": "music"}
    for name, path in DICE_VENUE_PAGES
]

# Venue calendars found by scripts/discover_venues.py. It writes finds to "pending"; only entries
# a person moved to "sources" are scraped.
DISCOVERED_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discovered_sources.json")


def scrape_ticketweb_venue(url, ua, pages=6):
    """A venue's TicketWeb page (ticketweb.com/venue/<slug>/<id>): its whole schedule as schema.org
    events with local start times and the address, ~20 a page (?page=N)."""
    return scrape_jsonld_paged(url, ua, pages=pages)


def _ovationtix_month(text, base, venue, address, now):
    """One month grid of an OvationTix calendar page (web.ovationtix.com/trs/cal/<client>)."""
    m = re.search(r"<OPTION[^>]*SELECTED[^>]*>\s*([A-Za-z]+) (\d{4})", text, re.I)
    if not m:
        return []
    try:
        month = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%B %Y")
    except ValueError:
        return []
    events = []
    cells = re.split(r"<td[^>]*class='date[^']*'[^>]*>", text)[1:]
    for cell in cells:
        day = re.match(r"\s*<span class='number(?:Today)?'>(\d{1,2})</span>", cell)
        if not day:
            continue  # past days use numberPast
        for prod in cell.split('<div class="calendarProd">')[1:]:
            pm = re.search(r'<div class="prodName">(.*?)<div style="width:100%;">', prod, re.S)
            if not pm:
                continue
            name_html = pm.group(1)
            ext = re.search(r"href='(https?://[^']+)'", name_html)
            name_html = re.sub(r'<div class="superSubTitle.*?</div>', " ", name_html, flags=re.S)
            title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", name_html)).split())
            if not title:
                continue
            for perf in re.findall(r'<div class="perf">(.*?)</div>', prod, re.S):
                tm = re.search(r"(\d{1,2}):(\d{2})\s*([ap])m", perf, re.I)
                if not tm:
                    continue
                hour = int(tm.group(1)) % 12 + (12 if tm.group(3).lower() == "p" else 0)
                dt = datetime(month.year, month.month, int(day.group(1)), hour, int(tm.group(2)), tzinfo=EASTERN)
                if dt < now:
                    continue
                link = re.search(r'href="(https://ci\.ovationtix\.com/[^"]+)"', perf)
                entry = {"name": title, "date": dt.isoformat(), "venue": venue,
                         "url": html.unescape(link.group(1)) if link else (ext.group(1) if ext else base)}
                if address:
                    entry["address"] = address
                if not link and not ext:
                    entry["sold_out"] = True
                events.append(entry)
    return events


def _ovationtix_series(text, base, ua, venue, address, now):
    """Series-list layout (one row per production, a date range and no times): read each
    production's performances from the OvationTix API the ticketing page itself calls."""
    client = base.rsplit("/", 1)[-1]
    horizon = now + timedelta(days=HORIZON_DAYS)
    events = []
    for pid in dict.fromkeys(re.findall(r"ci\.ovationtix\.com/%s/production/(\d+)" % re.escape(client), text)):
        try:
            resp = _SESSION.get(f"https://web.ovationtix.com/trs/api/rest/Production({pid})/performance?",
                                headers={"User-Agent": ua, "clientId": client, "newCIRequest": "true"}, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            continue
        title = " ".join(html.unescape(data.get("productionName") or "").split())
        if not title:
            continue
        for perf in data.get("performances") or []:
            try:
                dt = datetime.strptime(perf.get("startDate") or "", "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
            except ValueError:
                continue
            if dt < now or dt > horizon:
                continue
            entry = {"name": title, "date": dt.isoformat(), "venue": venue,
                     "url": f"https://ci.ovationtix.com/{client}/production/{pid}?performanceId={perf.get('id')}"}
            if address:
                entry["address"] = address
            if perf.get("allDay"):
                entry["time_unknown"] = True
            if perf.get("ticketsAvailable") is False:
                entry["sold_out"] = True
            events.append(entry)
    return events


def scrape_ovationtix_calendar(url, ua, venue=None, address=None):
    """OvationTix's public month calendar (web.ovationtix.com/trs/cal/<client id>): this month and next.
    Theaters that sell through OvationTix (Theater for the New City, Performance Space, Wild Project)
    have no other machine-readable listing."""
    events = []
    now = datetime.now(EASTERN)
    base = url.rstrip("/")
    first = datetime(now.year, now.month, 1, tzinfo=EASTERN)
    nxt = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=EASTERN)
    for i, start in enumerate((first, nxt)):
        page = base if i == 0 else f"{base}/{int(start.timestamp() * 1000)}"
        try:
            resp = _SESSION.get(page, headers={"User-Agent": ua}, timeout=15)
            resp.raise_for_status()
        except Exception:
            break
        if 'class="prod dates"' in resp.text:  # client set to the series list: no times on the page
            events = _ovationtix_series(resp.text, base, ua, venue, address, now)
            break
        events.extend(_ovationtix_month(resp.text, base, venue, address, now))
    seen, out = set(), []
    for e in events:
        k = (e["name"], e["date"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


GENERIC_SCRAPERS = {
    "ticketweb_venue": scrape_ticketweb_venue,
    "tribe": scrape_tribe_events_api,
    "squarespace": scrape_squarespace_calendar,
    "jsonld": scrape_jsonld,
    "ical": scrape_ical,
    "html_cards": scrape_html_cards,
    "dice_venue": scrape_dice_venue,
    "eventbrite_org": scrape_eventbrite_organizer,
    "venuepilot": scrape_venuepilot,
    "wix": scrape_wix_events,
    "elfsight": scrape_elfsight_calendar,
    "ovationtix": scrape_ovationtix_calendar,
}
_DISCOVERED_KWARGS = {"venue", "address", "widget_id", "link_re"}


def _discovered_scraper(scraper, venue_name=None, drop_re=None, links=None):
    """Wrap a generic engine: name the venue for engines that can't be told it, drop
    entries that aren't events (a 'Thanksgiving' closure notice), and give events whose only
    link is the feed itself (a Google Calendar .ics) a page people can read: links maps a word
    in the event's name to a page ("Prospect Heights" -> that class's page), "" is the default."""
    drop = re.compile(drop_re) if drop_re else None
    links = {k: v for k, v in (links or {}).items() if str(v).startswith(("http://", "https://"))}
    if not (venue_name or drop or links):
        return scraper

    def run(url, ua, **kwargs):
        out = []
        for e in scraper(url, ua, **kwargs) or []:
            if drop and drop.search(e.get("name") or ""):
                continue
            if venue_name:
                e["venue"] = venue_name
            if links and (e.get("url") == url or _FEED_URL_RE.search(e.get("url") or "")):
                name = (e.get("name") or "").lower()
                page = next((v for k, v in links.items() if k and k.lower() in name), links.get(""))
                if page:
                    e["url"] = page
            out.append(e)
        return out
    run.__name__ = getattr(scraper, "__name__", "discovered")
    return run


def load_discovered_sources(path=DISCOVERED_SOURCES_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    rows = data.get("sources") if isinstance(data, dict) else data
    out = []
    for r in rows or []:
        scraper = GENERIC_SCRAPERS.get(r.get("scraper"))
        if not (scraper and r.get("name") and str(r.get("url", "")).startswith(("http://", "https://"))):
            continue
        try:
            scraper = _discovered_scraper(scraper, r.get("venue_name"), r.get("drop_re"), r.get("links"))
        except re.error:
            continue
        entry = {"name": r["name"], "url": r["url"], "ua": UA_CHROME, "scraper": scraper,
                 "default_category": r.get("default_category"), "_discovered": True}
        kwargs = {k: v for k, v in (r.get("kwargs") or {}).items() if k in _DISCOVERED_KWARGS}
        if kwargs:
            entry["kwargs"] = kwargs
        out.append(entry)
    return out


# Venues whose whole schedule is a TicketWeb venue page (found by scripts/discover_venues.py)
_ALL_VENUES += [
    {"name": "Iridium (TicketWeb)", "url": "https://www.ticketweb.com/venue/iridium-new-york-ny/10153", "ua": UA_CHROME,
     "scraper": scrape_ticketweb_venue, "default_category": "music"},
    {"name": "Berlin (TicketWeb)", "url": "https://www.ticketweb.com/venue/berlin-new-york-ny/435925", "ua": UA_CHROME,
     "scraper": scrape_ticketweb_venue, "default_category": "music"},
]
_ALL_VENUES += [v for v in load_discovered_sources() if v["name"].lower() not in _existing_source_names]

VENUES = [v for v in _ALL_VENUES if not _is_eventbrite_search(v)
          and (not v.get("requires_env") or os.environ.get(v["requires_env"]))]

_NON_VENUE_CALENDAR_HOSTS = (
    "donyc.com", "allevents.in", "eventbrite.", "ticketmaster.com", "seatgeek.com",
    "meetup.com", "ra.co", "dice.fm", "songkick.com", "feverup.com", "lu.ma", "luma.com",
    "partiful.com", "nycgovparks.org", "data.cityofnewyork.us", "google.com", "danceus.org",
    "salsavida.com", "newyorktheatreguide.com", "broadway.com", "playbill.com",
    "theskint.com", "secretnyc.co", "viewcy.com", "aftontickets.com",
)
# Scraper URLs that are data feeds (APIs, JSON, iCal), not pages a person can read
_FEED_URL_RE = re.compile(
    r"/api/|/api\.|[./]api[.-]|awsapi\.|/feeds?/|/json/|[?&]format=json|\.ics\b|\.json\b|\.xml\b|"
    r"/rss\b|calendar\.ashx|[?&](?:key|api_key|token)=",
    re.I,
)
_VENUE_SUFFIX_RE = re.compile(
    r"\s+(?:nyc|new york|new york city|manhattan|brooklyn|queens|bronx|staten island|"
    r"harlem|bushwick|williamsburg|greenpoint|astoria|gowanus|park slope|east village|"
    r"west village|greenwich village|lower east side|les|midtown|downtown|uptown)\s*$",
    re.I,
)
_KNOWN_VENUE_CALENDARS = {}


def _norm_venue_calendar_key(name):
    s = re.sub(r"\([^)]*\)", " ", (name or "").lower())
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    s = re.sub(r"^the\s+", "", s)
    return s


def _build_known_venue_calendars():
    if _KNOWN_VENUE_CALENDARS:
        return _KNOWN_VENUE_CALENDARS
    for v in VENUES:
        url = (v.get("url") or "").strip()
        if not url.startswith("http") or any(h in url.lower() for h in _NON_VENUE_CALENDAR_HOSTS) \
                or _FEED_URL_RE.search(url):
            continue
        if "/wp-json/" in url:
            url = url.split("/wp-json/")[0] + "/events/"
        candidates = [v.get("name") or "", (v.get("kwargs") or {}).get("venue") or ""]
        for raw in candidates:
            base = _norm_venue_calendar_key(raw)
            if not base or len(base) < 3:
                continue
            _KNOWN_VENUE_CALENDARS.setdefault(base, url)
            stripped = _VENUE_SUFFIX_RE.sub("", base).strip()
            if stripped and len(stripped) >= 4:
                _KNOWN_VENUE_CALENDARS.setdefault(stripped, url)
    return _KNOWN_VENUE_CALENDARS


def known_venue_calendar(venue_name):
    """Return the official calendar URL of a venue we already scrape directly, or None."""
    if not venue_name:
        return None
    table = _build_known_venue_calendars()
    base = _norm_venue_calendar_key(venue_name)
    if not base:
        return None
    if base in table:
        return table[base]
    stripped = _VENUE_SUFFIX_RE.sub("", base).strip()
    return table.get(stripped) if stripped else None


# Static "useful links" — venues & discount programs worth linking
STATIC_LINKS = [
    ("theater", "TodayTix NYC Broadway & Off-Broadway", "https://www.todaytix.com/nyc"),
    ("theater", "Broadway Direct Digital Lotteries", "https://lottery.broadwaydirect.com/"),
    ("theater", "Lucky Seat Broadway Lotteries ($39–$49)", "https://www.luckyseat.com/"),
    ("theater", "TKTS Discount Booths (Times Square & Lincoln Center)", "https://www.tdf.org/tkts"),
    ("art",     "NYC Culture Pass (Free Museums with Library Card)", "https://www.culturepass.nyc/"),
    ("outdoors","NYC Parks Free Events Directory", "https://www.nycgovparks.org/events"),
    ("outdoors","Meetup NYC Hiking & Trail Groups", "https://www.meetup.com/find/?keywords=hiking&location=us--ny--New%20York&source=EVENTS"),
    ("gaming",  "Meetup NYC Board Games & Tabletop", "https://www.meetup.com/find/?keywords=board%20games&location=us--ny--New%20York&source=EVENTS"),
    ("dance",   "Meetup NYC Salsa & Social Dance Groups", "https://www.meetup.com/find/?keywords=salsa%20dancing&location=us--ny--New%20York&source=EVENTS"),
    ("comedy",  "Comedy Cellar Nightly Lineups", "https://www.comedycellar.com/new-york-line-up/"),
    ("comedy",  "The Stand NYC Live Lineups & Dinners", "https://thestandnyc.com/shows"),
    ("comedy",  "Gotham Comedy Club Lineups & Headliners", "https://www.gothamcomedyclub.com/"),
    ("comedy",  "EastVille Comedy Club Lineups (Brooklyn)", "https://www.eastvillecomedy.com/"),
    ("comedy",  "Broadway Comedy Club Lineups (Times Square)", "https://broadwaycomedyclub.com/"),
    ("art",     "The Metropolitan Museum of Art (The Met)", "https://www.metmuseum.org/events"),
    ("art",     "Museum of Modern Art (MoMA)", "https://www.moma.org/calendar/events"),
    ("art",     "Whitney Museum of American Art", "https://whitney.org/events"),
    ("art",     "Brooklyn Museum First Saturdays & Programs", "https://www.brooklynmuseum.org/programs"),
    ("music",   "Lincoln Center Events & Free Series", "https://www.lincolncenter.org/series/lincoln-center-presents"),
    ("music",   "Carnegie Hall Season Calendar", "https://www.carnegiehall.org/Events"),
    ("music",   "Central Park SummerStage", "https://cityparksfoundation.org/summerstage/"),
    ("music",   "BRIC Celebrate Brooklyn! Festival", "https://bricartsmedia.org/celebrate-brooklyn/"),
    ("music",   "Village Vanguard (West Village Jazz)", "https://villagevanguard.com/"),
    ("music",   "Dizzy's Club Jazz at Lincoln Center", "https://jazz.org/dizzys/"),
    ("film",    "Film Forum (West Village Independent Cinema)", "https://filmforum.org/"),
    ("theater", "BAM (Brooklyn Academy of Music)", "https://www.bam.org/"),
    ("books",   "New York Public Library (NYPL) Events", "https://www.nypl.org/events"),
    ("books",   "Brooklyn Public Library (BPL) Events", "https://www.bklynlibrary.org/calendar"),
    ("gaming",  "start.gg (NYC Super Smash Bros Tournaments)", "https://www.start.gg/"),
    ("dance",   "Gonzalez y Gonzalez (Live Salsa & Latin Socials)", "https://www.gygnyc.com/"),
    ("dance",   "Taj Lounge (Monday Night Salsa & Bachata Social)", "https://www.ooonewyork.com/"),
    ("dance",   "Club Cache (Thursday & Saturday Salsa Socials)", "https://www.instagram.com/clubcachenyc/"),
    ("dance",   "Iguana NYC (Latin Dance & Salsa Lounge)", "https://www.iguananewyork.com/"),
    ("dance",   "Cucala Dance Company (East Village Salsa Classes)", "https://www.cucaladance.com/"),
    ("dance",   "Salsa Salsa Dance Studios (Brooklyn Latin Dance)", "https://www.instagram.com/salsasalsanyc/"),
    ("dance",   "Hudson River Park Sunset Salsa (Pier 45 & Pier 76)", "https://hudsonriverpark.org/event-series/dance-in-hrpk/"),
    ("dance",   "Washington Square Park Garibaldi Plaza Salsa Social", "https://www.nycgovparks.org/events/dance"),
    ("dance",   "Bryant Park Dance Party (Outdoor Salsa & Latin)", "https://bryantpark.org/activities/dance-party"),
    ("dance",   "Pa' La Calle NYC (Bella Abzug Park Hudson Yards Salsa)", "https://www.somoslatindance.com/palacallenyc"),
    ("dance",   "Salsa Salsa Outdoor Series (Vanderbilt Open Streets & Abolitionist Place)", "https://www.instagram.com/salsasalsanyc/"),
    ("dance",   "Hunters Point South Park Waterfront Salsa", "https://www.hunterspointparks.org/"),
    ("dance",   "Domino Park Waterfront Salsa & Latin Nights", "https://www.dominopark.com/"),
    ("dance",   "The Back Room (Monday Night Live Jazz & Swing)", "https://www.backroomnyc.com/"),
    ("dance",   "This Week in Swing NYC (Weekly Lindy Hop & Blues Calendar)", "https://thisweekinswingnyc.com/"),
    ("dance",   "Frim Fram Jam / YSBD (Thursday Weekly Swing Dance)", "http://www.frimframjam.com/"),
    ("dance",   "Midtown Swings at Danznik Studios (Tuesday Lindy Hop)", "https://midtownswings.com/"),
    ("dance",   "Swing Remix (Upper West Side Live Big Bands)", "https://swingremix.com/"),
    ("dance",   "Blues Dance New York (Hungarian House Blues)", "https://www.bluesdancenewyork.com/"),
    ("dance",   "Harlem Swing Dance Society", "http://www.theharlemswingdancesociety.org/"),
    ("dance",   "Prohibition Productions (Gotham Jazz & The Salon)", "https://prohibitionproductions.com/"),
    ("dance",   "The Keep Bushwick (Positively Swingin' Wednesdays)", "https://thisweekinswingnyc.com/"),
    ("dance",   "The Last Word Astoria (Astoria Swing Dance)", "https://thisweekinswingnyc.com/"),
    ("theater", "3 Dollar Bill (Bushwick Queer & Drag Hall)", "https://www.3dollarbillbk.com/"),
    ("gaming",  "Trivia A.D. (NYC Bar Pop Culture Trivia Nights)", "https://triviaad.com/"),
    ("clubbing","Somewhere Nowhere NYC (Chelsea Rooftop Club & Lounge)", "https://somewherenowherenyc.com/"),
    ("clubbing","The DL (LES Multi-Level Rooftop Club)", "https://thedl-nyc.com/"),
    ("clubbing","Harbor NYC (Hell's Kitchen Rooftop Nightclub)", "https://harbornewyorkcity.com/"),
    ("clubbing","Superior Ingredients (Williamsburg Roof & Room)", "https://si-bk.com/"),
    ("clubbing","Bossa Nova Civic Club (Bushwick Underground Techno)", "https://www.instagram.com/bossanovacivicclub/"),
]

DEAL_LINKS = [
    ("TodayTix NYC (Broadway & Off-Bway discounts)", "https://www.todaytix.com/nyc"),
    ("Broadway Direct Lotteries (Hamilton, Wicked, Lion King)", "https://lottery.broadwaydirect.com/"),
    ("Lucky Seat Broadway Lotteries ($39–$49)", "https://www.luckyseat.com/"),
    ("NYC Culture Pass (Free museums for NY library cardholders)", "https://www.culturepass.nyc/"),
]

# --- Cache & Scraper Aggregator ---
_last_known_good = {}
_cache = {"ts": 0, "data": None}


def _init_warm_cache():
    """Warm last-known-good map and disk venue cache from events.json on disk if available."""
    json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")
    if not os.path.exists(json_path):
        return

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        venues = payload.get("venues") if isinstance(payload, dict) else payload
        generated_at = payload.get("generated_at") if isinstance(payload, dict) else None

        file_ts = os.path.getmtime(json_path)
        if generated_at:
            try:
                dt = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
                file_ts = dt.timestamp()
            except Exception:
                pass

        if venues and isinstance(venues, list):
            for v in venues:
                vname = v.get("venue")
                evs = v.get("events")
                if vname and evs is not None:
                    valid_evs = [e for e in evs if not is_placeholder_or_closed_event(e.get("name"))]
                    _last_known_good[vname] = valid_evs
                    # If venue cache does not exist on disk, seed it with events and timestamp from events.json
                    cpath = _venue_cache_path(vname)
                    if not os.path.exists(cpath):
                        try:
                            with open(cpath, "w", encoding="utf-8") as cf:
                                json.dump({
                                    "ts": file_ts,
                                    "venue": vname,
                                    "duration": v.get("duration", 0.0),
                                    "events": valid_evs
                                }, cf, ensure_ascii=False)
                        except Exception:
                            pass
    except Exception:
        pass


_init_warm_cache()


_ONLINE_TITLE_RE = re.compile(
    r"\bonline\b|\bvirtual\b(?!\s+reality)|\bwebinar\b|\blive\s*stream|\b(?:on|via|over)\s+zoom\b|\bzoom\s+(?:meeting|call|session|meetup|class(?:es)?|workshop|dance(?:\s+class(?:es)?)?)\b", re.I)
_VIRTUAL_VENUES = {"online", "online event", "virtual", "zoom", "virtual event", "livestream", "online only"}


_SOLD_OUT_PREFIX_RE = re.compile(r"^\s*[\[(*]{0,3}\s*sold[\s-]*out\s*[\])*!]{0,3}\s*[:\-–—|]?\s*", re.I)
# At the end: after a separator or in brackets, or in capitals. "Women Sold Out" says one side of a
# singles night is full, so a plain title-case ending stays.
_SOLD_OUT_BARE_RE = re.compile(r"\s+SOLD[\s-]*OUT!*\s*$")


# A feed that lost its non-ASCII characters on the way in turns each one into "?" runs:
# "Schubert???s Great Symphony" (curly apostrophe), "Rave Jesus ??? Rave Revival" (dash),
# "December ?????? Edition" (an emoji: four or more).
_MOJIBAKE_APOS_RE = re.compile(r"(?<=\w)\?{2,3}(?=(?:s|t|re|ll|ve|d|m)\b)")
_MOJIBAKE_SPACED_RE = re.compile(r"\s\?{3}(?=\s)")


def _repair_mojibake(name):
    """"Schubert???s" -> "Schubert’s", "A ??? B" -> "A – B", a mid-title run of 4+ "?" (a lost
    emoji) is dropped. Titles that end in a genuine "???" ("Who Did It???") keep it."""
    if "??" not in name:
        return name
    fixed = _MOJIBAKE_APOS_RE.sub("\u2019", name)
    fixed = _MOJIBAKE_SPACED_RE.sub(" \u2013", fixed)
    fixed = re.sub(r"\s*\?{4,}(?=\s+\w)", "", fixed)
    return re.sub(r"\s{2,}", " ", fixed).strip()


def _tidy_sold_out(e, name):
    """"[SOLD OUT] Show" -> "Show" with the event flagged sold out, so a sold-out early show and its
    late show read as two times of one event."""
    m = _SOLD_OUT_PREFIX_RE.match(name)
    tidied = name[m.end():].strip() if m else ""
    if not tidied:
        m = re.search(r"\s*[\[(*:\-–—|]+\s*sold[\s-]*out\s*[\])*!]*\s*$", name, re.I) or _SOLD_OUT_BARE_RE.search(name)
        tidied = name[:m.start()].strip() if m else ""
    if not tidied:
        return name
    e["sold_out"] = True
    return tidied


_BOAT_CRUISE_RE = re.compile(
    r"(?i)\b(?:booze\s+cruise|boat\s+party|party\s+cruise|yacht\s+party|sunset\s+party\s+cruise|"
    r"midnight\s+(?:yacht|boat)\s+party|latin\s+boat\s+party|hip[- ]hop\s+(?:boat|yacht)\s+party|"
    r"(?:prosecco|aperol\s+spritz|sightseeing|dinner|brunch|holiday\s+cocoa|cocoa|sunset|statue\s+&\s+skyline)\s+(?:and\s+\w+\s+)?cruise|"
    r"sunset\s+cruise\s+on\s+yacht|boat\s+tours?|(?:holiday|jazz|christmas|carols)\s+cruise|"
    r"iboatnyc|iclubnyc)\b"
)
_SPECIAL_MOVIE_RE = re.compile(r"(?i)\b(q&a|premiere|festival|35mm|70mm|director|discussion|talkback|sneak|preview|party)\b")
_DANCE_CLASS_ONLY_RE = re.compile(
    r"(?i)\b(level\s*\d|fundamentals?|foundations?|beginners?|intermediate|int/adv|advanced|technique|pointe|"
    r"ballet|choreo|choreography|course|workshop|intensive|(?<!world )class(?:es)?|lessons?|drop[- ]in|"
    r"training|all levels|ages?\s*\d|fitness|cardio|aerobics|bootcamp|zumba)\b"
)
_DANCE_SOCIAL_RE = re.compile(
    r"(?i)\b(social|socials|party|parties|parrty|milonga|practica|práctica|practice|salon|dance\s+night|festival|"
    r"showcase|performance|jam|battle|sessions?|ball|gala|concert|live music|band|dj)\b"
)
# "Tango Tuesdays", "Bachata Fridays at Solas": a weekly night out, unless the title says class.
_DANCE_WEEKLY_NIGHT_RE = re.compile(r"(?i)\b(?:mon|tues|wednes|thurs|fri|satur|sun)days\b")
# Sources that are class directories: their listings are classes unless the title says social.
_DANCE_CLASS_DIRECTORIES = ("danceus",)
_EARLY_NYE_PROMO_RE = re.compile(r"(?i)\b(?:nye|new year'?s eve)\b.*\b(?:open bar|ball drop|countdown|\$\d+)\b")


def is_early_nye_promo(name, raw_date):
    if not name or not raw_date or not _EARLY_NYE_PROMO_RE.search(name):
        return False
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(raw_date))
    if not m:
        return False
    mon, day = int(m.group(2)), int(m.group(3))
    return mon < 12 or (mon == 12 and day < 20)


def is_dropin_dance_class(name, cat=None, source=""):
    """A dance class or dance-fitness session with no social dancing (filed under Dance
    Classes, which is hidden by default). Class + social ("Lesson & Social", "Classes &
    Practice") stays in Dance."""
    if not name:
        return False
    directory = any(d in (source or "").lower() for d in _DANCE_CLASS_DIRECTORIES)
    if cat == "family" or (cat != "dance" and not directory):  # kids' classes stay in Kids & Family
        return False
    if _DANCE_SOCIAL_RE.search(name):
        return False
    if _DANCE_CLASS_ONLY_RE.search(name):
        return True
    return directory and not _DANCE_WEEKLY_NIGHT_RE.search(name)


def _clean_scraped_events(events):
    """Normalize one source's events: unescape HTML entities in titles ("Rock &amp; Roll"),
    repair glued-together URLs, drop virtual/online events and placeholders, and collapse
    exact repeats (same title and start time) that a source lists twice."""
    out = []
    seen = set()
    for e in events or []:
        name = html.unescape(e.get("name") or "").strip()
        if not name or is_placeholder_or_closed_event(name):
            continue
        if is_early_nye_promo(name, e.get("date")):
            continue
        name = _tidy_sold_out(e, _repair_mojibake(name))
        e["name"] = name
        v_low = (e.get("venue") or "").strip().lower()
        n_low = name.lower()
        if v_low in _VIRTUAL_VENUES or "(virtual)" in v_low or n_low.startswith(("virtual -", "virtual:", "online -", "online:", "[virtual]", "[online]")):
            continue
        # "NYC Online Speed Dating", "AfroDance Online Experience" — but keep hybrid
        # listings like "Writing Workshop (In-Person & Online)".
        if _ONLINE_TITLE_RE.search(n_low) and not re.search(r"in[- ]person|hybrid|\birl\b", n_low):
            continue
        # Drop normal multiplex / Meetup "Film - <Movie>" showings unless marked special. Chain
        # showtimes from SerpApi are film_only (they go to /film/, not the calendar), so they stay.
        if (n_low.startswith("film - ") or v_low.startswith(("amc ", "regal ", "cinemark "))) \
                and not _SPECIAL_MOVIE_RE.search(n_low) and not e.get("film_only"):
            continue
        if _BOAT_CRUISE_RE.search(f"{n_low} {v_low} {(e.get('_source_venue') or '').lower()}"):
            e["category"] = "cruises"
        elif is_dropin_dance_class(name, e.get("category"), e.get("_source_venue") or ""):
            e["category"] = "dance class"
        if e.get("url"):
            e["url"] = fix_doubled_url(e["url"])
        key = (n_low, e.get("date") or "")
        if e.get("film_only"):  # the same film at two cinemas can share a first showtime
            key += (v_low,)
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


# Per-host concurrency caps for the 24-worker scrape. Bursting ~220 Eventbrite pages at once
# gets challenge pages back, which used to silently fall back to stale cached events.
# Order matters: _host_key returns the first match, so the API key precedes "eventbrite.".
_HOST_LIMITS = {EVENTBRITE_API_HOST: 1, "eventbrite.": 2, "meetup.com": 6, "donyc.com": 6}
_HOST_SEMAPHORES = {k: threading.BoundedSemaphore(n) for k, n in _HOST_LIMITS.items()}


# Per-host circuit breaker: once a host fails this many times in a row during one run, its
# remaining sources fail fast (and serve their cached data) instead of each waiting out
# timeouts and retries while holding scarce per-host slots.
HOST_FAILURE_LIMIT = 6
# Back off Eventbrite after two straight failures: if it starts refusing us, the rest of
# the run serves cache rather than keep knocking.
_HOST_FAILURE_LIMITS = {EVENTBRITE_API_HOST: 2, "eventbrite.": 2}
_host_failures = {}
_host_failures_lock = threading.Lock()


def _host_key(url):
    for key in _HOST_SEMAPHORES:
        if key in (url or ""):
            return key
    return None


def _reset_host_breakers():
    with _host_failures_lock:
        _host_failures.clear()


def _run_scraper(v):
    key = _host_key(v.get("url"))
    if key is None:
        return v["scraper"](v["url"], v["ua"], **v.get("kwargs", {}))
    host = _host_of(v.get("url"))
    if host in HOST_GATE.refused:
        raise SiteRefused(f"{host} refused us earlier this run ({HOST_GATE.refused[host]})")
    with _HOST_SEMAPHORES[key]:
        if host in HOST_GATE.refused:
            raise SiteRefused(f"{host} refused us earlier this run ({HOST_GATE.refused[host]})")
        with _host_failures_lock:
            limit = _HOST_FAILURE_LIMITS.get(key, HOST_FAILURE_LIMIT)
            tripped = _host_failures.get(key, 0) >= limit
        if tripped:
            raise RuntimeError(f"skipped: {key} failed {limit}+ times in a row this run")
        try:
            result = v["scraper"](v["url"], v["ua"], **v.get("kwargs", {}))
        except SiteRefused:
            raise
        except Exception:
            with _host_failures_lock:
                _host_failures[key] = _host_failures.get(key, 0) + 1
            raise
        with _host_failures_lock:
            _host_failures[key] = 0
        return result


def _serve_cache(v, max_age):
    cached = _load_venue_cache(v["name"], max_age=max_age, src=_source_fingerprint(v))
    if not cached or cached.get("events") is None:
        return None
    events = [e for e in _clean_scraped_events(cached["events"]) if _is_within_horizon(e, max_days=HORIZON_DAYS) and not is_closed_show(e.get("name"))]
    return {
        "venue": v["name"],
        "url": v["url"],
        "events": events,
        "error": None,
        "duration": cached.get("duration", 0.0),
        "cached": True,
    }


def _eventbrite_attempts_path():
    return os.path.join(CACHE_DIR, "_eventbrite_attempts.json")


def _rotation_attempts_path(host_key):
    if host_key == "eventbrite.":
        return _eventbrite_attempts_path()
    return os.path.join(CACHE_DIR, f"_{re.sub(r'[^a-z0-9]+', '_', host_key).strip('_')}_attempts.json")


def _pick_rotation_refreshes(venues, host_key, limit, ttl, force=False, now=None):
    """Choose which sources on a throttling host may fetch live this run, and record the attempt
    so a source that keeps failing goes to the back of the line instead of being retried (and
    re-triggering the host's rate limit) on every run. Uncached sources go first, then the
    stalest; sources fresher than `ttl` are not due."""
    now = now or time.time()
    path = _rotation_attempts_path(host_key)
    try:
        with open(path, "r", encoding="utf-8") as f:
            attempts = json.load(f)
    except Exception:
        attempts = {}
    due = []
    for v in venues:
        if _host_key(v.get("url")) != host_key:
            continue
        name = v["name"]
        cached = _load_venue_cache(name, max_age=None)
        cache_ts = cached.get("ts", 0) if cached else 0
        if not force and cached and now - cache_ts <= ttl:
            continue
        last = max(cache_ts, attempts.get(name, 0))
        due.append((cached is not None, last, name))
    due.sort()
    picked = {name for _, _, name in (due if limit is None else due[:limit])}
    for name in picked:
        attempts[name] = now
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(attempts, f)
    except Exception:
        pass
    return picked


def _pick_eventbrite_refreshes(venues, force=False, limit=EVENTBRITE_PER_RUN, now=None):
    return _pick_rotation_refreshes(venues, "eventbrite.", limit, EVENTBRITE_TTL, force=force, now=now)


# Hosts that throttle CI: their due sources (stalest first, at most `limit` per run, or all
# when it is None) fetch on that host's lane; the rest serve their last good copy.
_ROTATED_HOSTS = {
    EVENTBRITE_API_HOST: (lambda: EVENTBRITE_API_PER_RUN, lambda: EVENTBRITE_TTL),
    "eventbrite.": (lambda: EVENTBRITE_PER_RUN, lambda: EVENTBRITE_TTL),
    "meetup.com": (lambda: MEETUP_PER_RUN, lambda: MEETUP_TTL),
}


def _scrape_one(v, force=False, allow_live=True):
    vname = v["name"]
    ttl = _get_venue_ttl(vname, v=v)
    src = _source_fingerprint(v)
    code = _source_code(v)

    if not allow_live:
        # Rate-limited host and not this source's turn: keep its last good copy, any age.
        served = _serve_cache(v, max_age=None)
        if served is not None:
            return served
        return {"venue": vname, "url": v["url"], "events": [], "error": None, "duration": 0.0, "cached": True}

    # 1. Check if cached data exists and is within TTL
    if not force:
        cached = _load_venue_cache(vname, max_age=ttl, src=src, code=code)
        if cached and cached.get("events") is not None:
            events = [e for e in _clean_scraped_events(cached["events"]) if _is_within_horizon(e, max_days=HORIZON_DAYS) and not is_closed_show(e.get("name"))]
            return {
                "venue": vname,
                "url": v["url"],
                "events": events,
                "error": None,
                "duration": cached.get("duration", 0.0),
                "cached": True,
            }

    # 2. Scrape live from external endpoint
    t0 = time.time()
    try:
        events = _clean_scraped_events(_run_scraper(v))
        for e in events:
            if not e.get("venue"):
                e["venue"] = vname
            existing_cat = e.get("category")
            default_cat = v.get("default_category") or "community"
            if v.get("topic_terms"):
                # Keyword searches are fuzzy (an "outdoor adventure" search returns rooftop
                # parties): the search's category only applies when the title is on-topic.
                title = (e.get("name") or "").lower()
                on_topic = any(re.search(r"\b" + re.escape(t), title) for t in v["topic_terms"])
                default_cat = default_cat if on_topic else "community"
                existing_cat = None
            if not existing_cat or existing_cat == "other":
                e["category"] = guess_category(e.get("name"), default_cat, venue=e.get("venue"))
            else:
                e["category"] = guess_category(e.get("name"), existing_cat, venue=e.get("venue"))
            e["category"] = keep_music_venue_category(e["category"], default_cat, e.get("description"))

        dur = round(time.time() - t0, 2)

        # The site refused us partway (403/429): keep what we had rather than saving a short list.
        if _host_of(v["url"]) in HOST_GATE.refused:
            stale_cache = _load_venue_cache(vname, max_age=None, src=src)
            old = (stale_cache.get("events") if stale_cache else None) or _last_known_good.get(vname, [])
            have = {((e.get("name") or "").lower(), e.get("date")) for e in events}
            old = [e for e in old if ((e.get("name") or "").lower(), e.get("date")) not in have
                   and not is_placeholder_or_closed_event(e.get("name"))]
            if old:
                return {
                    "venue": vname,
                    "url": v["url"],
                    "events": [e for e in events + old if _is_within_horizon(e, max_days=HORIZON_DAYS)],
                    "error": None,
                    "fallback": True,
                    "duration": dur,
                    "cached": True,
                }

        if events:
            _last_known_good[vname] = events
            _save_venue_cache(vname, events, duration=dur, src=src, code=code)
        else:
            # Scraper returned 0 events: preserve previous cached events if available
            stale_cache = _load_venue_cache(vname, max_age=None, src=src)
            prev = (stale_cache.get("events") if stale_cache else None) or _last_known_good.get(vname, [])
            prev_evs = [e for e in prev if not is_placeholder_or_closed_event(e.get("name")) and _is_within_horizon(e, max_days=HORIZON_DAYS)]
            if prev_evs:
                events = prev_evs
            # else: leave the cache alone. Saving an empty result would lock in a transient
            # failure (blocked page, timeout swallowed by the scraper) for the whole TTL.

        # Filter events to rolling horizon window
        events = [e for e in events if _is_within_horizon(e, max_days=HORIZON_DAYS)]
        return {
            "venue": vname,
            "url": v["url"],
            "events": events,
            "error": None,
            "duration": dur,
            "cached": False,
        }
    except Exception as exc:
        # Error resilience: fall back to existing cache or last known good if network/Cloudflare fails
        stale_cache = _load_venue_cache(vname, max_age=None, src=src)
        prev = (stale_cache.get("events") if stale_cache else None) or _last_known_good.get(vname, [])
        if prev:
            events = [e for e in prev if _is_within_horizon(e, max_days=HORIZON_DAYS) and not is_placeholder_or_closed_event(e.get("name"))]
            refused = isinstance(exc, SiteRefused)
            return {
                "venue": vname,
                "url": v["url"],
                "events": events,
                "error": None if refused else f"{exc} (serving stale cache)",
                "fallback": refused,
                "duration": round(time.time() - t0, 2),
                "cached": True,
            }
        return {
            "venue": vname,
            "url": v["url"],
            "events": [],
            "error": str(exc),
            "duration": round(time.time() - t0, 2),
            "cached": False,
        }


def _desk_results(desk):
    """Source results for the Notion desk's Seasonal Displays and approved Event Suggestions."""
    out = []
    for kw in notion_desk.display_kwargs(desk):
        kw = dict(kw)
        url = kw.pop("url")
        out.append({"venue": f"Seasonal display: {kw['name']}", "url": url, "error": None,
                    "events": scrape_holiday_display(url, UA_CHROME, **kw)})
    events = []
    for e in notion_desk.suggestion_events(desk):
        if is_placeholder_or_closed_event(e["name"]):
            continue
        e["category"] = e.get("category") or guess_category(e["name"], "community", venue=e["venue"])
        events.append(e)
    if events:
        out.append({"venue": "Reader Suggestions", "url": "", "events": events, "error": None})
    return out


def _load_community_events():
    """Load community-submitted events from community_events.json."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "community_events.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list) or not data:
            return []

        events = []
        for e in data:
            if not e.get("name") or not e.get("venue"):
                continue
            name = str(e["name"]).strip()
            if is_placeholder_or_closed_event(name):
                continue
            venue = str(e["venue"]).strip()
            cat = e.get("category") or guess_category(name, "community", venue=venue)
            events.append({
                "name": name,
                "date": e.get("date"),
                "url": e.get("url") or "",
                "venue": venue,
                "price": e.get("price"),
                "category": cat,
                "_is_community": True,
                "_source_venue": "Community Submission",
                "address": e.get("address") or "",
            })
        if not events:
            return []
        return [{"venue": "Community Submissions", "url": "", "events": events, "error": None}]
    except Exception as err:
        print(f"Warning: could not load community events: {err}")
        return []


# Hosts whose live fetches run on their own small thread pool, each thread pausing between
# sources, alongside the main pool: {host: (threads, lambda: gap_seconds)}. Waiting on a
# narrow semaphore inside the main pool instead would park its workers behind it.
_LANES = {
    EVENTBRITE_API_HOST: (1, lambda: EVENTBRITE_API_GAP),
    "eventbrite.": (1, lambda: EVENTBRITE_SEARCH_GAP),
    "meetup.com": (MEETUP_LANE_THREADS, lambda: MEETUP_GAP),
}


def _run_with_lanes(venues, worker, live, workers=24):
    lane_idx = {host: [] for host in _LANES}
    pool_idx = []
    for i, v in enumerate(venues):
        host = _host_key(v.get("url"))
        if host in _LANES and v["name"] in live.get(host, ()):
            lane_idx[host].append(i)
        else:
            pool_idx.append(i)

    # Drain each rotated lane stalest-first (uncached first, then oldest cache) so the tail of a
    # large list like Eventbrite organizers isn't starved if the host stops answering partway.
    for host, idxs in lane_idx.items():
        if len(idxs) > 1:
            def _staleness(idx):
                cached = _load_venue_cache(venues[idx]["name"], max_age=None)
                return (cached is not None, cached.get("ts", 0) if cached else 0, idx)
            idxs.sort(key=_staleness)

    results = [None] * len(venues)

    def _lane(host, idxs, threads):
        gap = _LANES[host][1]
        queue = list(idxs)
        lock = threading.Lock()

        def _drain():
            first = True
            while True:
                with lock:
                    if not queue:
                        return
                    i = queue.pop(0)
                if not first:
                    time.sleep(gap())
                first = False
                results[i] = worker(venues[i])

        with ThreadPoolExecutor(max_workers=threads) as lane_ex:
            for f in [lane_ex.submit(_drain) for _ in range(min(threads, len(queue)) or 1)]:
                f.result()

    active = {h: idx for h, idx in lane_idx.items() if idx}
    with ThreadPoolExecutor(max_workers=max(1, len(active))) as lanes_ex, ThreadPoolExecutor(max_workers=workers) as ex:
        lane_futures = [lanes_ex.submit(_lane, h, idx, _LANES[h][0]) for h, idx in active.items()]
        for i, r in zip(pool_idx, ex.map(worker, [venues[i] for i in pool_idx])):
            results[i] = r
        for f in lane_futures:
            f.result()
    return results


GEOCODE_PER_RUN = 400   # new addresses looked up per run (each one is cached for good)
GEOCODE_GAP = 0.25      # seconds between GeoSearch requests

# --- Start times from the event's own page -------------------------------------------------
# Many venue listing pages give the date and no time (National Sawdust, 54 Below, BAM, the
# Joyce); the time is on each event's page. Without it a concert was shown at a placeholder noon.
DETAIL_TIMES_PATH = os.path.join(CACHE_DIR, "_detail_times.json")
DETAIL_TIMES_PER_RUN = 150
DETAIL_TIMES_TTL = 10 * 86400
DETAIL_TIMES_MISS_TTL = 2 * 86400
_DETAIL_CLOCK_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b\.?", re.I)
_NO_DETAIL_TIME_SOURCES = ("allevents", "meetup", "eventbrite: ", "donyc", "songkick", "seatgeek", "ticketmaster", "danceus")


def _clock_to_hm(m):
    hh = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return (hh, int(m.group(2) or 0)) if int(m.group(1)) <= 12 and int(m.group(2) or 0) < 60 else None


def start_time_from_page(page, day):
    """(hour, minute) an event starts on `day`, read from its own page, or None when the page
    doesn't say unambiguously. Structured data first (JSON-LD startDate, <time datetime>), for
    that day and with a clock time; then a clock time written right after the date ("Nov 18 at
    7:30 PM"). A day with several different times (film showtimes) is left unknown rather than
    guessed, and a lone clock time elsewhere on the page (opening hours) is not trusted."""
    page = page or ""
    stamps = re.findall(r'"startDate"\s*:\s*"([^"]+)"', page) + re.findall(r'<time[^>]*\bdatetime="([^"]+)"', page)
    found = set()
    for raw in stamps:
        m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*(Z|[+-]\d{2}:?\d{2})?", raw.strip())
        if not m:
            continue
        try:
            dt = datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:00")
            zone = m.group(4)
            if zone:
                zone = "+00:00" if zone == "Z" else (zone if ":" in zone else zone[:3] + ":" + zone[3:])
                dt = datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:00{zone}").astimezone(EASTERN)
        except ValueError:
            continue
        if dt.date() == day and (dt.hour, dt.minute) != (0, 0):
            found.add((dt.hour, dt.minute))
    if len(found) == 1:
        return found.pop()
    if found:
        return None  # several performances that day
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S | re.I)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))
    month, short = day.strftime("%B"), day.strftime("%b")
    date_res = [rf"\b{month}\s+{day.day}(?:st|nd|rd|th)?\b", rf"\b{short}\.?\s+{day.day}(?:st|nd|rd|th)?\b",
                rf"\b{day.day}\s+{month}\b", rf"\b0?{day.month}/0?{day.day}(?:/\d{{2,4}})?\b"]
    near = set()
    for dr in date_res:
        for m in re.finditer(dr, text, re.I):
            c = _DETAIL_CLOCK_RE.search(text, m.end(), m.end() + 60)
            hm = _clock_to_hm(c) if c else None
            if hm:
                near.add(hm)
    near.discard((0, 0))
    return near.pop() if len(near) == 1 else None


def _is_noon_at(e):
    """True when an event without an end time starts at exactly 12:00 PM New York time."""
    if e.get("end"):
        return False
    try:
        t = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(EASTERN)
    except (TypeError, ValueError):
        return False
    return (t.hour, t.minute) == (12, 0)


def is_noon_placeholder_feed(events):
    """True when nearly all of a feed's events start at noon. Card scrapers use noon as the
    placeholder for "no time given"; listings cached before they flagged it as time_unknown
    still carry a bare noon, so an unflagged feed that is 80%+ noon is treated as having no
    real times."""
    events = [e for e in events or [] if e.get("date")]
    if any(e.get("time_unknown") for e in events):
        return False  # the scraper already flags its placeholders, so an unflagged noon is real
    return len(events) >= 3 and sum(1 for e in events if _is_noon_at(e)) >= 0.8 * len(events)


def _fill_missing_times(results, ua=None, limit=None, path=None, fetch=None):
    """Give listings without a start time the one on their own page (see start_time_from_page).
    Soonest first within a per-run budget; answers, including "the page doesn't say", are cached.
    A listing whose time is still unknown keeps time_unknown, so the page shows no time for it
    instead of a made-up one."""
    ua = ua or UA_CHROME
    limit = DETAIL_TIMES_PER_RUN if limit is None else limit
    path = path or DETAIL_TIMES_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now, today = time.time(), datetime.now(EASTERN).date()
    todo = []
    for r in results:
        source = str(r.get("venue") or "").lower()
        if source.startswith(_NO_DETAIL_TIME_SOURCES):
            continue
        listing = (r.get("url") or "").rstrip("/")
        noon_feed = is_noon_placeholder_feed(r.get("events"))
        for e in r.get("events") or []:
            try:
                when = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(EASTERN)
            except (TypeError, ValueError):
                continue
            midnight = ((when.hour, when.minute) == (0, 0) and e.get("category") not in ("clubbing", "party")) \
                or (noon_feed and _is_noon_at(e))
            url = e.get("url") or ""
            if not (e.get("time_unknown") or midnight) or when.date() < today:
                continue
            if midnight:
                e["time_unknown"] = True
            if url.startswith("http") and url.rstrip("/") != listing:
                todo.append((when, url, e))
    todo.sort(key=lambda x: x[0])
    default_fetch = fetch is None
    fetch = fetch or (lambda url: fetch_text(url, headers={"User-Agent": ua})[1])
    to_fetch, seen_keys = [], set()
    for when, url, _e in todo:
        if len(to_fetch) >= limit:
            break
        key = f"{url}|{when.date().isoformat()}"
        if key in seen_keys:
            continue
        hit = cache.get(key)
        if hit and now - hit.get("ts", 0) <= (DETAIL_TIMES_TTL if hit.get("hm") else DETAIL_TIMES_MISS_TTL):
            continue
        seen_keys.add(key)
        to_fetch.append((key, url, when.date()))

    fetched = filled = 0
    refused = set()
    refused_lock = threading.Lock()

    def _get_time(item):
        key, url, day = item
        if _past_run_deadline():
            return key, None, False
        host = _host_of(url)
        with refused_lock:
            if host in refused:
                return key, None, False
        try:
            hm = start_time_from_page(fetch(url), day)
            return key, list(hm) if hm else None, True
        except SiteRefused:
            with refused_lock:
                refused.add(host)
            return key, None, False
        except Exception:
            return key, None, False

    workers = 8 if default_fetch and len(to_fetch) > 1 else 1
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            time_results = list(ex.map(_get_time, to_fetch))
    else:
        time_results = [_get_time(item) for item in to_fetch]
    for key, hm, ok in time_results:
        if ok:
            cache[key] = {"ts": now, "hm": hm}
            fetched += 1

    for when, url, e in todo:
        key = f"{url}|{when.date().isoformat()}"
        hit = cache.get(key)
        if hit and hit.get("hm"):
            hh, mm = hit["hm"]
            e["date"] = when.replace(hour=hh, minute=mm).astimezone(timezone.utc).isoformat()
            e.pop("time_unknown", None)
            filled += 1
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 3 * DETAIL_TIMES_TTL}, f)
    except OSError:
        pass
    print(f"Start times: {len(todo)} listings without one, {fetched} pages read, {filled} filled")
    return filled


def _apply_geocodes(results, limit=None, gap=None, cache_path=None):
    """Pin events that carry an NYC street address but no usable coordinates.

    Feeds that only know "New York, NY" send City Hall's coordinates; those are dropped first.
    Addresses go through NYC Planning's GeoSearch once and are remembered in
    geocode_cache.json (misses too), so a run only looks up addresses it hasn't seen."""
    import venues_geo
    cache_path = cache_path or nyc_geo.GEOCODE_CACHE_FILE
    cache = nyc_geo.load_geocode_cache(cache_path)
    wanted = []
    for res in results:
        for e in res.get("events") or []:
            if e.get("lat") is not None and (nyc_geo.is_placeholder(e.get("lat"), e.get("lng"))
                                             or nyc_geo.city_level_only(e.get("address"), e.get("venue"))
                                             or nyc_geo.pin_contradicts_address(e)):
                e["lat"] = e["lng"] = None  # the feed's pin is a guess or points at the wrong borough
            if e.get("lat") is not None and e.get("lng") is not None:
                continue
            v = (e.get("venue") or "").strip().lower()
            if v in venues_geo.VENUE_COORDINATES or re.sub(r"[^\w\s]", "", v).strip() in venues_geo.VENUE_COORDINATES:
                continue
            addr = nyc_geo.extract_address(f"{e.get('address') or ''} {e.get('venue') or ''}")
            if addr:
                wanted.append((e, addr))
    before = len(cache)
    looked_up = nyc_geo.geocode_missing([a for _, a in wanted], cache,
                                        limit=GEOCODE_PER_RUN if limit is None else limit,
                                        gap=GEOCODE_GAP if gap is None else gap, session=_SESSION)
    pinned = 0
    for e, addr in wanted:
        hit = cache.get(addr)
        if hit:
            e["lat"], e["lng"] = hit[0], hit[1]
            e["borough"] = hit[2]
            pinned += 1
    if len(cache) != before:
        try:
            nyc_geo.save_geocode_cache(cache, cache_path)
        except OSError:
            pass
    learned = _apply_learned_pins(results)
    print(f"geocode: {pinned} events pinned from addresses ({looked_up} new lookups, {len(cache)} cached); "
          f"{learned} from the same venue in other feeds")


_GENERIC_VENUE_KEYS = {"lobby", "rooftop", "main stage", "gallery", "auditorium", "online", "tbd", "tba", "secret location",
                       "multi use room", "main hall", "ballroom", "theater", "theatre", "studio", "the bar", "backyard",
                       "various locations", "location tbd", "private residence", "nyc park", "city park", "community center"}


def _venue_key(venue):
    v = nyc_geo._norm_name((venue or "").split("(")[0])
    v = re.sub(r"^the ", "", v)
    v = re.sub(r" (nyc|new york|new york city)$", "", v).strip()
    if v in _GENERIC_VENUE_KEYS:
        return None
    return v if len(v.split()) >= 2 else None  # one-word names ("Overlook") are too ambiguous


def _apply_learned_pins(results):
    """Copy a venue's pin to its unpinned events from other feeds: Ticketmaster knows where
    "Chelsea Piers" is even when DoNYC only says the name. A name is used only when the pins
    seen for it agree (80% within ~150 m)."""
    import venues_geo
    seen, unpinned = {}, []
    for res in results:
        for e in res.get("events") or []:
            key = _venue_key(e.get("venue"))
            if not key:
                continue
            probe = dict(e)
            probe["_source_venue"] = res.get("venue") or ""
            geo = venues_geo.resolve_event_geo(probe)
            if geo:
                seen.setdefault(key, []).append((geo["lat"], geo["lng"]))
            elif not nyc_geo.outside_nyc_text(f"{e.get('venue') or ''} {e.get('address') or ''}"):
                unpinned.append((key, e))
    table = {}
    for key, pts in seen.items():
        lat = sorted(p[0] for p in pts)[len(pts) // 2]
        lng = sorted(p[1] for p in pts)[len(pts) // 2]
        if sum(1 for a, b in pts if abs(a - lat) < 0.0015 and abs(b - lng) < 0.0015) >= 0.8 * len(pts):
            table[key] = (lat, lng)
    n = 0
    for key, e in unpinned:
        if key in table:
            named = venues_geo._named_borough(f"{e.get('venue') or ''} {e.get('address') or ''}".lower())
            if named and nyc_geo.borough_at(*table[key]) != named:
                continue  # "Central Library (Prospect Park)" is not Queens' Central Library
            e["lat"], e["lng"] = table[key]
            n += 1
    return n


RUN_FAILURES_PATH = os.path.join(CACHE_DIR, "run_failures.txt")


def _write_run_failures(failures, path=None):
    """Persist any non-fatal stage failures from a scrape run so CI can still publish partial
    results and then fail at the end of the workflow."""
    path = path or RUN_FAILURES_PATH
    try:
        if failures:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                for line in failures:
                    f.write(f"{line}\n")
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def get_all_events(force=False, soft_deadline_secs=None, failures_path=None):
    now = time.time()
    if not force and _cache["data"] and (now - _cache["ts"] < CACHE_SECONDS):
        return _cache["data"]

    if soft_deadline_secs is None:
        raw_budget = (os.environ.get("SCRAPE_SOFT_DEADLINE_SECS") or "").strip()
        try:
            soft_deadline_secs = float(raw_budget) if raw_budget else None
        except ValueError:
            soft_deadline_secs = None
    run_started = time.monotonic()
    deadline = (run_started + soft_deadline_secs) if soft_deadline_secs else None

    failures = []
    fail_lock = threading.Lock()

    def _record_failure(stage, msg):
        line = f"[{stage}] {msg}"
        print(f"RUN FAILURE {line}")
        with fail_lock:
            failures.append(line)

    def _run_pass(stage, fn, default=None):
        try:
            return fn()
        except Exception as exc:
            _record_failure(stage, f"{type(exc).__name__}: {exc}")
            return default

    _write_run_failures([], path=failures_path)
    _reset_host_breakers()
    HOST_GATE.reset()  # a site that refused us last run gets asked again, once
    live = {host: _pick_rotation_refreshes(VENUES, host, lim(), ttl(), force=force)
            for host, (lim, ttl) in _ROTATED_HOSTS.items()}

    def _worker(v):
        host = _host_key(v.get("url"))
        allow = host not in live or v["name"] in live[host]
        return _scrape_one(v, force=force, allow_live=allow)

    # The editor's desk in Notion (overrides, seasonal displays, approved suggestions). When it loads,
    # its Seasonal Displays replace the hand-kept scrape_holiday_display entries below.
    desk = _run_pass("notion_desk", notion_desk.load, default=None) or {"source": "none"}
    venues = VENUES
    if desk.get("source") != "none":
        venues = [v for v in VENUES if v["scraper"] is not scrape_holiday_display]
    print(f"notion desk: {desk.get('source')} ({len(desk.get('overrides') or [])} overrides, "
          f"{len(desk.get('displays') or [])} displays, {len(desk.get('suggestions') or [])} approved suggestions)")

    t_lanes = time.monotonic()
    results = _run_with_lanes(venues, _worker, live)
    print(f"Scraped {len(results)} sources in {time.monotonic() - t_lanes:.1f}s")

    # Add recurring events (expanded for 8 weeks / 56 days)
    results.extend(_run_pass("manual_recurring", lambda: _expand_manual_recurring(weeks=8), default=[]) or [])
    results.extend(_run_pass("community_events", _load_community_events, default=[]) or [])
    results.extend(_run_pass("notion_desk_events", lambda: _desk_results(desk), default=[]) or [])

    # Run independent enrichment tracks in parallel (they touch disjoint sources/hosts; HOST_GATE
    # still enforces per-host pacing). Track 3 appends newly discovered Eventbrite organizers to a
    # separate snapshot list so `results` isn't mutated concurrently.
    t_enrich = time.monotonic()
    discovered_snapshot = list(results)
    base_len = len(discovered_snapshot)

    def _track_leads():
        t0 = time.monotonic()
        _run_pass("donyc_details", lambda: _enrich_donyc_events(results))
        _run_pass("primary_pages", lambda: _enrich_from_primary_pages(results))
        _run_pass("missing_times", lambda: _fill_missing_times(results))
        print(f"Track leads (DoNYC + primary + start-times) finished in {time.monotonic() - t0:.1f}s")

    def _track_danceus():
        t0 = time.monotonic()
        _run_pass("danceus_times", lambda: _enrich_event_times(results))
        print(f"Track danceus finished in {time.monotonic() - t0:.1f}s")

    def _track_allevents():
        t0 = time.monotonic()
        _run_pass("allevents_links", lambda: _resolve_allevents_links(results))
        _run_pass("eventbrite_discovery", lambda: _discover_eventbrite_organizers(discovered_snapshot))
        print(f"Track allevents (+ EB discovery) finished in {time.monotonic() - t0:.1f}s")

    # Past the soft deadline each pass stops starting fetches and applies what it has (cached answers
    # included), so every track ends on its own and nothing edits `results` once we move on.
    global _RUN_DEADLINE
    _RUN_DEADLINE = deadline
    try:
        tracks = {"leads": _track_leads, "danceus": _track_danceus, "allevents": _track_allevents}
        with ThreadPoolExecutor(max_workers=len(tracks)) as ex:
            fut_to_name = {ex.submit(fn): name for name, fn in tracks.items()}
            for f, name in fut_to_name.items():
                try:
                    f.result()
                except Exception as exc:
                    _record_failure(f"track:{name}", f"{type(exc).__name__}: {exc}")
    finally:
        _RUN_DEADLINE = None
    if deadline is not None and time.monotonic() >= deadline:
        _record_failure("enrichment", f"hit the soft deadline ({int(soft_deadline_secs)}s); "
                                      "remaining page fetches left for the next run")
    results.extend(discovered_snapshot[base_len:])
    print(f"Enrichment tracks finished in {time.monotonic() - t_enrich:.1f}s")

    # Cheap or cache-backed: these run even past the deadline.
    _run_pass("allevents_overlap", lambda: _report_allevents_overlap(results))
    _run_pass("geocodes", lambda: _apply_geocodes(results))
    _run_pass("moved_events", lambda: _apply_moved_events(results))
    desk_hits = _run_pass("notion_overrides", lambda: notion_desk.apply_overrides(results, desk), default={}) or {}
    if desk_hits:
        print(f"notion desk: {len(desk_hits)} rules, {sum(desk_hits.values())} listings matched")
        if desk.get("source") == "notion":
            _run_pass("notion_overrides_report", lambda: notion_desk.report_matches(desk_hits))
    _run_pass("pin_audit", lambda: _report_pin_disagreements(results))

    weather = _run_pass("weather", fetch_nyc_weather, default=None)
    _run_pass("travel_notes", travel_notes.refresh)   # rain + weekend subway work for the hub pages
    luckyseat = _run_pass("luckyseat", fetch_luckyseat_nyc, default=[])

    _write_run_failures(failures, path=failures_path)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "venues": results,
        "weather": weather,
        "luckyseat": luckyseat,
    }
    _cache["ts"] = now
    _cache["data"] = payload
    return payload

