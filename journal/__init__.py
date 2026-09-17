"""Journal module — durable decision-learning dataset persistence."""

from journal.journal_engine import (
    JournalEngine,
    JournalRecord,
    SCHEMA_VERSION,
    validate_record,
    detect_duplicates,
    verify_integrity_chain,
)

__all__ = [
    "JournalEngine",
    "JournalRecord",
    "SCHEMA_VERSION",
    "validate_record",
    "detect_duplicates",
    "verify_integrity_chain",
]
