"""
Professional Portfolio Risk Engine
"""


class PortfolioRisk:

    def calculate(

        self,

        balance,

        stats,

    ):

        score = 0

        reasons = []

        # Small account size
        if balance < 100:

            score += 35

            reasons.append(

                "Small account balance",

            )

        elif balance < 500:

            score += 20

        elif balance < 1000:

            score += 10

        # Drawdown risk
        drawdown = stats.get(

            "drawdown",

            0,

        )

        if drawdown > 20:

            score += 35

            reasons.append(

                "High drawdown",

            )

        elif drawdown > 10:

            score += 20

        # Losing streak
        loss_streak = stats.get(

            "loss_streak",

            0,

        )

        if loss_streak >= 5:

            score += 25

            reasons.append(

                "Large losing streak",

            )

        elif loss_streak >= 3:

            score += 15

        return {

            "score": min(score, 100),

            "reasons": reasons,

        }