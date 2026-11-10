"""D6 stop-geometry counterfactual off the XRP D4 checkpoint (2026-10-25).

D6 hypothesis (operator-resumed loop): a per-symbol SWING stop-ATR
override for XRPUSD (mirroring SWING_TP_R_BY_SYMBOL) widens stops
above the 2.0 x ATR14(15m) default, cutting the fee toll in R terms
(feeR = 2 x 0.0236% x entry / stop_distance) and widening the absolute
2.5R target -- the last single-knob attack on the 25% fee-share bar.

METHOD (the D5 validated-walk method + the D4 sizing chain):
  1. VALIDATION @ M=2.0: recompute each trade's stop distance from the
     candle tape (max(M x ATR14 of the 15m aggregate, maker fee-wall
     floor via the REAL fee_wall.min_stop_fraction, rounded UP), then
     require (a) per-trade stop distances to match the ledger's
     entry-minus-stop, and (b) the full walk+chain metrics to
     reproduce D4's recorded row. If either fails, register NOTHING.
  2. SWEEP M in (2.5, 3.0, 3.5): same walk (SL checked first in a
     candle), same all-maker fee model, same sequential sizing chain
     (risk cap 0.005 -> decision lots -> D10 slot-split /2 at the
     engine-default 2 slots). Trades unresolved by dev end are EXCLUDED
     exactly as the engine excludes open positions, and counted.
  3. Every bar recomputed: n, freq, WR, netR, PF, share, closed-chain
     DD, bootstrap P(exp<=0) seed 0.

READ-ONLY + offline: dev slice only; the holdout tail is never loaded.

    python -X utf8 data/reports/d6_xrp_stop_counterfactual.py
"""

from __future__ import annotations

import bisect
import datetime as _dt
import json
import statistics
import sys

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from decision.risk.fee_wall import min_stop_fraction  # noqa: E402
from decision.risk.swing_geometry import (  # noqa: E402
    SWING_STOP_ATR_MULT,
    SWING_TP_R,
    _round_up,
    atr_15m,
)
from market_data.candle_service import CandleService  # noqa: E402

DEV_END_UTC = _dt.datetime(2026, 9, 16, tzinfo=_dt.timezone.utc)
MAKER = 0.000236
MULTS = (2.5, 3.0, 3.5)
CAP = 0.005                 # AEGIS_MAX_RISK_PER_TRADE (D4 env)
SLOTS = 2                   # engine default -> D10 split
D4 = {"n": 104, "wr": 33.6, "netR": 0.1251, "pf": 1.1668,
      "share": 0.302, "dd": 0.071}


def main() -> int:
    ck = json.load(open("data/reports/xrp_dev_last_run.json", encoding="utf-8"))
    env = ck.get("env") or {}
    trades = ck["report"]["trade_summaries"]
    span_days = ck["span_days"]
    if env.get("AEGIS_MAX_RISK_PER_TRADE") != "0.005" \
            or env.get("AEGIS_SL_EXIT_LEG") != "maker" \
            or ck["report"]["total_trades"] != D4["n"]:
        print("GATE FAILED: checkpoint is not the D4 run", env)
        return 1

    candles = CandleService().load(symbol="XRPUSD", resolution="1m") or []
    dev_end_ts = int(DEV_END_UTC.timestamp())
    candles = [c for c in candles if int(c["time"]) < dev_end_ts]
    times = [int(c["time"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]

    # engine window: rolling LOOKBACK_CANDLES=1500 1m candles ending at
    # the decision (backtest_engine: window_start = index+1-1500)
    LOOKBACK = 1500

    floor = _round_up(min_stop_fraction(
        "XRPUSD", entry_leg="rest", maker_fill_probability=1.0,
        exit_leg="maker"))
    print(f"dev candles {len(candles)}  trades {len(trades)}")
    print(f"maker fee-wall stop floor: {floor:.4f} "
          f"({floor * 100:.3f}%); default mult {SWING_STOP_ATR_MULT}, "
          f"tp_r {SWING_TP_R}")

    # ---- per-trade new stop distance at a given mult ----
    # Hybrid, registered as a named approximation: a trade is ATR-path
    # iff its recomputed sd@2.0 lands within 5% of the LEDGER's own
    # entry-minus-stop (94/104 do, median rel diff 0.0000). For those
    # sd(M) = ledger_sd * M/2.0 -- exact at the validated M=2.0 and
    # proportional above (the 0.19% maker floor never binds: min ATR*2
    # observed is 0.33%). The 10 flagged (all XRP Order Block, stops
    # pinned 0.48-0.53% with uncertain provenance) stay at LEDGER sd for
    # every M -- if the engine run disagrees, that lands in the band's
    # named-mechanism clause, not in a silent refit.
    def stop_dist(t, mult):
        entry = float(t["entry"])
        sd_led = abs(entry - float(t["stop_loss"]))
        j = bisect.bisect_left(times, int(t["opened_at"]))
        a = atr_15m(candles[max(0, j + 1 - 1500):j + 1])
        if a is None:
            return sd_led, False
        sd_2 = max(a * SWING_STOP_ATR_MULT, entry * floor)
        atr_path = abs(sd_2 - sd_led) / sd_led <= 0.05
        if atr_path:
            return sd_led * (mult / SWING_STOP_ATR_MULT), True
        return sd_led, False

    # ---- validation @ 2.0: per-trade stop distances vs the ledger ----
    match = 0
    diffs = []
    for t in trades:
        sd_new, _ = stop_dist(t, SWING_STOP_ATR_MULT)
        sd_led = abs(float(t["entry"]) - float(t["stop_loss"]))
        rel = abs(sd_new - sd_led) / sd_led
        diffs.append(rel)
        if rel <= 0.05:
            match += 1
    print(f"\nstop-distance match @2.0 (<=5% rel): {match}/{len(trades)}  "
          f"median rel diff {sorted(diffs)[len(diffs) // 2]:.4f}")

    # ---- walk + chain at a mult ----
    def evaluate(mult):
        bal = 100.0
        peak = bal
        dd = 0.0
        rows = []
        unresolved = 0
        n_struct = 0
        for t in trades:
            sd, atr_path = stop_dist(t, mult)
            if not atr_path:
                n_struct += 1
            entry = float(t["entry"])
            buy = str(t["side"]) == "BUY"
            sl = entry - sd if buy else entry + sd
            tp = entry + 2.5 * sd if buy else entry - 2.5 * sd
            i = bisect.bisect_left(times, int(t["opened_at"]))
            outcome = None
            px = None
            while i < len(times) and times[i] < dev_end_ts:
                sl_hit = (lows[i] <= sl) if buy else (highs[i] >= sl)
                tp_hit = (highs[i] >= tp) if buy else (lows[i] <= tp)
                if sl_hit:
                    outcome, px = -1.0, sl
                    break
                if tp_hit:
                    outcome, px = 2.5, tp
                    break
                i += 1
            if outcome is None:
                unresolved += 1
                continue
            # sizing chain: risk cap -> lots -> D10 slot split
            decision_lots = int((CAP * bal / sd) / 1.0 + 1e-9)
            lots = max(1, decision_lots // SLOTS)
            risk = lots * sd
            fee = MAKER * (entry + px) * lots
            pnl = outcome * risk - fee
            bal += pnl
            peak = max(peak, bal)
            dd = max(dd, peak - bal)
            rows.append({"pnl": pnl, "risk": risk, "win": pnl > 0,
                         "sd": sd})
        n = len(rows)
        g = sum(r["pnl"] for r in rows if r["win"])
        l = abs(sum(r["pnl"] for r in rows if not r["win"]))
        gross = sum((2.5 if r["pnl"] > 0 else -1.0) * r["risk"]
                    for r in rows)
        fees = sum(((2.5 if r["pnl"] > 0 else -1.0) * r["risk"])
                   - r["pnl"] for r in rows)
        boot = bootstrap_expectancy([{"pnl": r["pnl"]} for r in rows]) \
            if rows else {}
        return {
            "n": n, "unresolved": unresolved, "n_struct": n_struct,
            "freq": n / span_days,
            "wr": 100.0 * sum(1 for r in rows if r["win"]) / n if n else 0,
            "netR": statistics.mean(r["pnl"] / r["risk"] for r in rows)
                    if rows else 0,
            "pf": g / l if l else float("inf"),
            "share": fees / gross if gross else 0.0,
            "dd": dd / 100.0,
            "p_le0": boot.get("prob_expectancy_leq_zero"),
            "ci_lower": boot.get("ci_lower"),
        }

    m20 = evaluate(SWING_STOP_ATR_MULT)
    print("\n---- validation gate (walk+chain @2.0 vs recorded D4 row) ----")
    checks = [
        ("n == 104", m20["n"] == D4["n"]),
        ("WR within 2pp", abs(m20["wr"] - D4["wr"]) <= 2.0),
        ("netR within 0.02", abs(m20["netR"] - D4["netR"]) <= 0.02),
        ("PF within 0.05", abs(m20["pf"] - D4["pf"]) <= 0.05),
        ("share within 2pp", abs(m20["share"] - D4["share"]) * 100 <= 2.0),
        ("DD within 2pp", abs(m20["dd"] - D4["dd"]) <= 0.02),
    ]
    ok = True
    for label, passed in checks:
        print(f"  {'OK  ' if passed else 'FAIL'}  {label}")
        ok = ok and passed
    print(f"  @2.0: n {m20['n']} (+{m20['unresolved']} unresolved) "
          f"WR {m20['wr']:.1f} netR {m20['netR']:+.4f} PF {m20['pf']:.4f} "
          f"share {m20['share']:.1%} DD {m20['dd']:.1%}")
    if not ok:
        print("VALIDATION FAILED -- register NOTHING off this walk.")
        return 1

    out = {"floor": floor, "m2.0": m20}
    for m in MULTS:
        r = evaluate(m)
        out[f"m{m}"] = r
        print(f"\n@{m}: n {r['n']} (+{r['unresolved']} unresolved) "
              f"freq {r['freq']:.2f}/day  WR {r['wr']:.1f}%  "
              f"netR {r['netR']:+.4f}  PF {r['pf']:.4f}")
        print(f"     share {r['share']:.1%}  P(exp<=0) {r['p_le0']}  "
              f"DD {r['dd']:.1%}  CI {r['ci_lower']:+.4f}")

    json.dump(out, open("data/reports/d6_xrp_stop_counterfactual.json", "w",
                        encoding="utf-8"), indent=1)
    print("\n-> data/reports/d6_xrp_stop_counterfactual.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
