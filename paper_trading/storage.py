"""JSONL persistence and CSV export for paper trades."""

import csv
import json
from pathlib import Path
from typing import Dict, Iterable, List


class PaperTradeStorage:
    def __init__(self, path: Path = Path("data") / "paper_trading" / "trades.jsonl"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def save(self, trade: Dict) -> None:
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(trade, sort_keys=True) + "\n")

    def load(self) -> List[Dict]:
        if not self.path.exists():
            return []
        records: List[Dict] = []
        with self.path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    records.append(json.loads(line))
        return records

    def export_csv(self, destination: Path, records: Iterable[Dict] = None) -> Path:
        rows = list(self.load() if records is None else records)
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fields = [
            "id", "symbol", "side", "quantity", "entry_price", "exit_price",
            "stop_loss", "take_profit", "realized_pnl", "fees", "status",
            "close_reason", "opened_at", "closed_at",
        ]
        with destination.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        return destination
