class SupportResistance:

    def calculate(
        self,
        candles,
        lookback=50,
    ):

        if len(candles) < lookback:
            lookback = len(candles)

        recent = candles[-lookback:]

        support = min(
            candle["low"]
            for candle in recent
        )

        resistance = max(
            candle["high"]
            for candle in recent
        )

        return {

            "support": support,

            "resistance": resistance,

        }