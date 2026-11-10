"""Scratch diagnostic (gitignored area, not part of the tree): where does
the decision layer drop FVG candidates? Walks the frozen snapshot through
the REAL decision path and, for ticks where XRPFVG.evaluate() is valid at
the strategy layer, records what the decision candidate says — now with
validity, confidence and verdict, so the question 'does FVG die at the
decision layer like everything else?' gets a measured answer."""
import collections
import contextlib
import io
import json
import os
import sys

os.environ["AEGIS_QUIET"] = "1"
sys.path.insert(0, os.getcwd())

from app.services.analysis_service import AnalysisService  # noqa: E402
from tools import diagnosis_context  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
from strategy.registry import classes_for_symbol  # noqa: E402

# Force-allow FVG for XRPUSD in-process only: the shipped config was
# reverted after the M1 FAIL, but the question is what the decision
# layer DOES with an FVG candidate when one is admitted.
import strategy.strategy_engine as _se  # noqa: E402
_orig_enabled = _se.is_strategy_enabled
def _enabled(symbol, name, trade_mode=None, paused=None):
    if name == "FVG" and str(symbol).upper() == "XRPUSD":
        return True
    return _orig_enabled(symbol, name, trade_mode=trade_mode, paused=paused)
_se.is_strategy_enabled = _enabled

SNAP = "data/execution/entry_supply_snapshot_xrp_10k.json"
candles = json.load(open(SNAP, encoding="utf-8"))
svc = AnalysisService()
archives = diagnosis_context.load_archives(CandleService(), "XRPUSD")
fvg = next(s for s in classes_for_symbol("XRPUSD") if s.name == "XRP FVG")

fvg_valid = 0
chosen = collections.Counter()
confidences = []
verdicts = collections.Counter()
valid_flags = collections.Counter()
reasons = collections.Counter()
ticks = 0

for index in range(100, len(candles), 16):
    window = candles[max(0, index + 1 - 1500): index + 1]
    if len(window) < 100:
        continue
    higher = diagnosis_context.summaries(svc, "XRPUSD", archives,
                                         int(window[-1].get("time") or 0))
    with contextlib.redirect_stdout(io.StringIO()):
        bundle = svc.analyze(window, symbol="XRPUSD", trade_mode="SWING",
                             backtest=True, timeframe="1m",
                             higher_timeframes=higher)
    ticks += 1
    analysis = bundle.get("analysis") or {}
    strat_result = fvg.evaluate(analysis)
    decision = bundle.get("decision") or {}
    candidate = decision.get("trade_candidate") or {}

    if not strat_result.get("valid"):
        continue
    fvg_valid += 1
    winner = str(candidate.get("strategy") or "<none>")
    chosen[winner] += 1
    if "FVG" not in winner:
        continue
    # FVG won the candidate slot: how did the decision layer grade it?
    valid_flags[bool(candidate.get("valid"))] += 1
    verdicts[str(candidate.get("verdict") or "<none>")] += 1
    try:
        confidences.append(float(candidate.get("confidence")))
    except (TypeError, ValueError):
        pass
    for r in [str(x)[:70] for x in (candidate.get("reasons") or [])[:3]]:
        reasons[r] += 1

print(f"ticks={ticks}  FVG-valid ticks={fvg_valid}")
print("when FVG was valid, the chosen candidate was:")
for name, n in chosen.most_common():
    print(f"  {n:4d}  {name}")
print(f"\non the {chosen.get('XRP FVG', 0)} FVG-chosen candidates:")
print(f"  candidate.valid: {dict(valid_flags)}")
print(f"  verdicts: {dict(verdicts.most_common(6))}")
if confidences:
    cs = sorted(confidences)
    print(f"  confidence: min={cs[0]:.0f} p50={cs[len(cs)//2]:.0f} "
          f"max={cs[-1]:.0f}  (collection floor for XRP: see "
          f"collection_confidence_floor)")
print("  top reasons:")
for r, n in reasons.most_common(8):
    print(f"    {n:4d}  {r}")
