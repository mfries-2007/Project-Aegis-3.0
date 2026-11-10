"""One-off probe: why XRP SWING candidates are rejected before validity.

Runs the 10-day window the h-series measured (2026-10-18 -> 2026-10-28)
with that round's env, and tallies the rejection reasons of ONLY the
candidates whose verdict reached execute grade -- those are the ones
that used to become trades.
"""

import collections
import os
import sys

sys.path.insert(0, ".")

for key, value in {
    "AEGIS_SWING_TP_R_XRPUSD": "0.6",
    "AEGIS_SWING_STOP_ATR_MULT_XRPUSD": "3.0",
    "AEGIS_MAX_OPEN_POSITIONS": "2",
    "AEGIS_SESSION_ALLOWLIST_XRPUSD": "",
    "AEGIS_SWING_MODE_GEOMETRY": "1",
    "AEGIS_MIN_ENTRY_CONFIDENCE": "0",
    "AEGIS_BACKTEST_ENTRY_LEG": "rest",
    "AEGIS_TP_EXIT_LEG": "maker",
    "AEGIS_SL_EXIT_LEG": "maker",
    "AEGIS_MAKER_FILL_PROBABILITY": "1.0",
}.items():
    os.environ[key] = value

import datetime as dt  # noqa: E402
import json  # noqa: E402

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from decision.trade_candidate import TradeCandidateEngine  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

EXECUTE = {"EXECUTE", "HIGH CONVICTION", "GOOD"}
TALLY = collections.Counter()
SAMPLES = []

_orig = TradeCandidateEngine.evaluate


def patched(self, *a, **k):
    result = _orig(self, *a, **k)
    verdict = k.get("verdict") or {}
    name = verdict.get("verdict") if isinstance(verdict, dict) else None
    if name in EXECUTE:
        for reason in result.get("reasons") or []:
            TALLY[str(reason).split("(")[0].strip()] += 1
        if len(SAMPLES) < 3:
            SAMPLES.append({
                "verdict": name,
                "reasons": result.get("reasons"),
                "valid": result.get("valid"),
                "execution_ready": result.get("execution_ready"),
                "liquidation_veto": result.get("liquidation_veto"),
                "liquidation_leverage": result.get("liquidation_leverage"),
                "confidence": result.get("confidence"),
                "entry": result.get("entry"),
                "stop_loss": result.get("stop_loss"),
                "take_profit": result.get("take_profit"),
            })
    return result


TradeCandidateEngine.evaluate = patched

START = dt.datetime(2026, 10, 18, tzinfo=dt.timezone.utc)
END = dt.datetime(2026, 10, 28, tzinfo=dt.timezone.utc)

CANDLES = [c for c in CandleService().load(symbol="XRPUSD", resolution="1m")
           if START.timestamp() <= c["time"] < END.timestamp()]

runner = BacktestRunner(AnalysisService())
result = runner.run(candles=CANDLES, balance=100.0, symbol="XRPUSD",
                    trade_mode="SWING")
report = result["report"]

print("\n=== trades:", report["total_trades"],
      "win_rate:", report["win_rate"],
      "net:", report["net_pnl"])
print("\n--- reasons on execute-grade candidates ---")
for reason, n in TALLY.most_common(12):
    print(f"  {n:5d}  {reason}")
print("\n--- samples ---")
print(json.dumps(SAMPLES, indent=1, default=str)[:2500])
