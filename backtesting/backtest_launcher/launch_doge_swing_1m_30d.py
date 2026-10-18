"""AEGIS DOGEUSD SWING Backtest - 30d, 1m resolution, with walk-forward OOS.

The DOGE counterpart of launch_xrp_swing_1m_30d.py, and deliberately a
separate file: launch_doge_swing.py pulls EVERY saved 1m candle (140,976
= 97.9 days), which on this laptop is 25-60 minutes of single-threaded
engine time and cannot be re-run inside one working session. The XRP
leg that proved the updated research-capture path ran on the trailing
30-day window (43,201 candles). This launcher runs the DOGE leg on the
same window length, the same resolution and the same walk-forward +
export path, so the two runs are comparable rather than one 40-day
window against one 98-day window.

It still resolves its fee schedule from the operator's environment
rather than asserting it: a launcher that hardcodes the Scalper Offer or
a maker entry would model an entitlement and a fill the account may not
have -- the one way this leg can fake an edge.

    AEGIS_BACKTEST_ENTRY_LEG=maker|taker|rest   (default: taker)
    AEGIS_SCALPER_OFFER=1                       (only if ENROLLED)

Whatever resolves is printed below and recorded in the export's
cost_model block, so the file always states the schedule that produced
it.
"""

import os
import sys

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner, run_walk_forward_for_run
from backtesting.fold_walk_forward import print_walk_forward
from backtesting.run_export import save_run_export
from backtesting.launcher_report import print_strategy_report
from backtesting.launcher_report import print_research_report
from market_data.candle_service import CandleService
from backtesting.cost_model import cost_model_for_leg, MAKER, TAKER
from decision.exit_policy import ExitPolicy

OUT = os.path.join(
    os.path.dirname(__file__), "..", "..", "backtest_output",
    "doge_swing_1m_30d_summary.txt",
)


def main():
    symbol = "DOGEUSD"
    mode = "SWING"
    # 25 is the DOGE leg's own convention (launch_doge_swing.py), kept
    # here so the dollar figures stay comparable with the DOGE round's
    # other artefacts; the window and the code path are what this run
    # needs to share with the XRP proof.
    balance = 25
    resolution = "1m"

    head = sys.stdout
    tail = open(OUT, "w", buffering=1)

    def out(*args, **kwargs):
        print(*args, file=head, **kwargs)
        print(*args, file=tail, **kwargs)

    out("==== DOGEUSD SWING 30d (1m resolution) ====")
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

    cutoff = candles[-1]["time"] - 30 * 24 * 3600
    candles_window = [c for c in candles if c["time"] >= cutoff]
    out("in 30d:", len(candles_window))

    result = runner.run(
        candles=candles_window,
        balance=balance,
        symbol=symbol,
        trade_mode=mode,
    )

    # The runner returns report/report keys at the TOP level; the legacy
    # result['result']['completed_trades'] path is not the contract any
    # more. Read the real keys, and defend against a stale one.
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
        out("NO report in result - runner returned:", sorted(result.keys()))
        out("NO REPORT - aborting before truncating the summary.")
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
        out(f"{k} = {report[k]}")
    out("valid =", result["validation"]["valid"])

    # -----------------------------------------------------
    # Walk-forward OOS (per-fold expectancy)
    # -----------------------------------------------------

    out()
    out("========== WALK-FORWARD (OOS) ==========")
    walk_forward_report = run_walk_forward_for_run(result)
    print_walk_forward(walk_forward_report, _print=out)

    out()
    out("--- STRATEGY RANKING ---")
    for s in perf["ranking"]:
        out(
            s["rank"],
            s["strategy"],
            "trades=",
            s["trades"],
            "WR=",
            s["win_rate"],
            "AvgR=",
            s["average_r"],
            "PF=",
            s["profit_factor"],
            "PnL=",
            s["pnl"],
        )

    # -----------------------------------------------------
    # Print what the run export will contain (fee share + expectancy CI)
    # -----------------------------------------------------

    out()
    out("--- COST + EXPECTANCY ---")
    out(f"gross_pnl        = {report.get('gross_pnl', 0):.4f}")
    out(f"total_fees       = {report.get('total_fees', 0):.4f}")
    out(f"fee_per_trade    = {report.get('fee_per_trade', 0):.4f}")
    out(f"fee_share_of_move= {report.get('fee_share_of_move', 0)}%")
    out(f"turnover         = {report.get('turnover', 0)}x")
    out(f"expectancy       = {report.get('expectancy', 0):.4f}")
    out(f"win_rate         = {report.get('win_rate', 0)}%")
    out(f"total_trades     = {report.get('total_trades', 0)}")

    out()
    out(f"completed_trades (from report) = {len(completed)}")
    out(f"result keys      = {sorted(result.keys())}")
    out(f"report keys      = {sorted(report.keys())}")

    # -----------------------------------------------------
    # Compact run export (summary + strategy_stats + fee share)
    # -----------------------------------------------------

    research = print_research_report(result, candles_window, symbol)
    export_path = save_run_export(
        result,
        candles=candles_window,
        resolution=resolution,
        parameters={"symbol": symbol, "mode": mode},
        research=research,
    )
    out(f"Run export saved: {export_path}")

    out()
    out("==== DONE ====")
    tail.close()


if __name__ == "__main__":
    main()
