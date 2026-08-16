"""
AEGIS Backtest Comparison
"""


class BacktestComparison:

    def compare(
        self,
        results,
    ):

        comparison = []

        for symbol, modes in results.items():

            for mode, data in modes.items():

                report = data.get(
                    "report",
                    {},
                )

                validation = data.get(
                    "validation",
                    {},
                )

                strategy_performance = (
                    data.get(
                        "strategy_performance",
                        {},
                    )
                )

                comparison.append(
                    {
                        "symbol": symbol,

                        "mode": mode,

                        "valid": validation.get(
                            "valid",
                            False,
                        ),

                        "trades": report.get(
                            "total_trades",
                            0,
                        ),

                        "wins": report.get(
                            "wins",
                            0,
                        ),

                        "losses": report.get(
                            "losses",
                            0,
                        ),

                        "win_rate": report.get(
                            "win_rate",
                            0,
                        ),

                        "pnl": report.get(
                            "total_pnl",
                            0,
                        ),

                        "profit_factor": report.get(
                            "profit_factor",
                            0,
                        ),

                        "expectancy": report.get(
                            "expectancy",
                            0,
                        ),

                        "max_drawdown": report.get(
                            "max_drawdown",
                            0,
                        ),

                        "average_r": report.get(
                            "average_r",
                            0,
                        ),

                        "strategies": (
                            strategy_performance.get(
                                "ranking",
                                [],
                            )
                        ),
                    }
                )

        return comparison