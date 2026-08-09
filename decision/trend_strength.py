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

        adx = analysis["indicators"]["adx14"]

        ema20 = analysis["indicators"]["ema20"]

        ema50 = analysis["indicators"]["ema50"]

        price = analysis["close"]

        # -------------------------
        # ADX
        # -------------------------

        if adx is not None:

            if adx >= 40:

                score += 4
                reasons.append("Very Strong ADX")

            elif adx >= 30:

                score += 3
                reasons.append("Strong ADX")

            elif adx >= 20:

                score += 2
                reasons.append("Healthy Trend")

            else:

                score += 0
                reasons.append("Weak Trend")

        # -------------------------
        # EMA Alignment
        # -------------------------

        if ema20 and ema50:

            if ema20 > ema50:

                score += 2
                reasons.append("EMA20 > EMA50")

            elif ema20 < ema50:

                score += 2
                reasons.append("EMA20 < EMA50")

        # -------------------------
        # BOS
        # -------------------------

        if structure["bos"]:

            score += 2
            reasons.append("Break Of Structure")

        # -------------------------
        # CHOCH
        # -------------------------

        if structure["choch"]:

            score += 1
            reasons.append("Change Of Character")

        # -------------------------
        # Price Location
        # -------------------------

        if ema20:

            if price > ema20:

                score += 1

            else:

                score += 1

        if score >= 9:

            strength = "EXTREME"

        elif score >= 7:

            strength = "VERY_STRONG"

        elif score >= 5:

            strength = "STRONG"

        elif score >= 3:

            strength = "MODERATE"

        else:

            strength = "WEAK"

        return {

            "score": score,

            "strength": strength,

            "reasons": reasons,

        }