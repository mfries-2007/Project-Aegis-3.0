"""AEGIS XRPUSD SCALP Backtest - last 30 days, 1m resolution, summary only.

Unique run id via __main__ module name so progress files never collide
with any concurrent XRPUSD SCALP run. 1m is used because 5m produced
zero trades on the same window — the strategy's scalp triggers fire on
the 1m decision path.
"""

import os
import sys
from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from market_data.candle_service import CandleService

OUT = os.path.join(
    os.path.dirname(__file__), "..", "..", "backtest_output",
    "xrp_scalp_1m_30d_summary.txt",
)


def main():
    symbol = "XRPUSD"
    mode = "SCALP"
    balance = 100
    resolution = "1m"

    head = sys.stdout
    tail = open(OUT, "w", buffering=1)

    def out(*args, **kwargs):
        print(*args, file=head, **kwargs)
        print(*args, file=tail, **kwargs)

    out("==== XRPUSD SCALP 30d (1m resolution) ====")

    analysis = AnalysisService()
    runner = BacktestRunner(analysis)
    candle_service = CandleService()

    candles = candle_service.load(symbol=symbol, resolution=resolution)
    out("loaded", resolution, ":", len(candles))

    if not candles:
        out("NO SAVED CANDLES FOUND")
        return

    cutoff = candles[-1]["time"] - 30 * 24 * 3600
    candles = [c for c in candles if c["time"] >= cutoff]
    out("in 30d:", len(candles))

    result = runner.run(
        candles=candles,
        balance=balance,
        symbol=symbol,
        trade_mode=mode,
    )

    completed = result["result"]["completed_trades"]
    out("completed_trades:", len(completed))
    out("validation:", result["validation"])

    report = result["report"]
    perf = result["strategy_performance"]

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

    out("==== DONE ====")
    tail.close()


if __name__ == "__main__":
    main()
