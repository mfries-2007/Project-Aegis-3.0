"""Downstream funnel — why `execution_ready` is 0 when signals clear 70.

THE QUESTION
------------
`tools/valid_gate_diagnosis.py` watches the STRATEGY layer and answers "why
is `valid` False". The live blocker (docs/XRP_REAL_MONEY_STATUS_2026_10_10.md)
is different: XRP runs reach confidence 76-78 (>= the 70/75 floors) yet
`execution_ready` is 0 in every recorded run. So candidates clear the
strategy + confidence layer and then die AFTER it — verdict tier,
confirmations, or the (now-live) liquidation veto. None of that is
instrumented. This tool watches the DECISION output and attributes every
non-ready tick to the FIRST downstream gate that consumed it.

WHY READ THE DECISION DICT, NOT RE-RUN GATES
--------------------------------------------
`AnalysisService.analyze()` returns the full `decision` including
`trade_candidate`, which already carries every field the chain computes:
`valid`, `verdict`, `execution_ready`, `liquidation_veto`,
`liquidation_leverage`, `affordable`, `confirmations`, `confidence`, `side`.
Reading those measures the system that actually trades; re-deriving them here
would measure a different one.

SAFETY
------
`analyze(..., backtest=True)` is passed, the same flag valid_gate_diagnosis
uses: it guarantees the automation/order path is never reached, so this tool
cannot place an order or touch live money regardless of the DEMO toggle or
the ARM state. READ-ONLY by construction.

THE DOWNSTREAM STAGES (a candidate is attributed to the FIRST one that
consumes it; every tick lands in exactly one bucket):
  1. no_valid_candidate       strategy/candidate layer: valid is False
  2. verdict_not_grade       valid, but verdict not in {EXECUTE,HIGH
                              CONVICTION,GOOD} (quality/edge/risk)
  3. confirmations_incomplete valid + grade, but trigger/volume/mtf set is
                              incomplete for the mode
  4. liquidation_veto        valid + grade + confirmations, but the stop is
                              outside liquidation at the resolved leverage
  5. execution_ready         survived the whole chain — the only bucket that
                              can reach an order

Usage:
    python -X utf8 -m tools.execution_ready_diagnosis --symbol XRPUSD \\
        --mode SWING --balance 0.40 --candles 3000 --stride 4
"""

from __future__ import annotations

import argparse
import collections
from datetime import datetime, timezone
import contextlib
import io
import os
import time

from config.strategy_config import normalize_symbol
from tools import diagnosis_context


STAGES = (
    "no_valid_candidate",
    "verdict_not_grade",
    "confirmations_incomplete",
    "liquidation_veto",
    "execution_ready",
    "analysis_error",
)

# Condition name lookup per the roadmap's six-condition vocabulary
CONDITION_NAMES = ("TRENDING_BULL", "TRENDING_BEAR", "RANGING_LOW_VOL", "RANGING_HIGH_VOL", "VOLATILE", "TRANSITION")
GRADE_VERDICTS = ("EXECUTE", "HIGH CONVICTION", "GOOD")

def _classify_condition(candidate, mode):
    """Map the candidate's market regime onto the roadmap's six condition names."""
    # We need the regime information from the analysis or metadata.
    # The candidate carries regime/strength/volatility from decision.market_regime
    # This tool receives the full analysis bundle; we derive from the trade_candidate
    # which was classified under decision_engine.py's _classify (the downstream gate).
    regime = candidate.get("regime")
    if regime is None:
        return None
    # Map engine regime -> roadmap condition
    if regime == "TRENDING_BULL":
        return "TRENDING_BULL"
    elif regime == "TRENDING_BEAR":
        return "TRENDING_BEAR"
    elif regime == "RANGING":
        # We need ATR % to split low vs high vol - use ATR_pct if available
        atr_pct = candidate.get("atr_pct")
        if atr_pct is None:
            return "RANGING_LOW_VOL"  # default safe split
        # Median split: conditions with ATR above median are high vol
        # We approximate: if atr_pct > 0.02 (2% of price), treat as HIGH
        if atr_pct > 0.02:
            return "RANGING_HIGH_VOL"
        return "RANGING_LOW_VOL"
    elif regime == "VOLATILE":
        return "VOLATILE"
    else:
        # UNKNOWN or TRANSITION bucket
        return "TRANSITION"

def _classify(candidate, mode):
    """First downstream gate that consumes one tick's candidate."""
    if not isinstance(candidate, dict):
        return "analysis_error", None
    if not candidate.get("valid"):
        return "no_valid_candidate", None
    if str(candidate.get("verdict", "")).upper() not in GRADE_VERDICTS:
        return "verdict_not_grade", None

    # Confirmations the chain requires for THIS mode (decision_engine.py
    # 1580-1596): SCALP needs trigger & (volume|mtf); SWING needs all three.
    conf = candidate.get("confirmations") or {}
    if not isinstance(conf, dict):
        conf = {}
    trigger = bool(conf.get("trigger"))
    volume = bool(conf.get("volume"))
    mtf = bool(conf.get("mtf"))
    if str(mode).upper() == "SCALP":
        confirmed = trigger and (volume or mtf)
    else:
        confirmed = trigger and volume and mtf
    if not confirmed:
        return "confirmations_incomplete", None

    if candidate.get("liquidation_veto"):
        return "liquidation_veto", None

    # Condition label: map regime to roadmap vocabulary
    condition = _classify_condition(candidate, mode)
    return "execution_ready", condition


def _classify_condition(candidate, mode):
    """Map the candidate's market regime onto the roadmap's six condition names."""
    regime = candidate.get("regime")
    if regime is None:
        return None
    if regime == "TRENDING_BULL":
        return "TRENDING_BULL"
    elif regime == "TRENDING_BEAR":
        return "TRENDING_BEAR"
    elif regime == "RANGING":
        atr_pct = candidate.get("atr_pct")
        if atr_pct is None:
            return "RANGING_LOW_VOL"
        if atr_pct > 0.02:
            return "RANGING_HIGH_VOL"
        return "RANGING_LOW_VOL"
    elif regime == "VOLATILE":
        return "VOLATILE"
    else:
        return "TRANSITION"


def main():
    # The engines keep their verbose analysis blocks ON under
    # backtest=True (decision/debug_gate.py). This tool only wants the
    # funnel, so stand the blocks down with the documented gate.
    os.environ["AEGIS_QUIET"] = "1"

    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="XRPUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--candles", type=int, default=3000)
    parser.add_argument("--stride", type=int, default=4)
    parser.add_argument("--balance", type=float, default=0.40)
    args = parser.parse_args()

    symbol = normalize_symbol(args.symbol)

    from app.services.analysis_service import AnalysisService
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        print("no candles for", symbol)
        return 1
    candles = candles[-args.candles :]

    analysis_service = AnalysisService()

    # PRODUCTION PARITY: both real callers (always_on_scanner,
    # terminal_state_service) pass higher_timeframes, and this tool did
    # not -- so MTF was pinned false here and this funnel reported
    # `confirmations_incomplete` for a gate no tick could clear. See
    # tools/diagnosis_context.py for the measurement that exposed it.
    archives = diagnosis_context.load_archives(CandleService(), symbol)
    if not all(archives.values()):
        print(f"{symbol}: no 5m/15m archive -- MTF cannot be measured here")

    counts = collections.Counter()
    condition_counts = {stage: collections.Counter() for stage in STAGES}
    confidences_ready = []
    ready_stamps = []
    ready_condition_labels = []  # (timestamp, condition) pairs for ready ticks
    leverage_seen = collections.Counter()
    ceiling_seen = collections.Counter()
    liquidation_reasons = collections.Counter()
    verdict_names = collections.Counter()

    started = time.perf_counter()
    ticks = 0
    for index in range(100, len(candles), args.stride):
        window = candles[max(0, index + 1 - 1500) : index + 1]
        if len(window) < 100:
            continue
        # Analyze() prints a per-tick debug block (the p() calls inside the
        # decision engine fire whenever backtest=True, which this tool passes
        # to guarantee the order path is never reached). 3000 candles at
        # stride 4 is ~725 of those blocks, which drowns the summary and
        # slows the run. Silence ONLY the analysis call; the funnel printout
        # below is unaffected because it runs after the redirect unwinds.
        higher = diagnosis_context.summaries(
            analysis_service, symbol, archives,
            int(window[-1].get("time") or 0),
        )
        with contextlib.redirect_stdout(io.StringIO()):
            bundle = analysis_service.analyze(
                window,
                balance=args.balance,
                symbol=symbol,
                trade_mode=args.mode,
                backtest=True,  # never reaches the order path
                timeframe="1m",
                higher_timeframes=higher,
            )

        decision = bundle.get("decision") or {}
        candidate = decision.get("trade_candidate") or {}
        ticks += 1

        stage, condition = _classify(candidate, args.mode)
        counts[stage] += 1
        if condition is not None:
            condition_counts[stage][condition] += 1

        verdict_names[str(candidate.get("verdict", ""))] += 1
        if stage == "execution_ready":
            confidences_ready.append(candidate.get("confidence"))
            ready_stamps.append(int(window[-1].get("time") or 0))
            ready_condition_labels.append((int(window[-1].get("time") or 0), condition))
            # Go/No-Go criterion #1 is "on >=3 SEPARATE DAYS", so the            # instant is part of the result, not decoration. A count            # without its dates cannot answer the criterion, and three            # ready ticks inside one hour are one day, not three.        if stage == "liquidation_veto":
            lev = candidate.get("liquidation_leverage")
            if lev is not None:
                leverage_seen[str(lev)] += 1
            check = candidate.get("liquidation_check") or {}
            ceiling = check.get("safe_leverage_ceiling")
            if ceiling is not None:
                ceiling_seen[f"{float(ceiling):.2f}"] += 1
            for reason in (check.get("reasons") or [])[:1]:
                liquidation_reasons[str(reason)[:90]] += 1

    elapsed = time.perf_counter() - started
    total = sum(counts.get(s, 0) for s in STAGES)

    print(f"\n{'=' * 72}")
    if ready_stamps:
        # Separate days count
        days = sorted({
            datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
            for stamp in ready_stamps
        })
        print(f"READY TICKS on {len(days)} separate day(s): "
              f"{', '.join(days)}")
        # Condition breakdown per day
        day_conditions = {}
        for ts, cond in ready_condition_labels:
            day = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
            if day not in day_conditions:
                day_conditions[day] = collections.Counter()
            day_conditions[day][cond] += 1
        for day in sorted(day_conditions.keys()):
            conds = day_conditions[day]
            cond_str = ", ".join(f"{c}: {n}" for c, n in sorted(conds.items()))
            print(f"  {day}: conditions {cond_str}")
        # All ready timestamps with conditions
        stamps = sorted({
            datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d %H:%M")
            for stamp in ready_stamps        })
        print("  at: " + ", ".join(stamps[:20]))
    else:
        print("READY TICKS: none -- no day to count")
    # Go/No-Go criterion summary
    if ready_stamps:
        days_unique = len({datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") for ts in ready_stamps})
        meets_go_no_go = days_unique >= 3
        print(f"Go/No-Go criterion #1: {"MET" if meets_go_no_go else "NOT MET"} ({days_unique} separate days of readiness, need >=3)")
    else:
        print(f"Go/No-Go criterion #1: NOT MET (0 days of readiness)")

    print(f"EXECUTION-READY DIAGNOSIS — {symbol} {args.mode} "
          f"(balance {args.balance})")
    print(f"{len(candles)} candles, stride {args.stride}, "
          f"{ticks} ticks analysed in {elapsed:.1f}s")
    span_days = (
        (int(candles[-1]["time"]) - int(candles[0]["time"])) / 86400.0
        if len(candles) > 1 else 0.0    )
    print(f"window: {span_days:.1f} days; criterion needs >=3 SEPARATE days")
    if span_days < 3.0:
        print(
            "  WINDOW TOO SHORT: a 0-ready result cannot establish "
            "anything about a >=3-day criterion."        )
    if args.stride > 1:
        print(
            f"  SPARSE SAMPLING: stride {args.stride} samples 1 minute "
            f"in {args.stride}; a single-bar ready tick can be missed. "
            "Use --stride 1 to measure production cadence."        )
    print(f"{'=' * 72}\n")

    print("DOWNSTREAM FUNNEL (first gate that consumed each tick)")
    print(f"  {'stage':26s} {'count':>8s} {'share':>8s}")
    print(f"  {'-' * 26} {'-' * 8} {'-' * 8}")
    for stage in STAGES:
        n = counts.get(stage, 0)
        share = (100.0 * n / total) if total else 0.0
        # Include condition breakdown if available
        cond_info = ""
        if stage in condition_counts and sum(condition_counts[stage].values()) > 0:
            top_cond = condition_counts[stage].most_common(1)[0]
            cond_info = f" (top: {top_cond[0]} {top_cond[1]})"
        bar = "#" * int(share / 2)
        print(f"  {stage:26s} {n:8d} {share:7.1f}%{cond_info}  {bar}")
    if total:
        print(f"  {'-' * 26} {'-' * 8} {'-' * 8}")
        print(f"  {'TOTAL':26s} {total:8d}")
    print()

    if confidences_ready:
        ordered = sorted(confidences_ready)
        print(f"EXECUTION-READY ticks: {len(ordered)} "
              f"(confidence min {ordered[0]}, max {ordered[-1]})")
    else:
        print("EXECUTION-READY ticks: 0")
    print()

    print("VERDICT DISTRIBUTION (candidate.verdict across all ticks)")
    for name, n in verdict_names.most_common(10):
        print(f"  {n:7d}  {name!r}")
    print()

    if leverage_seen:
        print("LIQUIDATION-VETOED leverage resolved vs the chain's ceiling")
        for lev, n in leverage_seen.most_common():
            print(f"  resolved_leverage={lev}: {n}")
        for ceil, n in ceiling_seen.most_common():
            print(f"  safe_leverage_ceiling={ceil}: {n}")
        if liquidation_reasons:
            print("  top veto reason:")
            for reason, n in liquidation_reasons.most_common(3):
                print(f"    {n:6d}  {reason}")
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())



