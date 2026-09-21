"""Fast parameter-sweep kernel (vectorbt's lesson, equivalence-first).

vectorbt's speed comes from operating on arrays instead of looping over
per-candle Python objects with interpreted overhead. AEGIS cannot swap
engines (the decision loop's value is the fee wall, gates, and
confidence layers — order-flow-like logic vectorbt does not model),
but RESEARCH sweeps can copy its shape.

This module reimplements sensitivity.py's cell engine (the
simple_trend family: EMA20/50 direction, rolling 14-bar ATR stop,
R-multiple target, cooldown) over contiguous float64 arrays with a
numba nopython kernel. Equivalence discipline:

Identical to the reference engine (backtesting/baselines.py +
backtesting/sensitivity.py):
- Decision sequence: same entry/exit rules, same cooldown, same
  conservative stop-wins-when-both-hit rule, same end-of-window
  liquidation, same fee model via config.instruments.net_pnl.
- ATR semantics: _atr_before averages the LAST 14 TRs of the 15-candle
  window ending at index-1. The window's first TR (which the reference
  computes as high-low because its slice-local predecessor is outside
  the window) is EXCLUDED from the average — the kernel replicates
  exactly this: 14 TRs for candles (i-14 .. i-1), each using closes
  of j-1.
- EMA seed = first value, alpha = 2/(span+1); entry at candle close.

Documented difference (float order only):
- The reference sums TRs in Python list order; the kernel accumulates
  in array order. IEEE-754 addition is not associative, so cell PnL
  may differ in the ~1e-9 relative range. The equivalence test asserts
  trade STRUCTURE (count, sides, entries/exits within price tolerance)
  and PnL within tolerance — not bit equality.

The numba path is used when numba is importable; otherwise the same
kernel body runs as plain Python over arrays (still leaner than the
object loop because all series are precomputed). Advisory research
only; never changes execution.
"""

from __future__ import annotations

import numpy as np

try:  # pragma: no cover - exercised only when numba is installed
    from numba import njit

    NUMBA_AVAILABLE = True
except ImportError:  # pragma: no cover
    NUMBA_AVAILABLE = False

    def njit(*args, **kwargs):
        def wrap(func):
            return func

        return wrap


from backtesting.baselines import (
    TREND_COOLDOWN_CANDLES,
    TREND_FAST,
    TREND_SLOW,
)
from config.instruments import lot_size, net_pnl

EQUIVALENCE = {
    "reference": "backtesting.baselines / backtesting.sensitivity",
    "tolerance_pnl_rel": 1e-7,
    "tolerance_price_abs": 1e-6,
    "float_note": (
        "TR accumulation order differs from the reference; cell PnL may "
        "differ at ~1e-9 relative. Equivalence is asserted on trade "
        "structure, not bit equality."
    ),
}


def _to_arrays(candles):
    """(highs, lows, closes) float64 arrays from candle dicts."""
    n = len(candles)
    highs = np.empty(n, dtype="float64")
    lows = np.empty(n, dtype="float64")
    closes = np.empty(n, dtype="float64")
    for i, candle in enumerate(candles):
        highs[i] = float(candle.get("high") or 0.0)
        lows[i] = float(candle.get("low") or 0.0)
        closes[i] = float(candle.get("close") or 0.0)
    return highs, lows, closes


def _ema_series(values, span):
    """Same seed and alpha as baselines._ema_series, over an array."""
    if not len(values):
        return values
    alpha = 2.0 / (span + 1.0)
    out = np.empty_like(values)
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


@njit(cache=True)
def _cell_kernel(highs, lows, closes, fast, slow, atr_mult, tp_r,
                 slow_start, cooldown):
    """One grid cell over arrays; returns entry/exit/side trade buffers.

    Mirrors sensitivity._run_cell exactly (see module docstring). Sides:
    +1 BUY, -1 SELL. Trade buffers are preallocated (numba-safe); the
    valid count is returned last.
    """
    n = closes.shape[0]
    max_trades = n
    t_entry = np.empty(max_trades, dtype="float64")
    t_exit = np.empty(max_trades, dtype="float64")
    t_side = np.empty(max_trades, dtype="int64")
    count = 0

    position = 0  # 0 flat, +1 long, -1 short
    stop = 0.0
    target = 0.0
    entry = 0.0
    cooldown_until = 0

    for i in range(slow_start, n):
        high = highs[i]
        low = lows[i]
        close = closes[i]

        if position != 0:
            if position == 1:
                hit_stop = low <= stop
                hit_target = high >= target
            else:
                hit_stop = high >= stop
                hit_target = low <= target
            if hit_stop or hit_target:
                exit_price = stop if hit_stop else target
                t_entry[count] = entry
                t_exit[count] = exit_price
                t_side[count] = position
                count += 1
                position = 0
                cooldown_until = i + cooldown
                if count >= max_trades:
                    break
                continue

        if position == 0 and i >= cooldown_until and i >= 15:
            # ATR14 ending at i-1: mean of the 14 TRs of candles
            # (i-14 .. i-1), each TR using the previous candle's close —
            # the same 14 values baselines._atr_before averages (its
            # 15-candle window's first TR is excluded there too).
            tr_sum = 0.0
            for j in range(i - 14, i):
                dc = closes[j - 1]
                tr = highs[j] - lows[j]
                alt_a = abs(highs[j] - dc)
                alt_b = abs(lows[j] - dc)
                if alt_a > tr:
                    tr = alt_a
                if alt_b > tr:
                    tr = alt_b
                tr_sum += tr
            atr = tr_sum / 14.0

            if atr > 0.0:
                if fast[i] > slow[i]:
                    position = 1
                    entry = close
                    stop = entry - atr_mult * atr
                    target = entry + tp_r * (entry - stop)
                else:
                    position = -1
                    entry = close
                    stop = entry + atr_mult * atr
                    target = entry - tp_r * (stop - entry)

    if position != 0:
        t_entry[count] = entry
        t_exit[count] = closes[n - 1]
        t_side[count] = position
        count += 1

    return t_entry[:count], t_exit[:count], t_side[:count]


def _prepare(candles, symbol, lots):
    arrays = _to_arrays(candles)
    highs, lows, closes = arrays
    fast = _ema_series(closes, TREND_FAST)
    slow = _ema_series(closes, TREND_SLOW)
    quantity = int(lots) * lot_size(symbol)
    return arrays, fast, slow, quantity


def _run_cell_arrays(highs, lows, closes, fast, slow, atr_mult, tp_r,
                     quantity, symbol):
    entries, exits, sides = _cell_kernel(
        highs, lows, closes, fast, slow,
        float(atr_mult), float(tp_r),
        TREND_SLOW, TREND_COOLDOWN_CANDLES,
    )
    trades = []
    for entry, exit_price, side in zip(entries, exits, sides):
        side_label = "BUY" if side == 1 else "SELL"
        trades.append(
            {
                "side": side_label,
                "entry": float(entry),
                "exit": float(exit_price),
                "pnl": net_pnl(
                    symbol, side_label,
                    float(entry), float(exit_price), quantity,
                ),
            }
        )
    return trades


def _cell_trades(candles, symbol, lots, atr_mult, tp_r, prepared=None):
    """Trade dicts (side/entry/exit/pnl) for one cell, reference shape.

    No exit_reason: the kernel does not carry stop/target out, and no
    consumer of the sweep needs it (pnl/wr/PF/PSR are exit-agnostic).
    """
    if prepared is None:
        prepared = _prepare(candles, symbol, lots)
    arrays, fast, slow, quantity = prepared
    highs, lows, closes = arrays
    return _run_cell_arrays(
        highs, lows, closes, fast, slow, atr_mult, tp_r, quantity, symbol
    )


def fast_sensitivity_map(candles, symbol, lots=1, atr_mults=None, tp_rs=None):
    """Sweep the same grid as sensitivity.sensitivity_map, fast.

    Returns the SAME report shape (cells, best_cell, best_cell_dsr via
    the reference DSR module, stability_share) so callers can delegate
    without changing their consumers.
    """
    from backtesting.deflated_sharpe import (
        probabilistic_sharpe,
        deflated_sharpe,
    )

    atr_mults = tuple(
        float(m) for m in (atr_mults or (1.0, 1.5, 2.0, 2.5, 3.0))
    )
    tp_rs = tuple(float(r) for r in (tp_rs or (1.0, 1.5, 2.0, 2.5, 3.0)))

    (highs, lows, closes), fast, slow, quantity = _prepare(
        candles, symbol, lots
    )

    cells = []
    for atr_mult in atr_mults:
        for tp_r in tp_rs:
            trades = _run_cell_arrays(
                highs, lows, closes, fast, slow, atr_mult, tp_r,
                quantity, symbol,
            )
            pnls = [t["pnl"] for t in trades]
            n = len(pnls)
            pnl = sum(pnls)
            wins = sum(1 for p in pnls if p > 0)
            gross_win = sum(p for p in pnls if p > 0)
            gross_loss = -sum(p for p in pnls if p < 0)
            psr = probabilistic_sharpe(pnls)
            cells.append(
                {
                    "atr_mult": atr_mult,
                    "tp_r": tp_r,
                    "trades": n,
                    "pnl": round(pnl, 4),
                    "win_rate": round(100.0 * wins / n, 2) if n else 0.0,
                    "profit_factor": (
                        round(gross_win / gross_loss, 3)
                        if gross_loss > 0
                        else None
                    ),
                    "sharpe_per_trade": psr.get("sharpe_per_trade"),
                    "prob_sharpe_above_zero": psr.get(
                        "prob_true_sharpe_above_benchmark"
                    ),
                }
            )

    trial_sharpes = [
        c["sharpe_per_trade"] for c in cells if c["sharpe_per_trade"]
    ]
    best = max(cells, key=lambda c: c["pnl"]) if cells else None

    best_dsr = None
    if best is not None:
        best_trades = _cell_trades(
            candles, symbol, lots, best["atr_mult"], best["tp_r"],
            prepared=((highs, lows, closes), fast, slow, quantity),
        )
        best_dsr = deflated_sharpe(
            [t["pnl"] for t in best_trades], trial_sharpes
        )

    profitable = sum(1 for c in cells if c["pnl"] > 0)
    return {
        "sufficient": bool(cells),
        "grid": {"atr_mults": list(atr_mults), "tp_rs": list(tp_rs)},
        "cells": cells,
        "best_cell": best,
        "best_cell_dsr": best_dsr,
        "stability_share": round(100.0 * profitable / len(cells), 1)
        if cells
        else 0.0,
        "engine": (
            "fast_sweep (numba)" if NUMBA_AVAILABLE else "fast_sweep (python)"
        ),
        "note": (
            "stability_share = % of grid cells with pnl > 0; vectorbt-"
            "style array kernel, equivalence-tested against the "
            "reference engine"
        ),
    }
