"""AEGIS XRPUSD SCALP Backtest - last 30 days only, minimal output."""

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from market_data.candle_service import CandleService


def main():
    symbol = "XRPUSD"
    mode = "SCALP"
    balance = 100

    print()
    print("========================================")
    print(f"BACKTEST: {symbol} | {mode} | LAST 30 DAYS")
    print("========================================")

    analysis = AnalysisService()
    runner = BacktestRunner(analysis)
    candle_service = CandleService()

    candles = candle_service.load(symbol=symbol, resolution="1m")

    print("Loaded candles:", len(candles))

    if not candles:
        print("NO SAVED CANDLES FOUND")
        return

    # Slice last 30 days
    import time as _time
    last_time = candles[-1]["time"]
    cutoff = last_time - 30 * 24 * 3600
    candles = [c for c in candles if c["time"] >= cutoff]
    print("Candles in last 30 days:", len(candles))

    result = runner.run(
        candles=candles,
        balance=balance,
        symbol=symbol,
        trade_mode=mode,
    )

    completed_trades = result["result"]["completed_trades"]
    print()
    print("Completed trades:", len(completed_trades))
    print("Validation:", result["validation"])

    report = result["report"]
    performance = result["strategy_performance"]

    print()
    print("========== BACKTEST SUMMARY ==========")
    print("Symbol        :", symbol)
    print("Mode          :", mode)
    print("Trades        :", report["total_trades"])
    print("Wins          :", report["wins"])
    print("Losses        :", report["losses"])
    print("Win Rate      :", report["win_rate"])
    print("Total PnL     :", report["total_pnl"])
    print("Total R       :", report["total_r"])
    print("Average R     :", report["average_r"])
    print("Profit Factor :", report["profit_factor"])
    print("Expectancy    :", report["expectancy"])
    print("Max Drawdown  :", report["max_drawdown"])
    print("Validation    :", result["validation"]["valid"])
    print()
    print("Strategy Ranking:")
    for strategy in performance["ranking"]:
        print(
            strategy["rank"],
            "|",
            strategy["strategy"],
            "| Trades:",
            strategy["trades"],
            "| Win Rate:",
            strategy["win_rate"],
            "| Avg R:",
            strategy["average_r"],
            "| PF:",
            strategy["profit_factor"],
            "| PnL:",
            strategy["pnl"],
        )
    print()
    print("========================================")
    print("XRP USD BACKTEST COMPLETE")
    print("========================================")


if __name__ == "__main__":
    main()
