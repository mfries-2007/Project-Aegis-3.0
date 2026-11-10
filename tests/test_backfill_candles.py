"""Backfill tool logic: gap detection, chunk planning, merge, coverage."""

import pytest

from tools.backfill_candles import (
    MAX_PAGE_ROWS,
    align_to_step,
    chunk_fetches,
    chunk_seconds_for,
    detect_gaps,
    expected_grid,
    merge_candles,
    resolution_seconds,
    summarize_coverage,
)


STEP = 60
DAY = 86400


def grid(start, end, step=STEP):
    return set(expected_grid(start, end, step))


def test_resolution_seconds():
    assert resolution_seconds("1m") == 60
    assert resolution_seconds("5m") == 300
    assert resolution_seconds("15m") == 900
    assert resolution_seconds("1h") == 3600
    assert resolution_seconds("4h") == 14400
    assert resolution_seconds("1d") == 86400
    with pytest.raises(ValueError):
        resolution_seconds("7x")


def test_align_to_step_floors_onto_grid():
    assert align_to_step(1789480290, 60) == 1789480260
    assert align_to_step(1789480260, 60) == 1789480260


def test_expected_grid_is_inclusive_ascending():
    times = expected_grid(100, 160, 60)
    assert times == [100, 160]


def test_detect_gaps_full_window_missing():
    # Empty archive: one gap covering everything.
    start, end = 1000, 1000 + 5 * STEP - 1
    gaps = detect_gaps(set(), start, end, STEP)
    assert gaps == [(1000, 1000 + 5 * STEP)]


def test_detect_gaps_none_when_complete():
    start, end = 1000, 1000 + 5 * STEP - 1
    assert detect_gaps(grid(start, end), start, end, STEP) == []


def test_detect_gaps_middle_stretch():
    start = 1000
    end = start + 9 * STEP - 1
    have = grid(start, end) - {start + 3 * STEP, start + 4 * STEP}
    gaps = detect_gaps(have, start, end, STEP)
    assert gaps == [(start + 3 * STEP, start + 5 * STEP)]


def test_detect_gaps_two_separate_stretches():
    start = 1000
    end = start + 11 * STEP - 1
    have = grid(start, end) - {start + 2 * STEP, start + 8 * STEP}
    gaps = detect_gaps(have, start, end, STEP)
    assert gaps == [
        (start + 2 * STEP, start + 3 * STEP),
        (start + 8 * STEP, start + 9 * STEP),
    ]


def test_detect_gaps_at_window_end():
    start = 1000
    end = start + 5 * STEP - 1
    have = grid(start, end) - {start + 4 * STEP}
    gaps = detect_gaps(have, start, end, STEP)
    # Half-open interval: last missing open + one step.
    assert gaps == [(start + 4 * STEP, start + 5 * STEP)]


def test_detect_gaps_at_window_start():
    start = 1000
    end = start + 5 * STEP - 1
    have = grid(start, end) - {start, start + STEP}
    gaps = detect_gaps(have, start, end, STEP)
    assert gaps == [(start, start + 2 * STEP)]


def test_chunk_seconds_scales_with_resolution():
    # The request window is sized in BARS, not days: a 1h backfill must
    # not spend one request per two days (48 rows) on a 2.7-year corpus.
    assert chunk_seconds_for(60) == max(2 * DAY, 60 * MAX_PAGE_ROWS)
    assert chunk_seconds_for(300) == 300 * MAX_PAGE_ROWS
    assert chunk_seconds_for(3600) == 3600 * MAX_PAGE_ROWS


def test_chunk_fetches_small_gap_gets_seam_padding():
    # Gap times are grid-aligned (as detect_gaps always produces).
    gap_start = 10_020  # 10_020 % 60 == 0
    gap = [(gap_start, gap_start + 2 * STEP)]
    fetches = chunk_fetches(gap, STEP, chunk_seconds=DAY, seam=STEP)
    assert len(fetches) == 1
    win_start, win_end = fetches[0]
    # Seam extends at least one candle before the gap.
    assert win_start <= gap_start - STEP
    assert win_end >= gap_start + 2 * STEP - 1


def test_chunk_fetches_covers_every_missing_minute():
    # A 5-day gap sliced into 2-day chunks must still cover every
    # grid-aligned missing minute, plus the seam candle before it.
    start = 12 * DAY  # grid-aligned
    gap_end = start + 5 * DAY
    gaps = [(start, gap_end)]
    fetches = chunk_fetches(gaps, STEP, chunk_seconds=2 * DAY, seam=STEP)

    covered = set()
    for win_start, win_end in fetches:
        assert win_end >= win_start
        covered.update(range(win_start, win_end + 1))

    for minute in expected_grid(start, gap_end - 1, STEP):
        assert minute in covered, f"minute {minute} not covered by any fetch"
    assert start - STEP in covered, "seam candle before gap not covered"


def test_chunk_fetches_respects_page_cap():
    start = 1_000_000
    gaps = [(start, start + 5 * DAY)]
    fetches = chunk_fetches(gaps, STEP, chunk_seconds=2 * DAY, seam=STEP)
    for win_start, win_end in fetches:
        assert (win_end - win_start) <= 2 * DAY


def test_merge_candles_dedups_and_keeps_newer():
    existing = [
        {"time": 60, "open": 1, "close": 2},
        {"time": 120, "open": 1, "close": 2},
    ]
    incoming = [
        {"time": 120, "open": 9, "close": 9},  # overwrite
        {"time": 180, "open": 1, "close": 3},  # new
    ]
    merged, added = merge_candles(existing, incoming)
    times = [c["time"] for c in merged]
    assert times == [60, 120, 180]
    assert added == 1
    assert merged[1]["open"] == 9  # incoming won


def test_summarize_coverage():
    start = 1000
    end = start + 9 * STEP  # 10 grid points: 1000..1540 step 60
    have = grid(start, end) - {start + 8 * STEP, start + 9 * STEP}
    stats = summarize_coverage(
        [{"time": t} for t in sorted(have)], start, end, STEP
    )
    assert stats["expected"] == 10
    assert stats["present"] == 8
    assert stats["missing"] == 2
    assert stats["coverage_pct"] == 80.0
    assert stats["first"] == start
    assert stats["last"] == start + 7 * STEP
