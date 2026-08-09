"""
Professional Dynamic Leverage Engine
"""


class DynamicLeverage:

    def calculate(

        self,

        confidence,

        risk_score,

        market_state,

    ):

        if market_state == "RANGING":
            return 2

        if confidence < 40:
            return 2

        if confidence < 60:
            return 3

        if confidence < 75:
            return 5

        if confidence < 85:
            return 7

        if risk_score > 70:
            return 2

        if risk_score > 50:
            return 3

        return 10