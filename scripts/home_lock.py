"""One home-network crawl per site at a time, across nyc_events and boston_events.

The scripts that must run from the Mac (Posh snapshots, Eventbrite discovery, OpenStreetMap
lookups) are polite one at a time, but two of them pointed at the same site from the same home IP
would double the request rate: NYC's and Boston's Posh jobs both catching up when the Mac wakes,
or a manual run landing on a scheduled one. Each script takes the lock for the site it crawls:

    with site_lock("posh"):
        ...crawl...

A second run against the same site waits until the first finishes; runs against different sites
go ahead in parallel. Locks are plain files in LOCK_DIR held with flock, so a crashed run releases
its lock when the process exits and nothing needs cleaning up.

This file is the only copy. boston_events/scripts/home_lock.py finds and loads it from an
nyc_events clone, so both repos share the same lock files.

Sites in use: posh, eventbrite, nominatim (OpenStreetMap geocoder, 1 request/s per IP),
overpass (OpenStreetMap Overpass API), sf_home_snapshot and home_snapshot (home_reader.py, by copy).
"""
import contextlib
import fcntl
import os
import re
import sys
import time
from datetime import datetime

LOCK_DIR = os.environ.get("HOME_CRAWL_LOCK_DIR") or os.path.expanduser(
    "~/Library/Application Support/home-crawl-locks")
DEFAULT_WAIT = 3 * 3600  # an Eventbrite discovery crawl takes ~90 minutes


class LockTimeout(RuntimeError):
    pass


def lock_path(site):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", site):
        raise ValueError(f"bad site name {site!r}")
    return os.path.join(LOCK_DIR, f"{site}.lock")


def _holder(fh):
    try:
        fh.seek(0)
        return fh.read().strip() or "another run"
    except OSError:
        return "another run"


@contextlib.contextmanager
def site_lock(site, wait=DEFAULT_WAIT, poll=15, log=None):
    """Hold the lock for `site` for the duration of the block. Waits up to `wait` seconds for a
    run already holding it (0 = don't wait), then raises LockTimeout."""
    log = log or (lambda msg: print(msg, file=sys.stderr, flush=True))
    os.makedirs(LOCK_DIR, exist_ok=True)
    fh = open(lock_path(site), "a+", encoding="utf-8")
    try:
        deadline = time.monotonic() + wait
        announced = False
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockTimeout(f"{site}: still held by {_holder(fh)}")
                if not announced:
                    log(f"Waiting for {site} lock (held by {_holder(fh)})...")
                    announced = True
                time.sleep(min(poll, max(deadline - time.monotonic(), 0.1)))
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.path.basename(sys.argv[0]) or 'python'} pid {os.getpid()} since "
                 f"{datetime.now().isoformat(timespec='seconds')} ({os.getcwd()})\n")
        fh.flush()
        try:
            yield
        finally:
            fh.seek(0)
            fh.truncate()
            fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        fh.close()
