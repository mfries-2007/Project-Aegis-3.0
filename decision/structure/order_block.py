"""
Professional Institutional Order Block Engine
"""


class OrderBlock:

    def detect(

        self,

        candles,

    ):

        result = {

            "valid": False,

            "direction": "NONE",

            "strength": 0,

            "quality": "NONE",

            "score": 0,

            "upper": None,

            "lower": None,

            "entry": None,

            "fresh": False,

            "mitigated": False,

            "impulse": False,

            "reason": "",

        }

        if len(candles) < 40:

            result["reason"] = "Not enough candles"

            return result

        recent = candles[-40:]

        best = None

        best_score = -1

        direction = "NONE"

        impulse_found = False

        for i in range(5, len(recent) - 5):

            c = recent[i]

            body = abs(

                c["close"] - c["open"]

            )

            rng = c["high"] - c["low"]

            if rng == 0:

                continue

            body_ratio = body / rng

            next3 = recent[i + 1:i + 4]

            impulse = 0

            for n in next3:

                impulse += abs(

                    n["close"] - n["open"]

                )

            score = body_ratio * 100 + impulse

            if score > best_score:

                best_score = score

                best = c

                impulse_found = impulse > body * 1.5

                if c["close"] > c["open"]:

                    direction = "BUY"

                else:

                    direction = "SELL"

        if best is None:

            result["reason"] = "No valid block"

            return result

        fresh = True

        mitigated = False

        idx = recent.index(best)

        zone_high = best["high"]

        zone_low = best["low"]

        for c in recent[idx + 1:]:

            if (

                c["low"] <= zone_high

                and

                c["high"] >= zone_low

            ):

                mitigated = True

                fresh = False

                break

        strength = min(

            int(best_score),

            100,

        )

        if strength >= 90:

            quality = "INSTITUTIONAL"

            score = 20

        elif strength >= 75:

            quality = "VERY_HIGH"

            score = 16

        elif strength >= 60:

            quality = "HIGH"

            score = 12

        elif strength >= 40:

            quality = "GOOD"

            score = 8

        else:

            quality = "LOW"

            score = 4

        result.update({

            "valid": impulse_found,

            "direction": direction,

            "strength": strength,

            "quality": quality,

            "score": score,

            "upper": zone_high,

            "lower": zone_low,

            "entry": (

                zone_high + zone_low

            ) / 2,

            "fresh": fresh,

            "mitigated": mitigated,

            "impulse": impulse_found,

            "reason": (

                "Institutional Order Block"

                if impulse_found

                else "Weak Order Block"

            ),

        })

        return result