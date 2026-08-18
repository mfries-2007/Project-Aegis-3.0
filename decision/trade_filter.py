"""
Professional Trade Filter
"""


class TradeFilter:

    def evaluate(
        self,
        setup,
        pullback,
        trigger,
        volume,
        mtf,
        rr,
        order_block,
        fvg,
        liquidity,
        mode="SCALP",
        strategy=None,
    ):

        mode = str(mode).upper()

        reasons = []
        warnings = []

        strategy_valid = (
            strategy is not None
            and strategy.get("valid", False)
        )

        # -------------------------------------------------
        # BASE STRATEGY GATE
        #
        # AEGIS must have an actual strategy candidate.
        # Without one there is no directional trade thesis.
        # -------------------------------------------------

        if not strategy_valid:

            reasons.append(
                "No valid strategy"
            )

        # -------------------------------------------------
        # RISK / REWARD GATE
        #
        # RR remains a hard safety requirement.
        # -------------------------------------------------

        minimum_rr = (
            1.5
            if mode == "SCALP"
            else 2.0
        )

        if rr < minimum_rr:

            reasons.append(
                (
                    "Scalp Risk Reward below 1.5"
                    if mode == "SCALP"
                    else "Risk Reward below 2"
                )
            )

        # -------------------------------------------------
        # CONFIRMATION QUALITY
        #
        # These are NO LONGER hard rejection gates.
        #
        # They affect confidence / AI score instead.
        # -------------------------------------------------

        if not trigger.get("valid", False):

            warnings.append(
                (
                    "No scalp trigger"
                    if mode == "SCALP"
                    else "No trigger"
                )
            )

        if not volume.get("confirmed", False):

            warnings.append(
                "Volume not confirmed"
            )

        if not mtf.get("confirmed", False):

            warnings.append(
                "Higher timeframe disagreement"
            )

        # -------------------------------------------------
        # SMC QUALITY WARNINGS
        # -------------------------------------------------

        if mode != "SCALP":

            if not setup.get("valid", False):

                warnings.append(
                    "Setup confirmation missing"
                )

            if not pullback.get("valid", False):

                warnings.append(
                    "Pullback confirmation missing"
                )

            if not order_block.get("valid", False):

                warnings.append(
                    "No institutional order block"
                )

            if not liquidity.get("valid", False):

                warnings.append(
                    "No liquidity event"
                )

        # -------------------------------------------------
        # FVG
        #
        # A mitigated FVG is information, not automatically
        # a reason to destroy the entire candidate.
        # -------------------------------------------------

        if (
            fvg.get("valid", False)
            and fvg.get("filled", False)
        ):

            warnings.append(
                "FVG already mitigated"
            )

        # -------------------------------------------------
        # APPROVAL
        #
        # This now means:
        #
        # "The setup is structurally eligible for the
        # final decision engine."
        #
        # It does NOT mean:
        #
        # "Execute this trade."
        # -------------------------------------------------

        approved = len(reasons) == 0

        # -------------------------------------------------
        # Risk Classification
        # -------------------------------------------------

        if rr >= 3:

            risk = "LOW"

        elif rr >= minimum_rr:

            risk = "MEDIUM"

        else:

            risk = "HIGH"

        return {

            "approved": approved,

            "risk": risk,

            "reasons": reasons,

            "warnings": warnings,

            "mode": mode,

            "strategy_valid": strategy_valid,

            "trigger_confirmed": trigger.get(
                "valid",
                False,
            ),

            "volume_confirmed": volume.get(
                "confirmed",
                False,
            ),

            "mtf_confirmed": mtf.get(
                "confirmed",
                False,
            ),

            "rr": rr,

        }