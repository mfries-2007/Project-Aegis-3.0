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
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHDOG_LOG = ROOT / "backtest_output" / "watchdog.log"
HEARTBEAT = ROOT / "data" / "execution" / "app_heartbeat.json"
OUT = ROOT / "data" / "backtests" / "frontend_validation.json"

# When the blocking work moved off the GUI thread.
FIX_APPLIED = datetime(2026, 10, 3, 14, 10, tzinfo=timezone.utc)
STALE_SECONDS = 600
# A healthy app rewrites the heartbeat every 60s
# (autostart_service.HEARTBEAT_INTERVAL_MS). Anything much older is a
# warning long before the watchdog acts, and must not be called "fresh".
HEARTBEAT_INTERVAL_SECONDS = 60
DEGRADED_SECONDS = HEARTBEAT_INTERVAL_SECONDS * 3


def _pid_alive(pid):
    """True if the recorded app pid still exists.

    The heartbeat file survives its writer, so it cannot by itself tell a
    healthy app from a crashed one.
    """
    if not pid:
        return None
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "PID eq %s" % pid, "/NH"],
                capture_output=True, text=True, timeout=20,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        return str(pid) in out
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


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
    alive = _pid_alive(hb.get("pid"))
    report["app_process_alive"] = alive
    report["heartbeat_degraded"] = (
        None if hb_age is None else hb_age > DEGRADED_SECONDS
    )

    if after:
        report["verdict"] = "FAIL - relaunched since the current instance started"
    elif hb_age is None:
        report["verdict"] = "INCONCLUSIVE - no heartbeat file"
    elif alive is False:
        # The heartbeat file outlives the process that wrote it. Without
        # this check a CRASHED app reads as PASS right up until the
        # watchdog's 600s staleness limit fires.
        report["verdict"] = "FAIL - app process is gone (crashed, not stalled)"
    elif hb_age > STALE_SECONDS:
        report["verdict"] = "FAIL - heartbeat past the watchdog staleness limit"
    elif hb_age > DEGRADED_SECONDS:
        report["verdict"] = (
            "DEGRADED - no relaunch, but the heartbeat is behind its 60s "
            "cadence; the main thread may still be blocking"
        )
    else:
        report["verdict"] = "PASS - no relaunch since the current instance started"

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
    print("app process alive          :", report["app_process_alive"])
    print("heartbeat fresh (<=600s)   :", report["heartbeat_is_fresh"])
    print("heartbeat degraded (>180s) :", report["heartbeat_degraded"])
    print("VERDICT                    :", report["verdict"])
    print("saved                      :", OUT)
    print("=" * 58)


if __name__ == "__main__":
    main()
