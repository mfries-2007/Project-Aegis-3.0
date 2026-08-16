"""
AEGIS Backtest Report
"""


class BacktestReport:

    def generate(
        self,
        trades,
    ):

        completed = [
            trade
            for trade in trades
            if trade.get("exit") is not None
        ]

        total = len(
            completed
        )

        wins = 0
        losses = 0

        total_r = 0

        gross_profit = 0
        gross_loss = 0

        for trade in completed:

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

            total_r += r_multiple

            if pnl > 0:

                wins += 1

                gross_profit += pnl

            elif pnl < 0:

                losses += 1

                gross_loss += abs(
                    pnl
                )

        if total > 0:

            win_rate = (
                wins / total
            ) * 100

            average_r = (
                total_r / total
            )

        else:

            win_rate = 0
            average_r = 0

        if gross_loss > 0:

            profit_factor = (
                gross_profit
                / gross_loss
            )

        else:

            profit_factor = (
                float("inf")
                if gross_profit > 0
                else 0
            )

        expectancy = (
            total_r / total
            if total > 0
            else 0
        )

        return {
            "total": total,
            "wins": wins,
            "losses": losses,
            "win_rate": round(
                win_rate,
                2,
            ),
            "average_r": round(
                average_r,
                4,
            ),
            "expectancy": round(
                expectancy,
                4,
            ),
            "profit_factor": (
                round(
                    profit_factor,
                    4,
                )
                if profit_factor != float("inf")
                else "INF"
            ),
            "gross_profit": round(
                gross_profit,
                8,
            ),
            "gross_loss": round(
                gross_loss,
                8,
            ),
        }