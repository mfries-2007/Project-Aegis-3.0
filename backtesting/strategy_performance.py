"""
AEGIS Strategy Performance Analyzer
"""


class StrategyPerformance:

    def analyze(
        self,
        result,
    ):

        engine_result = (
            result.get("result")
            if isinstance(result, dict)
            and "result" in result
            else result
        )
        trades = (
            engine_result.get("completed_trades")
            if isinstance(engine_result, dict)
            else result.get("completed_trades")
        ) or []

        strategies = {}

        # -----------------------------------------------------
        # Build strategy statistics
        # -----------------------------------------------------

        for trade in trades or []:

            strategy = trade.get(
                "strategy",
                "UNKNOWN",
            )

            if strategy not in strategies:

                strategies[strategy] = {
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "gross_profit": 0.0,
                    "gross_loss": 0.0,
                    "pnl": 0.0,
                    "r": 0.0,
                    "best_pnl": None,
                    "worst_pnl": None,
                    "max_drawdown": 0.0,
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

            # -------------------------------------------------
            # Win / Loss
            # -------------------------------------------------

            if pnl > 0:

                stats["wins"] += 1
                stats["gross_profit"] += pnl

            elif pnl < 0:

                stats["losses"] += 1
                stats["gross_loss"] += abs(
                    pnl
                )

            # -------------------------------------------------
            # PnL / R
            # -------------------------------------------------

            stats["pnl"] += pnl

            stats["r"] += r_multiple

            # -------------------------------------------------
            # Best / Worst
            # -------------------------------------------------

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

            if trades_count <= 0:

                continue

            # ---------------------------------------------
            # Win rate
            # ---------------------------------------------

            stats["win_rate"] = round(
                (
                    stats["wins"]
                    / trades_count
                )
                * 100,
                2,
            )

            # ---------------------------------------------
            # Average PnL
            # ---------------------------------------------

            stats["average_pnl"] = round(
                stats["pnl"]
                / trades_count,
                8,
            )

            # ---------------------------------------------
            # Average R
            # ---------------------------------------------

            stats["average_r"] = round(
                stats["r"]
                / trades_count,
                4,
            )

            # ---------------------------------------------
            # Profit Factor
            # ---------------------------------------------

            if stats["gross_loss"] > 0:

                stats["profit_factor"] = round(
                    stats["gross_profit"]
                    / stats["gross_loss"],
                    4,
                )

            elif stats["gross_profit"] > 0:

                stats["profit_factor"] = float(
                    "inf"
                )

            else:

                stats["profit_factor"] = 0.0

        # -----------------------------------------------------
        # Strategy ranking
        # -----------------------------------------------------

        ranked = sorted(

            strategies.items(),

            key=lambda item: (
                item[1]["pnl"],
                item[1]["average_r"],
                item[1]["win_rate"],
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

                    "pnl": round(
                        stats["pnl"],
                        8,
                    ),

                    "win_rate": stats[
                        "win_rate"
                    ],

                    "trades": stats[
                        "trades"
                    ],

                    "average_r": stats[
                        "average_r"
                    ],

                    "profit_factor": stats[
                        "profit_factor"
                    ],
                }
            )

        return {
            "strategies": strategies,
            "ranking": ranking,
        }