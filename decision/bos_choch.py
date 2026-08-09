"""
Break Of Structure (BOS)
Change Of Character (CHOCH)
"""


class BOSCHOCH:

    def detect(
        self,
        candles,
        structure,
    ):

        if len(candles) < 25:

            return {

                "bos": False,

                "choch": False,

                "direction": None,

            }

        highs = [

            c["high"]

            for c in candles[-10:]

        ]

        lows = [

            c["low"]

            for c in candles[-10:]

        ]

        recent_high = max(highs[:-1])

        recent_low = min(lows[:-1])

        current = candles[-1]

        bos = False
        choch = False
        direction = None

        if structure["structure"] == "UPTREND":

            if current["high"] > recent_high:

                bos = True
                direction = "BUY"

            elif current["low"] < recent_low:

                choch = True
                direction = "SELL"

        elif structure["structure"] == "DOWNTREND":

            if current["low"] < recent_low:

                bos = True
                direction = "SELL"

            elif current["high"] > recent_high:

                choch = True
                direction = "BUY"

        return {

            "bos": bos,

            "choch": choch,

            "direction": direction,

            "recent_high": recent_high,

            "recent_low": recent_low,

        }