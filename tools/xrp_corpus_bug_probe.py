"""Confirm WHY the real ResearchRecorder yields 0 rows for XRP.

The decision-layer hook captures 173 candidates per 3,000 candles (see
tools/xrp_capture_probe.py). research_scan still reports 0. The suspect
is ResearchRecorder.label(), which returns None when stop or target is
missing -- so a candidate the strategy proposed WITHOUT geometry is
silently dropped, and if XRP emits no geometry at the seam, all of them
are dropped and the corpus is empty.

This runs the REAL ResearchRecorder on a small slice and reports the
raw capture count, how many label(), and why the rest were dropped.
Read-only.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AEGIS_QUIET", "1")

from backtesting.research_recorder import ResearchRecorder
from decision import research_hook
from market_data.candle_service import CandleService


def main():
    archive = CandleService().load(symbol="XRPUSD", resolution="1m")
    archive = archive[-3000:]
    print(f"probing {len(archive)} XRPUSD 1m candles, mode=SWING")

    rec = ResearchRecorder(archive, horizon=720, symbol="XRPUSD",
                           trade_mode="SWING", checkpoint_every=0)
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

    raw = rec.candidates
    print(f"raw captures           : {len(raw)}")

    # Why does label() drop them?
    no_stop = sum(1 for c in raw if not c.get("stop"))
    no_target = sum(1 for c in raw if not c.get("target"))
    no_entry = sum(1 for c in raw if not c.get("entry"))
    bad_side = sum(1 for c in raw if str(c.get("side") or "").upper() not in ("BUY", "SELL"))
    print(f"  missing stop         : {no_stop}")
    print(f"  missing target       : {no_target}")
    print(f"  missing entry        : {no_entry}")
    print(f"  side not BUY/SELL    : {bad_side}")

    rows = rec.collect()
    print(f"labelled rows          : {len(rows)}")

    # Sample a raw capture to see the actual shape.
    if raw:
        print("\nsample raw capture:")
        c = raw[0]
        for k in ("strategy", "side", "entry", "stop", "target",
                  "stop_fraction", "tp_fraction", "structural_ok",
                  "fee_wall_ok", "tp_floor_ok", "refused_by"):
            print(f"  {k:16s} = {c.get(k)!r}")
        # distribution of refused_by
        from collections import Counter
        print("\nrefused_by distribution:",
              dict(Counter(c.get("refused_by") for c in raw)))
        print("structural_ok=True count:",
              sum(1 for c in raw if c.get("structural_ok")))


if __name__ == "__main__":
    main()
