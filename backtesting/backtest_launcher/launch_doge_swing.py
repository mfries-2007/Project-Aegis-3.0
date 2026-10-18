"""AEGIS DOGE SWING Backtest - with walk-forward OOS evaluation.

The fee schedule is NOT asserted by this launcher. It resolves from
the operator's environment, because a backtest that hardcodes the
Scalper Offer or a maker entry would model an entitlement and a fill
the account may not actually have -- the one way this leg can fake an
edge.

    AEGIS_BACKTEST_ENTRY_LEG=maker|taker|rest   (default: taker)
    AEGIS_SCALPER_OFFER=1                       (only if ENROLLED)

Whatever resolves is printed below and recorded in the export's
cost_model block, so the file always states the schedule that produced
it.
"""
import os

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner, run_walk_forward_for_run
from backtesting.launcher_report import print_strategy_report
from backtesting.fold_walk_forward import print_walk_forward
from backtesting.evidence_comparison import (
    compare_evidence,
    print_comparison,
    save_comparison,
)
from learning.evidence import build_evidence
from backtesting.launcher_report import print_strategy_report
from market_data.candle_service import CandleService
from backtesting.launcher_report import print_research_report
from backtesting.run_export import save_run_export
from backtesting.cost_model import cost_model_for_leg, MAKER, TAKER
from decision.exit_policy import ExitPolicy


def main():

    symbol = "DOGEUSD"
    mode = "SWING"
    balance = 25

    print()
    print("========================================")
    print("BACKTEST: DOGEUSD | SWING")
    print("========================================")
    analysis = AnalysisService()
    cost_model = cost_model_for_leg(symbol=symbol, mode=mode)
    print("cost model:", cost_model.label())
    runner = BacktestRunner(
        analysis,
        cost_model=cost_model,
        exit_policy=ExitPolicy.binary(),
    )
    candle_service = CandleService()

    candles = candle_service.load(
        symbol=symbol,
        resolution="1m",
    )

    print("Loaded candles:", len(candles))

    if not candles:
        print("NO SAVED CANDLES FOUND")
        return

    result = runner.run(
        candles=candles,
        balance=balance,
        symbol=symbol,
        trade_mode=mode,
    )

    report = result["report"]

    print()
    print("========== DOGE SWING SUMMARY ==========")

    print("Symbol        :", symbol)
    print("Mode          :", mode)
    print("Trades        :", report["total_trades"])
    print("Wins          :", report["wins"])
    print("Losses        :", report["losses"])
    print("Win Rate      :", report["win_rate"])

    print()
    print("LONG PnL      :", report["long_pnl"])
    print("SHORT PnL     :", report["short_pnl"])
    print("TOTAL PnL     :", report["total_pnl"])

    print()
    print("Total R       :", report["total_r"])
    print("Average R     :", report["average_r"])
    print("Profit Factor :", report["profit_factor"])
    print("Expectancy    :", report["expectancy"])
    print("Max Drawdown  :", report["max_drawdown"])

    print_strategy_report(result)

    # -----------------------------------------------------
    # Phase 9: chronological walk-forward (OOS by fold)
    # -----------------------------------------------------

    print()
    print("========== WALK-FORWARD (OOS) ==========")
    walk_forward_report = run_walk_forward_for_run(result)
    print_walk_forward(walk_forward_report)
    research = print_research_report(result, candles, symbol)

    # -----------------------------------------------------
    # Phase 9: backtest vs paper evidence comparison
    # -----------------------------------------------------

    print()
    print("===== BACKTEST vs PAPER EVIDENCE ======")
    comparison = compare_evidence(
        walk_forward_report,
        build_evidence([]),
    )
    print_comparison(comparison)
    path = save_comparison(comparison)
    print(f"Comparison saved: {path}")

    # -----------------------------------------------------
    # Compact run export (summary + factors, no candle noise)
    # -----------------------------------------------------

    export_path = save_run_export(
        result,
        candles=candles,
        resolution="1m",
        parameters={"symbol": symbol, "mode": mode},
        research=research,
    )
    print(f"Run export saved: {export_path}")

    print()
    print("========================================")
    print("DOGE SWING BACKTEST COMPLETE")
    print("========================================")


if __name__ == "__main__":
    main()