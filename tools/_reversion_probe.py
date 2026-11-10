"""Temporary probe: why do XRP SWING reversion signals still not trade?

Runs the real BacktestRunner over a short window with the registered
research knobs that make reversion admissible (research roster, lone-
dissent confluence, low RR floor), then prints the decision funnel so
the binding gate is visible. Delete when the question is answered.
"""

import json
import os
import sys

MODE_ENV = (sys.argv[2] if len(sys.argv) > 2 else "research").lower()

if MODE_ENV == "research":
    os.environ.setdefault("AEGIS_RESEARCH_STRATEGIES", ",".join([
        "RSI Reversion", "XRP RSI Reversion",
        "BB RSI Reversion", "XRP BB RSI Reversion",
        "VWAP Reversion", "XRP VWAP Reversion",
    ]))
    os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
    os.environ["AEGIS_MIN_RR"] = "0.5"
    os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
    os.environ["AEGIS_SWING_GOOD_CONF"] = "52"
    os.environ["AEGIS_SWING_CONV_CONF"] = "60"
    os.environ["AEGIS_SWING_INST_CONF"] = "72"
    # The global .env entry floor is 80 (fitted on ETH swing); on XRP
    # swing that floor sits above the measured confidence ceiling.
    os.environ["AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING"] = "55"
    os.environ["AEGIS_REVERSION_CONFIRM_BARS"] = "3"

sys.path.insert(0, ".")

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 2

from market_data.candle_service import CandleService  # noqa: E402
from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from decision import decision_engine as de  # noqa: E402

candles = CandleService().load(symbol="XRPUSD", resolution="1m")
window = candles[-DAYS * 1440:]
print(f"window: {len(window)} candles", flush=True)

from backtesting import backtest_engine as _be  # noqa: E402
print("MIN_ENTRY_CONFIDENCE:", _be.MIN_ENTRY_CONFIDENCE,
      "MAX_OPEN_POSITIONS:", _be.MAX_OPEN_POSITIONS, flush=True)

ROWS = []
_decide = de.DecisionEngine.decide


def _wrapped_decide(self, *args, **kwargs):
    out = _decide(self, *args, **kwargs)
    if out.get("valid") and len(ROWS) < 12:
        ROWS.append({
            k: out.get(k) for k in (
                "side", "confidence", "verdict", "trade_grade", "action",
                "position_size", "entry", "stop_loss", "take_profit",
            )
        })
        _s = out.get("strategy")
        ROWS[-1]["strategy"] = (
            _s.get("strategy") if isinstance(_s, dict) else _s
        )
    return out


de.DecisionEngine.decide = _wrapped_decide

runner = BacktestRunner(AnalysisService())
result = runner.run(
    candles=window, balance=100.0, symbol="XRPUSD", trade_mode="SWING",
)
report = result["report"]

print("total_trades:", report.get("total_trades"), flush=True)
print("win_rate:", report.get("win_rate"), "pf:", report.get("profit_factor"), flush=True)
print("fee_share_of_move:", report.get("fee_share_of_move"), flush=True)
print("skipped:", report.get("skipped"), flush=True)
print("strategy_stats:", json.dumps(report.get("strategy_stats"), indent=2), flush=True)

print("\n=== FUNNEL ===", flush=True)
for key, value in sorted(de.funnel_report().items()):
    print(f"{key:38s} {value}", flush=True)

print("\n=== VALID DECISIONS ===", flush=True)
for row in ROWS:
    print(row, flush=True)

print("\n=== TRADES ===", flush=True)
for t in (report.get("trade_summaries") or []):
    print({k: t.get(k) for k in ("strategy", "side", "pnl", "r", "outcome")}, flush=True)
