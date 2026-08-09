"""
Next Candle Predictor
"""


class NextCandlePredictor:

    def predict(
        self,
        analysis,
        structure,
        setup,
        trigger,
    ):

        bull = 0
        bear = 0

        if analysis["trend"] == "BULLISH":
            bull += 20
        elif analysis["trend"] == "BEARISH":
            bear += 20

        if structure["bos"]:
            bull += 15 if analysis["trend"] == "BULLISH" else 0
            bear += 15 if analysis["trend"] == "BEARISH" else 0

        if structure["choch"]:
            bull += 10
            bear += 10

        if setup.get("valid", False):

            setup_side = setup.get("side", "WAIT")

            bull += 15 if setup_side == "BUY" else 0
            bear += 15 if setup_side == "SELL" else 0

        if trigger.get("valid", False):
            bull += 20 if trigger.get("side") == "BUY" else 0
            bear += 20 if trigger.get("side") == "SELL" else 0

        total = bull + bear

        if total == 0:

            return {

                "prediction": "NEUTRAL",

                "bull": 50,

                "bear": 50,

            }

        bull_prob = int(bull / total * 100)
        bear_prob = 100 - bull_prob

        prediction = (
            "BULLISH"
            if bull_prob > bear_prob
            else "BEARISH"
        )

        return {

            "prediction": prediction,

            "bull": bull_prob,

            "bear": bear_prob,

        }