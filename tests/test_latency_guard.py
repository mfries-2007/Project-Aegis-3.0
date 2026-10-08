"""
Regression tests for the impossible-latency guard (2026-10-04).

The journal held 82 rows at around -1.2e9 ms for `ack_to_fill_ms`. Every
one of them was *written* rather than refused, because nothing between the
subtraction in `LatencyTrace.mark_fill` and the file checked the sign.

The fill-matching defect that produced those numbers is fixed separately.
These tests pin the guard that makes the failure visible on the FIRST
record instead of the eighty-second: a latency that cannot be true is
reported as unknown with a reason, never as a number.
"""

import pytest

from execution.latency import LatencyTrace


def _trace_with_ack(decided_at_epoch_ms=1_790_000_000_000.0):
    """A trace whose order was acknowledged at a known instant."""
    trace = LatencyTrace(
        symbol="XRPUSD", side="BUY", strategy="FVG",
        decided_at_epoch_ms=decided_at_epoch_ms,
    )
    trace._ack = 100.0
    # ack_epoch_ms deliberately AFTER the decision stamp so the fixture is
    # self-consistent: decided, then ticked, then acknowledged.
    trace._ack_epoch_ms = decided_at_epoch_ms + 500.0
    return trace


class TestStaleFillTimestampIsRefused:
    """The exact failure the journal records."""

    def test_fill_before_ack_is_not_recorded_as_a_latency(self):
        trace = _trace_with_ack()
        # A fill timestamp fifteen days before the acknowledgement — the
        # measured shape of the journal defect.
        trace.mark_fill(exchange_created_at="2026-09-18T14:05:11+00:00")
        record = trace.as_record()
        assert record["latency_ms"]["ack_to_fill_ms"] is None, (
            "a fill that precedes its own order's acknowledgement cannot "
            "be a latency; writing it produces the -1.2e9 ms rows"
        )

    def test_refusal_is_labelled_not_silent(self):
        trace = _trace_with_ack()
        trace.mark_fill(exchange_created_at="2026-09-18T14:05:11+00:00")
        record = trace.as_record()
        assert record["fill_time_source"] == "impossible_value"
        assert record["fill_time_reason"], (
            "a refused value must say WHY, or the next reader has to "
            "rediscover the whole defect"
        )

    def test_decision_to_fill_is_also_refused_on_a_stale_stamp(self):
        # decision_to_fill_ms is computed from the same parsed value, so
        # it is corrupted by the same stale row. It must not be written
        # either.
        trace = _trace_with_ack()
        trace.mark_fill(exchange_created_at="2026-09-18T14:05:11+00:00")
        record = trace.as_record()
        assert record["latency_ms"]["decision_to_fill_ms"] is None


class TestGoodFillsStillRecord:
    def test_a_sane_fill_records_normally(self):
        trace = _trace_with_ack(decided_at_epoch_ms=1_791_098_400_000.0)
        trace.mark_fill(exchange_created_at="2026-10-04T07:20:00.600+00:00")
        record = trace.as_record()
        assert record["fill_time_source"] == "exchange_created_at"
        # fill_time_reason is ALWAYS present in as_record() (it is a keyed
        # field with a None default); the meaningful assertion is that it is
        # None on an accepted fill, not absent.
        assert record["fill_time_reason"] is None, record
        value = record["latency_ms"]["ack_to_fill_ms"]
        assert value is not None and value >= 0

    def test_a_fill_exactly_at_ack_records_zero_not_refusal(self):
        # Boundary case: zero is a legitimate latency, not an impossible
        # one. The guard must refuse negatives, not non-positives.
        trace = _trace_with_ack()
        trace._ack_epoch_ms = 1_791_098_400_600.0
        trace.mark_fill(exchange_created_at="2026-10-04T07:20:00.600+00:00")
        record = trace.as_record()
        assert record["latency_ms"]["ack_to_fill_ms"] == 0.0
        # fill_time_reason is always a key; None means accepted.
        assert record["fill_time_reason"] is None, record


class TestPollPathUnchanged:
    def test_poll_fallback_still_writes_a_positive_number(self):
        trace = _trace_with_ack()
        trace.mark_fill(exchange_created_at=None)
        record = trace.as_record()
        assert record["fill_time_source"] == "observed_on_poll"
        value = record["latency_ms"]["ack_to_fill_ms"]
        assert value is not None and value >= 0

    def test_no_refusal_field_on_a_clean_record(self):
        trace = _trace_with_ack()
        trace.mark_fill(exchange_created_at=None)
        assert trace.as_record()["fill_time_reason"] is None, (
            "a clean poll-path fill must not carry a refusal reason"
        )