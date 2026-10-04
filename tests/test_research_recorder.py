"""Tests for incremental checkpointing in ResearchRecorder.

WHY THIS EXISTS
---------------
Two full corpus cells were lost to a run being killed: every candidate
was buffered in memory and flushed only by the final `write()`, so a
scan that died at 80% left nothing on disk. At ~40 minutes a cell on a
contended laptop that is not a rare accident.

The property that makes this SAFE rather than merely durable is that
checkpointing changes WHEN rows are written and nothing else. A
checkpointed row must be byte-identical to the row the single final
write would have produced, because `label()` reads only candles at or
after the candidate's own bar -- so labelling early uses no
information the final label would not have had. Every test below that
matters is really testing that equality.
"""

import json
import os

import pytest

from backtesting.research_recorder import ResearchRecorder

BASE_T = 1_700_000_000


def _candles(n=400, start=BASE_T, step=60):
    """A flat-then-rising series so labels resolve quickly and surely."""
    out = []
    price = 100.0
    for i in range(n):
        if i > n // 2:
            price += 0.5
        out.append({
            "time": start + i * step,
            "open": price, "high": price + 0.2,
            "low": price - 0.2, "close": price + 0.1,
        })
    return out


def _capture(rec, i, side="BUY", price=100.0):
    """One well-formed candidate: 1% stop, 2% target, so it can label."""
    rec.capture(
        symbol="BTCUSD", trade_mode="SWING", price=price, side=side,
        strategy="Test Strat", confidence=70,
        structural_sl=price * 0.99, structural_tp=price * 1.02,
        stop_fraction=0.01, tp_fraction=0.02,
        fee_wall_ok=True, tp_floor_ok=True, structural_ok=True,
        time=BASE_T + i * 60,
    )


def _read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


class TestDurability:
    def test_a_killed_run_keeps_what_it_captured(self, tmp_path):
        """The whole point: progress survives the process dying."""
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path,
                               checkpoint_every=10)
        for i in range(35):
            _capture(rec, i)

        # No write() call. This is what a killed run looks like.
        on_disk = _read(path)
        assert len(on_disk) == 30, "candidates captured before the kill"
        assert not os.path.exists(path) or len(on_disk) > 0

    def test_checkpoint_happens_without_the_caller_asking(self, tmp_path):
        """capture() checkpoints on its own.

        The cells that were lost were runs that were killed, not runs
        that forgot to flush, so the mechanism cannot depend on a
        caller remembering.
        """
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path,
                               checkpoint_every=5)
        for i in range(12):
            _capture(rec, i)
        assert len(_read(path)) == 10

    def test_explicit_checkpoint_flushes_below_the_threshold(self, tmp_path):
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path,
                               checkpoint_every=1000)
        for i in range(3):
            _capture(rec, i)
        assert _read(path) == []
        assert rec.checkpoint(force=True) == 3
        assert len(_read(path)) == 3


class TestOutputIsUnchanged:
    """Durability must cost nothing in what gets written."""

    def test_checkpointed_output_is_identical_to_a_single_write(self, tmp_path):
        candles = _candles()
        plain = str(tmp_path / "plain.jsonl")
        chunked = str(tmp_path / "chunked.jsonl")

        a = ResearchRecorder(candles, out_path=plain, checkpoint_every=0)
        for i in range(60):
            _capture(a, i)
        a.write()

        b = ResearchRecorder(candles, out_path=chunked, checkpoint_every=7)
        for i in range(60):
            _capture(b, i)
        b.write()

        assert _read(chunked) == _read(plain)

    def test_final_write_appends_only_the_tail(self, tmp_path):
        """The final write must not duplicate what was checkpointed."""
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path,
                               checkpoint_every=10)
        for i in range(25):
            _capture(rec, i)
        assert len(_read(path)) == 20
        rec.write()
        rows = _read(path)
        assert len(rows) == 25
        assert len({r["time"] for r in rows}) == 25, "no duplicated rows"

    def test_rows_are_not_duplicated_across_many_checkpoints(self, tmp_path):
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path, checkpoint_every=3)
        for i in range(40):
            _capture(rec, i)
        rec.write()
        rows = _read(path)
        assert len(rows) == 40
        assert len({r["time"] for r in rows}) == 40

    def test_persisted_rows_are_a_prefix_of_collect(self, tmp_path):
        """The invariant that makes write()'s tail-append correct."""
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path, checkpoint_every=9)
        for i in range(30):
            _capture(rec, i)
        persisted = _read(path)
        everything = rec.collect()
        assert persisted == everything[:len(persisted)]


class TestNoRegression:
    def test_write_without_checkpointing_still_works(self, tmp_path):
        """Existing callers pass rows= explicitly and must be unaffected."""
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path, checkpoint_every=0)
        for i in range(12):
            _capture(rec, i)
        rows = rec.collect()
        rec.write(rows)
        assert len(_read(path)) == 12

    def test_empty_run_writes_an_empty_file_not_a_crash(self, tmp_path):
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path)
        assert rec.checkpoint(force=True) == 0
        rec.write()
        assert _read(path) == []

    def test_checkpoint_on_a_clean_recorder_is_a_noop(self, tmp_path):
        rec = ResearchRecorder(_candles(),
                               out_path=str(tmp_path / "c.jsonl"))
        assert rec.checkpoint() == 0
        assert rec.checkpoint(force=True) == 0

    def test_append_mode_preserves_previous_content(self, tmp_path):
        path = str(tmp_path / "corpus.jsonl")
        first = ResearchRecorder(_candles(), out_path=path,
                                 checkpoint_every=0)
        for i in range(5):
            _capture(first, i)
        first.write()

        second = ResearchRecorder(_candles(), out_path=path, append=True,
                                  checkpoint_every=2)
        for i in range(5, 10):
            _capture(second, i)
        second.write()

        rows = _read(path)
        assert len(rows) == 10
        assert len({r["time"] for r in rows}) == 10

    def test_report_still_works_after_checkpointing(self, tmp_path):
        path = str(tmp_path / "corpus.jsonl")
        rec = ResearchRecorder(_candles(), out_path=path,
                               checkpoint_every=4)
        for i in range(20):
            _capture(rec, i)
        report = rec.report()
        assert report["candidates"] == 20
        assert report["targets"] + report["stops"] + report["unresolved"] == 20
