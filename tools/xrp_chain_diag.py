"""Exclusive-cause chain diagnostic over the XRP SWING DEV slice (2026-10-25).

THE QUESTION (for the D7 registration)
--------------------------------------
After D6 closed both geometry axes (TP widening D5, stop widening D6 --
validated walks, both refuted), the remaining FAILs at D4 are fee share
30.2% (structural by three independent measurements), P 0.2432, and
**frequency 1.14/day against the operator's 2.0/day benchmark**. The
engine's FUNNEL shows the supply-side pools but its counters OVERLAP
(confluence gates run before the verdict; watch_unconfirmed counts every
WATCH tick), so the printed funnel cannot say WHICH single gate blocks
the most conf>=80 supply, nor which confirmation bit is missing on the
confirmation-blocked pool.

This walk answers both, offline:
  * first-cause attribution in CHAIN ORDER (mirrors
    decision/decision_engine.py execution: confluence conflict -> tp
    floor -> fee wall -> confluence count -> verdict tier ->
    confirmation bits -> confidence gate);
  * bit patterns (trigger/volume/mtf) on the confirmation-blocked pool;
  * every bucket split by decision confidence >= 80.

METHOD / SAFETY (identical to tools/doge_chain_diag.py)
-------------------------------------------------------
READ-ONLY and offline: replays the REAL decision path
(AnalysisService.analyze(backtest=True)) on candles strictly before
DEV_END_UTC, the locked boundary tools/xrp_dev_harness.py uses. The
holdout tail is never loaded. Consumes no engine round, changes no code
the engine runs. The D4 registered env is set BEFORE the engine import
so every gate behaves exactly as it did in the D4 run the checkpoint
numbers come from. MTF parity uses tools/diagnosis_context.

    python -X utf8 -m tools.xrp_chain_diag --stride 3
    python -X utf8 -m tools.xrp_chain_diag --stride 20   # smoke run

CROSS-CHECK: sampled candidate_valid x stride must land near the
engine's 6917 (D2/D3/D4 all measured it); if it does not, the walk is
not replaying the engine's decision layer and the output must not be
read.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import datetime as _dt
import io
import json
import os
import sys
import time

sys.path.insert(0, ".")

# ---- D4 registered env, BEFORE any engine import ----
os.environ["AEGIS_QUIET"] = "1"
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE"] = "80"
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"
os.environ["AEGIS_TP_EXIT_LEG"] = "maker"
os.environ["AEGIS_SL_EXIT_LEG"] = "maker"
os.environ["AEGIS_MAX_RISK_PER_TRADE"] = "0.005"

from app.services.analysis_service import AnalysisService  # noqa: E402
from decision.decision_engine import FUNNEL  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
from tools import diagnosis_context  # noqa: E402
from config.strategy_config import normalize_symbol  # noqa: E402

# ---- Phase C split (LOCKED 2026-10-25; identical to the harness) ----
DEV_END_UTC = _dt.datetime(2026, 9, 16, tzinfo=_dt.timezone.utc)
SYMBOL = normalize_symbol("XRPUSD")
MODE = "SWING"
BALANCE = 100.0
ADMISSION_CONF = 80
ENGINE_VALID = 6917        # D4 funnel's candidate_valid

GRADE_VERDICTS = ("EXECUTE", "HIGH CONVICTION", "GOOD")
BITS = (("t", "trigger"), ("v", "volume"), ("m", "mtf"))

# First-cause chain, in decision_engine execution order.
CHAIN = (
    ("gate_confluence_conflict", "1_conflict"),
    ("gate_tp_distance_floor", "2_tp_floor"),
    ("gate_fee_wall", "3_fee_wall"),
    ("gate_confluence_count", "4_confluence_count"),
)


def _bit_pattern(confirmations: dict) -> str:
    return "".join(c for c, key in BITS if confirmations.get(key)) or "none"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stride", type=int, default=3)
    parser.add_argument("--out", default="data/reports/xrp_chain_diag_2026_10_25.json")
    args = parser.parse_args(argv)

    service = CandleService()
    candles = service.load(symbol=SYMBOL, resolution="1m") or []
    dev_end_ts = int(DEV_END_UTC.timestamp())
    candles = [c for c in candles if int(c.get("time") or 0) < dev_end_ts]
    if not candles:
        print("no dev candles for", SYMBOL)
        return 1
    archives = diagnosis_context.load_archives(service, SYMBOL)
    if not all(archives.values()):
        print(f"WARNING: {SYMBOL} missing 5m/15m archive -- MTF unmeasurable, "
              f"bit attribution will pin mtf False (see diagnosis_context)")
    print(f"dev candles: {len(candles)} (ends "
          f"{_dt.datetime.fromtimestamp(int(candles[-1]['time']), _dt.timezone.utc):%Y-%m-%d %H:%M} UTC), "
          f"stride {args.stride}")

    analysis_service = AnalysisService()

    buckets = collections.Counter()          # first-cause bucket -> ticks
    buckets_hi = collections.Counter()       # ... restricted to conf >= 80
    bits_blocked = collections.Counter()     # bit pattern on confirm-blocked
    bits_blocked_hi = collections.Counter()  # ... conf >= 80
    verdicts_non_grade = collections.Counter()
    fired_joint = collections.Counter()      # raw fired-key sets (valid ticks)
    conf_ready = []                          # conf of ADMISSION_READY ticks
    errors = 0

    started = time.perf_counter()
    ticks = 0
    n = len(candles)
    for index in range(100, n, args.stride):
        window = candles[max(0, index + 1 - 1500): index + 1]
        if len(window) < 100:
            continue
        higher = diagnosis_context.summaries(
            analysis_service, SYMBOL, archives,
            int(window[-1].get("time") or 0),
        )
        before = dict(FUNNEL)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                bundle = analysis_service.analyze(
                    window,
                    balance=BALANCE,
                    symbol=SYMBOL,
                    trade_mode=MODE,
                    backtest=True,
                    timeframe="1m",
                    higher_timeframes=higher,
                )
        except Exception as exc:  # noqa: BLE001 -- count, never mask
            errors += 1
            if errors <= 5:
                print(f"analyze error at index {index}: {type(exc).__name__}: {exc}")
            continue
        fired = {
            k for k, v in FUNNEL.items()
            if v > before.get(k, 0)
        }
        ticks += 1

        decision = bundle.get("decision") or {}
        candidate = decision.get("trade_candidate") or {}
        valid = bool(candidate.get("valid"))
        if not valid:
            buckets["0_candidate_invalid"] += 1
            continue

        fired_joint["+".join(sorted(fired)) or "(none)"] += 1

        conf = candidate.get("confidence")
        try:
            conf_f = float(conf)
        except (TypeError, ValueError):
            conf_f = -1.0
        hi = conf_f >= ADMISSION_CONF

        confirmations = candidate.get("confirmations") or decision.get("confirmations") or {}
        bits_ok = all(confirmations.get(key) for _, key in BITS)
        verdict = str(candidate.get("verdict") or "NO TRADE")
        grade = verdict in GRADE_VERDICTS

        # ---- first cause, chain order ----
        bucket = None
        for key, name in CHAIN:
            if key in fired:
                bucket = name
                break
        if bucket is None:
            if not grade:
                if verdict == "WATCH" and not bits_ok:
                    bucket = "5_watch_unconfirmed"
                    pat = _bit_pattern(confirmations)
                    bits_blocked[pat] += 1
                    if hi:
                        bits_blocked_hi[pat] += 1
                else:
                    bucket = "6_tier_or_other"
                    verdicts_non_grade[verdict] += 1
            elif not bits_ok:
                bucket = "7_grade_bits_missing"
                bits_blocked[_bit_pattern(confirmations)] += 1
                if hi:
                    bits_blocked_hi[_bit_pattern(confirmations)] += 1
            elif not hi:
                bucket = "8_low_conf"
            else:
                bucket = "9_ADMISSION_READY"
                conf_ready.append(conf_f)

        buckets[bucket] += 1
        if hi:
            buckets_hi[bucket] += 1

        if ticks % 5000 == 0:
            print(f"[{ticks}] {100 * index / n:.0f}% {time.perf_counter() - started:.0f}s "
                  f"valid-buckets-so-far {sum(buckets.values())}", flush=True)

    elapsed = time.perf_counter() - started

    # ---- cross-check: does the walk reproduce the engine's funnel? ----
    est_valid = (buckets["9_ADMISSION_READY"]
                 + buckets["8_low_conf"]
                 + sum(v for k, v in buckets.items()
                       if k[0] in "1234567"))
    est_valid *= args.stride
    print("\n" + "=" * 72)
    print(f"ticks {ticks} in {elapsed:.0f}s ({errors} errors) | "
          f"stride {args.stride}")
    print(f"candidate_valid sampled {sum(buckets.values())} "
          f"x stride = {est_valid} (engine measured {ENGINE_VALID})")
    print("\nFIRST-CAUSE CHAIN (all valid ticks -> conf>=80 column):")
    total_valid = sum(buckets.values()) or 1
    for name in sorted(buckets):
        c = buckets[name]
        print(f"  {name:<28} {c:>7}  {100 * c / total_valid:5.1f}%   "
              f"hi={buckets_hi.get(name, 0)}")
    if bits_blocked:
        print("\nBIT PATTERNS on confirmation-blocked (t=trigger v=volume m=mtf):")
        for pat, c in bits_blocked.most_common():
            print(f"  has[{pat:<3}] {c:>6}   hi={bits_blocked_hi.get(pat, 0)}")
    if verdicts_non_grade:
        print("\nnon-grade verdicts (all-bits-set pool):")
        for v, c in verdicts_non_grade.most_common(10):
            print(f"  {v:<24} {c}")
    if fired_joint:
        print("\ntop raw fired-key sets on valid ticks:")
        for pat, c in fired_joint.most_common(12):
            print(f"  {pat:<60} {c}")
    if conf_ready:
        conf_ready.sort()
        print(f"\nADMISSION_READY conf: n={len(conf_ready)} "
              f"median={conf_ready[len(conf_ready) // 2]:.0f} "
              f"min={conf_ready[0]:.0f} max={conf_ready[-1]:.0f}")

    report = {
        "symbol": SYMBOL,
        "mode": MODE,
        "dev_end_utc": DEV_END_UTC.isoformat(),
        "stride": args.stride,
        "ticks": ticks,
        "errors": errors,
        "elapsed_s": round(elapsed, 1),
        "engine_valid_crosscheck": ENGINE_VALID,
        "buckets": dict(buckets),
        "buckets_conf_ge_80": dict(buckets_hi),
        "bit_patterns_blocked": dict(bits_blocked),
        "bit_patterns_blocked_conf_ge_80": dict(bits_blocked_hi),
        "non_grade_verdicts": dict(verdicts_non_grade),
        "fired_key_sets_top": dict(fired_joint.most_common(40)),
        "admission_ready_confs": conf_ready,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    print(f"\nreport -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
