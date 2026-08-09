"""
AI Market Pulse Service
"""

from app.services.market_service import MarketService
from app.services.analysis_service import AnalysisService
from app.services.symbol_service import symbol_service


class MarketPulseService:

    def __init__(self):

        self.market = MarketService()

        self.analysis = AnalysisService()

    def pulse(self):

        symbol = symbol_service.current()

        candles = self.market.latest_candles(symbol)

        if not candles:

            return None

        result = self.analysis.analyze(candles, symbol=symbol)

        indicators = result["indicators"]

        analysis = result["analysis"]

        rsi = indicators.get("rsi14", 50)

        adx = indicators.get("adx14") or 0

        macd = indicators.get("macd") or {}

        volume = candles[-1]["volume"]

        trend = "Sideways"

        if analysis["recommendation"] == "BUY":

            trend = "Bullish"

        elif analysis["recommendation"] == "SELL":

            trend = "Bearish"

        if adx > 30:

            momentum = "Strong"

        elif adx > 20:

            momentum = "Medium"

        else:

            momentum = "Weak"

        if rsi > 65:

            sentiment = "Bullish"

        elif rsi < 35:

            sentiment = "Bearish"

        else:

            sentiment = "Neutral"

        if len(candles) >= 20 and volume > candles[-20]["volume"]:

            volume_state = "High"

        else:

            volume_state = "Normal"

        histogram = macd.get("histogram", 0)

        if abs(histogram) > 40:

            volatility = "High"

        elif abs(histogram) > 10:

            volatility = "Medium"

        else:

            volatility = "Low"

        return {

            "trend": trend,

            "momentum": momentum,

            "volatility": volatility,

            "volume": volume_state,

            "sentiment": sentiment,

        }
