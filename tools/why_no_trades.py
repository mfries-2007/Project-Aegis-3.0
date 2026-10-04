"""Name the gate that is actually refusing trades, per strategy.

tools/collection_uplift.py answers "how many". A count of zero cannot
distinguish "no gate is binding" from "everything died at a gate nobody
can name", and this project spent a session guessing wrong because of
exactly that. This prints, for each symbol x mode, every strategy the
engine considered and the reason it gave for rejecting it.

Run:  python -X utf8 -m tools.why_no_trades
"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

WINDOW = 400
SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD")


def _snapshot():
    from market_data.candle_service import CandleService

    cs = CandleService()
    out = {}
    for sym in SYMBOLS:
        per = {}
        for resolution in ("1m", "5m", "15m"):
            rows = cs.load(symbol=sym, resolution=resolution) or []
            div = 5 if resolution == "5m" else (15 if resolution == "15m" else 1)
            keep = WINDOW // div
            per[resolution] = rows[-keep:] if rows else []
        out[sym] = per
    return out


def main():
    os.environ.setdefault("AEGIS_COLLECTION_MODE", "1")
    from app.services.analysis_service import AnalysisService
    from strategy.strategy_engine import StrategyEngine

    snapshot = _snapshot()
    a = AnalysisService()
    engine = StrategyEngine()

    for sym in SYMBOLS:
        candles = snapshot[sym]["1m"]
        if not candles:
            print(f"{sym}: NO CANDLES")
            continue
        # timeframe_summary is the public seam that builds the FEATURE
        # bundle (intelligence.analyze + close/timeframe/symbol) which
        # StrategyEngine.evaluate consumes. Going through analyze()
        # instead runs the whole decision, which needs an account
        # balance and drowns the diagnostic in unrelated output.
        analysis = a.timeframe_summary(candles, "1m", sym)
        print("=" * 70)
        print(f"{sym}   regime={analysis.get('regime')}")
        print("=" * 70)
        # evaluate() returns a DICT whose "strategies" key holds the
        # per-strategy rows; iterating the dict itself yields keys, not
        # results, which is why the first run printed nothing at all.
        try:
            out = engine.evaluate(analysis, symbol=sym)
        except Exception as error:  # noqa: BLE001 - diagnostic tool
            print(f"  evaluate() raised: {type(error).__name__}: {error}")
            continue
        if not isinstance(out, dict):
            print(f"  unexpected return type: {type(out).__name__}")
            continue
        rows = out.get("strategies") or []
        print(f"  SELECTED: {out.get('strategy')} "
              f"valid={out.get('valid')} side={out.get('side')} "
              f"conf={out.get('confidence')} :: {out.get('reason')}")
        for r in rows:
            if not isinstance(r, dict):
                continue
            name = r.get("strategy") or r.get("name") or "?"
            if not (r.get("side") in ("BUY", "SELL") or r.get("valid")):
                continue
            print(
                f"  {name:28s} valid={str(r.get('valid')):5s} "
                f"conf={r.get('confidence')} side={r.get('side')} "
                f"mult={r.get('regime_multiplier')} "
                f":: {r.get('reason')}"
            )
            print(
                f"      sl={r.get('stop_loss')} tp={r.get('take_profit')} "
                f"aligned={r.get('regime_aligned')} "
                f"coll_conflict={r.get('collection_regime_conflict')} "
                f"coll_transition={r.get('collection_transition')}"
            )
        print()


if __name__ == "__main__":
    raise SystemExit(main())
