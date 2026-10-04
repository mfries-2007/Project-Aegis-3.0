"""Durable decision-learning dataset journal engine.

Provides append-only JSONL persistence for complete trade lifecycle records
with schema validation, dataset versioning, duplicate detection, hash-chain
integrity verification, and read-only querying. Research operations never
modify thresholds, risk rules, or live decisions.
"""

import hashlib
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from core.paths import JOURNAL_DIR

SCHEMA_VERSION = "1.0.0"

REQUIRED_FIELDS: frozenset[str] = frozenset({
    "record_id",
    "schema_version",
    "symbol",
    "timestamp",
})

TRADE_LIFECYCLE_FIELDS: frozenset[str] = frozenset({
    "record_id",
    "schema_version",
    "symbol",
    "timeframe",
    "timestamp",
    "market_snapshot",
    "candles_summary",
    "indicators",
    "orderbook_summary",
    "volatility",
    "market_regime",
    "market_structure",
    "strategy",
    "setup",
    "recommendation",
    "signal",
    "confidence",
    "reasons",
    "risk_score",
    "risk_breakdown",
    "entry_price",
    "stop_loss",
    "take_profit_targets",
    "leverage",
    "lifecycle_events",
    "exit_price",
    "exit_reason",
    "realized_pnl",
    "fees",
    "slippage",
    "duration_seconds",
    "drawdown_context",
    "session",
    "trade_quality",
    "outcome",
    "source_label",
    "integrity_hash",
    "prev_hash",
})


@dataclass(frozen=True)
class JournalRecord:
    """Immutable trade lifecycle record."""

    record_id: str
    schema_version: str
    symbol: str
    timestamp: str
    timeframe: str = ""
    market_snapshot: Dict[str, Any] = field(default_factory=dict)
    candles_summary: Dict[str, Any] = field(default_factory=dict)
    indicators: Dict[str, Any] = field(default_factory=dict)
    orderbook_summary: Dict[str, Any] = field(default_factory=dict)
    volatility: Dict[str, Any] = field(default_factory=dict)
    market_regime: str = ""
    market_structure: Dict[str, Any] = field(default_factory=dict)
    strategy: str = ""
    setup: str = ""
    recommendation: str = ""
    signal: str = ""
    confidence: float = 0.0
    reasons: List[str] = field(default_factory=list)
    risk_score: float = 0.0
    risk_breakdown: Dict[str, Any] = field(default_factory=dict)
    entry_price: float = 0.0
    stop_loss: float = 0.0
    take_profit_targets: List[float] = field(default_factory=list)
    leverage: float = 1.0
    lifecycle_events: List[Dict[str, Any]] = field(default_factory=list)
    exit_price: float = 0.0
    exit_reason: str = ""
    realized_pnl: float = 0.0
    fees: float = 0.0
    slippage: float = 0.0
    duration_seconds: float = 0.0
    drawdown_context: Dict[str, Any] = field(default_factory=dict)
    session: str = ""
    trade_quality: Dict[str, Any] = field(default_factory=dict)
    outcome: str = ""
    source_label: str = ""
    integrity_hash: str = ""
    prev_hash: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _compute_content_hash(data: Dict[str, Any]) -> str:
    """SHA-256 of canonical JSON excluding integrity fields."""
    excluded = {"integrity_hash", "prev_hash"}
    filtered = {k: v for k, v in sorted(data.items()) if k not in excluded}
    canonical = json.dumps(filtered, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_record(data: Dict[str, Any]) -> List[str]:
    """Return list of validation errors. Empty list means valid."""
    errors: List[str] = []
    for req in REQUIRED_FIELDS:
        if req not in data or data[req] is None:
            errors.append(f"Missing required field: {req}")
    version = data.get("schema_version", "")
    if version and version != SCHEMA_VERSION:
        errors.append(
            f"Schema version mismatch: expected {SCHEMA_VERSION}, got {version}"
        )
    ts = data.get("timestamp", "")
    if ts:
        try:
            datetime.fromisoformat(ts)
        except (ValueError, TypeError):
            errors.append(f"Invalid ISO timestamp: {ts}")
    unknown = set(data.keys()) - TRADE_LIFECYCLE_FIELDS
    if unknown:
        errors.append(f"Unknown fields: {', '.join(sorted(unknown))}")
    return errors


def detect_duplicates(records: Sequence[Dict[str, Any]]) -> List[str]:
    """Return record_ids that appear more than once."""
    seen: Dict[str, int] = {}
    for rec in records:
        rid = rec.get("record_id", "")
        if rid:
            seen[rid] = seen.get(rid, 0) + 1
    return [rid for rid, count in seen.items() if count > 1]


def verify_integrity_chain(records: Sequence[Dict[str, Any]]) -> List[str]:
    """Verify hash chain. Returns list of error descriptions."""
    errors: List[str] = []
    prev_hash = ""
    for i, rec in enumerate(records):
        rid = rec.get("record_id", f"index_{i}")
        stored_hash = rec.get("integrity_hash", "")
        stored_prev = rec.get("prev_hash", "")
        if stored_prev != prev_hash:
            errors.append(
                f"Record {rid}: prev_hash mismatch "
                f"(expected {prev_hash[:16]}..., got {stored_prev[:16]}...)"
            )
        computed = _compute_content_hash(rec)
        if stored_hash and stored_hash != computed:
            errors.append(
                f"Record {rid}: content hash mismatch (tampered or corrupt)"
            )
        prev_hash = stored_hash if stored_hash else computed
    return errors


class JournalEngine:
    """Append-only journal for durable decision-learning records.

    All writes go to ``data/journal/trades.jsonl``. The engine maintains
    a running hash chain for tamper detection. Reads are always from disk
    to guarantee durability. No GUI interaction.
    """

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else JOURNAL_DIR / "trades.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._last_hash = self._load_last_hash()

    def _load_last_hash(self) -> str:
        """Read the last record's integrity_hash from disk."""
        if not self.path.exists():
            return ""
        lines = self.path.read_text(encoding="utf-8").strip().splitlines()
        if not lines:
            return ""
        try:
            last = json.loads(lines[-1])
            return last.get("integrity_hash", "")
        except (json.JSONDecodeError, IndexError):
            return ""

    def append(self, record: JournalRecord) -> Dict[str, Any]:
        """Validate, hash, and append a record. Returns the persisted dict.

        Raises ValueError if schema validation fails.
        """
        data = record.to_dict()
        data["schema_version"] = SCHEMA_VERSION
        if not data.get("timestamp"):
            data["timestamp"] = _utc_now_iso()

        errors = validate_record(data)
        if errors:
            raise ValueError(f"Record validation failed: {'; '.join(errors)}")

        data["prev_hash"] = self._last_hash
        content_hash = _compute_content_hash(data)
        data["integrity_hash"] = content_hash

        line = json.dumps(data, sort_keys=True) + "\n"
        # Newline-safe append (core.jsonl_append). The hash chain is
        # computed from `data` BEFORE the write, and the guard only ever
        # inserts a newline BETWEEN records — it never alters a record's
        # own bytes — so integrity_hash/prev_hash stay valid. Without it,
        # a writer killed mid-line leaves a fragment and the next append
        # concatenates onto it, producing one corrupt line in a chain
        # that is supposed to be verifiable.
        from core.jsonl_append import append_jsonl

        append_jsonl(data, self.path)

        self._last_hash = content_hash
        return data

    def append_many(self, records: Sequence[JournalRecord]) -> List[Dict[str, Any]]:
        """Append multiple records atomically per-record."""
        results: List[Dict[str, Any]] = []
        for rec in records:
            results.append(self.append(rec))
        return results

    def load_all(self) -> List[Dict[str, Any]]:
        """Load all records from disk."""
        if not self.path.exists():
            return []
        records: List[Dict[str, Any]] = []
        with self.path.open(encoding="utf-8") as stream:
            for line in stream:
                stripped = line.strip()
                if stripped:
                    records.append(json.loads(stripped))
        return records

    def load_by_symbol(self, symbol: str) -> List[Dict[str, Any]]:
        """Filter records by symbol."""
        return [r for r in self.load_all() if r.get("symbol") == symbol]

    def load_by_strategy(self, strategy: str) -> List[Dict[str, Any]]:
        """Filter records by strategy name."""
        return [r for r in self.load_all() if r.get("strategy") == strategy]

    def load_by_outcome(self, outcome: str) -> List[Dict[str, Any]]:
        """Filter records by outcome (win/loss/breakeven)."""
        return [r for r in self.load_all() if r.get("outcome") == outcome]

    def load_closed_trades(self) -> List[Dict[str, Any]]:
        """Return only records that have an exit_price > 0."""
        return [
            r for r in self.load_all()
            if r.get("exit_price", 0) > 0
        ]

    def get_duplicates(self) -> List[str]:
        """Return record_ids appearing more than once."""
        return detect_duplicates(self.load_all())

    def verify_chain(self) -> List[str]:
        """Verify full integrity chain. Returns error list (empty = valid)."""
        return verify_integrity_chain(self.load_all())

    def count(self) -> int:
        """Total record count on disk."""
        return len(self.load_all())

    def export_json(self, destination: Path) -> Path:
        """Export all records as a JSON array."""
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        records = self.load_all()
        dest.write_text(
            json.dumps(records, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return dest

    def migration_check(self) -> Dict[str, Any]:
        """Report schema versions present in the journal."""
        versions: Dict[str, int] = {}
        for rec in self.load_all():
            v = rec.get("schema_version", "unknown")
            versions[v] = versions.get(v, 0) + 1
        return {
            "total_records": sum(versions.values()),
            "versions": versions,
            "current_schema": SCHEMA_VERSION,
            "needs_migration": any(v != SCHEMA_VERSION for v in versions),
        }