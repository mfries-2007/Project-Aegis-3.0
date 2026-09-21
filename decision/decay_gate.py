"""Decay gate — decision-time multiplier from the decay monitor.

Third dampen-only learning layer, mirroring decision/regime_evidence.py:
a cell the decay monitor flags FADING (edge sign flipped recently) or
WATCH (recent expectancy halved against the cell's older slice) lowers
new candidates in that cell. Small samples, IMPROVED, and STABLE earn
nothing — absence of penalty is the reward, boosts stay human-owned.

The engine's combined learning-layer floor (strategy_engine.py) bounds
the stack: ML worst 0.75 x evidence worst 0.85 x decay worst 0.85 would
compound below the halving guardrail, and the floor enforces the bound.
"""

from __future__ import annotations

import json
import os

from core.paths import DATA_DIR

DECAY_REPORT_PATH = DATA_DIR / "learning" / "decay_report.json"

_cache = {"mtime": None, "cells": None}


def _reset_cache():
    """Test hook: forget the cached decay table."""
    _cache["mtime"] = None
    _cache["cells"] = None


def _load_cells():
    """The strategy|regime decay cells, cached on file mtime; None-safe."""
    try:
        mtime = os.path.getmtime(DECAY_REPORT_PATH)
    except OSError:
        return None
    if _cache["mtime"] == mtime and _cache["cells"] is not None:
        return _cache["cells"]
    try:
        data = json.loads(DECAY_REPORT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _cache["mtime"] = mtime
        _cache["cells"] = None
        return None
    cells = (data.get("latest") or {}).get("cells") or {}
    _cache["mtime"] = mtime
    _cache["cells"] = cells
    return cells


def evaluate(strategy, regime):
    """(multiplier, reason) for one strategy x regime cell.

    Fail-open everywhere: no report, no cell, small sample, or malformed
    detail all return (1.0, reason). Never raises.
    """
    key = f"{strategy}|{regime}"
    try:
        cells = _load_cells()
        if not cells:
            return 1.0, "no decay report"
        cell = cells.get(key)
        if not isinstance(cell, dict):
            return 1.0, "no decay cell"
        verdict = str(cell.get("verdict") or "LOW SAMPLE")
        if verdict == "FADING":
            return 0.85, (
                f"edge fading (recent exp {cell.get('recent_expectancy', 0):.4f})"
            )
        if verdict == "WATCH":
            return 0.95, "recent expectancy halved vs reference"
        return 1.0, f"decay verdict {verdict}"
    except Exception:  # noqa: BLE001 - research layer never blocks trades
        return 1.0, "decay lookup failed"
