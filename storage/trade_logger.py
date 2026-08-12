"""
AEGIS Completed Trade Logger
"""

import json
from datetime import datetime

from storage.data_manager import DataManager


class TradeLogger:

    def __init__(self):
        self.manager = DataManager()
        self._saved_signal_ids = self._load_saved_signal_ids()

    def save(self, trade):
        signal_id = trade.get("signal_id")

        if (
            not signal_id
            or signal_id in self._saved_signal_ids
            or trade.get("state") != "CLOSED"
            or trade.get("exit") is None
        ):
            return None

        reason = trade.get("reason", "UNKNOWN")
        result = trade.get("result")

        if result is None:
            result = "WIN" if reason == "TAKE PROFIT" else "LOSS"

        record = {
            "signal_id": signal_id,
            "time": datetime.now().isoformat(),
            "symbol": trade.get("symbol", "BTCUSD"),
            "side": trade.get("side"),
            "entry": trade.get("entry"),
            "exit": trade.get("exit"),
            "result": result,
            "pnl": trade.get("pnl"),
            "duration": trade.get("duration"),
            "reason": reason,
            "strategy": trade.get("strategy"),
            "confidence": trade.get("confidence"),
            "timeframe": trade.get("timeframe", "1m"),
            "mode": trade.get("mode", "SWING"),
        }

        with open(
            self.manager.trade_file,
            "a",
            encoding="utf-8",
        ) as file:
            file.write(json.dumps(record) + "\n")

        self._saved_signal_ids.add(signal_id)
        return record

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
