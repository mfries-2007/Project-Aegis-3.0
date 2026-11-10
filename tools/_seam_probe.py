"""Temporary probe: why does a fired reversion signal never become a candidate?

Wraps TradeCandidateEngine.evaluate so every invocation records its INPUTS
(strategy.valid / side, rr from the trade filter, account projection, entry,
sl, tp, confidence) and its OUTPUT reasons. Run it, read the first few rows,
delete it. Not a research tool -- it exists to answer one question once.
"""

import json
import os
import sys

os.environ.setdefault("AEGIS_RESEARCH_STRATEGIES", ",".join([
    "RSI Reversion", "XRP RSI Reversion",
    "BB RSI Reversion", "XRP BB RSI Reversion",
    "VWAP Reversion", "XRP VWAP Reversion",
]))
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ["AEGIS_MIN_RR"] = "0.9"
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
os.environ["AEGIS_SWING_GOOD_CONF"] = "58"
os.environ["AEGIS_SWING_CONV_CONF"] = "66"
os.environ["AEGIS_SWING_INST_CONF"] = "78"
os.environ["AEGIS_MAX_OPEN_POSITIONS"] = "4"

sys.path.insert(0, ".")

from decision import trade_candidate as tc  # noqa: E402
from decision import decision_engine as de  # noqa: E402

ROWS = []
_orig = tc.TradeCandidateEngine.evaluate


def _wrapped(self, **kwargs):
    out = _orig(self, **kwargs)
    _strat0 = kwargs.get("strategy") or {}
    # Only capture rows where a strategy actually fired (has a name and
    # is valid) -- the first bars of any window are warm-up where no
    # strategy fires, and capturing those drowns out the signal rows.
    _fired = bool(_strat0.get("strategy")) and bool(_strat0.get("valid"))
    if _fired and len(ROWS) < 25:
        strat = kwargs.get("strategy") or {}
        filt = kwargs.get("trade_filter") or {}
        proj = kwargs.get("account_projection") or {}
        ROWS.append({
            "strategy": strat.get("strategy"),
            "s_valid": strat.get("valid"),
            "s_side": strat.get("side"),
            "s_conf": strat.get("confidence"),
            "rr": filt.get("rr"),
            "filt_approved": filt.get("approved"),
            "filt_reasons": (filt.get("reasons") or [])[:3],
            "proj_valid": proj.get("valid"),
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

candles = CandleService().load(symbol="XRPUSD", resolution="1m")
end_windows = candles[-2880:]
runner = BacktestRunner(AnalysisService())
result = runner.run(
    candles=end_windows, balance=100.0, symbol="XRPUSD", trade_mode="SWING",
)
print("trades:", result["report"]["total_trades"])
print("candidate calls captured:", len(ROWS))
for row in ROWS[:12]:
    print(json.dumps(row))
