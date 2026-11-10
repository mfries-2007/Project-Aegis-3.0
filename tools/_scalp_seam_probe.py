"""Temporary probe: does the seam fix unblock SCALP reversion ports too?

SCALP confirmation is the relaxed trigger AND (volume OR mtf), so if the
seam fix is generic it should let SCALP reversion candidates arrive valid
(side not null, geometry present) on DOGE/ETH/XRP -- unlike SWING where
the triple-AND confirmation is the bound.

Run, read the first fired rows, delete when done.
"""

import json
import os
import sys

sys.path.insert(0, ".")

os.environ.setdefault("AEGIS_RESEARCH_STRATEGIES", ",".join([
    "RSI Reversion", "BB RSI Reversion", "VWAP Reversion",
]))
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ["AEGIS_MIN_RR"] = "0.9"

from decision import trade_candidate as tc  # noqa: E402

ROWS = []
_orig = tc.TradeCandidateEngine.evaluate


def _wrapped(self, **kwargs):
    out = _orig(self, **kwargs)
    _strat0 = kwargs.get("strategy") or {}
    _fired = bool(_strat0.get("strategy")) and bool(_strat0.get("valid"))
    if _fired and len(ROWS) < 15:
        strat = kwargs.get("strategy") or {}
        filt = kwargs.get("trade_filter") or {}
        ROWS.append({
            "mode": kwargs.get("mode"),
            "symbol": (kwargs.get("symbol") or ""),
            "strategy": strat.get("strategy"),
            "s_side": strat.get("side"),
            "s_conf": strat.get("confidence"),
            "rr": filt.get("rr"),
            "filt_approved": filt.get("approved"),
            "trigger": filt.get("trigger_confirmed"),
            "volume": filt.get("volume_confirmed"),
            "mtf": filt.get("mtf_confirmed"),
            "entry": kwargs.get("entry"),
            "sl": kwargs.get("stop_loss"),
            "tp": kwargs.get("take_profit"),
            "confidence": kwargs.get("confidence"),
            "min_conf": kwargs.get("minimum_confidence"),
            "out_valid": out.get("valid"),
            "out_reasons": (out.get("reasons") or [])[:4],
        })
    return out


tc.TradeCandidateEngine.evaluate = _wrapped

from market_data.candle_service import CandleService  # noqa: E402
from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402

for symbol in ("DOGEUSD", "ETHUSD", "XRPUSD"):
    os.environ["AEGIS_SYMBOL"] = symbol
    candles = CandleService().load(symbol=symbol, resolution="1m")
    tail = candles[-1440:]
    runner = BacktestRunner(AnalysisService())
    result = runner.run(
        candles=tail, balance=100.0, symbol=symbol, trade_mode="SCALP",
    )
    print(f"=== {symbol} SCALP ({len(tail)} candles, trades={result['report']['total_trades']}) ===")
    for row in ROWS[-6:]:
        print(json.dumps(row))
    print()
