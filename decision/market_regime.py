"""
Professional Market Regime
"""


class MarketRegime:

    def calculate(

        self,

        analysis,

        structure,

    ):

        adx = analysis["indicators"]["adx14"]

        atr = analysis["indicators"]["atr14"]

        trend = analysis["trend"]

        bos = structure["bos"]

        choch = structure["choch"]

        if adx is None:

            return {

                "name": "UNKNOWN",

                "score": 0,

            }

        # Strong Trend

        if adx >= 35 and bos:

            return {

                "name": "TRENDING",

                "score": 10,

            }

        # Developing Trend

        if adx >= 25 and trend != "SIDEWAYS":

            return {

                "name": "DEVELOPING",

                "score": 8,

            }

        # Transition

        if choch:

            return {

                "name": "TRANSITION",

                "score": 6,

            }

        # Choppy

        if adx < 20:

            return {

                "name": "RANGING",

                "score": 4,

            }

        return {

            "name": "NEUTRAL",

            "score": 5,

        }