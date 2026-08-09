"""
Market Intelligence Engine
"""

from market_intelligence.trend import trend
from market_intelligence.momentum import momentum
from market_intelligence.strength import strength
from market_intelligence.volatility import volatility
from market_intelligence.recommendation import recommendation
from market_intelligence.score import score
from market_intelligence.regime import regime

class IntelligenceEngine:

    def analyze(self, indicators):

        market_trend = trend(indicators)

        market_momentum = momentum(indicators)

        market_strength = strength(indicators)

        market_volatility = volatility(indicators)

        market_regime = regime(
            market_trend,
            market_strength,
            market_volatility,
        )

        market_recommendation = recommendation(
            market_trend,
            market_momentum,
            market_strength,
        )

        market_score = score(
            market_trend,
            market_momentum,
            market_strength,
        )
        print("Regime = ",market_regime)

        return {

            "trend": market_trend,

            "momentum": market_momentum,

            "strength": market_strength,

            "volatility": market_volatility,

            "regime": market_regime,

            "recommendation": market_recommendation,

            "score": market_score,

            "indicators": indicators,

        }