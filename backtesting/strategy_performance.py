"""
AEGIS Strategy Performance Analyzer
"""


class StrategyPerformance:

    def analyze(
        self,
        result,
    ):

        trades = result.get(
            "completed_trades",
            [],
        )

        strategies = {}

        for trade in trades:

            strategy = trade.get(
                "strategy",
                "UNKNOWN",
            )

            if strategy not in strategies:

                strategies[strategy] = {
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "pnl": 0.0,
                    "r": 0.0,
                    "best_pnl": None,
                    "worst_pnl": None,
                }

            stats = strategies[
                strategy
            ]

            pnl = float(
                trade.get(
                    "pnl",
                    0,
                )
            )

            r_multiple = float(
                trade.get(
                    "r_multiple",
                    0,
                )
            )

            stats["trades"] += 1

            if pnl > 0:

                stats["wins"] += 1

            elif pnl < 0:

                stats["losses"] += 1

            stats["pnl"] += pnl

            stats["r"] += r_multiple

            if (
                stats["best_pnl"] is None
                or pnl > stats["best_pnl"]
            ):

                stats["best_pnl"] = pnl

            if (
                stats["worst_pnl"] is None
                or pnl < stats["worst_pnl"]
            ):

                stats["worst_pnl"] = pnl

        # -----------------------------------------------------
        # Derived statistics
        # -----------------------------------------------------

        for stats in strategies.values():

            trades_count = stats[
                "trades"
            ]

            if trades_count > 0:

                stats["win_rate"] = round(
                    (
                        stats["wins"]
                        / trades_count
                    )
                    * 100,
                    2,
                )

                stats["average_pnl"] = round(
                    stats["pnl"]
                    / trades_count,
                    8,
                )

                stats["average_r"] = round(
                    stats["r"]
                    / trades_count,
                    4,
                )

            else:

                stats["win_rate"] = 0.0

                stats["average_pnl"] = 0.0

                stats["average_r"] = 0.0

        # -----------------------------------------------------
        # Rank strategies
        # -----------------------------------------------------

        ranked = sorted(
            strategies.items(),
            key=lambda item: (
                item[1]["pnl"],
                item[1]["average_r"],
            ),
            reverse=True,
        )

        ranking = []

        for index, (
            strategy,
            stats,
        ) in enumerate(
            ranked,
            start=1,
        ):

            ranking.append(
                {
                    "rank": index,
                    "strategy": strategy,
                    "pnl": stats["pnl"],
                    "win_rate": stats[
                        "win_rate"
                    ],
                    "trades": stats[
                        "trades"
                    ],
                    "average_r": stats[
                        "average_r"
                    ],
                }
            )

        return {
            "strategies": strategies,
            "ranking": ranking,
        }