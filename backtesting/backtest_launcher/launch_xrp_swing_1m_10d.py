"""AEGIS XRPUSD SWING Backtest - 10d, 1m resolution, walk-forward OOS.

Lane 1 of the 2026-10-31 XRP swing winrate campaign: 10 trading days
to test the seam fix + floor=35 reversion admission before scaling to
50d / 100d / 1y.  Fee schedule resolved from environment (not asserted).

    AEGIS_BACKTEST_ENTRY_LEG=maker|taker|rest   (default: taker)
    AEGIS_SCALPER_OFFER=1                       (only if ENROLLED)

Result: backtest_output/xrp_swing_1m_10d_summary.txt + compact run export.
"""

import os
import sys

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner, run_walk_forward_for_run
from backtesting.fold_walk_forward import print_walk_forward
from backtesting.run_export import save_run_export
from backtesting.launcher_report import print_research_report
from market_data.candle_service import CandleService
from backtesting.cost_model import cost_model_for_leg, TAKER
from decision.exit_policy import ExitPolicy

OUT = os.path.join(
    os.path.dirname(__file__), "..", "..", "backtest_output",
    "xrp_swing_1m_10d_summary.txt",
)

DAYS = 10  # 10 trading days for this lane


def main():
    symbol = "XRPUSD"
    mode = "SWING"
    balance = 100
    resolution = "1m"

    head = sys.stdout
    tail = open(OUT, "w", buffering=1)

    def out(*args, **kwargs):
        print(*args, file=head, **kwargs)
        print(*args, file=tail, **kwargs)

    out(f"==== XRPUSD SWING {DAYS}d (1m resolution, seam fix + floor=35) ====")
    analysis = AnalysisService()
    cost_model = cost_model_for_leg(symbol=symbol, mode=mode)
    out("cost model:", cost_model.label())
    runner = BacktestRunner(
        analysis,
        cost_model=cost_model,
        exit_policy=ExitPolicy.binary(),
    )
    candle_service = CandleService()

    candles = candle_service.load(symbol=symbol, resolution=resolution)
    out("loaded", resolution, ":", len(candles))

    if not candles:
        out("NO SAVED CANDLES FOUND")
        tail.close()
        return

    cutoff = candles[-1]["time"] - DAYS * 24 * 3600
    candles_window = [c for c in candles if c["time"] >= cutoff]
    out(f"in {DAYS}d:", len(candles_window))

    result = runner.run(
        candles=candles_window,
        balance=balance,
        symbol=symbol,
        trade_mode=mode,
    )

    report = result.get("report") or {}
    perf = result.get("strategy_performance") or {}
    validation = result.get("validation") or {}
    trades = report.get("trade_summaries") or []
    completed = report.get("completed_trades") or trades
    out("completed_trades (report.trade_summaries):", len(trades))
    out("completed_trades (report.completed_trades):", len(completed))
    out("validation:", validation)
    out("result top-level keys:", sorted(result.keys()))
    out("report keys:", sorted(report.keys()) if isinstance(report, dict) else type(report).__name__)
    if not report:
        out("NO report in result — runner returned:", sorted(result.keys()))
        out("NO REPORT — aborting before truncating the summary.")
        tail.close()
        return

    legacy_completed = (result.get("result") or {}).get("completed_trades")
    if legacy_completed and not completed:
        completed = legacy_completed
    out("completed_trades (from report.trade_summaries):", len(completed))

    out("--- BACKTEST SUMMARY ---")
    for k in (
        "total_trades",
        "wins",
        "losses",
        "win_rate",
        "total_pnl",
        "total_r",
        "average_r",
        "profit_factor",
        "expectancy",
        "max_drawdown",
    ):
        out(f"{k} = {report.get(k)}")

    out("")
    out("========== WALK-FORWARD (OOS) ==========")
    walk_forward_report = run_walk_forward_for_run(result)
    print_walk_forward(walk_forward_report, _print=out)

    out("")
    out("--- COST + EXPECTANCY ---")
    out(f"gross_pnl        = {report.get('gross_pnl', 0):.4f}")
    out(f"total_fees       = {report.get('total_fees', 0):.4f}")
    out(f"fee_per_trade    = {report.get('fee_per_trade', 0):.4f}")
    out(f"fee_share_of_move= {report.get('fee_share_of_move', 0)}%")
    out(f"turnover         = {report.get('turnover', 0)}x")
    out(f"expectancy       = {report.get('expectancy', 0):.4f}")
    out(f"win_rate         = {report.get('win_rate', 0)}%")
    out(f"total_trades     = {report.get('total_trades', 0)}")

    out("")
    research = print_research_report(result, candles_window, symbol)
    export_path = save_run_export(
        result,
        candles=candles_window,
        resolution=resolution,
        parameters={"symbol": symbol, "mode": mode, "days": DAYS, "floor": 35},
        research=research,
    )
    out(f"Run export saved: {export_path}")

    out("")
    out("==== DONE ====")
    tail.close()


if __name__ == "__main__":
    main()
