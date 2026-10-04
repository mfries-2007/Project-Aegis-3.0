"""Turn watchdog verdicts into alerts a human will actually see.

Why this layer exists
---------------------
`core/watchdog.py` can already say `DEAD`, `HUNG` or `NO_TRADES`, and its
own `notify()` writes the verdict to a log. Logging is not alerting: on a
machine that runs unattended for days, a line in a log file is discovered
days later — which is precisely the failure mode the watchdog was built
to catch. The 2026-10-02 diagnosis found the live system had taken ZERO
trades across 5,190 logged ticks while every log line said things were
fine.

So this routes the verdict to `notification_service`, which has real
backends (system tray, log, GUI toasts).

The part that is easy to get wrong
----------------------------------
`notification_service` de-duplicates IN MEMORY, and that state dies with
the process. An app that restarts daily would therefore re-announce the
same unresolved outage on every boot — which trains the operator to
ignore the channel, at exactly the moment an alert matters most.

So dedup state is persisted here, keyed by the incident's status, and:

  * a NEW status alerts immediately;
  * the SAME status re-alerts only after `repeat_after_seconds`, so a
    dead system keeps saying so without becoming noise;
  * returning to OK after an alert sends ONE recovery notice and clears
    the state — otherwise nobody learns that the fix worked;
  * DEAD escalates faster than NO_TRADES, because the two demand
    different urgency (the system is gone vs the system is idle).

Failure policy
---------------
An alerting path that can raise into the trading loop is worse than no
alerting: a missing tray icon must never cost a tick. Every call into the
notification layer is guarded, and the return value says what happened so
the caller can log it.

Usage
-----
    from core.watchdog_alert import alert
    alert(watchdog.evaluate())

    # or from cron / Task Scheduler, with no app running:
    python -X utf8 -m core.watchdog_alert --check
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from core.watchdog import (
    DEAD,
    HUNG,
    NO_TRADES,
    OK,
    engage_kill_switch_on_hung,
    evaluate,
    notify,
)

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "data" / "watchdog_alert_state.json"

# How long the SAME status may persist before it is re-announced. Long
# enough that a persistent outage is one notification, not one per tick;
# short enough that a system dead for days keeps reminding.
REPEAT_AFTER_SECONDS = 3600.0
# DEAD means the process is gone. That gets re-announced far sooner
# than "alive but idle", because there is nothing to come back to on its
# own.
REPEAT_AFTER_SECONDS_CRITICAL = 900.0

LEVELS = {
    DEAD: "critical",
    HUNG: "critical",
    NO_TRADES: "warning",
    OK: "success",
}

TITLES = {
    DEAD: "AEGIS IS DOWN",
    HUNG: "AEGIS TICK IS HUNG",
    NO_TRADES: "AEGIS HAS NOT TRADED",
    OK: "AEGIS recovered",
}


def _repeat_after(status):
    return (
        REPEAT_AFTER_SECONDS_CRITICAL
        if status in (DEAD, HUNG)
        else REPEAT_AFTER_SECONDS
    )


def _load_state(path=STATE_PATH):
    try:
        path = Path(path)
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # A corrupt state file must not silence the watchdog; it only
        # costs us the dedup history, which fails toward MORE alerts.
        return {}


def _save_state(state, path=STATE_PATH):
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


def _deliver(title, message, level):
    """Send through the notification service, guarded.

    Returns (delivered, reason). A missing GUI backend is reported as
    NOT delivered rather than raising — an alert nobody received must
    never be mistaken for a system that is fine.
    """
    try:
        from app.services.notification_service import (
            install_default_backends,
            notification_service,
        )

        install_default_backends()
        delivered = notification_service.notify(title, message, level)
        return bool(delivered), "notification service" if delivered else (
            "suppressed by the in-service dedup window"
        )
    except Exception as error:  # noqa: BLE001 - alerting must never raise
        return False, f"{type(error).__name__}: {error}"


def alert(report, state_path=STATE_PATH, force=False, now=None):
    """Route one watchdog report. Returns a dict describing the decision.

    Never raises. `report` is the dict from `watchdog.evaluate()`.
    """
    now = time.time() if now is None else now
    status = str(report.get("status") or "")
    detail = str(report.get("detail") or "")
    state = _load_state(state_path)

    # Auto-halt BEFORE notifying: order placement stops first, and a
    # notification that fails to deliver must not be the reason trading
    # continues on a hung engine.
    halt_note = engage_kill_switch_on_hung(report)

    result = {
        "status": status,
        "alerted": False,
        "reason": "",
        "level": LEVELS.get(status, "info"),
        "halted": bool(halt_note),
        "halt_note": halt_note or "",
    }

    previous = state.get("status")
    last_at = float(state.get("last_alerted_at") or 0.0)
    was_alerting = bool(state.get("alerting"))

    # --- recovery -----------------------------------------------------
    if status == OK:
        if was_alerting and not force:
            delivered, reason = _deliver(
                TITLES[OK],
                f"Back to normal: {detail}. Previously: {previous}.",
                LEVELS[OK],
            )
            result.update(
                alerted=delivered,
                reason=f"recovery notice after {previous} ({reason})",
            )
        else:
            result["reason"] = "healthy" if not was_alerting else "recovery suppressed"
        _save_state(
            {"status": OK, "alerting": False, "last_alerted_at": last_at},
            state_path,
        )
        return result

    # --- known statuses only -----------------------------------------
    if status not in LEVELS:
        result["reason"] = f"unknown status {status!r} — not alerted"
        return result

    # --- dedup --------------------------------------------------------
    is_new = status != previous
    is_stale = (now - last_at) >= _repeat_after(status)
    if not force and not is_new and not is_stale:
        result["reason"] = (
            f"already alerted for {status} "
            f"({int(now - last_at)}s ago, repeats every "
            f"{int(_repeat_after(status))}s)"
        )
        return result

    message = detail or f"status {status}"
    seconds_since_trade = report.get("seconds_since_trade")
    if status == NO_TRADES and seconds_since_trade is not None:
        message += f" ({seconds_since_trade / 3600.0:.1f} h)"
    if status == DEAD:
        message += (
            " — the scanner is not ticking. Check the app process before "
            "assuming the market is quiet."
        )

    delivered, reason = _deliver(TITLES.get(status, "AEGIS"), message,
                                 LEVELS[status])
    result.update(alerted=delivered, reason=reason)
    if delivered or is_new:
        _save_state(
            {
                "status": status,
                "alerting": True,
                "last_alerted_at": now if delivered else last_at,
                "detail": detail,
            },
            state_path,
        )
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="evaluate and alert (for cron / Task Scheduler)")
    ap.add_argument("--force", action="store_true",
                    help="ignore dedup and alert now")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    report = evaluate()
    notify(report)  # log + status file, as before

    outcome = {"report": report}
    if args.check or args.force:
        outcome["alert"] = alert(report, force=args.force)

    if args.json:
        print(json.dumps(outcome, indent=2, default=str))
    else:
        alert_info = outcome.get("alert")
        if alert_info:
            mark = "ALERTED" if alert_info["alerted"] else "quiet"
            print(
                f"[WATCHDOG] {report['status']}: {report['detail']} "
                f"-> {mark} ({alert_info['reason']})"
            )
        else:
            print(f"[WATCHDOG] {report['status']}: {report['detail']}")

    # Non-zero only when something is actually wrong, so a scheduler can
    # alert on the exit code as well as the notification.
    return 1 if report["status"] != OK else 0


if __name__ == "__main__":
    raise SystemExit(main())