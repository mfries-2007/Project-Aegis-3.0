from strategy.trend_following import TrendFollowingStrategy
from strategy.breakout import BreakoutStrategy
from strategy.range import RangeStrategy
from strategy.liquidity_sweep import LiquiditySweepStrategy
from strategy.fvg import FVGStrategy


class StrategyEngine:

    def __init__(self):

        self.strategies = [

            TrendFollowingStrategy(),

            BreakoutStrategy(),

            RangeStrategy(),

            LiquiditySweepStrategy(),

            FVGStrategy(),

        ]

    def evaluate(self, analysis):

        results = []
        candidates = []

        for strategy in self.strategies:

            result = strategy.evaluate(analysis)

            normalized = {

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
                    None,
                ),

                "confidence": result.get(
                    "confidence",
                    0,
                ),

                "reason": result.get(
                    "reason",
                    "",
                ),

            }

            results.append(normalized)

            if normalized["valid"]:

                candidates.append(result)

        # -------------------------------------------------
        # DEBUG
        # -------------------------------------------------

        print(
            "\n========== STRATEGY ANALYSIS =========="
        )

        for result in results:

            print(

                f'{result["strategy"]}: '

                f'{"VALID" if result["valid"] else "INVALID"} '

                f'| Side: {result["side"]} '

                f'| Confidence: {result["confidence"]} '

                f'| {result["reason"]}'

            )

        # -------------------------------------------------
        # NO CANDIDATES
        # -------------------------------------------------

        if not candidates:

            print("SELECTED: NONE")

            print(
                "========================================\n"
            )

            return {

                "valid": False,

                "strategy": "None",

                "side": None,

                "confidence": 0,

                "reason": "No strategy matched",

                "strategies": results,

                "candidates": [],

            }

        # -------------------------------------------------
        # SEPARATE DIRECTIONS
        # -------------------------------------------------

        buy_candidates = [

            candidate
            for candidate in candidates
            if candidate.get("side") == "BUY"

        ]

        sell_candidates = [

            candidate
            for candidate in candidates
            if candidate.get("side") == "SELL"

        ]

        # -------------------------------------------------
        # DIRECTIONAL CONFLICT
        # -------------------------------------------------

        if buy_candidates and sell_candidates:

            best_buy = max(

                buy_candidates,

                key=lambda x: x.get(
                    "confidence",
                    0,
                ),

            )

            best_sell = max(

                sell_candidates,

                key=lambda x: x.get(
                    "confidence",
                    0,
                ),

            )

            buy_confidence = best_buy.get(
                "confidence",
                0,
            )

            sell_confidence = best_sell.get(
                "confidence",
                0,
            )

            confidence_gap = abs(
                buy_confidence
                - sell_confidence
            )

            # -------------------------------------------------
            # CONFLICT RULE
            # -------------------------------------------------

            if confidence_gap < 15:

                print(
                    "CONFLICT: BUY and SELL strategies "
                    "are too close"
                )

                print(
                    "SELECTED: NONE"
                )

                print(
                    "========================================\n"
                )

                return {

                    "valid": False,

                    "strategy": "Conflicting Strategies",

                    "side": None,

                    "confidence": 0,

                    "reason": (
                        f"BUY {buy_confidence} vs "
                        f"SELL {sell_confidence}"
                    ),

                    "strategies": results,

                    "candidates": candidates,

                    "conflict": True,

                }

            if buy_confidence > sell_confidence:

                selected = best_buy

            else:

                selected = best_sell

        else:

            # -------------------------------------------------
            # SINGLE DIRECTION
            # -------------------------------------------------

            selected = max(

                candidates,

                key=lambda x: x.get(
                    "confidence",
                    0,
                ),

            )

        # -------------------------------------------------
        # FINAL RESULT
        # -------------------------------------------------

        print(

            f'SELECTED: '
            f'{selected.get("strategy", "None")} '
            f'{selected.get("side")} '
            f'({selected.get("confidence", 0)})'

        )

        print(
            "========================================\n"
        )

        selected["strategies"] = results

        selected["candidates"] = candidates

        selected["conflict"] = (
            bool(buy_candidates)
            and bool(sell_candidates)
        )

        return selected