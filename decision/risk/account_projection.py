"""
AEGIS Account Projection

Converts a proposed trade into account-level
risk and reward estimates.

This module does NOT execute trades.
"""


class AccountProjection:

    def calculate(
        self,
        balance,
        entry,
        stop_loss,
        take_profit,
        leverage=1,
        risk_percent=0.01,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if balance is None or balance <= 0:
            return self._empty()

        if entry is None:
            return self._empty()

        if stop_loss is None:
            return self._empty()

        if take_profit is None:
            return self._empty()

        if leverage is None or leverage <= 0:
            leverage = 1

        if risk_percent is None or risk_percent <= 0:
            risk_percent = 0.01

        # -------------------------------------------------
        # Account Risk
        # -------------------------------------------------

        risk_amount = (
            balance
            * risk_percent
        )

        # -------------------------------------------------
        # Price Risk
        # -------------------------------------------------

        stop_distance = abs(
            entry - stop_loss
        )

        target_distance = abs(
            take_profit - entry
        )

        if stop_distance <= 0:
            return self._empty()

        # -------------------------------------------------
        # Position Size
        # -------------------------------------------------

        quantity = (
            risk_amount
            / stop_distance
        )

        # -------------------------------------------------
        # Notional
        # -------------------------------------------------

        notional = (
            quantity
            * entry
        )

        # -------------------------------------------------
        # Required Leverage
        # -------------------------------------------------

        required_leverage = (
            notional
            / balance
            if balance > 0
            else 0
        )

        # -------------------------------------------------
        # Maximum Leverage
        # -------------------------------------------------

        maximum_leverage = 20.0

        # -------------------------------------------------
        # Effective Leverage
        # -------------------------------------------------

        effective_leverage = max(
            float(leverage),
            required_leverage,
            1.0,
        )

        # Never exceed exchange/account limit.

        if effective_leverage > maximum_leverage:

            return {

                "balance": balance,

                "risk_percent": (
                    risk_percent * 100
                ),

                "risk_amount": risk_amount,

                "entry": entry,

                "stop_loss": stop_loss,

                "take_profit": take_profit,

                "stop_distance": stop_distance,

                "target_distance": target_distance,

                "quantity": quantity,

                "notional": notional,

                "margin_required": (
                    notional
                    / effective_leverage
                ),

                "leverage": effective_leverage,

                "required_leverage": required_leverage,

                "maximum_leverage": maximum_leverage,

                "available_margin": balance,

                "affordable": False,

                "valid": False,

                "potential_loss": (
                    stop_distance * quantity
                ),

                "potential_profit": (
                    target_distance * quantity
                ),

                "loss_percent": (
                    (
                        stop_distance
                        * quantity
                    )
                    / balance
                ) * 100,

                "profit_percent": (
                    (
                        target_distance
                        * quantity
                    )
                    / balance
                ) * 100,

                "risk_reward": (
                    target_distance
                    / stop_distance
                ),

            }

        # -------------------------------------------------
        # Margin
        # -------------------------------------------------

        margin_required = (
            notional
            / effective_leverage
        )

        available_margin = balance

        # -------------------------------------------------
        # Floating Point Protection
        # -------------------------------------------------

        margin_tolerance = max(
            available_margin * 1e-10,
            1e-12,
        )

        affordable = (
            margin_required
            <= available_margin
            + margin_tolerance
        )

        # -------------------------------------------------
        # Potential Loss
        # -------------------------------------------------

        potential_loss = (
            stop_distance
            * quantity
        )

        # -------------------------------------------------
        # Potential Profit
        # -------------------------------------------------

        potential_profit = (
            target_distance
            * quantity
        )

        # -------------------------------------------------
        # Account Return
        # -------------------------------------------------

        loss_percent = (

            potential_loss
            / balance

        ) * 100

        profit_percent = (

            potential_profit
            / balance

        ) * 100

        # -------------------------------------------------
        # Risk / Reward
        # -------------------------------------------------

        rr = (

            potential_profit
            / potential_loss

            if potential_loss > 0

            else 0

        )

        # -------------------------------------------------
        # Final Validity
        # -------------------------------------------------

        valid = affordable

        if required_leverage > maximum_leverage:

            valid = False

        # -------------------------------------------------
        # Result
        # -------------------------------------------------

        return {

            "balance": balance,

            "risk_percent": (
                risk_percent * 100
            ),

            "risk_amount": potential_loss,

            "entry": entry,

            "stop_loss": stop_loss,

            "take_profit": take_profit,

            "stop_distance": stop_distance,

            "target_distance": target_distance,

            "quantity": quantity,

            "notional": notional,

            "margin_required": margin_required,

            "leverage": effective_leverage,

            "required_leverage": required_leverage,

            "maximum_leverage": maximum_leverage,

            "available_margin": available_margin,

            "affordable": affordable,

            "valid": valid,

            "potential_loss": potential_loss,

            "potential_profit": potential_profit,

            "loss_percent": loss_percent,

            "profit_percent": profit_percent,

            "risk_reward": rr,

        }

    # -------------------------------------------------
    # Empty result
    # -------------------------------------------------

    def _empty(self):

        return {

            "balance": 0,

            "risk_percent": 0,

            "risk_amount": 0,

            "entry": None,

            "stop_loss": None,

            "take_profit": None,

            "stop_distance": 0,

            "target_distance": 0,

            "quantity": 0,

            "notional": 0,

            "margin_required": 0,

            "leverage": 1,

            "required_leverage": None,

            "maximum_leverage": 20.0,

            "available_margin": 0,

            "affordable": False,

            "valid": False,

            "potential_loss": 0,

            "potential_profit": 0,

            "loss_percent": 0,

            "profit_percent": 0,

            "risk_reward": 0,

        }