"""
Backtest progress tracking — a small JSON status file per run.

A backtest is a black box from the outside: no percent, no ETA, no
sign of life. While the engine runs, it rewrites a tiny status file
every PROGRESS_UPDATE_EVERY candles; `python -m tools.backtest_status`
(or the GUI round report) reads it and prints live progress:

    {"status": "running", "symbol": "BTCUSD", "mode": "SWING",
     "analyzed": 12300, "total": 86303, "percent": 14.2,
     "trades": 42, "balance": 51.3, "eta_seconds": 4210.5,
     "updated_at": "2026-09-19T21:04:11"}

The files live in data/backtests/progress/<round folder>/<pid>.json
where <round folder> is the SAME 'dd-mm-yy HHMM to HHMM (n)' name
backtesting/dated_export.round_dir assigns the round's export folder
— one round, one folder in BOTH trees (operator spec 2026-09-27);
stale files (no heartbeat for STALE_AFTER_SECONDS) are reported as
dead, not running.
"""

import json
import os
import time
from datetime import datetime

from core.paths import DATA_DIR

PROGRESS_DIR = DATA_DIR / "backtests" / "progress"
# The 2026-09-27 round-folder migration moved live heartbeats into the
# round's dated folder under output/ (they mirror the exports). Readers
# must check both: progress/ keeps the migrated history, output/<round>/
# holds the runs in flight.
OUTPUT_ROOT = DATA_DIR / "backtests" / "output"

# Write the status file at most once per N analyzed candles (in
# addition to the one-second wall-clock throttle in _write).
PROGRESS_UPDATE_EVERY = 200

# A launcher heartbeat older than this means the process died hard
# (OOM, power loss) without writing a final status.
STALE_AFTER_SECONDS = 90


class ProgressTracker:
    """Write-on-interval progress status for one backtest run."""

    def __init__(self, symbol, mode, total=None, pid=None):
        self.symbol = symbol
        self.mode = mode
        self.pid = pid if pid is not None else os.getpid()
        # Round-folder layout: share the round's export folder name so
        # progress + exports of one round live under matching names.
        from backtesting.dated_export import round_dir

        self.path = round_dir() / f"{self.pid}.json"
        self._last_write = 0.0
        self._started = time.time()
        self._analyzed = 0
        self._total = total
        self._seq = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def update(self, analyzed, total=None, trades=0, balance=None):
        """Called every candle; writes to disk at most once per
        PROGRESS_UPDATE_EVERY candles (or the 1s wall-clock throttle)
        so the run stays fast."""
        self._analyzed = analyzed
        if total is not None:
            self._total = total
        since_write = analyzed - getattr(self, "_last_analyzed", 0)
        if analyzed != 1 and since_write < PROGRESS_UPDATE_EVERY:
            return
        self._last_analyzed = analyzed
        # Force: the candle interval IS the rate limiter; the 1s
        # wall-clock throttle must not drop a due heartbeat.
        self._write(trades=trades, balance=balance, force=True)

    def finish(self, trades=0, balance=None):
        """Final heartbeat: run completed normally."""
        self._write(
            trades=trades,
            balance=balance,
            status="complete",
            force=True,
        )

    def fail(self, error):
        """Final heartbeat: run died with `error`."""
        self._write(status="failed", error=str(error), force=True)

    # -- internals ---------------------------------------------------

    def _write(self, trades=0, balance=None, status="running", error=None, force=False):
        now = time.time()
        if not force and now - self._last_write < 1.0:
            return
        self._last_write = now

        total = self._total or 0
        percent = (
            round(100.0 * self._analyzed / total, 1) if total else None
        )
        elapsed = now - self._started
        eta_seconds = (
            round(elapsed / self._analyzed * (total - self._analyzed), 1)
            if self._analyzed and total and self._analyzed < total
            else None
        )
        self._seq += 1
        payload = {
            "status": status,
            "symbol": self.symbol,
            "mode": self.mode,
            "pid": self.pid,
            "analyzed": self._analyzed,
            "total": total,
            "percent": percent,
            "trades": trades,
            "balance": balance,
            "eta_seconds": eta_seconds,
            "elapsed_seconds": round(elapsed, 1),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "seq": self._seq,
        }
        if error:
            payload["error"] = error
        try:
            self.path.write_text(
                json.dumps(payload), encoding="utf-8"
            )
        except OSError:
            pass


def load_progress_files():
    """All progress files with staleness verdicts, oldest first.

    Returns dicts: {status_from_file, stale, age_seconds, path, ...}.
    `stale` is True when a running file has not heartbeated within
    STALE_AFTER_SECONDS — that run died without a final write.
    """
    if not PROGRESS_DIR.exists():
        return []
    entries = []
    now = time.time()
    # rglob so both layouts are read: the current dated subfolders and
    # any pre-migration flat files (also migrated ones keep working).
    roots = [PROGRESS_DIR, OUTPUT_ROOT]
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.json"):
            _load_one(path, now, entries)
    entries.sort(
        key=lambda entry: (
            entry.get("updated_at", ""),
            entry.get("seq", 0),
        )
    )
    return entries


def _load_one(path, now, entries):
    """Read one progress file into `entries`; skip non-progress json
    (run exports, comparisons) that share the round folders."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    # Progress heartbeats carry these keys; run exports do not.
    if "status" not in data or "analyzed" not in data:
        return
    age = now - path.stat().st_mtime
    data["age_seconds"] = round(age, 1)
    data["stale"] = data.get("status") == "running" and age > STALE_AFTER_SECONDS
    data["path"] = str(path)
    entries.append(data)
