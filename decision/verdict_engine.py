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

        trigger_confirmed=False,

        volume_confirmed=False,

        mtf_confirmed=False,

    ):

        # -------------------------------------------------
        # Probability Edge
        # -------------------------------------------------

        edge = max(

            probability.get(
                "bull",
                0,
            ),

            probability.get(
                "bear",
                0,
            ),

        )

        # -------------------------------------------------
        # Risk Protection
        # -------------------------------------------------

        if risk_score >= 80:

            return {

                "verdict": "AVOID",

                "message": "Risk too high",

            }

        # -------------------------------------------------
        # Market State Protection
        # -------------------------------------------------

        if market_state == "VOLATILE":

            return {

                "verdict": "WAIT",

                "message": "Market too volatile",

            }

        # -------------------------------------------------
        # Trade Quality
        # -------------------------------------------------

        quality = str(
            trade_quality
            or "F"
        ).upper()

        institutional_quality = quality == "A+"

        strong_quality = quality in (
            "A+",
            "A",
        )

        acceptable_quality = quality in (
            "A+",
            "A",
            "B",
        )

        # -------------------------------------------------
        # Execution Confirmation
        # -------------------------------------------------

        execution_confirmed = (

            trigger_confirmed

            and volume_confirmed

            and mtf_confirmed

        )

        # -------------------------------------------------
        # Institutional Grade
        # -------------------------------------------------

        if (

            confidence >= 90

            and edge >= 80

            and institutional_quality

        ):

            if execution_confirmed:

                return {

                    "verdict": "EXECUTE",

                    "message":
                        "Institutional Grade Setup",

                }

            return {

                "verdict": "WATCH",

                "message":
                    "Institutional setup awaiting execution confirmation",

            }

        # -------------------------------------------------
        # High Conviction
        # -------------------------------------------------

        if (

            confidence >= 80

            and edge >= 70

            and strong_quality

        ):

            if execution_confirmed:

                return {

                    "verdict": "HIGH CONVICTION",

                    "message":
                        "Strong Probability Setup",

                }

            return {

                "verdict": "WATCH",

                "message":
                    "Strong setup awaiting execution confirmation",

            }

        # -------------------------------------------------
        # Good Setup
        # -------------------------------------------------

        if (

            confidence >= 70

            and edge >= 60

            and acceptable_quality

        ):

            if execution_confirmed:

                return {

                    "verdict": "GOOD",

                    "message":
                        "Tradable Setup",

                }

            return {

                "verdict": "WATCH",

                "message":
                    "Tradable setup awaiting execution confirmation",

            }

        # -------------------------------------------------
        # Watch
        # -------------------------------------------------

        if (

            confidence >= 60

            and edge >= 55

        ):

            return {

                "verdict": "WATCH",

                "message":
                    "Wait for confirmation",

            }

        # -------------------------------------------------
        # No Trade
        # -------------------------------------------------

        return {

            "verdict": "NO TRADE",

            "message":
                "Low confidence setup",

        }