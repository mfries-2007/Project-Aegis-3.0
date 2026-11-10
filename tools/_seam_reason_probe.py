"""Why does a fired reversion signal still arrive at the candidate stage
with strategy.valid=False?

The funnel says `gate_strategy_invalid_late` fires on almost every bar,
which is the one gate that forces side=WAIT regardless of confidence.
This probe wraps StrategyEngine.evaluate and records, per bar, the
selected strategy's own valid/side/reason triple, so the rejection is
attributed to the layer that produced it instead of guessed.

    python tools/_seam_reason_probe.py [days]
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
from market_data.candle_service import CandleService  # noqa: E402
from strategy.strategy_engine import StrategyEngine  # noqa: E402

SIDE = collections.Counter()
REASON = collections.Counter()
VALID = collections.Counter()

_orig = StrategyEngine.evaluate


def _wrapped(self, analysis, symbol=None):
    out = _orig(self, analysis, symbol)
    valid = bool(out.get("valid"))
    side = out.get("side")
    reason = (out.get("reason") or "").strip()
    VALID[(valid, str(side))] += 1
    if side in ("BUY", "SELL") and not valid:
        REASON[reason[:80]] += 1
    return out


StrategyEngine.evaluate = _wrapped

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
      "skipped:", report.get("skipped"), flush=True)

print("\n=== valid,(side) ===")
for key, n in VALID.most_common(12):
    print(f"{key} -> {n}")

print("\n=== directional but INVALID: reason ===")
for reason, n in REASON.most_common(12):
    print(f"{n:6d}  {reason!r}")

from decision import decision_engine as de  # noqa: E402

print("\n=== FUNNEL ===")
for key, n in de.FUNNEL.most_common() if hasattr(de.FUNNEL, "most_common") else sorted(
    de.FUNNEL.items(), key=lambda kv: -kv[1]
):
    print(f"{key:32s} {n}")
