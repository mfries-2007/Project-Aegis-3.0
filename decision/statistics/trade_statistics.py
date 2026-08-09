"""
Professional Trade Statistics
"""


class TradeStatistics:

    def __init__(self):

        self.wins = 0
        self.losses = 0

        self.total_profit = 0.0
        self.total_loss = 0.0

        self.drawdown = 0
        self.loss_streak = 0

    def record(

        self,

        pnl,

    ):

        if pnl > 0:

            self.wins += 1

            self.total_profit += pnl

            self.loss_streak = 0

        else:

            self.losses += 1

            self.total_loss += abs(pnl)

            self.loss_streak += 1

    def summary(

        self,

    ):

        trades = self.wins + self.losses

        if trades == 0:

            win_rate = 0

        else:

            win_rate = round(

                self.wins * 100 / trades,

                2,

            )

        if self.total_loss == 0:

            profit_factor = 0

        else:

            profit_factor = round(

                self.total_profit / self.total_loss,

                2,

            )

        expectancy = round(

            self.total_profit - self.total_loss,

            2,

        )

        return {

            "wins": self.wins,

            "losses": self.losses,

            "win_rate": win_rate,

            "profit_factor": profit_factor,

            "expectancy": expectancy,

            "drawdown": self.drawdown,

            "loss_streak": self.loss_streak,

        }