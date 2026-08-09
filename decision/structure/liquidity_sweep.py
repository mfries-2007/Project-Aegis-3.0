"""
Institutional Liquidity Engine
"""


class LiquiditySweep:

    def detect(

        self,

        candles,

    ):

        result = {

            "valid": False,

            "type": "NONE",

            "equal_highs": False,

            "equal_lows": False,

            "buy_side": False,

            "sell_side": False,

            "stop_hunt": False,

            "score": 0,

            "reason": "",

        }

        if len(candles) < 20:

            return result

        recent = candles[-20:]

        tolerance = 0.0008

        highs = []

        lows = []

        for c in recent:

            highs.append(c["high"])

            lows.append(c["low"])

        equal_highs = False

        equal_lows = False

        highest = max(highs)

        lowest = min(lows)

        count = 0

        for h in highs:

            if abs(

                h - highest

            ) <= highest * tolerance:

                count += 1

        if count >= 2:

            equal_highs = True

        count = 0

        for l in lows:

            if abs(

                l - lowest

            ) <= lowest * tolerance:

                count += 1

        if count >= 2:

            equal_lows = True

        last = recent[-1]

        buy_side = False

        sell_side = False

        stop_hunt = False

        score = 0

        reason = []

        if equal_highs:

            if last["high"] > highest:

                buy_side = True

                stop_hunt = True

                score += 15

                reason.append(

                    "Buy-side liquidity swept"

                )

        if equal_lows:

            if last["low"] < lowest:

                sell_side = True

                stop_hunt = True

                score += 15

                reason.append(

                    "Sell-side liquidity swept"

                )

        result.update({

            "valid": stop_hunt,

            "type": (

                "BUY"

                if buy_side

                else

                "SELL"

                if sell_side

                else

                "NONE"

            ),

            "equal_highs": equal_highs,

            "equal_lows": equal_lows,

            "buy_side": buy_side,

            "sell_side": sell_side,

            "stop_hunt": stop_hunt,

            "score": score,

            "reason": ", ".join(reason),

        })

        return result