"""
Performance Risk
"""


class PerformanceRisk:

    def calculate(

        self,

        stats,

    ):

        score = 0

        reasons = []

        winrate = stats.get(

            "win_rate",

            50,

        )

        if winrate < 40:

            score += 30

            reasons.append(

                "Poor win rate",

            )

        elif winrate < 55:

            score += 15

        loss_streak = stats.get(

            "loss_streak",

            0,

        )

        score += loss_streak * 5

        if loss_streak:

            reasons.append(

                f"{loss_streak} consecutive losses",

            )

        return {

            "score": min(score, 100),

            "reasons": reasons,

        }