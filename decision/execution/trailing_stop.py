"""
Professional Trailing Stop Engine
"""


class TrailingStop:

    def calculate(

        self,

        side,

        entry,

        current_price,

        stop_loss,

        atr,

    ):

        if (

            side == "WAIT"

            or stop_loss is None

            or atr is None

        ):

            return stop_loss

        trail = atr * 1.2

        # -----------------------
        # BUY
        # -----------------------

        if side == "BUY":

            new_sl = current_price - trail

            if new_sl > stop_loss:

                return round(new_sl, 2)

            return stop_loss

        # -----------------------
        # SELL
        # -----------------------

        new_sl = current_price + trail

        if new_sl < stop_loss:

            return round(new_sl, 2)

        return stop_loss