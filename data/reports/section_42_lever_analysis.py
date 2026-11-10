"""Lever analysis over the §4.2 five-cell matrix (2026-10-24).

Question: of the three candidate single changes -- cheaper FEES,
higher EXPECTANCY (+R), larger SAMPLE -- which moves the most
(cell, line) pairs from FAIL to PASS?

Method
------
Each lever rewrites every cell's trade PnLs (fee scaling k, or a flat
+delta R per trade), recomputes the lines that are functions of trade
PnL through tools.section_42_eval.evaluate_export itself, so no line
definition drifts. Lines that cannot be recomputed from trade data
(L9 delay, L10 neighbourhood, L11 DSR verdict) are held at their
published status and marked -- flips on them are never claimed.

Validation: the fees x1.5 + slippage stress (L8) is recomputed from
trade data, pnl-anchored so the funding component the engine prices
forward is carried (only the fee delta + one exit tick are
re-stressed), and must reproduce the PUBLISHED L8 PFs within tolerance
on every cell whose export still matches its stress sidecar window.
Cells whose export was regenerated after the 2026-10-22 baseline
(hash mismatch vs sidecar) are DRIFT: their L8 is advisory only and
their sidecar is never injected.

    python -X utf8 -m data.reports.section_42_lever_analysis
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from config.instruments import tick_size  # noqa: E402
from learning.trial_accounting import best_of_n_significance  # noqa: E402
from tools.section_42_eval import evaluate_export  # noqa: E402

CELLS = (
    "XRPUSD_SWING_latest",
    "DOGEUSD_SWING_latest",
    "DOGEUSD_SCALP_latest",
    "ETHUSD_SWING_latest",
    "XRPUSD_SCALP_latest",
)

# Published §4.2 baseline 2026-10-22 (validation targets).
PUB = {
    "XRPUSD_SWING_latest":    {"L1": 0, "L2": 1, "L3": 0, "L4": 0, "L5": 0, "L6": 0, "L7": 1, "L8": 0, "L9": 0, "L10": 0, "L8pf": 0.8900, "n": 33},
    "DOGEUSD_SWING_latest":   {"L1": 0, "L2": 0, "L3": 0, "L4": 0, "L5": 0, "L6": 0, "L7": 0, "L8": 0, "L9": 0, "L10": 0, "L8pf": 0.7672, "n": 106},
    "DOGEUSD_SCALP_latest":   {"L1": 0, "L2": 1, "L3": 0, "L4": 0, "L5": 0, "L6": 0, "L7": 1, "L8": 0, "L9": 0, "L10": 0, "L8pf": 0.9158, "n": 143},
    "ETHUSD_SWING_latest":    {"L1": 0, "L2": 1, "L3": 1, "L4": 0, "L5": 0, "L6": 1, "L7": 1, "L8": 1, "L9": 1, "L10": 0, "L8pf": 1.2770, "n": 24},
    "XRPUSD_SCALP_latest":    {"L1": 0, "L2": 0, "L3": 0, "L4": 0, "L5": 0, "L6": 0, "L7": 0, "L8": 0, "L9": 0, "L10": 0, "L8pf": 0.5571, "n": 43},
}
# Published baseline PFs (L3 detail) for the stress-arithmetic check.
PUB_PF = {
    "XRPUSD_SWING_latest": 0.9886,
    "DOGEUSD_SWING_latest": 0.8470,
    "DOGEUSD_SCALP_latest": 1.0175,
    "ETHUSD_SWING_latest": 1.4148,
    "XRPUSD_SCALP_latest": 0.6293,
}
# Held lines (cannot be recomputed from trade data).
HELD = ("L9", "L10", "L11")


def load(name):
    path = Path("data/backtests") / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")), path


def tick_of(export):
    return float(tick_size(export["symbol"]))


def modified(trades, lever, value):
    """Deep-ish copies of trade dicts with pnl rewritten by one lever."""
    out = []
    for t in trades:
        t = dict(t)
        fees = float(t.get("total_fees") or 0.0)
        risk = float(t.get("risk_amount") or 0.0)
        if lever == "fee":
            t["pnl"] = float(t["pnl"]) + (1.0 - value) * fees
        elif lever == "rshift":
            t["pnl"] = float(t["pnl"]) + value * risk
        elif lever == "none":
            pass
        out.append(t)
    return out


def summarize(trades, start_balance):
    pnls = [float(t["pnl"]) for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses else 999.0
    if not losses and wins:
        pf = 999.0
    rs = [r for r in (r_of(t, float(t["pnl"])) for t in trades)
          if r is not None]
    bal = float(start_balance)
    peak = bal
    dd = 0.0
    for t in sorted(trades, key=lambda x: x.get("trade_number") or 0):
        bal += float(t["pnl"])
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    return {
        "average_r": (sum(rs) / len(rs)) if rs else None,
        "profit_factor": round(pf, 4) if losses else None,
        "wins": len(wins),
        "max_drawdown": dd,
    }


def stress_pf(trades, k, tick, slip_ticks, embedded=1.0):
    """PF under fees x1.5 on a nominal already scaled by k + slip.

    Anchored on `pnl` (gross - fees + funding): the engine prices
    funding forward inside pnl, so rebuilding from gross_pnl drops it
    and misses ETH badly (0.87 vs published 1.4148). The stress only
    re-prices what the stress knob touches -- fees from `embedded`
    nominal up to 1.5*k, and one tick against the trader on the exit
    fill. Validated within 0.008 PF on the drift-matching DOGE cells.
    """
    pnls = []
    for t in trades:
        fees = float(t.get("total_fees") or 0.0)
        qty = float(t.get("quantity") or 0.0)
        p = (float(t["pnl"])
             - (1.5 * k - embedded) * fees
             - slip_ticks * tick * qty)
        pnls.append(p)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    if not losses:
        return 999.0
    return sum(wins) / abs(sum(losses))


def r_of(t, pnl_new):
    """The trade's R multiple at a possibly-modified pnl.

    average_r is the mean of the LEDGER's r_multiple field (pinned by
    tools/verify_run_export), not mean(pnl/risk_amount) -- risk_amount
    and the stop-based risk that produced r_multiple differ after lot
    rounding, which is what made L2 parity miss on DOGE SCALP. Unmodified
    trades return the stored r bit-for-bit.
    """
    r_old = float(t.get("r_multiple") or 0.0)
    p_old = float(t.get("pnl") or 0.0)
    if pnl_new == p_old:
        return r_old
    risk_eff = (p_old / r_old) if r_old != 0.0 else float(
        t.get("risk_amount") or 0.0)
    if risk_eff <= 0:
        return None
    return pnl_new / risk_eff


def condition_of(t):
    return t.get("regime") or t.get("condition")


def matrix_landmine(trades, original_matrix):
    """Landmine breaches recomputed from modified pnl; labels unchanged."""
    groups = {}
    for t in trades:
        r = r_of(t, float(t["pnl"]))
        if r is None:
            continue
        groups.setdefault(condition_of(t), []).append(r)
    floor = original_matrix.get("landmine", {}).get("expectancy_floor", -0.15)
    min_tr = original_matrix.get("landmine", {}).get("min_trades", 20)
    breaches = []
    for name, rs in groups.items():
        if name is None:
            continue
        if len(rs) >= min_tr:
            mean = sum(rs) / len(rs)
            if mean < floor:
                breaches.append({"condition": name,
                                 "expectancy_r": round(mean, 4),
                                 "floor": floor, "n": len(rs)})
    return {"breaches": breaches, "expectancy_floor": floor,
            "min_trades": min_tr, "failed": bool(breaches)}


def statuses(lines):
    return {f"L{l['line']}": (1 if l["status"] == "PASS"
                              else 0 if l["status"] == "FAIL" else -1)
            for l in lines}


def evaluate_variant(export, trades_mod, stress_block):
    e = dict(export)
    summary = dict(export.get("summary") or {})
    summary.update(summarize(trades_mod,
                             summary.get("starting_balance") or 25.0))
    e["summary"] = summary
    boot = bootstrap_expectancy(trades_mod)
    ci = {"ci_lower": boot.get("ci_lower"),
          "prob_expectancy_leq_zero": boot.get("prob_expectancy_leq_zero")}
    e["expectancy_ci"] = ci
    if "research" in e and isinstance(e["research"], dict):
        research = dict(e["research"])
        research.pop("bootstrap", None)
        e["research"] = research
    if export.get("condition_matrix") is not None:
        m = dict(export["condition_matrix"])
        if trades_mod is export["trade_summaries"]:
            # Baseline: the evaluator reads the CACHED landmine; keep it
            # so baseline status == the evaluator's own status exactly.
            m["landmine"] = export["condition_matrix"].get("landmine")
        else:
            m["landmine"] = matrix_landmine(trades_mod,
                                            export["condition_matrix"])
        e["condition_matrix"] = m
    if stress_block is not None:
        e["stress_42"] = stress_block
    # trials=grid trials -> uses the export's own DSR block (no re-run);
    # L11 is excluded from flip counts anyway (verdict held).
    dsr = ((export.get("research") or {}).get("sensitivity") or {}) \
        .get("best_cell_dsr") or {}
    trials = dsr.get("trials")
    lines = evaluate_export(e, trials=trials if trials else 1)
    return statuses(lines), lines


def main():
    print("=" * 74)
    print("§4.2 LEVER ANALYSIS -- fees vs expectancy vs sample size (2026-10-24)")
    print("=" * 74)

    data = {}
    for name in CELLS:
        export, path = load(name)
        side = json.loads(path.with_name(path.stem + ".stress_42.json")
                          .read_text(encoding="utf-8"))
        data[name] = (export, side)

    # ---- drift check: export regenerated after its stress sidecar? ----
    print("\n[1] Window drift check (export vs stress sidecar):")
    matching = []
    for name, (export, side) in data.items():
        h_exp = (export.get("dataset_manifest") or {}).get("candle_hash")
        h_side = side.get("candle_hash")
        if h_exp == h_side:
            matching.append(name)
            print(f"    {name:26s} MATCH")
        else:
            print(f"    {name:26s} DRIFT (export regenerated since "
                  f"sidecar; L8 advisory only)")

    # ---- validation: reproduce published L8 PFs on MATCHING cells ----
    print("\n[2] L8 arithmetic validation on drift-matching cells "
          "(fees x1.5 + 1 tick/side):")
    slip_identified = None
    for slip in (0.5, 1.0, 2.0):
        errs = []
        for name in matching:
            export, side = data[name]
            tick = tick_of(export)
            pf = stress_pf(export["trade_summaries"], 1.0, tick, slip)
            errs.append(abs(pf - PUB[name]["L8pf"]))
        worst = max(errs) if errs else 9.9
        print(f"    slip={slip} tick/side: worst |err| vs published = "
              f"{worst:.4f}  per-cell {[round(e,4) for e in errs]}")
        if worst <= 0.010 and slip_identified is None:
            slip_identified = slip
    if slip_identified is None:
        print("    !! no variant reproduces published L8 within 0.010 -- "
              "lever L8 projections below are APPROXIMATE only")
        slip_identified = 1.0
    else:
        print(f"    -> slip={slip_identified} tick/side reproduces the "
              f"published L8 PFs on all matching cells; lever projections "
              f"trusted there (drifted cells advisory)")

    # ---- baseline status through evaluate_export (live vs 10-22) ----
    print("\n[3] Baseline status via evaluate_export vs 10-22 report:")
    base_status = {}
    for name, (export, side) in data.items():
        h_exp = (export.get("dataset_manifest") or {}).get("candle_hash")
        drifted = h_exp != side.get("candle_hash")
        sb = None if drifted else (side.get("stress_42") or {})
        st, _ = evaluate_variant(export, export["trade_summaries"], sb)
        base_status[name] = st
        pub = PUB[name]
        mism = [k for k in ("L1","L2","L3","L4","L5","L6","L7","L8","L9","L10")
                if st.get(k) != pub[k]]
        if not mism:
            print(f"    {name:26s} PARITY OK")
        else:
            tag = "DRIFT-DIFFS" if drifted else "MISMATCH"
            print(f"    {name:26s} {tag} {mism}")

    # ---- levers ----
    print("\n[4] FAIL->PASS flips per lever (lines L1-L8 only; L9/L10/L11 held):")
    levers = [
        ("FEE k=0.80 (-20% fees, D14-measured passive-order saving)",
         "fee", 0.80),
        ("FEE k=0.70 (entries maker-priced)", "fee", 0.70),
        ("FEE k=0.50 (half fees)", "fee", 0.50),
        ("EXPECT +0.05R/trade (the L2 bar itself)", "rshift", 0.05),
        ("EXPECT +0.10R/trade", "rshift", 0.10),
    ]
    results = {}
    for label, kind, val in levers:
        flips = {}
        for name, (export, side) in data.items():
            trades = modified(export["trade_summaries"], kind, val)
            k = val if kind == "fee" else 1.0
            embedded = k if kind == "fee" else 1.0
            tick = tick_of(export)
            l8 = stress_pf(trades, k, tick, slip_identified,
                           embedded=embedded)
            h_exp = (export.get("dataset_manifest") or {}).get("candle_hash")
            drifted = h_exp != side.get("candle_hash")
            if drifted:
                sb = None  # stale sidecar must not re-admit a stale L8
            else:
                sb = {"fees_x1_5_pf": round(l8, 4),
                      "delay_1_candle_pf": (side.get("stress_42") or {})
                      .get("delay_1_candle_pf")}
            st, _ = evaluate_variant(export, trades, sb)
            gained = [ln for ln in ("L1","L2","L3","L4","L5","L6","L7","L8")
                      if base_status[name].get(ln) == 0
                      and st.get(ln) == 1]
            flips[name] = (gained, st, l8)
        total = sum(len(g) for g, _, _ in flips.values())
        cells_hit = sum(1 for g, _, _ in flips.values() if g)
        results[label] = (flips, total, cells_hit)
        print(f"\n    {label}:  {total} cell-line flips across "
              f"{cells_hit}/5 cells")
        for name, (g, _, l8p) in flips.items():
            if g:
                exp0, side0 = data[name]
                h0 = (exp0.get("dataset_manifest") or {}).get("candle_hash")
                drifted = h0 != side0.get("candle_hash")
                if drifted:
                    adv = (f" [drift cell -- L8 could not flip; "
                           f"advisory L8 proj={l8p:.3f}]")
                elif "FEE" in label:
                    adv = f" [levered L8={l8p:.3f}]"
                else:
                    adv = ""
                print(f"      {name:26s} +{g}{adv}")

    # ---- lever C: sample size ----
    print("\n[5] SAMPLE-SIZE lever (L1 + L4/L5 under distribution-held "
          "resampling):")
    import random as _random
    for name, (export, side) in data.items():
        trades = export["trade_summaries"]
        n = len(trades)
        m = export.get("condition_matrix") or {}
        tested = (m.get("coverage") or {}).get("tested") or []
        buckets = {c: (m.get("cells") or {}).get(c, {}).get("n", 0)
                   for c in tested}
        # multiplier so total>=100 and every tested bucket>=30
        need_total = 100.0 / max(n, 1)
        need_bucket = max([30.0 / b for b in buckets.values() if b > 0]
                          or [1.0])
        zero = [c for c, b in buckets.items() if b == 0]
        mult = max(need_total, need_bucket)
        l1_fixable = not zero
        # L4/L5 at n'=ceil(mult*n) resampled from the empirical dist
        pnls = [float(t["pnl"]) for t in trades]
        n2 = int(round(max(n, 100, mult * n)))
        rng = _random.Random(0)
        resampled = []
        for _ in range(4000):
            s = [pnls[rng.randrange(len(pnls))] for _ in range(n2)]
            resampled.append(sum(s) / len(s))
        mu = sum(pnls) / len(pnls)
        p_le0 = sum(1 for s in resampled if s <= 0) / len(resampled)
        boot = bootstrap_expectancy(trades)
        print(f"    {name:26s} n={n:3d} tested-buckets={buckets} "
              f"need_x{mult:.1f} "
              f"L1 {'fixable' if l1_fixable else 'UNFIXABLE (zero-bucket: ' + ','.join(zero) + ')'}"
              f" | at n'={n2} resampled: P(exp<=0) {p_le0:.3f} "
              f"(bar .20) {'PASS' if p_le0 <= 0.20 else 'FAIL'}")

    # ---- L11 proxy under sample growth ----
    # registry grew 142 -> 151 this week (evaluator output 2026-10-24)
    trials = 151
    print(f"\n[6] L11 proxy best-of-N at registry trials={trials}, as n "
          "grows (DSR verdict held FAIL -- needs genuine new data):")
    for name, (export, side) in data.items():
        n = len(export["trade_summaries"])
        wins = int((export.get("summary") or {}).get("wins") or 0)
        for n_target in (n, 100, 200):
            wr = wins / n if n else 0
            w2 = int(round(wr * n_target))
            proxy = best_of_n_significance(w2, trials, n_target)
            print(f"    {name:26s} n={n_target:3d} wr={wr:.0%} "
                  f"proxy={proxy.get('significance'):.4f} "
                  f"{'PASS<=0.25' if (proxy.get('significance') or 1) <= 0.25 else 'FAIL'}")

    print("\n[7] PER-CELL crossing points (L8 fee multiplier k at which "
          "stressed PF crosses 1.00):")
    for name, (export, side) in data.items():
        tick = tick_of(export)
        lo, hi = 0.3, 3.0
        for _ in range(40):
            mid = (lo + hi) / 2
            pf = stress_pf(export["trade_summaries"], mid, tick,
                           slip_identified)
            if pf > 1.0:
                lo = mid
            else:
                hi = mid
        k_star = (lo + hi) / 2
        h_exp = (export.get("dataset_manifest") or {}).get("candle_hash")
        drift = ("" if h_exp == side.get("candle_hash")
                 else " [DRIFT cell: published L8 stale]")
        print(f"    {name:26s} published L8={PUB[name]['L8pf']:.4f} -> "
              f"crosses 1.00 at base-fee factor k={k_star:.3f} "
              f"({(1-k_star)*100:.0f}% fee cut required){drift}")


if __name__ == "__main__":
    main()
