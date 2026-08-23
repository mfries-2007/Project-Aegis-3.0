"""
Professional Range Detector
"""

class RangeDetector:

    def detect(self, candles):

        result = {
            "detected": False,
            "support": None,
            "resistance": None,
            "position": None,
            "confirmed": False,
            "reaction": False,
            "boundary_strength": 0,
            "quality": "UNKNOWN",
        }

        if len(candles) < 30:
            return result

        recent = candles[-30:]

        highs = [
            candle["high"]
            for candle in recent
        ]

        lows = [
            candle["low"]
            for candle in recent
        ]

        support = min(lows)
        resistance = max(highs)

        if resistance <= support:
            return result

        range_size = resistance - support

        if range_size <= 0:
            return result

        current_price = recent[-1]["close"]

        position_ratio = (
            current_price - support
        ) / range_size

        # -------------------------------------------------
        # RANGE WIDTH
        # -------------------------------------------------

        width_percent = (
            range_size / current_price
        ) * 100

        # Extremely wide structures are unlikely
        # to behave as clean scalp ranges.

        if width_percent > 8:
            return result

        # -------------------------------------------------
        # BOUNDARY TESTS
        # -------------------------------------------------

        support_tests = 0
        resistance_tests = 0

        tolerance = range_size * 0.10

        for candle in recent:

            if abs(
                candle["low"] - support
            ) <= tolerance:

                support_tests += 1

            if abs(
                candle["high"] - resistance
            ) <= tolerance:

                resistance_tests += 1

        # Both boundaries need repeated interaction.

        if (
            support_tests < 2
            or resistance_tests < 2
        ):
            return result

        # -------------------------------------------------
        # RANGE CONFIRMATION
        # -------------------------------------------------

        confirmed = (
            support_tests >= 3
            and resistance_tests >= 3
        )

        # -------------------------------------------------
        # CURRENT POSITION
        # -------------------------------------------------

        if position_ratio <= 0.25:

            position = "LOW"

        elif position_ratio >= 0.75:

            position = "HIGH"

        else:

            position = "MID"

        # -------------------------------------------------
        # REACTION
        # -------------------------------------------------

        current = recent[-1]

        candle_range = (
            current["high"]
            - current["low"]
        )

        reaction = False

        if candle_range > 0:

            if position == "LOW":

                reaction = (
                    current["close"] > current["open"]
                    and current["close"]
                    >= current["low"]
                    + candle_range * 0.60
                )

            elif position == "HIGH":

                reaction = (
                    current["close"] < current["open"]
                    and current["close"]
                    <= current["high"]
                    - candle_range * 0.60
                )

        # -------------------------------------------------
        # BOUNDARY STRENGTH
        # -------------------------------------------------

        total_tests = (
            support_tests
            + resistance_tests
        )

        boundary_strength = min(
            int(
                total_tests * 10
            ),
            100,
        )

        if (
            support_tests >= 4
            and resistance_tests >= 4
        ):

            boundary_strength = min(
                boundary_strength + 20,
                100,
            )

        # -------------------------------------------------
        # RANGE QUALITY
        # -------------------------------------------------

        if (
            boundary_strength >= 80
            and confirmed
        ):

            quality = "HIGH"

        elif (
            boundary_strength >= 60
        ):

            quality = "MEDIUM"

        else:

            quality = "LOW"

        # -------------------------------------------------
        # FINAL DETECTION
        # -------------------------------------------------

        detected = (
            confirmed
            and position != "MID"
        )

        result.update({

            "detected": detected,

            "support": support,

            "resistance": resistance,

            "position": position,

            "confirmed": confirmed,

            "reaction": reaction,

            "boundary_strength":
                boundary_strength,

            "quality": quality,

        })

        return result