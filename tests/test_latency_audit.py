"""
Is the latency telemetry fit to use? `tools/latency_audit.py`.

The tool's job is to refuse a latency claim, so its tests are mostly
about what it must NOT let through. Three failure modes are specific to
this codebase and each has a test below:

  * A segment that was never measured and an impossible segment both
    reduce to "the number is wrong", but they have different fixes.
    Averaging them together, or reporting one count of "bad rows", is
    the failure this file exists to prevent.

  * A reused order_id is not a latency defect, it is a JOIN defect.
    Attributing it to latency would send an operator to tune the wrong
    subsystem.

  * The guard label `impossible_value` absent while impossible numbers
    are present means the guard is in the file and not in the data. A
    tool that reported only "82 impossible values" would leave that
    completely invisible.

Every fixture is synthetic, so these tests do not depend on whether the
bot traded this morning.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import latency_audit as la  # noqa: E402


def _row(at="2026-10-04T09:00:00+00:00", order_id=111, symbol="BTCUSD",
         source="exchange_created_at", **segments):
    return {
        "at": at, "symbol": symbol, "strategy": "SWING", "side": "BUY",
        "order_id": order_id, "fill_time_source": source,
        "decided_at_epoch_ms": None,
        "latency_ms": {
            "decision_to_tick_ms": 12.0,
            "pretrade_guards_ms": 0.06,
            "submit_roundtrip_ms": 145.0,
            "decision_to_ack_ms": 157.0,
            "ack_to_fill_ms": 20.0,
            **segments,
        },
    }


@pytest.fixture
def journal(tmp_path):
    path = tmp_path / "demo_latency.jsonl"
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in _healthy(40)),
        encoding="utf-8",
    )
    return path


def _healthy(n, order_id=None):
    return [
        _row(
            at=f"2026-10-04T09:{i:02d}:00+00:00",
            order_id=1000 + i if order_id is None else order_id,
        )
        for i in range(n)
    ]


# -------------------------------------------------
# The baseline: a good file is FIT
# -------------------------------------------------

class TestHealthy:
    def test_a_fully_measured_file_is_fit(self, journal):
        result = la.audit(la.load_rows(journal))
        assert result["verdict"] == "FIT"
        assert result["problems"] == []
        assert result["records"] == 40

    def test_distinct_order_ids_are_not_flagged_as_reused(self, journal):
        ids = la.order_id_distribution(la.load_rows(journal))
        assert ids["reused"] is False
        assert ids["distinct"] == 40

    def test_every_required_segment_has_full_coverage(self, journal):
        rows = la.load_rows(journal)
        for name in la.REQUIRED_SEGMENTS:
            assert la.coverage(rows)[name]["coverage"] == 1.0

    def test_exits_zero_when_fit(self, journal):
        assert la.main(["--path", str(journal)]) == 0


# -------------------------------------------------
# Impossible values: counted, never averaged
# -------------------------------------------------

class TestImpossibleValues:
    def test_a_negative_segment_is_impossible_not_a_slow_trade(self, journal):
        path = journal
        rows = _healthy(10)
        rows[3]["latency_ms"]["ack_to_fill_ms"] = -1_371_231_720.0
        path.write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
        )
        cov = la.coverage(rows)
        assert cov["ack_to_fill_ms"]["impossible"] == 1
        assert cov["ack_to_fill_ms"]["measured"] == 9
        assert cov["ack_to_fill_ms"]["coverage"] == 0.9

    def test_missing_and_impossible_are_never_summed(self, journal):
        """They have different fixes. One 'bad rows' number would hide
        which one you have."""
        rows = _healthy(10)
        rows[0]["latency_ms"]["decision_to_ack_ms"] = None
        rows[1]["latency_ms"]["decision_to_ack_ms"] = -5.0
        cov = la.coverage(rows)["decision_to_ack_ms"]
        assert cov["missing"] == 1
        assert cov["impossible"] == 1
        assert cov["measured"] == 8
        # 1 + 1 != 2 accounted-for rows: only `measured` are usable.
        assert cov["missing"] + cov["impossible"] == 2

    def test_the_worst_value_is_reported(self, tmp_path):
        rows = _healthy(5)
        rows[0]["latency_ms"]["ack_to_fill_ms"] = -1_371_231_720.0
        rows[1]["latency_ms"]["ack_to_fill_ms"] = -20.0
        result = la.audit(rows)
        assert result["impossible_by_segment"] == {"ack_to_fill_ms": 2}
        assert "-1,371,231,720" in " ".join(result["problems"])

    def test_zero_is_measured_not_missing(self):
        """0.0 is falsy. A truthiness test would file a break-even
        segment as missing and hide the fact that it WAS measured.

        Asserted on ack_to_fill_ms specifically: an earlier version of
        this test set that segment to 0.0 and then asserted on
        decision_to_ack_ms, so it never exercised the case and a
        truthiness bug in coverage() passed straight through it."""
        cov = la.coverage([_row(ack_to_fill_ms=0.0)])
        assert cov["ack_to_fill_ms"]["measured"] == 1
        assert cov["ack_to_fill_ms"]["missing"] == 0

    def test_every_segment_reports_a_zero_as_measured(self):
        row = _row(
            decision_to_tick_ms=0.0, pretrade_guards_ms=0.0,
            submit_roundtrip_ms=0.0, decision_to_ack_ms=0.0,
            ack_to_fill_ms=0.0,
        )
        cov = la.coverage([row])
        for name in la.REQUIRED_SEGMENTS + ("ack_to_fill_ms",):
            assert cov[name]["measured"] == 1, name
            assert cov[name]["missing"] == 0, name


# -------------------------------------------------
# Reused order ids: a JOIN defect, not a latency one
# -------------------------------------------------

class TestOrderIdReuse:
    def test_one_id_dominating_the_journal_is_flagged(self, journal):
        rows = _healthy(200, order_id=111)
        path = journal
        path.write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
        )
        result = la.audit(rows)
        assert result["order_ids"]["reused"] is True
        assert result["order_ids"]["modal"] == "111"
        assert result["order_ids"]["modal_share"] == 1.0

    def test_the_reuse_problem_names_the_join_key(self, journal):
        rows = _healthy(200, order_id=111)
        result = la.audit(rows)
        joined = " ".join(result["problems"])
        assert "order_id 111" in joined
        assert "not identifying an order" in joined

    def test_a_clear_majority_is_still_flagged(self):
        """A 60% journal sits well above the 50% bar and well below any
        threshold loose enough to be harmless. Without this case the
        threshold itself is unpinned: moving it to 0.999 would leave
        every other test passing."""
        rows = [_row(order_id=111) for _ in range(60)]
        rows += [_row(order_id=2000 + i) for i in range(40)]
        ids = la.order_id_distribution(rows)
        assert ids["reused"] is True
        assert ids["modal_share"] == pytest.approx(0.6)
        result = la.audit(rows)
        assert result["verdict"] == "UNFIT"

    def test_the_threshold_is_half(self):
        assert la.STALE_ID_SHARE == 0.50

    def test_a_realistic_mix_is_not_reuse(self):
        """Most rows sharing one id with a long tail is normal; a single
        id carrying everything is not. The threshold has to separate
        those, not just notice a majority."""
        rows = [_row(order_id=111) for _ in range(45)]
        rows += [_row(order_id=2000 + i) for i in range(55)]
        assert la.order_id_distribution(rows)["reused"] is False

    def test_missing_ids_are_reported_separately(self):
        rows = [_row(order_id=None) for _ in range(10)]
        assert la.order_id_distribution(rows)["rows_without_id"] == 10


# -------------------------------------------------
# The guard: in the file, but not in the data
# -------------------------------------------------

class TestGuard:
    def test_impossible_values_without_the_guard_label_are_called_out(
        self, journal
    ):
        """The single most useful line this tool prints. The refusal
        guard exists in mark_fill(); if impossible numbers are present
        and its label never is, the guard is not running."""
        rows = _healthy(10)
        rows[0]["latency_ms"]["ack_to_fill_ms"] = -1.2e9
        rows[0]["fill_time_source"] = "exchange_created_at"
        result = la.audit(rows)
        assert result["guard"]["impossible_value_rows"] == 0
        assert any(
            "impossible_value" in p for p in result["problems"]
        ), result["problems"]

    def test_a_firing_guard_clears_the_finding(self):
        rows = _healthy(10)
        rows[0]["latency_ms"]["ack_to_fill_ms"] = -1.2e9
        rows[0]["fill_time_source"] = "impossible_value"
        result = la.audit(rows)
        assert result["guard"]["impossible_value_rows"] == 1
        assert not any(
            "not running on the path" in p for p in result["problems"]
        ), result["problems"]

    def test_the_poll_path_is_counted(self):
        rows = _healthy(3)
        rows[0]["fill_time_source"] = "observed_on_poll"
        guard = la.guard_fired(rows)
        assert guard["observed_on_poll_rows"] == 1
        assert guard["exchange_created_at_rows"] == 2


# -------------------------------------------------
# The headline segment
# -------------------------------------------------

class TestHeadlineSegment:
    def test_a_never_measured_headline_is_named_as_a_stamp_problem(self):
        rows = []
        for i in range(30):
            row = _row(order_id=1000 + i)
            row["latency_ms"]["decision_to_ack_ms"] = None
            rows.append(row)
        result = la.audit(rows)
        assert any(
            "decided_at_epoch_ms is not reaching" in p
            for p in result["problems"]
        ), result["problems"]

    def test_a_partially_measured_headline_is_not_a_stamp_problem(self):
        """Only a headline missing on EVERY row proves the stamp never
        arrived. Half the rows means something else."""
        rows = []
        for i in range(30):
            row = _row(order_id=1000 + i)
            if i % 2:
                row["latency_ms"]["decision_to_ack_ms"] = None
            rows.append(row)
        result = la.audit(rows)
        assert not any(
            "decided_at_epoch_ms is not reaching" in p
            for p in result["problems"]
        ), result["problems"]

    def test_the_headline_is_the_segment_the_module_names(self):
        assert la.HEADLINE_SEGMENT == "decision_to_ack_ms"


# -------------------------------------------------
# Verdicts and exit codes
# -------------------------------------------------

class TestVerdicts:
    def test_an_unfit_file_exits_one(self, journal):
        rows = _healthy(200, order_id=111)
        rows[0]["latency_ms"]["ack_to_fill_ms"] = -1.2e9
        journal.write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
        )
        assert la.main(["--path", str(journal)]) == 1

    def test_an_empty_file_is_no_data_not_fit(self, tmp_path):
        path = tmp_path / "empty.jsonl"
        path.write_text("", encoding="utf-8")
        result = la.audit(la.load_rows(path))
        assert result["verdict"] == "NO_DATA"
        assert la.main(["--path", str(path)]) == 2

    def test_a_missing_file_exits_two(self, tmp_path):
        assert la.main(["--path", str(tmp_path / "nope.jsonl")]) == 2

    def test_no_rows_means_no_coverage_percentage(self, tmp_path):
        path = tmp_path / "empty.jsonl"
        path.write_text("", encoding="utf-8")
        cov = la.audit(la.load_rows(path))["coverage"]
        assert cov["decision_to_ack_ms"]["coverage"] is None

    def test_damaged_lines_are_skipped_not_fatal(self, tmp_path):
        path = tmp_path / "demo_latency.jsonl"
        path.write_text(
            json.dumps(_row()) + "\n{not json\n\n" + json.dumps(_row()) + "\n",
            encoding="utf-8",
        )
        assert len(la.load_rows(path)) == 2

    def test_unfit_says_it_cannot_support_a_claim(self, journal, capsys):
        rows = _healthy(200, order_id=111)
        journal.write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
        )
        la.main(["--path", str(journal)])
        out = capsys.readouterr().out
        assert "cannot support a latency claim" in out
        assert "a number about a bug" in out


# -------------------------------------------------
# Segment location: the bug this tool could have shared
# -------------------------------------------------

class TestSegmentLocation:
    def test_segments_are_read_from_latency_ms_not_the_top_level(self):
        """Segments are nested. A reader that looked at the top level
        would see every segment as missing -- including the 82
        impossible ones -- and report a file with no defects."""
        row = _row()
        assert "ack_to_fill_ms" not in row
        assert la._segments(row)["ack_to_fill_ms"] == 20.0

    def test_a_row_without_latency_ms_has_no_segments(self):
        assert la._segments({"at": "x"}) == {}

    def test_a_non_dict_latency_ms_does_not_crash(self):
        assert la._segments({"latency_ms": "oops"}) == {}
        assert la.coverage([{"latency_ms": 7}])["decision_to_ack_ms"][
            "missing"] == 1


# -------------------------------------------------
# Real-file shape
# -------------------------------------------------

class TestRealJournal:
    def test_the_live_journal_is_unfit(self):
        """The real file is the reason this tool exists. If this ever
        passes, read why before relaxing it: the fix may be real."""
        from core.paths import DATA_DIR

        path = Path(DATA_DIR) / "execution" / "demo_latency.jsonl"
        if not path.exists():
            pytest.skip("no latency journal on this machine")
        result = la.audit(la.load_rows(path))
        assert result["verdict"] == "UNFIT"
        assert result["records"] > 0
        assert any("impossible" in p for p in result["problems"])