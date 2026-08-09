class MarketSnapshot:

    def build(

        self,

        analysis,

        decision,

    ):

        position = decision.get(

            "position",

            {},

        )

        return {

            "trend": analysis["trend"],

            "momentum": analysis["momentum"],

            "strength": analysis["strength"],

            "volatility": analysis["volatility"],

            "regime": analysis["regime"],

            "recommendation": analysis["recommendation"],

            "confidence": decision["confidence"],

            "risk_score": decision["risk_score"],

            "bull_probability": decision["bull_probability"],

            "bear_probability": decision["bear_probability"],

            "trade_quality": decision["trade_quality"],

            "trade_grade": decision["trade_grade"],

            "entry_quality": decision["entry_quality"],

            "market_bias": decision["market_bias"],

            "market_state": decision["market_state"],

            "action": decision["action"],

            "position": position,

            "exit_signal": decision["exit_signal"],

        }