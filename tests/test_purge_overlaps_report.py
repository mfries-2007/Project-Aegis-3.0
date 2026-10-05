"""The purge-overlaps report must be able to REPORT something.

The failure mode this file exists to prevent is the vacuous tool: a
report that runs, prints a table, and always concludes "0 folds
changed" because it never had a frame on which the answer could have
been anything else. That tool would be indistinguishable from a
correct one until the day someone relied on it to justify flipping the
default.

So these tests drive the report's own comparison against frames built
to produce KNOWN answers, and check the arithmetic of the difference
rather than the shape of the output.
"""

import pytest

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _frame(records):
    from learning.model_trainer import build_frame

    frame, _bad = build_frame(records)
    return frame


def _record(trade_id, opened, closed, pnl, holding_minutes=360.0):
    """A minimal record the trainer treats as eligible.

    `source` must be one of MONEY_MATH_SOURCES and the money-math check
    has to pass, so quantity and lots are consistent: one lot of the
    0.001 BTC minimum against a 100 -> 100 price move.

    `holding_minutes` is load-bearing, not decoration. build_frame
    consumes opened_at for the hour feature and drops it, keeping the
    holding period only as `log_holding_minutes`; without this field
    `_holding_minutes` reports have_holding=False and the overlap check
    cannot run at all.
    """
    return {
        "trade_id": trade_id,
        "source": "DEMO",
        "symbol": "BTCUSD",
        "side": "BUY",
        "strategy": "PROBE",
        "regime": "TREND",
        "mode": "SCALP",
        "timeframe": "5m",
        "entry": 100.0,
        "exit": 100.0,
        "quantity": 0.001,
        "lots": 1,
        "opened_at": opened,
        "closed_at": closed,
        "holding_minutes": holding_minutes,
        # context_ok needs at least one real indicator; a row with none
        # is kept for outcome stats but excluded from training, which
        # would leave the fold plan with nothing to compare.
        "rsi": 55.0,
        "atr": 1.5,
        "ema20": 99.0,
        "ema50": 98.0,
        "pnl": pnl,
        "confidence": 0.7,
        "horizon_hours": 4,
        "session": "LONDON",
        "exit_reason": "STOP",
    }


def _plan(frame, purge):
    from learning.model_trainer import expanding_time_folds

    plan, _eligible = expanding_time_folds(frame, purge_overlaps=purge)
    return [
        {
            "fold": fold["fold"],
            "train": set(int(v) for v in fold["train_index"]),
            "purged_rows": fold["purged_rows"],
            "leakage_safe": fold["leakage_safe"],
        }
        for fold in plan
    ]


class TestTheComparisonDetectsADifference:
    """A frame where the shipped plan leaks and purging fixes it."""

    @pytest.fixture
    def leaking(self):
        """Rows whose holding windows straddle the fold boundaries.

        200 rows one hour apart, each held for 6 hours. Every row's
        label interval therefore reaches five hours past its own exit,
        which is past the next several rows' exits -- so a training row
        adjacent to a test chunk overlaps it, which is exactly the leak
        the embargo alone cannot see.
        """
        from datetime import datetime, timedelta, timezone

        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        return _frame([
            _record(
                f"t{index}",
                (start + timedelta(hours=index)).isoformat(),
                (start + timedelta(hours=index + 1)).isoformat(),
                1.0 if index % 2 else -1.0,
            )
            for index in range(200)
        ])

    def test_holding_periods_are_measurable_on_this_frame(self, leaking):
        """Precondition. If this fails the rest of the class is
        vacuous for the same reason the real corpus is: no holding
        periods, so nothing to measure."""
        from learning.model_trainer import _holding_minutes

        eligible = leaking[leaking["eligible"]]
        _minutes, have_holding = _holding_minutes(eligible)
        assert have_holding is True, (
            "the probe frame must carry holding periods or the "
            "comparison below proves nothing"
        )

    def test_shipped_plan_leaks_and_purging_removes_the_leak(self, leaking):
        shipped = _plan(leaking, False)
        purged = _plan(leaking, True)

        assert any(f["leakage_safe"] is False for f in shipped), (
            "the shipped plan is supposed to leak on this frame; if it "
            "does not, the probe frame is not exercising the case"
        )
        assert all(f["leakage_safe"] is not False for f in purged), (
            "purging is supposed to remove the overlap it reports"
        )

    def test_purging_actually_removes_training_rows(self, leaking):
        shipped = _plan(leaking, False)
        purged = _plan(leaking, True)
        assert sum(f["purged_rows"] for f in purged) > 0, (
            "leakage_safe is a boolean; purged_rows is the count behind "
            "it. A tool that reports the boolean but not the rows it "
            "cost cannot size a re-baseline."
        )
        assert [f["train"] for f in purged] != [
            f["train"] for f in shipped
        ]

    def test_the_report_tool_finds_the_same_folds(self, leaking):
        """Drive the tool's OWN comparison, not a re-implementation.

        The tool is a thin wrapper over `expanding_time_folds`, and a
        wrapper that quietly computes something different from its
        function is worse than no wrapper: the report would be right
        about the wrong thing.
        """
        from tools.purge_overlaps_report import _compare, _plan

        shipped, _ = _plan(leaking, False)
        purged, _ = _plan(leaking, True)

        changed = _compare(shipped, purged)
        assert changed, (
            "the tool's fold diff must find the folds that leak; a report "
            "that concludes '0 changed' here is measuring nothing"
        )
        assert sum(entry["dropped"] for entry in changed) > 0
        leaky = [
            fold["fold"] for fold in shipped if fold["leakage_safe"] is False
        ]
        assert leaky == [entry["fold"] for entry in changed], (
            "every fold that leaks must appear in the diff, or the diff "
            "is under-reporting the cost of purging"
        )


class TestVerdictRefusesToGuess:
    """The honesty rule: no recommendation without a measurement."""

    def test_unknown_holding_periods_is_undecidable_not_safe(self):
        from tools.purge_overlaps_report import _verdict

        verdict = _verdict(5, [], [1, 2, 3], [])
        assert verdict["recommendation"] == "UNDECIDABLE"
        assert "never ran" in verdict["reason"]

    def test_a_clean_shipped_plan_says_leave_it_alone(self):
        from tools.purge_overlaps_report import _verdict

        verdict = _verdict(5, [], [], [])
        assert verdict["recommendation"] == "LEAVE THE DEFAULT ALONE"

    def test_a_leaking_plan_says_rebaseline_then_flip(self):
        from tools.purge_overlaps_report import _verdict

        verdict = _verdict(5, [2, 3], [], [{"fold": 2}])
        assert verdict["recommendation"] == "RE-BASELINE, THEN FLIP"
        assert verdict["leaking_folds"] == [2, 3]
        assert "2/5" in verdict["reason"]


class TestTheReportNeverTouchesTheShippedDefault:
    def test_purge_overlaps_default_is_still_false(self):
        import inspect

        from learning.model_trainer import (
            expanding_time_folds,
            walk_forward_report,
        )

        for function in (expanding_time_folds, walk_forward_report):
            default = inspect.signature(
                function
            ).parameters["purge_overlaps"].default
            assert default is False, (
                f"{function.__name__} must keep purge_overlaps=False; this "
                "tool reports the cost of changing it, it does not change it"
            )

    def test_the_tool_is_read_only_outside_write(self):
        """--write is the only thing permitted to touch the filesystem."""
        from pathlib import Path

        source = Path(
            "tools/purge_overlaps_report.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "_save_model",
            "_write_metadata",
            "METADATA_PATH",
            "MODEL_PATH",
            "save_evidence",
        ):
            assert forbidden not in source, (
                f"{forbidden} in the report tool: a report that trains and "
                "saves would rewrite the model it is reporting on"
            )