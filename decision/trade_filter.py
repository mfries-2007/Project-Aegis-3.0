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

        if not setup["valid"]:
            reasons.append("No valid setup")

        if not pullback["valid"]:
            reasons.append("No pullback")

        if not trigger["valid"]:
            reasons.append("No trigger")


        # -------------------------
        # Market Confirmation
        # -------------------------

        if not volume["confirmed"]:
            reasons.append("Volume not confirmed")

        if not mtf["confirmed"]:
            reasons.append("Higher timeframe disagreement")


        # -------------------------
        # Risk Reward
        # -------------------------

        if rr < 2:
            reasons.append("Risk Reward below 2")


        # -------------------------
        # Smart Money Validation
        # -------------------------

        if not order_block["valid"]:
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


        if not liquidity["valid"]:
            reasons.append(
                "No liquidity event"
            )


        # -------------------------
        # FINAL APPROVAL
        # -------------------------

        approved = len(reasons) == 0


        # -------------------------
        # Risk Classification
        # -------------------------

        if rr >= 3:
            risk = "LOW"

        elif rr >= 2:
            risk = "MEDIUM"

        else:
            risk = "HIGH"


        return {

            "approved": approved,

            "risk": risk,

            "reasons": reasons,

        }