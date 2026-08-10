"""
AEGIS Data Manager

Handles permanent storage directories
and JSONL files.
"""

from pathlib import Path


BASE_DIR = Path("data")


class DataManager:

    def __init__(self):

        self.data_dir = BASE_DIR

        self.signal_dir = (
            self.data_dir / "signals"
        )

        self.trade_dir = (
            self.data_dir / "trades"
        )

        self.signal_file = (
            self.signal_dir /
            "signals.jsonl"
        )

        self.trade_file = (
            self.trade_dir /
            "completed_trades.jsonl"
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