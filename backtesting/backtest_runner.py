"""
AEGIS Backtest Runner
"""

import os

# Mark this process as a backtest before any strategy gate runs. It is what
# lets strategy/workshop.py enable a newly written strategy WITHOUT putting it
# on the live book: config.is_strategy_enabled() reads the workshop list only
# when this flag is set. Safe to do at import time because nothing in app/ or
# main.py imports this module (verified: only tools/ and backtesting/ do).
os.environ.setdefault("AEGIS_BACKTEST_ACTIVE", "1")

from backtesting.backtest_engine import BacktestEngine
from backtesting.backtest_report import BacktestReport
from backtesting.backtest_validator import BacktestValidator
from backtesting.progress import ProgressTracker
from core.engine_lock import machine_guard
from backtesting.strategy_performance import StrategyPerformance
from backtesting.independent_strategy_research import IndependentStrategyResearch
from backtesting.fold_walk_forward import (
    run_walk_forward,
    print_walk_forward,
)
from backtesting.monte_carlo import run_monte_carlo
from core.quiet import quiet_backtest


def run_walk_forward_for_run(
    run_result,
    folds=3,
    purge_duration=None,
    embargo_duration=None,
):
    """Chronological walk-forward plus reproducible path-risk analysis."""
    trades = run_result["result"]["completed_trades"]
    if purge_duration is None or embargo_duration is None:
        holding_times = []
        for trade in trades:
            try:
                opened = float(trade.get("opened_at"))
                closed = float(trade.get("closed_at"))
            except (TypeError, ValueError):
                continue
            if closed >= opened:
                holding_times.append(closed - opened)
        default_gap = max(holding_times, default=0.0)
        purge_duration = default_gap if purge_duration is None else purge_duration
        embargo_duration = default_gap if embargo_duration is None else embargo_duration
    report = run_walk_forward(
        trades,
        folds=folds,
        decisions=run_result["result"].get("decisions", []),
        purge_duration=purge_duration,
        embargo_duration=embargo_duration,
    )
    report["monte_carlo"] = run_monte_carlo(
        run_result["result"]["completed_trades"]
    )
    return report


class BacktestRunner:

    def __init__(
        self,
        analysis_service,
        cost_model=None,
        exit_policy=None,
        stress=None,
    ):

        # stress (§4.2 lines 8-9): pass-through to the engine's
        # {fee_multiplier, slippage_ticks, signal_delay} block; None
        # is identity, so every existing launcher call is unchanged.
        self.engine = BacktestEngine(
            analysis_service,
            cost_model=cost_model,
            exit_policy=exit_policy,
            stress=stress,
        )

        self.strategy_performance = StrategyPerformance()

        self.report = BacktestReport()

        self.validator = BacktestValidator()
        self.independent_research = IndependentStrategyResearch()

    # ---------------------------------------------------------
    # Single Backtest
    # ---------------------------------------------------------

    def run(
        self,
        candles,
        balance,
        symbol,
        trade_mode="SCALP",
    ):

        # Machine-wide admission control, HERE rather than in the
        # orchestrator. Every engine on this box takes one lock: the
        # round runner does, and so does a hand-started walk-forward or
        # the app's backtest button. On 4 cores with ~1 GB free the
        # second engine is not faster work -- it is ~3x slower work for
        # both of them, which is how a 135k-candle leg once took 11h49m.
        # Re-entrant, so a round runner that already holds it is free.
        with machine_guard():
            # Per-candle engine diagnostics are suppressed here so a
            # saved backtest log carries the report, not tens of MB of
            # noise. The progress tracker heartbeats a status file so
            # external tools can show percent/ETA while this runs.
            tracker = ProgressTracker(symbol, trade_mode)
            try:
                with quiet_backtest():
                    result = self.engine.run(
                        candles=candles,
                        balance=balance,
                        symbol=symbol,
                        trade_mode=trade_mode,
                        progress=tracker,
                    )
            except Exception as error:
                tracker.fail(error)
                raise

            validation = self.validator.validate(
                result
            )

            report = self.report.generate(
                result
            )

            strategy_performance = (
                self.strategy_performance.analyze(
                    result
                )
            )
            independent_research = self.independent_research.evaluate(
                result["decisions"], candles, symbol, trade_mode
            )

        return {
            "result": result,
            "report": report,
            "validation": validation,
            "strategy_performance": (
                strategy_performance
            ),
            "independent_strategy_research": independent_research,
        }

    # ---------------------------------------------------------
    # All Modes
    # ---------------------------------------------------------

    def run_all_modes(
        self,
        candles,
        balance,
        symbol,
    ):

        results = {}

        for mode in (
            "SCALP",
            "SWING",
        ):

            results[mode] = self.run(
                candles=candles,
                balance=balance,
                symbol=symbol,
                trade_mode=mode,
            )

        return results

    # ---------------------------------------------------------
    # Full BTC / ETH Matrix
    # ---------------------------------------------------------

    def run_matrix(
        self,
        historical_data,
        balance,
    ):

        results = {}

        for symbol, candles in (
            historical_data.items()
        ):

            results[symbol] = {}

            for mode in (
                "SCALP",
                "SWING",
            ):

                results[symbol][mode] = (
                    self.run(
                        candles=candles,
                        balance=balance,
                        symbol=symbol,
                        trade_mode=mode,
                    )
                )

        return results