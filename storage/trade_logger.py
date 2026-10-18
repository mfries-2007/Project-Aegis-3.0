"""
AEGIS Completed Trade Logger
"""

import json

from config.funding_rates import iso_local_now
from storage.data_manager import DataManager
from storage.size_math import compute_correction


class TradeLogger:

    def __init__(self):
        self.manager = DataManager()
        self._saved_signal_ids = set()
        self._signal_ids_stamp = None

    def save(self, trade):
        signal_id = trade.get("signal_id")

        if (
            not signal_id
            or signal_id in self._known_signal_ids()
            or trade.get("state") != "CLOSED"
            or trade.get("exit") is None
        ):
            return None

        reason = trade.get("reason", "UNKNOWN")
        result = trade.get("result")

        if result is None:

            pnl = trade.get("pnl")

            if pnl is not None:

                result = (
                    "WIN"
                    if pnl > 0
                    else "LOSS"
                    if pnl < 0
                    else "BREAK EVEN"
                )

            else:

                result = "WIN" if reason == "TAKE PROFIT" else "LOSS"

        record = {
            "signal_id": signal_id,
            # Local wall-clock, but with its offset attached: a bare
            # naive stamp is re-read as a different instant on every
            # machine, and funding prices this row's hold against a UTC
            # settlement grid.
            "time": iso_local_now(),
            "symbol": trade.get("symbol", "BTCUSD"),
            "side": trade.get("side"),
            "entry": trade.get("entry"),
            "exit": trade.get("exit"),
            "result": result,
            "pnl": trade.get("pnl"),
            "quantity": trade.get("quantity"),
            "leverage": trade.get("leverage"),
            "fees": trade.get("fees"),
            "pnl_per_unit": trade.get("pnl_per_unit"),
            "duration": trade.get("duration"),
            "reason": reason,
            "strategy": trade.get("strategy"),
            "regime": trade.get("regime"),
            "confidence": trade.get("confidence"),
            "timeframe": trade.get("timeframe", "1m"),
            "mode": trade.get("mode", "SWING"),
            "intended_entry": trade.get("intended_entry"),
            "entry_fill_price": trade.get("entry_fill_price"),
            "entry_slippage_bps": trade.get("entry_slippage_bps"),
        }

        # ---- Hold span (the vocabulary the trainer and price_hold read)
        # open_trade stamps the open edge and close_trade the close one,
        # so a normal close arrives with both. Rows that predate the
        # stamps keep the old behaviour: no span, funding prices as
        # None-plus-reason rather than a guessed window.
        opened_at = trade.get("opened_at")
        closed_at = trade.get("closed_at") or record["time"]
        if opened_at is not None:
            record["opened_at"] = opened_at
            record["closed_at"] = closed_at

            from config.funding_rates import _as_epoch

            opened_epoch = _as_epoch(opened_at)
            closed_epoch = _as_epoch(closed_at)
            duration_seconds = (
                None
                if opened_epoch is None or closed_epoch is None
                else closed_epoch - opened_epoch
            )
            record["duration_seconds"] = (
                None if duration_seconds is None else round(duration_seconds, 3)
            )
            record["holding_minutes"] = (
                None
                if duration_seconds is None
                else round(duration_seconds / 60.0, 4)
            )

        # -------------------------------------------------
        # Write-time size correction: a record without a quantity is
        # stamped with the symbol's minimum lot and the shared
        # monetary math (same as tools.backfill_trade_sizes), so new
        # trades never need legacy healing later.
        # -------------------------------------------------

        if (
            record.get("quantity") is None
            and trade.get("entry") is not None
            and trade.get("exit") is not None
        ):
            correction = compute_correction(
                trade.get("side"),
                trade["entry"],
                trade["exit"],
                symbol=record["symbol"],
            )
            record["quantity"] = correction["quantity"]
            record["leverage"] = (
                trade.get("leverage") or correction["leverage"]
            )
            record["fees"] = correction["fees"]
            record["pnl"] = correction["pnl"]
            record["pnl_per_unit"] = correction["pnl_per_unit"]
            if record.get("result") is None:
                record["result"] = correction["result"]

        with open(
            self.manager.trade_file,
            "a",
            encoding="utf-8",
        ) as file:
            file.write(json.dumps(record) + "\n")

        self._saved_signal_ids.add(signal_id)
        # Force a re-read next time: our own append changed the file.
        self._signal_ids_stamp = None
        return record

    def _known_signal_ids(self):
        """Signal ids already on disk, refreshed when the file changes.

        This replaces a construction-time snapshot, which was correct
        only for one logger in one process: a trade closed once was
        journaled twice because the second writer had never seen the
        first writer's row. See the module note for the measured case.

        mtime AND size key the cache, so a save that does not change
        the file costs a stat() rather than a re-read, while an append
        from any process invalidates it immediately.
        """
        path = self.manager.trade_file
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            # No file yet: nothing has been written, so nothing can be a
            # duplicate. The previous snapshot did the same.
            self._saved_signal_ids = set()
            self._signal_ids_stamp = None
            return self._saved_signal_ids

        if self._signal_ids_stamp != stamp:
            self._saved_signal_ids = self._load_saved_signal_ids()
            self._signal_ids_stamp = stamp

        return self._saved_signal_ids

    def _load_saved_signal_ids(self):
        if not self.manager.trade_file.exists():
            return set()

        signal_ids = set()

        with open(
            self.manager.trade_file,
            encoding="utf-8",
        ) as file:
            for line in file:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if record.get("signal_id"):
                    signal_ids.add(record["signal_id"])

        return signal_ids
