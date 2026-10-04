"""Operational watchdog — "is AEGIS still alive and still trading?"

WHY THIS EXISTS
---------------
Two failure modes are currently invisible:

  1. **The app dies.** A crash, a power cut or a hung Qt thread stops
     everything silently. The GUI simply is not there any more, and
     since there is no supervisor, nothing reports it. The operator
     finds out hours later, by noticing a position is unmanaged.
  2. **The app is alive but has stopped trading.** This is the more
     dangerous one, because the app looks perfectly healthy: panels
     refresh, the clock ticks, the scanner logs REJECT rows every 30 s.
     Measured on 2026-10-02 the live system produced ZERO valid
     candidates, and nothing anywhere said so. A silently-idle trading
     system is indistinguishable from a working one without a check.

`execution/deadman.py` already exists but solves a different problem:
it makes the EXCHANGE cancel resting orders if we stop acknowledging.
That protects open orders. It does not tell the operator anything.

DESIGN
------
A heartbeat file is written by the scanner on every completed tick. A
checker compares its age against thresholds and reports one of:

    OK           running, and traded recently
    DEAD         heartbeat older than DEAD_AFTER_SECONDS
    HUNG         heartbeat is fresh but the tick itself is overrunning
    NO_TRADES    alive, but nothing has been entered for STALE_TRADE_HOURS

The heartbeat carries the previous tick's duration, which is how HUNG
is distinguished from a merely slow machine.

Deliberately dependency-free and side-effect-free on import: the module
touches no network, arms nothing, and writes only when explicitly
asked. That matches the execution layer's import-hygiene rules.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

HEARTBEAT_PATH = DATA_DIR / "watchdog" / "heartbeat.json"
STATUS_PATH = DATA_DIR / "watchdog" / "status.json"

# The scanner runs every 30 s (always_on_scanner.INTERVAL_SECONDS), so a
# heartbeat older than this means ticks stopped, not that one was slow.
DEAD_AFTER_SECONDS = 180.0

# A single tick blocks on exchange round-trips; 2.87 s was measured on a
# slow network, so anything past this is a hang, not slowness.
HUNG_AFTER_SECONDS = 120.0

# "Has not traded in 24 hours" is the operator's threshold. Note this
# counts ENTRIES, not closes, and only system-sourced trades - a day
# with no setup is a legitimate outcome, so this alert is a prompt to
# look, not proof of a fault.
STALE_TRADE_HOURS = 24.0

OK = "OK"
DEAD = "DEAD"
HUNG = "HUNG"
NO_TRADES = "NO_TRADES"


def _now():
    return time.time()


def write_heartbeat(
    last_tick_seconds=None,
    path=None,
    extra=None,
):
    """Record that a tick completed. Called by the scanner."""
    if path is None:
        path = HEARTBEAT_PATH
    payload = {
        "at": _now(),
        "at_iso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pid": os.getpid(),
        "last_tick_seconds": last_tick_seconds,
    }
    if extra:
        payload.update(extra)
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        # A watchdog must never be the reason a tick fails.
        pass
    return payload


def read_heartbeat(path=None):
    if path is None:
        path = HEARTBEAT_PATH
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def latest_entry_time(path=None):
    """Newest ENTRY timestamp across the paper and demo trade ledgers.

    Returns an epoch float, or None when no trade has ever been opened.
    Deliberately counts entries only: a position that has been open for
    a week is still a system that traded, and a close-only check would
    report a healthy book as idle.
    """
    if path is None:
        candidates = [
            DATA_DIR / "paper_trading" / "trades.jsonl",
            DATA_DIR / "execution" / "demo_trades.jsonl",
        ]
    else:
        candidates = [Path(path)]

    newest = None
    for ledger in candidates:
        try:
            text = Path(ledger).read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            stamp = row.get("opened_at") or row.get("at")
            if stamp is None:
                continue
            try:
                value = float(stamp)
            except (TypeError, ValueError):
                # ISO-8601 fallback.
                try:
                    value = datetime.fromisoformat(
                        str(stamp).replace("Z", "+00:00")
                    ).timestamp()
                except ValueError:
                    continue
            if newest is None or value > newest:
                newest = value
    return newest


def evaluate(
    heartbeat_path=None,
    now=None,
    dead_after=DEAD_AFTER_SECONDS,
    hung_after=HUNG_AFTER_SECONDS,
    stale_trade_hours=STALE_TRADE_HOURS,
    trade_ledger=None,
):
    """One health verdict. Pure: reads files, returns a dict.

    `heartbeat_path` defaults to None and resolves the module global at
    CALL time rather than binding it as a default argument. Binding it
    at def time meant monkeypatching core.watchdog.HEARTBEAT_PATH - the
    obvious thing to do in a test or a relaunch - silently had no effect.
    """
    if heartbeat_path is None:
        heartbeat_path = HEARTBEAT_PATH
    now = _now() if now is None else now
    beat = read_heartbeat(heartbeat_path)

    if beat is None:
        return {
            "status": DEAD,
            "detail": "no heartbeat has ever been written",
            "seconds_since_heartbeat": None,
            "seconds_since_trade": None,
        }

    age = now - float(beat.get("at") or 0)
    tick_seconds = beat.get("last_tick_seconds")

    last_trade = latest_entry_time(trade_ledger)
    trade_age = None if last_trade is None else now - last_trade

    detail = ""
    if age > dead_after:
        status = DEAD
        detail = f"no tick for {age / 60.0:.1f} min"
    elif (
        tick_seconds is not None
        and float(tick_seconds) > hung_after
    ):
        status = HUNG
        detail = f"last tick took {float(tick_seconds):.0f}s"
    elif (
        last_trade is not None
        and trade_age is not None
        and trade_age > stale_trade_hours * 3600.0
    ):
        status = NO_TRADES
        detail = (
            f"last entry {trade_age / 3600.0:.1f} h ago "
            f"(threshold {stale_trade_hours:.0f} h)"
        )
    else:
        status = OK
        detail = f"last tick {age:.0f}s ago"

    return {
        "status": status,
        "detail": detail,
        "seconds_since_heartbeat": round(age, 1),
        "last_tick_seconds": tick_seconds,
        "seconds_since_trade": (
            None if trade_age is None else round(trade_age, 1)
        ),
        "pid": beat.get("pid"),
        "at_iso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def write_status(report, path=None):
    """Persist the verdict so a GUI panel or external poller can read it."""
    if path is None:
        path = STATUS_PATH
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    except OSError:
        pass
    return report


# Only HUNG auto-engages the kill switch, and that is a deliberate
# restriction of what a machine may do to a trading system.
#
# HUNG means a tick is running but has blown past HUNG_AFTER_SECONDS --
# a real malfunction, with the process still alive to honour a halt.
#
# DEAD is NOT auto-engaged: the process is gone, so a halt does nothing
# useful, and nothing in this codebase ever deletes the KILL_SWITCH
# file. An auto-engage on DEAD would therefore leave a file that blocks
# every order after the next restart until a human removes it.
#
# NO_TRADES is NOT auto-engaged because it is not a fault. No trades is
# the normal state of a quiet market, so halting on it would stop a
# healthy system.
#
# Auto-engage never self-clears, for the same reason: re-arming while
# the fault that triggered it is still present is worse than staying
# stopped.
AUTO_ENGAGE_STATUSES = frozenset({HUNG})

# Set once a machine-engaged halt has been issued this process, so a
# wedged-but-alive tick cannot re-write the file on every poll.
_auto_engaged = False


def engage_kill_switch_on_hung(report, engage=None, reason_prefix=None):
    """Halt order placement if `report` says the engine is hung.

    Separate from evaluate() on purpose: evaluate is pure and its tests
    depend on that. This is the only side-effecting step, called by the
    poller that owns the verdict.

    Returns the engage note, or None when no halt was warranted. Never
    raises: a failure to halt must not take down the poller that would
    have reported it.
    """
    global _auto_engaged

    # A malformed verdict is not a halt condition. Checked before any
    # attribute access so a None or non-dict report returns quietly
    # rather than raising out of the poller.
    if not isinstance(report, dict):
        return None
    if not AUTO_ENGAGE_STATUSES or report.get("status") not in (
        AUTO_ENGAGE_STATUSES
    ):
        return None
    if _auto_engaged:
        return None
    try:
        if engage is None:
            from app.services.execution_safety_service import (
                execution_safety_service,
            )

            engage = execution_safety_service.engage_kill_switch
        note = engage(
            reason=reason_prefix
            or f"watchdog: {report.get('status')} -- {report.get('detail')}"
        )
    except Exception as error:  # noqa: BLE001
        return f"AUTO-HALT FAILED: {error}"
    _auto_engaged = True
    logger = logging.getLogger("aegis.watchdog")
    logger.error("[WATCHDOG] auto-halted on %s: %s", report.get("status"), note)
    return note


def reset_auto_engage():
    """Test seam: allow a fresh halt in a later test."""
    global _auto_engaged
    _auto_engaged = False


def notify(report):
    """Emit the verdict where a human will see it.

    There is no mail/SMS/push integration in this project and inventing
    one silently would be worse than not having it: an alert nobody
    receives is a false sense of safety. So this writes to the log, to
    the status file, and returns the report for the caller to surface
    however it likes (the terminal status bar reads it).
    """
    logger = logging.getLogger("aegis.watchdog")
    line = f"[WATCHDOG] {report['status']}: {report['detail']}"
    if report["status"] != OK:
        logger.error(line)
        logger.error(
            "[WATCHDOG] AEGIS is NOT trading. Check the scanner and the "
            "execution layer before assuming the market is quiet."
        )
    else:
        logger.info(line)
    write_status(report)
    return line


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="AEGIS health check: dead, hung, or not trading."
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dead-after", type=float, default=DEAD_AFTER_SECONDS)
    parser.add_argument("--hung-after", type=float, default=HUNG_AFTER_SECONDS)
    parser.add_argument("--stale-trade-hours", type=float,
                        default=STALE_TRADE_HOURS)
    parser.add_argument(
        "--exit-nonzero",
        action="store_true",
        help="exit 1 when unhealthy (for Task Scheduler / CI)",
    )
    args = parser.parse_args(argv)

    report = evaluate(
        dead_after=args.dead_after,
        hung_after=args.hung_after,
        stale_trade_hours=args.stale_trade_hours,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        notify(report)
        print(f"{report['status']}: {report['detail']}")

    if args.exit_nonzero and report["status"] != OK:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
