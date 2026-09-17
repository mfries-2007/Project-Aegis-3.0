"""
AEGIS Data Manager
"""

from pathlib import Path

from core.paths import DATA_DIR


BASE_DIR = DATA_DIR


class DataManager:

    def __init__(self):

        self.data_dir = BASE_DIR

        self.signal_dir = self.data_dir / "signals"

        self.trade_dir = self.data_dir / "trades"

        self.signal_file = self.signal_dir / "signals.jsonl"

        self.trade_file = self.trade_dir / "completed_trades.jsonl"

        self.active_signal_file = (
            self.signal_dir / "active_signals.json"
        )

        self.create_structure()

    def create_structure(self):

        self.signal_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.trade_dir.mkdir(
            parents=True,
            exist_ok=True
        )