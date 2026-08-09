from strategy.trend_following import TrendFollowingStrategy
from strategy.pullback import PullbackStrategy
from strategy.breakout import BreakoutStrategy
from strategy.range import RangeStrategy


class StrategyEngine:

    def __init__(self):

        self.strategies = [

            TrendFollowingStrategy(),

            PullbackStrategy(),

            BreakoutStrategy(),

            RangeStrategy(),

        ]

    def evaluate(self, analysis):

        candidates = []

        for strategy in self.strategies:

            result = strategy.evaluate(analysis)

            if result["valid"]:

                candidates.append(result)

        if not candidates:

            return {

                "valid": False,

                "strategy": "None",

                "side": None,

                "confidence": 0,

                "reason": "No strategy matched",

            }

        candidates.sort(
            key=lambda x: x["confidence"],
            reverse=True,
        )

        return candidates[0]