"""
The three latency fixes, verified without waiting for live fills.

`data/execution/demo_latency.jsonl` cannot verify any of them: its last
record is 10:59 while `execution/latency.py` was fixed at 18:04 and
`execution/demo_recorder.py` at 18:32 the same day. Every one of the 82
impossible `ack_to_fill_ms` values predates the code that produces them,
and all 208 records predate the `decided_at_epoch_ms` projection fix --
which is why `decision_to_ack_ms` is null in every one.

That leaves the fixes unproven, and "we fixed it" is exactly the claim
this project has been wrong about. So each fix is driven here through the
REAL code path, and each is additionally shown to be FALSIFIABLE -- a
test that passes whether or not the fix is present proves nothing.

  1. The decision stamp survives the projection boundary
     (`automation_decision` is a hand-rebuilt dict, not a passthrough).
  2. `mark_fill` refuses an impossible gap and says so.
  3. `_complete_entry_latency` picks the fill for THIS order, not the
     oldest fill on the account with the same side.
"""

import time

import pytest

from decision import automation_payload
from execution import latency


def _decision(**overrides):
    """A decision as decision_engine hands it over."""
    base = {
        "symbol": "BTCUSD", "side": "BUY", "strategy": "SWING",
        "action": "ENTER", "valid": True, "confidence": 70,
        "decided_at_epoch_ms": time.time() * 1000.0 - 250.0,
    }
    base.update(overrides)
    return base


# -------------------------------------------------
# 1. The stamp survives projection
# -------------------------------------------------

class TestStampSurvivesProjection:
    def test_automation_decision_carries_the_stamp(self):
        """THE DEFECT. `automation_decision` rebuilds the payload key by
        key, so anything omitted is lost in transit with no error. The
        stamp was omitted, and every decision_to_* segment was therefore
        never written -- measured as 0 of 208 records."""
        decision = _decision()
        payload = automation_payload.automation_decision(
            _analysis(), decision, _candidate(), 100_000.0,
        )
        assert payload.get("decided_at_epoch_ms") is not None, (
            "the projection dropped decided_at_epoch_ms again; every "
            "decision_to_* segment goes back to being unwritten"
        )
        assert payload["decided_at_epoch_ms"] == pytest.approx(
            decision["decided_at_epoch_ms"]
        )

    def test_the_projection_is_not_a_passthrough(self):
        """Why this class of bug is possible at all, and why a test that
        merely checked the field on `decision` would never catch it."""
        decision = _decision()
        payload = automation_payload.automation_decision(
            _analysis(), decision, _candidate(), 100_000.0,
        )
        assert isinstance(payload, dict)
        assert payload is not decision
        # Every key must be copied explicitly; nothing rides along.
        again = automation_payload.automation_decision(
            _analysis(), decision, _candidate(), 100_000.0
        )
        assert "decided_at_epoch_ms" in again

    def test_a_stamped_decision_yields_a_measured_headline(self):
        """End to end: engine stamp -> projection -> trace -> segment.

        `decision_to_ack_ms` is the segment latency.py calls "the one to
        watch", and it is the only one `latency_budget.classify` judges.
        """
        decision = _decision()
        payload = automation_payload.automation_decision(
            _analysis(), decision, _candidate(), 100_000.0,
        )
        trace = latency.trace_from_decision(payload, symbol="BTCUSD")
        trace.mark_tick()
        trace.mark_guards_done()
        trace.mark_ack(order_id=42)

        assert trace.segments["decision_to_ack_ms"] is not None, (
            "the headline segment is still unwritten end to end"
        )
        # ~250ms old, so it must land in a plausible range. A negative
        # or astronomical value here means a clock-source mistake.
        value = trace.segments["decision_to_ack_ms"]
        assert 0 <= value < 60_000, f"implausible headline: {value}"
        assert trace.segments["decision_to_tick_ms"] is not None
        assert trace.segments["submit_roundtrip_ms"] is not None

    def test_an_unstamped_decision_measures_nothing_and_says_so(self):
        """The unknown/default discipline: no stamp means no number, and
        the number must be absent rather than zero."""
        trace = latency.trace_from_decision(
            {"symbol": "BTCUSD", "side": "BUY"}, symbol="BTCUSD"
        )
        trace.mark_tick()
        trace.mark_ack(order_id=1)
        assert "decision_to_ack_ms" not in trace.segments
        assert trace.decided_at_epoch_ms is None


# -------------------------------------------------
# 2. The refusal guard
# -------------------------------------------------

class TestImpossibleValueGuard:
    def _ack_trace(self):
        trace = latency.LatencyTrace(symbol="BTCUSD", side="BUY")
        trace.mark_tick()
        trace.mark_guards_done()
        trace.mark_ack(order_id=42)
        return trace

    def test_a_fill_before_its_acknowledgement_is_refused(self):
        """A latency cannot be negative: a fill cannot precede the order
        that caused it. The journal held 82 such rows around -1.2e9 ms
        and every one was WRITTEN, because nothing between the
        subtraction and the file checked the sign."""
        trace = self._ack_trace()
        impossible_ms = (time.time() * 1000.0) - 86_400_000.0
        trace.mark_fill(exchange_created_at=impossible_ms)

        assert "ack_to_fill_ms" not in trace.segments, (
            "an impossible gap was written as a number"
        )
        assert trace.fill_time_source == "impossible_value"
        assert trace.fill_time_reason, "a refusal must carry a reason"

    def test_a_real_fill_is_measured_and_labelled(self):
        trace = self._ack_trace()
        trace.mark_fill(exchange_created_at=time.time() * 1000.0 + 40.0)
        assert trace.fill_time_source == "exchange_created_at"
        assert trace.segments["ack_to_fill_ms"] == pytest.approx(
            40.0, abs=5.0
        )
        assert trace.fill_time_reason is None

    def test_the_refusal_is_distinguishable_from_never_measured(self):
        """"We measured nonsense" and "we never measured" are different
        states and must not collapse into one silent null."""
        refused = self._ack_trace()
        refused.mark_fill(exchange_created_at=time.time() * 1000.0 - 1e9)
        never = self._ack_trace()
        never.fill_time_source = None
        assert refused.fill_time_source == "impossible_value"
        assert never.fill_time_source is None

    def test_a_missing_exchange_timestamp_falls_back_and_says_so(self):
        trace = self._ack_trace()
        trace.mark_fill(exchange_created_at=None)
        assert trace.fill_time_source == "observed_on_poll"
        assert trace.segments["ack_to_fill_ms"] is not None


# -------------------------------------------------
# 3. Fill matching
# -------------------------------------------------

class TestFillMatching:
    def test_the_exact_order_is_preferred_over_the_oldest_same_side_fill(
        self, tmp_path
    ):
        """THE ROOT CAUSE of all 82 impossible values.

        `_load_fills` returns every fill on the account, oldest first.
        Matching by side alone resolved to order_id 111 from ~12 days
        earlier and re-used it for 200 records across three days. Its
        created_at is correct and its parse is correct; it is simply not
        this trade's fill.
        """
        from execution import demo_recorder

        rec = demo_recorder.DemoTradeRecorder.__new__(demo_recorder.DemoTradeRecorder)
        trace = latency.LatencyTrace(symbol="BTCUSD", side="BUY")
        trace.mark_tick()
        trace.mark_guards_done()
        trace.mark_ack(order_id=999)

        now = time.time() * 1000.0
        fills = [
            # The stale fill: right side, ancient.
            {"side": "buy", "order_id": 111,
             "created_at": _iso(now - 86_400_000 * 12)},
            # This trade's fill.
            {"side": "buy", "order_id": 999, "created_at": _iso(now + 30.0)},
        ]
        state = {
            "side": "BUY", "order_id": 999, "opened_at_epoch_ms": now - 500.0,
            "pending_latency": trace, "latency_completed": False,
        }

        record = _run_completion(rec, state, fills, tmp_path)
        assert record is not None, "no latency record was written"
        a2f = (record.get("latency_ms") or {}).get("ack_to_fill_ms")
        assert a2f is not None, (
            "neither fill was selected, so the headline segment is lost"
        )
        assert a2f >= 0, (
            f"a fill from 12 days ago was selected again (ack_to_fill="
            f"{a2f}); the order-id match is not being used"
        )
        assert a2f < 60_000, "a sane queue/settle time is milliseconds"

    def test_a_stale_fill_with_no_id_match_is_rejected_not_reported(
        self, tmp_path
    ):
        """Rows whose id is missing fall back to side + time bound. A
        timestamp before the entry is impossible for this trade, so it
        is refused rather than published."""
        from execution import demo_recorder

        rec = demo_recorder.DemoTradeRecorder.__new__(demo_recorder.DemoTradeRecorder)
        trace = latency.LatencyTrace(symbol="BTCUSD", side="BUY")
        trace.mark_tick()
        trace.mark_guards_done()
        trace.mark_ack(order_id=555)

        now = time.time() * 1000.0
        fills = [
            {"side": "buy", "created_at": _iso(now - 86_400_000 * 12)},
        ]
        state = {
            "side": "BUY", "order_id": 555, "opened_at_epoch_ms": now - 500.0,
            "pending_latency": trace, "latency_completed": False,
        }
        record = _run_completion(rec, state, fills, tmp_path)
        a2f = (record.get("latency_ms") or {}).get("ack_to_fill_ms")
        assert a2f is None or a2f >= 0, (
            f"a 12-day-old fill was published as this trade's fill "
            f"(ack_to_fill={a2f})"
        )


def _analysis():
    """automation_decision reads symbol/price context from `analysis`."""
    return {"symbol": "BTCUSD", "regime": "TRENDING_BULL"}


def _candidate():
    """...and side/valid/execution_ready from `trade_candidate`."""
    return {
        "side": "BUY", "valid": True, "execution_ready": True,
        "strategy": "SWING", "confidence": 70,
    }


def _run_completion(recorder, state, fills, tmp_path):
    """Drive the real completion, then read the record it actually wrote.

    The real `save` is WRAPPED, not replaced: it still does
    trace.as_record() and the shipped append, so the assertions read a
    record produced by the real serialisation rather than by a test
    double. Reading back the file is also what a reader of the journal
    actually does, torn-line handling included.
    """
    import execution.latency as lat_mod

    out = tmp_path / "latency_capture.jsonl"
    original_save = lat_mod.save

    def capture(trace, path=None):
        return original_save(trace, path=str(out))

    try:
        lat_mod.save = capture
        recorder._complete_entry_latency(state, "BTCUSD", fills)
    finally:
        lat_mod.save = original_save

    rows = lat_mod.load_records(out)
    return rows[0] if rows else None


def _iso(epoch_ms):
    from datetime import datetime, timezone

    return datetime.fromtimestamp(
        epoch_ms / 1000.0, tz=timezone.utc
    ).isoformat()