#!/usr/bin/env python3
"""The one Mac job for both sites: everything that has to be read from a home connection.

Run daily, and at login, by launchd (scripts/launchd/com.nycfunevents.home-read.plist), from its own clones of
nyc_events and boston_events side by side. launchd skips a run that falls while the Mac is shut down; the run at
login makes up for it. Each task runs only when its committed copy is old enough, so extra starts cost nothing.

    python3 scripts/home_job.py          # run what is due
    python3 scripts/home_job.py --list   # say what is due, run nothing

The two cities run side by side, each one task at a time (its tasks share a git clone). Tasks on the same site wait
for each other through scripts/home_lock.py. Works with macOS's own python3 (3.9).
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

NYC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOSTON = os.path.join(os.path.dirname(NYC), "boston_events")
STATE = os.path.join(os.path.dirname(NYC), "home-job-state.json")
VENV = os.path.expanduser("~/sites-ops/.venv/bin/python")
SYSTEM = "/usr/bin/python3"
RETRY_AFTER = timedelta(hours=6)   # a task that ran, well or badly, is not started again sooner

# (task, clone, its copy or None when the script itself knows what is due, how old the copy may get, command)
TASKS = [
    ("nyc-posh", NYC, "posh_snapshot.json", timedelta(days=2, hours=18), [SYSTEM, "-I", "scripts/snapshot_posh.py", "--commit"]),
    ("nyc-home", NYC, None, None, [VENV, "scripts/snapshot_sf_home.py", "--due", "--commit"]),
    ("boston-posh", BOSTON, "posh_snapshot.json", timedelta(hours=18), [SYSTEM, "-I", "scripts/snapshot_posh.py", "--commit"]),
    ("boston-home", BOSTON, None, None, [VENV, "scripts/snapshot_home.py", "--due", "--commit"]),
]
_lock = threading.Lock()


def log(text):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}", flush=True)


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _age(stamp, now):
    try:
        return now - datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return timedelta.max


def is_due(task, state, now):
    name, repo, copy, every, _ = task
    if _age((state.get(name) or {}).get("ran"), now) < RETRY_AFTER:
        return False
    if copy is None:
        return True
    # A run that found nothing new leaves its copy as it was, so the last good run counts too
    age = min(_age(_read(os.path.join(repo, copy)).get("fetched_at"), now), _age((state.get(name) or {}).get("ok"), now))
    return age >= every


def record(name, code, now):
    with _lock:
        state = _read(STATE)
        entry = state.setdefault(name, {})
        entry["ran"], entry["exit"] = now.isoformat(timespec="seconds"), code
        if code == 0:
            entry["ok"] = entry["ran"]
        with open(STATE + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1)
        os.replace(STATE + ".tmp", STATE)


def run_task(task, call=subprocess.call):
    name, repo, _, _, command = task
    log(f"{name}: start")
    # Boston's scripts find the shared lock through this
    env = {**os.environ, "NYC_EVENTS_HOME_LOCK": os.path.join(NYC, "scripts", "home_lock.py")}
    code = call([sys.executable, os.path.join(repo, "scripts", "launchd", "when_online.py"), *command], cwd=repo, env=env)
    record(name, code, datetime.now(timezone.utc))
    log(f"{name}: {'done' if code == 0 else f'exit {code}'}")
    return code


def lane(repo, codes, call=subprocess.call):
    for task in TASKS:
        if task[1] != repo:
            continue
        try:
            if is_due(task, _read(STATE), datetime.now(timezone.utc)):
                codes.append(run_task(task, call))
        except Exception as exc:   # one task never stops the rest
            log(f"{task[0]}: {exc}")
            codes.append(1)


def main():
    if "--list" in sys.argv:
        for task in TASKS:
            print(f"{task[0]}: {'due' if is_due(task, _read(STATE), datetime.now(timezone.utc)) else 'not due'}")
        return 0
    sys.path.insert(0, os.path.join(NYC, "scripts", "launchd"))
    import when_online
    if not when_online.wait_online(time.monotonic() + when_online.GIVE_UP_SECS):
        log("gave up waiting for a connection")
        return 1
    for repo in (NYC, BOSTON):   # the copies on main say what is due
        subprocess.call(["git", "-C", repo, "pull", "-q", "--rebase", "--autostash", "origin", "main"])
    codes = []
    lanes = [threading.Thread(target=lane, args=(repo, codes)) for repo in (NYC, BOSTON)]
    for t in lanes:
        t.start()
    for t in lanes:
        t.join()
    return 1 if any(codes) else 0


if __name__ == "__main__":
    sys.exit(main())
