"""Tests for journal.journal_engine — Phase 9 Decision-Learning Dataset."""

import json
from pathlib import Path

import pytest

from journal.journal_engine import (
    JournalEngine,
    JournalRecord,
    SCHEMA_VERSION,
    validate_record,
    detect_duplicates,
    verify_integrity_chain,
    _compute_content_hash,
)


@pytest.fixture
def journal(tmp_path: Path) -> JournalEngine:
    """Create a JournalEngine with an isolated temp directory."""
    return JournalEngine(path=tmp_path / "test_trades.jsonl")


@pytest.fixture
def sample_record() -> JournalRecord:
    """Minimal valid record."""
    return JournalRecord(
        record_id="trade-001",
        schema_version=SCHEMA_VERSION,
        symbol="BTCUSD",
        timestamp="2026-09-17T12:00:00+00:00",
        strategy="bos_choch",
        confidence=0.85,
        entry_price=65000.0,
        stop_loss=64500.0,
        outcome="win",
    )


@pytest.fixture
def second_record() -> JournalRecord:
    return JournalRecord(
        record_id="trade-002",
        schema_version=SCHEMA_VERSION,
        symbol="ETHUSD",
        timestamp="2026-09-17T13:00:00+00:00",
        strategy="pullback",
        confidence=0.72,
        entry_price=3200.0,
        stop_loss=3150.0,
        outcome="loss",
    )


class TestJournalRecord:
    def test_to_dict_contains_all_fields(self, sample_record: JournalRecord):
        data = sample_record.to_dict()
        assert data["record_id"] == "trade-001"
        assert data["symbol"] == "BTCUSD"
        assert data["schema_version"] == SCHEMA_VERSION
        assert "integrity_hash" in data
        assert "prev_hash" in data

    def test_frozen_dataclass(self, sample_record: JournalRecord):
        with pytest.raises(AttributeError):
            sample_record.symbol = "ETHUSD"  # type: ignore[misc]


class TestValidateRecord:
    def test_valid_record_no_errors(self, sample_record: JournalRecord):
        errors = validate_record(sample_record.to_dict())
        assert errors == []

    def test_missing_required_field(self):
        data = {"schema_version": SCHEMA_VERSION, "symbol": "BTC"}
        errors = validate_record(data)
        assert any("record_id" in e for e in errors)
        assert any("timestamp" in e for e in errors)

    def test_wrong_schema_version(self):
        data = {
            "record_id": "x",
            "schema_version": "0.0.1",
            "symbol": "BTC",
            "timestamp": "2026-01-01T00:00:00+00:00",
        }
        errors = validate_record(data)
        assert any("Schema version mismatch" in e for e in errors)

    def test_invalid_timestamp(self):
        data = {
            "record_id": "x",
            "schema_version": SCHEMA_VERSION,
            "symbol": "BTC",
            "timestamp": "not-a-date",
        }
        errors = validate_record(data)
        assert any("Invalid ISO timestamp" in e for e in errors)

    def test_unknown_fields_flagged(self):
        data = {
            "record_id": "x",
            "schema_version": SCHEMA_VERSION,
            "symbol": "BTC",
            "timestamp": "2026-01-01T00:00:00+00:00",
            "bogus_field": True,
        }
        errors = validate_record(data)
        assert any("Unknown fields" in e for e in errors)


class TestComputeContentHash:
    def test_deterministic(self):
        data = {"a": 1, "b": "two"}
        h1 = _compute_content_hash(data)
        h2 = _compute_content_hash(data)
        assert h1 == h2

    def test_excludes_integrity_fields(self):
        data = {"a": 1, "integrity_hash": "abc", "prev_hash": "def"}
        h1 = _compute_content_hash(data)
        data_clean = {"a": 1}
        h2 = _compute_content_hash(data_clean)
        assert h1 == h2

    def test_different_content_different_hash(self):
        h1 = _compute_content_hash({"a": 1})
        h2 = _compute_content_hash({"a": 2})
        assert h1 != h2


class TestDetectDuplicates:
    def test_no_duplicates(self):
        records = [{"record_id": "a"}, {"record_id": "b"}]
        assert detect_duplicates(records) == []

    def test_detects_duplicate_ids(self):
        records = [{"record_id": "a"}, {"record_id": "b"}, {"record_id": "a"}]
        dupes = detect_duplicates(records)
        assert "a" in dupes
        assert "b" not in dupes

    def test_empty_records(self):
        assert detect_duplicates([]) == []


class TestVerifyIntegrityChain:
    def test_valid_chain(self, journal: JournalEngine, sample_record, second_record):
        journal.append(sample_record)
        journal.append(second_record)
        errors = verify_integrity_chain(journal.load_all())
        assert errors == []

    def test_tampered_record_detected(self, journal: JournalEngine, sample_record):
        journal.append(sample_record)
        records = journal.load_all()
        records[0]["confidence"] = 999.0
        errors = verify_integrity_chain(records)
        assert any("content hash mismatch" in e for e in errors)

    def test_broken_prev_hash(self, journal: JournalEngine, sample_record, second_record):
        journal.append(sample_record)
        journal.append(second_record)
        records = journal.load_all()
        records[1]["prev_hash"] = "tampered"
        errors = verify_integrity_chain(records)
        assert any("prev_hash mismatch" in e for e in errors)


class TestJournalEngineAppend:
    def test_append_creates_file(self, journal: JournalEngine, sample_record):
        journal.append(sample_record)
        assert journal.path.exists()

    def test_append_returns_persisted_dict(self, journal: JournalEngine, sample_record):
        result = journal.append(sample_record)
        assert result["record_id"] == "trade-001"
        assert result["integrity_hash"] != ""
        assert result["prev_hash"] == ""
        assert result["schema_version"] == SCHEMA_VERSION

    def test_append_chain_links(self, journal: JournalEngine, sample_record, second_record):
        r1 = journal.append(sample_record)
        r2 = journal.append(second_record)
        assert r2["prev_hash"] == r1["integrity_hash"]

    def test_append_auto_timestamp(self, journal: JournalEngine):
        rec = JournalRecord(
            record_id="auto-ts",
            schema_version=SCHEMA_VERSION,
            symbol="BTCUSD",
            timestamp="",
        )
        result = journal.append(rec)
        assert result["timestamp"] != ""

    def test_append_rejects_invalid(self, journal: JournalEngine):
        rec = JournalRecord(
            record_id="",
            schema_version="wrong",
            symbol="",
            timestamp="bad",
        )
        with pytest.raises(ValueError, match="validation failed"):
            journal.append(rec)

    def test_append_many(self, journal: JournalEngine, sample_record, second_record):
        results = journal.append_many([sample_record, second_record])
        assert len(results) == 2
        assert journal.count() == 2


class TestJournalEngineLoad:
    def test_load_empty(self, journal: JournalEngine):
        assert journal.load_all() == []

    def test_load_all(self, journal: JournalEngine, sample_record, second_record):
        journal.append(sample_record)
        journal.append(second_record)
        records = journal.load_all()
        assert len(records) == 2

    def test_load_by_symbol(self, journal: JournalEngine, sample_record, second_record):
        journal.append(sample_record)
        journal.append(second_record)
        btc = journal.load_by_symbol("BTCUSD")
        assert len(btc) == 1
        assert btc[0]["symbol"] == "BTCUSD"

    def test_load_by_strategy(self, journal: JournalEngine, sample_record, second_record):
        journal.append(sample_record)
        journal.append(second_record)
        bos = journal.load_by_strategy("bos_choch")
        assert len(bos) == 1

    def test_load_by_outcome(self, journal: JournalEngine, sample_record, second_record):
        journal.append(sample_record)
        journal.append(second_record)
        wins = journal.load_by_outcome("win")
        assert len(wins) == 1
        assert wins[0]["outcome"] == "win"

    def test_load_closed_trades(self, journal: JournalEngine, sample_record):
        journal.append(sample_record)
        closed = journal.load_closed_trades()
        assert len(closed) == 0  # exit_price defaults to 0.0

    def test_load_closed_with_exit(self, journal: JournalEngine):
        rec = JournalRecord(
            record_id="closed-1",
            schema_version=SCHEMA_VERSION,
            symbol="BTCUSD",
            timestamp="2026-09-17T12:00:00+00:00",
            exit_price=66000.0,
        )
        journal.append(rec)
        assert len(journal.load_closed_trades()) == 1


class TestJournalEngineIntegrity:
    def test_get_duplicates_empty(self, journal: JournalEngine):
        assert journal.get_duplicates() == []

    def test_verify_chain_clean(self, journal: JournalEngine, sample_record):
        journal.append(sample_record)
        assert journal.verify_chain() == []

    def test_count(self, journal: JournalEngine, sample_record, second_record):
        assert journal.count() == 0
        journal.append(sample_record)
        assert journal.count() == 1
        journal.append(second_record)
        assert journal.count() == 2


class TestJournalEngineExport:
    def test_export_json(self, journal: JournalEngine, sample_record, tmp_path: Path):
        journal.append(sample_record)
        dest = tmp_path / "export.json"
        result = journal.export_json(dest)
        assert result.exists()
        data = json.loads(result.read_text(encoding="utf-8"))
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["record_id"] == "trade-001"


class TestMigrationCheck:
    def test_migration_check_empty(self, journal: JournalEngine):
        info = journal.migration_check()
        assert info["total_records"] == 0
        assert info["needs_migration"] is False

    def test_migration_check_current(self, journal: JournalEngine, sample_record):
        journal.append(sample_record)
        info = journal.migration_check()
        assert info["total_records"] == 1
        assert info["current_schema"] == SCHEMA_VERSION
        assert info["needs_migration"] is False


class TestPersistenceDurability:
    def test_reload_from_disk(self, tmp_path: Path, sample_record):
        path = tmp_path / "durability.jsonl"
        engine1 = JournalEngine(path=path)
        engine1.append(sample_record)

        engine2 = JournalEngine(path=path)
        assert engine2.count() == 1
        records = engine2.load_all()
        assert records[0]["record_id"] == "trade-001"
        assert engine2.verify_chain() == []

    def test_append_after_reload_chains(self, tmp_path: Path, sample_record, second_record):
        path = tmp_path / "chain.jsonl"
        engine1 = JournalEngine(path=path)
        r1 = engine1.append(sample_record)

        engine2 = JournalEngine(path=path)
        r2 = engine2.append(second_record)
        assert r2["prev_hash"] == r1["integrity_hash"]
        assert engine2.verify_chain() == []
