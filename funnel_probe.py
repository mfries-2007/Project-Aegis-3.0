"""Offline bit-pattern diagnostic for XRP SCALP holdout (2026-10-31).

Read-only: replays the REAL decision path (AnalysisService.analyze with
the higher-timeframe context production passes, backtest=True) on the
holdout slice and attributes the candidate-valid pool by confirmation
bits (trigger/volume/mtf) and confidence. No engine round is consumed,
no code the engine runs is changed.

    python funnel_probe.py XRPUSD SCALP 7
"""
import collections
import contextlib
import datetime as _dt
import io
import os
import sys

os.environ["AEGIS_QUIET"] = "1"
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE"] = "80"
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"
os.environ["AEGIS_TP_EXIT_LEG"] = "maker"
os.environ["AEGIS_SL_EXIT_LEG"] = "maker"
os.environ["AEGIS_MAX_RISK_PER_TRADE"] = "0.005"

from app.services.analysis_service import AnalysisService  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
from tools import diagnosis_context  # noqa: E402
from config.strategy_config import normalize_symbol  # noqa: E402

SYMBOL = sys.argv[1] if len(sys.argv) > 1 else "XRPUSD"
MODE = sys.argv[2] if len(sys.argv) > 2 else "SCALP"
DAYS = int(sys.argv[3]) if len(sys.argv) > 3 else 7
STRIDE = int(sys.argv[4]) if len(sys.argv) > 4 else 10
# Optional absolute end date YYYY-MM-DD; overrides the DAYS-from-end slice.
END_DATE = sys.argv[5] if len(sys.argv) > 5 else None

service = CandleService()
candles = service.load(symbol=SYMBOL, resolution="1m") or []
SYMBOL = normalize_symbol(SYMBOL)
if END_DATE:
    end_ts = int(_dt.datetime.strptime(END_DATE, "%Y-%m-%d").replace(
        tzinfo=_dt.timezone.utc).timestamp())
    start_ts = end_ts - 7 * 24 * 3600
    candles = [c for c in candles if start_ts <= int(c.get("time") or 0) < end_ts]
else:
    cutoff_ts = int(candles[-1]["time"]) - DAYS * 24 * 3600
    candles = [c for c in candles if int(c.get("time") or 0) >= cutoff_ts]
archives = diagnosis_context.load_archives(service, SYMBOL)
if not all(archives.values()):
    print(f"WARNING: {SYMBOL} missing 5m/15m archive -- MTF unmeasurable")

analysis_service = AnalysisService()
bits = collections.Counter()
bits_hi = collections.Counter()
valid = 0
fired = 0
sampled = 0
verdicts = collections.Counter()
bits = collections.Counter()
bits_hi = collections.Counter()
conf_buckets = collections.Counter()
edge_buckets = collections.Counter()
risk_buckets = collections.Counter()
quality_buckets = collections.Counter()
n = len(candles)
for index in range(100, n, STRIDE):
    window = candles[max(0, index + 1 - 1500): index + 1]
    if len(window) < 100:
        continue
    sampled += 1
    higher = diagnosis_context.summaries(
        analysis_service, SYMBOL, archives,
        int(window[-1].get("time") or 0),
    )
    with contextlib.redirect_stdout(io.StringIO()):
        result = analysis_service.analyze(
            window,
            balance=100.0,
            symbol=SYMBOL,
            trade_mode=MODE,
            backtest=True,
            timeframe="1m",
            higher_timeframes=higher,
        )
    decision = result.get("decision") or {}
    candidate = decision.get("trade_candidate") or {}
    if not bool(candidate.get("valid")):
        continue
    valid += 1
    verdicts[str(candidate.get("verdict"))] += 1
    f = candidate.get("confirmations") or decision.get("confirmations") or {}
    t = bool(f.get("trigger"))
    v = bool(f.get("volume"))
    m = bool(f.get("mtf"))
    key = "".join(c for c, b in (("t", t), ("v", v), ("m", m)) if b) or "none"
    bits[key] += 1
    conf = candidate.get("confidence")
    try:
        conf_f = float(conf)
    except (TypeError, ValueError):
        conf_f = -1.0
    fired += int(conf_f >= 80)
    if conf_f >= 80:
        bits_hi[key] += 1
        conf_buckets[key] += 1
    # Edge / risk / quality attribution for the non-grade valid pool.
    try:
        edge_f = float(decision.get("expectancy") or 0)
    except (TypeError, ValueError):
        edge_f = 0.0
    try:
        risk_f = float(decision.get("risk_score") or 0)
    except (TypeError, ValueError):
        risk_f = 0.0
    q = str(decision.get("trade_quality") or "").upper()
    if conf_f >= 80:
        edge_buckets[(int(edge_f * 10) // 5) * 5] += 1
        risk_buckets[(int(risk_f) // 10) * 10] += 1
        quality_buckets[q or "?"] += 1

print(f"sampled={sampled} candidate_valid={valid}  conf>=80={fired}")
print("verdict distribution on candidate_valid:")
for k, c in verdicts.most_common():
    print(f"  {k:14s} {c:5d}")
print("ALL candidate_valid by confirmation bits:")
for k, c in bits.most_common():
    print(f"  {k:12s} {c:5d}")
print("conf>=80 subset by confirmation bits:")
for k, c in bits_hi.most_common():
    admitted = k != "none" and "t" in k and ("v" in k or "m" in k)
    print(f"  {k:12s} {c:5d}  admitted={admitted}")
print()
print(f"SCALP confirmation = trigger AND (volume OR mtf)")
print("conf>=80 ticks that the rule STILL rejects:")
rejected = {k: c for k, c in bits_hi.items()
            if not (k != "none" and "t" in k and ("v" in k or "m" in k))}
for k, c in sorted(rejected.items(), key=lambda kv: -kv[1]):
    print(f"  {k:12s} {c:5d}")
print()
print("conf>=80 valid pool -- edge (expectancy) buckets:")
for k, c in sorted(edge_buckets.items()):
    print(f"  {k:5d} {c:5d}")
print("conf>=80 valid pool -- risk_score buckets:")
for k, c in sorted(risk_buckets.items()):
    print(f"  {k:5d} {c:5d}")
print("conf>=80 valid pool -- trade_quality:")
for k, c in quality_buckets.most_common():
    print(f"  {k:5s} {c:5d}")