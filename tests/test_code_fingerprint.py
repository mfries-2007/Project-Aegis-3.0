"""Tests for core/code_fingerprint.py — the stale-baseline detector.

This module exists because a commit hash was not enough. The 2026-10-02
BTC swing export (n=41, PF 1.2124) carried a perfectly valid HEAD while
five separate changes landed inside its window; the verdict written
against it needed a written "mixed-code baseline" caveat because the
export could not answer the question itself.

So the behaviour under test is narrow and specific: two exports from the
SAME commit but DIFFERENT working trees must be reported as
non-comparable. If that case returns "comparable", every number in the
repo inherits the ambiguity this was built to remove.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import code_fingerprint as cf  # noqa: E402


class TestFingerprint:
    def test_has_the_fields_an_export_needs(self):
        fp = cf.code_fingerprint()
        for key in (
            "revision", "revision_short", "dirty",
            "source_hash", "packages", "fingerprint",
        ):
            assert key in fp, f"export would be missing {key}"

    def test_source_hash_counts_real_files(self):
        fp = cf.code_fingerprint()
        assert fp["source_hash"], "no source hash — the whole point is lost"
        count = int(fp["source_hash"].split(":")[0])
        assert count > 50, f"only {count} files hashed; too few to be real"

    def test_hash_is_stable_within_a_process(self):
        first = cf.code_fingerprint()
        second = cf.code_fingerprint()
        assert first["source_hash"] == second["source_hash"]
        # A returned copy, so a caller cannot mutate the cache.
        first["source_hash"] = "tampered"
        assert cf.code_fingerprint()["source_hash"] != "tampered"

    def test_cache_can_be_reset(self):
        cf.reset_cache()
        assert cf.code_fingerprint()["source_hash"]


class TestExclusions:
    def test_tests_and_docs_do_not_change_the_hash(self):
        """Editing a test is not a behaviour change.

        Including tests would mean every new test invalidates the
        baseline, and the fingerprint's warnings would decay into noise.
        """
        cf.reset_cache()
        before = cf.code_fingerprint()["source_hash"]
        excluded = [p for p in cf._source_files()
                    if "tests" in p.parts or "tools" in p.parts]
        assert not excluded, (
            f"{len(excluded)} test/tool files are being hashed; "
            f"baseline invalidates on every test edit"
        )
        assert before

    def test_pycache_is_excluded(self):
        for path in cf._source_files():
            assert "__pycache__" not in path.parts, path


class TestComparison:
    """The case that motivated the module."""

    def _fp(self, **overrides):
        base = {
            "revision": "a" * 40,
            "revision_short": "aaaaaaaa",
            "dirty": True,
            "source_hash": "271:11111111111111111111111111111111",
            "packages": list(cf.DECISION_PACKAGES),
            "fingerprint": "aaaaaaaa+dirty@11111111",
        }
        base.update(overrides)
        return base

    def test_same_commit_different_code_is_a_stale_baseline(self):
        a = self._fp()
        b = self._fp(source_hash="271:22222222222222222222222222222222",
                     fingerprint="aaaaaaaa+dirty@22222222")
        assert cf.compare_fingerprints(a, b) == "stale-baseline"

    def test_identical_code_is_comparable(self):
        a = self._fp()
        assert cf.compare_fingerprints(a, dict(a)) == "comparable"

    def test_different_commit_is_not_a_staleness_claim(self):
        a = self._fp()
        b = self._fp(revision="b" * 40, revision_short="bbbbbbbb")
        assert cf.compare_fingerprints(a, b) == "different-commit"

    def test_missing_fingerprint_is_unknown_not_ok(self):
        a = self._fp()
        # An export written before this existed must never be silently
        # treated as comparable with a current one.
        assert cf.compare_fingerprints(a, None) == "unknown"
        assert cf.compare_fingerprints(None, a) == "unknown"
        assert cf.compare_fingerprints(a, {"revision": "x"}) == "unknown"

    def test_describe_says_dirty_and_never_invents_a_hash(self):
        dirty = self._fp()
        assert "DIRTY" in cf.describe(dirty)
        assert "NO FINGERPRINT" in cf.describe(None)


class TestExportIntegration:
    def test_export_carries_the_block(self, tmp_path):
        """The fingerprint must reach the file, not just the module."""
        from backtesting.run_export import save_run_export

        result = {
            "symbol": "BTCUSD",
            "mode": "SWING",
            "summary": {"total_trades": 0},
            "report": {},
            "trade_summaries": [],
        }
        destination = tmp_path / "export.json"
        save_run_export(result, destination=destination, candles=[])
        import json

        export = json.loads(destination.read_text(encoding="utf-8"))
        assert "code_fingerprint" in export, (
            "export has no fingerprint — a stale baseline is still "
            "indistinguishable from a current one"
        )
        assert export["code_fingerprint"]["source_hash"]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")