"""
AEGIS Capital Projection

Projects account growth requirements without influencing
trade selection.

This module is informational only.
"""


class CapitalProjection:

    def calculate(
        self,
        current_balance,
        target_balance,
        risk_per_trade=0.01,
        expected_r_multiple=1.0,
        trades_per_day=3,
        max_daily_loss=0.05,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if current_balance is None:
            return self._empty()

        if target_balance is None:
            return self._empty()

        if current_balance <= 0:
            return self._empty()

        if target_balance <= 0:
            return self._empty()

        if risk_per_trade <= 0:
            risk_per_trade = 0.01

        if expected_r_multiple <= 0:
            expected_r_multiple = 1.0

        if trades_per_day <= 0:
            trades_per_day = 1

        if max_daily_loss <= 0:
            max_daily_loss = 0.05

        # -------------------------------------------------
        # Required Growth
        # -------------------------------------------------

        required_growth = (
            target_balance
            / current_balance
        )

        required_growth_percent = (
            required_growth - 1
        ) * 100

        # -------------------------------------------------
        # Risk Per Trade
        # -------------------------------------------------

        risk_amount = (
            current_balance
            * risk_per_trade
        )

        # -------------------------------------------------
        # Expected Profit Per Winning R
        # -------------------------------------------------

        expected_profit_per_trade = (
            risk_amount
            * expected_r_multiple
        )

        # -------------------------------------------------
        # Simple Trade Estimate
        #
        # This is NOT a prediction.
        # It is a mathematical planning estimate.
        # -------------------------------------------------

        if expected_profit_per_trade > 0:

            estimated_trades = (
                (target_balance - current_balance)
                / expected_profit_per_trade
            )

        else:

            estimated_trades = 0

        estimated_trades = max(
            0,
            estimated_trades,
        )

        # -------------------------------------------------
        # Daily Expected Profit
        # -------------------------------------------------

        expected_daily_profit = (
            expected_profit_per_trade
            * trades_per_day
        )

        if expected_daily_profit > 0:

            estimated_days = (
                target_balance
                - current_balance
            ) / expected_daily_profit

        else:

            estimated_days = 0

        estimated_days = max(
            0,
            estimated_days,
        )

        # -------------------------------------------------
        # Maximum Daily Loss
        # -------------------------------------------------

        daily_loss_limit = (
            current_balance
            * max_daily_loss
        )

        # -------------------------------------------------
        # Approximate Maximum Consecutive Losses
        #
        # Before reaching the daily loss limit.
        # -------------------------------------------------

        if risk_amount > 0:

            max_losses_per_day = int(
                daily_loss_limit
                / risk_amount
            )

        else:

            max_losses_per_day = 0

        # -------------------------------------------------
        # Result
        # -------------------------------------------------

        return {

            "current_balance": (
                current_balance
            ),

            "target_balance": (
                target_balance
            ),

            "required_growth_percent": round(
                required_growth_percent,
                2,
            ),

            "risk_per_trade_percent": round(
                risk_per_trade * 100,
                2,
            ),

            "risk_amount": round(
                risk_amount,
                8,
            ),

            "expected_r_multiple": (
                expected_r_multiple
            ),

            "expected_profit_per_trade": round(
                expected_profit_per_trade,
                8,
            ),

            "trades_per_day": (
                trades_per_day
            ),

            "expected_daily_profit": round(
                expected_daily_profit,
                8,
            ),

            "estimated_trades": round(
                estimated_trades,
                2,
            ),

            "estimated_days": round(
                estimated_days,
                2,
            ),

            "daily_loss_limit": round(
                daily_loss_limit,
                8,
            ),

            "max_losses_per_day": (
                max_losses_per_day
            ),

        }

    # -------------------------------------------------
    # Empty Result
    # -------------------------------------------------

    def _empty(self):

        return {

            "current_balance": 0,

            "target_balance": 0,

            "required_growth_percent": 0,

            "risk_per_trade_percent": 0,

            "risk_amount": 0,

            "expected_r_multiple": 0,

            "expected_profit_per_trade": 0,

            "trades_per_day": 0,

            "expected_daily_profit": 0,

            "estimated_trades": 0,

            "estimated_days": 0,

            "daily_loss_limit": 0,

            "max_losses_per_day": 0,

        }