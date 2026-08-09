"""
Professional Change Of Character Detector
"""


class CHOCHDetector:

    def detect(

        self,

        trend,

        bos,

    ):

        result = {

            "confirmed": False,

            "direction": "NONE",

            "strength": 0,

            "quality": "NONE",

            "score": 0,

            "reason": "",

        }

        if not bos["confirmed"]:

            result["reason"] = "No BOS"

            return result

        # -------------------------
        # Bear Trend -> Bullish CHOCH
        # -------------------------

        if (

            trend == "BEARISH"

            and bos["direction"] == "BULLISH"

        ):

            strength = min(

                bos["strength"] + 10,

                100,

            )

            if strength >= 80:

                quality = "VERY_HIGH"

                score = 10

            elif strength >= 60:

                quality = "HIGH"

                score = 8

            elif strength >= 40:

                quality = "GOOD"

                score = 6

            elif strength >= 20:

                quality = "AVERAGE"

                score = 4

            else:

                quality = "LOW"

                score = 2

            result.update(

                {

                    "confirmed": True,

                    "direction": "BULLISH",

                    "strength": strength,

                    "quality": quality,

                    "score": score,

                    "reason": "Bullish Change of Character",

                }

            )

            return result

        # -------------------------
        # Bull Trend -> Bearish CHOCH
        # -------------------------

        if (

            trend == "BULLISH"

            and bos["direction"] == "BEARISH"

        ):

            strength = min(

                bos["strength"] + 10,

                100,

            )

            if strength >= 80:

                quality = "VERY_HIGH"

                score = 10

            elif strength >= 60:

                quality = "HIGH"

                score = 8

            elif strength >= 40:

                quality = "GOOD"

                score = 6

            elif strength >= 20:

                quality = "AVERAGE"

                score = 4

            else:

                quality = "LOW"

                score = 2

            result.update(

                {

                    "confirmed": True,

                    "direction": "BEARISH",

                    "strength": strength,

                    "quality": quality,

                    "score": score,

                    "reason": "Bearish Change of Character",

                }

            )

            return result

        result["reason"] = "Trend continuation"

        return result