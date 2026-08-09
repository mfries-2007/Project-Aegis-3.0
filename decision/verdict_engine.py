"""
Professional AI Verdict Engine
"""


class VerdictEngine:

    def calculate(

        self,

        confidence,

        probability,

        trade_quality,

        leverage,

        risk_score,

        market_state,

    ):

        edge = max(

            probability["bull"],

            probability["bear"],

        )

        # ---------------------------------
        # Reject dangerous trades
        # ---------------------------------

        if risk_score >= 80:

            return {

                "verdict": "AVOID",

                "message": "Risk too high",

            }

        if market_state == "VOLATILE":

            return {

                "verdict": "WAIT",

                "message": "Market too volatile",

            }

        # ---------------------------------
        # Institutional Grade
        # ---------------------------------

        if (

            confidence >= 90

            and edge >= 80

            and trade_quality == "INSTITUTIONAL"

        ):

            return {

                "verdict": "EXECUTE",

                "message": "Institutional Grade Setup",

            }

        if (

            confidence >= 80

            and edge >= 70

        ):

            return {

                "verdict": "HIGH CONVICTION",

                "message": "Strong Probability Setup",

            }

        if confidence >= 70:

            return {

                "verdict": "GOOD",

                "message": "Tradable Setup",

            }

        if confidence >= 60:

            return {

                "verdict": "WATCH",

                "message": "Wait for confirmation",

            }

        return {

            "verdict": "NO TRADE",

            "message": "Low Confidence",

        }