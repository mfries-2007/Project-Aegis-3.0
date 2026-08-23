"""
Professional Volume Confirmation Engine

Confirms whether current market volume supports
the proposed trade setup.

This module does NOT decide trade direction.
"""


class VolumeConfirmation:

    def confirm(
        self,
        candles,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if candles is None:

            return {
                "confirmed": False,
                "strength": 0,
                "ratio": 0,
                "quality": "NONE",
                "score": 0,
            }

        if len(candles) < 30:

            return {
                "confirmed": False,
                "strength": 0,
                "ratio": 0,
                "quality": "NONE",
                "score": 0,
            }

        # -------------------------------------------------
        # Historical Volume
        # -------------------------------------------------

        volumes = [

            candle["volume"]

            for candle in candles[-21:-1]

            if candle.get("volume") is not None

        ]

        if not volumes:

            return {
                "confirmed": False,
                "strength": 0,
                "ratio": 0,
                "quality": "NONE",
                "score": 0,
            }

        average = sum(volumes) / len(volumes)

        if average <= 0:

            return {
                "confirmed": False,
                "strength": 0,
                "ratio": 0,
                "quality": "NONE",
                "score": 0,
            }

        # -------------------------------------------------
        # Current Volume
        # -------------------------------------------------

        current = candles[-1].get(
            "volume",
            0,
        )

        if current is None or current <= 0:

            return {
                "confirmed": False,
                "strength": 0,
                "ratio": 0,
                "quality": "NONE",
                "score": 0,
            }

        # -------------------------------------------------
        # Volume Ratio
        # -------------------------------------------------

        ratio = current / average

        # -------------------------------------------------
        # Volume Strength
        # -------------------------------------------------

        strength = min(

            int(ratio * 50),

            100,

        )

        # -------------------------------------------------
        # Volume Quality
        # -------------------------------------------------

        if ratio >= 1.50:

            quality = "VERY_HIGH"

        elif ratio >= 1.25:

            quality = "HIGH"

        elif ratio >= 1.10:

            quality = "GOOD"

        elif ratio >= 0.90:

            quality = "AVERAGE"

        else:

            quality = "LOW"

        # -------------------------------------------------
        # Confirmation
        # -------------------------------------------------

        confirmed = ratio >= 1.10

        # -------------------------------------------------
        # Score
        # -------------------------------------------------

        score = min(

            int(

                max(

                    0,

                    (ratio - 0.80) * 100,

                )

            ),

            100,

        )

        return {

            "confirmed": confirmed,

            "strength": strength,

            "ratio": round(

                ratio,

                2,

            ),

            "quality": quality,

            "score": score,

        }