"""
Professional Volume Confirmation Engine
"""


class VolumeConfirmation:

    def confirm(

        self,

        candles,

    ):

        if candles is None:

            return {

                "confirmed": False,

                "strength": 0,

                "ratio": 0,

                "quality": "NONE",

                "score":0,

            }

        if len(candles) < 30:

            return {

                "confirmed": False,

                "strength": 0,

                "ratio": 0,

                "quality": "NONE",

                "score":0,

            }

        volumes = [

            candle["volume"]

            for candle in candles[-21:-1]

        ]

        average = sum(volumes) / len(volumes)

        current = candles[-1]["volume"]

        ratio = current / average

        strength = min(

            int(ratio * 50),

            100,

        )

        if strength >= 80:

            quality = "VERY_HIGH"

        elif strength >= 60:

            quality = "HIGH"

        elif strength >= 40:

            quality = "GOOD"

        elif strength >= 20:

            quality = "AVERAGE"

        else:

            quality = "LOW"

        return {

            "confirmed": ratio >= 1.20,

            "strength": strength,

            "ratio": round(ratio, 2),

            "quality": quality,

            "score":int(strength/5),

        }