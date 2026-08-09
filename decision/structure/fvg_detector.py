"""
Professional Fair Value Gap Detector
"""


class FVGDetector:

    def detect(self, candles):

        result = {
            "valid": False,
            "direction": "NONE",
            "upper": None,
            "lower": None,
            "entry": None,
            "size": 0,
            "quality": "NONE",
            "score": 0,
            "reason": "",
        }

        if len(candles) < 5:
            result["reason"] = "Not enough candles"
            return result

        recent = candles[-20:]

        best_gap = None
        best_size = 0

        for i in range(2, len(recent)):

            c1 = recent[i - 2]
            c2 = recent[i - 1]
            c3 = recent[i]

            # -------------------------
            # Bullish FVG
            # -------------------------

            if c1["high"] < c3["low"]:

                gap = c3["low"] - c1["high"]

                if gap > best_size:

                    best_size = gap

                    best_gap = {

                        "direction": "BUY",

                        "upper": c3["low"],

                        "lower": c1["high"],

                    }

            # -------------------------
            # Bearish FVG
            # -------------------------

            if c1["low"] > c3["high"]:

                gap = c1["low"] - c3["high"]

                if gap > best_size:

                    best_size = gap

                    best_gap = {

                        "direction": "SELL",

                        "upper": c1["low"],

                        "lower": c3["high"],

                    }

        if best_gap is None:

            result["reason"] = "No FVG"

            return result

        strength = min(int(best_size * 5), 100)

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

        result = {

            "valid": True,

            "direction": best_gap["direction"],

            "upper": best_gap["upper"],

            "lower": best_gap["lower"],

            "entry": (
                best_gap["upper"] +
                best_gap["lower"]
            ) / 2,

            "size": best_size,

            "quality": quality,

            "score": score,

            "reason": "Fair Value Gap",

        }

        return result