"""
AEGIS Final Trade Candidate Engine
"""

from decision.risk.maker_entry import decide as maker_entry_decide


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
        confidence,
        verdict=None,
        minimum_confidence=None,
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

            if opposing_score >= 60:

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

        # Minimum confidence required for a trade candidate.
        # Weak candidates must not enter execution/backtesting.
        # Round-8 autopsy (2026-10-02): this was a HARDCODED 70 that
        # silently overrode the config's per-strategy floors — the
        # reversion ports (floors 62-65, scores median 69) had their
        # 768 fires in a 20k-candle window killed right here, zero
        # trades. The configured floor wins; 70 stays the default for
        # strategies without an explicit entry.
        if minimum_confidence is None:
            minimum_confidence = 70

        if confidence < minimum_confidence:
            reasons.append(
                f"confidence below minimum ({confidence} < {minimum_confidence})"
            )

        if confluence_score < 50:

            warnings.append(
                "Directional confluence is weak"
            )

        # -------------------------------------------------
        # FINAL VALIDITY
        # -------------------------------------------------

        valid = len(reasons) == 0

        # Candidate validity means the setup is structurally acceptable.
        # Execution readiness additionally requires the final VerdictEngine decision.
        verdict_name = "NO TRADE"

        if isinstance(verdict, dict):
            verdict_name = verdict.get("verdict", "NO TRADE")

        # Maker-entry verdict: rest post-only at the level vs take.
        # The candidate engine has no market price in scope (the caller
        # does), so the rest-vs-take call happens on the candidate dict
        # at its execution site (decision_engine), not here. Stamped as
        # None for callers who build candidates without a live price.
        maker_verdict = None

        # Confirmation stamp from the verdict engine (what was actually
        # confirmed when the tier was chosen). None when no verdict ran.
        verdict_confirmations = (
            verdict.get("confirmations")
            if isinstance(verdict, dict)
            else None
        )

        execution_ready = (
            valid
            and verdict_name in {
                "EXECUTE",
                "HIGH CONVICTION",
                "GOOD",
            }
        )

        return {
            "valid": valid,
            "candidate_valid": valid,
            "execution_ready": execution_ready,

            "side": strategy_side,
            "strategy": strategy.get(
                "strategy",
                strategy.get("name"),
            ),

            "confidence": confidence,
            "approved": len(reasons) == 0,

            "confluence_score": confluence_score,
            "confluence_bias": confluence_bias,
            "bull_score": bull_score,
            "bear_score": bear_score,

            "leverage": required_leverage,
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

            "verdict": verdict_name,

            # What the verdict confirmed (trigger/volume/mtf). Downstream
            # the automation payload carries it so the paper-accrual tier
            # can accept trigger-confirmed WATCH candidates without
            # re-deriving the entry state.
            "confirmations": verdict_confirmations,

            # Maker-entry verdict (decision.risk.maker_entry): how this
            # entry should execute — MAKER_REST at the level (post-only
            # limit) or TAKER (market). Dampen-only: informational for
            # the execution layer, never changes readiness itself.
            "maker_entry": maker_verdict,

            "reasons": reasons,
            "warnings": warnings,
        }