"""Regime-conditioned evidence multiplier (per strategy x regime cells).

The nightly evidence table (learning/evidence.py, persisted to
data/learning/evidence.json) groups closed trades into strategy|regime
cells with n / win rate / expectancy / profit factor. This module turns
those cells into a decision-time confidence multiplier — the
"the model knows Trend Following loses in RANGING" layer.

Design rule, mirroring decision/confidence_ai.py: **dampen-only**.
Evidence with enough sample can LOWER a candidate's confidence in its
cell; it never boosts one. Upward weighting stays where it already
lives — the human-maintained REGIME_MULTIPLIERS table in
config/strategy_config.py. Automating boosts from small samples would
compound the exact failure the gates exist to prevent.

Cell verdicts (pre-registered thresholds, same spirit as
decision/strategy_gates.py):

- n < MIN_CELL_TRADES          -> 1.0  (no verdict possible)
- expectancy > 0 and n >= bar  -> 1.0  (absence of penalty is the reward)
- expectancy <= 0, PF >= 0.6   -> 0.90 (losing but borderline)
- expectancy <= 0, PF < 0.6    -> 0.85 (edge absent in this cell)

Worst-case stacking with the ML layer stays bounded: the engine floors
the combined product, so a candidate can at most be halved, never
vetoed, by the learning layers.
"""

from __future__ import annotations

import json
import os

from core.paths import DATA_DIR

EVIDENCE_PATH = DATA_DIR / "learning" / "evidence.json"

# Same bar as the ML layer's MIN_SHIPPED_ROWS: below 30 trades a cell
# says nothing a coin would not also say.
MIN_CELL_TRADES = 30

MULT_BORDERLINE = 0.90
MULT_ABSENT = 0.85

_cache = {"mtime": None, "cells": None}


def _reset_cache():
    """Test hook: forget the cached evidence table."""
    _cache["mtime"] = None
    _cache["cells"] = None


def _load_cells():
    """The strategy|regime cells, cached on file mtime; None-safe."""
    try:
        mtime = os.path.getmtime(EVIDENCE_PATH)
    except OSError:
        return None
    if _cache["mtime"] == mtime and _cache["cells"] is not None:
        return _cache["cells"]
    try:
        data = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _cache["mtime"] = mtime
        _cache["cells"] = None
        return None
    cells = data.get("groups") or {}
    _cache["mtime"] = mtime
    _cache["cells"] = cells
    return cells


def evaluate(strategy, regime):
    """(multiplier, reason) for one strategy x regime cell.

    Fail-open everywhere: no file, no cell, small sample, or malformed
    metrics all return (1.0, reason). Never raises.
    """
    key = f"{strategy}|{regime}"
    try:
        cells = _load_cells()
        if not cells:
            return 1.0, "no evidence table"
        cell = cells.get(key)
        if not isinstance(cell, dict):
            return 1.0, "no cell for this strategy|regime"
        metrics = cell.get("metrics") or cell
        trades = int(metrics.get("trades") or 0)
        if trades < MIN_CELL_TRADES:
            return 1.0, f"cell sample {trades} < {MIN_CELL_TRADES}"
        expectancy = float(metrics.get("expectancy") or 0.0)
        if expectancy > 0:
            return 1.0, "cell expectancy positive"
        profit_factor = metrics.get("profit_factor")
        if profit_factor is None:
            return MULT_BORDERLINE, "cell negative, PF unknown"
        if float(profit_factor) < 0.60:
            return MULT_ABSENT, (
                f"cell negative (n={trades}, PF {float(profit_factor):.2f})"
            )
        return MULT_BORDERLINE, f"cell negative (n={trades})"
    except Exception:  # noqa: BLE001 - research layer never blocks trades
        return 1.0, "evidence lookup failed"
