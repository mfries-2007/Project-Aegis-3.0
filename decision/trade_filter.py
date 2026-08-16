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

        # SCALP and SWING deliberately use different validation gates.
        # SCALP is driven by the existing StrategyEngine and immediate
        # confirmation. SWING retains the stricter SMC pipeline below.
        if mode == "SCALP":

            if not strategy or not strategy.get("valid", False):
                reasons.append("No valid scalp strategy")

            if not trigger.get("valid", False):
                reasons.append("No scalp trigger")

            if not volume.get("confirmed", False):
                reasons.append("Volume not confirmed")

            if not mtf.get("confirmed", False):
                reasons.append("Higher timeframe disagreement")

            if rr < 1.5:
                reasons.append("Scalp Risk Reward below 1.5")

            if fvg.get("valid", False) and fvg.get("filled", False):
                reasons.append("FVG already mitigated")

        else:

            if not setup["valid"]:
                reasons.append("No valid setup")

            if not pullback["valid"]:
                reasons.append("No pullback")

            if not trigger["valid"]:
                reasons.append("No trigger")

            if not volume["confirmed"]:
                reasons.append("Volume not confirmed")

            if not mtf["confirmed"]:
                reasons.append("Higher timeframe disagreement")

            if rr < 2:
                reasons.append("Risk Reward below 2")

            if not order_block["valid"]:
                reasons.append("No institutional order block")

            if fvg.get("valid", False) and fvg.get("filled", False):
                reasons.append("FVG already mitigated")

            if not liquidity["valid"]:
                reasons.append("No liquidity event")

        approved = len(reasons) == 0

        if rr >= 3:
            risk = "LOW"
        elif rr >= (1.5 if mode == "SCALP" else 2):
            risk = "MEDIUM"
        else:
            risk = "HIGH"

        return {
            "approved": approved,
            "risk": risk,
            "reasons": reasons,
            "mode": mode,
        }
