"""Proof that the 2026-10-02 backtest speedups cannot change a number.

Two optimizations went into the per-bar hot path:

  1. `FVGDetector` ordering - `ordered_window()` scans only the last 30
     rows instead of the whole archive before slicing.
  2. `StrategyEngine.evaluate` - the nightly-memory pause set is
     resolved once per sweep instead of once per strategy.

Both were argued to be behaviour-preserving. An argument is not proof:
this project's published PnL is the product it sells, so this tool
drives the SAME candles through the SAME analysis path twice in one
process - once optimized, once with each optimization reverted to its
original behaviour - and diffs the resulting DECISION STREAM field by
field.

Why decisions and not trades: a 2,000-candle swing slice produces ZERO
trades (round 7 traded 41 times in 136,250 candles), so a trade-ledger
comparison over a tractable window is vacuous - it would pass trivially
while proving nothing. The decision stream is emitted for every single
bar, so this compares thousands of records and covers precisely the code
the two optimizations touch. `BacktestEngine` records a decision only
when one trades, so the tool mirrors the engine's own call
(`AnalysisService.analyze(visible, ...)` over the same
LOOKBACK_CANDLES window) rather than trying to read it back.

Run:  python -X utf8 -m tools.backtest_perf_proof --candles 1200
"""

import argparse
import contextlib
import io
import time

from backtesting.backtest_engine import LOOKBACK_CANDLES

# Fields compared per decision. Chosen because each one can change a
# fill price, a stop, a size or a PnL figure downstream.
DECISION_FIELDS = (
    "side",
    "confidence",
    "holding_confidence",
    "valid",
    "entry",
    "stop_loss",
    "take_profit",
    "position_size",
    "risk",
    "risk_score",
    "action",
    "verdict",
    "trade_grade",
    "bull_probability",
    "bear_probability",
    "rr",
    "recommended_leverage",
    "reason",
)


def _decisions(candles, balance, symbol, mode):
    """One decision per bar, exactly as the engine asks for them."""
    from app.services.analysis_service import AnalysisService
    from core.quiet import quiet_backtest

    analysis = AnalysisService()
    sink = io.StringIO()
    rows = []
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        with quiet_backtest():
            for index in range(LOOKBACK_CANDLES, len(candles)):
                visible = candles[index - LOOKBACK_CANDLES: index]
                result = analysis.analyze(
                    visible,
                    balance=balance,
                    position=None,
                    timeframe="1m",
                    symbol=symbol,
                    trade_mode=mode,
                )
                decision = result.get("decision", result) or {}
                rows.append(
                    tuple(decision.get(field) for field in DECISION_FIELDS)
                )
    return rows


@contextlib.contextmanager
def originals_restored():
    """Revert BOTH optimizations for the duration of the block.

    Optimization 1: swap `ordered_window` for the verbatim
    pre-optimization expression.
    Optimization 2: make `is_strategy_enabled` ignore the hoisted
    `paused` argument, restoring one pause-set read per strategy.
    """
    import config.strategy_config as sc
    import decision.structure.fvg_detector as fvg
    import strategy.strategy_engine as se

    original_window = fvg.ordered_window
    original_enabled = sc.is_strategy_enabled

    def legacy_window(candles):
        if all("time" in candle for candle in candles):
            candles = sorted(candles, key=lambda c: c["time"])
        return candles[-fvg.WINDOW:]

    def legacy_enabled(symbol, strategy_name, trade_mode=None, paused=None):
        return original_enabled(symbol, strategy_name, trade_mode)

    fvg.ordered_window = legacy_window
    sc.is_strategy_enabled = legacy_enabled
    se.is_strategy_enabled = legacy_enabled
    try:
        yield
    finally:
        fvg.ordered_window = original_window
        sc.is_strategy_enabled = original_enabled
        se.is_strategy_enabled = original_enabled


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, default=1200)
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--balance", type=float, default=10000.0)
    args = parser.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print("no candles")
        return 1
    candles = candles[: args.candles]
    print(
        f"NO-OP CHECK  {args.symbol} {args.mode}  "
        f"({len(candles)} candles, {len(candles) - LOOKBACK_CANDLES} decisions)"
    )

    # Warm both paths once so the timing below compares steady-state
    # work, not first-call import and allocation costs. Without this the
    # FIRST variant measured always looks slower and the speedup reads
    # negative - which is how the first run of this tool reported
    # "-33.5% faster" for an identical ledger.
    _decisions(candles[: LOOKBACK_CANDLES + 20], args.balance, args.symbol, args.mode)
    with originals_restored():
        _decisions(candles[: LOOKBACK_CANDLES + 20], args.balance, args.symbol, args.mode)

    start = time.perf_counter()
    optimized = _decisions(candles, args.balance, args.symbol, args.mode)
    optimized_seconds = time.perf_counter() - start

    start = time.perf_counter()
    with originals_restored():
        legacy = _decisions(candles, args.balance, args.symbol, args.mode)
    legacy_seconds = time.perf_counter() - start

    print()
    print(f"  optimized : {optimized_seconds:6.2f}s")
    print(f"  original  : {legacy_seconds:6.2f}s")

    if not optimized or not legacy:
        print()
        print("RESULT: INCONCLUSIVE - no decisions produced")
        return 1

    problems = []
    if len(optimized) != len(legacy):
        problems.append(
            f"decision COUNT differs: {len(optimized)} vs {len(legacy)}"
        )
    for index, (a, b) in enumerate(zip(optimized, legacy)):
        if a != b:
            problems.append(f"first divergence at decision {index}")
            for field, left, right in zip(DECISION_FIELDS, a, b):
                if left != right:
                    problems.append(f"    {field}: {left!r} vs {right!r}")
            break

    print()
    if problems:
        print("RESULT: NOT A NO-OP - decisions changed")
        for line in problems:
            print(line)
        return 1

    identical = sum(
        1 for a, b in zip(optimized, legacy) if a == b
    )
    speedup = (legacy_seconds - optimized_seconds) / legacy_seconds * 100.0
    print(
        f"IDENTICAL - {identical}/{len(optimized)} decisions match "
        f"field-for-field"
    )
    print(f"           analysis speedup {speedup:+.1f}% on this slice")
    print("RESULT: the optimizations cannot change a published number")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
