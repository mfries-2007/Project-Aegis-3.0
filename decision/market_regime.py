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

        # Choppy — checked BEFORE the CHOCH/TRANSITION branch: a
        # structure flip inside a range is range noise, not a regime
        # change. (2026-09-20 round fix: RANGING used to be checked
        # AFTER choch, so near-constant 1m CHOCH prints labeled
        # virtually every candle TRANSITION — 561/561 round trades —
        # and the approved TRANSITION ban then blocked all trading.)
        if adx < 20:

            return {

                "name": "RANGING",

                "score": 4,

            }

        # Transition — only reachable when 20 <= ADX < 25 or trending
        # sideways: momentum neither trending nor ranging, so a CHOCH
        # here is a genuine regime change.
        if choch:

            return {

                "name": "TRANSITION",

                "score": 6,

            }

        return {

            "name": "NEUTRAL",

            "score": 5,

        }