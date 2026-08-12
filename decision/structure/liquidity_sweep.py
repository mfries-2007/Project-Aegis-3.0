"""
Institutional Liquidity Sweep Engine
"""


class LiquiditySweep:

    def detect(
        self,
        candles,
    ):

        result = {
            "valid": False,
            "type": "NONE",
            "direction": "NONE",
            "equal_highs": False,
            "equal_lows": False,
            "buy_side": False,
            "sell_side": False,
            "stop_hunt": False,
            "score": 0,
            "reason": "",
        }

        if len(candles) < 20:
            result["reason"] = "Not enough candles"
            return result

        recent = candles[-20:]

        # The final candle is the potential sweep candle.
        # Liquidity levels must be calculated from prior candles only.
        reference = recent[:-1]

        last = recent[-1]

        tolerance = 0.0008

        highest = max(
            candle["high"]
            for candle in reference
        )

        lowest = min(
            candle["low"]
            for candle in reference
        )

        equal_high_count = sum(
            1
            for candle in reference
            if abs(candle["high"] - highest)
            <= highest * tolerance
        )

        equal_low_count = sum(
            1
            for candle in reference
            if abs(candle["low"] - lowest)
            <= lowest * tolerance
        )

        equal_highs = equal_high_count >= 2

        equal_lows = equal_low_count >= 2

        # Price takes prior equal highs: buy-side liquidity is swept.
        buy_side = (
            equal_highs
            and last["high"] > highest
        )

        # Price takes prior equal lows: sell-side liquidity is swept.
        sell_side = (
            equal_lows
            and last["low"] < lowest
        )

        # A candle taking both sides is ambiguous, not a trade setup.
        ambiguous = buy_side and sell_side

        valid = (
            (buy_side or sell_side)
            and not ambiguous
        )

        if buy_side:
            sweep_type = "BUY"

            # A high sweep supports a possible bearish reversal.
            direction = "SELL"

        elif sell_side:
            sweep_type = "SELL"

            # A low sweep supports a possible bullish reversal.
            direction = "BUY"

        else:
            sweep_type = "NONE"
            direction = "NONE"

        reasons = []

        if buy_side:
            reasons.append("Buy-side liquidity swept")

        if sell_side:
            reasons.append("Sell-side liquidity swept")

        if ambiguous:
            reasons.append(
                "Both liquidity sides swept: ambiguous"
            )

        result.update(
            {
                "valid": valid,
                "type": sweep_type,
                "direction": direction,
                "equal_highs": equal_highs,
                "equal_lows": equal_lows,
                "buy_side": buy_side,
                "sell_side": sell_side,
                "stop_hunt": valid,
                "score": 15 if valid else 0,
                "reason": ", ".join(reasons),
            }
        )

        return result