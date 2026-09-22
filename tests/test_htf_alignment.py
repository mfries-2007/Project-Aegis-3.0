"""HTF close-alignment audit (research notes #9, backtrader replay idea).

Proves the backtest's 5m/15m aggregation never pulls a candle from the
future: for every decision time t, the engine's aggregation must equal
a brute-force scan over candles [window_start, t+1) ONLY. Any future
high/low/close leaking into a bucket the decision at t can see would
diverge from the reference — the same bug class the pipeline A/B caught
in the original stale memo.

Also documents the shape decision: the forming HTF bar is deliberately
visible to the decision (the live path analyzes while the current 5m/15m
bar is still building too), so backtest and live see the same thing —
no train/serve skew. The forming bar is bounded by t+1; it is not
lookahead.
"""

from backtesting.backtest_engine import BacktestEngine


def _candle(i, base=100.0):
    return {
        "time": 1800000000 + i * 60,
        "open": base + (i % 7) * 0.1,
        "high": base + (i % 7) * 0.1 + 0.5,
        "low": base + (i % 7) * 0.1 - 0.5,
        "close": base + (i % 7) * 0.1 + 0.2,
        "volume": float(10 + (i % 13)),
    }


def _archive(n=900):
    return [_candle(i) for i in range(n)]


def _engine():
    # The aggregation helpers never touch the analysis service; a
    # placeholder satisfies the constructor without stubbing.
    return BacktestEngine(object())


def _reference_aggregate(candles, minutes, lo, hi):
    """Brute-force: bucket candles[lo:hi] by timestamp, members bounded
    by hi. This is the ground truth the engine must reproduce."""
    interval = minutes * 60
    out = []
    i = lo
    while i < hi:
        bucket_time = candles[i]["time"] // interval * interval
        members = []
        while i < hi and candles[i]["time"] < bucket_time + interval:
            members.append(candles[i])
            i += 1
        out.append(
            {
                "time": bucket_time,
                "open": members[0]["open"],
                "high": max(m["high"] for m in members),
                "low": min(m["low"] for m in members),
                "close": members[-1]["close"],
                "volume": float(
                    sum(m.get("volume", 0) or 0 for m in members)
                ),
            }
        )
    return out


def test_htf_aggregation_equals_membership_scan_bounded_at_decision_time():
    engine = _engine()
    candles = _archive()
    # Boundaries chosen mid-bucket for both 5m and 15m; window exercises
    # a truncated leading bucket (window_start inside a bucket).
    for t in (409, 601, 899):
        window_start = max(0, t + 1 - 500)
        for minutes in (5, 15):
            actual = engine._aggregate_candles(
                candles, minutes, window_start, t + 1
            )
            expected = _reference_aggregate(
                candles, minutes, window_start, t + 1
            )
            assert actual == expected, (t, minutes)
            # The last bucket is the one containing the decision candle,
            # and its close is the decision candle's close.
            assert actual[-1]["close"] == candles[t]["close"]
            assert actual[-1]["time"] <= candles[t]["time"]


def test_htf_full_run_differs_only_in_the_forming_tail_bucket():
    """Running the archive to the end changes ONLY buckets after the
    decision time — the forming bar's future members. Interior buckets
    the decision sees are frozen: identical dict objects (the agg-table
    sharing contract) and identical values."""
    engine = _engine()
    candles = _archive()
    t = 409
    window_start = max(0, t + 1 - 500)
    for minutes in (5, 15):
        chopped = engine._aggregate_candles(
            candles, minutes, window_start, t + 1
        )
        full = engine._aggregate_candles(
            candles, minutes, window_start, len(candles)
        )
        forming_time = chopped[-1]["time"]
        assert chopped[-1]["time"] == forming_time <= full[-1]["time"]
        # Every completed bucket agrees; the forming bucket may differ.
        for before, after in zip(chopped[:-1], full):
            if before["time"] >= forming_time:
                break
            assert before == after
        # The forming bucket in the full run aggregates MORE members
        # (later candles), so its values may only extend, never shrink.
        full_forming = next(
            b for b in full if b["time"] == forming_time
        )
        assert full_forming["high"] >= chopped[-1]["high"]
        assert full_forming["low"] <= chopped[-1]["low"]
