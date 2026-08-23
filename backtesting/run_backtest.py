"""
AEGIS Backtest Launcher
"""

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from market_data.candle_service import CandleService
from storage.database.trade_database import TradeDatabase


def main():

    analysis = AnalysisService()

    runner = BacktestRunner(
        analysis
    )

    candle_service = CandleService()

    balance = 100

    for symbol in (
        "BTCUSD",
        "ETHUSD",
    ):

        for mode in (
            "SCALP",
            "SWING",
        ):

            print()
            print(
                "========================================"
            )
            print(
                f"BACKTEST: {symbol} | {mode}"
            )
            print(
                "========================================"
            )

            candles = candle_service.load(
                symbol=symbol,
                resolution="1m",
            )

            print(
                "Loaded candles:",
                len(candles),
            )

            if not candles:

                print(
                    "NO SAVED CANDLES FOUND"
                )

                continue

            result = runner.run(
                candles=candles,
                balance=balance,
                symbol=symbol,
                trade_mode=mode,
            )

            trade_database = TradeDatabase()

            print()
            print(
                "Completed trades:",
                len(
                    result[
                        "result"
                    ][
                        "completed_trades"
                    ]
                ),
            )

            print(
                "Validation:",
                result[
                    "validation"
                ],
            )

            report = result["report"]
            performance = result["strategy_performance"]

            print()
            print("========== BACKTEST SUMMARY ==========")
            print("Symbol       :", symbol)
            print("Mode         :", mode)
            print("Trades       :", report["total_trades"])
            print("Wins         :", report["wins"])
            print("Losses       :", report["losses"])
            print("Win Rate     :", report["win_rate"])
            print("Total PnL    :", report["total_pnl"])
            print("Total R      :", report["total_r"])
            print("Average R    :", report["average_r"])
            print("Profit Factor:", report["profit_factor"])
            print("Expectancy   :", report["expectancy"])
            print("Max Drawdown :", report["max_drawdown"])
            print("Validation   :", result["validation"]["valid"])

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

            print("======================================")

    print()
    print(
        "========================================"
    )
    print(
        "FULL BACKTEST COMPLETE"
    )
    print(
        "========================================"
    )


if __name__ == "__main__":

    main()