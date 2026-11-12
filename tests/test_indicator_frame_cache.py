"""The shared candle frame / close Series must never serve a stale window.

One analysis pass asks for the same 1000-bar window from adx, bollinger, vwap,
momentum and the close-Series callers. The cache that shares that work keys on
id(candles), which is only safe with two guards: the entry keeps the list it was
built from and refuses to answer for any other object, and the content signature
covers the interior as well as the edges. A stale hit would corrupt every
signal silently, so each guard is pinned here on its own.
"""

import gc

import pandas as pd

from indicators.utils import _CLOSES, _FRAMES, _signature, candle_frame, close_series


def _window(count=40, base=100.0, step=60):
    rows = []
    price = base
    for i in range(count):
        price += 0.5
        rows.append({
            "time": 1_700_000_000 + i * step,
            "open": price - 0.25,
            "high": price + 0.5,
            "low": price - 0.5,
            "close": price,
            "volume": 10.0 + i,
        })
    return rows


def setup_function(_):
    _FRAMES.clear()
    _CLOSES.clear()


def test_same_list_reuses_one_build():
    rows = _window()

    frame = candle_frame(rows)
    series = close_series(rows)

    assert candle_frame(rows) is frame, "a second caller rebuilt the frame"
    assert close_series(rows) is series, "a second caller rebuilt the close Series"
    assert len(frame) == 40
    assert frame["close"].iloc[-1] == series.iloc[-1]


def test_changed_tail_bar_recomputes():
    rows = _window()
    before_frame = candle_frame(rows)
    before_series = close_series(rows)
    assert before_series.iloc[-1] == rows[-1]["close"]

    rows[-1]["close"] = rows[-1]["close"] + 5.0
    rows[-1]["high"] = rows[-1]["high"] + 5.0

    after_frame = candle_frame(rows)
    after_series = close_series(rows)

    assert after_frame is not before_frame, "tail-bar change reused the old frame"
    assert after_series is not before_series, "tail-bar change reused the old Series"
    assert after_series.iloc[-1] == rows[-1]["close"]
    assert before_series.iloc[-1] != after_series.iloc[-1]

    # A new bar (length + tail change) must also miss.
    rows.append(dict(rows[-1], time=rows[-1]["time"] + 60, close=rows[-1]["close"] + 1))
    assert candle_frame(rows) is not after_frame
    assert len(candle_frame(rows)) == 41


def test_same_length_different_interiors_do_not_collide():
    """Same count, same first/last timestamp, same tail bar -- different middle."""
    a = _window()
    b = [dict(c) for c in a]
    for candle in b[5:35]:
        candle["close"] += 3.0        # interior only; edges and tail untouched
        candle["high"] += 3.0
        candle["low"] += 3.0

    assert len(a) == len(b)
    assert a[0]["time"] == b[0]["time"] and a[-1]["time"] == b[-1]["time"]
    assert a[-1]["close"] == b[-1]["close"] and a[-1]["high"] == b[-1]["high"]

    frame_a = candle_frame(a)
    frame_b = candle_frame(b)

    assert frame_b is not frame_a, "a different interior was served the cached frame"
    assert not frame_a["close"].equals(frame_b["close"])
    assert frame_b["close"].iloc[10] == b[10]["close"]
    assert frame_a["close"].iloc[10] == a[10]["close"]

    assert close_series(b).iloc[10] == b[10]["close"]
    assert close_series(a).iloc[10] == a[10]["close"]

    # The hard case: the SAME list, same length, same edges and tail, interior
    # rewritten in place. Only a signature that samples the interior can see it.
    frame_before = candle_frame(a)
    for candle in a[5:35]:
        candle["close"] += 1.0
    after = candle_frame(a)
    assert after is not frame_before, "interior rewrite reused the cached frame"
    assert after["close"].iloc[10] == a[10]["close"]
    assert _signature(a) != _signature(b), "interiors share a signature"

    # And a stale entry parked under a live list's id with matching edges.
    _FRAMES[id(b)] = (b, _signature(a), frame_a)
    assert candle_frame(b) is not frame_a


def test_recycled_id_cannot_return_a_stale_frame():
    """The entry stores its own list, so an id() freed and reused misses."""
    original = _window()
    stale = candle_frame(original)

    # The worst case, deterministically: a stale entry sitting under another
    # list's id, holding a different list and a signature that would pass.
    recycled = _window(base=200.0)
    _FRAMES[id(recycled)] = (original, _signature(recycled), stale)

    served = candle_frame(recycled)
    assert served is not stale, "recycled id handed back another list's frame"
    assert served["close"].iloc[0] == recycled[0]["close"]
    assert close_series(recycled).iloc[0] == recycled[0]["close"]

    # And for real: drop a cached list, collect, and rebuild at whatever id the
    # allocator hands back next.
    probe = _window(base=50.0)
    candle_frame(probe)
    freed_id = id(probe)
    del probe
    gc.collect()
    replacement = _window(base=300.0)
    reused = id(replacement) == freed_id
    served = candle_frame(replacement)
    assert served is not stale, f"recycled id ({reused=}) served a stale frame"
    assert served["close"].iloc[0] == replacement[0]["close"]
