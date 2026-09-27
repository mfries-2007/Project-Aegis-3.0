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

        # Confirmation stamp: every verdict carries what was actually
        # confirmed, so downstream consumers (trade_candidate ->
        # automation payload) can distinguish "no entry yet" from
        # "entry hit but the tier held it". The 2026-09-27 accrual
        # analysis proved the second class is LIVE-INVISIBLE today:
        # 99 floor-passing ticks all died at this gate with the entry
        # already confirmed by price.
        confirmations = {
            "trigger": bool(trigger_confirmed),
            "volume": bool(volume_confirmed),
            "mtf": bool(mtf_confirmed),
        }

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
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # MARKET STATE BLOCK
        # -------------------------------------------------

        if market_state == "VOLATILE":

            return {
                "verdict": "WAIT",
                "message": "Market too volatile",
                "confirmations": confirmations,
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
                    "confirmations": confirmations,
                "confirmations": confirmations,
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Institutional setup awaiting "
                    "execution confirmation",
                "confirmations": confirmations,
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
                    "confirmations": confirmations,
                "confirmations": confirmations,
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Strong setup awaiting "
                    "execution confirmation",
                "confirmations": confirmations,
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
                "confirmations": confirmations,
                }

            return {
                "verdict": "WATCH",
                "message":
                    "High quality setup awaiting confirmation",
                "confirmations": confirmations,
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
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # NO TRADE
        # -------------------------------------------------

        return {
            "verdict": "NO TRADE",
            "message": "Insufficient setup quality",
                "confirmations": confirmations,
        }