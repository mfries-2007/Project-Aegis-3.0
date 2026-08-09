"""
Backtest Report
"""


class BacktestReport:

    def generate(

        self,

        trades,

    ):

        total = len(trades)

        wins = 0

        losses = 0

        skipped = 0

        for trade in trades:

            if not trade["trade"]:

                skipped += 1

                continue

            if trade["side"] in (

                "BUY",

                "SELL",

            ):

                wins += 1

        return {

            "total": total,

            "wins": wins,

            "losses": losses,

            "skipped": skipped,

        }