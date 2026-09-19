"""
Institutional Liquidity Sweep Engine 2.0

Detects:
- Buy-side liquidity sweeps -> bearish reversal
- Sell-side liquidity sweeps -> bullish reversal
- Equal highs / equal lows
- Rejection strength
- Sweep quality
- Confirmation candle behavior
"""
from operator import itemgetter


class LiquiditySweep:

    def detect(self, candles):

        result = {
            "valid": False,
            "type": "NONE",
            "direction": "NONE",

            "equal_highs": False,
            "equal_lows": False,

            "buy_side": False,
            "sell_side": False,

            "stop_hunt": False,
            "rejection": False,
            "confirmed": False,

            "score": 0,
            "quality": "NONE",

            "swept_level": None,
            "sweep_distance": 0,

            "reason": "",
        }

        # -------------------------------------------------
        # MINIMUM DATA
        # -------------------------------------------------

        if len(candles) < 25:

            result["reason"] = (
                "Not enough candles"
            )

            return result

        candles = sorted(
            candles,
            key=itemgetter("time"),
        )

        # -------------------------------------------------
        # RECENT STRUCTURE
        # -------------------------------------------------

        recent = candles[-25:]

        # Last candle is the potential sweep candle.
        sweep = recent[-1]

        # Previous candles define liquidity.
        reference = recent[:-1]

        # -------------------------------------------------
        # LIQUIDITY TOLERANCE
        # -------------------------------------------------

        tolerance = 0.0005

        highest = max(
            candle["high"]
            for candle in reference
        )

        lowest = min(
            candle["low"]
            for candle in reference
        )

        # -------------------------------------------------
        # EQUAL HIGH / LOW DETECTION
        # -------------------------------------------------

        equal_high_count = sum(

            1

            for candle in reference

            if abs(
                candle["high"] - highest
            )
            <= highest * tolerance

        )

        equal_low_count = sum(

            1

            for candle in reference

            if abs(
                candle["low"] - lowest
            )
            <= lowest * tolerance

        )

        equal_highs = (
            equal_high_count >= 2
        )

        equal_lows = (
            equal_low_count >= 2
        )

        # -------------------------------------------------
        # SWEEP DETECTION
        # -------------------------------------------------

        buy_side = (

            equal_highs

            and sweep["high"] > highest

        )

        sell_side = (

            equal_lows

            and sweep["low"] < lowest

        )

        # A candle sweeping both sides is ambiguous.

        ambiguous = (
            buy_side
            and sell_side
        )

        if ambiguous:

            result["reason"] = (
                "Both liquidity sides swept"
            )

            return result

        # -------------------------------------------------
        # CANDLE RANGE
        # -------------------------------------------------

        candle_range = (
            sweep["high"]
            - sweep["low"]
        )

        if candle_range <= 0:

            result["reason"] = (
                "Invalid sweep candle"
            )

            return result

        # -------------------------------------------------
        # BUY-SIDE SWEEP
        #
        # Price moves above highs but closes
        # back below the liquidity level.
        # This supports SHORT.
        # -------------------------------------------------

        buy_rejection = (

            buy_side

            and sweep["close"] < highest

        )

        # -------------------------------------------------
        # SELL-SIDE SWEEP
        #
        # Price moves below lows but closes
        # back above the liquidity level.
        # This supports LONG.
        # -------------------------------------------------

        sell_rejection = (

            sell_side

            and sweep["close"] > lowest

        )

        # -------------------------------------------------
        # DIRECTION
        # -------------------------------------------------

        if buy_rejection:

            sweep_type = "BUY_SIDE"

            direction = "SELL"

            swept_level = highest

            sweep_distance = (
                sweep["high"]
                - highest
            )

        elif sell_rejection:

            sweep_type = "SELL_SIDE"

            direction = "BUY"

            swept_level = lowest

            sweep_distance = (
                lowest
                - sweep["low"]
            )

        else:

            result["reason"] = (
                "Liquidity taken without rejection"
            )

            return result

        # -------------------------------------------------
        # REJECTION STRENGTH
        # -------------------------------------------------

        rejection = False

        if direction == "SELL":

            rejection = (
                sweep["close"]
                <= sweep["low"]
                + candle_range * 0.45
            )

        elif direction == "BUY":

            rejection = (
                sweep["close"]
                >= sweep["high"]
                - candle_range * 0.45
            )

        # -------------------------------------------------
        # SWEEP DISTANCE
        # -------------------------------------------------

        sweep_ratio = (
            sweep_distance
            / candle_range
        )

        # Extremely tiny sweeps are usually noise.

        meaningful_sweep = (
            sweep_ratio >= 0.05
        )

        if not meaningful_sweep:

            result["reason"] = (
                "Liquidity sweep too small"
            )

            return result

        # -------------------------------------------------
        # CONFIRMATION
        #
        # A strong rejection candle itself is enough
        # for detection, while a stronger close gives
        # additional quality.
        # -------------------------------------------------

        confirmed = (
            rejection
            and meaningful_sweep
        )

        # -------------------------------------------------
        # QUALITY SCORE
        # -------------------------------------------------

        score = 0

        if direction == "SELL":

            score += 8

        elif direction == "BUY":

            score += 8

        if equal_highs or equal_lows:

            score += 3

        if rejection:

            score += 3

        if sweep_ratio >= 0.15:

            score += 3

        elif sweep_ratio >= 0.10:

            score += 2

        elif sweep_ratio >= 0.05:

            score += 1

        if confirmed:

            score += 3

        score = min(
            score,
            20,
        )

        # -------------------------------------------------
        # QUALITY CLASSIFICATION
        # -------------------------------------------------

        if score >= 18:

            quality = "VERY_HIGH"

        elif score >= 15:

            quality = "HIGH"

        elif score >= 11:

            quality = "GOOD"

        elif score >= 8:

            quality = "AVERAGE"

        else:

            quality = "LOW"

        # -------------------------------------------------
        # FINAL VALIDATION
        # -------------------------------------------------

        valid = (
            confirmed
            and meaningful_sweep
        )

        # -------------------------------------------------
        # REASON
        # -------------------------------------------------

        if direction == "SELL":

            reason = (
                "Buy-side liquidity swept "
                "and rejected"
            )

        else:

            reason = (
                "Sell-side liquidity swept "
                "and rejected"
            )

        # -------------------------------------------------
        # RESULT
        # -------------------------------------------------

        result.update({

            "valid": valid,

            "type": sweep_type,

            "direction": direction,

            "equal_highs": equal_highs,

            "equal_lows": equal_lows,

            "buy_side": buy_side,

            "sell_side": sell_side,

            "stop_hunt": valid,

            "rejection": rejection,

            "confirmed": confirmed,

            "score": score if valid else 0,

            "quality": quality if valid else "LOW",

            "swept_level": swept_level,

            "sweep_distance": sweep_distance,

            "reason": reason if valid else (
                "Liquidity sweep confirmation weak"
            ),

        })

        return result