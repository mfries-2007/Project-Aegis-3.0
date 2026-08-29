"""
AEGIS Entry Trigger

Confirms whether the latest candles provide
a valid execution trigger for the selected side.

This module does NOT decide whether a strategy
is valid. It only confirms entry timing.
"""


class EntryTrigger:

    def confirm(
        self,
        candles,
        side,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if candles is None or len(candles) < 2:

            return {
                "confirmed": False,
                "valid": False,
                "pattern": "Not enough candles",
                "side": side,
            }

        if side not in ("BUY", "SELL"):

            return {
                "confirmed": False,
                "valid": False,
                "pattern": "No trade direction",
                "side": side,
            }

        # -------------------------------------------------
        # Latest Candles
        # -------------------------------------------------

        prev = candles[-2]
        curr = candles[-1]

        # -------------------------------------------------
        # BUY TRIGGER
        # -------------------------------------------------

        if side == "BUY":

            previous_bearish = (
                prev["close"] < prev["open"]
            )

            current_bullish = (
                curr["close"] > curr["open"]
            )

            close_near_high = (
                curr["close"] >= curr["high"] * 0.997
            )

            confirmed = (
                previous_bearish
                and current_bullish
                and close_near_high
            )

            return {
                "confirmed": confirmed,
                "valid": confirmed,
                "pattern": (
                    "Bullish reversal"
                    if confirmed
                    else "No bullish trigger"
                ),
                "side": "BUY",
                "previous_bearish": previous_bearish,
                "current_bullish": current_bullish,
                "close_near_high": close_near_high,
            }

        # -------------------------------------------------
        # SELL TRIGGER
        # -------------------------------------------------

        if side == "SELL":

            previous_bullish = (
                prev["close"] > prev["open"]
            )

            current_bearish = (
                curr["close"] < curr["open"]
            )

            close_near_low = (
                curr["close"] <= curr["low"] * 1.003
            )

            confirmed = (
                previous_bullish
                and current_bearish
                and close_near_low
            )

            return {
                "confirmed": confirmed,
                "valid": confirmed,
                "pattern": (
                    "Bearish reversal"
                    if confirmed
                    else "No bearish trigger"
                ),
                "side": "SELL",
                "previous_bullish": previous_bullish,
                "current_bearish": current_bearish,
                "close_near_low": close_near_low,
            }