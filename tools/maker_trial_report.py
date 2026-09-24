"""Maker-entry trial evidence: fill rate and adverse selection per strategy.

Reads the two event files the trial writes —

- data/execution/maker_events.jsonl  (REST_PLACED / REST_FILLED /
  REST_CANCELLED_TIMEOUT / REST_CANCELLED_CROSSED / TAKER_FALLBACK /
  MISSED_OPPORTUNITY, from app/services/maker_rest_service.py)
- data/execution/demo_trades.jsonl   (demo automation trail, for the
  taker comparison entries)

and prints the experiment's dependent variables per strategy x side:

- fill rate            = REST_FILLED / rests placed (gate: >= 50%)
- timeout / crossed /  = the rest's other outcomes
  taker fallbacks
- adverse selection    = mean adverse move over the candles AFTER the
  fill, in ATR units (computed here from the candle archive: the move
  from fill price to the worst level reached within ADVERSE_WINDOW
  candles, signed against the position)

Usage: python -m tools.maker_trial_report [--events PATH] [--window N]

Advisory only — it never gates execution.
"""

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from core.paths import DATA_DIR

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"

# Candles after a fill over which the adverse move is measured. The
# experiment doc fixes 5; short enough to be selection, long enough to
# cover a scalp's typical hold.
ADVERSE_WINDOW = 5

TERMINAL = {
    "REST_FILLED": "filled",
    "REST_CANCELLED_TIMEOUT": "timeout",
    "REST_CANCELLED_CROSSED": "crossed",
}


def load_events(path):
    rows = []
    if not path.exists():
        return rows
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                # A torn trailing line (writer killed mid-write) is
                # data loss of one row, never a reason to refuse the
                # report.
                continue
    return rows


def fill_rate(events):
    """Rest outcomes per strategy|side cell."""
    cells = defaultdict(lambda: {"placed": 0, "filled": 0,
                                 "timeout": 0, "crossed": 0})
    for row in events:
        event = row.get("event")
        if event != "REST_PLACED":
            continue
        key = _cell_key(row)
        cells[key]["placed"] += 1
    for row in events:
        status = TERMINAL.get(row.get("event"))
        if status is None or status not in ("filled", "timeout", "crossed"):
            continue
        cells[_cell_key(row)][status] += 1
    return cells


def _cell_key(row):
    return (
        str(row.get("strategy") or "unknown"),
        str(row.get("side") or "?").upper(),
    )


def adverse_selection(events, window=ADVERSE_WINDOW, candles=None):
    """Mean adverse move (in ATR units) after each filled rest.

    Adverse = the worst price reached within `window` candles after the
    fill, measured AGAINST the position: for a BUY fill at p, it is
    (p - min(low)) / atr; for a SELL, (max(high) - p) / atr. Positive
    values mean the market moved against the fill — the selection cost
    of resting. Needs the candle archive to measure; without candles
    the section reports itself unavailable rather than guessing.
    """
    if not candles:
        return {}
    fills = [row for row in events if row.get("event") == "REST_FILLED"]
    result = {}
    for row in fills:
        symbol = str(row.get("symbol") or "").upper()
        series = candles.get(symbol)
        if not series:
            continue
        fill_time = _parse_time(row.get("at"))
        if fill_time is None:
            continue
        price = float(row.get("limit_price") or 0)
        if price <= 0:
            continue
        window_candles = _candles_after(series, fill_time, window)
        atr = _atr(window_candles, price)
        if not window_candles or atr <= 0:
            continue
        if str(row.get("side") or "").upper() == "SELL":
            worst = max(float(c["high"]) for c in window_candles)
            adverse = (worst - price) / atr
        else:
            worst = min(float(c["low"]) for c in window_candles)
            adverse = (price - worst) / atr
        result.setdefault(_cell_key(row), []).append(adverse)
    return {
        key: {
            "fills": len(values),
            "mean_adverse_atr": round(sum(values) / len(values), 4),
            "worst_adverse_atr": round(max(values), 4),
        }
        for key, values in result.items()
    }


def _parse_time(value):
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
    later = [c for c in series if float(c.get("time") or 0) > fill_epoch]
    return later[:window]


def _atr(window_candles, price):
    """ATR(14) over the candles around the fill; falls back to a
    coarse range estimate when the window is too short."""
    if len(window_candles) >= 15:
        trs = []
        for previous, candle in zip(window_candles, window_candles[1:]):
            trs.append(
                max(
                    float(candle["high"]) - float(candle["low"]),
                    abs(float(candle["high"]) - float(previous["close"])),
                    abs(float(candle["low"]) - float(previous["close"])),
                )
            )
        return sum(trs) / len(trs)
    highs = [float(c["high"]) for c in window_candles]
    lows = [float(c["low"]) for c in window_candles]
    if highs and max(highs) > min(lows):
        return (max(highs) - min(lows)) / max(1, len(window_candles))
    return price * 0.005 if price > 0 else math.inf


def print_report(events, adverse, _print=None):
    emit = _print or print
    emit("=" * 60)
    emit("MAKER-ENTRY TRIAL — Stage 0/1 evidence (advisory)")
    emit("=" * 60)
    cells = fill_rate(events)
    if not cells:
        emit("no rests placed yet — the trial has produced no evidence")
        return
    emit(
        f"{'strategy|side':<28}{'placed':>7}{'fill%':>7}"
        f"{'timeout':>9}{'crossed':>9}"
    )
    for key, stats in sorted(cells.items()):
        placed = stats["placed"]
        rate = 100.0 * stats["filled"] / placed if placed else 0.0
        emit(
            f"{key[0] + '|' + key[1]:<28}{placed:>7}{rate:>6.0f}%"
            f"{stats['timeout']:>9}{stats['crossed']:>9}"
        )
    emit("")
    if not adverse:
        emit(
            "adverse selection: unavailable (needs candle archive + "
            "filled rests with parseable timestamps)"
        )
    else:
        emit(f"adverse selection (window {ADVERSE_WINDOW} candles, ATR units):")
        emit(
            f"{'strategy|side':<28}{'fills':>7}{'mean adv':>10}{'worst':>8}"
        )
        for key, stats in sorted(adverse.items()):
            emit(
                f"{key[0] + '|' + key[1]:<28}{stats['fills']:>7}"
                f"{stats['mean_adverse_atr']:>10.3f}"
                f"{stats['worst_adverse_atr']:>8.3f}"
            )
    emit(
        "\nverdict rule (docs/MAKER_ENTRY_EXPERIMENT.md): fill >= 50% AND"
        "\nadverse not worse than taker by > 20% of the fee saving -> PROMOTE"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--events",
        type=Path,
        default=MAKER_EVENTS_PATH,
        help="maker event file (default: data/execution/maker_events.jsonl)",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=ADVERSE_WINDOW,
        help="candles after fill for the adverse move (default 5)",
    )
    parser.add_argument(
        "--with-candles",
        action="store_true",
        help="load candle archives and compute adverse selection",
    )
    args = parser.parse_args(argv)

    events = load_events(args.events)
    adverse = {}
    if args.with_candles:
        candles = _load_candles()
        adverse = adverse_selection(events, window=args.window,
                                    candles=candles)
    print_report(events, adverse)
    return 0


def _load_candles():
    from market_data.candle_service import CandleService

    service = CandleService()
    candles = {}
    for symbol in ("BTCUSD", "ETHUSD"):
        try:
            candles[symbol] = service.load(symbol=symbol, resolution="1m")
        except Exception as error:  # noqa: BLE001
            print(f"candles unavailable for {symbol}: {error}", file=sys.stderr)
    return candles


if __name__ == "__main__":
    sys.exit(main())
