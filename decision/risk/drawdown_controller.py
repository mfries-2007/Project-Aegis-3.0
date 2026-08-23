"""
AEGIS Drawdown Controller

Protects account equity during losing periods.

This module does not analyze the market.
It only controls account-level trading risk.
"""


class DrawdownController:

    def evaluate(
        self,
        balance,
        starting_balance,
        daily_start_balance=None,
        max_drawdown_percent=10.0,
        max_daily_loss_percent=5.0,
        consecutive_losses=0,
        max_consecutive_losses=3,
    ):

        # -------------------------------------------------
        # Validation
        # -------------------------------------------------

        if balance is None or balance <= 0:

            return self._blocked(
                "Invalid account balance"
            )

        if starting_balance is None or starting_balance <= 0:

            starting_balance = balance

        if daily_start_balance is None:

            daily_start_balance = balance

        # -------------------------------------------------
        # Overall Drawdown
        # -------------------------------------------------

        drawdown_amount = max(
            0.0,
            starting_balance - balance,
        )

        drawdown_percent = (
            drawdown_amount
            / starting_balance
        ) * 100

        # -------------------------------------------------
        # Daily Loss
        # -------------------------------------------------

        daily_loss_amount = max(
            0.0,
            daily_start_balance - balance,
        )

        daily_loss_percent = (
            daily_loss_amount
            / daily_start_balance
        ) * 100

        # -------------------------------------------------
        # Maximum Drawdown
        # -------------------------------------------------

        if drawdown_percent >= max_drawdown_percent:

            return self._blocked(
                "Maximum account drawdown reached",
                balance,
                drawdown_amount,
                drawdown_percent,
                daily_loss_amount,
                daily_loss_percent,
                consecutive_losses,
            )

        # -------------------------------------------------
        # Maximum Daily Loss
        # -------------------------------------------------

        if daily_loss_percent >= max_daily_loss_percent:

            return self._blocked(
                "Maximum daily loss reached",
                balance,
                drawdown_amount,
                drawdown_percent,
                daily_loss_amount,
                daily_loss_percent,
                consecutive_losses,
            )

        # -------------------------------------------------
        # Consecutive Loss Protection
        # -------------------------------------------------

        if consecutive_losses >= max_consecutive_losses:

            return self._blocked(
                "Maximum consecutive losses reached",
                balance,
                drawdown_amount,
                drawdown_percent,
                daily_loss_amount,
                daily_loss_percent,
                consecutive_losses,
            )

        # -------------------------------------------------
        # Warning Levels
        # -------------------------------------------------

        warnings = []

        if drawdown_percent >= (
            max_drawdown_percent * 0.5
        ):

            warnings.append(
                "Account drawdown above 50% of limit"
            )

        if daily_loss_percent >= (
            max_daily_loss_percent * 0.5
        ):

            warnings.append(
                "Daily loss above 50% of limit"
            )

        if consecutive_losses >= (
            max_consecutive_losses - 1
        ):

            warnings.append(
                "Near consecutive-loss limit"
            )

        # -------------------------------------------------
        # Remaining Risk Capacity
        # -------------------------------------------------

        remaining_drawdown = max(
            0.0,
            max_drawdown_percent
            - drawdown_percent,
        )

        remaining_daily_loss = max(
            0.0,
            max_daily_loss_percent
            - daily_loss_percent,
        )

        # -------------------------------------------------
        # APPROVED
        # -------------------------------------------------

        return {

            "allowed": True,

            "status": (
                "WARNING"
                if warnings
                else "NORMAL"
            ),

            "reason": (
                "Trading allowed"
                if not warnings
                else "Trading allowed with risk warning"
            ),

            "warnings": warnings,

            "balance": balance,

            "starting_balance": starting_balance,

            "drawdown_amount": round(
                drawdown_amount,
                8,
            ),

            "drawdown_percent": round(
                drawdown_percent,
                4,
            ),

            "daily_loss_amount": round(
                daily_loss_amount,
                8,
            ),

            "daily_loss_percent": round(
                daily_loss_percent,
                4,
            ),

            "remaining_drawdown_percent": round(
                remaining_drawdown,
                4,
            ),

            "remaining_daily_loss_percent": round(
                remaining_daily_loss,
                4,
            ),

            "consecutive_losses": (
                consecutive_losses
            ),

            "max_consecutive_losses": (
                max_consecutive_losses
            ),

        }

    # -------------------------------------------------
    # Blocked Result
    # -------------------------------------------------

    def _blocked(
        self,
        reason,
        balance=0,
        drawdown_amount=0,
        drawdown_percent=0,
        daily_loss_amount=0,
        daily_loss_percent=0,
        consecutive_losses=0,
    ):

        return {

            "allowed": False,

            "status": "BLOCKED",

            "reason": reason,

            "warnings": [],

            "balance": balance,

            "drawdown_amount": round(
                drawdown_amount,
                8,
            ),

            "drawdown_percent": round(
                drawdown_percent,
                4,
            ),

            "daily_loss_amount": round(
                daily_loss_amount,
                8,
            ),

            "daily_loss_percent": round(
                daily_loss_percent,
                4,
            ),

            "remaining_drawdown_percent": 0,

            "remaining_daily_loss_percent": 0,

            "consecutive_losses": (
                consecutive_losses
            ),

        }