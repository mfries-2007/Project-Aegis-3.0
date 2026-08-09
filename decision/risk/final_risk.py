"""
Final Risk Engine
"""


class FinalRisk:

    def calculate(

        self,

        market,

        portfolio,

        performance,

        execution,

    ):

        score = (

            market

            + portfolio

            + performance

            + (100 - execution)

        ) / 4

        score = int(score)

        if score < 30:

            level = "LOW"

        elif score < 60:

            level = "MEDIUM"

        else:

            level = "HIGH"

        return {

            "score": score,

            "level": level,

        }