"""
Professional AI Verdict Engine

The Verdict Engine is a final quality gate.

It is intentionally selective.
A setup must have strong probability,
confidence, quality and execution confirmation
before AEGIS is allowed to execute it.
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

        bull_probability = probability.get(
            "bull",
            0,
        )

        bear_probability = probability.get(
            "bear",
            0,
        )

        edge = max(
            bull_probability,
            bear_probability,
        )

        # -------------------------------------------------
        # HARD RISK BLOCK
        # -------------------------------------------------

        if risk_score >= 70:

            return {
                "verdict": "AVOID",
                "message": "Risk too high",
            }

        # -------------------------------------------------
        # MARKET STATE BLOCK
        # -------------------------------------------------

        if market_state == "VOLATILE":

            return {
                "verdict": "WAIT",
                "message": "Market too volatile",
            }

        # -------------------------------------------------
        # TRADE QUALITY
        # -------------------------------------------------

        quality = str(
            trade_quality or "F"
        ).upper()

        institutional_quality = (
            quality == "A+"
        )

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
        # EXECUTION CONFIRMATION
        # -------------------------------------------------

        execution_confirmed = (

            trigger_confirmed

            and (
                volume_confirmed
                or mtf_confirmed
            ) 

        )

        # -------------------------------------------------
        # INSTITUTIONAL GRADE
        #
        # Highest quality.
        # Requires every major condition.
        # -------------------------------------------------

        if (

            confidence >= 90

            and edge >= 80

            and institutional_quality

            and risk_score < 40

        ):

            if execution_confirmed:

                return {
                    "verdict": "EXECUTE",
                    "message": "Institutional Grade Setup",
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Institutional setup awaiting "
                    "execution confirmation",
            }

        # -------------------------------------------------
        # HIGH CONVICTION
        #
        # Strong setup.
        # Still requires complete confirmation.
        # -------------------------------------------------

        if (

            confidence >= 82

            and edge >= 72

            and strong_quality

            and risk_score < 40

        ):

            if execution_confirmed:

                return {
                    "verdict": "HIGH CONVICTION",
                    "message":
                        "High conviction confirmed setup",
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Strong setup awaiting execution confirmation",
            }

        # -------------------------------------------------
        # GOOD SETUP
        #
        # Tradable, but still selective.
        # -------------------------------------------------

        if (

            confidence >= 75

            and edge >= 65

            and acceptable_quality

            and risk_score < 35

        ):

            if execution_confirmed:

                return {
                    "verdict": "GOOD",
                    "message":
                        "High quality confirmed setup",
                }

            return {
                "verdict": "WATCH",
                "message":
                    "High quality setup awaiting confirmation",
            }

        # -------------------------------------------------
        # WATCH
        #
        # Potential setup, not executable.
        # -------------------------------------------------

        if (

            confidence >= 60

            and edge >= 60

        ):

            return {
                "verdict": "WATCH",
                "message":
                    "Potential setup, confirmation required",
            }

        # -------------------------------------------------
        # NO TRADE
        # -------------------------------------------------

        return {
            "verdict": "NO TRADE",
            "message": "Insufficient setup quality",
        }