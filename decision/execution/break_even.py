"""
Professional Break Even Engine
"""


class BreakEven:

    def calculate(

        self,

        side,

        entry,

        current_price,

        stop_loss,

    ):

        if (

            side == "WAIT"

            or entry is None

            or stop_loss is None

        ):

            return stop_loss

        risk = abs(entry - stop_loss)

        if risk == 0:

            return stop_loss

        # Trade has moved 1R

        if side == "BUY":

            if current_price >= entry + risk:

                return entry

        else:

            if current_price <= entry - risk:

                return entry

        return stop_loss