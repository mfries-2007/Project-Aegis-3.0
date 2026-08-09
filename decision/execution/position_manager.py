"""
Professional Position Management Engine
"""


class PositionManager:

    def manage(

        self,

        position,

        analysis,

        probability,

        confidence,

    ):

        if not position:

            return {

                "action": "NONE",

                "reason": "No Open Position",

            }

        side = position.get("side", "").upper()

        bull = probability["bull"]

        bear = probability["bear"]

        trend = analysis["trend"]

        recommendation = analysis["recommendation"]

        # -----------------------------
        # LONG POSITION
        # -----------------------------

        if side == "LONG":

            if bear >= 75:

                return {

                    "action": "EXIT",

                    "reason": "Bearish probability extremely high",

                }

            if trend == "BEARISH":

                return {

                    "action": "REDUCE",

                    "reason": "Trend reversed",

                }

            if confidence >= 85:

                return {

                    "action": "ADD",

                    "reason": "High confidence continuation",

                }

            return {

                "action": "HOLD",

                "reason": recommendation,

            }

        # -----------------------------
        # SHORT POSITION
        # -----------------------------

        if side == "SHORT":

            if bull >= 75:

                return {

                    "action": "EXIT",

                    "reason": "Bullish probability extremely high",

                }

            if trend == "BULLISH":

                return {

                    "action": "REDUCE",

                    "reason": "Trend reversed",

                }

            if confidence >= 85:

                return {

                    "action": "ADD",

                    "reason": "High confidence continuation",

                }

            return {

                "action": "HOLD",

                "reason": recommendation,

            }

        return {

            "action": "NONE",

            "reason": "Unknown Position",

        }