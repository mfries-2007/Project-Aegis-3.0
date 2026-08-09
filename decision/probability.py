"""
Professional Probability Engine
"""


class ProbabilityEngine:

    def calculate(

        self,

        analysis,

        structure,

        order_block,

        fvg,

        liquidity,

        volume,

        mtf,

    ):

        bull = 50
        bear = 50

        # Trend

        if analysis["trend"] == "BULLISH":
            bull += 10
            bear -= 10

        elif analysis["trend"] == "BEARISH":
            bear += 10
            bull -= 10

        # Structure

        if structure["bos"]:
            bull += 8

        if structure["choch"]:
            bear += 8

        # Order Block

        if order_block["valid"]:

            if order_block["direction"] == "BUY":
                bull += 10
            else:
                bear += 10

        # Fair Value Gap

        if fvg["valid"]:

            if fvg["direction"] == "BUY":
                bull += 6
            else:
                bear += 6

        # Liquidity

        if liquidity["buy_side"]:
            bear += 8

        if liquidity["sell_side"]:
            bull += 8

        # Volume

        if volume["confirmed"]:

            if analysis["trend"] == "BULLISH":
                bull += 5

            elif analysis["trend"] == "BEARISH":
                bear += 5

        # Higher Timeframe

        if mtf["confirmed"]:

            if mtf["trend"] == "BULLISH":
                bull += 8

            elif mtf["trend"] == "BEARISH":
                bear += 8

        bull = max(0, min(100, bull))
        bear = max(0, min(100, bear))

        total = bull + bear

        bull = round((bull / total) * 100)
        bear = 100 - bull

        return {

            "bull": bull,

            "bear": bear,

        }