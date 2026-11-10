"""
Professional Trade Filter
"""

import os

from config.symbol_env import symbol_env


# Minimum risk/reward admitted per mode. This is the gate that made a
# sub-1R design impossible: with `minimum_rr = 2.0` on SWING, a 0.5R
# target (break-even WR 66.7%) could never become a candidate at all,
# no matter what geometry the strategy emitted. A high-win-rate design
# NEEDS a ratio below 1 — that is arithmetic, not preference — so a
# registered round may lower the floor for its own process.
#
# AEGIS_MIN_RR is read per call; unset keeps 1.5 SCALP / 2.0 SWING
# exactly as before. It resolves per symbol first (AEGIS_MIN_RR_XRPUSD),
# because lowering the floor for one high-winrate cell must not quietly
# lower it for every other symbol in the same process -- the same
# presence-wins contract config/symbol_env.py documents.
MIN_RR_ENV = "AEGIS_MIN_RR"


def _minimum_rr(mode, symbol=None):
    default = 1.5 if mode == "SCALP" else 2.0
    if symbol:
        raw = symbol_env(MIN_RR_ENV, symbol).strip()
    else:
        raw = os.environ.get(MIN_RR_ENV, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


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
        symbol=None,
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

        minimum_rr = _minimum_rr(mode, symbol)

        if rr < minimum_rr:

            reasons.append(
                f"Risk Reward below {minimum_rr:g}"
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