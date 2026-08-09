"""
Professional Volatility Engine
"""


class VolatilityEngine:

    def calculate(

        self,

        analysis,

    ):

        atr = analysis["indicators"]["atr14"]

        price = analysis["close"]

        if atr is None or price <= 0:

            return {

                "state": "UNKNOWN",

                "ratio": 0,

                "score": 0,

            }

        ratio = (atr / price) * 100

        if ratio >= 1.5:

            state = "EXTREME"

            score = 100

        elif ratio >= 1.0:

            state = "HIGH"

            score = 80

        elif ratio >= 0.6:

            state = "NORMAL"

            score = 60

        elif ratio >= 0.3:

            state = "LOW"

            score = 40

        else:

            state = "DEAD"

            score = 20

        return {

            "state": state,

            "ratio": round(ratio, 3),

            "score": score,

        }