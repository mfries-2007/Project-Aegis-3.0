"""Uptime dashboard snapshot — one owner of the keepalive evidence.

The panel (app/widgets/terminal/uptime_panel.py) renders this; nothing
else reads these files directly, so the dashboard and any future
consumer can never disagree. All functions are fail-open: a missing or
malformed artifact degrades that line to None instead of raising.

Sources (all written by existing machinery — no new state):
- app_heartbeat.json : app/services/autostart_service.py heartbeat
  timer (60 s) — liveness, pid, session start
- watchdog.log       : backtest_output/watchdog.ps1 relaunch lines —
  relaunch count today
- learning/index.jsonl : closed learning rows (tools/readiness_scorecard
  convention) — rows accrued today (UTC)
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

HEARTBEAT_PATH = DATA_DIR / "execution" / "app_heartbeat.json"
WATCHDOG_LOG = DATA_DIR.parent / "backtest_output" / "watchdog.log"
LEARNING_INDEX = DATA_DIR / "learning" / "index.jsonl"

STALE_AFTER_SECONDS = 600  # the watchdog relaunches past 10 minutes


def _parse_utc(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def heartbeat_snapshot(now=None):
    """Liveness from the heartbeat file.

    Returns dict(seconds_since_beat, stale, pid, session_seconds) with
    None values when there is no readable heartbeat.
    """
    now = now or datetime.now(timezone.utc)
    try:
        raw = json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None

    beat = _parse_utc(raw.get("at")) if raw else None
    if beat is None:
        return {
            "seconds_since_beat": None,
            "stale": True,
            "pid": None,
            "session_seconds": None,
        }

    started = _parse_utc(raw.get("started_at"))
    return {
        "seconds_since_beat": max(0, (now - beat).total_seconds()),
        "stale": (now - beat).total_seconds() >= STALE_AFTER_SECONDS,
        "pid": raw.get("pid"),
        "session_seconds": (
            max(0, (now - started).total_seconds())
            if started else None
        ),
    }


def relaunches_today(now=None):
    """Watchdog relaunch count for today (UTC), from watchdog.log."""
    now = now or datetime.now(timezone.utc)
    count = 0
    try:
        text = WATCHDOG_LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return count
    stamp_re = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")
    for line in text.splitlines():
        if "relaunched" not in line.lower():
            continue
        match = stamp_re.search(line)
        stamp = _parse_utc(match.group(1)) if match else None
        if stamp is not None and stamp.date() == now.date():
            count += 1
    return count


def rows_today(now=None):
    """Closed learning rows with today's (UTC) timestamp."""
    now = now or datetime.now(timezone.utc)
    count = 0
    try:
        with open(LEARNING_INDEX, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                closed = _parse_utc(row.get("closed_at") or row.get("at"))
                if closed is not None and closed.date() == now.date():
                    count += 1
    except OSError:
        return count
    return count


def snapshot(now=None):
    """Everything the panel renders, in one call."""
    now = now or datetime.now(timezone.utc)
    heart = heartbeat_snapshot(now)
    return {
        "heartbeat": heart,
        "relaunches_today": relaunches_today(now),
        "rows_today": rows_today(now),
    }


def format_duration(seconds):
    """H:MM:SS for the runtime clock; None-safe."""
    if seconds is None:
        return "—"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"
