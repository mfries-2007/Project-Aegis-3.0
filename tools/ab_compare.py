"""Decision-level A/B: series engine vs the legacy per-window path.

Proves that the precomputed-series backtest path produces decisions and
trades identical to the original per-window recomputation path, over
real archive candles. Run after ANY engine/indicator change — kernel
equivalence tests alone are not enough (they missed the HTF indexing
bug that this kind of comparison caught on 2026-09-20):

    python -m tools.ab_compare                    # default sample
    python -m tools.ab_compare --candles 4000 --symbol BTCUSD --mode SCALP

Exit code 0 = equivalent, 1 = any drift (printed).
"""

import argparse
import json
import sys
import time

from core.paths import DATA_DIR
from core.quiet import quiet_backtest

_TRADE_KEYS = (
    "signal_id", "symbol", "side", "strategy", "strategy_name",
    "entry", "exit", "entry_price", "exit_price",
    "pnl", "net_pnl", "balance_after",
)


def _load_candles(symbol, count):
    path = DATA_DIR / "candles" / symbol / "1m.json"
    with open(path, encoding="utf-8") as fh:
        candles = json.load(fh)
    if count:
        candles = candles[-count:]
    return candles


class _LegacyAnalysis:
    """Forces the pre-series path: strips series args and HTF
    indicator_data so the service recomputes everything per window —
    the original behavior this engine must stay equivalent to."""

    def __init__(self, inner):
        self._inner = inner
        self.decision = inner.decision

    def analyze(self, candles, **kwargs):
        kwargs.pop("series", None)
        kwargs.pop("series_index", None)
        return self._inner.analyze(candles, **kwargs)

    def timeframe_summary(self, candles, timeframe, symbol=None, indicator_data=None):
        return self._inner.timeframe_summary(
            candles, timeframe, symbol, indicator_data=None
        )


def _run(engine, candles, balance, symbol, mode):
    started = time.perf_counter()
    with quiet_backtest():
        result = engine.run(
            candles, balance=balance, symbol=symbol, trade_mode=mode
        )
    return result, time.perf_counter() - started


def _row_signature(row):
    d = row["decision"]
    return (
        row["time"],
        d.get("side"),
        d.get("valid"),
        d.get("confidence"),
        d.get("strategy"),
        d.get("entry"),
        d.get("stop_loss"),
        d.get("take_profit"),
    )


def _trade_signature(trade):
    return tuple(trade.get(k) for k in _TRADE_KEYS if k in trade)


def compare(candle_count=2500, symbol="ETHUSD", mode="SWING", balance=10_000.0):
    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_engine import BacktestEngine

    candles = _load_candles(symbol, candle_count)
    print(f"A/B: {len(candles)} {symbol} candles, mode={mode}")

    fast_engine = BacktestEngine(AnalysisService())
    fast, t_fast = _run(fast_engine, candles, balance, symbol, mode)

    legacy_engine = BacktestEngine(_LegacyAnalysis(AnalysisService()))
    legacy, t_legacy = _run(legacy_engine, candles, balance, symbol, mode)

    drift = []
    fast_rows, legacy_rows = fast["decisions"], legacy["decisions"]
    if len(fast_rows) != len(legacy_rows):
        drift.append(
            f"decision count differs: {len(fast_rows)} vs {len(legacy_rows)}"
        )
    for i in range(min(len(fast_rows), len(legacy_rows))):
        if _row_signature(fast_rows[i]) != _row_signature(legacy_rows[i]):
            drift.append(f"decision row {i} differs")
            if len(drift) >= 5:
                break

    fast_trades, legacy_trades = (
        fast["completed_trades"], legacy["completed_trades"]
    )
    if len(fast_trades) != len(legacy_trades):
        drift.append(f"trade count differs: {len(fast_trades)} vs {len(legacy_trades)}")
    for i in range(min(len(fast_trades), len(legacy_trades))):
        if _trade_signature(fast_trades[i]) != _trade_signature(legacy_trades[i]):
            drift.append(f"trade {i} differs")
            if len(drift) >= 5:
                break

    print(f"series path : {t_fast:6.1f}s  rows={len(fast_rows)}  trades={len(fast_trades)}")
    print(f"legacy path : {t_legacy:6.1f}s  rows={len(legacy_rows)}  trades={len(legacy_trades)}")
    if drift:
        print("DRIFT:")
        for line in drift:
            print("  " + line)
        return False
    print("EQUIVALENT: every decision row and trade identical")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, default=2500)
    parser.add_argument("--symbol", default="ETHUSD")
    parser.add_argument("--mode", default="SWING")
    args = parser.parse_args()
    ok = compare(candle_count=args.candles, symbol=args.symbol, mode=args.mode)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
