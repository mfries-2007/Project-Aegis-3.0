"""
Shadow-mode A/B for the ML multiplier: does it earn its place?

    python -m learning.ml_shadow_harness --symbol ETHUSD --candles 6000

WHAT "SHADOW MODE" MEANS HERE
-----------------------------
The same candles are run twice in ONE process:

  candidate  the ML multiplier live, exactly as the bot applies it
  baseline   the ML multiplier forced to 1.0 (no-op), nothing else changed

Same loaded candle list, same process, same warm caches, so the only
variable is the multiplier. Two separate processes could differ in
candle archive, wall-clock session classification and model cache, and
each of those would show up as a "multiplier effect" that is not one.

WHY 1.0 IS THE RIGHT BASELINE
-----------------------------
The layer is dampen-only: `evaluate_confidence` maps P(profitable) into
[MAX_MODEL_DAMPEN=0.75, 1.0]. Its whole vocabulary is "shrink this
candidate". Forcing it to 1.0 disables exactly that and nothing else, so
baseline = "the strategy as it would behave if the model had never
existed", which is the question being asked.

THE MEASURE IS EXPECTANCY PER TRADE, NOT TOTAL P&L
--------------------------------------------------
Net P&L alone cannot answer this. The multiplier shrinks confidence,
which shrinks size, which can only ever scale P&L toward zero unless it
changes WHICH trades are taken. A config that trades less and ends with
more P&L has not proved anything, and one that ends with less has not
been disproved. So the headline is expectancy per trade on BOTH sides,
the difference between them, and -- critically -- how many trades are
actually behind each side.

THE MINIMUM SAMPLE IS PART OF THE VERDICT
------------------------------------------
MIN_TRADES_PER_SIDE exists because the honest failure mode here is not a
wrong number, it is a right-looking number computed from four trades.
Below the floor the verdict is INSUFFICIENT_SAMPLE no matter how large
the difference, and that is stated before the difference is printed.

WHY NOT tools/ab_compare.py, AND WHY ab_strategy_harness IS REUSED
-----------------------------------------------------------------
ab_compare.py proves two ENGINE PATHS make identical decisions; it must
keep doing exactly that. This compares two STRATEGY CONFIGURATIONS. The
ledger differ, the summary and the PASS/FAIL verdict are imported from
learning/ab_strategy_harness.py rather than copied -- a second ledger
comparator would be free to drift from the first.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from learning.ab_strategy_harness import diff_ledgers, summarise, verdict

# Below this many completed trades on a side, the expectancy difference
# is reported but the verdict is INSUFFICIENT_SAMPLE. Four trades can
# produce any expectancy anyone likes.
MIN_TRADES_PER_SIDE = 20

# A run in which the two ledgers are byte-identical is the most important
# result this harness can produce: it means the multiplier never spoke,
# and every "the ML layer costs nothing" claim resting on it is vacuous.
IDENTICAL_REPORT = (
    "The two ledgers are IDENTICAL. The ML multiplier changed nothing at "
    "all on this sample -- it never moved off 1.0 -- so this run cannot "
    "measure its effect and its expectancy difference of 0.0 is not "
    "evidence of neutrality."
)

NEVER_CONSULTED_REPORT = (
    "The ML layer was never consulted on this sample: zero valid "
    "candidates reached it. An unconsulted model and a consulted-and-"
    "silent one differ only in the log, and this run cannot tell them "
    "apart -- it has no measurement to report at all."
)

ML_OFF = 1.0


# ---------------------------------------------------------------
# The toggle
# ---------------------------------------------------------------

class MlLeg:
    """Run one A/B leg, forcing or recording the ML multiplier.

    Patches the ATTRIBUTE on decision.confidence_ai rather than
    rebinding the name in strategy_engine. That is deliberate:
    strategy/strategy_engine.py does `from decision.confidence_ai import
    evaluate_confidence` INSIDE the evaluate() body, so it re-reads the
    module attribute on every candidate. Patching the module is
    therefore both sufficient and the narrowest possible seam -- it
    leaves every other consumer of that module untouched.

    With `disabled=True` every call returns 1.0, which is the baseline:
    the strategy as it would behave if the model had never existed.

    Both legs RECORD every multiplier the layer actually returned. That
    record is the only trustworthy evidence of whether the model spoke.

    WHY NOT THE DECISION ROWS
    -------------------------
    It is tempting to read activity off the engine's recorded decisions,
    and it is wrong on this path. A backtest decision dict carries 63
    keys and `ml_multiplier` is not among them -- the strategy engine
    computes it, the decision engine does not carry it forward. Reading
    it there returns a structural zero on every run, which prints as
    "the model never spoke" for a model that was consulted on every
    valid candidate. A counter that is always zero is not evidence.

    Restores the original object exactly, even if the block raises.
    """

    def __init__(self, disabled):
        self.disabled = disabled
        self.multipliers = []
        self._original = None

    def __enter__(self):
        import decision.confidence_ai as cai

        self._original = cai.evaluate_confidence
        outer = self
        original = self._original
        disabled = self.disabled

        def instrumented(analysis):
            if disabled:
                outer.multipliers.append(ML_OFF)
                return ML_OFF
            value = original(analysis)
            outer.multipliers.append(value)
            return value

        cai.evaluate_confidence = instrumented
        return self

    def __exit__(self, *exc):
        import decision.confidence_ai as cai

        cai.evaluate_confidence = self._original
        return False

    @property
    def calls(self):
        return len(self.multipliers)


def _record_multipliers(leg):
    """How often the live multiplier actually moved, from real calls.

    `leg` is an MlLeg (or anything with a `.multipliers` list). Counting
    what the layer RETURNED is the difference between measuring the
    model and assuming its absence.
    """
    values = list(leg.multipliers)
    total = len(values)
    moved = sum(1 for v in values if v != ML_OFF)
    worst = min((float(v) for v in values if v != ML_OFF), default=None)
    return {
        "candidates_scored": total,
        "rows_dampened": moved,
        "dampen_rate": (moved / total) if total else None,
        "lowest_multiplier": worst,
    }


# ---------------------------------------------------------------
# Expectancy
# ---------------------------------------------------------------

def expectancy(trades):
    """Mean net P&L per completed trade. None when there are no trades.

    None, not 0.0: "no trades" and "trades that each broke even" are
    different facts and only one of them is a reason to stop trading.
    """
    if not trades:
        return None
    values = [float(t.get("net_pnl", t.get("pnl", 0.0)) or 0.0)
              for t in trades]
    return statistics.fmean(values)


def expectancy_verdict(result, min_trades=MIN_TRADES_PER_SIDE):
    """Fold the ledger verdict and the sample size into one verdict.

    INSUFFICIENT_SAMPLE outranks PASS and FAIL. A PASS computed from six
    trades is the exact failure this session keeps finding: a number
    that looks like an answer and is not one.
    """
    # The *_trades keys, not "baseline"/"candidate": run_ab() drops the
    # latter before returning because they were full ledgers, and a
    # function that reads a key its only caller has already popped would
    # raise KeyError on every real run.
    baseline = result["baseline_trades"]
    candidate = result["candidate_trades"]
    base_exp = expectancy(baseline)
    cand_exp = expectancy(candidate)
    thinner = min(len(baseline), len(candidate))

    if base_exp is None or cand_exp is None:
        difference = None
    else:
        difference = cand_exp - base_exp

    result["expectancy"] = {
        "baseline_per_trade": base_exp,
        "candidate_per_trade": cand_exp,
        "difference_per_trade": difference,
        "thinner_side_trades": thinner,
        "min_trades_required": min_trades,
        "sample_sufficient": thinner >= min_trades,
    }

    consulted = (result.get("ml_activity") or {}).get(
        "candidate", {}
    ).get("candidates_scored", 0)
    if result["ledgers_identical"] and not consulted:
        # Identical ledgers have two very different causes, and the
        # difference matters: a layer that was never asked cannot be
        # shown to be useless, and a layer that was asked and answered
        # 1.0 every time is a threshold problem to fix. Reporting both
        # as "no effect" is what made 83,148 silent advisories
        # invisible for months.
        result["verdict"] = "NOT_CONSULTED"
        result["verdict_reason"] = NEVER_CONSULTED_REPORT
        return result
    if result["ledgers_identical"]:
        result["verdict"] = "NO_EFFECT"
        result["verdict_reason"] = IDENTICAL_REPORT
        return result
    if not result["expectancy"]["sample_sufficient"]:
        result["verdict"] = "INSUFFICIENT_SAMPLE"
        if difference is None:
            # One side took no trades at all. That is a different
            # problem from "not enough trades", and it is usually the
            # multiplier's own doing -- a layer that damps every
            # candidate stops the strategy taking any.
            empty = (
                "baseline" if not baseline else
                "candidate" if not candidate else "neither side"
            )
            result["verdict_reason"] = (
                f"no expectancy could be computed: {empty} took no trades "
                f"at all. A layer that damps every candidate stops the "
                f"strategy trading entirely -- that is a result, not a "
                f"sample-size problem, and it is not a pass."
            )
        else:
            result["verdict_reason"] = (
                f"{thinner} completed trades on the thinner side, below "
                f"the {min_trades} required. The expectancy difference "
                f"of {difference:.6f} per trade is printed for reference "
                f"and is NOT a verdict."
            )
        return result

    if difference is None:
        result["verdict"] = "INCONCLUSIVE"
        result["verdict_reason"] = "no expectancy could be computed"
    elif difference > 0:
        result["verdict"] = "EARNED"
        result["verdict_reason"] = (
            f"multiplier side gained {difference:.6f} per trade over "
            f"{thinner} trades"
        )
    else:
        result["verdict"] = "COST"
        result["verdict_reason"] = (
            f"multiplier side lost {-difference:.6f} per trade over "
            f"{thinner} trades"
        )
    return result


# ---------------------------------------------------------------
# The run
# ---------------------------------------------------------------

def _load_candles(symbol, count, timeframe="1m"):
    from core.paths import DATA_DIR

    path = Path(DATA_DIR) / "candles" / symbol / f"{timeframe}.json"
    if not path.exists():
        raise FileNotFoundError(
            f"no {timeframe} candles for {symbol} at {path}"
        )
    with open(path, encoding="utf-8") as handle:
        candles = json.load(handle)
    return candles[-count:] if count else candles


def _run_once(candles, symbol, mode, balance):
    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_engine import BacktestEngine

    engine = BacktestEngine(AnalysisService())
    from core.quiet import quiet_backtest

    with quiet_backtest():
        return engine.run(
            candles, balance=balance, symbol=symbol, trade_mode=mode
        )


def run_ab(symbol="ETHUSD", mode="SWING", candle_count=6000,
           balance=10_000.0, min_trades=MIN_TRADES_PER_SIDE):
    """Both legs, one process, one candle list."""
    candles = _load_candles(symbol, candle_count)

    with MlLeg(disabled=True) as base_leg:
        baseline = _run_once(candles, symbol, mode, balance)
    with MlLeg(disabled=False) as cand_leg:
        candidate = _run_once(candles, symbol, mode, balance)

    base_trades = baseline.get("completed_trades") or []
    cand_trades = candidate.get("completed_trades") or []
    ledger_diff = diff_ledgers(base_trades, cand_trades)

    result = {
        "symbol": symbol,
        "mode": mode,
        "candles": len(candles),
        "balance": balance,
        "ledgers_identical": ledger_diff["identical"],
        "ledger_diff": ledger_diff,
        # PASS/FAIL on the borrowed harness: net R plus profit factor.
        "ledger_verdict": verdict(base_trades, cand_trades),
        "summaries": {
            "baseline": summarise(base_trades, "baseline"),
            "candidate": summarise(cand_trades, "candidate"),
        },
        "ml_activity": {
            "baseline": _record_multipliers(base_leg),
            "candidate": _record_multipliers(cand_leg),
        },
        # The full ledgers stay on the result so a caller can diff them,
        # but everything the VERDICT needs is already computed above it.
        "baseline_trades": base_trades,
        "candidate_trades": cand_trades,
    }
    return expectancy_verdict(result, min_trades=min_trades)


# ---------------------------------------------------------------
# CLI
# ---------------------------------------------------------------

def _render(result):
    lines = [
        f"symbol        {result['symbol']} {result['mode']} "
        f"({result['candles']} candles)",
    ]
    for label in ("baseline", "candidate"):
        summary = result["summaries"][label]
        activity = result["ml_activity"][label]
        lines.append(
            f"{label:<13} trades={summary['n_trades']:<4} "
            f"net_r={summary['net_r']:.4f} "
            f"per_trade={summary['net_r_per_trade']:.6f} "
            f"pf={summary['profit_factor']}"
        )
        lines.append(
            f"{'':<13} ML consulted={activity['candidates_scored']} "
            f"dampened={activity['rows_dampened']}"
            + (
                f" lowest={activity['lowest_multiplier']:.3f}"
                if activity["lowest_multiplier"] is not None else ""
            )
        )
    exp = result["expectancy"]
    if exp["difference_per_trade"] is not None:
        lines.append(
            f"expectancy    baseline {exp['baseline_per_trade']:.6f} -> "
            f"candidate {exp['candidate_per_trade']:.6f} "
            f"(difference {exp['difference_per_trade']:+.6f} per trade)"
        )
    else:
        lines.append("expectancy    not computable (a side has no trades)")
    lines.append(
        f"sample        {exp['thinner_side_trades']} trades on the thinner "
        f"side (need {exp['min_trades_required']})"
    )
    lines.append(f"VERDICT       {result['verdict']}")
    lines.append(f"              {result['verdict_reason']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Shadow A/B: is the ML multiplier worth its place?"
    )
    parser.add_argument("--symbol", default="ETHUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--candles", type=int, default=6000)
    parser.add_argument("--balance", type=float, default=10_000.0)
    parser.add_argument("--min-trades", type=int,
                        default=MIN_TRADES_PER_SIDE)
    args = parser.parse_args(argv)

    try:
        result = run_ab(
            symbol=args.symbol, mode=args.mode,
            candle_count=args.candles, balance=args.balance,
            min_trades=args.min_trades,
        )
    except FileNotFoundError as exc:
        print(f"ml_shadow_harness: {exc}")
        return 2

    print(_render(result))
    # NO_EFFECT and INSUFFICIENT_SAMPLE exit 0: they are successful
    # measurements with an honest answer. Exit 1 is reserved for EARNED
    # or COST -- an actual claim either way that CI may want to gate on.
    return 0 if result["verdict"] in (
        "NO_EFFECT", "INSUFFICIENT_SAMPLE", "NOT_CONSULTED",
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())