#!/usr/bin/env python3
"""List unscrapable MANUAL_RECURRING_EVENTS happening N days from now (default: 2 days / ~48 hours)
so they can be manually verified and, if cancelled, added to recurring_exceptions.json.

Usage:
  python3 scripts/check_upcoming_recurring.py               # 48h ahead (today + 2 days)
  python3 scripts/check_upcoming_recurring.py --window 3    # today through today + 3 days
  python3 scripts/check_upcoming_recurring.py --date 2026-11-27
  python3 scripts/check_upcoming_recurring.py --ics recurring_reminders.ics
"""

import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import scrapers as S


def _in_season(d, season):
    if not season:
        return True
    sm, em = season
    if sm <= em:
        return sm <= d.month <= em
    return d.month >= sm or d.month <= em


def get_upcoming_manual_events(target_dates):
    """Return [(date, venue, name, time_str, url, cancelled)] for all MANUAL_RECURRING_EVENTS on target_dates."""
    exc = S._load_recurring_exceptions()
    rows = []
    for d in sorted(target_dates):
        wd = d.weekday()
        for venue, venue_url, _cat, items in S.MANUAL_RECURRING_EVENTS:
            for item in items:
                name, url, item_wd, hour, minute = item[:5]
                season = item[6] if len(item) > 6 else None
                exdates = item[7] if len(item) > 7 else None
                if item_wd != wd or not _in_season(d, season):
                    continue
                cancelled = S._is_recurring_cancelled(d, venue, name, exdates=exdates, exceptions=exc)
                dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=S.EASTERN)
                rows.append({
                    "date": d,
                    "dt": dt,
                    "venue": venue,
                    "name": name,
                    "url": url or venue_url,
                    "cancelled": cancelled,
                })
    rows.sort(key=lambda r: (r["date"], r["dt"], r["venue"].lower()))
    return rows


def write_ics(rows, out_path, trigger_hours=48):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//NYC Fun Events//Recurring Check Reminders//EN",
        "X-WR-CALNAME:NYC Events - 48h Recurring Checks",
    ]
    now_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for idx, r in enumerate(rows):
        if r["cancelled"]:
            continue
        dt_utc = r["dt"].astimezone(timezone.utc)
        dt_end = dt_utc + timedelta(hours=1)
        uid = f"check-{r['date'].isoformat()}-{idx}@nycfunevents"
        summary = f"Verify: {r['venue']} - {r['name']}".replace(",", "\\,").replace(";", "\\;")
        desc = f"Verify this recurring event is still happening: {r['url']}\\nIf cancelled, add {r['date'].isoformat()} under \"{r['venue']}\" in recurring_exceptions.json."
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now_stamp}",
            f"DTSTART:{dt_utc.strftime('%Y%m%dT%H%M%SZ')}",
            f"DTEND:{dt_end.strftime('%Y%m%dT%H%M%SZ')}",
            f"SUMMARY:{summary}",
            f"DESCRIPTION:{desc}",
            f"URL:{r['url']}",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"TRIGGER:-PT{int(trigger_hours)}H",
            f"DESCRIPTION:Check {r['venue']} ({r['date'].isoformat()})",
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")


def main():
    ap = argparse.ArgumentParser(description="Check upcoming unscrapable recurring events (default: 48h ahead).")
    ap.add_argument("--days-ahead", type=int, default=2, help="Single day N days from today (default: 2 = 48h ahead)")
    ap.add_argument("--window", type=int, default=None, help="Check a range of N days starting today (overrides --days-ahead)")
    ap.add_argument("--date", type=str, default=None, help="Specific YYYY-MM-DD date to check")
    ap.add_argument("--ics", type=str, default=None, help="Optional path to write an .ics reminder feed with 48h VALARMs")
    ap.add_argument("--include-cancelled", action="store_true", help="Also show already-cancelled/blacked-out events")
    args = ap.parse_args()

    today = datetime.now(S.EASTERN).date()
    if args.date:
        target_dates = [date.fromisoformat(args.date)]
    elif args.window is not None:
        target_dates = [today + timedelta(days=i) for i in range(args.window)]
    else:
        target_dates = [today + timedelta(days=args.days_ahead)]

    rows = get_upcoming_manual_events(target_dates)
    if args.ics:
        write_ics(rows, args.ics)
        print(f"Wrote 48h reminder calendar to {args.ics}")

    by_day = {}
    for r in rows:
        if r["cancelled"] and not args.include_cancelled:
            continue
        by_day.setdefault(r["date"], []).append(r)

    if not by_day:
        print("No active unscrapable recurring events on:", ", ".join(d.isoformat() for d in target_dates))
        return

    for d in sorted(by_day):
        items = by_day[d]
        print(f"\n=== {d.strftime('%A, %b %d, %Y')} ({len(items)} events to verify) ===")
        for r in items:
            flag = " [CANCELLED/HOLIDAY]" if r["cancelled"] else ""
            t_str = r["dt"].strftime("%-I:%M %p")
            print(f"  - {t_str:>8} | {r['venue']} — {r['name']}{flag}")
            print(f"             {r['url']}")


if __name__ == "__main__":
    main()
