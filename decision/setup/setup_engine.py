"""
Professional Setup Engine
"""


class SetupEngine:

    def build(

        self,

        analysis,

        price,

    ):

        result = {

            "valid": False,

            "type": "NONE",

            "direction": "NONE",

            "quality": 0,

            "score": 0,

            "reason": "",

        }

        trend = analysis["trend"]

        structure = analysis["structure"]

        location = analysis["location"]

        ob = analysis.get(

            "order_block",

            {

                "valid": False,

                "direction": None,

            },

        )

        fvg = analysis.get(

            "fvg",

            {

                "valid": False,

            },

        )

        sweep = analysis.get(

            "liquidity_sweep",

            {

                "valid": False,

                "direction": None,

            },

        )

        pd = analysis.get(

            "premium_discount",

            {

                "zone": "UNKNOWN",

            },

        )

        # -------------------------
        # BUY SETUP
        # -------------------------

        if (

            trend == "BULLISH"

            and structure["bos"]

            and pd["zone"] == "DISCOUNT"

        ):

            score = 6

            if ob["valid"] and ob["direction"] == "BUY":

                score += 2

            if fvg["valid"]:

                score += 1

            if sweep["valid"] and sweep["direction"] == "BUY":

                score += 1

            result = {

                "valid": True,

                "type": "TREND_CONTINUATION",

                "direction": "BUY",

                "quality": score,

                "score": score,

                "reason": "Bullish continuation setup",

            }

            return result

        # -------------------------
        # SELL SETUP
        # -------------------------

        if (

            trend == "BEARISH"

            and structure["bos"]

            and pd["zone"] == "PREMIUM"

        ):

            score = 6

            if ob["valid"] and ob["direction"] == "SELL":

                score += 2

            if fvg["valid"]:

                score += 1

            if sweep["valid"] and sweep["direction"] == "SELL":

                score += 1

            result = {

                "valid": True,

                "type": "TREND_CONTINUATION",

                "direction": "SELL",

                "quality": score,

                "score": score,

                "reason": "Bearish continuation setup",

            }

            return result

        result["reason"] = "No setup"

        return result