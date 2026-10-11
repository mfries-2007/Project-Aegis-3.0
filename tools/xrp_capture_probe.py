"""Probe: why does the XRP research scan record 0 candidates?

The backtest engine produces 38 SWING trades from the same XRPUSD 1m
archive that tools/research_scan.py walked 50,000 candles of and got 0
candidates. This traces where the candidates are lost.

Read-only. Instruments via monkeypatch; touches no source.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AEGIS_QUIET", "1")

from decision import research_hook
from market_data.candle_service import CandleService


class CountingRecorder:
    def __init__(self):
        self.captured = 0
        self.by_strategy = {}
        self.sides = {}

    def capture(self, **kwargs):
        self.captured += 1
        s = kwargs.get("strategy") or "?"
        self.by_strategy[s] = self.by_strategy.get(s, 0) + 1
        sd = kwargs.get("side") or "?"
        self.sides[sd] = self.sides.get(sd, 0) + 1

    def collect(self):
        return []

    def report(self, rows):
        return {"candidates": self.captured}


def main():
    archive = CandleService().load(symbol="XRPUSD", resolution="1m")
    archive = archive[-3000:]
    print(f"probing {len(archive)} XRPUSD 1m candles, mode=SWING")

    # Trace decide() calls and whether they reach the capture.
    import decision.decision_engine as de
    calls = {"decide": 0}
    orig_decide = de.DecisionEngine.decide

    def traced_decide(self, *args, **kwargs):
        calls["decide"] += 1
        return orig_decide(self, *args, **kwargs)

    de.DecisionEngine.decide = traced_decide

    rec = CountingRecorder()
    prev = research_hook.set_recorder(rec)
    try:
        from app.services.analysis_service import AnalysisService
        from backtesting.backtest_runner import BacktestRunner
        from core.quiet import quiet_backtest

        with quiet_backtest():
            BacktestRunner(AnalysisService()).engine.run(
                candles=archive, balance=0.0, symbol="XRPUSD",
                trade_mode="SWING", research=rec,
            )
    finally:
        research_hook.set_recorder(prev)
        de.DecisionEngine.decide = orig_decide

    print(f"decide() calls        : {calls['decide']}")
    print(f"capture() calls       : {rec.captured}")
    print(f"by strategy           : {rec.by_strategy}")
    print(f"by side               : {rec.sides}")

    # Now compare: same slice, balance=100 (what the backtest uses).
    print("\n--- same slice, balance=100 (backtest shape) ---")
    rec2 = CountingRecorder()
    prev2 = research_hook.set_recorder(rec2)
    try:
        with quiet_backtest():
            result = BacktestRunner(AnalysisService()).engine.run(
                candles=archive, balance=100.0, symbol="XRPUSD",
                trade_mode="SWING", research=rec2,
            )
    finally:
        research_hook.set_recorder(prev2)
    report = (result or {}).get("report") or {}
    print(f"decide-related captures: {rec2.captured}")
    print(f"backtest trades        : {report.get('total_trades')}")
    print(f"by strategy            : {rec2.by_strategy}")


if __name__ == "__main__":
    main()
