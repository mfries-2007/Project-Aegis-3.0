"""Per-stage confidence trace — one record per fired signal.

The problem
-----------
Confidence is mutated at six places between a strategy deciding it likes a
setup and the engine deciding to trade it:

    scorer total -> regime multiplier -> per-strategy FLOOR
                 -> ML dampen -> regime-evidence dampen -> decay dampen
                 -> combined learning floor

Every one of those can move the number DOWN, and the FUNNEL only records
which stage REJECTED a candidate — never what each stage contributed to
the ones that survived. So a signal that scored 85 and traded at 61 is
indistinguishable from one that scored 61 and traded at 61, and the
scorer's own composition (which component earned the 85) is discarded
the moment `evaluate()` returns.

That is precisely the information needed to answer "is the confidence
floor set correctly", and it was being thrown away. Hence this trace.

What one record contains
------------------------
    components   the scorer's own breakdown, e.g. {breakout: 45,
                 adx_support: 15, adx_strong: 7}
    stages       every mutation in order, each with its input, its
                 output, and the multiplier or threshold responsible

so a single fired signal answers: which component carried it, what each
stage took away, and exactly how close it came to the floor.

Cost when disabled
------------------
`record()` is one env lookup and a return. The engine calls it on every
evaluated strategy, so the disabled path must stay free — this is called
from the hot loop of both the scanner and every backtest candle. The
env var is read once and cached; flipping it at runtime requires the
`reset()` that the tool and tests call.

Usage
-----
    AEGIS_CONFIDENCE_TRACE=1 python -m tools.confidence_calibration --symbol BTCUSD
    python -m decision.confidence_trace --summarize

Writes JSONL to data/analysis/confidence_trace.jsonl. Read-only with
respect to trading state: tracing a signal never changes its fate,
because the trail is assembled from values the engine already computed.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

TRACE_ENV = "AEGIS_CONFIDENCE_TRACE"
DEFAULT_PATH = Path("data") / "analysis" / "confidence_trace.jsonl"

_lock = threading.Lock()
_enabled = None
_count = 0


def _truthy(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def enabled():
    """True when tracing is on. Cached — call reset() after changing env."""
    global _enabled
    if _enabled is None:
        _enabled = _truthy(os.environ.get(TRACE_ENV))
    return _enabled


def reset():
    """Forget the cached enable flag (tests and the CLI use this)."""
    global _enabled, _count
    _enabled = None
    _count = 0


def path():
    raw = os.environ.get("AEGIS_CONFIDENCE_TRACE_PATH", "").strip()
    return Path(raw) if raw else DEFAULT_PATH


def _snapshot_multiplier(normalized, key):
    value = normalized.get(key)
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def build_entry(
    *,
    normalized,
    strategy_name,
    gate_name,
    symbol,
    trade_mode,
    regime,
    raw_confidence,
    threshold,
    parts=None,
    context=None,
):
    """Assemble one trace record from a normalized engine result.

    `raw_confidence` is the scorer's own total as the strategy produced
    it, captured BEFORE the regime multiplier so the two can be told
    apart. Everything else is read off the normalized dict the engine has
    already built, so this adds no computation to the hot path.
    """
    stages = []
    current = raw_confidence

    regime_mult = _snapshot_multiplier(normalized, "regime_multiplier")
    after_regime = normalized.get("pre_learning_confidence")
    if regime_mult is not None and regime_mult != 1.0:
        stages.append(
            {
                "stage": "regime_multiplier",
                "factor": regime_mult,
                "in": current,
                "out": after_regime,
            }
        )
        current = after_regime

    stages.append(
        {
            "stage": "confidence_floor",
            "threshold": threshold,
            "in": current,
            "out": current,
            "passed": None if threshold is None else current >= threshold,
            "margin": None if threshold is None else current - threshold,
        }
    )

    for key, label in (
        ("ml_multiplier", "ml_dampen"),
        ("evidence_multiplier", "evidence_dampen"),
        ("decay_multiplier", "decay_dampen"),
    ):
        factor = _snapshot_multiplier(normalized, key)
        if factor is not None and factor < 1.0:
            stages.append(
                {
                    "stage": label,
                    "factor": factor,
                    "in": current,
                    "out": int(round((current or 0) * factor)),
                }
            )
            current = int(round((current or 0) * factor))

    final = normalized.get("confidence")
    entry = {
        "ts": time.time(),
        "symbol": symbol,
        "mode": trade_mode,
        "regime": regime,
        "strategy": strategy_name,
        "gate_name": gate_name,
        "side": normalized.get("side"),
        "valid": bool(normalized.get("valid")),
        "reason": normalized.get("reason", ""),
        "raw_confidence": raw_confidence,
        "final_confidence": final,
        "threshold": threshold,
        "components": dict(parts or {}),
        "terminal": normalized.get("confidence_terminal"),
        "stages": stages,
    }
    if context:
        entry["context"] = context
    return entry


def record(entry):
    """Append one entry. No-op (one env read) when tracing is off."""
    global _count
    if not enabled():
        return False
    target = path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            with target.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, default=str) + "\n")
            _count += 1
    except OSError:
        # Tracing must never break trading: a locked or full disk is not
        # a reason to lose a signal.
        return False
    return True


def count():
    return _count


def read(path_override=None):
    """Read every trace record, skipping any truncated final line."""
    target = Path(path_override) if path_override else path()
    if not target.exists():
        return []
    entries = []
    with target.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--path", default="", help="trace file to read")
    parser.add_argument("--strategy", default="", help="filter by strategy")
    parser.add_argument(
        "--show-components", action="store_true",
        help="print each strategy's mean contribution per component",
    )
    args = parser.parse_args(argv)

    entries = read(args.path or None)
    if args.strategy:
        entries = [e for e in entries if e.get("gate_name") == args.strategy]
    if not entries:
        print("no trace records (is AEGIS_CONFIDENCE_TRACE=1 set?)")
        return 1

    print(f"{len(entries)} traced signals")
    if args.show_components:
        totals = {}
        for entry in entries:
            key = entry.get("gate_name")
            bucket = totals.setdefault(key, {})
            for label, points in (entry.get("components") or {}).items():
                bucket.setdefault(label, []).append(points)
        for key in sorted(totals):
            print(f"  {key}")
            for label in sorted(totals[key]):
                values = totals[key][label]
                fired = sum(1 for v in values if v)
                print(
                    f"    {label:<22} mean {sum(values) / len(values):6.2f}"
                    f"   fired on {fired}/{len(values)} signals"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())