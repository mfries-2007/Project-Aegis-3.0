"""
The live maker dashboard renders; it must render HONESTLY.

A dashboard is the one artefact in this trial that an operator is
likely to read at a glance while a market is moving. Two failure modes
matter and both are tested here: a table whose header does not line up
with its rows (so "90%" reads as "9.0%"), and a screen that shows a
fill rate without saying the verdict is still suppressed underneath it.
"""

from __future__ import annotations

from tools.maker_dashboard import _bar, render
from decision.maker_trial import (
    MIN_FILLS_PER_STRATEGY,
    STATUS_PROMOTING,
    STATUS_SUPPRESSED,
)


def _row(strategy="FVG", placed=0, filled=0, rate=None, adverse=None,
         drag=None, satisfied=False, remaining=0, status=STATUS_SUPPRESSED):
    return {
        "strategy": strategy,
        "placed": placed,
        "filled": filled,
        "timeout": 0,
        "crossed": 0,
        "fill_rate_pct": rate,
        "min_fills": MIN_FILLS_PER_STRATEGY,
        "fills_remaining": remaining,
        "gate_satisfied": satisfied,
        "mean_slippage": None,
        "mean_rest_seconds": None,
        "mean_adverse_atr": adverse,
        "worst_adverse_atr": None,
        "mean_fee_drag": drag,
        "total_fee_drag": None,
        "status": status,
        "reason": "test",
    }


class TestMeter:
    def test_full(self):
        assert _bar(1.0, 5) == "#####"

    def test_empty(self):
        assert _bar(0.0, 5) == "....."

    def test_half(self):
        assert _bar(0.5, 4) == "##.."

    def test_out_of_range_is_clamped(self):
        assert _bar(2.0, 3) == "###"
        assert _bar(-1.0, 3) == "..."

    def test_none_is_treated_as_empty(self):
        assert _bar(None, 3) == "..."


STATUSES = (STATUS_PROMOTING, STATUS_SUPPRESSED, "PROMOTING", "SUPPRESSED",
            "LOW_FILL", "ADVERSE", "OVERFILLED")


def _data_lines(lines):
    """The per-strategy table rows -- not the header, not the
    'needs N more' footer lines, which share the strategy name."""
    out = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if any(stripped.endswith(status) for status in STATUSES):
            out.append(line)
    return out


class TestEmptyState:
    def test_no_rows_says_so_without_a_crashing(self):
        lines = render([])
        text = "\n".join(lines)
        assert "No maker rests recorded yet" in text

    def test_empty_screen_still_has_the_frame(self):
        lines = render([])
        assert lines[0].startswith("=")
        assert lines[-1].startswith("=")


class TestColumnAlignment:
    def test_header_and_rows_share_one_column_grid(self):
        # The regression this pins: the header was once assembled with
        # its own literals and printed "fillsfill rate", which silently
        # shifted every numeric column.
        rows = [
            _row("FVG", placed=40, filled=31, rate=77.5, adverse=0.11,
                 drag=0.0226, satisfied=True, status=STATUS_PROMOTING),
            _row("CHOCH", placed=8, filled=2, rate=25.0, remaining=28),
        ]
        lines = render(rows)
        header = next(line for line in lines if "strategy" in line
                      and "verdict" in line)
        data = _data_lines(lines)
        assert len(data) == 2

        # Counts must not run together.
        assert "fillsfill" not in header
        assert "restsfills" not in header

        # Both rate tokens must land at the same column offset, which is
        # only true if header and rows share one width table.
        offsets = {line.index("%") for line in data}
        assert len(offsets) == 1

        # Counts must sit in fixed-width columns too, so a two-digit
        # fill count cannot push the rate column rightwards.
        for line in data:
            assert len(line.split()) >= 4

    def test_long_strategy_name_is_truncated_not_wrapped(self):
        rows = [_row("A-very-long-strategy-name-that-overflows",
                     remaining=30)]
        lines = render(rows)
        data = _data_lines(lines)
        assert len(data) == 1
        # Truncated to the column width, not spilled.
        assert data[0].strip().startswith("A-very-long-str")
        assert "A-very-long-strategy-name-that-overflows" not in data[0]


class TestHonesty:
    def test_suppressed_verdict_is_unmissable(self):
        rows = [_row("FVG", placed=3, filled=1, rate=33.3, remaining=29)]
        text = "\n".join(render(rows))
        assert "VERDICT SUPPRESSED" in text
        assert "needs" in text and "29" in text
        assert "OBSERVATION, not as verdicts" in text

    def test_rate_is_still_shown_but_labelled_as_observation(self):
        # Hiding the number would be paternalistic; showing it as a
        # verdict would be a lie. Both must be true at once.
        rows = [_row("FVG", placed=3, filled=1, rate=33.3, remaining=29)]
        text = "\n".join(render(rows))
        assert "33.3%" in text
        assert "OBSERVATION, not as verdicts" in text

    def test_a_promoted_strategy_does_not_claim_suppression(self):
        rows = [_row("FVG", placed=40, filled=31, rate=77.5, adverse=0.11,
                     drag=0.0226, satisfied=True, status=STATUS_PROMOTING)]
        text = "\n".join(render(rows))
        assert "VERDICT SUPPRESSED" not in text
        assert STATUS_PROMOTING in text

    def test_unmeasured_columns_render_as_na_not_zero(self):
        # "n/a" and "0.000" mean opposite things here: one is unmeasured,
        # the other is measured and clean.
        rows = [_row("FVG", placed=40, filled=31, rate=77.5)]
        text = "\n".join(render(rows))
        assert text.count("n/a") >= 2
        assert "0.000" not in text

    def test_legend_explains_the_direction_of_both_columns(self):
        rows = [_row("FVG", placed=1, filled=1, rate=100.0)]
        text = "\n".join(render(rows))
        assert "lower is better" in text
        assert "higher is better" in text

    def test_tally_counts_rests_and_fills(self):
        rows = [
            _row("A", placed=10, filled=5, rate=50.0),
            _row("B", placed=20, filled=2, rate=10.0),
        ]
        text = "\n".join(render(rows))
        assert "30 rests" in text
        assert "7 fills" in text

    def test_stamp_is_shown_when_supplied(self):
        text = "\n".join(render([_row("A")], stamp="2026-10-03 12:00:00"))
        assert "2026-10-03 12:00:00" in text


class TestAgainstTheRealArchive:
    def test_shipped_event_file_renders_suppressed(self):
        from decision.maker_evidence import load_events
        from decision.maker_trial import trial_rows

        rows = trial_rows(load_events())
        text = "\n".join(render(rows))
        for row in rows:
            assert row["status"] == STATUS_SUPPRESSED
        assert "OBSERVATION, not as verdicts" in text