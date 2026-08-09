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

        results = []
        candidates = []

        for strategy in self.strategies:

            result = strategy.evaluate(analysis)

            results.append({

                "strategy": result.get(
                    "strategy",
                    strategy.name,
                ),

                "valid": result.get(
                    "valid",
                    False,
                ),

                "side": result.get(
                    "side",
                ),

                "confidence": result.get(
                    "confidence",
                    0,
                ),

                "reason": result.get(
                    "reason",
                    "",
                ),

            })

            if result.get("valid"):

                candidates.append(result)

        print("\n========== STRATEGY ANALYSIS ==========")

        for result in results:

            print(

                f'{result["strategy"]}: '

                f'{"VALID" if result["valid"] else "INVALID"} '

                f'| Side: {result["side"]} '

                f'| Confidence: {result["confidence"]} '

                f'| {result["reason"]}'

            )

        if not candidates:

            print("SELECTED: NONE")
            print("========================================\n")

            return {

                "valid": False,

                "strategy": "None",

                "side": None,

                "confidence": 0,

                "reason": "No strategy matched",

                "strategies": results,

            }

        candidates.sort(

            key=lambda x: x["confidence"],

            reverse=True,

        )

        selected = candidates[0]

        print(

            f'SELECTED: '

            f'{selected["strategy"]} '

            f'{selected["side"]} '

            f'({selected["confidence"]})'

        )

        print("========================================\n")

        selected["strategies"] = results

        return selected