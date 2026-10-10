"""
Professional Trailing Stop Engine

Delegates to decision.risk.adaptive_trailing when a symbol is supplied:
tick-accurate, fee-wall aware, and sized from the account (balance, the
position's actual quantity, distance to liquidation). The legacy
atr*1.2 / round-2 arithmetic is kept for symbol-less callers, exactly.
"""

from typing import Optional

from decision.risk.adaptive_trailing import trail_stop as _adaptive_trail_stop


class TrailingStop:

    def calculate(

        self,

        side,

        entry,

        current_price,

        stop_loss,

        atr,

        symbol: Optional[str] = None,

        balance: Optional[float] = None,

        quantity: Optional[float] = None,

        leverage: Optional[float] = None,

        atr_fraction: Optional[float] = None,

    ):

        if (

            side == "WAIT"

            or stop_loss is None

            or atr is None

        ):

            return stop_loss

        # Adaptive path (symbol known): tick-accurate, account-aware.
        if symbol is not None:

            fraction = atr_fraction

            if fraction is None:

                try:

                    price = float(current_price)

                    fraction = float(atr) / price if price > 0 else None

                except (TypeError, ValueError, ZeroDivisionError):

                    fraction = None

            try:

                adapted = _adaptive_trail_stop(

                    side=side,

                    entry=entry,

                    current_price=current_price,

                    current_stop=stop_loss,

                    initial_stop=stop_loss,

                    symbol=symbol,

                    atr_fraction=fraction,

                    balance=balance,

                    quantity=quantity,

                    leverage=leverage,

                )

            except (TypeError, ValueError, ZeroDivisionError, KeyError):

                # Never let the trailing layer kill a decision refresh.

                adapted = None

            if adapted is not None:

                return adapted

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