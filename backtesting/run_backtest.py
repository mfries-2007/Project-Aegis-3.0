"""
AEGIS Backtest Launcher
"""

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from market_data.candle_service import CandleService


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

            print(
                "Performance:",
                result[
                    "strategy_performance"
                ],
            )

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