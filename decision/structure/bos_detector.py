"""
Professional Break of Structure Detector
"""


class BOSDetector:

    def detect(

        self,

        current_price,

        swings,

    ):

        result = {

            "confirmed": False,

            "direction": "NONE",

            "level": None,

            "strength": 0,

            "quality": "NONE",

            "score": 0,

            "break_distance": 0,

            "reason": "",

        }

        highs = swings["highs"]

        lows = swings["lows"]

        if len(highs) < 2 or len(lows) < 2:

            result["reason"] = "Not enough swing points"

            return result

        previous_high = highs[-2]["price"]

        latest_high = highs[-1]["price"]

        previous_low = lows[-2]["price"]

        latest_low = lows[-1]["price"]

        # -------------------------
        # Bullish BOS
        # -------------------------

        if (

            latest_high > previous_high

            and current_price > previous_high

        ):

            distance = current_price - previous_high

            strength = min(

                int(distance * 5),

                100,

            )

            if strength >= 80:

                quality = "VERY_HIGH"

                grade = 15

            elif strength >= 60:

                quality = "HIGH"

                grade = 12

            elif strength >= 40:

                quality = "GOOD"

                grade = 9

            elif strength >= 20:

                quality = "AVERAGE"

                grade = 6

            else:

                quality = "LOW"

                grade = 3

            result.update(

                {

                    "confirmed": True,

                    "direction": "BULLISH",

                    "level": previous_high,

                    "strength": strength,

                    "quality": quality,

                    "score": grade,

                    "break_distance": round(

                        distance,

                        2,

                    ),

                    "reason": "Bullish BOS",

                }

            )

            return result

        # -------------------------
        # Bearish BOS
        # -------------------------

        if (

            latest_low < previous_low

            and current_price < previous_low

        ):

            distance = previous_low - current_price

            strength = min(

                int(distance * 5),

                100,

            )

            if strength >= 80:

                quality = "VERY_HIGH"

                grade = 15

            elif strength >= 60:

                quality = "HIGH"

                grade = 12

            elif strength >= 40:

                quality = "GOOD"

                grade = 9

            elif strength >= 20:

                quality = "AVERAGE"

                grade = 6

            else:

                quality = "LOW"

                grade = 3

            result.update(

                {

                    "confirmed": True,

                    "direction": "BEARISH",

                    "level": previous_low,

                    "strength": strength,

                    "quality": quality,

                    "score": grade,

                    "break_distance": round(

                        distance,

                        2,

                    ),

                    "reason": "Bearish BOS",

                }

            )

            return result

        result["reason"] = "No Break of Structure"

        return result