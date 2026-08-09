"""
Professional Signal Strength Engine
"""


class SignalStrength:

    def calculate(

        self,

        structure,

        setup,

        pullback,

        trigger,

        order_block,

        fvg,

        liquidity,

        premium_discount,

        volume,

        mtf,

    ):

        score = 0

        reasons = []

        if structure["bos"]:
            score += 12
            reasons.append("BOS")

        if structure["choch"]:
            score += 10
            reasons.append("CHOCH")

        if setup["valid"]:
            score += 12
            reasons.append("Setup")

        if pullback["valid"]:
            score += 10
            reasons.append("Pullback")

        if trigger["valid"]:
            score += 10
            reasons.append("Trigger")

        if order_block["valid"]:
            score += order_block["score"]
            reasons.append("Order Block")

        if fvg["valid"]:
            score += fvg["score"]
            reasons.append("FVG")

        if liquidity["valid"]:
            score += liquidity["score"]
            reasons.append("Liquidity")

        if premium_discount["valid"]:
            score += premium_discount["score"]
            reasons.append("Premium/Discount")

        if volume["confirmed"]:
            score += volume["score"]
            reasons.append("Volume")

        if mtf["confirmed"]:
            score += mtf["score"]
            reasons.append("Higher Timeframe")

        score = min(score, 100)

        if score >= 90:
            grade = "A+"

        elif score >= 80:
            grade = "A"

        elif score >= 70:
            grade = "B"

        elif score >= 60:
            grade = "C"

        elif score >= 40:
            grade = "D"

        else:
            grade = "F"

        return {

            "score": score,

            "grade": grade,

            "reasons": reasons,

        }