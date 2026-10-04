"""Tests for tools/audit_purge.py — audit-journal test-row classification.

The rule this file enforces is deliberately narrow, because the obvious
implementation is destructive: a +/-90 s time window around the test
anchors would capture 87% of the journal (3,098 of 3,553 rows measured
on 2026-10-02), taking real production rows with it. So classification
is on EXPLICIT field signatures only.

The tests below therefore check two opposite failure modes, and both
matter:
  - a fixture with no obvious marker must NOT be classified, and
  - a production-looking row must NEVER be classified, however similar
    its magnitude/timing is to a test run.
The second is the one that would quietly destroy evidence.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.audit_purge import read_rows, scan, signatures  # noqa: E402


class TestSignatures:
    def test_detects_the_arming_anchor(self):
        assert "reason=test" in signatures({"reason": "test"})

    def test_detects_testnet_environment(self):
        assert "env=testnet" in signatures({"env": "testnet"})

    def test_detects_rehearsal_component(self):
        assert "component=rehearsal" in signatures({"component": "rehearsal"})

    def test_detects_rehearsal_order_id(self):
        row = {"client_order_id": "AEGIS-REARSE-20260918T131947Z-b90db7b8"}
        assert "rehearse_order_id" in signatures(row)

    def test_combined_signatures_are_all_reported(self):
        row = {"reason": "test", "env": "testnet", "component": "rehearsal"}
        assert len(signatures(row)) == 3


class TestProductionRowsAreNeverFlagged:
    """The failure mode that would destroy evidence."""

    def test_ordinary_risk_approval_is_not_a_test(self):
        row = {
            "at": "2026-09-18T12:04:09+00:00",
            "event": "RISK_APPROVED",
            "symbol": "BTCUSD",
            "candidate_notional": 78.0,
            "gate": "all",
        }
        assert signatures(row) == []

    def test_app_arm_with_a_real_reason_is_not_a_test(self):
        row = {
            "at": "2026-10-02T14:50:45+00:00",
            "component": "app",
            "event": "ARMED",
            "reason": "toolbar toggle",
        }
        assert signatures(row) == []

    def test_scheduled_autostart_is_not_a_test(self):
        row = {"component": "app", "event": "ARMED", "reason": "scheduled autostart"}
        assert signatures(row) == []

    def test_live_env_is_not_testnet(self):
        assert signatures({"env": "live"}) == []

    def test_similar_magnitude_does_not_flag(self):
        """A big notional beside a fixture must not inherit its verdict."""
        assert signatures({"candidate_notional": 99999.0, "symbol": "BTCUSD"}) == []


class TestScanAndRoundTrip:
    def _write(self, path, rows):
        path.write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows),
            encoding="utf-8",
        )

    def test_scan_partitions_rows_without_losing_any(self, tmp_path):
        rows = [
            {"event": "ARMED", "reason": "test"},
            {"event": "ARMED", "reason": "toolbar toggle"},
            {"event": "RISK_APPROVED", "symbol": "BTCUSD"},
            {"event": "PLACED", "env": "testnet"},
        ]
        path = tmp_path / "audit.jsonl"
        self._write(path, rows)
        result = scan(path)
        assert result["total"] == 4
        assert len(result["contaminated"]) == 2
        assert len(result["clean"]) == 2

    def test_malformed_lines_are_preserved_not_dropped(self, tmp_path):
        path = tmp_path / "audit.jsonl"
        path.write_text(
            '{"event": "ARMED", "reason": "test"}\n'
            "this is not json\n"
            '{"event": "ARMED", "reason": "real"}\n',
            encoding="utf-8",
        )
        result = scan(path)
        assert result["malformed"] == [2]
        # Still counted, never silently discarded.
        assert result["total"] == 3

    def test_empty_file_scans_clean(self, tmp_path):
        path = tmp_path / "audit.jsonl"
        path.write_text("", encoding="utf-8")
        result = scan(path)
        assert result["total"] == 0
        assert result["contaminated"] == []


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")