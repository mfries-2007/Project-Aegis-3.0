"""
Execution Risk
"""


class ExecutionRisk:

    def calculate(

        self,

        rr,

        volume,

        mtf,

    ):

        score = 100

        reasons = []

        if rr < 2:

            score -= 25

            reasons.append(

                "Poor Risk Reward",

            )

        if not volume["confirmed"]:

            score -= 20

            reasons.append(

                "Weak Volume",

            )

        if not mtf["confirmed"]:

            score -= 20

            reasons.append(

                "Higher TF not aligned",

            )

        return {

            "score": max(score, 0),

            "reasons": reasons,

        }