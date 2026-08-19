"""
Professional Trade Manager
"""

from storage.database.trade_database import TradeDatabase

class TradeManager:

    def __init__(self):
        self.trade_db = TradeDatabase()

        self.active_trade = None

    # -----------------------------
    # Open Trade
    # -----------------------------

    def open_trade(

        self,

        trade,

    ):

        if self.active_trade is None:

            trade["state"] = "OPEN"

            trade["partial_exit"] = False

            trade["break_even"] = False

            trade["trailing_stop"] = trade["stop_loss"]

            self.active_trade = trade

            self.trade_db.save_trade(trade)

    # -----------------------------
    # Active Trade
    # -----------------------------

    def current(self):

        return self.active_trade

    # -----------------------------
    # Close Trade
    # -----------------------------

    def close_trade(

        self,

        exit_price,

        reason,

    ):

        if self.active_trade is None:

            return None

        trade = self.active_trade

        trade["exit"] = exit_price

        trade["reason"] = reason

        trade["state"] = "CLOSED"

        if trade["side"] == "BUY":

            pnl = exit_price - trade["entry"]

        else:

            pnl = trade["entry"] - exit_price

        trade["pnl"] = pnl

        self.active_trade = None

        self.trade_db.save_trade(trade)

        return trade

    # -----------------------------
    # Break Even
    # -----------------------------

    def move_break_even(self):

        if self.active_trade is None:

            return

        if self.active_trade["break_even"]:

            return

        self.active_trade["stop_loss"] = self.active_trade["entry"]

        self.active_trade["break_even"] = True

        self.trade_db.save_trade(self.active_trade)

    # -----------------------------
    # Trailing Stop
    # -----------------------------

    def trail(

        self,

        new_stop,

    ):

        if self.active_trade is None:

            return

        side = self.active_trade["side"]

        if side == "BUY":

            if new_stop > self.active_trade["stop_loss"]:

                self.active_trade["stop_loss"] = new_stop

        else:

            if new_stop < self.active_trade["stop_loss"]:

                self.active_trade["stop_loss"] = new_stop

        self.trade_db.save_trade(self.active_trade)

    # -----------------------------
    # Manager
    # -----------------------------

    def manage(

        self,

        current_price,

    ):

        if self.active_trade is None:

            return {

                "status": "NO_POSITION",

                "closed": False,

            }

        trade = self.active_trade

        side = trade["side"]

        sl = trade["stop_loss"]

        tp = trade["take_profit"]

        if side == "BUY":

            if current_price <= sl:

                closed = self.close_trade(

                    sl,

                    "STOP LOSS",

                )

                return {

                    "status": "STOP_LOSS",

                    "closed": True,

                    "trade": closed,

                }

            if current_price >= tp:

                closed = self.close_trade(

                    tp,

                    "TAKE PROFIT",

                )

                return {

                    "status": "TAKE_PROFIT",

                    "closed": True,

                    "trade": closed,

                }

        else:

            if current_price >= sl:

                closed = self.close_trade(

                    sl,

                    "STOP LOSS",

                )

                return {

                    "status": "STOP_LOSS",

                    "closed": True,

                    "trade": closed,

                }

            if current_price <= tp:

                closed = self.close_trade(

                    tp,

                    "TAKE PROFIT",

                )

                return {

                    "status": "TAKE_PROFIT",

                    "closed": True,

                    "trade": closed,

                }

        return {

            "status": "OPEN",

            "closed": False,

            "trade": trade,

        }