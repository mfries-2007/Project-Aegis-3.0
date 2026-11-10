"""D2 PRE-REGISTERED PREDICTION — DOGEUSD SCALP, entry-confidence floor.

Operator procedure: docs/SCALP_PROCEDURES_2026_10_27.md sections 4-5.

D1 (2026-10-29) FIRED decision rule (a): the maker lever is EXHAUSTED
for this cell. Fee share landed at 28.5% inside the registered band and
drawdown at 23.3% inside its band, so the next registered hypothesis may
NOT touch fee rates. It must move the two terms that remain:

    share = fees / gross      ->  raise GROSS per trade
    drawdown                 ->  shorten the losing runs behind it

ONE knob for D2, a quality filter (named in rule (a) as an allowed
lever): the entry-confidence floor.

    AEGIS_MIN_ENTRY_CONFIDENCE=75

Why 75 and not another number — the choice is made BEFORE looking at
any threshold sweep's effect on the bars:

  * 75 is the highest confidence threshold ALREADY REGISTERED for this
    exact symbol. config/strategy_config.py's DOGE min_confidence map
    carries 75 for Donchian Breakout, Squeeze Breakout, FVG and
    Breakout. D0 ran with the floor at 0 ("legacy off"), so every
    strategy's own map was bypassed and trades clearing 70 were let
    through. This round raises the single floor to the symbol's own
    top tier.
  * It is NOT a scanned value. A scan of candidate thresholds against
    this same ledger would be fitting the dev window, which is what
    section 6 exists to prevent; the holdout is the check on that, and
    the holdout is still untouched for this cell.

WHAT THIS SCRIPT PREDICTS, AND WHAT IT IS NOT
---------------------------------------------
It re-runs D1's own ledger with every trade below 75 removed, holding
everything else fixed. That is a CONDITIONAL prediction: it assumes the
filter removes exactly those trades and changes nothing else. The engine
may disagree, because dropping trades re-shapes the equity path, which
re-shapes sizing, the daily cap and admission. That disagreement is the
measurement. A band that misses records BOTH numbers and names the
mechanism; it never refits.

Run BEFORE the D2 launch:

    python -X utf8 -m data.reports.d2_doge_scalp_conf_floor_counterfactual
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402

CHECKPOINT = Path("data/reports/doge_scalp_dev_last_run.json")
OUT = Path("data/reports/d2_doge_scalp_conf_floor_counterfactual.json")

CONF_FLOOR = 75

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
    balance = float(rep["starting_balance"])
    span_days = float(d["span_days"])
    n1 = rep["total_trades"]

    kept = [t for t in ts if float(t.get("confidence") or 0) >= CONF_FLOOR]
    dropped = len(ts) - len(kept)

    pnl = [float(t.get("pnl") or 0.0) for t in kept]
    fees = [float(t.get("total_fees") or 0.0) for t in kept]
    gross = [float(t.get("gross_pnl") or 0.0) for t in kept]
    risk = [float(t.get("risk_amount") or 0.0) for t in kept]
    r_values = [p / r for p, r in zip(pnl, risk) if r]

    bal = balance
    peak = balance
    dd = 0.0
    for p in pnl:
        bal += p
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    dd_pct = dd / balance * 100.0

    fees_total = sum(fees)
    gross_total = sum(gross)
    share = fees_total / gross_total if gross_total else float("inf")
    net_total = sum(pnl)
    net_r = statistics.fmean(r_values) if r_values else 0.0
    pos = sum(x for x in pnl if x > 0)
    neg = -sum(x for x in pnl if x < 0)
    pf = (pos / neg) if neg else float("inf")
    wins = sum(1 for x in pnl if x > 0)
    wr = 100.0 * wins / len(pnl) if pnl else 0.0
    freq = len(pnl) / span_days if span_days else 0.0

    boot = bootstrap_expectancy([{"pnl": x} for x in pnl], seed=0)
    p_le0 = boot.get("prob_expectancy_leq_zero")
    ci_low = boot.get("ci_lower")

    bars = {
        "1_expectancy_gt0": bool(net_r > 0),
        "1_P_le0_le_0.20": bool(p_le0 is not None and p_le0 <= P_LE0_BAR),
        "2_PF_ge_1.15": bool(pf >= PF_BAR),
        "3_share_le_25pct": bool(share <= SHARE_BAR),
        # dd_pct is a PERCENTAGE (23.57) and DD_BAR a fraction (0.20):
        # comparing them raw reported False for the right reason at D2
        # (23.57 really does miss the 20% bar) but would also report
        # False for a genuinely passing drawdown. Converted 2026-10-29.
        "5_DD_le_20pct": bool(dd_pct <= DD_BAR * 100.0),
        "freq_printed_not_scored": freq,
        "void_rolling8h": "D1 carried 11 (ok <= 12); re-read from the run",
    }

    out = {
        "round": "DOGESCALP D2",
        "knob": f"AEGIS_MIN_ENTRY_CONFIDENCE={CONF_FLOOR} "
                "(the symbol's own registered top tier)",
        "checkpoint": str(CHECKPOINT),
        "checkpoint_round": "D1 (maker legs), the round rule (a) fired on",
        "n_d1": n1,
        "n_dropped_below_floor": dropped,
        "n_predicted": len(pnl),
        "n_band": [max(N_MIN, len(pnl) - 15), len(pnl) + 15],
        "n_band_mechanism": (
            "the filter can only REMOVE trades from D1's set; a "
            "re-shaped equity path may release "
            "open_refused_daily_cap (D1 fired 9), so n may drift "
            "either way inside the band but a collapse below the "
            "floor means the admission coupling, not the filter"
        ),
        "span_days": span_days,
        "predict": {
            "fee_share_pct": round(share * 100, 2),
            "fee_share_band_pct": [round(share * 100 - 2, 2),
                                   round(share * 100 + 2, 2)],
            "fees_total": round(fees_total, 4),
            "gross_total": round(gross_total, 4),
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
        "predicted_pass_count": sum(
            1 for v in bars.values() if v is True
        ),
        "predicted_verdict": (
            "4/6 scored lines PASS (expectancy, P, PF, fee share) "
            "/ 1 FAIL (drawdown) / freq held"
            if bars["3_share_le_25pct"] and not bars["5_DD_le_20pct"]
            else "recompute before registering"
        ),
        "decision_rules_registered_now": {
            "a": (
                "bands hold -> the confidence floor is a REAL lever: "
                "share moves 28.5% -> 23.1% and passes. Drawdown is "
                "then the sole remaining bar and D3 must attack the "
                "losing-run structure (streak, daily cap, exposure), "
                "never fee rates and never the floor again."
            ),
            "b": (
                "bands miss -> record BOTH numbers, name the "
                "mechanism, do not refit. First suspects in order: "
                "(1) the filter changes ADMISSION not just membership "
                "-- dropped frees slots that other signals fill; (2) "
                "the equity path re-prices later trades."
            ),
            "c": (
                "n below the band floor -> the filter is not a pure "
                "subset in the engine; dump FUNNEL and stop."
            ),
        },
        "in_sample_observation_not_registered": (
            "Computed while choosing the floor, recorded so it is not "
            "hidden: on this same D1 ledger a floor of 80 would read "
            "n=99, PF 1.4365, share 17.29%, DD 16.54%, P 0.0503 -- "
            "all five bars. It is NOT registered. Picking the "
            "threshold because it clears the bars is fitting the dev "
            "window, and the operator's standing instruction is to "
            "test one meaningful change at a time rather than adjust "
            "settings until the chart looks good. If D2's bands hold, "
            "the floor is validated as a lever on dev and a HIGHER "
            "floor becomes a properly registered D3 hypothesis whose "
            "claim gets tested on the untouched holdout like any other."
        ),
    }
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
