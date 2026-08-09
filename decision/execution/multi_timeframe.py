"""
Professional Multi Timeframe Confirmation
"""


class MultiTimeframeConfirmation:

    def evaluate(

        self,

        analysis,

        higher,

    ):

        if higher is None:

            return {

                "aligned": True,

                "score": 5,

                "reason": "Single timeframe mode",

            }

        score = 0

        if analysis["trend"] == higher["trend"]:

            score += 2

        if analysis["momentum"] == higher["momentum"]:

            score += 2

        if analysis["recommendation"] == higher["recommendation"]:

            score += 1

        return {

            "aligned": score >= 4,

            "score": score,

            "reason": "Trend alignment",

        }