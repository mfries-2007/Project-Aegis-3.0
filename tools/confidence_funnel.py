"""Confidence-funnel audit — where does a BTC/ETH cell lose its 20 trades?

The 20-trade minimum on a per-(strategy, regime, symbol) cell is a
deliberate statistical floor, not bureaucracy: below 20 the binomial
confidence interval on a win rate is wider than the effect being
claimed, so a verdict at n=6 is noise wearing a lab coat.

But the floor is only useful if cells can actually REACH it. Round 7's
legs closed 10-16 trades TOTAL across every strategy, so not one cell
can clear 20 and no strategy has ever earned an honest verdict. This
tool answers the question the config numbers cannot: at each stage
of the funnel, how many candidates were lost and why?

    python -m tools.confidence_funnel --symbol BTCUSD --mode SCALP
    python -m tools.confidence_funnel --sweep-floors

Stages, in the order strategy/strategy_engine.py applies them:

    evaluated     strategy ran and returned a result
    signal        result was a BUY/SELL with a usable confidence
    regime_ok     not blocked by regime conflict / TRANSITION
    floor_ok      cleared the per-strategy min_confidence floor
    post_learning survived ML / evidence / decay dampening
    candidate     reached the engine's candidate list

The floor is the interesting stage: it is the only one a human set,
and it is where a badly-scaled score range silently deletes a strategy.

Read-only: this never writes an export, never registers an
experiment, never touches the round folder. Safe to run while a round
is in flight.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Set before the decision layer imports: backtest=True flips the debug
# gate ON by design (the round .txt logs are the evidence trail), and
# an audit that drowns in per-candle blocks is unreadable. AEGIS_QUIET
# does not change any decision — only whether it prints.
os.environ.setdefault("AEGIS_QUIET", "1")

from config.instruments import fee_rate  # noqa: E402
from config.strategy_config import (  # noqa: E402
    get_min_confidence,
    get_regime_multiplier,
    get_symbol_config,
    is_strategy_enabled,
)
from strategy.helpers import upper  # noqa: E402

# The floor every verdict gate needs.
VERDICT_MIN_TRADES = 20


def audit(symbol, mode, candles, stride=1):
    """Run the strategy engine over a candle slice, counting losses.

    Two passes per candle, because the gate funnel and the SCORE RANGE
    are different questions and the second one is the one that gets
    strategy rescaling wrong:

    1. ``StrategyEngine.evaluate`` gives the gate funnel — which stage
       rejected which candidate, with post-multiplier confidence.
    2. Each enabled strategy class is then called directly, giving the
       RAW score the strategy itself assigns. Without this, a strategy
       whose scores never reach its floor is invisible: its rows all
       carry confidence 0 (the engine zeroes invalid rows), so the
       histogram looks like "the strategy never fires" when the truth
       is "the strategy fires constantly and is always rejected".
    """
    from app.services.analysis_service import AnalysisService
    from strategy.registry import classes_for_symbol
    from strategy.strategy_engine import StrategyEngine

    analysis_service = AnalysisService()
    engine = StrategyEngine(symbol)
    classes = classes_for_symbol(symbol)

    stages = Counter()
    by_strategy = defaultdict(Counter)
    # gate_name -> raw score the strategy itself assigned, regardless
    # of whether the engine later accepted it.
    raw_scores = defaultdict(list)
    fired_scores = defaultdict(list)
    silent = Counter()
    silent_reasons = Counter()
    reason_counts = Counter()
    blocked_examples = defaultdict(list)

    for index in range(0, len(candles), stride):
        window = candles[max(0, index - 1500) : index + 1]
        if len(window) < 60:
            continue
        result = analysis_service.analyze(
            window,
            balance=50,
            position=None,
            timeframe="1m",
            symbol=symbol,
            higher_timeframes=(),
            trade_mode=mode,
            backtest=True,
        )
        # Drive StrategyEngine directly rather than reading the
        # decision dict: DecisionEngine consumes the strategy list and
        # does not re-expose it, and going around it also skips the
        # filter/confluence layers, which is what this audit needs —
        # the funnel ENDS at the strategy layer's own gates.
        analysis = result.get("analysis") or {}
        analysis.setdefault("trade_mode", mode)
        # The inner analysis dict carries candles/indicators/regime but
        # NOT price or symbol. Strategies resolve price through
        # helpers.resolve_price(analysis), which returns None without
        # it - so every strategy returned "No price" and the funnel
        # reported 0/0/0/0 on every leg. The live path gets these from
        # DecisionEngine's own framing; this tool drives
        # StrategyEngine directly and has to supply them itself.
        analysis.setdefault("price", result.get("price"))
        analysis.setdefault("symbol", symbol)

        # --- pass 2: raw scores, before any gate ---
        for strategy in classes:
            gate = _base_name(strategy.name)
            if not is_strategy_enabled(symbol, gate, mode):
                continue
            try:
                raw = strategy.evaluate(analysis)
            except Exception:  # noqa: BLE001 - audit must not die
                continue
            score = raw.get("confidence")
            if score is None:
                continue
            signalled = bool(raw.get("valid")) and (
                raw.get("side") in ("BUY", "SELL")
            )
            if signalled:
                fired_scores[gate].append(int(score))
            else:
                # A strategy that returned confidence 0 because it saw
                # no setup is NOT a scaling problem — it is a signal
                # problem, and lumping the two together hides which.
                silent[gate] += 1
                silent_reasons[f"{gate}: {raw.get('reason')}"] += 1
                continue
            raw_scores[gate].append(int(score))

        outcome = engine.evaluate(analysis, symbol=symbol)
        rows = outcome.get("strategies") or []
        for row in rows:
            name = row.get("strategy")
            if not name:
                continue
            gate = _base_name(name)
            stages["evaluated"] += 1
            by_strategy[gate]["evaluated"] += 1

            side = row.get("side")
            raw_confidence = row.get("pre_learning_confidence")
            if raw_confidence is None:
                raw_confidence = row.get("confidence")

            if side not in ("BUY", "SELL"):
                by_strategy[gate]["no_signal"] += 1
                reason_counts[f"no signal: {row.get('reason')}"] += 1
                continue
            stages["signal"] += 1

            if not row.get("valid"):
                by_strategy[gate]["invalid"] += 1
                reason_counts[f"{gate}: {row.get('reason')}"] += 1
                _remember(blocked_examples, gate, row)
                continue
            stages["regime_ok"] += 1

            floor = get_min_confidence(symbol, gate)
            if int(raw_confidence or 0) < floor:
                stages["lost_at_floor"] += 1
                by_strategy[gate]["lost_at_floor"] += 1
                reason_counts[
                    f"{gate}: below floor {floor}"
                ] += 1
                _remember(blocked_examples, gate, row)
                continue
            stages["floor_ok"] += 1
            by_strategy[gate]["floor_ok"] += 1

        if outcome.get("candidates"):
            stages["candidate"] += 1

    return {
        "symbol": symbol,
        "mode": mode,
        "candles": len(candles),
        "stride": stride,
        "samples": len(range(0, len(candles), stride)),
        "stages": stages,
        "by_strategy": by_strategy,
        "raw_scores": raw_scores,
        "fired_scores": fired_scores,
        "silent": silent,
        "silent_reasons": silent_reasons,
        "reason_counts": reason_counts,
        "blocked_examples": blocked_examples,
    }


def _base_name(name):
    from strategy.registry import base_strategy_name

    return base_strategy_name(name)


def _remember(store, gate, row):
    store[gate].append(
        {
            "confidence": row.get("confidence"),
            "pre_learning_confidence": row.get(
                "pre_learning_confidence"
            ),
            "regime_multiplier": row.get("regime_multiplier"),
            "side": row.get("side"),
            "reason": row.get("reason"),
        }
    )


def print_report(result, show_examples=3):
    symbol = result["symbol"]
    mode = result["mode"]
    stages = result["stages"]
    print("=" * 74)
    print(
        f"CONFIDENCE FUNNEL — {symbol} {mode}  "
        f"({result['samples']} decision samples over {result['candles']} candles)"
    )
    print("=" * 74)

    order = (
        ("evaluated", "strategy ran"),
        ("signal", "produced BUY/SELL"),
        ("regime_ok", "passed regime gate"),
        ("floor_ok", "cleared confidence floor"),
        ("lost_at_floor", "LOST AT FLOOR"),
        ("candidate", "candles with >=1 candidate"),
    )
    print()
    print(f"  {'stage':<28}{'count':>10}")
    print(f"  {'-' * 38}")
    for key, label in order:
        print(f"  {label:<28}{stages.get(key, 0):>10}")

    evaluated = stages.get("evaluated", 0)
    survived = stages.get("floor_ok", 0)
    if evaluated:
        print()
        print(
            f"  survival: {survived}/{evaluated} = "
            f"{100.0 * survived / evaluated:.2f}% of strategy evaluations "
            f"clear the floor"
        )

    print()
    print("  --- per strategy ---")
    print(
        f"    {'strategy':<24}{'floor':>6}{'evals':>7}{'lost':>6}"
        f"{'kept':>6}{'fired':>7}{'silent':>8}{'score range':>14}"
        f"{'head':>6}{'>=floor':>8}"
    )
    print(f"    {'-' * 86}")
    rows = []
    for gate, counter in result["by_strategy"].items():
        floor = get_min_confidence(symbol, gate)
        scores = result["raw_scores"].get(gate) or []
        if scores:
            lo, hi = min(scores), max(scores)
            band = f"{lo}-{hi}"
            headroom = hi - floor
            above = sum(1 for s in scores if s >= floor)
            at_floor = sum(1 for s in scores if s == floor)
            top_share = sum(
                1 for s in scores if s == hi
            ) / len(scores)
        else:
            band = "-"
            headroom = None
            above = 0
            at_floor = 0
            top_share = 0.0
        rows.append(
            {
                "gate": gate,
                "floor": floor,
                "evaluated": counter.get("evaluated", 0),
                "lost_at_floor": counter.get("lost_at_floor", 0),
                "floor_ok": counter.get("floor_ok", 0),
                "band": band,
                "headroom": headroom,
                "above": above,
                "at_floor": at_floor,
                "top_share": top_share,
                "scored": len(scores),
            }
        )
    for row in sorted(rows, key=lambda r: r["gate"]):
        flag = ""
        headroom = row["headroom"]
        fired = len(result["fired_scores"].get(row["gate"]) or [])
        silent_count = result["silent"].get(row["gate"], 0)
        if fired == 0:
            flag = " NEVER FIRES (signal problem, not scaling)"
        elif headroom is not None and headroom < 0:
            # The gate is `confidence < threshold` -> reject, so a
            # score EQUAL to the floor still passes. Headroom 0 is a
            # single-point pass, not a guaranteed failure; only
            # negative headroom is structural.
            flag = " CANNOT PASS"
        elif headroom == 0:
            flag = " passes only at exactly its own max"
        elif headroom is not None and 0 < headroom < 5:
            flag = " razor thin"
        print(
            f"    {row['gate'][:24]:<24}{row['floor']:>6}"
            f"{row['evaluated']:>7}{row['lost_at_floor']:>6}"
            f"{row['floor_ok']:>6}{fired:>7}{silent_count:>8}"
            f"{row['band']:>14}"
            f"{(headroom if headroom is not None else 0):>6}"
            f"{row['above']:>8}{flag}"
        )

    starved = [
        r for r in rows
        if len(result["fired_scores"].get(r["gate"]) or []) > 0
        and r["headroom"] is not None
        and r["headroom"] < 0
    ]
    if starved:
        print()
        print(
            f"  !! {len(starved)} strateg{'y' if len(starved) == 1 else 'ies'} "
            f"FIRE but CANNOT EVER clear its own floor: the strategy's "
            f"highest score it has ever produced is at or below its "
            f"threshold, so it contributes ZERO trades by construction."
        )
        for row in starved:
            hi = row["band"].split("-")[-1]
            print(
                f"     {row['gate']}: fires {len(result['fired_scores'].get(row['gate']))}x, "
                f"best score {hi}, floor {row['floor']} -> headroom "
                f"{int(hi) - row['floor']:+d}"
            )
    never = [
        r for r in rows
        if not (result["fired_scores"].get(r["gate"]) or [])
    ]
    if never:
        print()
        print(
            f"  ?? {len(never)} strateg{'y' if len(never) == 1 else 'ies'} "
            f"never produced a valid signal on this slice — a separate "
            f"problem from the floor. Their confidence floor is not "
            f"what is blocking them."
        )
    tight = [
        r for r in rows
        if r["headroom"] is not None and 0 <= r["headroom"] < 5
    ]
    if tight:
        print()
        print(
            f"  !! {len(tight)} more strateg"
            f"{'y' if len(tight) == 1 else 'ies'} have under 5 points of "
            f"headroom — a single scoring tweak can silence them."
        )

    print()
    print("  --- top blocking reasons ---")
    for reason, count in result["reason_counts"].most_common(8):
        print(f"    {count:>8}  {reason[:60]}")

    if result["silent_reasons"]:
        print()
        print("  --- why strategies stayed silent ---")
        for reason, count in result["silent_reasons"].most_common(8):
            print(f"    {count:>8}  {reason[:60]}")

    if show_examples and result["blocked_examples"]:
        print()
        print("  --- sample blocked candidates ---")
        for gate, examples in list(result["blocked_examples"].items()):
            if not examples:
                continue
            print(f"    {gate}:")
            for example in examples[-show_examples:]:
                print(f"      {example}")


def sweep_floors(symbol, mode, candles, stride=1, deltas=(-15, -10, -5, 0, 5)):
    """How many candidates clear at each floor, for the live range.

    Answers "can this cell reach 20 trades" without editing config.
    """
    base = audit(symbol, mode, candles, stride=stride)
    evaluated = base["stages"].get("evaluated", 0)
    print()
    print("=" * 74)
    print(f"FLOOR SWEEP — {symbol} {mode}")
    header = "".join(
        f"{('+' + str(d)) if d >= 0 else str(d):>9}" for d in deltas
    )
    print(f"  {'strategy':<26}{'floor':>6}{header}")
    print(f"  {'-' * (32 + 9 * len(deltas))}")
    for gate in sorted(base["raw_scores"]):
        floor = get_min_confidence(symbol, gate)
        scores = base["raw_scores"].get(gate) or []
        if not scores:
            continue
        cells = ""
        for delta in deltas:
            target = floor + delta
            cells += f"{sum(1 for s in scores if s >= target):>9}"
        print(f"  {gate[:26]:<26}{floor:>6}{cells}")
    print()
    print(
        "  counts are RAW strategy scores at or above the shifted "
        f"floor; {evaluated} total strategy evaluations on this slice"
    )
    print(
        f"  fee wall reference: taker round-trip "
        f"{100 * 2 * fee_rate(symbol, 'taker'):.4f}% of price"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SCALP")
    parser.add_argument(
        "--candles", type=int, default=4000,
        help="slice size (small while a round is in flight)",
    )
    parser.add_argument(
        "--stride", type=int, default=1,
        help="evaluate every Nth candle (RAM discipline)",
    )
    parser.add_argument("--sweep-floors", action="store_true")
    parser.add_argument("--examples", type=int, default=3)
    args = parser.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(
        symbol=args.symbol, resolution="1m"
    )
    if not candles:
        print(f"no candles for {args.symbol}")
        return 1
    candles = candles[-args.candles :]

    print(
        f"Auditing {args.symbol} {args.mode} on {len(candles)} candles "
        f"(stride {args.stride})..."
    )
    result = audit(args.symbol, args.mode, candles, stride=args.stride)
    print_report(result, show_examples=args.examples)
    if args.sweep_floors:
        sweep_floors(
            args.symbol, args.mode, candles, stride=args.stride
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
