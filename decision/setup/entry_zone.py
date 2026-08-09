"""
Professional Entry Zone
"""


class EntryZone:

    def calculate(
        self,
        analysis,
        current_price,
    ):

        ind = analysis["indicators"]

        ema20 = ind["ema20"]
        atr = ind["atr14"]

        recommendation = analysis["recommendation"]

        if "BUY" in recommendation:

            ideal = ema20

            return {

                "ideal": round(ideal, 2),

                "minimum": round(ideal - atr * 0.30, 2),

                "maximum": round(ideal + atr * 0.30, 2),

            }

        if "SELL" in recommendation:

            ideal = ema20

            return {

                "ideal": round(ideal, 2),

                "minimum": round(ideal - atr * 0.30, 2),

                "maximum": round(ideal + atr * 0.30, 2),

            }

        return {

            "ideal": current_price,

            "minimum": current_price,

            "maximum": current_price,

        }