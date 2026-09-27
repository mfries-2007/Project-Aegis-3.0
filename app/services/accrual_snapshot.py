"""Accrual-health snapshot — one owner of the scanner evidence.

The terminal's accrual panel (app/widgets/terminal/accrual_panel.py)
renders this; nothing else reads the rotation ledger directly, so the
panel and any future consumer can never disagree. Fail-open throughout:
a missing or malformed artifact degrades that line to a placeholder
instead of raising.

Sources (existing machinery, no new state):
- rotation_log.jsonl : app/services/always_on_scanner.py tick rows —
  ticks today, last REJECT reason, last successful tick age
- paper_trading/trades.jsonl : paper_trading/storage.py store —
  PAPER_SYSTEM rows accrued today (open + closed)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from core.paths import DATA_DIR

ROTATION_LOG = DATA_DIR / "paper_trading" / "rotation_log.jsonl"
PAPER_STORE = DATA_DIR / "paper_trading" / "trades.jsonl"


def _parse_utc(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _today_utc(now=None):
    return (now or datetime.now(timezone.utc)).date()


def scanner_stats(now=None):
    """Tick count today, last-REJECT reason, seconds since last tick.

    Rotation rows are the scanner's heartbeat in data form: REJECT rows
    name the strongest blocker, LIVENESS rows prove the timer is alive,
    and every other row (ready trades, skipped ticks) still counts as a
    tick that ran.
    """
    now = now or datetime.now(timezone.utc)
    today = _today_utc(now)
    ticks = 0
    last_reject = None
    last_tick_ts = None
    try:
        with open(ROTATION_LOG, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                ts = row.get("ts")
                dt = (
                    datetime.fromtimestamp(ts, tz=timezone.utc)
                    if isinstance(ts, (int, float))
                    else _parse_utc(ts)
                )
                if dt is None or dt.date() != today:
                    continue
                ticks += 1
                if dt.tzinfo:
                    stamp = dt.timestamp()
                    last_tick_ts = (
                        stamp
                        if last_tick_ts is None
                        else max(last_tick_ts, stamp)
                    )
                if row.get("event") == "REJECT":
                    last_reject = {
                        "at": dt,
                        "symbol": row.get("symbol"),
                        "mode": row.get("mode"),
                        "confidence": row.get("confidence"),
                        "why": str(row.get("why") or "?")[:80],
                    }
    except OSError:
        pass

    last_reject_age = None
    if last_reject is not None:
        last_reject_age = max(
            0, (now - last_reject["at"]).total_seconds()
        )
    return {
        "ticks_today": ticks,
        "last_reject": last_reject,
        "last_reject_age": last_reject_age,
        "seconds_since_tick": (
            max(0, now.timestamp() - last_tick_ts)
            if last_tick_ts is not None
            else None
        ),
    }


def paper_rows_today(now=None):
    """PAPER_SYSTEM rows accrued today (open + closed) from the store."""
    now = now or datetime.now(timezone.utc)
    today = _today_utc(now)
    count = 0
    try:
        with open(PAPER_STORE, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                opened = _parse_utc(row.get("opened_at"))
                if opened is not None and opened.date() == today:
                    count += 1
    except OSError:
        pass
    return count


def snapshot(now=None):
    """Everything the accrual panel renders, in one call."""
    scanner = scanner_stats(now)
    scanner["rows_today"] = paper_rows_today(now)
    return scanner
