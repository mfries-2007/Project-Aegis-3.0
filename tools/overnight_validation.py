"""Overnight / watchdog validation report.

Answers one question: since the GUI-thread fix (2026-10-03 ~14:10), has the
watchdog had to relaunch the app?

The watchdog (backtest_output/watchdog.ps1) relaunches when
data/execution/app_heartbeat.json is missing or older than 10 minutes.
Before the fix, that heartbeat was written from a main-thread QTimer whose
slot was the blocking scanner tick, so a busy app looked dead and got
killed. The scanner now runs on a worker thread.

Writes data/backtests/frontend_validation.json and prints a summary.

    python -m tools.overnight_validation
"""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHDOG_LOG = ROOT / "backtest_output" / "watchdog.log"
HEARTBEAT = ROOT / "data" / "execution" / "app_heartbeat.json"
OUT = ROOT / "data" / "backtests" / "frontend_validation.json"

# When the blocking work moved off the GUI thread.
FIX_APPLIED = datetime(2026, 10, 3, 14, 10, tzinfo=timezone.utc)
STALE_SECONDS = 600


def _parse(line):
    """Parse a watchdog.log line.

    The log carries LOCAL time with no offset ("2026-10-03T14:50:09"),
    while the heartbeat file carries UTC with an offset. They must not be
    compared until both are in the same zone, so this attaches the local
    offset to the log stamp rather than assuming UTC.
    """
    m = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\s+(.*)", line.strip())
    if not m:
        return None
    try:
        stamp = datetime.fromisoformat(m.group(1)).astimezone()
    except ValueError:
        return None
    return stamp, m.group(2)


def main():
    entries = []
    if WATCHDOG_LOG.exists():
        for line in WATCHDOG_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            parsed = _parse(line)
            if parsed:
                entries.append(parsed)
    relaunches = [(t, m) for t, m in entries if "relaunched" in m]

    hb = {}
    hb_age = None
    started = None
    if HEARTBEAT.exists():
        try:
            hb = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
            at = datetime.fromisoformat(hb.get("at", ""))
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            hb_age = (datetime.now(timezone.utc) - at).total_seconds()
            raw = hb.get("started_at")
            if raw:
                started = datetime.fromisoformat(raw)
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
        except (ValueError, OSError):
            hb = {}

    # The baseline that matters is the start of the CURRENTLY RUNNING
    # instance, not the moment the file was edited. A relaunch shortly
    # after the edit may well have been cleaning up an older instance that
    # was still running pre-fix code.
    baseline = started or FIX_APPLIED
    before = [t for t, _ in relaunches if t < baseline]
    after = [t for t, _ in relaunches if t >= baseline]

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fix_applied_utc": FIX_APPLIED.isoformat(),
        "validation_baseline_utc": baseline.isoformat(),
        "baseline_is_running_instance": started is not None,
        "watchdog_relaunches_before_fix": len(before),
        "watchdog_relaunches_after_fix": len(after),
        "relaunches_after_fix": [t.isoformat(timespec="seconds") for t in after],
        "app_started_at": hb.get("started_at"),
        "app_pid": hb.get("pid"),
        "heartbeat_age_seconds": None if hb_age is None else round(hb_age, 1),
        "heartbeat_is_fresh": None if hb_age is None else hb_age <= STALE_SECONDS,
        "verdict": None,
        "note": (
            "The watchdog only runs 06:00-22:00, so relaunches can only be "
            "observed inside that window. Zero relaunches after the fix is the "
            "expected result; a non-zero count means the main-thread blocker "
            "was not the only cause."
        ),
    }
    if after:
        report["verdict"] = "FAIL - relaunched after the fix"
    elif hb_age is None:
        report["verdict"] = "INCONCLUSIVE - no heartbeat file"
    elif hb_age <= STALE_SECONDS:
        report["verdict"] = "PASS - no relaunch after the fix, heartbeat fresh"
    else:
        report["verdict"] = "INCONCLUSIVE - heartbeat stale right now"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("=" * 58)
    print("FRONTEND VALIDATION - watchdog relaunches")
    print("=" * 58)
    print("fix applied (UTC)          :", report["fix_applied_utc"])
    print("baseline (UTC)             :", report["validation_baseline_utc"])
    print("baseline = running instance:", report["baseline_is_running_instance"])
    print("relaunches BEFORE baseline :", report["watchdog_relaunches_before_fix"])
    print("relaunches AFTER baseline  :", report["watchdog_relaunches_after_fix"])
    for t in report["relaunches_after_fix"]:
        print("   ->", t)
    print("app started (UTC)          :", report["app_started_at"])
    print("heartbeat age (s)          :", report["heartbeat_age_seconds"])
    print("heartbeat fresh            :", report["heartbeat_is_fresh"])
    print("VERDICT                    :", report["verdict"])
    print("saved                      :", OUT)
    print("=" * 58)


if __name__ == "__main__":
    main()
