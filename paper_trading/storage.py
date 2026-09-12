"""JSONL persistence and CSV export for paper trades."""

import csv
import json
from pathlib import Path
from typing import Dict, Iterable, List


class PaperTradeStorage:
    def __init__(self, path: Path = Path("data") / "paper_trading" / "trades.jsonl"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.events_path = self.path.with_name("events.jsonl")
        self.context_path = self.path.with_name("decision_context.jsonl")
        self.learning_path = self.path.with_name("learning_records.jsonl")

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

    def load_latest(self) -> List[Dict]:
        """Return one durable state record per trade id."""
        latest = {}
        for record in self.load():
            trade_id = record.get("id")
            if trade_id is not None:
                latest[trade_id] = record
        return list(latest.values())

    def save_event(self, event: Dict) -> None:
        with self.events_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True) + "\n")

    def load_events(self) -> List[Dict]:
        if not self.events_path.exists():
            return []
        with self.events_path.open(encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]

    def save_context(self, context: Dict) -> None:
        with self.context_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(context, sort_keys=True) + "\n")

    def load_context(self) -> List[Dict]:
        if not self.context_path.exists():
            return []
        with self.context_path.open(encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]

    def save_learning_record(self, record: Dict) -> None:
        """Append an immutable decision/outcome record for side-by-side research."""
        with self.learning_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")

    def load_learning_records(self) -> List[Dict]:
        if not self.learning_path.exists():
            return []
        with self.learning_path.open(encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]

    def export_csv(self, destination: Path, records: Iterable[Dict] = None) -> Path:
        rows = list(self.load_latest() if records is None else records)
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
