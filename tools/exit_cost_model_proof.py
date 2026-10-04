"""No-op proof for the cost-model + exit-policy refactor.

The refactor touched the two places that decide every number in an
export — the fee charged on each fill and the rule that closes a
position. A refactor of that kind is only trustworthy if the DEFAULT
configuration is bit-identical to what it replaced, so this compares
the ORIGINAL engine against the WIRED engine on the same candles and
diffs the full trade ledger.

    python -m tools.exit_cost_model_proof --candles 4000
    python -m tools.exit_cost_model_proof --candles 8000 --legs all

`--legs all` covers all EIGHT legs (BTC/ETH/SOL/DOGE x SCALP/SWING).

The original is extracted from git (HEAD's version of
backtesting/backtest_engine.py) and loaded as a standalone module, so
BOTH engines run in ONE process against the same data, the same
AnalysisService, and the same clock. Anything they disagree on is the
refactor.

What is compared
----------------
Not the export file: the export also carries the cost_model and
exit_policy blocks the refactor ADDED, so those differ by
construction. What must not differ is the thing those blocks
describe — every completed trade, every fee, and the summary metrics
derived from them.

The comparison deliberately runs with NO cost-model or exit-model
environment variables set, i.e. the defaults: taker/taker and binary.
Setting them is how the model is SWEPT, which is a separate question
(``--sweep`` below).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# The engine emits per-candle debug blocks in backtest mode; they are
# evidence in a round log and noise here. AEGIS_QUIET changes no
# decision, only whether the engine prints.
os.environ.setdefault("AEGIS_QUIET", "1")

# Guard the proof: a stray env var would silently turn this into a
# different experiment (and make any difference look like a pass).
for _var in (
    "AEGIS_MAKER_FILL_PROBABILITY",
    "AEGIS_BACKTEST_ENTRY_LEG",
    "AEGIS_BACKTEST_EXIT_LEG",
    "AEGIS_EXIT_MODEL",
):
    os.environ.pop(_var, None)


# Every leg the system can be run on. SCALP is included deliberately even
# though BTC/ETH SCALP currently trades nothing (all strategies are
# mode-disabled there since 2026-10-02): a leg that produces zero trades
# is REPORTED as proving nothing rather than silently dropped, because
# "the no-op check passed on 4 of 8 legs" must never be reported as "the
# no-op check passed".
LEGS = (
    ("BTCUSD", "SCALP"),
    ("BTCUSD", "SWING"),
    ("ETHUSD", "SCALP"),
    ("ETHUSD", "SWING"),
    ("SOLUSD", "SCALP"),
    ("SOLUSD", "SWING"),
    ("DOGEUSD", "SCALP"),
    ("DOGEUSD", "SWING"),
)


def load_baseline_engine(ref="HEAD"):
    """Import the pre-refactor engine from git as a standalone module.

    Written to a temp file inside the project so its absolute imports
    (``from indicators import numpy_engine``) resolve exactly as they
    do in production. Returns the class, or None when git cannot
    produce the file (a fresh repo with no history) — in which case
    the caller must say so rather than silently comparing nothing.
    """
    try:
        source = subprocess.run(
            ["git", "show", f"{ref}:backtesting/backtest_engine.py"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError) as error:
        print(f"  could not read {ref}:backtesting/backtest_engine.py "
              f"({error})")
        return None

    if "_cost_model_for" in source:
        print(
            f"  WARNING: {ref} already contains the refactor — the "
            f"baseline is not a baseline."
        )
        return None

    handle = tempfile.NamedTemporaryFile(
        mode="w",
        suffix="_baseline_engine.py",
        dir=str(ROOT),
        encoding="utf-8",
        delete=False,
    )
    with handle as file:
        file.write(source)
    sys.path.insert(0, str(ROOT))
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_baseline_engine", handle.name
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.BacktestEngine


def _run_with_engine(engine, candles, symbol, mode):
    """Run a pre-constructed engine through the real report pipeline."""
    from backtesting.backtest_runner import BacktestRunner

    runner = BacktestRunner.__new__(BacktestRunner)
    BacktestRunner.__init__(runner, engine.analysis)
    runner.engine = engine
    return runner.run(
        candles=candles,
        balance=50,
        symbol=symbol,
        trade_mode=mode,
    )


def fingerprint(result):
    """The part of a run the refactor must not change."""
    report = result["report"]
    trades = report.get("trade_summaries") or []
    return {
        "summary": {
            key: report.get(key)
            for key in (
                "total_trades",
                "wins",
                "losses",
                "win_rate",
                "net_pnl",
                "gross_pnl",
                "total_fees",
                "total_notional",
                "total_r",
                "average_r",
                "profit_factor",
                "ending_balance",
            )
        },
        "trades": [
            {
                key: trade.get(key)
                for key in (
                    "trade_number",
                    "strategy",
                    "side",
                    "entry",
                    "exit",
                    "stop_loss",
                    "take_profit",
                    "quantity",
                    "entry_fee",
                    "exit_fee",
                    "total_fees",
                    "gross_pnl",
                    "pnl",
                    "r_multiple",
                    "exit_reason",
                    "balance_after",
                )
            }
            for trade in trades
        ],
    }


def _run(engine_class, analysis, candles, symbol, mode):
    """Run one engine through the REAL runner post-processing.

    BacktestRunner is reused with only its ``.engine`` swapped, so the
    report, validation, strategy-performance and research stages are
    byte-for-byte the same code on both sides. Anything that differs
    is therefore the ENGINE, not the reporting around it — which is
    the only comparison worth making.
    """
    from backtesting.backtest_runner import BacktestRunner

    runner = BacktestRunner(analysis)
    runner.engine = engine_class(analysis)
    return runner.run(
        candles=candles,
        balance=50,
        symbol=symbol,
        trade_mode=mode,
    )


def _quiet(fn, *args, **kwargs):
    """Run fn with stdout captured.

    The engine's per-candle BREAKOUT/STRATEGY blocks are printed by
    modules that do not go through decision/debug_gate.py — the round
    log wants them, but they bury this tool's verdict in 120k lines.
    """
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        return fn(*args, **kwargs)


def compare_leg(baseline_class, wired_class, analysis, candles, symbol, mode):
    before = fingerprint(
        _quiet(_run, baseline_class, analysis, candles, symbol, mode)
    )
    after = fingerprint(
        _quiet(_run, wired_class, analysis, candles, symbol, mode)
    )

    differences = []
    for key, value in before["summary"].items():
        if after["summary"].get(key) != value:
            differences.append(
                f"summary.{key}: {value!r} -> {after['summary'].get(key)!r}"
            )
    if len(before["trades"]) != len(after["trades"]):
        differences.append(
            f"trade count: {len(before['trades'])} -> "
            f"{len(after['trades'])}"
        )
    for index, (old, new) in enumerate(
        zip(before["trades"], after["trades"])
    ):
        for key, value in old.items():
            if new.get(key) != value:
                differences.append(
                    f"trade[{index}].{key}: {value!r} -> "
                    f"{new.get(key)!r}"
                )
    return before, after, differences


def sweep(symbol, mode, candles, analysis, wired_class,
          probabilities=(0.0, 0.5, 1.0)):
    """Maker sweep: the saving the cost model actually books."""
    from backtesting.cost_model import maker_entry

    print()
    print(f"=== MAKER SWEEP {symbol} {mode} (booked, not estimated)")
    print(f"  {'p':>6}{'trades':>9}{'fees':>12}{'net pnl':>12}"
          f"{'saving':>10}")
    baseline = None
    for probability in probabilities:
        engine = wired_class(analysis, cost_model=maker_entry(
            symbol, mode, probability
        ))
        result = _quiet(
            _run_with_engine, engine, candles, symbol, mode
        )
        report = result["report"]
        fees = float(report.get("total_fees") or 0.0)
        net = float(report.get("net_pnl") or 0.0)
        if baseline is None:
            baseline = fees
        print(
            f"  {probability:>6.2f}{report.get('total_trades', 0):>9}"
            f"{fees:>12.4f}{net:>12.4f}{baseline - fees:>10.4f}"
        )


def exit_sweep(symbol, mode, candles, analysis, wired_class):
    """Binary vs managed on the same candles."""
    from decision.exit_policy import ExitPolicy

    print()
    print(f"=== EXIT MODEL SWEEP {symbol} {mode} (booked, not estimated)")
    print(f"  {'model':<10}{'trades':>9}{'net pnl':>12}{'avgR':>8}"
          f"{'win rate':>10}")
    for label, policy in (
        ("binary", ExitPolicy.binary()),
        ("managed", ExitPolicy.managed()),
    ):
        engine = wired_class(analysis, exit_policy=policy)
        result = _quiet(
            _run_with_engine, engine, candles, symbol, mode
        )
        report = result["report"]
        print(
            f"  {label:<10}{report.get('total_trades', 0):>9}"
            f"{float(report.get('net_pnl') or 0.0):>12.4f}"
            f"{float(report.get('average_r') or 0.0):>8.3f}"
            f"{float(report.get('win_rate') or 0.0):>10.2f}"
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candles", type=int, default=4000)
    parser.add_argument("--symbol", default="ETHUSD")
    parser.add_argument("--mode", default="SCALP")
    parser.add_argument(
        "--legs",
        default="one",
        choices=("one", "all"),
        help="'all' runs all eight BTC/ETH/SOL/DOGE legs",
    )
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--sweep", action="store_true")
    args = parser.parse_args(argv)

    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_engine import BacktestEngine
    from market_data.candle_service import CandleService

    baseline_class = load_baseline_engine(args.ref)
    if baseline_class is None:
        print("cannot build a baseline — refusing to report a pass")
        return 1

    legs = LEGS if args.legs == "all" else ((args.symbol, args.mode),)
    failures = 0

    for symbol, mode in legs:
        candles = CandleService().load(
            symbol=symbol, resolution="1m"
        )[-args.candles :]
        if not candles:
            print(f"  {symbol}: no candles, skipped")
            continue
        print()
        print("=" * 70)
        print(
            f"NO-OP CHECK  {symbol} {mode}  "
            f"({len(candles)} candles, taker/taker + binary)"
        )
        print("=" * 70)

        analysis = AnalysisService()
        before, after, differences = compare_leg(
            baseline_class, BacktestEngine, analysis, candles,
            symbol, mode,
        )

        trades = len(before["trades"])
        if trades == 0:
            print("  ZERO TRADES on this slice — proves nothing. "
                  "Use more candles.")
            failures += 1
            continue

        print(
            f"  trades {trades} | net {before['summary']['net_pnl']} | "
            f"fees {before['summary']['total_fees']}"
        )
        if differences:
            failures += 1
            print(f"  !! {len(differences)} DIFFERENCE(S):")
            for line in differences[:25]:
                print(f"     {line}")
        else:
            print("  IDENTICAL — the refactor is a no-op at the defaults.")
            print(
                f"  (every one of {trades} trades matched on entry, exit, "
                f"quantity, entry_fee, exit_fee, pnl and exit_reason)"
            )

        if args.sweep:
            sweep(symbol, mode, candles, AnalysisService(), BacktestEngine)
            exit_sweep(symbol, mode, candles, AnalysisService(),
                       BacktestEngine)

    print()
    if failures:
        print(f"RESULT: {failures} leg(s) FAILED the no-op check")
        return 1
    print("RESULT: every compared leg is identical — refactor is a no-op")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
