"""
AEGIS Backtest Runner
"""

from backtesting.backtest_engine import BacktestEngine
from backtesting.backtest_report import BacktestReport
from backtesting.backtest_validator import BacktestValidator
from backtesting.strategy_performance import StrategyPerformance
from backtesting.independent_strategy_research import IndependentStrategyResearch


class BacktestRunner:

    def __init__(
        self,
        analysis_service,
    ):

        self.engine = BacktestEngine(
            analysis_service
        )

        self.strategy_performance = StrategyPerformance()

        self.report = BacktestReport()

        self.validator = BacktestValidator()
        self.independent_research = IndependentStrategyResearch(
            fee_rate=self.engine.fee_rate
        )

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