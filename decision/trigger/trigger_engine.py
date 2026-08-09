"""
Professional Trigger Engine
"""


class TriggerEngine:

    def build(

        self,

        analysis,

        setup,

        pullback,

        price,

    ):

        result = {

            "valid": False,

            "trigger": "NONE",

            "strength": 0,

            "reason": "",

        }

        if not setup["valid"]:

            result["reason"] = "No setup"

            return result

        if not pullback["valid"]:

            result["reason"] = "Waiting for pullback"

            return result

        candles = analysis["candles"]

        if len(candles) < 2:

            result["reason"] = "Not enough candles"

            return result

        previous = candles[-2]

        current = candles[-1]

        # -------------------------
        # BUY Trigger
        # -------------------------

        if setup["direction"] == "BUY":

            if (

                current["close"] > current["open"]

                and current["close"] > previous["high"]

            ):

                result["valid"] = True

                result["trigger"] = "Bullish Break"

                result["strength"] = 10

                result["reason"] = "Bullish confirmation candle"

                return result

        # -------------------------
        # SELL Trigger
        # -------------------------

        if setup["direction"] == "SELL":

            if (

                current["close"] < current["open"]

                and current["close"] < previous["low"]

            ):

                result["valid"] = True

                result["trigger"] = "Bearish Break"

                result["strength"] = 10

                result["reason"] = "Bearish confirmation candle"

                return result

        result["reason"] = "Waiting for confirmation"

        return result