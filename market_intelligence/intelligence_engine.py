from market_intelligence.score import Score
from market_intelligence.trend import trend_score
from market_intelligence.momentum import momentum_score
from market_intelligence.volatility import volatility_score
from market_intelligence.recommendation import recommendation


class IntelligenceEngine:

    def analyze(self, indicators):

        score = Score()

        score.add(
            trend_score(indicators)
        )

        score.add(
            momentum_score(indicators)
        )

        score.add(
            volatility_score(indicators)
        )

        total = score.total()

        return {

            "score": total,

            "recommendation":
            recommendation(total),

            "indicators":
            indicators,

        }