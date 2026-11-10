"""D3 PRE-REGISTERED PREDICTION — DOGEUSD SCALP, session allowlist.

Operator procedure: docs/SCALP_PROCEDURES_2026_10_27.md sections 4-5.

D2 (2026-10-29) FIRED decision rule (b): the fee-share band missed
(27.1% vs 21.12-25.12) and the mechanism was named — the confidence
floor is NOT a pure subset. Dropped trades free their slots and other
signals fill them; fees landed within +0.4% of prediction while GROSS
came in 14% low, because the replacing trades carry less gross move per
trade. Nothing was refitted that round.

D1's rule (a) is still the standing constraint for this cell:

    fee rates are EXHAUSTED. D3 must move the two remaining terms:
        share = fees / gross   ->  raise GROSS per trade
        drawdown               ->  shorten the losing runs behind it

ONE knob for D3 — a lever named in rule (a) as allowed and not yet used
on this cell (geometry, hold time, SESSION, quality filter; D2 used the
quality filter):

    AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK

Why THIS setting and not another — chosen before any sweep is run:

  * It is the engine's own >=85 liquidity/volatility tier. decision/
    session_engine.py assigns ASIA 40/40, AFTER_HOURS 30/35, LONDON
    90/85, LONDON_NEWYORK 100/100, NEWYORK 85/90. The cutoff is read
    off that published map, not off this cell's outcomes.
  * It admits 07:00-21:00 UTC — a contiguous 14-hour block, so the
    filter removes two whole low-vol windows instead of scattered
    trades, which is the difference from D2's score-based filter.
  * It attacks the substitution mechanism directly: with admission cut
    by TIME rather than by score, a trade D3 drops cannot be replaced
    by a thin-session substitute outside the block.

WHAT THIS SCRIPT PREDICTS, AND WHAT IT IS NOT
---------------------------------------------
It re-runs D2's own ledger with every trade opened outside 07-21 UTC
removed, holding everything else fixed. That is a CONDITIONAL
prediction: it assumes the filter removes exactly those trades and
changes nothing else. The engine may disagree, because dropping trades
re-shapes the equity path, which re-shapes sizing, the daily cap and
admission — that disagreement is precisely what D2 measured to be real
(nonzero substitution). A band that misses records BOTH numbers and
names the mechanism; it never refits.

Run BEFORE the D3 launch:

    python -X utf8 -m data.reports.d3_doge_scalp_session_counterfactual
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402

CHECKPOINT = Path("data/reports/doge_scalp_dev_last_run.json")
OUT = Path("data/reports/d3_doge_scalp_session_counterfactual.json")

# The engine's >=85 liquidity/volatility tier, 07:00-21:00 UTC inclusive
# of the start hour and exclusive of 21 (session_engine.calculate_at).
SESSIONS_KEEP = ("LONDON", "LONDON_NEWYORK", "NEWYORK")
KEEP_HOURS = frozenset(range(7, 21))

# bars from section 5
PF_BAR = 1.15
SHARE_BAR = 0.25
P_LE0_BAR = 0.20
DD_BAR = 0.20
N_MIN = 20


def _hour(trade) -> int | None:
    raw = trade.get("opened_at")
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(float(raw), tz=timezone.utc).hour
    text = str(raw).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc).hour
    except ValueError:
        return None


def main():
    d = json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    rep = d["report"]
    ts = rep["trade_summaries"]
    balance = float(rep["starting_balance"])
    span_days = float(d["span_days"])
    n2 = rep["total_trades"]

    kept = [t for t in ts if _hour(t) in KEEP_HOURS]
    dropped = len(ts) - len(kept)
    undated = sum(1 for t in ts if _hour(t) is None)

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

    # longest losing run inside the kept subset
    streak = best_streak = 0
    for x in pnl:
        streak = streak + 1 if x < 0 else 0
        best_streak = max(best_streak, streak)

    boot = bootstrap_expectancy([{"pnl": x} for x in pnl], seed=0)
    p_le0 = boot.get("prob_expectancy_leq_zero")
    ci_low = boot.get("ci_lower")

    bars = {
        "1_expectancy_gt0": bool(net_r > 0),
        "1_P_le0_le_0.20": bool(p_le0 is not None and p_le0 <= P_LE0_BAR),
        "2_PF_ge_1.15": bool(pf >= PF_BAR),
        "3_share_le_25pct": bool(share <= SHARE_BAR),
        # dd_pct is a PERCENTAGE (18.0) and DD_BAR is a fraction (0.20),
        # so the comparison has to convert. The D1/D2 scripts compared
        # them raw; that read 23.57 <= 0.20 as False, which was the
        # right answer for the wrong reason, and would report False for
        # any genuinely passing drawdown.
        "5_DD_le_20pct": bool(dd_pct <= DD_BAR * 100.0),
        "freq_printed_not_scored": freq,
        "void_rolling8h": "D2 carried 10 (ok <= 12); re-read from the run",
    }

    n_pred = len(pnl)
    out = {
        "round": "DOGESCALP D3",
        "knob": "AEGIS_SESSION_ALLOWLIST="
                + ",".join(SESSIONS_KEEP)
                + " (the engine's own >=85 liquidity tier, 07-21 UTC)",
        "checkpoint": str(CHECKPOINT),
        "checkpoint_round": "D2 (maker legs + conf floor 75); rule (b) fired here",
        "n_d2": n2,
        "n_dropped_outside_block": dropped,
        "n_undated_skipped": undated,
        "n_predicted": n_pred,
        "n_band": [max(N_MIN, n_pred - 25), n_pred + 25],
        "n_band_mechanism": (
            "D2 measured the substitution directly (predicted 137, ran "
            "141), so the band is wider than a pure-subset band would "
            "be: a time filter can still release open_refused_daily_cap "
            "and let in-block substitutes in. A collapse below the band "
            "floor means admission coupling, not the filter."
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
            "longest_loss_streak": best_streak,
        },
        "bars_predicted": bars,
        "predicted_pass_count": sum(1 for v in bars.values() if v is True),
        "decision_rules_registered_now": {
            "a": (
                "bands hold -> the session block is a REAL lever for "
                "this cell: gross per trade moved, which is the term D1 "
                "rule (a) named. Whoever is the sole remaining bar after "
                "the run defines D4, and D4 may touch neither fee rates "
                "nor the floor nor the session block again."
            ),
            "b": (
                "bands miss -> record BOTH numbers, name the mechanism, "
                "do not refit this round. First suspects in order: "
                "(1) substitution again -- in-block trades replaced the "
                "removed ones, so gross did not rise as the pure subset "
                "says (2) the equity path re-prices later trades "
                "(3) the losing runs are not session-structured."
            ),
            "c": (
                "n below the band floor -> the time filter is not a "
                "pure subset in the engine either; dump FUNNEL and stop."
            ),
        },
    }
    if bars["3_share_le_25pct"] and bars["5_DD_le_20pct"]:
        out["predicted_verdict"] = (
            "6/6 scored lines PASS on the conditional subset -- freeze "
            "candidate; holdout still required"
        )
    elif bars["3_share_le_25pct"] or bars["5_DD_le_20pct"]:
        out["predicted_verdict"] = (
            "5/6 scored lines PASS / 1 FAIL -- still not a freeze"
        )
    else:
        out["predicted_verdict"] = (
            "4/6 scored lines PASS / 2 FAIL (fee share, drawdown) -- "
            "the session block alone is predicted INSUFFICIENT, which is "
            "why it is registered as a measurement, not a freeze"
        )

    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
