"""
Swing High / Swing Low Detector
"""


class SwingDetector:

    def detect(

        self,

        candles,

        left=3,

        right=3,

    ):

        swing_highs = []
        swing_lows = []

        if len(candles) < left + right + 5:

            return {

                "highs": [],

                "lows": [],

            }

        for i in range(left, len(candles) - right):

            high = candles[i]["high"]
            low = candles[i]["low"]

            high_ok = True
            low_ok = True

            # Left candles

            for j in range(i - left, i):

                if candles[j]["high"] >= high:

                    high_ok = False

                if candles[j]["low"] <= low:

                    low_ok = False

            # Right candles

            for j in range(i + 1, i + right + 1):

                if candles[j]["high"] > high:

                    high_ok = False

                if candles[j]["low"] < low:

                    low_ok = False

            if high_ok:

                swing_highs.append(

                    {

                        "index": i,

                        "price": high,

                    }

                )

            if low_ok:

                swing_lows.append(

                    {

                        "index": i,

                        "price": low,

                    }

                )

        return {

            "highs": swing_highs,

            "lows": swing_lows,

        }