"""
AEGIS Backtest Validator
"""


class BacktestValidator:

    def validate(
        self,
        result,
    ):

        errors = []
        warnings = []

        decisions = result.get(
            "decisions",
            [],
        )

        trades = result.get(
            "completed_trades",
            [],
        )

        open_position = result.get(
            "open_position"
        )

        # -----------------------------------------------------
        # Decision Validation
        # -----------------------------------------------------

        previous_time = None

        for decision in decisions:

            timestamp = decision.get(
                "time"
            )

            if (
                previous_time is not None
                and timestamp < previous_time
            ):

                errors.append(
                    "Decision timestamps are not chronological."
                )

            previous_time = timestamp

        # -----------------------------------------------------
        # Trade Validation
        # -----------------------------------------------------

        for trade in trades:

            side = trade.get(
                "side"
            )

            if side not in (
                "BUY",
                "SELL",
            ):

                errors.append(
                    f"Invalid trade side: {side}"
                )

            entry = trade.get(
                "entry"
            )

            exit_price = trade.get(
                "exit"
            )

            stop_loss = trade.get(
                "stop_loss"
            )

            take_profit = trade.get(
                "take_profit"
            )

            if (
                entry is None
                or exit_price is None
                or stop_loss is None
                or take_profit is None
            ):

                errors.append(
                    "Trade contains missing execution levels."
                )

            if (
                trade.get("closed_at", 0)
                < trade.get("opened_at", 0)
            ):

                errors.append(
                    "Trade closes before it opens."
                )

            if (
                trade.get("duration_seconds", 0)
                < 0
            ):

                errors.append(
                    "Trade duration is negative."
                )

        # -----------------------------------------------------
        # Open Position
        # -----------------------------------------------------

        if open_position:

            if open_position.get(
                "side"
            ) not in (
                "BUY",
                "SELL",
            ):

                errors.append(
                    "Open position has invalid side."
                )

        # -----------------------------------------------------
        # Warnings
        # -----------------------------------------------------

        if not decisions:

            warnings.append(
                "Backtest produced no decisions."
            )

        if not trades:

            warnings.append(
                "Backtest produced no completed trades."
            )

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
        }