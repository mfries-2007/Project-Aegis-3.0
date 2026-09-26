"""
Legacy learning-record enrichment from signal history.

Early SIGNAL-source learning records were ingested before strategy and
regime were carried through the trade path, so they sit in "unknown"
groups and the evidence table cannot use them. The durable decision
record DOES exist for them: SignalLogger appends every decision — with
strategy, regime, trend/momentum/strength, and indicators — to
data/signals/signals.jsonl.

This module joins stored records back to that history:

    key    = (symbol, side, entry)
    match  = the latest signal with the same key whose time is at or
             before the trade's timestamp (the signal that produced the
             trade), falling back to the key's latest signal when the
             record has no timestamp.

Rules:
- fill-only-missing: a field the record already carries is never
  overwritten (paper records with real decision contexts are untouched);
- idempotent: re-running changes nothing once fields are filled;
- read-only over the signal store — the learning layer never writes to
  trade or signal stores.
"""

import json
from pathlib import Path

from core.paths import DATA_DIR

SIGNALS_PATH = DATA_DIR / "signals" / "signals.jsonl"


def load_signals(path: Path = None) -> list:
    """Every logged signal from the durable signal history."""
    path = Path(path) if path else SIGNALS_PATH
    if not path.exists():
        return []
    signals = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            line = line.strip()
            if line:
                try:
                    signals.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return signals


def _key(symbol, side, entry):
    try:
        entry_key = round(float(entry), 6)
    except (TypeError, ValueError):
        return None
    if not symbol or not side:
        return None
    return (str(symbol).upper(), str(side).upper(), entry_key)


def build_signal_index(signals: list) -> dict:
    """
    Group signals by (symbol, side, entry), each group sorted by time
    ascending. Signals without a usable key are skipped.

    The signals file writes two rows per trade: an OPEN row carrying the
    analysis (and the key) and a later CLOSED "LIFECYCLE" row carrying
    only the outcome ("STOP LOSS"/"TAKE PROFIT"). Each CLOSED row closes
    the most recent unmatched OPEN for its symbol (verified 57/57 on the
    real history), so the walk below attaches every outcome to the
    signal that produced it — that outcome is the exit_reason the
    trainer's barrier weights need.
    """
    index = {}
    pending_outcomes = {}  # symbol -> list of open entries awaiting close
    for signal in signals:
        status = str(signal.get("status") or "").upper()
        outcome = signal.get("outcome")
        if status == "CLOSED" and outcome and not pending_outcomes.get(
            signal.get("symbol")
        ):
            continue  # a close with no open: nothing to attach to
        analysis = signal.get("analysis") or {}
        key = _key(
            signal.get("symbol"),
            signal.get("side"),
            signal.get("entry"),
        )
        if key is None:
            # No key (CLOSED lifecycle rows): attach the outcome to the
            # symbol's most recent unmatched OPEN entry instead.
            if status == "CLOSED" and outcome:
                opens = pending_outcomes.get(signal.get("symbol")) or []
                if opens:
                    opens[-1]["outcome"] = outcome
            continue
        entry = {
            "time": signal.get("time"),
            "strategy": signal.get("strategy"),
            "mode": signal.get("mode"),
            "confidence": signal.get("confidence"),
            "regime": analysis.get("regime"),
            "trend": analysis.get("trend"),
            "momentum": analysis.get("momentum"),
            "strength": analysis.get("strength"),
            "indicators": analysis.get("indicators") or {},
        }
        index.setdefault(key, []).append(entry)
        if status == "OPEN":
            pending_outcomes.setdefault(
                signal.get("symbol"), []
            ).append(entry)
        elif status == "CLOSED" and outcome:
            opens = pending_outcomes.get(signal.get("symbol")) or []
            if opens:
                opens.pop(0)  # FIFO: the open trade this close ends
    for group in index.values():
        group.sort(key=lambda item: item["time"] or "")
    return index


def match_signal(index: dict, symbol, side, entry, at=None):
    """
    The producing signal for a trade: same key, latest time at or before
    `at` (the trade opened at/after its signal). Falls back to the key's
    latest signal when `at` is missing or no candidate precedes it.
    """
    key = _key(symbol, side, entry)
    if key is None:
        return None
    group = index.get(key)
    if not group:
        return None
    if at:
        preceding = [item for item in group if (item["time"] or "") <= at]
        if preceding:
            return preceding[-1]
    return group[-1]


def signal_fields(signal) -> dict:
    """
    Enrichment fields extracted from one matched signal. Only fields the
    record is missing are applied (fill-only-missing is enforced by the
    caller); indicator names map onto the learning schema.
    """
    if not signal:
        return {}
    indicators = signal.get("indicators") or {}
    macd = indicators.get("macd")
    if isinstance(macd, dict):
        macd = macd.get("macd")
    return {
        "strategy": signal.get("strategy"),
        "regime": signal.get("regime"),
        "trend": signal.get("trend"),
        "momentum": signal.get("momentum"),
        "strength": signal.get("strength"),
        "session": signal.get("mode"),
        "confidence": signal.get("confidence"),
        # The matched entry's attached outcome ("STOP LOSS"/"TAKE
        # PROFIT" from its CLOSED lifecycle row) — the trainer's
        # barrier weights key off this.
        "exit_reason": signal.get("outcome"),
        "atr": indicators.get("atr14"),
        "ema20": indicators.get("ema20"),
        "ema50": indicators.get("ema50"),
        "macd": macd,
    }


def is_missing(value) -> bool:
    """Missing means absent OR empty — legacy paper normalizers emit
    empty strings for unknown strategy, which must still be healed."""
    return value is None or value == ""


# Every field signal_fields() can heal (kept in sync with it).
HEALABLE_FIELDS = (
    "strategy",
    "regime",
    "trend",
    "momentum",
    "strength",
    "session",
    "confidence",
    "exit_reason",
    "atr",
    "ema20",
    "ema50",
    "macd",
)


def enrich_record(record: dict, signal) -> bool:
    """
    Fill missing fields on one record from a matched signal, in place.
    Returns True when anything changed. Fill-only-missing: existing
    values (including empty-string-vs-None distinction) are respected —
    a field is filled only when it is None or empty.
    """
    changed = False
    for field, value in signal_fields(signal).items():
        if value is None:
            continue
        if is_missing(record.get(field)):
            record[field] = value
            changed = True
    return changed


def _record_files(base_dir: Path):
    trades_dir = Path(base_dir) / "trades"
    return sorted(trades_dir.glob("*/*.json")) if trades_dir.exists() else []


def enrich_legacy_records(
    base_dir: Path = None,
    signals_path: Path = None,
) -> dict:
    """
    Sweep every stored learning record and backfill missing
    strategy/regime/market-state fields from the signal history.

    Returns {"scanned": n, "enriched": n, "unmatched": n}.
    """
    base_dir = Path(base_dir) if base_dir else DATA_DIR / "learning"
    index = build_signal_index(load_signals(signals_path))

    scanned = enriched = unmatched = 0
    changed_any = False
    for path in _record_files(base_dir):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        scanned += 1
        # Skip only when NOTHING is healable anymore — a record with a
        # strategy but a missing exit_reason still needs the outcome
        # backfilled (barrier weights key off it).
        if not any(
            is_missing(record.get(field)) for field in HEALABLE_FIELDS
        ):
            continue  # fully enriched: nothing to heal
        signal = match_signal(
            index,
            record.get("symbol"),
            record.get("side"),
            record.get("entry"),
            at=record.get("closed_at"),
        )
        if signal is None:
            unmatched += 1
            continue
        if enrich_record(record, signal):
            path.write_text(
                json.dumps(record, sort_keys=True, indent=2),
                encoding="utf-8",
            )
            enriched += 1
            changed_any = True

    return {
        "scanned": scanned,
        "enriched": enriched,
        "unmatched": unmatched,
        "changed_any": changed_any,
    }


def legacy_extra_for(
    index: dict, symbol, side, entry, closed_at=None
) -> dict:
    """
    `extra` dict for build_record() at ingest time: the matched signal's
    fields for a new SIGNAL-source record (only non-None values, so the
    builder defaults keep untouched fields as None).
    """
    signal = match_signal(index, symbol, side, entry, at=closed_at)
    if signal is None:
        return {}
    return {
        field: value
        for field, value in signal_fields(signal).items()
        if value is not None
    }
