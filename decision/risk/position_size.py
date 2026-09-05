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
"""


class PositionSize:

    def calculate(
        self,
        balance,
        entry,
        stop_loss,
        risk_percent=0.01,
        leverage=1,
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
        # buying capacity of the account.
        # -------------------------------------------------

        maximum_notional = (
            balance * leverage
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
        # -------------------------------------------------

        return round(
            quantity,
            8,
        )