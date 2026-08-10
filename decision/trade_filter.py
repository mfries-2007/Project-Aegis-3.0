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
    ):

        reasons = []

        # -------------------------
        # Core Setup Validation
        # -------------------------

        if not setup.get("valid", False):
            reasons.append("No valid setup")

        if not pullback.get("valid", False):
            reasons.append("No pullback")

        if not trigger.get("valid", False):
            reasons.append("No trigger")

        # -------------------------
        # Market Confirmation
        # -------------------------

        if not volume.get("confirmed", False):
            reasons.append("Volume not confirmed")

        if not mtf.get("confirmed", False):
            reasons.append("Higher timeframe disagreement")

        # -------------------------
        # Risk Reward
        # -------------------------

        if rr < 2:
            reasons.append("Risk Reward below 2")

        # -------------------------
        # Smart Money Validation
        # -------------------------

        if not order_block.get("valid", False):
            reasons.append(
                "No institutional order block"
            )

        if (
            fvg.get("valid", False)
            and fvg.get("filled", False)
        ):
            reasons.append(
                "FVG already mitigated"
            )

        

        # -------------------------
        # FINAL DECISION
        # -------------------------

        


        # -------------------------
        # Risk Classification
        # -------------------------

        if rr >= 3:
            risk = "LOW"

        elif rr >= 2:
            risk = "MEDIUM"

        else:
            risk = "HIGH"

        if not liquidity.get("valid", False):
            reasons.append(
                "No liquidity event"
            )

        approved = len(reasons) == 0


        return {

            "approved": approved,

            "risk": risk,

            "reasons": reasons,

        }