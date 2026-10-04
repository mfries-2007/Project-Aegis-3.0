"""The FVG detector's windowed ordering must be a true no-op.

`FVGDetector.detect` used to scan the WHOLE candle archive on every
call (`all("time" in candle for candle in candles)`) only to keep the
last 30 rows. In a 3000-candle backtest slice that one generator was
3,011,098 calls and 1.96 s - 2.5% of the run - spent deciding how to
order 30 rows.

`ordered_window()` takes the window first and scans only the window,
but ONLY when the window is already in non-decreasing time order.
Everything else falls back to the original full-archive sort.

That is legitimate only if both implementations agree on every input.
These tests pin that agreement directly: `original_window()` below is
the pre-optimisation code, verbatim, and every case asserts the two
return the same rows.
"""

import random

from decision.structure.fvg_detector import WINDOW, ordered_window


def original_window(candles):
    """The pre-optimisation ordering, verbatim."""
    if all("time" in candle for candle in candles):
        candles = sorted(candles, key=lambda c: c["time"])
    return candles[-WINDOW:]


def _make(n, start=0, step=60, with_time=True, seed=0):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        base = start + i * step
        row = {
            "open": float(base),
            "high": base + rng.uniform(1, 40),
            "low": base - rng.uniform(1, 40),
            "close": base + rng.uniform(-5, 5),
            "volume": rng.uniform(10, 500),
        }
        if with_time:
            row["time"] = base
        rows.append(row)
    return rows


def _shuffled(n, seed):
    rows = _make(n, seed=seed)
    random.Random(seed).shuffle(rows)
    return rows


def _mixed(n):
    rows = _make(n)
    for i in range(0, n, 7):
        rows[i].pop("time", None)
    return rows


def _only_tail_has_no_time(n):
    """Every row has time except inside the final window.

    This is the adversarial case the fast path must reject: the window
    check fails, and the full-archive scan also fails, so the original
    falls through to "preserve supplied order" - which is a different
    window than the fast path would have taken.
    """
    rows = _make(n)
    for row in rows[-WINDOW:]:
        row.pop("time", None)
    return rows


def _tail_reversed(n):
    rows = _make(n)
    rows[-WINDOW:] = list(reversed(rows[-WINDOW:]))
    return rows


def _dupes(n):
    return _make(n, step=0)


CASES = {
    "sorted_60": lambda: _make(60),
    "sorted_400": lambda: _make(400),
    "sorted_29": lambda: _make(29),
    "sorted_30": lambda: _make(30),
    "sorted_31": lambda: _make(31),
    "reversed_all": lambda: list(reversed(_make(200))),
    "shuffled_300": lambda: _shuffled(300, 7),
    "shuffled_500": lambda: _shuffled(500, 13),
    "no_time_any": lambda: _make(200, with_time=False),
    "mixed_time": lambda: _mixed(120),
    "tail_lacks_time": lambda: _only_tail_has_no_time(200),
    "tail_reversed": lambda: _tail_reversed(200),
    "duplicate_times": lambda: _dupes(120),
    "single": lambda: _make(1),
    "empty": lambda: [],
}


def test_window_matches_the_original_on_every_shape():
    """The whole point: identical rows, always."""
    mismatches = []
    for name, build in CASES.items():
        candles = build()
        expected = original_window(list(candles))
        actual = ordered_window(list(candles))
        if actual != expected:
            mismatches.append(
                f"{name}:\n    expected {[c.get('time') for c in expected[:6]]}"
                f"\n    actual   {[c.get('time') for c in actual[:6]]}"
            )
    assert mismatches == [], "\n".join(mismatches)


def test_randomised_differential():
    """Fuzz it: random lengths, orderings and time layouts."""
    rng = random.Random(2026)
    for trial in range(400):
        n = rng.randint(0, 260)
        rows = _make(n, step=rng.choice([0, 1, 60, 900]))
        style = rng.choice(["asis", "shuffle", "reverse", "tail_reverse"])
        if style == "shuffle":
            rng.shuffle(rows)
        elif style == "reverse":
            rows.reverse()
        elif style == "tail_reverse":
            tail = rows[-WINDOW:]
            rng.shuffle(tail)
            rows[-WINDOW:] = tail
        if rng.random() < 0.3:
            for row in rng.sample(rows, k=min(len(rows), rng.randint(1, 5))):
                row.pop("time", None)
        assert ordered_window(list(rows)) == original_window(list(rows)), (
            f"trial {trial} (n={n}, style={style}) diverged"
        )


def test_ordered_input_takes_the_cheap_path():
    """Prove the optimisation actually engages, so the diffs above bite.

    Timed rather than monkeypatched: the fast path must scan 30 rows,
    the slow path the whole archive. On a large archive that is a
    three-order-of-magnitude difference and cannot be noise.
    """
    import time

    big = _make(60_000)
    ordered_window(big)  # warm

    start = time.perf_counter()
    for _ in range(20):
        ordered_window(big)
    fast = time.perf_counter() - start

    def slow(candles):
        if all("time" in candle for candle in candles):
            candles = sorted(candles, key=lambda c: c["time"])
        return candles[-WINDOW:]

    start = time.perf_counter()
    for _ in range(20):
        slow(big)
    archive = time.perf_counter() - start

    assert fast < archive / 4, (
        f"fast path {fast:.4f}s vs archive scan {archive:.4f}s - "
        f"the optimisation is not engaging"
    )
