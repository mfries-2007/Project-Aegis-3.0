"""
Professional Signal Voting Engine
"""


class SignalVotes:

    def calculate(self, analysis):

        ind = analysis["indicators"]

        votes = {

            "bull": 0,
            "bear": 0,
            "neutral": 0,

            "details": {}

        }

        # =============================
        # EMA
        # =============================

        if ind["ema20"] > ind["ema50"]:

            votes["bull"] += 1
            votes["details"]["EMA"] = "BUY"

        else:

            votes["bear"] += 1
            votes["details"]["EMA"] = "SELL"

        # =============================
        # SMA
        # =============================

        if ind["sma20"] > ind["sma200"]:

            votes["bull"] += 1
            votes["details"]["SMA"] = "BUY"

        else:

            votes["bear"] += 1
            votes["details"]["SMA"] = "SELL"

        # =============================
        # RSI
        # =============================

        rsi = ind["rsi14"]

        if rsi < 30:

            votes["bull"] += 1
            votes["details"]["RSI"] = "OVERSOLD"

        elif rsi > 70:

            votes["bear"] += 1
            votes["details"]["RSI"] = "OVERBOUGHT"

        else:

            votes["neutral"] += 1
            votes["details"]["RSI"] = "NEUTRAL"

        # =============================
        # MACD
        # =============================

        hist = ind["macd"]["histogram"]

        if hist > 0:

            votes["bull"] += 1
            votes["details"]["MACD"] = "BUY"

        else:

            votes["bear"] += 1
            votes["details"]["MACD"] = "SELL"

        # =============================
        # ADX
        # =============================

        adx = ind["adx14"]

        if adx >= 30:

            if votes["bull"] >= votes["bear"]:

                votes["bull"] += 1

            else:

                votes["bear"] += 1

            votes["details"]["ADX"] = "TREND"

        else:

            votes["neutral"] += 1
            votes["details"]["ADX"] = "WEAK"

        # =============================
        # VWAP
        # =============================

        if ind["ema20"] > ind["vwap"]:

            votes["bull"] += 1
            votes["details"]["VWAP"] = "BUY"

        else:

            votes["bear"] += 1
            votes["details"]["VWAP"] = "SELL"

        # =============================
        # Momentum
        # =============================

        if ind["momentum"] > 0:

            votes["bull"] += 1
            votes["details"]["Momentum"] = "BUY"

        else:

            votes["bear"] += 1
            votes["details"]["Momentum"] = "SELL"

        # =============================
        # Bollinger
        # =============================

        upper = ind["bollinger"]["upper"]
        lower = ind["bollinger"]["lower"]
        price = ind["ema20"]

        if price < lower:

            votes["bull"] += 1
            votes["details"]["Bollinger"] = "BUY"

        elif price > upper:

            votes["bear"] += 1
            votes["details"]["Bollinger"] = "SELL"

        else:

            votes["neutral"] += 1
            votes["details"]["Bollinger"] = "INSIDE"

        # =============================
        # Trend
        # =============================

        if analysis["trend"] == "BULLISH":

            votes["bull"] += 1
            votes["details"]["Trend"] = "BUY"

        elif analysis["trend"] == "BEARISH":

            votes["bear"] += 1
            votes["details"]["Trend"] = "SELL"

        else:

            votes["neutral"] += 1
            votes["details"]["Trend"] = "NEUTRAL"

        # =============================
        # Regime
        # =============================

        regime = analysis["regime"]

        if regime == "TRENDING_BULL":

            votes["bull"] += 1

        elif regime == "TRENDING_BEAR":

            votes["bear"] += 1

        else:

            votes["neutral"] += 1

        votes["details"]["Regime"] = regime

        return votes