from decision.confidence import confidence
from decision.entry import entry_signal
from decision.stop_loss import stop_loss
from decision.take_profit import take_profit
from decision.risk import position_size


class DecisionEngine:

    def decide(
        self,
        analysis,
        current_price,
        account_balance,
    ):

        side = entry_signal(analysis)
        print("\n===== AI DEBUG =====")
        print("Trend:", analysis["trend"])
        print("Momentum:", analysis["momentum"])
        print("Strength:", analysis["strength"])
        print("Volatility:", analysis["volatility"])
        print("Recommendation:", analysis["recommendation"])
        print("Score:", analysis["score"])

        ind = analysis["indicators"]
        print("RSI:", ind["rsi14"])
        print("MACD:", ind["macd"])

        print("Decision:", side)
        print("====================\n")
        if side is None:

            return {

                "trade": False,

                "side": "WAIT",

                "entry": None,

                "stop_loss": None,

                "take_profit": None,

                "position_size": 0,

                "confidence": confidence(
                    analysis
                ),

                "risk": "NONE",

                "market_pulse": analysis["recommendation"],

                "reasons": [

                    "No high-confidence setup detected."

                ],

                "analysis": analysis,

            }

        atr = analysis["indicators"]["atr14"]

        sl = stop_loss(
            current_price,
            atr,
            side,
        )

        tp = take_profit(
            current_price,
            atr,
            side,
        )

        size = position_size(
            account_balance,
            0.01,
            current_price,
            sl,
        )

        rr = abs(tp - current_price) / abs(current_price - sl)

        if rr >= 2:

            risk = "LOW"

        elif rr >= 1.5:

            risk = "MEDIUM"

        else:

            risk = "HIGH"

        reasons = []

        if analysis["trend"] == "BULLISH":

            reasons.append(
                "Bullish market trend."
            )

        elif analysis["trend"] == "BEARISH":

            reasons.append(
                "Bearish market trend."
            )

        if analysis["momentum"] == "STRONG_BULLISH":

            reasons.append(
                "Strong bullish momentum confirmed."
            )

        elif analysis["momentum"] == "STRONG_BEARISH":

            reasons.append(
                "Strong bearish momentum confirmed."
            )

        elif analysis["momentum"] == "BULLISH":

            reasons.append(
                "Bullish momentum detected."
            )

        elif analysis["momentum"] == "BEARISH":

            reasons.append(
                "Bearish momentum detected."
            )

        if analysis["strength"] == "STRONG":

            reasons.append(
                "ADX confirms trend strength."
            )

        if analysis["volatility"] == "HIGH":

            reasons.append(
                "High volatility. Manage risk carefully."
            )

        return {

            "trade": True,

            "side": side,

            "entry": current_price,

            "stop_loss": sl,

            "take_profit": tp,

            "position_size": size,

            "confidence": confidence(
                analysis
            ),

            "risk": risk,

            "market_pulse": analysis["recommendation"],

            "reasons": reasons,

            "analysis": analysis,

        }