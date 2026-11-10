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
        reversion=False,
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
        # MEAN-REVERSION TRIGGER (failed breakdown / breakout)
        #
        # The breakout trigger below asks for price to close BEYOND
        # the previous extreme -- the exact opposite of what a
        # reversion entry needs. Measured 2026-11-02 on XRP SWING
        # reversion: 131 fires, 94 valid candidates, and trigger
        # confirmed on almost none of them, because a stretched low
        # that snaps back has not broken the prior high.
        #
        # A reversion trigger is a FAILED probe: the bar wicks past
        # the previous extreme and closes back inside it, in the
        # reversal direction. That is the same two-bar evidence read
        # the right way round for a fade.
        # -------------------------------------------------

        if reversion:

            if side == "BUY":

                failed_breakdown = (
                    current_low <= previous_low
                    and current_close > previous_low
                    and current_close > current_open
                )

                return {
                    "confirmed": failed_breakdown,
                    "valid": failed_breakdown,
                    "side": "BUY",
                    "pattern": (
                        "Failed breakdown (reversion)"
                        if failed_breakdown
                        else "No reversion trigger"
                    ),
                }

            failed_breakout = (
                current_high >= previous_high
                and current_close < previous_high
                and current_close < current_open
            )

            return {
                "confirmed": failed_breakout,
                "valid": failed_breakout,
                "side": "SELL",
                "pattern": (
                    "Failed breakout (reversion)"
                    if failed_breakout
                    else "No reversion trigger"
                ),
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