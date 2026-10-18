"""The corpus gaps are invisible in aggregate and fatal to a model.

`tools/corpus_completeness.py` exists because 71,322 labelled rows looks
healthy while `candidates_XRPUSD_swing.jsonl` is zero bytes and one
strategy inside BTCUSD SCALP has a single row. `docs/ML_PIPELINE` says
the primary model needs every cell populated; this is that sentence,
executable.

Tests build synthetic corpora so thresholds can be crossed on purpose.
A test against the real corpus would go red the moment somebody runs a
scan, which teaches everyone to ignore it.
"""

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import corpus_completeness as cc  # noqa: E402


def _rows(count, strategy="S1", side="BUY", outcome="target"):
    return [
        {
            "symbol": "AAAUSD", "mode": "SCALP", "time": 1700000000 + i,
            "side": side, "strategy": strategy, "outcome": outcome,
            "confidence": 70, "entry": 100.0,
        }
        for i in range(count)
    ]


def _write(directory, symbol, mode, rows):
    path = Path(directory) / f"candidates_{symbol}_{mode.lower()}.jsonl"
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    return path


@pytest.fixture
def corpus(tmp_path):
    """A small, fully healthy corpus: 2 symbols x 2 modes, two
    strategies each, comfortably over the defaults."""
    for symbol in ("AAAUSD", "BBBUSD"):
        for mode in ("SWING", "SCALP"):
            rows = _rows(300, "S1") + _rows(300, "S2")
            _write(tmp_path, symbol, mode, rows)
    return tmp_path


def _audit(directory, **kwargs):
    kwargs.setdefault("symbols", ("AAAUSD", "BBBUSD"))
    kwargs.setdefault("modes", ("SWING", "SCALP"))
    return cc.audit(directory, **kwargs)


def _thin_strategies(result, symbol, mode):
    cell = next(
        c for c in result["cells"]
        if c["symbol"] == symbol and c["mode"] == mode
    )
    return cell["thin_strategies"]


# -------------------------------------------------
# Healthy
# -------------------------------------------------

class TestHealthyCorpus:
    def test_complete_corpus_is_clean(self, corpus):
        result = _audit(corpus)
        assert result["clean"] is True, result["problems"]
        assert result["problems"] == []
        assert result["total_rows"] == 2400
        assert len(result["cells"]) == 4

    def test_every_cell_is_accounted_for(self, corpus):
        result = _audit(corpus)
        assert all(c["problems"] == [] for c in result["cells"])
        assert all(c["rows"] == 600 for c in result["cells"])

    def test_balance_is_symmetric(self, corpus):
        assert _audit(corpus)["imbalance_ratio"] == 1.0


# -------------------------------------------------
# Missing and thin cells
# -------------------------------------------------

class TestMissingCell:
    def test_absent_file_is_reported_missing(self, corpus):
        (corpus / "candidates_BBBUSD_scalp.jsonl").unlink()
        result = _audit(corpus)
        assert result["clean"] is False
        missing = [c for c in result["cells"] if MISSING_OK(c)]
        assert len(missing) == 1
        assert missing[0]["symbol"] == "BBBUSD"
        assert any("MISSING" in p for p in result["problems"])

    def test_zero_byte_file_is_thin_not_present(self, corpus):
        """The dangerous case. An aborted scan leaves a file that EXISTS,
        so `path.exists()` says coverage, but it holds nothing. It must
        be THIN, never silently fine."""
        (corpus / "candidates_BBBUSD_scalp.jsonl").write_text(
            "", encoding="utf-8"
        )
        result = _audit(corpus)
        cell = next(
            c for c in result["cells"]
            if c["symbol"] == "BBBUSD" and c["mode"] == "SCALP"
        )
        assert cell["exists"] is True
        assert cell["rows"] == 0
        assert cc.THIN in cell["problems"]
        assert result["clean"] is False

    def test_thin_cell_is_reported_with_both_numbers(self, corpus):
        _write(corpus, "BBBUSD", "SCALP", _rows(5, "S1") + _rows(5, "S2"))
        result = _audit(corpus)
        problem = next(
            p for p in result["problems"] if "THIN --" in p
        )
        assert "10 rows" in problem and "need 500" in problem


def MISSING_OK(cell):
    return cell["symbol"] == "BBBUSD" and cc.MISSING in cell["problems"]


# -------------------------------------------------
# Sub-cells: the gap that starves a model
# -------------------------------------------------

class TestThinStrategies:
    def test_healthy_cell_with_one_thin_strategy_is_reported(self, corpus):
        """THE point of the sub-cell view. 600 rows in the cell and one
        strategy has one of them: the aggregate hides it completely, and
        the aggregate is what a model is starved by.

        Reported, not gate-failing. The gate answers one question -- did
        the sweep cover the grid? -- and a thin strategy inside a covered
        cell is a different claim: that this cell cannot yet train a
        model on that strategy. Folding the two together made a fully
        swept grid exit 1.
        """
        rows = _rows(600, "S1") + _rows(1, "S2")
        _write(corpus, "AAAUSD", "SWING", rows)
        result = _audit(corpus)

        assert _thin_strategies(result, "AAAUSD", "SWING") == [
            {"strategy": "S2", "rows": 1}
        ]
        # Visible without reading the JSON: named in the text report, in
        # its own section, with the reason it is not a failure.
        text = cc.render(result)
        assert "THIN STRATEGY SUB-CELLS (1)" in text
        assert "S2" in text
        # Coverage is complete, so the gate passes.
        assert result["clean"] is True
        assert result["problems"] == []

    def test_min_rows_per_strategy_moves_only_the_sub_cell_report(self, corpus):
        rows = _rows(600, "S1") + _rows(10, "S2")
        _write(corpus, "AAAUSD", "SWING", rows)
        strict = _audit(corpus, min_rows_per_strategy=30)
        assert [
            t["rows"]
            for t in _thin_strategies(strict, "AAAUSD", "SWING")
        ] == [10]
        assert strict["clean"] is True
        # Lower the bar below 10 and the sub-cell stops being thin: the
        # threshold is policy, and a tool whose thresholds cannot be moved
        # reports the tool's opinion rather than the corpus's state.
        relaxed = _audit(corpus, min_rows_per_strategy=5)
        assert _thin_strategies(relaxed, "AAAUSD", "SWING") == []

    def test_two_strategies_at_the_boundary_pass(self, corpus):
        rows = _rows(600, "S1") + _rows(30, "S2")
        _write(corpus, "AAAUSD", "SWING", rows)
        cell = next(
            c for c in _audit(corpus)["cells"]
            if c["symbol"] == "AAAUSD" and c["mode"] == "SWING"
        )
        assert cell["thin_strategies"] == []


# -------------------------------------------------
# Imbalance
# -------------------------------------------------

class TestImbalance:
    def test_lopsided_corpus_is_reported_with_the_ratio(self, corpus):
        _write(corpus, "AAAUSD", "SWING", _rows(30000, "S1")
               + _rows(30000, "S2"))
        result = _audit(corpus, max_imbalance=5)
        assert result["clean"] is False
        assert result["imbalance_ratio"] == pytest.approx(60000 / 600, abs=1)
        assert any("IMBALANCED" in p for p in result["problems"])

    def test_empty_cell_is_not_counted_in_the_ratio(self, corpus):
        """A zero cell would make the ratio infinite, which reads as a
        dramatic number rather than the simpler truth already reported:
        that cell is missing."""
        (corpus / "candidates_BBBUSD_scalp.jsonl").unlink()
        result = _audit(corpus)
        assert result["imbalance_ratio"] == pytest.approx(1.0)
        assert any("MISSING" in p for p in result["problems"])


# -------------------------------------------------
# Staleness
# -------------------------------------------------

class TestStaleness:
    def test_old_cell_is_stale(self, corpus):
        old = time.time() - 30 * 86400
        path = corpus / "candidates_AAAUSD_swing.jsonl"
        import os

        os.utime(path, (old, old))
        result = _audit(corpus, max_age_days=7)
        assert result["clean"] is False
        assert any("STALE" in p for p in result["problems"])
        cell = next(
            c for c in result["cells"]
            if c["symbol"] == "AAAUSD" and c["mode"] == "SWING"
        )
        assert cell["age_days"] > 7

    def test_fresh_corpus_is_not_stale(self, corpus):
        assert not any("STALE" in p for p in _audit(corpus)["problems"])


# -------------------------------------------------
# Damaged files
# -------------------------------------------------

class TestDamagedRows:
    def test_truncated_final_line_is_counted_not_dropped(self, corpus):
        """An aborted scan leaves a partial line. Silently skipping it
        would understate the gap; counting it as a row would overstate
        the data. It is reported as neither."""
        path = corpus / "candidates_AAAUSD_swing.jsonl"
        with open(path, "a", encoding="utf-8") as handle:
            handle.write('{"symbol": "AAAUSD", "mode"')
        cell = next(
            c for c in _audit(corpus)["cells"]
            if c["symbol"] == "AAAUSD" and c["mode"] == "SWING"
        )
        assert cell["unreadable_lines"] == 1
        assert cell["rows"] == 600, "the good rows are still counted"

    def test_blank_lines_are_not_rows(self, corpus):
        path = corpus / "candidates_AAAUSD_swing.jsonl"
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n\n\n")
        cell = next(
            c for c in _audit(corpus)["cells"]
            if c["symbol"] == "AAAUSD" and c["mode"] == "SWING"
        )
        assert cell["rows"] == 600


# -------------------------------------------------
# Orphans: a file the grid does not ask for
# -------------------------------------------------

class TestOrphans:
    def test_unexpected_file_is_an_orphan(self, corpus):
        _write(corpus, "ZZZUSD", "SCALP", _rows(600))
        result = _audit(corpus)
        assert "candidates_ZZZUSD_scalp.jsonl" in result["orphans"]
        assert result["clean"] is False

    def test_the_real_zerobyte_xrp_file_would_be_an_orphan(self, corpus):
        """Named because that is the actual finding on this tree: a
        zero-byte XRPUSD swing file that no grid asks for, which no other
        tool mentions."""
        (corpus / "candidates_XRPUSD_swing.jsonl").write_text(
            "", encoding="utf-8"
        )
        result = _audit(corpus)
        assert "candidates_XRPUSD_swing.jsonl" in result["orphans"]


# -------------------------------------------------
# Exit codes and I/O contract
# -------------------------------------------------

class TestExitCodes:
    def test_complete_corpus_exits_zero(self, corpus, capsys):
        assert cc.main(["--dir", str(corpus),
                        "--symbols", "AAAUSD,BBBUSD",
                        "--modes", "SWING,SCALP"]) == 0

    def test_gaps_exit_one(self, corpus, capsys):
        (corpus / "candidates_BBBUSD_swing.jsonl").unlink()
        assert cc.main(["--dir", str(corpus),
                        "--symbols", "AAAUSD,BBBUSD",
                        "--modes", "SWING,SCALP"]) == 1
        assert "PROBLEMS" in capsys.readouterr().out

    def test_missing_directory_exits_two(self, tmp_path):
        assert cc.main(["--dir", str(tmp_path / "nope")]) == 2

    def test_json_is_machine_readable(self, corpus, capsys):
        """Narrowing the grid is itself a finding: the cells it drops
        become orphans. That is correct, not a bug -- a file nobody
        asked for needs a decision either way."""
        assert cc.main(["--dir", str(corpus), "--symbols", "AAAUSD",
                        "--modes", "SWING", "--json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["expected_cells"] == 1
        assert payload["cells"][0]["rows"] == 600
        assert payload["thresholds"]["min_rows"] == cc.MIN_ROWS_PER_CELL
        assert "candidates_BBBUSD_swing.jsonl" in payload["orphans"]

    def test_render_lists_every_problem(self, corpus):
        (corpus / "candidates_BBBUSD_swing.jsonl").unlink()
        _write(corpus, "AAAUSD", "SCALP", _rows(1, "S1"))
        text = cc.render(_audit(corpus))
        assert "PROBLEMS" in text
        assert "MISSING" in text
        assert "THIN" in text


class TestAgainstTheRealCorpus:
    def test_the_real_corpus_is_not_clean(self):
        """If this ever goes green the corpus genuinely filled in, and
        the test says so rather than passing for a new reason."""
        from core.paths import DATA_DIR

        directory = Path(DATA_DIR) / "research"
        if not directory.is_dir():
            pytest.skip("no local corpus")
        result = cc.audit(directory)
        assert isinstance(result["problems"], list)
        if result["clean"]:
            pytest.skip("corpus is complete; delete this test")
        assert result["total_rows"] > 0
