"""Morning check: did the always-on accrual layer survive the night?

One command that answers the operator's recurring morning questions
from the artifacts on disk (read-only):

1. First PAPER_SYSTEM trades overnight — from the paper store, the
   authoritative record (data/paper_trading/trades.jsonl).
2. Watchdog cycle — relaunch lines from watchdog.log, plus the
   heartbeat's current age and owning pid (a wedge shows as a relaunch
   with the old pid retired and a fresh one owning the heartbeat).
3. Scanner health — ticks since the given hour, REJECT reasons seen,
   and the accrual snapshot the GUI panel renders.

Usage:
    .venv/Scripts/python.exe -X utf8 -m tools.morning_check [--since 20:00]

--since sets the start of the "overnight" window in local time
(default 20:00 yesterday, i.e. everything since 8pm).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.paths import DATA_DIR

ROTATION_LOG = DATA_DIR / "paper_trading" / "rotation_log.jsonl"
PAPER_STORE = DATA_DIR / "paper_trading" / "trades.jsonl"
HEARTBEAT = DATA_DIR / "execution" / "app_heartbeat.json"
WATCHDOG_LOG = Path(__file__).resolve().parents[1] / "backtest_output" / "watchdog.log"


def _parse_utc(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def paper_trades_since(since_local):
    """PAPER_SYSTEM rows opened inside the window (local-time arg)."""
    out = []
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
                if opened is None:
                    continue
                if opened.astimezone() < since_local:
                    continue
                meta = row.get("metadata") or {}
                source = str(
                    row.get("source") or meta.get("source") or ""
                ).upper()
                if source != "PAPER_SYSTEM":
                    continue
                out.append((opened, row))
    except OSError:
        pass
    return out


def watchdog_lines_since(since_local):
    """Relaunch lines inside the window, parsed best-effort."""
    out = []
    try:
        text = WATCHDOG_LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        if "relaunch" not in line.lower():
            continue
        out.append(line.strip())
    # watchdog.log lines carry local timestamps; filter by substring of
    # the date portion when parseable, else return everything.
    stamp = since_local.strftime("%Y-%m-%d")
    return [line for line in out if stamp in line] or out[-5:]


def scanner_summary(since_local):
    """Ticks, REJECT histogram, and last-tick age inside the window."""
    now = datetime.now(timezone.utc)
    cutoff = since_local.astimezone(timezone.utc)
    ticks = 0
    rejects = {}
    reasons = {}
    last_ts = None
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
                if dt is None or dt < cutoff:
                    continue
                ticks += 1
                stamp = dt.timestamp()
                last_ts = stamp if last_ts is None else max(last_ts, stamp)
                if row.get("event") == "REJECT":
                    rejects[row.get("symbol", "?")] = (
                        rejects.get(row.get("symbol", "?"), 0) + 1
                    )
                    why = str(row.get("why") or "?").split("(")[0].strip()[:48]
                    reasons[why] = reasons.get(why, 0) + 1
    except OSError:
        pass
    age = None
    if last_ts is not None:
        age = max(0, now.timestamp() - last_ts)
    return ticks, rejects, reasons, age


def heartbeat_line():
    try:
        raw = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "no heartbeat file — app is DOWN or never started"
    beat = _parse_utc(raw.get("at"))
    if beat is None:
        return f"heartbeat unreadable (pid {raw.get('pid')})"
    age = max(0, (datetime.now(timezone.utc) - beat).total_seconds())
    stale = "  (STALE — watchdog should have relaunched)" if age >= 600 else ""
    return f"age {int(age)}s, pid {raw.get('pid')}{stale}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--since",
        default="20:00",
        help="overnight window start, local HH:MM (default 20:00)",
    )
    args = parser.parse_args(argv)

    now_local = datetime.now().astimezone()
    hour, minute = (int(p) for p in args.since.split(":")[:2])
    since = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if since > now_local:
        since -= timedelta(days=1)

    print(f"=== AEGIS MORNING CHECK — window since {since:%Y-%m-%d %H:%M} local ===")

    print("\n-- App heartbeat --")
    print(heartbeat_line())

    print("\n-- Watchdog --")
    lines = watchdog_lines_since(since)
    if not lines:
        print("no relaunch lines in window (no wedges, or log rotated)")
    for line in lines:
        print(" ", line[:140])

    print("\n-- PAPER_SYSTEM trades overnight --")
    trades = paper_trades_since(since)
    if not trades:
        print("none — scanner ran but no candidate passed the gates")
    for opened, row in trades:
        status = row.get("status", "?")
        pnl = row.get("realized_pnl")
        pnl_s = f"{pnl:+.4f}" if isinstance(pnl, (int, float)) else "—"
        print(
            f"  {opened.astimezone():%H:%M} {row.get('symbol')} "
            f"{row.get('side')} {row.get('strategy')} [{status}] "
            f"pnl {pnl_s} conf {row.get('confidence')}"
        )

    print("\n-- Scanner --")
    ticks, rejects, reasons, age = scanner_summary(since)
    print(f"ticks: {ticks}, last tick {int(age) if age is not None else '—'}s ago")
    if rejects:
        print("rejects by symbol:", dict(rejects))
    top = sorted(reasons.items(), key=lambda kv: -kv[1])[:5]
    if top:
        print("top REJECT reasons:")
        for why, n in top:
            print(f"  {n:>4}  {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
