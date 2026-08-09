"""
Professional Volatility Classifier
"""


class VolatilityClassifier:

    def calculate(

        self,

        analysis,

    ):

        atr = analysis["indicators"]["atr14"]

        price = analysis["close"]

        if atr is None or price == 0:

            return {

                "state": "UNKNOWN",

                "ratio": 0,

                "score": 0,

            }

        ratio = (atr / price) * 100

        if ratio >= 2.0:

            state = "EXTREME"

            score = 10

        elif ratio >= 1.2:

            state = "HIGH"

            score = 8

        elif ratio >= 0.7:

            state = "NORMAL"

            score = 6

        elif ratio >= 0.3:

            state = "LOW"

            score = 4

        else:

            state = "VERY_LOW"

            score = 2

        return {

            "state": state,

            "ratio": ratio,

            "score": score,

        }