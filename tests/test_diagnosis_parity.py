"""Diagnosis tools must measure the pipeline that production runs.

Measured 2026-10-17: `always_on_scanner` and `terminal_state_service` pass
`higher_timeframes={"5m": ..., "15m": ...}` to `analyze()`; every
diagnosis tool passed nothing. The decision engine's MTF branch then took
its `else` -- `{"confirmed": False, "score": 0}` -- on every tick of every
run. One of the three confirmations was therefore structurally
impossible, and the published conclusion ("Trigger and MTF are zero on
100% of directional ticks") was partly a property of the harness.

With the parameter wired, the same window measured `execution_ready = 1`
in 148 ticks -- the first non-zero in any recorded run.

These tests exist because the bug was silent for weeks: nothing failed,
no test noticed, and the number it produced was wrong in the direction
that matters (it made a blocker look permanent).
"""

from pathlib import Path

import pytest

from tools import diagnosis_context

TOOLS = (
    "tools/no_valid_candidate_diagnosis.py",
    "tools/execution_ready_diagnosis.py",
    "tools/valid_gate_diagnosis.py",
    "tools/_ws1_reasons.py",
)


@pytest.mark.parametrize("path", TOOLS)
def test_the_tool_passes_the_higher_timeframe_context(path):
    source = Path(path).read_text(encoding="utf-8", errors="replace")
    assert "higher_timeframes=higher" in source, (
        f"{path} calls analyze() without higher_timeframes, so MTF is "
        f"pinned false and every number it reports describes a pipeline "
        f"production never runs"
    )
    assert "diagnosis_context.summaries(" in source, (
        f"{path} does not build its context through the shared helper, so "
        f"its slice can drift from the others"
    )
    assert "diagnosis_context.load_archives(" in source, (
        f"{path} never loads the 5m/15m archive, so it cannot pass a "
        f"context at all"
    )


class _RecordingAnalysis:
    """Stands in for AnalysisService.timeframe_summary."""

    def __init__(self):
        self.seen = {}

    def timeframe_summary(self, candles, timeframe, symbol):
        self.seen[timeframe] = [bar["time"] for bar in candles]
        return {"timeframe": timeframe, "symbol": symbol}


def _archives(five_times, fifteen_times):
    return {
        "5m": [{"time": t} for t in five_times],
        "15m": [{"time": t} for t in fifteen_times],
    }


def test_a_tick_cannot_see_a_bar_that_had_not_closed():
    """The slice is strictly at-or-before the tick's own instant.

    A diagnosis that reads the current 5m bucket is reading a bar that is
    still forming -- the same look-ahead the backtest's bar-close model
    exists to prevent, and the reason a "positive" cell has to be
    reproducible.
    """
    service = _RecordingAnalysis()
    archives = _archives([0, 300, 600, 900, 1200], [0, 900, 1800])

    out = diagnosis_context.summaries(service, "XRPUSD", archives, end_time=600)

    assert out["5m"]["timeframe"] == "5m"
    assert service.seen["5m"] == [0, 300, 600]
    assert service.seen["15m"] == [0]


def test_an_empty_archive_is_unmeasurable_not_false():
    """`None` means "cannot measure"; the caller must not read it as
    "MTF confirmed false", which is the conflation that produced the
    wrong conclusion in the first place."""
    service = _RecordingAnalysis()
    assert diagnosis_context.summaries(
        service, "XRPUSD", _archives([], []), end_time=600
    ) is None
    assert service.seen == {}


def test_the_slice_keeps_the_most_recent_bars_within_the_limit():
    """300 x 5m = 25h, the same span as the 1500-bar 1m window, so the
    three summaries describe one moment rather than three depths."""
    service = _RecordingAnalysis()
    times = [300 * i for i in range(1, 401)]  # 400 bars
    archives = _archives(times, [900 * i for i in range(1, 121)])

    diagnosis_context.summaries(service, "XRPUSD", archives, end_time=times[-1])

    assert len(service.seen["5m"]) == diagnosis_context.FIVE_MIN_BARS
    assert service.seen["5m"][-1] == times[-1]
    assert len(service.seen["15m"]) == diagnosis_context.FIFTEEN_MIN_BARS
