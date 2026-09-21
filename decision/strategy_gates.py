"""Pre-registered strategy gates (the kill criteria, written BEFORE results).

Every strategy answers to the same gates; the thresholds were set from
the 2026-09-20 round economics (see Decisions.md) and are NOT re-tuned
after seeing any particular strategy's numbers — that is the whole point
of pre-registration:

- below MIN_SAMPLE_FOR_VERDICT trades: no verdict at all, only evidence
  collection (a 3-trade loss proves nothing; so does a 3-trade win).
- PF < MIN_PF or WR < MIN_WR: the edge does not exist on this sample.
- PF between MIN_PF and REPAIR_PF: edge may exist but the geometry loses
  to costs — REPAIR (re-anchor stops/fees), do not trust yet.
- avg R below MIN_AVG_R at scale: the strategy is structurally negative.
- fee share of gross above MAX_FEE_SHARE: the strategy pays the broker
  more than it pays itself — REPAIR or RETIRE depending on the rest.

Verdicts are advisory research output for the operator; nothing here
mutates execution state (the operator decides, the tooling proposes).
"""

from __future__ import annotations

MIN_SAMPLE_FOR_VERDICT = 20
MIN_WIN_RATE_PCT = 25.0
MIN_PF = 0.60          # below this the edge does not exist on the sample
REPAIR_PF = 1.00       # 0.60-1.00 is "losing but repairable" territory
MIN_AVG_R = -0.35      # at scale, structurally negative
MAX_FEE_SHARE_PCT = 60.0  # fees > 60% of gross = the broker is the edge

# Verdict vocabulary
KEEP = "KEEP"
REPAIR = "REPAIR"
RETIRE = "RETIRE"
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"


def evaluate_gates(stats):
    """Apply the pre-registered gates to one strategy's aggregate stats.

    `stats` keys: trades, win_rate_pct, profit_factor, average_r,
    total_pnl, gross_pnl, total_fees (all None-tolerant).
    Returns {verdict, violated: [...], actions: [...], gates: {...}}.
    """
    trades = int(stats.get("trades") or 0)
    wr = stats.get("win_rate_pct")
    pf = stats.get("profit_factor")
    avg_r = stats.get("average_r")
    total_pnl = stats.get("total_pnl") or 0.0
    gross = stats.get("gross_pnl") or 0.0
    fees = stats.get("total_fees") or 0.0

    if trades < MIN_SAMPLE_FOR_VERDICT:
        return {
            "verdict": INSUFFICIENT,
            "violated": [],
            "actions": [
                f"collect evidence: {trades}/{MIN_SAMPLE_FOR_VERDICT} trades; "
                "no verdict is possible yet"
            ],
            "gates": _gate_snapshot(trades, wr, pf, avg_r, fees, gross),
        }

    violated = []
    actions = []

    if pf is not None and pf < MIN_PF:
        violated.append(f"PF {pf:.3f} < {MIN_PF} (edge absent on sample)")
    if wr is not None and wr < MIN_WIN_RATE_PCT:
        violated.append(f"WR {wr:.1f}% < {MIN_WIN_RATE_PCT}%")
    if avg_r is not None and avg_r < MIN_AVG_R:
        violated.append(f"avg R {avg_r:.3f} < {MIN_AVG_R} (structurally negative)")

    fee_share = None
    if gross > 0 and fees > 0:
        fee_share = 100.0 * fees / gross
        if fee_share > MAX_FEE_SHARE_PCT:
            violated.append(
                f"fees {fee_share:.1f}% of gross > {MAX_FEE_SHARE_PCT}% "
                "(the broker is the edge)"
            )

    # Verdict ladder: any structural-negativity violation retires; PF
    # far below the repair floor retires; inside the repair band repairs.
    structural_negative = avg_r is not None and avg_r < MIN_AVG_R
    pf_absent = pf is not None and pf < MIN_PF
    pf_repairable = pf is not None and MIN_PF <= pf < REPAIR_PF

    if pf_absent and structural_negative:
        verdict = RETIRE
        actions.append(
            "remove: PF below the repair floor AND avg R structurally "
            "negative at scale — no geometry fix can save a negative edge"
        )
    elif pf_absent:
        verdict = RETIRE
        actions.append(
            f"remove: PF {pf:.3f} below {MIN_PF} — the edge does not "
            "exist on this sample"
        )
    elif pf_repairable or violated:
        verdict = REPAIR
        actions.append(
            "repair: re-anchor stops/targets or reduce frequency until "
            "the fee share and WR clear their gates; re-test before trust"
        )
    else:
        verdict = KEEP
        actions.append("keep: all gates passed on the current sample")

    return {
        "verdict": verdict,
        "violated": violated,
        "actions": actions,
        "gates": _gate_snapshot(trades, wr, pf, avg_r, fees, gross),
    }


def _gate_snapshot(trades, wr, pf, avg_r, fees, gross):
    fee_share = 100.0 * fees / gross if gross and fees else 0.0
    return {
        "trades": trades,
        "min_sample": MIN_SAMPLE_FOR_VERDICT,
        "min_win_rate_pct": MIN_WIN_RATE_PCT,
        "min_profit_factor": MIN_PF,
        "repair_profit_factor": REPAIR_PF,
        "min_avg_r": MIN_AVG_R,
        "max_fee_share_pct": MAX_FEE_SHARE_PCT,
        "observed_fee_share_pct": round(fee_share, 2) if fee_share else 0.0,
    }


def print_verdict(name, report) -> None:
    """One-line-per-fact verdict printout for tools and logs."""
    gates = report.get("gates", {})
    print(
        f"{name:<22} {report['verdict']:<22} "
        f"trades={gates.get('trades', '?')}"
    )
    for violation in report.get("violated", []):
        print(f"    VIOLATED: {violation}")
    for action in report.get("actions", []):
        print(f"    ACTION: {action}")
