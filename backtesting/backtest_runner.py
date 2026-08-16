"""
AEGIS Backtest Runner
"""

from backtesting.backtest_engine import BacktestEngine
from backtesting.backtest_report import BacktestReport


class BacktestRunner:

    def __init__(
        self,
        analysis_service,
    ):

        self.engine = BacktestEngine(
            analysis_service
        )

        self.report = BacktestReport()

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

        result = self.engine.run(
            candles=candles,
            balance=balance,
            symbol=symbol,
            trade_mode=trade_mode,
        )

        report = self.report.generate(
            result
        )

        return {
            "result": result,
            "report": report,
        }

    # ---------------------------------------------------------
    # Run All Modes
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
    # Run All Symbols + Modes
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