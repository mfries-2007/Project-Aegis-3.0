"""
Professional Premium / Discount Engine
"""


class PremiumDiscount:

    def detect(self, candles):

        result = {

            "zone": "UNKNOWN",

            "premium": None,

            "discount": None,

            "equilibrium": None,

            "price": None,

            "score": 0,

        }

        if len(candles) < 20:

            return result

        recent = candles[-20:]

        highest = max(c["high"] for c in recent)

        lowest = min(c["low"] for c in recent)

        current = recent[-1]["close"]

        equilibrium = (highest + lowest) / 2

        premium = highest

        discount = lowest

        result["premium"] = premium
        result["discount"] = discount
        result["equilibrium"] = equilibrium
        result["price"] = current

        if current > equilibrium:

            result["zone"] = "PREMIUM"
            result["score"] = -5

        elif current < equilibrium:

            result["zone"] = "DISCOUNT"
            result["score"] = 5

        else:

            result["zone"] = "EQUILIBRIUM"
            result["score"] = 0

        return result