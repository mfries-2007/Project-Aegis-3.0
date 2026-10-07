"""
Professional Trade Manager
"""

import logging
import os

from config.funding_rates import _as_epoch, iso_local_now
from config.instruments import (
    fee_rate as instrument_fee_rate,
)
from storage.database.trade_database import TradeDatabase

class TradeManager:

    def __init__(
        self,
        fee_rate=None,
    ):

        # fee_rate=None (the default) means "use the per-symbol exchange
        # rate from config/instruments.py" (GST-inclusive taker). An
        # explicit rate (e.g. 0.0 in tests) overrides it for determinism.
        self.fee_rate = None if fee_rate is None else float(fee_rate)

        self.trade_db = TradeDatabase()

        self.active_trade = None

        # Post-stop re-entry cooldown, per symbol. Today's XRP
        # session was one stopped Order-Block signal re-firing every
        # three minutes: four stop-outs, -11.36, in nine. The fix
        # lives here because this is the seam that sees every close
        # with its reason -- whatever fires the signal.
        self._stop_cooldown_until = {}

        # The window is per-symbol and in-memory, so a restart (the
        # watchdog relaunches the app) used to forget every running
        # cooldown and let the stopped signal re-fire on the very next
        # tick -- the exact leak this guard exists to close. Rebuild it
        # from the close stamps already persisted in the trade store,
        # so the window survives the restart it is supposed to span.
        # Recovered LAZILY, on the first cooldown check, so the read
        # happens against this manager's current trade store rather
        # than whatever was bound at construction (tests swap it).
        self._cooldowns_recovered = False

    @staticmethod
    def _cooldown_seconds():
        """Post-stop cooldown seconds; 0 disables. Default 900s,
        which spans the 3-minute re-fire cadence today's XRP
        session showed, four times over."""
        raw = os.environ.get("AEGIS_STOP_COOLDOWN_SECONDS", "").strip()
        if raw == "":
            return 900
        try:
            return int(raw)
        except ValueError:
            return 900

    def _ensure_cooldowns_recovered(self):
        """One-shot lazy rebuild of the cooldown window."""
        if self._cooldowns_recovered:
            return
        self._cooldowns_recovered = True
        self._recover_stop_cooldowns()

    def _recover_stop_cooldowns(self):
        """Re-arm post-stop cooldowns from the persisted close stamps.

        A stopped signal must not be able to re-fire just because the
        process restarted. Every STOP close already carries its
        ``closed_at`` in the trade store, so the window is
        reconstructable: read the recent stops and arm each symbol from
        its own close instant. Expired windows arm harmlessly (the
        re-entry check compares against now).
        """
        seconds = self._cooldown_seconds()
        if not seconds:
            return
        try:
            rows = self.trade_db.connection.execute(
                "SELECT symbol, closed_at FROM trades "
                "WHERE closed_at IS NOT NULL "
                "AND UPPER(COALESCE(reason, '')) LIKE '%STOP%' " 
                "ORDER BY id DESC LIMIT 64"
            ).fetchall()
        except Exception:  # noqa: BLE001 - recovery must never block a trade
            return
        for symbol, closed_at in rows:
            if not symbol:
                continue
            closed = _as_epoch(closed_at)
            if closed is None:
                continue
            until = closed + seconds
            current = self._stop_cooldown_until.get(symbol)
            if current is None or until > current:
                self._stop_cooldown_until[symbol] = until

    def _effective_rate(
        self,
        symbol,
    ):

        if self.fee_rate is not None:

            return self.fee_rate

        return instrument_fee_rate(
            symbol,
            "taker",
        )

    # -----------------------------
    # Open Trade
    # -----------------------------

    def open_trade(

        self,

        trade,

    ):

        # Refuse a same-symbol re-entry while a stop cooldown is
        # running. Returns None -- this file's idiom for "no trade
        # was opened" -- and mutates nothing first, so a refused
        # refire leaves no phantom row for the corpus to ingest.
        cooldown = self._cooldown_seconds()
        if cooldown:
            self._ensure_cooldowns_recovered()
            until = self._stop_cooldown_until.get(trade.get("symbol"))
            now = _as_epoch(iso_local_now())
            if until is not None and now is not None and now < until:
                logging.getLogger("root").info(
                    "open refused: %s stop cooldown %.0fs remaining",
                    trade.get("symbol"), until - now,
                )
                return None

        if self.active_trade is None:

            trade["state"] = "OPEN"

            trade["partial_exit"] = False

            trade["break_even"] = False

            trade["trailing_stop"] = trade["stop_loss"]

            # The hold span's opening edge. Stamp it HERE, at the open,
            # not derived from the database row's insert time: an insert
            # that never closes (process death) has no close to pair
            # with, and a close without an open edge prices every hold
            # as unmeasurable. ISO with offset, so funding's settlement
            # grid can read it as one unambiguous instant (the
            # naive-stamp rule in config.funding_rates._as_epoch).
            if trade.get("opened_at") is None:

                trade["opened_at"] = iso_local_now()

            self.active_trade = trade

            # A2 lifecycle write: INSERT once and stamp the database id,
            # so later mutations UPDATE this row instead of inserting
            # phantom twins.
            self.trade_db.save_open(trade)

        return trade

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

        # The hold span's closing edge, paired with the open_trade stamp.
        # Same instant-clock as the open, so duration is real time even
        # across a DST change; a missing open edge leaves this the only
        # stamp, which the reader treats as close-known/open-unknown.
        trade["closed_at"] = iso_local_now()

        # Display name carries the same close instant so reports that
        # read `timestamp` keep working; the hold span is read from
        # closed_at/opened_at.
        trade["time"] = trade["closed_at"]

        trade["fees"] = self._trade_fees(trade)

        trade["pnl_per_unit"] = self._price_difference(trade)

        trade["pnl"] = self._monetary_pnl(trade)

        trade["r"] = self._r_multiple(trade)

        trade["result"] = self._result_label(trade)

        # A stop close arms the cooldown: same symbol, one window,
        # measured from the close stamp so a restart reads the same
        # instant. TAKE PROFIT and MANUAL never arm it -- this is
        # about stopped-out signals re-firing, not about winning.
        if self._cooldown_seconds() and "STOP" in str(
            trade.get("reason", "")
        ).upper():
            closed = _as_epoch(trade.get("closed_at"))
            if closed is not None:
                self._stop_cooldown_until[trade.get("symbol")] = (
                    closed + self._cooldown_seconds()
                )

        self.active_trade = None

        # A2 lifecycle write: UPDATE the row opened by save_open().
        self.trade_db.update_trade(trade.get("id"), trade)

        return trade

    # -----------------------------
    # Fees and PnL
    #
    # `pnl` is the realized monetary result of the position:
    # quantity x price difference, net of entry and exit fees.
    # Leverage changes margin required, not PnL for a fixed quantity.
    # `pnl_per_unit` keeps the raw price difference for research.
    # -----------------------------

    def _trade_fees(
        self,
        trade,
    ):

        quantity = float(trade.get("quantity") or 0)

        if quantity <= 0:

            return 0

        rate = self._effective_rate(
            trade.get("symbol")
        )

        return (
            (float(trade["entry"]) + float(trade["exit"]))
            * quantity
            * rate
        )

    def _price_difference(
        self,
        trade,
    ):

        if trade["side"] == "SELL":

            return (
                float(trade["entry"])
                - float(trade["exit"])
            )

        return (
            float(trade["exit"])
            - float(trade["entry"])
        )

    def _monetary_pnl(
        self,
        trade,
    ):

        quantity = float(trade.get("quantity") or 0)

        if quantity <= 0:

            return 0

        fees = float(trade.get("fees") or 0)

        return round(
            self._price_difference(trade) * quantity
            - fees,
            8,
        )

    def _r_multiple(
        self,
        trade,
    ):

        quantity = float(trade.get("quantity") or 0)

        planned_risk = (
            abs(
                float(trade["entry"])
                - float(trade["stop_loss"])
            )
            * quantity
        )

        if planned_risk <= 0:

            return None

        return round(
            float(trade.get("pnl") or 0)
            / planned_risk,
            4,
        )

    def _result_label(
        self,
        trade,
    ):

        pnl = float(trade.get("pnl") or 0)

        if pnl > 0:

            return "WIN"

        if pnl < 0:

            return "LOSS"

        return "BREAK EVEN"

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

        self.trade_db.update_trade(self.active_trade.get("id"), self.active_trade)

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

        self.trade_db.update_trade(self.active_trade.get("id"), self.active_trade)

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