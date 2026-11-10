"""D1 PRE-REGISTERED PREDICTION — DOGEUSD SCALP, maker-priced legs.

Operator procedure: docs/SCALP_PROCEDURES_2026_10_27.md sections 4-5.
D0 (2026-10-27) named the fee share as a first hypothesis candidate:
fees 4.8131 against a gross move of 6.3503 on 148 trades = 75.8%.

ONE knob for D1 (the XRP SCALP D1 / SWING D2-D6 precedent), nothing
else changes:

    AEGIS_BACKTEST_ENTRY_LEG=rest
    AEGIS_MAKER_FILL_PROBABILITY=1.0
    AEGIS_TP_EXIT_LEG=maker
    AEGIS_SL_EXIT_LEG=maker

Fill model: p=1.0 rest is the repo's registered rest-candidate
assumption, so the FILL SET is held and only fee RATES move:
0.000590 taker -> 0.000236 maker on every leg = every fee x0.4.

XRP SCALP D1 (2026-10-28) proved the fee-only premise is CONDITIONAL:
a resting entry fills at the signal level instead of the candle price,
so gross also moved (6.83 -> 14.98) and the fee-share band missed.
That is recorded here as a NAMED CONTINGENCY rather than folded into
the prediction, because folding it in would make the band unfalsifiable.

Run BEFORE the D1 launch:

    python -X utf8 -m data.reports.d1_doge_scalp_maker_counterfactual
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402

CHECKPOINT = Path("data/reports/doge_scalp_dev_last_run.json")
OUT = Path("data/reports/d1_doge_scalp_maker_counterfactual.json")

TAKER = 0.000590
MAKER = 0.000236
FACTOR = MAKER / TAKER          # 0.4 exactly

# bars from section 5
PF_BAR = 1.15
SHARE_BAR = 0.25
P_LE0_BAR = 0.20
DD_BAR = 0.20
N_MIN = 20


def main():
    d = json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    rep = d["report"]
    ts = rep["trade_summaries"]
    n0 = rep["total_trades"]
    balance = float(rep["starting_balance"])
    gross_total = float(rep["gross_pnl"])
    span_days = float(d["span_days"])

    fees_new = []
    pnl_new = []
    r_new = []
    wins = 0
    for t in ts:
        f = float(t.get("total_fees") or 0.0)
        p = float(t.get("pnl") or 0.0)
        rk = float(t.get("risk_amount") or 0.0)
        fees_new.append(f * FACTOR)
        pn = p + f - f * FACTOR
        pnl_new.append(pn)
        if rk > 0:
            r_new.append(pn / rk)
        if pn > 0:
            wins += 1

    bal = balance
    peak = balance
    dd = 0.0
    for pn in pnl_new:
        bal += pn
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    dd_pct = dd / balance * 100.0

    fees_new_total = sum(fees_new)
    share = fees_new_total / gross_total if gross_total else float("inf")
    net_total = sum(pnl_new)
    net_r = statistics.fmean(r_new) if r_new else 0.0
    pos = sum(x for x in pnl_new if x > 0)
    neg = -sum(x for x in pnl_new if x < 0)
    pf = (pos / neg) if neg else float("inf")
    wr = 100.0 * wins / len(ts)
    freq = len(ts) / span_days if span_days else 0.0

    boot = bootstrap_expectancy([{"pnl": x} for x in pnl_new], seed=0)
    p_le0 = boot.get("prob_expectancy_leq_zero")
    ci_low = boot.get("ci_lower")

    bars = {
        "1_expectancy_gt0": bool(net_r > 0),
        "1_P_le0_le_0.20": bool(p_le0 is not None and p_le0 <= P_LE0_BAR),
        "2_PF_ge_1.15": bool(pf >= PF_BAR),
        "3_share_le_25pct": bool(share <= SHARE_BAR),
        "5_DD_le_20pct": bool(dd_pct <= DD_BAR),
        "freq_printed_not_scored": freq,
        "void_rolling8h": "D0 carried 11 (ok <= 12); re-read from the run",
    }

    out = {
        "round": "DOGESCALP D1",
        "knob": "entry=rest p=1.0, tp=maker, sl=maker (fee rates x0.4)",
        "checkpoint": str(CHECKPOINT),
        "n0": n0,
        "n_predicted": len(ts),
        "n_band": [n0, n0 + 45],
        "n_band_mechanism": "identical fills assumed; a better equity "
                            "path can only release "
                            "open_refused_daily_cap, never remove a "
                            "trade, so n may not fall below n0",
        "span_days": span_days,
        "predict": {
            "fee_share_pct": round(share * 100, 2),
            "fee_share_band_pct": [round(share * 100 - 2, 2),
                                   round(share * 100 + 2, 2)],
            "fees_total": round(fees_new_total, 4),
            "net_total": round(net_total, 4),
            "net_r": round(net_r, 4),
            "PF": round(pf, 4),
            "P_exp_le_0": round(p_le0, 4) if p_le0 is not None else None,
            "ci_lower": round(ci_low, 4) if ci_low is not None else None,
            "DD_pct_closed_chain": round(dd_pct, 2),
            "DD_band_pct": [round(dd_pct - 3, 2), round(dd_pct + 3, 2)],
            "win_rate_pct": round(wr, 1),
            "freq_per_day": round(freq, 2),
        },
        "bars_predicted": bars,
        "predicted_verdict": (
            "PASS count {}/5".format(
                sum(1 for v in bars.values() if v is True)
            )
        ),
        "contingency_named_2026_10_29": (
            "IF the fee-share band misses, the XRP D1 mechanism is the "
            "first suspect: a resting entry fills at the signal level, "
            "so gross_pnl moves too and the fee-only arithmetic does "
            "not hold. Record BOTH numbers, name the mechanism, do not "
            "refit this round."
        ),
        "n_trades_flipped": sum(
            1 for t, pn in zip(ts, pnl_new)
            if (float(t.get("pnl") or 0) > 0) != (pn > 0)
        ),
    }
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
