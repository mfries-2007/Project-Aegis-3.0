class EntryTrigger:

    def confirm(
        self,
        candles,
        side,
    ):

        if len(candles) < 2:

            return {

                "valid": False,

                "pattern": "Not enough candles",

            }


        if side not in ("BUY", "SELL"):

            return {

                "valid": False,

                "pattern": "No trade direction",

            }


        prev = candles[-2]

        curr = candles[-1]


        if side == "BUY":

            bullish_previous = (

                prev["close"] < prev["open"]

            )


            bullish_current = (

                curr["close"] > curr["open"]

                and curr["close"] >= curr["high"] * 0.997

            )


            valid = (

                bullish_previous

                and bullish_current

            )


            return {

                "valid": valid,

                "pattern": (

                    "Bullish reversal"

                    if valid

                    else

                    "No bullish trigger"

                ),

            }



        if side == "SELL":

            bearish_previous = (

                prev["close"] > prev["open"]

            )


            bearish_current = (

                curr["close"] < curr["open"]

                and curr["close"] <= curr["low"] * 1.003

            )


            valid = (

                bearish_previous

                and bearish_current

            )


            return {

                "valid": valid,

                "pattern": (

                    "Bearish reversal"

                    if valid

                    else

                    "No bearish trigger"

                ),

            }