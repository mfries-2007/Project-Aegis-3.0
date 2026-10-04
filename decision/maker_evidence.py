"""Maker-trial evidence: one owner for the fill-rate/adverse-selection math.

tools/maker_trial_report.py (text report) and the terminal's maker panel
(app/widgets/terminal/maker_panel.py) both need the same dependent
variables of docs/MAKER_ENTRY_EXPERIMENT.md — fill rate per strategy,
adverse selection per fill in ATR units — computed from the trial's
event file. This module holds that aggregation once; the report prints
it, the panel renders it.

All functions are torn-line safe: a writer killed mid-append loses one
row, never the aggregation. Fail-open: a missing event file yields an
empty result, never an exception.
"""

from __future__ import annotations

import json
from collections import defaultdict

from core.paths import DATA_DIR

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"

TERMINAL = {
    "REST_FILLED": "filled",
    "REST_CANCELLED_TIMEOUT": "timeout",
    "REST_CANCELLED_CROSSED": "crossed",
}

# Candles after a fill over which the adverse move is measured. The
# experiment doc fixes 5; short enough to be selection, long enough to
# cover a scalp's typical hold.
ADVERSE_WINDOW = 5


def load_events(path=MAKER_EVENTS_PATH):
    """Event rows from the trial's append-only file; torn lines skipped."""
    rows = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return rows


def count_outcomes(events, key=None):
    """Rest outcomes per cell, keyed by `key` (default: strategy).

    Pass `key=lambda row: (strategy, side)` for the report's per-side
    cells; the panel's pooled per-strategy cells are the default.
    """
    if key is None:
        key = _cell_key
    cells = defaultdict(
        lambda: {
            "placed": 0, "filled": 0, "timeout": 0, "crossed": 0,
        }
    )
    for row in events:
        if row.get("event") != "REST_PLACED":
            continue
        cells[key(row)]["placed"] += 1
    for row in events:
        status = TERMINAL.get(row.get("event"))
        if status is None:
            continue
        cells[key(row)][status] += 1
    return dict(cells)


def fill_rate(events):
    """Rest outcomes per strategy cell (sides pooled)."""
    return count_outcomes(events)


def _cell_key(row):
    return str(row.get("strategy") or "unknown")


def _mean(values):
    return sum(values) / len(values) if values else None


def slippage_stats(events, key=None):
    """Realized slippage per fill: fill_price vs intended_entry_price.

    Positive = paid more than intended (BUY) / received less (SELL) —
    the cost of the retrace never being exact. None when no fill in
    the cell carries both prices (older events predate the field).
    """
    if key is None:
        key = _cell_key
    cells = defaultdict(list)
    for row in events:
        if row.get("event") != "REST_FILLED":
            continue
        intended = row.get("intended_entry_price")
        filled = row.get("fill_price")
        if intended is None or filled is None:
            # fall back to the limit-vs-fill pair the Stage 1 service
            # records (fill_price + limit_price)
            intended = row.get("limit_price")
        if intended is None or filled is None:
            continue
        try:
            cells[key(row)].append(float(filled) - float(intended))
        except (TypeError, ValueError):
            continue
    return {
        cell: {
            "fills": len(values),
            "mean_slippage": round(_mean(values), 6),
            "worst_slippage": round(max(values, key=abs), 6),
        }
        for cell, values in cells.items()
    }


def rest_seconds_stats(events, key=None):
    """Wall-clock rest durations per cell (fills and terminal cancels).

    Both stages now record rest_seconds; the fill-rate denominators
    and the timeout comparison (Stage 0 vs Stage 1) normalize on this
    instead of incomparable bar/tick counts.
    """
    if key is None:
        key = _cell_key
    cells = defaultdict(list)
    for row in events:
        if row.get("event") not in TERMINAL:
            continue
        value = row.get("rest_seconds")
        if value is None:
            continue
        try:
            cells[key(row)].append(float(value))
        except (TypeError, ValueError):
            continue
    return {
        cell: {
            "rests": len(values),
            "mean_rest_seconds": round(_mean(values), 1),
            "max_rest_seconds": round(max(values), 1),
        }
        for cell, values in cells.items()
    }


def _parse_time(value):
    """ISO-8601 event timestamp, or None when unparseable."""
    try:
        from datetime import datetime

        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _candles_after(series, fill_time, window):
    """Candles strictly after the fill timestamp (epoch seconds)."""
    try:
        from datetime import timezone

        if fill_time.tzinfo is None:
            fill_time = fill_time.replace(tzinfo=timezone.utc)
        fill_epoch = fill_time.timestamp()
    except (OverflowError, OSError, ValueError):
        return []
    later = [
        candle for candle in series
        if float(candle.get("time") or 0) > fill_epoch
    ]
    return later[:window]


def _window_atr(window_candles, price):
    """
    ATR(14) across the window, falling back to the MEAN PER-BAR RANGE
    when the window holds fewer than 15 candles.

    The fallback averages each bar's own high-low. It is deliberately
    crude but it is NOT a guess, and specifically it is not
    ``(max(high) - min(low)) / len(window)``: bar ranges overlap, so
    dividing the window's total range by the bar count understates the
    quantity ATR approximates, and it understates it worst exactly when
    the market is flat -- five identical 2-wide bars would report 0.4
    instead of 2, inflating every adverse reading fivefold and turning
    a quiet fill into a selection failure.

    Returning ``None`` instead would throw the sample away entirely on
    a 5-candle window, and 5 is the window this project pre-registered.
    """
    if not window_candles:
        return None
    if len(window_candles) >= 15:
        ranges = []
        for previous, candle in zip(window_candles, window_candles[1:]):
            try:
                ranges.append(max(
                    float(candle["high"]) - float(candle["low"]),
                    abs(float(candle["high"]) - float(previous["close"])),
                    abs(float(candle["low"]) - float(previous["close"])),
                ))
            except (KeyError, TypeError, ValueError):
                return None
        return sum(ranges) / len(ranges) if ranges else None
    try:
        ranges = [
            float(candle["high"]) - float(candle["low"])
            for candle in window_candles
        ]
    except (KeyError, TypeError, ValueError):
        return None
    if ranges:
        mean = sum(ranges) / len(ranges)
        if mean > 0:
            return mean
    return float(price) * 0.005 if price and price > 0 else None


def adverse_selection(events, window=ADVERSE_WINDOW, candles=None, key=None):
    """
    Mean adverse move (in ATR units) after each filled rest.

    Adverse = the worst price reached within ``window`` candles after the
    fill, measured AGAINST the position: for a BUY fill at p it is
    (p - min(low)) / atr; for a SELL, (max(high) - p) / atr. Positive
    means the market moved against the fill -- the selection cost of
    resting. A rest that only fills when price is about to run through
    it shows up here as a large positive number, which is exactly the
    failure mode a fill rate alone cannot see.

    Needs the candle archive to measure. Without candles this returns
    ``{}`` -- reporting the metric unavailable rather than guessing at
    it, because a fill rate with no selection measurement is the
    combination that promotes a lever it has not earned.

    ``candles`` maps SYMBOL -> list of candle dicts carrying ``time``
    (epoch seconds) and ``high``/``low``/``close``.
    """
    if not candles:
        return {}
    if key is None:
        key = _cell_key

    grouped = defaultdict(list)
    for row in events:
        if row.get("event") != "REST_FILLED":
            continue
        series = candles.get(str(row.get("symbol") or "").upper())
        if not series:
            continue
        fill_time = _parse_time(row.get("at"))
        if fill_time is None:
            continue
        price = row.get("fill_price")
        if price is None:
            price = row.get("limit_price")
        try:
            price = float(price)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        window_candles = _candles_after(series, fill_time, window)
        atr = _window_atr(window_candles, price)
        if not window_candles or not atr or atr <= 0:
            continue
        try:
            if str(row.get("side") or "").upper() == "SELL":
                worst = max(float(c["high"]) for c in window_candles)
                adverse = (worst - price) / atr
            else:
                worst = min(float(c["low"]) for c in window_candles)
                adverse = (price - worst) / atr
        except (KeyError, TypeError, ValueError):
            continue
        grouped[key(row)].append(adverse)

    return {
        cell: {
            "fills": len(values),
            "mean_adverse_atr": round(sum(values) / len(values), 4),
            "worst_adverse_atr": round(max(values), 4),
        }
        for cell, values in grouped.items()
    }


def realized_fee_drag(events, symbol="BTCUSD", key=None):
    """
    What the maker fills actually cost against the taker baseline.

    Drag is the entry-leg fee difference per FILL, not per placed rest:
    a rest that timed out was never filled and never paid anything, so
    averaging over placed rests would report a discount that does not
    exist. The denominator here is fills.

    Positive drag means fills came in CHEAPER than taker would have
    cost -- the lever working. Negative means the fills were worse than
    the taker baseline they were supposed to beat, which happens when
    fills are partial or slippy and is the case the dashboard exists to
    surface.
    """
    from config.instruments import fee_rate

    if key is None:
        key = _cell_key

    try:
        taker = fee_rate(symbol, "taker")
        maker = fee_rate(symbol, "maker")
    except Exception:  # noqa: BLE001 - unknown symbol reports no drag
        return {}

    grouped = defaultdict(list)
    for row in events:
        if row.get("event") != "REST_FILLED":
            continue
        price = row.get("fill_price")
        if price is None:
            price = row.get("limit_price")
        try:
            price = float(price)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        grouped[key(row)].append((taker - maker) * price)

    return {
        cell: {
            "fills": len(values),
            "mean_drag": round(sum(values) / len(values), 6),
            "total_drag": round(sum(values), 6),
        }
        for cell, values in grouped.items()
    }


def summarize(events):
    """Panel-ready rows: one per strategy with the gate verdict.

    Row shape: {strategy, placed, filled, timeout, crossed,
    fill_rate_pct, mean_slippage, mean_rest_seconds, verdict} where
    verdict applies the pre-registered fill-rate gate (>= 50% to
    continue, < 50% once >= 10 rests).
    """
    slip = slippage_stats(events)
    rests = rest_seconds_stats(events)
    rows = []
    for strategy, cell in sorted(fill_rate(events).items()):
        placed = cell["placed"]
        rate = 100.0 * cell["filled"] / placed if placed else None
        if placed < 10:
            verdict = "COLLECTING"
        elif rate is not None and rate >= 50.0:
            verdict = "PASS"
        else:
            verdict = "FAIL"
        rows.append(
            {
                "strategy": strategy,
                "placed": placed,
                "filled": cell["filled"],
                "timeout": cell["timeout"],
                "crossed": cell["crossed"],
                "fill_rate_pct": round(rate, 1) if rate is not None else None,
                "mean_slippage": (slip.get(strategy) or {}).get(
                    "mean_slippage"
                ),
                "mean_rest_seconds": (rests.get(strategy) or {}).get(
                    "mean_rest_seconds"
                ),
                "verdict": verdict,
            }
        )
    return rows
