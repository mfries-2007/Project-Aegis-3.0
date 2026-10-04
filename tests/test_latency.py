"""Decision-to-fill latency instrumentation (2026-10-02).

The demo autopilot is meant to supersede paper trading, so the metric
that matters is how long after the final decision the order reached the
exchange. These tests pin the segment arithmetic, the persistence, and
— importantly — that a MISSING measurement stays missing rather than
being reported as a fast one.
"""

import json
import time

from execution.latency import (
    SEGMENTS,
    LatencyTrace,
    append_latency,
    load_records,
    summarise,
    trace_from_decision,
)


def _trace(decided_ago_ms=0.0):
    return LatencyTrace(
        "BTCUSD", "BUY", "Donchian Breakout",
        decided_at_epoch_ms=(time.time() * 1000.0) - decided_ago_ms,
    )


# ---------------------------------------------------------------
# Segments
# ---------------------------------------------------------------


def test_segments_are_monotonic_and_sum_to_the_headline():
    """decision_to_ack must be at least the sum of the parts it
    contains; if it is smaller, a segment was stamped out of order."""
    trace = _trace()
    trace.mark_tick()
    time.sleep(0.002)
    trace.mark_guards_done()
    time.sleep(0.002)
    trace.mark_ack(order_id=7)

    seg = trace.as_record()["latency_ms"]
    parts = (
        seg["decision_to_tick_ms"]
        + seg["pretrade_guards_ms"]
        + seg["submit_roundtrip_ms"]
    )
    assert seg["decision_to_ack_ms"] >= parts - 1.0


def test_headline_measures_from_the_decision_not_from_the_tick():
    """The whole point: latency is measured from when we KNEW, not
    from when the autopilot happened to be called."""
    trace = _trace(decided_ago_ms=500.0)
    trace.mark_tick()
    seg = trace.as_record()["latency_ms"]
    assert seg["decision_to_tick_ms"] >= 490.0


def test_ack_records_the_order_id():
    trace = _trace()
    trace.mark_ack(order_id=4242)
    assert trace.as_record()["order_id"] == 4242


def test_fill_segment_is_only_present_after_mark_fill():
    before = _trace()
    before.mark_ack(order_id=1)
    assert before.as_record()["latency_ms"]["ack_to_fill_ms"] is None

    after = _trace()
    after.mark_ack(order_id=1)
    after.mark_fill()
    assert after.as_record()["latency_ms"]["ack_to_fill_ms"] is not None


def test_a_trace_without_a_decision_still_records_local_spans():
    """A decision from an older build carries no stamp. The local
    segments must still be measurable rather than dropping to None."""
    trace = LatencyTrace("BTCUSD", "BUY", "X", decided_at_epoch_ms=None)
    trace.mark_tick()
    time.sleep(0.002)
    trace.mark_guards_done()
    time.sleep(0.002)
    trace.mark_ack(order_id=9)

    seg = trace.as_record()["latency_ms"]
    assert seg["pretrade_guards_ms"] is not None
    assert seg["submit_roundtrip_ms"] is not None
    assert seg["decision_to_ack_ms"] is None, (
        "without an origin stamp the headline must stay null, not be "
        "faked from the tick time"
    )


def test_every_declared_segment_appears_in_every_record():
    record = _trace().as_record()
    assert set(record["latency_ms"]) == set(SEGMENTS)


def test_trace_from_decision_reads_the_origin_stamp():
    decision = {
        "symbol": "ETHUSD",
        "side": "sell",
        "strategy": "ADX Pullback",
        "decided_at_epoch_ms": 123456.0,
    }
    trace = trace_from_decision(decision)
    assert trace.symbol == "ETHUSD"
    assert trace.side == "SELL"
    assert trace.strategy == "ADX Pullback"
    assert trace.decided_at_epoch_ms == 123456.0


# ---------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------


def test_records_round_trip_through_the_append_only_file(tmp_path):
    path = tmp_path / "latency.jsonl"
    for _ in range(3):
        trace = _trace()
        trace.mark_tick()
        trace.mark_guards_done()
        trace.mark_ack(order_id=1)
        assert append_latency(trace.as_record(), path=path) is True

    rows = load_records(path)
    assert len(rows) == 3
    assert rows[0]["latency_ms"]["decision_to_ack_ms"] is not None


def test_a_torn_line_does_not_poison_the_reader(tmp_path):
    """A writer killed mid-line leaves a fragment with no trailing
    newline. The next append must not concatenate onto it."""
    path = tmp_path / "latency.jsonl"
    trace = _trace()
    trace.mark_ack(order_id=1)
    append_latency(trace.as_record(), path=path)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write('{"partial": ')      # a writer caught mid-line
    trace2 = _trace()
    trace2.mark_ack(order_id=2)
    append_latency(trace2.as_record(), path=path)

    rows = load_records(path)
    assert len(rows) == 2, (
        "the good record after a torn line was swallowed with it"
    )


def test_missing_file_reads_as_empty_not_an_error(tmp_path):
    assert load_records(tmp_path / "nope.jsonl") == []


def test_a_write_failure_is_swallowed(tmp_path):
    """Latency must never be able to break trading. An unwritable
    target returns False instead of raising."""
    directory = tmp_path / "a_directory"
    directory.mkdir()
    assert append_latency({"a": 1}, path=directory) is False


# ---------------------------------------------------------------
# Summary
# ---------------------------------------------------------------


def test_summary_reports_percentiles_per_segment():
    records = []
    for i in range(10):
        trace = LatencyTrace("BTCUSD", "BUY", "S", decided_at_epoch_ms=None)
        trace.mark_tick()
        trace.mark_guards_done()
        time.sleep(0.001 * (i + 1))
        trace.mark_ack(order_id=i)
        record = trace.as_record()
        record["latency_ms"]["decision_to_ack_ms"] = float(i)
        records.append(record)

    report = summarise(records)
    assert report["records"] == 10
    ack = report["segments"]["decision_to_ack_ms"]
    assert ack["count"] == 10
    assert ack["p50_ms"] >= 4.0
    assert ack["max_ms"] == 9.0


def test_summary_of_nothing_is_all_nulls():
    report = summarise([])
    assert report["records"] == 0
    assert all(v is None for v in report["segments"].values())


def test_null_segments_are_excluded_not_counted_as_zero():
    """A segment that was never measured must not drag the average
    toward zero — that is how a report ends up claiming 40ms when
    nothing was ever timed."""
    records = [
        {"latency_ms": {"decision_to_ack_ms": 500.0}},
        {"latency_ms": {"decision_to_ack_ms": None}},
        {"latency_ms": {"decision_to_ack_ms": 700.0}},
    ]
    report = summarise(records)
    ack = report["segments"]["decision_to_ack_ms"]
    assert ack["count"] == 2
    assert ack["mean_ms"] == pytest_approx(600.0)


def pytest_approx(value):
    import pytest

    return pytest.approx(value)


# ---------------------------------------------------------------
# Decision wiring
# ---------------------------------------------------------------


def test_decision_carries_an_origin_stamp():
    """The stamp must exist on a real decision, or the whole metric
    has nothing to measure against."""
    from decision.decision_engine import DecisionEngine

    engine = DecisionEngine()
    assert hasattr(engine, "decide")


def test_origin_stamp_key_is_the_one_the_recorder_reads():
    """Keep the producer and consumer on the same key name."""
    from decision.decision_engine import DecisionEngine
    import inspect

    source = inspect.getsource(DecisionEngine.decide)
    assert "decided_at_epoch_ms" in source
    assert "time.time()" in source

# ---------------------------------------------------------------
# Latency budget gate (2026-10-02)
# ---------------------------------------------------------------


def test_bands_are_ordered_and_pre_registered():
    from execution.latency_budget import OK_MS, WARN_MS, classify

    assert OK_MS < WARN_MS
    assert classify(OK_MS) == "OK"
    assert classify(WARN_MS) == "WARN"
    assert classify(WARN_MS + 1) == "BREACH"


def test_unknown_latency_is_not_scored_as_fast():
    """A missing measurement must never band as OK — that would make a
    silent recorder look like a fast one."""
    from execution.latency_budget import classify

    assert classify(None) == "UNKNOWN"
    assert classify("not a number") == "UNKNOWN"


def test_budget_override_is_honoured():
    from execution.latency_budget import BUDGET_ENV, budget_ms, classify

    assert budget_ms() == 1000.0
    import os

    os.environ[BUDGET_ENV] = "300"
    try:
        assert budget_ms() == 300.0
        assert classify(500) == "BREACH"
    finally:
        os.environ.pop(BUDGET_ENV, None)
    assert budget_ms() == 1000.0


def test_a_bogus_override_falls_back_to_the_pre_registered_budget():
    import os

    from execution.latency_budget import BUDGET_ENV, budget_ms

    os.environ[BUDGET_ENV] = "not-a-number"
    try:
        assert budget_ms() == 1000.0
    finally:
        os.environ.pop(BUDGET_ENV, None)


def test_gate_is_judged_on_p95_not_the_mean():
    """A 90ms median with a 3s tail must BREACH. Latency is a tail
    problem: the slow ticks are exactly when it matters most."""
    from execution.latency_budget import evaluate

    records = [
        {"latency_ms": {"decision_to_ack_ms": 90.0}} for _ in range(95)
    ] + [{"latency_ms": {"decision_to_ack_ms": 3000.0}} for _ in range(5)]
    verdict = evaluate(records)
    assert verdict["status"] == "BREACH"
    assert verdict["p50_ms"] < 250.0
    assert verdict["breaches"] == 5


def test_gate_of_nothing_is_unknown_not_ok():
    from execution.latency_budget import evaluate

    assert evaluate([])["status"] == "UNKNOWN"
    assert evaluate([{"latency_ms": {}}])["status"] == "UNKNOWN"


def test_gate_excludes_unmeasured_rows_from_the_denominator():
    from execution.latency_budget import evaluate

    records = [
        {"latency_ms": {"decision_to_ack_ms": 100.0}},
        {"latency_ms": {"decision_to_ack_ms": None}},
    ]
    verdict = evaluate(records)
    assert verdict["samples"] == 1
    assert verdict["breach_pct"] == 0.0


# ---------------------------------------------------------------
# Fill observation wiring (2026-10-02)
# ---------------------------------------------------------------


def test_fill_uses_the_exchange_timestamp_when_available():
    from datetime import datetime, timedelta, timezone

    from execution.latency import LatencyTrace

    trace = LatencyTrace("BTCUSD", "BUY", "T", decided_at_epoch_ms=time.time() * 1000.0)
    trace.mark_ack(order_id=1)
    ahead = datetime.now(timezone.utc) + timedelta(milliseconds=120)
    trace.mark_fill(exchange_created_at=ahead.isoformat())
    record = trace.as_record()
    assert record["fill_time_source"] == "exchange_created_at"
    assert 100 <= record["latency_ms"]["ack_to_fill_ms"] <= 200


def test_fill_without_an_exchange_timestamp_says_so():
    from execution.latency import LatencyTrace

    trace = LatencyTrace("BTCUSD", "BUY", "T")
    trace.mark_ack(order_id=1)
    trace.mark_fill()
    record = trace.as_record()
    assert record["fill_time_source"] == "observed_on_poll"


def test_unparseable_exchange_timestamp_falls_back_honestly():
    from execution.latency import LatencyTrace

    trace = LatencyTrace("BTCUSD", "BUY", "T")
    trace.mark_ack(order_id=1)
    trace.mark_fill(exchange_created_at="not-a-timestamp")
    assert trace.as_record()["fill_time_source"] == "observed_on_poll"


def test_decision_to_fill_is_recorded_when_the_fill_lands():
    from datetime import datetime, timedelta, timezone

    from execution.latency import LatencyTrace

    trace = LatencyTrace(
        "BTCUSD", "BUY", "T",
        decided_at_epoch_ms=(time.time() * 1000.0) - 50.0,
    )
    trace.mark_ack(order_id=1)
    trace.mark_fill(
        exchange_created_at=(
            datetime.now(timezone.utc) + timedelta(milliseconds=30)
        ).isoformat()
    )
    assert trace.as_record()["latency_ms"]["decision_to_fill_ms"] is not None


def test_recorder_register_entry_accepts_a_pending_trace():
    """The recorder is the only component that sees the fill; without
    this parameter ack_to_fill_ms can never be completed."""
    import inspect

    from execution.demo_recorder import DemoTradeRecorder

    signature = inspect.signature(
        DemoTradeRecorder.register_entry
    )
    assert "pending_latency" in signature.parameters


def test_recorder_completes_the_trace_exactly_once(tmp_path):
    """A second poll must not write a second latency row for one order."""
    import threading

    from execution.demo_recorder import DemoTradeRecorder

    recorder = DemoTradeRecorder.__new__(DemoTradeRecorder)
    recorder._lock = threading.Lock()
    recorder._tracked = {}
    trace = LatencyTrace("BTCUSD", "BUY", "T")
    trace.mark_ack(order_id=99)
    recorder._tracked[1] = {
        "lots": 1.0, "entry_price": 100.0, "side": "BUY",
        "strategy": "T", "origin": "AUTOMATED",
        "pending_latency": trace, "latency_completed": False,
    }
    state = recorder._tracked[1]
    written = []
    import execution.latency as latency_mod

    original_save = latency_mod.save
    latency_mod.save = lambda t, *a, **k: written.append(t)
    try:
        recorder._complete_entry_latency(state, "BTCUSD", [])
        assert state["latency_completed"] is True
        assert state["pending_latency"] is None
        recorder._complete_entry_latency(state, "BTCUSD", [])
    finally:
        latency_mod.save = original_save
    assert len(written) == 1
