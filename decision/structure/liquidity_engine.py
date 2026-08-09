"""
Professional Liquidity Sweep Engine
"""


class LiquidityEngine:

    def detect(

        self,

        candles,

        swings,

    ):

        result = {

            "valid": False,

            "type": "NONE",

            "direction": "NONE",

            "strength": 0,

            "quality": "NONE",

            "score": 0,

            "level": None,

            "swept_price": None,

            "rejected_price": None,

            "sweep_distance": 0,

            "reason": "",

        }

        if len(candles) < 5:

            result["reason"] = "Not enough candles"

            return result

        swing_highs = swings["highs"]

        swing_lows = swings["lows"]

        if not swing_highs or not swing_lows:

            result["reason"] = "No swing points"

            return result

        candle = candles[-1]

        high = candle["high"]

        low = candle["low"]

        close = candle["close"]

        buy_level = swing_highs[-1]["price"]

        sell_level = swing_lows[-1]["price"]

        # -------------------------------------------------
        # BUY SIDE LIQUIDITY
        # -------------------------------------------------

        if (

            high > buy_level

            and close < buy_level

        ):

            distance = high - buy_level

            strength = min(

                int(distance * 8),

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

                    "valid": True,

                    "type": "BUY_SIDE",

                    "direction": "SELL",

                    "strength": strength,

                    "quality": quality,

                    "score": score,

                    "level": buy_level,

                    "swept_price": high,

                    "rejected_price": close,

                    "sweep_distance": round(

                        distance,

                        2,

                    ),

                    "reason": "Buy-side liquidity sweep",

                }

            )

            return result

        # -------------------------------------------------
        # SELL SIDE LIQUIDITY
        # -------------------------------------------------

        if (

            low < sell_level

            and close > sell_level

        ):

            distance = sell_level - low

            strength = min(

                int(distance * 8),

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

                    "valid": True,

                    "type": "SELL_SIDE",

                    "direction": "BUY",

                    "strength": strength,

                    "quality": quality,

                    "score": score,

                    "level": sell_level,

                    "swept_price": low,

                    "rejected_price": close,

                    "sweep_distance": round(

                        distance,

                        2,

                    ),

                    "reason": "Sell-side liquidity sweep",

                }

            )

            return result

        result["reason"] = "No liquidity sweep"

        return result