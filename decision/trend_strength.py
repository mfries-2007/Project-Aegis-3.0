"""
Professional Trend Strength Engine
"""


class TrendStrength:

    def calculate(
        self,
        analysis,
        structure,
    ):

        score = 0

        reasons = []

        indicators = analysis.get(
            "indicators",
            {},
        )

        adx = indicators.get(
            "adx14"
        )

        ema20 = indicators.get(
            "ema20"
        )

        ema50 = indicators.get(
            "ema50"
        )

        price = analysis.get(
            "close"
        )

        # -------------------------------------------------
        # ADX
        # -------------------------------------------------

        if adx is not None:

            if adx >= 40:

                score += 40

                reasons.append(
                    "Very Strong ADX"
                )

            elif adx >= 30:

                score += 30

                reasons.append(
                    "Strong ADX"
                )

            elif adx >= 20:

                score += 20

                reasons.append(
                    "Healthy Trend"
                )

            else:

                reasons.append(
                    "Weak Trend"
                )

        # -------------------------------------------------
        # EMA ALIGNMENT
        # -------------------------------------------------

        if (
            ema20 is not None
            and ema50 is not None
        ):

            if ema20 > ema50:

                score += 20

                reasons.append(
                    "EMA20 > EMA50"
                )

            elif ema20 < ema50:

                score += 20

                reasons.append(
                    "EMA20 < EMA50"
                )

        # -------------------------------------------------
        # BREAK OF STRUCTURE
        # -------------------------------------------------

        if structure.get(
            "bos",
            False,
        ):

            score += 20

            reasons.append(
                "Break Of Structure"
            )

        # -------------------------------------------------
        # CHANGE OF CHARACTER
        # -------------------------------------------------

        if structure.get(
            "choch",
            False,
        ):

            score += 10

            reasons.append(
                "Change Of Character"
            )

        # -------------------------------------------------
        # PRICE LOCATION
        # -------------------------------------------------

        if (
            price is not None
            and ema20 is not None
        ):

            score += 10

            if price > ema20:

                reasons.append(
                    "Price above EMA20"
                )

            else:

                reasons.append(
                    "Price below EMA20"
                )

        # -------------------------------------------------
        # LIMIT
        # -------------------------------------------------

        score = min(
            score,
            100,
        )

        # -------------------------------------------------
        # STRENGTH CLASSIFICATION
        # -------------------------------------------------

        if score >= 80:

            strength = "EXTREME"

        elif score >= 65:

            strength = "VERY_STRONG"

        elif score >= 50:

            strength = "STRONG"

        elif score >= 30:

            strength = "MODERATE"

        else:

            strength = "WEAK"

        return {

            "score": score,

            "strength": strength,

            "reasons": reasons,

        }