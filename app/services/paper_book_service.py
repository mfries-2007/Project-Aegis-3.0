"""Snapshot behind the PAPER BOOK panel (2026-11-15).

Answers, from files that already exist, the question the terminal could
not answer: how long has the paper book been running, which symbols and
strategies are cleared to trade it, and what is actually stopping
entries right now.

Sources, all local, no network:
  data/paper_trading/admission_trace.jsonl  one row per scanner tick
  data/paper_trading/trades.jsonl           append-only trade snapshots
  config/strategy_config.py                 which strategy may trade
                                            which symbol and mode
  paper_trading_service                     capital base and balance

The trace is 7-10 MB, so only its tail is read: the panel is a live
readout, not an archive, and the last couple of megabytes carry every
tick since the last restart.
"""

import json
import time
from collections import Counter
from datetime import datetime, timezone

from core.paths import DATA_DIR

TRACE_PATH = DATA_DIR / "paper_trading" / "admission_trace.jsonl"
TRADES_PATH = DATA_DIR / "paper_trading" / "trades.jsonl"

# The whole trace: 7-10 MB parses in ~0.6 s, and the panel builds on a
# worker thread once a minute, so a tail window would only cost accuracy
# (per-symbol tick counts) to save time nothing is waiting on.
TRACE_TAIL_BYTES = None

_MODES = ("SCALP", "SWING")

# The roster walk is the expensive part: it imports every strategy package
# for the symbol and asks the config gate once per (strategy, mode), and
# that gate stats data/learning/memory.json -- measured 7.5 s for four
# symbols on this machine. Config does not change inside a run, so the
# answer is cached; paying that every minute would repeat the mistake the
# phase panel made.
_ROSTER_TTL_SECONDS = 600.0
_ROSTER_CACHE = {}


def _rows(path, limit_bytes=None):
    """Parsed rows from a JSONL file, skipping lines that will not parse.

    A truncated write leaves one bad line (measured: 1 in 18,991);
    dropping it must not blank the panel.
    """
    try:
        if not path.exists():
            return []
        if limit_bytes:
            with path.open("rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                handle.seek(max(0, size - limit_bytes))
                lines = handle.read().splitlines()[1:]
        else:
            lines = path.read_bytes().splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except (ValueError, UnicodeDecodeError):
            continue
    return rows


def _ts(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _approved_roster(symbols):
    """{symbol: {mode: [enabled strategies]}} from the real config gate."""

    key = tuple(sorted(symbols))
    hit = _ROSTER_CACHE.get(key)
    if hit is not None and time.monotonic() - hit[0] < _ROSTER_TTL_SECONDS:
        return hit[1]

    from config.strategy_config import _paused_strategies, is_strategy_enabled
    from strategy.registry import base_strategy_name, classes_for_symbol

    paused = _paused_strategies()
    approved = {}
    for symbol in key:
        per_mode = {}
        try:
            names = [
                base_strategy_name(s.name) for s in classes_for_symbol(symbol)
            ]
        except Exception:  # noqa: BLE001 - roster is advisory here
            names = []
        for mode in _MODES:
            try:
                per_mode[mode] = [
                    name
                    for name in dict.fromkeys(names)
                    if is_strategy_enabled(symbol, name, mode, paused=paused)
                ]
            except Exception:  # noqa: BLE001
                per_mode[mode] = []
        approved[symbol] = per_mode

    _ROSTER_CACHE[key] = (time.monotonic(), approved)
    return approved


def snapshot():
    """Everything the panel renders. Cheap enough for a 60 s refresh."""

    trades = _rows(TRADES_PATH)
    trace = _rows(TRACE_PATH, TRACE_TAIL_BYTES)

    latest = {}
    for row in trades:
        if row.get("id") is not None:
            latest[row["id"]] = row
    book = list(latest.values())
    closed = [t for t in book if t.get("closed_at")]
    still_open = [t for t in book if not t.get("closed_at")]

    stamps = [
        stamp
        for stamp in (
            [_ts(t.get("opened_at")) for t in trades]
            + [_ts(r.get("ts")) for r in trace[:1]]
        )
        if stamp is not None
    ]
    since = min(stamps) if stamps else None
    now = datetime.now(timezone.utc)

    outcomes = Counter(str(r.get("outcome")) for r in trace)
    gates = Counter(str(r.get("gate")) for r in trace if r.get("gate"))
    confidences = sorted(
        r["confidence"]
        for r in trace
        if isinstance(r.get("confidence"), (int, float))
    )

    floor = None
    try:
        from decision.collection_mode import collection_confidence_floor

        floors = [
            collection_confidence_floor(sym, "X-Pullback")
            for sym in {r.get("symbol") for r in trace if r.get("symbol")}
        ]
        floor = max(floors) if floors else None
    except Exception:  # noqa: BLE001
        floor = None

    per_symbol = {}
    for row in trace:
        entry = per_symbol.setdefault(
            str(row.get("symbol")),
            {"ticks": 0, "entered": 0, "refused": 0},
        )
        entry["ticks"] += 1
        if row.get("outcome") == "ENTERED":
            entry["entered"] += 1
        elif row.get("outcome") == "REFUSED":
            entry["refused"] += 1

    capital_base = balance = realised = None
    try:
        from app.services.paper_trading_service import paper_trading_service

        snap = paper_trading_service.snapshot()
        capital_base = paper_trading_service.engine.initial_balance
        balance = snap.balance
        realised = snap.realized_pnl
    except Exception:  # noqa: BLE001 - panel must render without the engine
        pass

    symbols = {sym for sym in per_symbol if sym != "None"}

    return {
        "since": since,
        "days": (now - since).total_seconds() / 86400.0 if since else None,
        "now": now,
        "ticks": len(trace),
        "entered": outcomes.get("ENTERED", 0),
        "refused": outcomes.get("REFUSED", 0),
        "gates": gates,
        "median_confidence": (
            confidences[len(confidences) // 2] if confidences else None
        ),
        "floor": floor,
        "per_symbol": per_symbol,
        "approved": _approved_roster(symbols),
        "capital_base": capital_base,
        "balance": balance,
        "realised": realised,
        "open": len(still_open),
        "closed": len(closed),
        "last_tick": _ts(trace[-1].get("ts")) if trace else None,
    }
