"""
Professional Breakout Detector
"""
from operator import itemgetter


class BreakoutDetector:

    def detect(self, candles):

        result = {
            "detected": False,
            "side": None,
            "level": None,
            "confirmed": False,
            "strength": 0,
            "quality": "NONE",
            "reason": "",
        }

        if len(candles) < 30:

            result["reason"] = (
                "Not enough candles"
            )

            return result

        candles = sorted(
            candles,
            key=itemgetter("time"),
        )

        # -------------------------------------------------
        # STRUCTURE
        # -------------------------------------------------

        recent = candles[-30:]

        breakout_candle = recent[-1]

        reference = recent[:-1]

        resistance = max(
            candle["high"]
            for candle in reference
        )

        support = min(
            candle["low"]
            for candle in reference
        )

        if resistance <= support:

            result["reason"] = (
                "Invalid structure"
            )

            return result

        # -------------------------------------------------
        # BREAKOUT DISTANCE
        # -------------------------------------------------

        candle_range = (
            breakout_candle["high"]
            - breakout_candle["low"]
        )

        if candle_range <= 0:

            result["reason"] = (
                "Invalid breakout candle"
            )

            return result

        # -------------------------------------------------
        # BUY BREAKOUT
        # -------------------------------------------------

        bullish_breakout = (
            breakout_candle["close"]
            > resistance
        )

        # -------------------------------------------------
        # SELL BREAKOUT
        # -------------------------------------------------

        bearish_breakout = (
            breakout_candle["close"]
            < support
        )

        # Both cannot normally happen,
        # but protect against abnormal candles.

        if (
            bullish_breakout
            and bearish_breakout
        ):

            result["reason"] = (
                "Breakout direction ambiguous"
            )

            return result

        # -------------------------------------------------
        # DIRECTION
        # -------------------------------------------------

        print(
            "\n========== BREAKOUT DEBUG =========="
        )

        print(
            "Resistance       :",
            resistance
        )

        print(
            "Support          :",
            support
        )

        print(
            "Current Close     :",
            breakout_candle["close"]
        )

        print(
            "Current High      :",
            breakout_candle["high"]
        )

        print(
            "Current Low       :",
            breakout_candle["low"]
        )

        print(
            "Bullish Breakout  :",
            bullish_breakout
        )

        print(
            "Bearish Breakout  :",
            bearish_breakout
        )

        print(
            "====================================\n"
        )

        if bullish_breakout:

            side = "BUY"

            level = resistance

            breakout_distance = (
                breakout_candle["close"]
                - resistance
            )

        elif bearish_breakout:

            side = "SELL"

            level = support

            breakout_distance = (
                support
                - breakout_candle["close"]
            )

        else:

            result["reason"] = (
                "No breakout detected"
            )

            return result

        # -------------------------------------------------
        # BREAKOUT STRENGTH
        # -------------------------------------------------

        breakout_ratio = (
            breakout_distance
            / candle_range
        )

        strength = min(
            int(
                breakout_ratio * 100
            ),
            100,
        )

        # -------------------------------------------------
        # CONFIRMATION
        # -------------------------------------------------

        # We require the candle to close meaningfully
        # beyond the broken level.

        confirmed = (
            breakout_ratio >= 0.10
        )

        if not confirmed:

            result["reason"] = (
                "Breakout too weak"
            )

            return result

        # -------------------------------------------------
        # QUALITY
        # -------------------------------------------------

        if breakout_ratio >= 0.50:

            quality = "VERY_HIGH"

        elif breakout_ratio >= 0.30:

            quality = "HIGH"

        elif breakout_ratio >= 0.20:

            quality = "GOOD"

        elif breakout_ratio >= 0.10:

            quality = "AVERAGE"

        else:

            quality = "LOW"

        # -------------------------------------------------
        # RESULT
        # -------------------------------------------------

        result.update({

            "detected": True,

            "side": side,

            "level": level,

            "confirmed": confirmed,

            "strength": strength,

            "quality": quality,

            "reason": (
                f"{side} breakout confirmed"
            ),

        })

        return result