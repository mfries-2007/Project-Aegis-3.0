"""
AEGIS Final Trade Candidate Engine
"""


class TradeCandidateEngine:

    def evaluate(
        self,
        strategy,
        confluence,
        trade_filter,
        account_projection,
        entry,
        stop_loss,
        take_profit,
        confidence=None,
    ):

        reasons = []
        warnings = []

        # -------------------------------------------------
        # STRATEGY
        # -------------------------------------------------

        strategy_valid = strategy.get(
            "valid",
            False,
        )

        strategy_side = strategy.get(
            "side",
        )

        if strategy_side is None:

            strategy_side = strategy.get(
                "direction",
            )

        # IMPORTANT:
        # The strategy can be structurally valid while
        # final execution side is WAIT.
        #
        # Trade Candidate evaluates the ACTUAL candidate,
        # therefore WAIT is invalid.

        if not strategy_valid:

            reasons.append(
                "Strategy invalid"
            )

        if strategy_side not in (
            "BUY",
            "SELL",
        ):

            reasons.append(
                "Strategy direction unavailable"
            )

        # -------------------------------------------------
        # CONFLUENCE
        # -------------------------------------------------

        confluence_bias = confluence.get(
            "bias",
            "NEUTRAL",
        )

        confluence_score = confluence.get(
            "score",
            0,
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
        # DIRECTIONAL CONFLICT
        # -------------------------------------------------

        if (
            strategy_side in (
                "BUY",
                "SELL",
            )

            and confluence_bias in (
                "BUY",
                "SELL",
            )

            and strategy_side != confluence_bias
        ):

            opposing_score = (

                bear_score
                if strategy_side == "BUY"
                else bull_score
            )

            if opposing_score >= 50:

                reasons.append(
                    "Strategy and confluence direction conflict"
                )

            else:

                warnings.append(
                    "Strategy and confluence direction conflict"
                )

        # -------------------------------------------------
        # TRADE FILTER
        # -------------------------------------------------

        if not trade_filter.get(
            "approved",
            False,
        ):

            reasons.append(
                "Trade filter rejected candidate"
            )

        # -------------------------------------------------
        # ACCOUNT PROJECTION
        # -------------------------------------------------

        if not account_projection.get(
            "valid",
            False,
        ):

            reasons.append(
                "Account projection invalid"
            )

        if not account_projection.get(
            "affordable",
            False,
        ):

            reasons.append(
                "Trade is not affordable for current account"
            )

        # -------------------------------------------------
        # EXECUTION LEVELS
        # -------------------------------------------------

        if entry is None:

            reasons.append(
                "Entry price unavailable"
            )

        if stop_loss is None:

            reasons.append(
                "Stop loss unavailable"
            )

        if take_profit is None:

            reasons.append(
                "Take profit unavailable"
            )

        # -------------------------------------------------
        # PRICE RELATIONSHIP
        # -------------------------------------------------

        if (
            strategy_side == "BUY"

            and entry is not None

            and stop_loss is not None

            and take_profit is not None
        ):

            if stop_loss >= entry:

                reasons.append(
                    "BUY stop loss must be below entry"
                )

            if take_profit <= entry:

                reasons.append(
                    "BUY take profit must be above entry"
                )

        elif (
            strategy_side == "SELL"

            and entry is not None

            and stop_loss is not None

            and take_profit is not None
        ):

            if stop_loss <= entry:

                reasons.append(
                    "SELL stop loss must be above entry"
                )

            if take_profit >= entry:

                reasons.append(
                    "SELL take profit must be below entry"
                )

        # -------------------------------------------------
        # LEVERAGE
        # -------------------------------------------------

        required_leverage = account_projection.get(
            "required_leverage",
        )

        maximum_leverage = account_projection.get(
            "maximum_leverage",
        )

        if (
            required_leverage is not None

            and maximum_leverage is not None

            and required_leverage > maximum_leverage
        ):

            reasons.append(
                "Required leverage exceeds account limit"
            )

        # -------------------------------------------------
        # MARGIN
        # -------------------------------------------------

        margin_required = account_projection.get(
            "margin_required",
        )

        available_margin = account_projection.get(
            "available_margin",
        )

        if (
            margin_required is not None

            and available_margin is not None

            and margin_required > available_margin
        ):

            reasons.append(
                "Required margin exceeds available margin"
            )

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        if confidence is None:

            confidence = strategy.get(
                "confidence",
                0,
            )

        if confidence < 70:

            warnings.append(
                "Strategy confidence is below 70"
            )

        if confluence_score < 50:

            warnings.append(
                "Directional confluence is weak"
            )

        # -------------------------------------------------
        # FINAL VALIDITY
        # -------------------------------------------------

        valid = len(reasons) == 0

        return {

            "valid": valid,

            "side": (
                strategy_side
                if valid
                else None
            ),

            "strategy": strategy.get(
                "strategy",
            ),

            "confidence": confidence,

            "confluence_score": confluence_score,

            "bull_score": bull_score,

            "bear_score": bear_score,

            "confluence_bias": confluence_bias,

            "required_leverage": required_leverage,

            "maximum_leverage": maximum_leverage,

            "margin_required": margin_required,

            "available_margin": available_margin,

            "affordable": account_projection.get(
                "affordable",
                False,
            ),

            "entry": entry,

            "stop_loss": stop_loss,

            "take_profit": take_profit,

            "reasons": reasons,

            "warnings": warnings,

        }