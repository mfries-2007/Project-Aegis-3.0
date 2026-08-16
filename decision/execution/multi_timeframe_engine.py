"""
Professional Multi Timeframe Engine
"""


class MultiTimeframeEngine:

    def analyze(

        self,

        one_min,

        five_min,

        fifteen_min,

    ):

        score = 0

        reasons = []

        # --------------------
        # Trend Alignment
        # --------------------

        if (

            one_min["trend"]

            == five_min["trend"]

            == fifteen_min["trend"]

        ):

            score += 40

            reasons.append(

                "Trend aligned across 1m/5m/15m"

            )

        elif (

            five_min["trend"]

            == fifteen_min["trend"]

        ):

            score += 25

            reasons.append(

                "Higher timeframe aligned"

            )

        # --------------------
        # Recommendation
        # --------------------

        if (

            one_min["recommendation"]

            == five_min["recommendation"]

        ):

            score += 25

            reasons.append(

                "Entry timeframe confirmed"

            )

        # --------------------
        # Strength
        # --------------------

        if (

            one_min["strength"]

            == "STRONG"

            and

            five_min["strength"]

            == "STRONG"

        ):

            score += 20

            reasons.append(

                "Momentum aligned"

            )

        confirmed = score >= 60

        # --------------------
        # MTF Trend
        # --------------------

        if (

            five_min["trend"]

            == fifteen_min["trend"]

        ):

            trend = five_min["trend"]

        else:

            trend = one_min["trend"]

        return {

            "confirmed": confirmed,

            "score": score,

            "reasons": reasons,

            "trend": trend,

        }