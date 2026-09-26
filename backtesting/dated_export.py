"""Dated round folders + trade-wise ranking for backtest exports.

Every backtest export now lands in TWO places:

- data/backtests/<SYMBOL>_<MODE>_latest.json  (unchanged: "latest"
  pointers the scorecard and verdict tools already read)
- data/backtests/output/<dd-mm-yyyy_HHMM>/<SYMBOL>_<MODE>.json
  (the operator's requested archive: one folder per round, timestamped
  by the round, so history is never overwritten by the next round)

A `trade_ranking` block is also added to every export: the best and
worst trades by pnl (with strategy/side/exit_reason), and the pnl split
by exit reason — the first thing to open when a round loses money.

The launcher path is untouched at the call sites: save_run_export
gains a `round_dir` helper plus the archive write, defaulting on.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

OUTPUT_ROOT = DATA_DIR / "backtests" / "output"
RANK_N = 10


def round_dir(moment=None) -> Path:
    """The archive folder for this round: dd-mm-yyyy_HHMM (local time)."""
    stamp = (moment or datetime.now()).strftime("%d-%m-%Y_%H%M")
    return OUTPUT_ROOT / stamp


def trade_ranking(trades, n=RANK_N) -> dict:
    """Best/worst trades and the exit-reason pnl split from trade_summaries."""
    rows = [
        {
            "trade_number": t.get("trade_number"),
            "strategy": t.get("strategy"),
            "side": t.get("side"),
            "pnl": t.get("pnl"),
            "r_multiple": t.get("r_multiple"),
            "exit_reason": t.get("exit_reason"),
            "regime": t.get("regime"),
            "confidence": t.get("confidence"),
        }
        for t in (trades or [])
        if isinstance(t, dict)
    ]
    ranked = sorted(
        rows, key=lambda r: (r.get("pnl") or 0.0), reverse=True
    )
    by_reason: dict[str, dict] = {}
    for r in rows:
        key = str(r.get("exit_reason") or "unknown")
        bucket = by_reason.setdefault(
            key, {"count": 0, "pnl": 0.0}
        )
        bucket["count"] += 1
        bucket["pnl"] += r.get("pnl") or 0.0
    return {
        "best": ranked[:n],
        "worst": list(reversed(ranked))[:n],
        "by_exit_reason": by_reason,
    }


def archive_export(export: dict, destination: Path) -> Path:
    """Write the export into the round's dated folder (best-effort)."""
    try:
        archive = round_dir() / destination.name
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_text(
            json.dumps(export, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return archive
    except OSError:
        return destination
