class EntryTrigger:

    def confirm(

        self,

        candles,

        side,

    ):

        if len(candles) < 2:

            return {

                "valid": False,

            }

        prev = candles[-2]

        curr = candles[-1]

        if side == "BUY":

            bullish = (

                prev["close"] < prev["open"]

                and curr["close"] > curr["high"] * 0.995

            )

            return {

                "valid": bullish,

                "pattern": "Bullish Confirmation",

            }

        bearish = (

            prev["close"] > prev["open"]

            and curr["close"] < curr["low"] * 1.005

        )

        return {

            "valid": bearish,

            "pattern": "Bearish Confirmation",

        }