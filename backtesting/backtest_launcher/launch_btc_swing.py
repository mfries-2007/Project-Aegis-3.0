"""AEGIS BTC SWING Backtest"""

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from market_data.candle_service import CandleService


def main():

    symbol = "BTCUSD"
    mode = "SWING"
    balance = 100

    print()
    print("========================================")
    print("BACKTEST: BTCUSD | SWING")
    print("========================================")

    analysis = AnalysisService()
    runner = BacktestRunner(analysis)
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
    print("========== BTC SWING SUMMARY ==========")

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

    print()
    print("========================================")
    print("BTC SWING BACKTEST COMPLETE")
    print("========================================")


if __name__ == "__main__":
    main()