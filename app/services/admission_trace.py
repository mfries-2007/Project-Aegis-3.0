"""Durable per-tick paper-admission trace.

WHY THIS EXISTS (2026-11-13)
----------------------------
`execution_ready_diagnosis` found exactly ONE execution-ready tick on
2026-11-12 at 16:42 -- confidence 78, ETHUSD SWING -- and the paper
ledger has no trade anywhere near it. Answering what happened to it
required re-running an analysis of that bar, and even then the answer
was incomplete, because the paper automation's own refusal reason is
never written down: `PaperAutomation.last_action` lives in memory,
describes only the most recent tick, and is overwritten 30 seconds
later.

So the one thing that would settle it -- "which gate did THIS candidate
die at, and what did the automation say at that instant" -- was
unrecorded by construction. This module records it.

WHAT A ROW CARRIES
------------------
  ts                  UTC timestamp of the tick
  symbol / mode       what was being decided
  automation_enabled  whether the automation layer even ran (an unset
                      knob must not be confused with a refusal)
  execution_ready     the production verdict for this tick
  valid / confidence  the strategy layer's opinion
  low_confidence_refused  the global admission floor refused it
  side / levels       whether entry, stop and target were all present
  gate                the FIRST gate this candidate died at, derived in
                      the same order `PaperAutomation.should_enter`
                      applies them
  last_action         the automation's own words, verbatim, when it had
                      any (e.g. "paused: loss-streak guard",
                      "auto-entered BUY ETHUSD")
  outcome             ENTERED / REFUSED / MANAGE_ONLY / DISABLED

A row is appended for EVERY tick, including refused ones and ticks where
automation is off. That is the point: the interesting case is the rarity,
and a log that only records successes cannot explain a missing trade.

BOUNDED BY CONSTRUCTION. The file is checked on every append and rolled
into a gzip archive past `AEGIS_ADMISSION_TRACE_MAX_BYTES` (default
64 MB), reusing the same discipline as the advisory journal: rotate, do
not delete.

Never raises. A trace that can break the trading loop is worse than no
trace.
"""

from __future__ import annotations

import datetime
import gzip
import json
import os
import shutil
from pathlib import Path

TRACE_PATH = Path("data/paper_trading/admission_trace.jsonl")
ARCHIVE_DIR = Path("data/paper_trading/archive")
MAX_BYTES_ENV = "AEGIS_ADMISSION_TRACE_MAX_BYTES"
DEFAULT_MAX_BYTES = 64 * 1024 * 1024


def max_bytes() -> int:
    raw = os.environ.get(MAX_BYTES_ENV)
    if not raw:
        return DEFAULT_MAX_BYTES
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        return DEFAULT_MAX_BYTES
    return value if value > 0 else DEFAULT_MAX_BYTES


def _rotate_if_needed(target_path=None) -> None:
    """Roll the given trace into a gzip archive once it passes the cap.

    Takes the path so the behaviour is testable without touching the live
    journal (the first version hard-coded TRACE_PATH, and its test passed
    a temp path that was never rotated).
    """
    path = Path(target_path) if target_path is not None else TRACE_PATH
    archive_dir = path.parent / "archive"
    try:
        if not path.exists():
            return
        if path.stat().st_size < max_bytes():
            return
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y%m%dT%H%M%S"
        )
        destination = archive_dir / ("admission_trace-%s.jsonl.gz" % stamp)
        suffix = 0
        while destination.exists():
            suffix += 1
            destination = archive_dir / (
                "admission_trace-%s-%d.jsonl.gz" % (stamp, suffix)
            )
        with open(path, "rb") as source:
            with gzip.open(destination, "wb", compresslevel=6) as target:
                shutil.copyfileobj(source, target)
        # Truncate in place: a reader holding the file keeps its handle,
        # and no in-flight append can be lost to a rename race.
        with open(path, "w", encoding="utf-8"):
            pass
    except OSError:
        # Rotation must never take the trading loop down.
        pass


_STRATEGY_NULLS = frozenset({"", "none", "null", "n/a", "na"})


def _normalise_strategy(value):
    """A missing strategy is a real null, never the string "None".

    `strategy_engine` returned the literal string "None" from its
    no-candidates branch, so 5,287 rows of the live trace carried
    `"strategy": "None"` -- which any query grouping by strategy reads as
    a strategy actually named None. The origin is fixed as well; this is
    the boundary guard so a future upstream re-introduction cannot
    recreate the phantom strategy.
    """
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in _STRATEGY_NULLS:
        return None
    return text


def classify_gate(decision, result, enabled, last_action):
    """The FIRST gate this candidate died at.

    Mirrors the order in `PaperAutomation.should_enter`, but reads the
    payload rather than calling into the engine, so a candidate that the
    automation never saw still gets an honest label.
    """
    if not enabled:
        return "automation_disabled"
    if last_action and str(last_action).startswith("paused:"):
        return "paused (%s)" % last_action
    if decision.get("low_confidence_refused"):
        return "admission_refused (global confidence floor)"
    if "valid" in decision and not decision.get("valid"):
        return "not_valid (strategy layer)"
    if not decision.get("execution_ready"):
        return "not_execution_ready (verdict tier or accrual tier)"
    if decision.get("side") not in ("BUY", "SELL"):
        return "no_side"
    if (
        decision.get("entry") is None
        or decision.get("stop_loss") is None
        or decision.get("take_profit") is None
    ):
        return "incomplete_levels"
    if result is not None:
        return "entered"
    return "refused after levels (size, one-position rule or daily cap)"


def _outcome(result, enabled, last_action):
    if not enabled:
        return "DISABLED"
    if result is not None:
        return "ENTERED"
    if last_action and str(last_action).startswith("auto-entered"):
        return "ENTERED"
    if last_action and (
        "break-even" in str(last_action)
        or "partial exit" in str(last_action)
        or "stop moved" in str(last_action)
        or "rest" in str(last_action)
    ):
        return "MANAGE_ONLY"
    return "REFUSED"


def record_admission(decision, result=None, last_action=None,
                     enabled=True, mode="PAPER", path=None):
    """Append one trace row. Returns the row, or None if it could not write."""
    try:
        decision = decision if isinstance(decision, dict) else {}
        target = Path(path) if path is not None else TRACE_PATH
        _rotate_if_needed(target)
        row = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(
                timespec="seconds"
            ),
            "symbol": decision.get("symbol"),
            "mode": decision.get("mode") or mode,
            "automation_enabled": bool(enabled),
            "execution_ready": bool(decision.get("execution_ready")),
            "valid": decision.get("valid"),
            "confidence": decision.get("confidence"),
            "low_confidence_refused": bool(
                decision.get("low_confidence_refused")
            ),
            "side": decision.get("side"),
            "levels_complete": None not in (
                decision.get("entry"),
                decision.get("stop_loss"),
                decision.get("take_profit"),
            ),
            "strategy": _normalise_strategy(decision.get("strategy")),
            "gate": classify_gate(decision, result, enabled, last_action),
            "last_action": last_action,
            "outcome": _outcome(result, enabled, last_action),
        }
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, default=str) + "\n")
            handle.flush()
        return row
    except Exception:  # noqa: BLE001 - never break the trading loop
        return None
