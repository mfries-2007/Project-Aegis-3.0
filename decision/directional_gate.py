"""
AEGIS Directional Gate

Resolves conflicts between the selected strategy direction
and directional market confluence.

This module does not create trades.
It determines whether the directional thesis is coherent
enough to continue toward the final decision engine.
"""


class DirectionalGate:

    def evaluate(
        self,
        strategy,
        confluence,
    ):

        strategy_side = None
        confluence_bias = "NEUTRAL"

        bull_score = 0
        bear_score = 0

        # -------------------------------------------------
        # STRATEGY
        # -------------------------------------------------

        if isinstance(strategy, dict):

            strategy_side = strategy.get(
                "side"
            )

        # -------------------------------------------------
        # CONFLUENCE
        # -------------------------------------------------

        if isinstance(confluence, dict):

            confluence_bias = confluence.get(
                "bias",
                "NEUTRAL",
            )

            bull_score = confluence.get(
                "bull_score",
                0,
            )

            bear_score = confluence.get(
                "bear_score",
                0,
            )

        # -------------------------------------------------
        # NORMALIZE
        # -------------------------------------------------

        if strategy_side not in (
            "BUY",
            "SELL",
        ):

            return {
                "valid": False,
                "side": None,
                "conflict": False,
                "reason": "Strategy direction unavailable",
                "strategy_side": strategy_side,
                "confluence_bias": confluence_bias,
                "bull_score": bull_score,
                "bear_score": bear_score,
            }

        # -------------------------------------------------
        # NEUTRAL CONFLUENCE
        #
        # A neutral confluence does not contradict the
        # strategy. It simply provides no directional help.
        # -------------------------------------------------

        if confluence_bias == "NEUTRAL":

            return {
                "valid": True,
                "side": strategy_side,
                "conflict": False,
                "reason": "No directional confluence conflict",
                "strategy_side": strategy_side,
                "confluence_bias": confluence_bias,
                "bull_score": bull_score,
                "bear_score": bear_score,
            }

        # -------------------------------------------------
        # AGREEMENT
        # -------------------------------------------------

        if strategy_side == confluence_bias:

            return {
                "valid": True,
                "side": strategy_side,
                "conflict": False,
                "reason": "Strategy and confluence agree",
                "strategy_side": strategy_side,
                "confluence_bias": confluence_bias,
                "bull_score": bull_score,
                "bear_score": bear_score,
            }

        # -------------------------------------------------
        # CONFLICT
        # -------------------------------------------------

        return {
            "valid": False,
            "side": None,
            "conflict": True,
            "reason": (
                "Strategy direction conflicts with "
                "directional confluence"
            ),
            "strategy_side": strategy_side,
            "confluence_bias": confluence_bias,
            "bull_score": bull_score,
            "bear_score": bear_score,
        }