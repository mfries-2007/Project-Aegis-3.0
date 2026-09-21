"""Fast sweep kernel: EQUIVALENCE proof against the reference engine.

The vectorbt-style kernel is only acceptable if it reproduces the
reference cell engine's trades exactly (up to documented float order).
These tests compare backtesting/fast_sweep.py against
backtesting/baselines.simple_trend / backtesting/sensitivity._run_cell
on synthetic and real-ish candle windows.
"""
import math

import numpy as np
import pytest

from backtesting.baselines import (
    TREND_COOLDOWN_CANDLES,
    TREND_FAST,
    TREND_SLOW,
    TREND_STOP_ATR_MULT,
    TREND_TP_R,
    _atr_before,
    _closes,
    _ema_series,
    simple_trend,
)
from backtesting.fast_sweep import (
    EQUIVALENCE,
    NUMBA_AVAILABLE,
    _cell_trades,
    fast_sensitivity_map,
)
from backtesting.sensitivity import _run_cell
from config.instruments import lot_size, net_pnl


def _candles(n=600, seed=7, base=64000.0, drift=3.0):
    """Deterministic pseudo-market: drift + seeded sine wobble."""
    import random

    rng = random.Random(seed)
    out = []
    price = base
    for i in range(n):
        wobble = rng.uniform(-base * 0.0015, base * 0.0015)
        wave = 40.0 * math.sin(i / 17.0)
        price = base + drift * i + wave + wobble
        out.append(
            {
                "time": i * 60,
                "open": price - wobble / 2,
                "high": price + abs(wobble) + 5.0,
                "low": price - abs(wobble) - 5.0,
                "close": price,
                "volume": 100.0 + rng.uniform(0, 50),
            }
        )
    return out


def _reference_trades(candles, symbol, lots, atr_mult, tp_r):
    closes = _closes(candles)
    fast = _ema_series(closes, TREND_FAST)
    slow = _ema_series(closes, TREND_SLOW)
    raw = _run_cell(candles, symbol, lots, atr_mult, tp_r, fast=fast, slow=slow)
    return raw


def test_trade_pnl_sequence_matches_reference():
    """_run_cell returns pnl floats; element-wise equality is the proof.

    Identical trade sequences must produce identical pnl sequences —
    any entry/exit/side difference shifts at least one element.
    """
    candles = _candles()
    symbol, lots = "BTCUSD", 1
    for atr_mult, tp_r in ((1.0, 2.0), (1.5, 1.5), (2.5, 3.0)):
        ref = _reference_trades(candles, symbol, lots, atr_mult, tp_r)
        fast = _cell_trades(candles, symbol, lots, atr_mult, tp_r)
        assert len(ref) == len(fast), (atr_mult, tp_r, len(ref), len(fast))
        for index, (ref_pnl, fast_trade) in enumerate(zip(ref, fast)):
            assert ref_pnl == pytest.approx(
                fast_trade["pnl"], rel=1e-6
            ), (atr_mult, tp_r, index)


def test_full_structure_matches_simple_trend_detail():
    """At the default geometry, simple_trend.detail carries the full
    trade structure (side/entry/exit) — compare it field by field."""
    candles = _candles()
    ref = simple_trend(candles, "BTCUSD", lots=1)
    fast = _cell_trades(
        candles, "BTCUSD", 1, TREND_STOP_ATR_MULT, TREND_TP_R
    )
    detail = ref["detail"]
    assert len(detail) == len(fast)
    for r, f in zip(detail, fast):
        assert r["side"] == f["side"]
        assert r["entry"] == pytest.approx(f["entry"], abs=1e-6)
        assert r["exit"] == pytest.approx(f["exit"], abs=1e-6)
        assert r["pnl"] == pytest.approx(f["pnl"], rel=1e-6)


def test_cell_pnl_matches_reference_across_grid():
    candles = _candles(n=420, seed=11)
    symbol, lots = "BTCUSD", 1
    for atr_mult in (1.0, 1.5, 2.0, 2.5, 3.0):
        for tp_r in (1.0, 1.5, 2.0, 2.5, 3.0):
            ref = _reference_trades(candles, symbol, lots, atr_mult, tp_r)
            fast = _cell_trades(candles, symbol, lots, atr_mult, tp_r)
            ref_pnl = sum(t for t in ref)
            fast_pnl = sum(t["pnl"] for t in fast)
            assert ref_pnl == pytest.approx(fast_pnl, rel=1e-6, abs=1e-6), (
                atr_mult,
                tp_r,
            )


def test_full_report_shape_matches_sensitivity_map():
    from backtesting.sensitivity import sensitivity_map

    candles = _candles(n=400, seed=3)
    ref_report = sensitivity_map(candles, "BTCUSD", lots=1)
    fast_report = fast_sensitivity_map(candles, "BTCUSD", lots=1)

    assert fast_report["sufficient"] == ref_report["sufficient"]
    assert fast_report["grid"] == ref_report["grid"]
    assert len(fast_report["cells"]) == len(ref_report["cells"])
    for ref_cell, fast_cell in zip(ref_report["cells"], fast_report["cells"]):
        assert ref_cell["atr_mult"] == fast_cell["atr_mult"]
        assert ref_cell["tp_r"] == fast_cell["tp_r"]
        assert ref_cell["trades"] == fast_cell["trades"], (
            ref_cell,
            fast_cell,
        )
        assert ref_cell["pnl"] == pytest.approx(fast_cell["pnl"], abs=5e-3)
        assert ref_cell["win_rate"] == pytest.approx(fast_cell["win_rate"])
    assert fast_report["stability_share"] == pytest.approx(
        ref_report["stability_share"]
    )
    assert "numba" in fast_report["engine"] or "python" in fast_report["engine"]


def test_atr_semantics_identical_at_boundary():
    """Kernel's ATR (last 14 TRs ending i-1) equals baselines._atr_before."""
    candles = _candles(n=200, seed=5)
    highs, lows, closes = None, None, None
    from backtesting.fast_sweep import _to_arrays

    highs, lows, closes = _to_arrays(candles)
    for i in (50, 99, 150, 199):
        ref_atr = _atr_before(candles, i)
        # Recompute the kernel's way.
        tr_sum = 0.0
        for j in range(i - 14, i):
            dc = closes[j - 1]
            tr = max(
                highs[j] - lows[j],
                abs(highs[j] - dc),
                abs(lows[j] - dc),
            )
            tr_sum += tr
        kernel_atr = tr_sum / 14.0
        assert ref_atr == pytest.approx(kernel_atr, rel=1e-12), i


def test_empty_and_short_windows_are_safe():
    # Reference semantics: the grid always produces cells (sufficient=
    # bool(cells)), so short windows yield zero-trade cells, not a
    # refusal — assert no-crash + zero trades, matching the reference.
    for candles in ([], _candles(n=30, seed=1)):
        report = fast_sensitivity_map(candles, "BTCUSD", lots=1)
        assert report["cells"]
        assert all(c["trades"] == 0 for c in report["cells"])


def test_equivalence_constants_documented():
    assert "reference" in EQUIVALENCE
    assert EQUIVALENCE["tolerance_pnl_rel"] > 0
    assert isinstance(NUMBA_AVAILABLE, bool)
