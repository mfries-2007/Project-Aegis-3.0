"""
AI Decision Service
"""

from app.models.ai_decision import AIDecision


class AIService:

    def build(self, market, portfolio, positions):

        decision = AIDecision()

        price = market.price

        if price is None:

            return decision

        rsi = market.rsi

        recommendation = "HOLD"
        confidence = 50
        pulse = "Neutral"

        if rsi is not None:

            if rsi < 30:
                recommendation = "BUY"
                confidence = 80
                pulse = "Bullish"

            elif rsi > 70:
                recommendation = "SELL"
                confidence = 80
                pulse = "Bearish"

        decision.recommendation = recommendation
        decision.confidence = confidence
        decision.market_pulse = pulse
        decision.risk = "Medium"

        decision.entry = round(price, 2)
        decision.stop_loss = round(price * 0.99, 2)
        decision.take_profit = round(price * 1.02, 2)

        return decision
