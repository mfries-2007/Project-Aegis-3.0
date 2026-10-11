"""Reveal the exception research_hook.capture() swallows on XRP.

A permissive recorder (capture(**kwargs)) receives 173 calls per 3,000
XRP candles. The real ResearchRecorder receives 0. research_hook.capture
swallows every exception by design, so the real error is invisible. This
removes the swallowing for one run and prints the first real traceback.
Read-only.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AEGIS_QUIET", "1")

from backtesting.research_recorder import ResearchRecorder
from decision import research_hook
from market_data.candle_service import CandleService


def main():
    archive = CandleService().load(symbol="XRPUSD", resolution="1m")
    archive = archive[-3000:]

    rec = ResearchRecorder(archive, horizon=720, symbol="XRPUSD",
                           trade_mode="SWING", checkpoint_every=0)

    # Replace the swallowing capture with one that shows the truth.
    seen = {"n": 0, "first_error": None}

    def loud_capture(**kwargs):
        seen["n"] += 1
        try:
            rec.capture(**kwargs)
        except Exception as exc:  # noqa: BLE001
            if seen["first_error"] is None:
                seen["first_error"] = (
                    f"{type(exc).__name__}: {exc}\n"
                    f"kwargs keys: {sorted(kwargs)}\n"
                    f"traceback:\n{traceback.format_exc()}"
                )

    prev = research_hook.set_recorder(type("W", (), {
        "capture": staticmethod(loud_capture),
        "collect": staticmethod(lambda: []),
        "report": staticmethod(lambda rows: {}),
    })())
    try:
        from app.services.analysis_service import AnalysisService
        from backtesting.backtest_runner import BacktestRunner
        from core.quiet import quiet_backtest

        with quiet_backtest():
            BacktestRunner(AnalysisService()).engine.run(
                candles=archive, balance=0.0, symbol="XRPUSD",
                trade_mode="SWING", research=None,
            )
    finally:
        research_hook.set_recorder(prev)

    print(f"capture attempts       : {seen['n']}")
    print(f"rec.candidates stored  : {len(rec.candidates)}")
    print()
    if seen["first_error"]:
        print("FIRST SWALLOWED ERROR:")
        print(seen["first_error"])
    else:
        print("No exception raised — capture succeeded; stored rows exist.")
        if rec.candidates:
            c = rec.candidates[0]
            for k in ("strategy", "side", "entry", "stop", "target",
                      "structural_ok", "refused_by"):
                print(f"  {k:16s} = {c.get(k)!r}")


if __name__ == "__main__":
    main()
