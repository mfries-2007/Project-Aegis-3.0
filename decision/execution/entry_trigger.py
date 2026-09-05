"""
AEGIS Entry Trigger Engine

Confirms whether the latest candles provide
a valid directional execution trigger.

This module does NOT decide trade direction.
It only confirms entry timing.
"""


class EntryTrigger:

    def confirm(
        self,
        candles,
        side,
    ):

        side = str(side).upper()

        # -------------------------------------------------
        # VALIDATION
        # -------------------------------------------------

        if candles is None or len(candles) < 2:

            return {
                "confirmed": False,
                "valid": False,
                "side": side,
                "pattern": "Insufficient candle data",
            }

        if side not in ("BUY", "SELL"):

            return {
                "confirmed": False,
                "valid": False,
                "side": side,
                "pattern": "Invalid trade side",
            }

        try:

            previous = candles[-2]
            current = candles[-1]

            previous_high = float(
                previous["high"]
            )

            previous_low = float(
                previous["low"]
            )

            current_open = float(
                current["open"]
            )

            current_high = float(
                current["high"]
            )

            current_low = float(
                current["low"]
            )

            current_close = float(
                current["close"]
            )

        except (
            KeyError,
            TypeError,
            ValueError,
        ):

            return {
                "confirmed": False,
                "valid": False,
                "side": side,
                "pattern": "Invalid candle data",
            }

        # -------------------------------------------------
        # BUY
        # -------------------------------------------------

        if side == "BUY":

            bullish_candle = (
                current_close > current_open
            )

            bullish_breakout = (
                current_high > previous_high
                and current_close > previous_high
                and bullish_candle
            )

            confirmed = bullish_breakout

            return {
                "confirmed": confirmed,
                "valid": confirmed,
                "side": "BUY",
                "pattern": (
                    "Bullish breakout"
                    if confirmed
                    else "No bullish trigger"
                ),
            }

        # -------------------------------------------------
        # SELL
        # -------------------------------------------------

        bearish_candle = (
            current_close < current_open
        )

        bearish_breakout = (
            current_low < previous_low
            and current_close < previous_low
            and bearish_candle
        )

        confirmed = bearish_breakout

        return {
            "confirmed": confirmed,
            "valid": confirmed,
            "side": "SELL",
            "pattern": (
                "Bearish breakout"
                if confirmed
                else "No bearish trigger"
            ),
        }