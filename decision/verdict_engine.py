"""
Professional AI Verdict Engine

Final quality gate for AEGIS.

SCALP and SWING use different confirmation requirements.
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
        mode="SCALP",
    ):

        mode = str(mode).upper()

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
        # MODE-SPECIFIC CONFIRMATION
        # -------------------------------------------------

        if mode == "SCALP":

            execution_confirmed = (
                trigger_confirmed
                and (
                    volume_confirmed
                    or mtf_confirmed
                )
            )

            institutional_confidence = 88
            institutional_edge = 78

            conviction_confidence = 78
            conviction_edge = 70

            good_confidence = 70
            good_edge = 62

            watch_confidence = 55
            watch_edge = 55

        else:

            execution_confirmed = (
                trigger_confirmed
                and volume_confirmed
                and mtf_confirmed
            )

            institutional_confidence = 90
            institutional_edge = 80

            conviction_confidence = 82
            conviction_edge = 72

            good_confidence = 75
            good_edge = 65

            watch_confidence = 60
            watch_edge = 60

        # -------------------------------------------------
        # INSTITUTIONAL GRADE
        # -------------------------------------------------

        if (
            confidence >= institutional_confidence
            and edge >= institutional_edge
            and institutional_quality
            and risk_score < 40
        ):

            if execution_confirmed:

                return {
                    "verdict": "EXECUTE",
                    "message": (
                        "Institutional Grade "
                        + mode
                        + " Setup"
                    ),
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Institutional setup awaiting "
                    "execution confirmation",
            }

        # -------------------------------------------------
        # HIGH CONVICTION
        # -------------------------------------------------

        if (
            confidence >= conviction_confidence
            and edge >= conviction_edge
            and strong_quality
            and risk_score < 40
        ):

            if execution_confirmed:

                return {
                    "verdict": "HIGH CONVICTION",
                    "message":
                        "High conviction "
                        + mode
                        + " setup confirmed",
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Strong setup awaiting "
                    "execution confirmation",
            }

        # -------------------------------------------------
        # GOOD SETUP
        # -------------------------------------------------

        if (
            confidence >= good_confidence
            and edge >= good_edge
            and acceptable_quality
            and risk_score < 35
        ):

            if execution_confirmed:

                return {
                    "verdict": "GOOD",
                    "message":
                        "High quality "
                        + mode
                        + " setup confirmed",
                }

            return {
                "verdict": "WATCH",
                "message":
                    "High quality setup awaiting confirmation",
            }

        # -------------------------------------------------
        # WATCH
        # -------------------------------------------------

        if (
            confidence >= watch_confidence
            and edge >= watch_edge
        ):

            return {
                "verdict": "WATCH",
                "message":
                    mode
                    + " setup requires confirmation",
            }

        # -------------------------------------------------
        # NO TRADE
        # -------------------------------------------------

        return {
            "verdict": "NO TRADE",
            "message": "Insufficient setup quality",
        }