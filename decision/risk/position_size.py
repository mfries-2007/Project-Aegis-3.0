"""
AEGIS Position Sizing Engine

Calculates trade quantity from:
- Account balance
- Risk percentage
- Entry price
- Stop-loss price
- Leverage

The engine does NOT decide whether a trade should happen.
It only determines the quantity for an already-approved candidate.
Quantities are rounded down to whole tradable lots per the symbol's
exchange contract (config/instruments.py), so every plan is executable
on the live exchange without dust.
"""

from config.instruments import round_quantity_to_lots

# Per-trade margin cap, as a fraction of account balance. MUST equal
# app/services/boot_health_gate.py:MARGIN_CAP_FRACTION -- the boot gate
# flags `exceeds_cap` when a recorded trade's margin exceeds this, so the
# sizing engine and the auditor have to agree on one number or a capped
# trade still reads as a breach. Kept local rather than imported to avoid
# a decision->app layer inversion; change both together.
#
# Why cap MARGIN (notional / leverage) and not notional: the old bound was
# `notional <= balance * leverage`, i.e. margin <= 100% of balance, which
# lets a single leveraged position consume the whole account. The 2026-10
# boot gate measured exactly that -- one trade at 75.3% of balance as
# margin. This holds margin to a quarter of the account.
MARGIN_CAP_FRACTION = 0.25


class PositionSize:

    def calculate(
        self,
        balance,
        entry,
        stop_loss,
        risk_percent=0.01,
        leverage=1,
        symbol=None,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if balance is None:
            return 0

        if entry is None:
            return 0

        if stop_loss is None:
            return 0

        try:
            balance = float(balance)
            entry = float(entry)
            stop_loss = float(stop_loss)
            risk_percent = float(risk_percent)
            leverage = float(leverage)
        except (TypeError, ValueError):
            return 0

        if balance <= 0:
            return 0

        if entry <= 0:
            return 0

        if stop_loss <= 0:
            return 0

        if risk_percent <= 0:
            return 0

        if leverage <= 0:
            leverage = 1

        # -------------------------------------------------
        # Stop Distance
        # -------------------------------------------------

        stop_distance = abs(
            entry - stop_loss
        )

        if stop_distance <= 0:
            return 0

        # -------------------------------------------------
        # Maximum Account Risk
        # -------------------------------------------------

        risk_amount = (
            balance * risk_percent
        )

        if risk_amount <= 0:
            return 0

        # -------------------------------------------------
        # Risk-Based Quantity
        #
        # quantity × stop distance
        # = maximum monetary loss
        # -------------------------------------------------

        quantity = (
            risk_amount
            / stop_distance
        )

        if quantity <= 0:
            return 0

        # -------------------------------------------------
        # Margin Constraint
        #
        # Notional value cannot exceed the leveraged
        # buying capacity of the account, AND the margin it
        # consumes cannot exceed MARGIN_CAP_FRACTION of the
        # account. margin = notional / leverage, so capping
        # margin at a fraction of balance bounds notional to
        # balance * leverage * MARGIN_CAP_FRACTION. This is
        # the boot gate's cap, enforced at the source.
        # -------------------------------------------------

        maximum_notional = (
            balance * leverage * MARGIN_CAP_FRACTION
        )

        maximum_quantity = (
            maximum_notional
            / entry
        )

        quantity = min(
            quantity,
            maximum_quantity,
        )

        # -------------------------------------------------
        # Final Quantity
        #
        # Round down to whole tradable lots for the symbol.
        # Below one lot, no executable position exists.
        # -------------------------------------------------

        if symbol is not None:

            return round_quantity_to_lots(
                symbol,
                quantity,
            )

        return round(
            quantity,
            8,
        )