"""
Execution event journal — hash-chained record of every execution-layer
event (readiness Step 6: "logs every attempt, fill, rejection").

Deliberately separate from the trade-lifecycle JournalEngine: its
schema is strict v1.0.0 trade records, while these are order-flow
events (attempts, sends, rejections, cancels, gate refusals, deadman
lifecycle). Same tamper-evidence idea, different schema: each line
carries prev_hash + integrity_hash over the sorted JSON content, so
any deletion or edit breaks the chain detectably.

Never raises into the order path: a journaling failure prints and
continues (mirroring the paper-trading journal bridge policy).
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

EVENTS_PATH = DATA_DIR / "execution" / "events.jsonl"

_GENESIS = ""


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _content_hash(event: dict) -> str:
    payload = {k: v for k, v in event.items() if k != "integrity_hash"}
    canonical = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_last_hash(path: Path = None) -> str:
    """Last record's integrity_hash; '' when the file is absent/empty."""
    path = path or EVENTS_PATH
    try:
        if not path.exists():
            return _GENESIS
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        if not lines:
            return _GENESIS
        return json.loads(lines[-1]).get("integrity_hash", _GENESIS)
    except (OSError, json.JSONDecodeError):
        return _GENESIS


def append_event(kind: str, payload: dict = None, path: Path = None) -> dict:
    """
    Append one audited event. Returns the persisted record; on I/O
    failure returns {"persisted": False, ...} instead of raising.
    """
    record = {
        "kind": str(kind),
        "at": _now_iso(),
        **(payload or {}),
    }
    record["prev_hash"] = load_last_hash(path)
    record["integrity_hash"] = _content_hash(record)
    try:
        path = path or EVENTS_PATH
        from core.jsonl_append import append_jsonl

        # append_jsonl swallows I/O errors and returns False, so the
        # RETURN VALUE is the signal — ignoring it would mark a lost
        # audit event as persisted (pinned by
        # tests/test_event_journal.py::test_append_failure_never_raises).
        if append_jsonl(record, path):
            record["persisted"] = True
        else:
            record["persisted"] = False
            record["persist_error"] = "append failed (see core.jsonl_append)"
            print("[EXECUTION JOURNAL] append failed: unwritable target")
    except OSError as error:
        record["persisted"] = False
        record["persist_error"] = str(error)
        print(f"[EXECUTION JOURNAL] append failed: {error}")
    return record


def verify_chain(path: Path = None) -> dict:
    """
    Integrity check: recompute every hash and the links. Returns
    {"events": n, "ok": bool, "first_break": index|None}.
    """
    path = path or EVENTS_PATH
    result = {"events": 0, "ok": True, "first_break": None}
    try:
        if not path.exists():
            return result
        prev = _GENESIS
        with open(path, encoding="utf-8") as handle:
            for index, line in enumerate(handle):
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    result["ok"] = False
                    result["first_break"] = index
                    return result
                stored_prev = record.get("prev_hash")
                stored_hash = record.pop("integrity_hash", None)
                if stored_prev != prev or _content_hash(record) != stored_hash:
                    result["ok"] = False
                    result["first_break"] = index
                    return result
                prev = stored_hash
                result["events"] += 1
        return result
    except OSError as error:
        return {"events": 0, "ok": False, "first_break": None,
                "error": str(error)}
