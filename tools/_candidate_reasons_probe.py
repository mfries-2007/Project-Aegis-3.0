"""Attribute the strategy -> candidate seam: on the bars where a
directionally valid signal exists, print exactly which reasons the
candidate engine recorded. `candidate_valid` stayed 0 over a full day in
which 37 signals fired, so the reject is inside this layer.

    python tools/_candidate_reasons_probe.py [days]
"""

import collections
import os
import sys

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 1

os.environ["AEGIS_RESEARCH_STRATEGIES"] = ",".join([
    "VWAP Reversion", "XRP VWAP Reversion",
    "RSI Reversion", "XRP RSI Reversion",
    "BB RSI Reversion", "XRP BB RSI Reversion",
])
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ.setdefault("AEGIS_MIN_RR", "0.5")
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
os.environ["AEGIS_REVERSION_CONFIRM_BARS"] = "3"
os.environ.setdefault("AEGIS_REVERSION_MIN_SCORE", "45")
os.environ["AEGIS_SWING_GOOD_CONF"] = "45"
os.environ["AEGIS_SWING_CONV_CONF"] = "60"
os.environ["AEGIS_SWING_INST_CONF"] = "78"
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING"] = "45"
os.environ.setdefault("AEGIS_SWING_MODE_GEOMETRY", "1")
os.environ.setdefault("AEGIS_SWING_TP_R_XRPUSD", "0.33")
os.environ.setdefault("AEGIS_SWING_STOP_ATR_MULT_XRPUSD", "6.0")
os.environ.setdefault("AEGIS_BACKTEST_ENTRY_LEG", "rest")

sys.path.insert(0, ".")

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.cost_model import cost_model_for_leg  # noqa: E402
from decision.exit_policy import ExitPolicy  # noqa: E402
from decision.trade_candidate import TradeCandidateEngine  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

REASONS = collections.Counter()
ROWS = []
_orig = TradeCandidateEngine.evaluate


def _wrapped(self, **kwargs):
    out = _orig(self, **kwargs)
    side = out.get("side")
    if side in ("BUY", "SELL"):
        reasons = tuple(out.get("reasons") or ())
        REASONS[reasons] += 1
        if len(ROWS) < 15:
            ROWS.append({
                "strategy": out.get("strategy"),
                "side": side,
                "valid": out.get("valid"),
                "verdict": out.get("verdict"),
                "confidence": out.get("confidence"),
                "reasons": list(reasons),
                "entry": out.get("entry"),
                "sl": out.get("stop_loss"),
                "tp": out.get("take_profit"),
                "margin": out.get("margin_required"),
                "avail": out.get("available_margin"),
                "lev": out.get("leverage"),
                "affordable": out.get("affordable"),
                "liq_veto": out.get("liquidation_veto"),
            })
    return out


TradeCandidateEngine.evaluate = _wrapped

candles = CandleService().load(symbol="XRPUSD", resolution="1m")
window = candles[-DAYS * 1440:]
print("window:", len(window), flush=True)

runner = BacktestRunner(
    AnalysisService(),
    cost_model=cost_model_for_leg(symbol="XRPUSD", mode="SWING"),
    exit_policy=ExitPolicy.binary(),
)
result = runner.run(
    candles=window, balance=100.0, symbol="XRPUSD", trade_mode="SWING",
)
report = result.get("report") or {}
print("trades:", report.get("total_trades"), "wr:", report.get("win_rate"),
      flush=True)

print("\n=== directional candidates: reason sets ===")
for reasons, n in REASONS.most_common(15):
    print(f"{n:4d}  {list(reasons)}")

print("\n=== first rows ===")
for row in ROWS:
    print(row)
