"""
Professional Supply Demand Engine
"""


class SupplyDemand:

    def detect(

        self,

        candles,

    ):

        result = {

            "supply": None,

            "demand": None,

            "state": "NONE",

            "score": 0,

            "reason": "",

        }

        if len(candles) < 30:

            return result

        recent = candles[-30:]

        highest = max(

            recent,

            key=lambda c: c["high"],

        )

        lowest = min(

            recent,

            key=lambda c: c["low"],

        )

        supply = {

            "upper": highest["high"],

            "lower": highest["open"],

        }

        demand = {

            "upper": lowest["close"],

            "lower": lowest["low"],

        }

        result["supply"] = supply

        result["demand"] = demand

        result["score"] = 50

        result["state"] = "ACTIVE"

        result["reason"] = "Fresh zones detected"

        return result