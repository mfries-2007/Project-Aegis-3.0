"""
Professional Trade Quality Engine
"""


class TradeQuality:

    def calculate(

        self,

        analysis,

        strategy,

        confidence,

        probability,

        risk_score,

        confluence,

    ):

        score = 0

        score += confidence

        score += confluence["score"]

        score += probability["bull"]

        score -= risk_score

        score = max(

            0,

            min(

                score,

                100,

            ),

        )

        if score >= 90:

            return "A+"

        elif score >= 80:

            return "A"

        elif score >= 70:

            return "B"

        elif score >= 60:

            return "C"

        elif score >= 50:

            return "D"

        return "F"