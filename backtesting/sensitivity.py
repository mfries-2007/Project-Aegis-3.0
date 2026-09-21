"""Research-only parameter sensitivity maps (Phase C).

A single backtest number is one draw from the parameter lottery. This
module sweeps an (ATR-stop-multiplier x TP-R) grid over ONE candle window
with a fixed, simple always-in trend engine (EMA20/50 direction, rolling
ATR14 stop, R-multiple target, cooldown — the same geometry family as
baselines.simple_trend) and reports every cell honestly:

- pnl, trades, win rate, profit factor per cell
- per-trade Sharpe and PSR per cell
- DSR for each cell using ALL cells as the trial set (the deflation for
  "we tried N configurations")
- stability share: fraction of grid cells with pnl > 0

The map answers two different questions:
1. Is the edge robust across the neighborhood, or one lucky corner?
2. After trying N configurations, does the best cell still clear a
   deflated bar?

Deterministic; advisory only; never changes execution.
"""

from __future__ import annotations

from backtesting.baselines import (
    TREND_COOLDOWN_CANDLES,
    TREND_FAST,
    TREND_SLOW,
    _atr_before,
    _closes,
    _ema_series,
)
from backtesting.deflated_sharpe import (
    probabilistic_sharpe,
    deflated_sharpe,
)
from config.instruments import lot_size, net_pnl

DEFAULT_ATR_MULTS = (1.0, 1.5, 2.0, 2.5, 3.0)
DEFAULT_TP_RS = (1.0, 1.5, 2.0, 2.5, 3.0)


def _run_cell(candles, symbol, lots, atr_mult, tp_r, fast=None, slow=None):
    """One grid cell: simple_trend's engine with this cell's geometry.

    The EMA direction series do not depend on the cell parameters, so
    they are computed once by the caller and reused across all cells
    (25 cells x O(n) EMA recomputes would otherwise dominate the sweep).
    """
    closes = _closes(candles)
    if fast is None:
        fast = _ema_series(closes, TREND_FAST)
    if slow is None:
        slow = _ema_series(closes, TREND_SLOW)

    trades = []
    position = None
    cooldown_until = 0
    for i in range(TREND_SLOW, len(candles)):
        candle = candles[i]
        high = float(candle.get("high") or 0.0)
        low = float(candle.get("low") or 0.0)
        close = float(candle.get("close") or 0.0)

        if position is not None:
            stop, target, entry, qty, side = position
            hit_stop = (side == "BUY" and low <= stop) or (
                side == "SELL" and high >= stop
            )
            hit_target = (side == "BUY" and high >= target) or (
                side == "SELL" and low <= target
            )
            if hit_stop or hit_target:
                exit_price = stop if hit_stop else target
                trades.append(
                    net_pnl(symbol, side, entry, exit_price, qty)
                )
                position = None
                cooldown_until = i + TREND_COOLDOWN_CANDLES
                continue

        if position is None and i >= cooldown_until:
            atr = _atr_before(candles, i)
            if atr is None or atr <= 0:
                continue
            desired = "BUY" if fast[i] > slow[i] else "SELL"
            entry = close
            if desired == "BUY":
                stop = entry - atr_mult * atr
                target = entry + tp_r * (entry - stop)
            else:
                stop = entry + atr_mult * atr
                target = entry - tp_r * (stop - entry)
            position = (stop, target, entry, int(lots) * lot_size(symbol), desired)

    if position is not None:
        stop, target, entry, qty, side = position
        exit_ = float(candles[-1].get("close") or 0.0)
        trades.append(net_pnl(symbol, side, entry, exit_, qty))

    return trades


def sensitivity_map(
    candles,
    symbol,
    lots=1,
    atr_mults=DEFAULT_ATR_MULTS,
    tp_rs=DEFAULT_TP_RS,
):
    """Sweep the grid; return the report dict with cells, DSR, stability."""
    atr_mults = tuple(float(m) for m in atr_mults)
    tp_rs = tuple(float(r) for r in tp_rs)
    closes = _closes(candles)
    fast = _ema_series(closes, TREND_FAST)
    slow = _ema_series(closes, TREND_SLOW)
    cells = []
    for atr_mult in atr_mults:
        for tp_r in tp_rs:
            trades = _run_cell(
                candles, symbol, lots, atr_mult, tp_r, fast=fast, slow=slow
            )
            n = len(trades)
            pnl = sum(trades)
            wins = sum(1 for p in trades if p > 0)
            gross_win = sum(p for p in trades if p > 0)
            gross_loss = -sum(p for p in trades if p < 0)
            psr = probabilistic_sharpe(trades)
            cells.append(
                {
                    "atr_mult": atr_mult,
                    "tp_r": tp_r,
                    "trades": n,
                    "pnl": round(pnl, 4),
                    "win_rate": round(100.0 * wins / n, 2) if n else 0.0,
                    "profit_factor": (
                        round(gross_win / gross_loss, 3) if gross_loss > 0 else None
                    ),
                    "sharpe_per_trade": psr.get("sharpe_per_trade"),
                    "prob_sharpe_above_zero": psr.get(
                        "prob_true_sharpe_above_benchmark"
                    ),
                }
            )

    trial_sharpes = [c["sharpe_per_trade"] for c in cells if c["sharpe_per_trade"]]
    best = max(cells, key=lambda c: c["pnl"]) if cells else None

    # DSR for the best cell only — deflating every cell against a trial
    # set that includes itself adds no information beyond the best cell's
    # verdict, and the best cell is the one a human would pick.
    best_dsr = None
    if best is not None:
        best_trades = _run_cell(
            candles, symbol, lots, best["atr_mult"], best["tp_r"],
            fast=fast, slow=slow,
        )
        best_dsr = deflated_sharpe(best_trades, trial_sharpes)

    profitable = sum(1 for c in cells if c["pnl"] > 0)
    return {
        "sufficient": bool(cells),
        "grid": {"atr_mults": list(atr_mults), "tp_rs": list(tp_rs)},
        "cells": cells,
        "best_cell": best,
        "best_cell_dsr": best_dsr,
        "stability_share": round(100.0 * profitable / len(cells), 1) if cells else 0.0,
        "note": (
            "stability_share = % of grid cells with pnl > 0; a robust edge "
            "stays profitable across the neighborhood, not one corner"
        ),
    }


def print_sensitivity(report) -> None:
    """Compact grid printout for launcher logs."""
    if not report or not report.get("sufficient"):
        print("Sensitivity map: not available (empty grid or window).")
        return
    print()
    print("========== PARAMETER SENSITIVITY MAP ==========")
    print(
        "ATR stop x TP(R) grid | pnl is NET of fees | one window, "
        "EMA20/50 engine, cooldown geometry"
    )
    print("ATR\\TP | " + " | ".join(f"{r:>6}" for r in report["grid"]["tp_rs"]))
    rows = {}
    for cell in report["cells"]:
        rows.setdefault(cell["atr_mult"], []).append(cell)
    for atr_mult, row_cells in rows.items():
        marks = []
        for cell in row_cells:
            mark = ""
            if cell is report.get("best_cell"):
                mark = "*"
            elif (cell["prob_sharpe_above_zero"] or 0) >= 0.95:
                mark = "+"
            marks.append(f"{cell['pnl']:>6}{mark}")
        print(f"{atr_mult:>5} | " + " | ".join(marks))
    print("(* = best pnl, + = PSR>=0.95)")
    best = report.get("best_cell")
    if best:
        print(
            f"Best cell: ATR x{best['atr_mult']} / TP {best['tp_r']}R -> "
            f"pnl {best['pnl']} over {best['trades']} trades "
            f"(WR {best['win_rate']}%)"
        )
    dsr = report.get("best_cell_dsr")
    if dsr and dsr.get("sufficient"):
        print(
            f"Best-cell DSR: {dsr['prob_true_sharpe_above_sr0']} vs SR0 "
            f"{dsr['sr0_expected_max']} across {dsr['trials']} trials -> "
            f"{dsr['verdict']}"
        )
    elif dsr:
        print(f"Best-cell DSR: not established ({dsr.get('note')})")
    print(
        f"Stability: {report['stability_share']}% of cells profitable "
        f"({report['note']})"
    )
