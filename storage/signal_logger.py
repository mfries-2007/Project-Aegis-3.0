"""
AEGIS Signal Logger
"""

import json
from datetime import datetime
from uuid import uuid4

from storage.data_manager import DataManager


class SignalLogger:

    def __init__(self):

        self.manager = DataManager()

        self._active_signals = self._load_active_signals()

    def log(self, decision, analysis=None):

        if decision.get("side") not in ("BUY", "SELL"):
            return None

        symbol = decision.get("symbol")

        if not symbol and isinstance(analysis, dict):
            symbol = analysis.get("symbol")

        symbol = symbol or "BTCUSD"

        # Do not save the same active signal on every refresh.
        if symbol in self._active_signals:
            return None

        side = decision["side"]
        now = datetime.now().isoformat()

        record = {
            "id": f"{symbol}-{side}-{uuid4().hex[:12]}",
            "time": now,
            "symbol": symbol,
            "side": side,
            "entry": decision.get("entry"),
            "stop_loss": decision.get("stop_loss"),
            "take_profit": decision.get("take_profit"),
            "confidence": decision.get("confidence", 0),
            "strategy": decision.get("strategy", "UNKNOWN"),
            "status": "OPEN",
            "analysis": analysis or {},
        }

        with open(
            self.manager.signal_file,
            "a",
            encoding="utf-8"
        ) as file:
            file.write(json.dumps(record) + "\n")

        self._active_signals[symbol] = record
        self._save_active_signals()

        return record

    def active_for(self, symbol):

        return self._active_signals.get(symbol)

    def close(self, signal_id, outcome):

        symbol, active = self._find_active_signal(signal_id)

        if active is None:
            return None

        event = {
            "event": "LIFECYCLE",
            "signal_id": signal_id,
            "symbol": symbol,
            "status": "CLOSED",
            "time": datetime.now().isoformat(),
            "outcome": outcome,
        }

        with open(
            self.manager.signal_file,
            "a",
            encoding="utf-8"
        ) as file:
            file.write(json.dumps(event) + "\n")

        del self._active_signals[symbol]
        self._save_active_signals()

        return event

    def _find_active_signal(self, signal_id):

        for symbol, record in self._active_signals.items():
            if record.get("id") == signal_id:
                return symbol, record

        return None, None

    def _load_active_signals(self):

        path = self.manager.active_signal_file

        if not path.exists():
            return {}

        try:
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, json.JSONDecodeError):
            return {}

        return data if isinstance(data, dict) else {}

    def _save_active_signals(self):

        with open(
            self.manager.active_signal_file,
            "w",
            encoding="utf-8"
        ) as file:
            json.dump(self._active_signals, file, indent=2)