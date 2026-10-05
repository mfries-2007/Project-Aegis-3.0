"""
Ledger differ and A/B verdict for two strategy configurations.

DISTINGUISH THIS FROM tools/ab_compare.py
-----------------------------------------
`ab_compare.py` (existing) proves the precomputed-series backtest path and
the legacy per-window path produce IDENTICAL decisions. That is an
*engine equivalence* check and must keep doing exactly that.

This is different: it compares two STRATEGY CONFIGURATIONS — different risk
fractions, different maker policy, different sizing — over the same candles
in one process, and reports the difference in the trade ledgers.

WHY ONE PROCESS MATTERS
-----------------------
Two separate processes could see different candle archives (one reloaded
mid-run), different wall-clock times (so different session classification),
and different file contents. Any of those would show up as a "config
difference" that is actually an environment difference. One process, one
loaded candle list, both configs run against that same list — so the only
variable left is the config.

THE VERDICT HAS NO THIRD OUTCOME
--------------------------------
PASS or FAIL against a pre-registered threshold, and nothing else. This
mirrors the S-3 gate deliberately: a gate that can return "promising" is a
gate whose "promising" gets quoted as a pass.

WHY TWO MEASURES, NOT ONE
-------------------------
A config that wins on net R alone may simply be trading MORE — more
positions means more variance and, in a trending sample, more P&L. So the
verdict reports net R AND a risk-adjusted measure, and a config that wins
one while losing the other is reported as exactly that.

THE MOST IMPORTANT TEST IN THE SUITE
------------------------------------
Two IDENTICAL configs must produce ZERO difference. If they do not, the
differ is measuring something other than the config — and every other
verdict it produces is then meaningless.
"""

from __future__ import annotations

# Pre-registered. A config must beat the baseline by this margin in net R
# AND must not be worse on the risk-adjusted measure.
PASS_MARGIN_R = 0.0

# Fields compared per trade. Deliberately the FULL ledger, not a summary
# tuple: a diff that only compares net P&L cannot tell "different entries"
# from "same entries, different sizes".
LEDGER_FIELDS = (
    "symbol", "side", "strategy", "entry", "exit",
    "quantity", "pnl", "net_pnl", "bars",
)


def _normalise(trade):
    out = {}
    for key in LEDGER_FIELDS:
        value = trade.get(key)
        if isinstance(value, float):
            # Round so float noise from a different summation order is not
            # reported as a ledger difference. 1e-9 absolute is far below
            # any rounding affecting a position size, and far above float64
            # accumulation error on realistic P&L magnitudes.
            out[key] = round(value, 9)
        else:
            out[key] = value
    return out


def diff_ledgers(left, right):
    """Compare two trade ledgers field by field, in order.

    Returns {identical, n_left, n_right, only_in_left, only_in_right,
    differing}. Length mismatch is itself a difference — usually the most
    informative one, because it means the configs selected DIFFERENT TRADES
    rather than sizing them differently.
    """
    left_norm = [_normalise(t) for t in left]
    right_norm = [_normalise(t) for t in right]

    result = {
        "identical": False,
        "n_left": len(left_norm),
        "n_right": len(right_norm),
        "only_in_left": [],
        "only_in_right": [],
        "differing": [],
    }

    for index in range(min(len(left_norm), len(right_norm))):
        if left_norm[index] != right_norm[index]:
            keys = sorted(
                k for k in LEDGER_FIELDS
                if left_norm[index].get(k) != right_norm[index].get(k)
            )
            result["differing"].append({
                "index": index,
                "fields": keys,
                "left": {k: left_norm[index].get(k) for k in keys},
                "right": {k: right_norm[index].get(k) for k in keys},
            })
    for index in range(len(right_norm), len(left_norm)):
        result["only_in_left"].append(left_norm[index])
    for index in range(len(left_norm), len(right_norm)):
        result["only_in_right"].append(right_norm[index])

    result["identical"] = (
        not result["differing"]
        and not result["only_in_left"]
        and not result["only_in_right"]
    )
    return result


def _net_r(trades):
    """Total net P&L, preferring net_pnl over pnl.

    FIXED 2026-10-04: this was `net_pnl or pnl or 0.0`, which is wrong for a
    genuinely ZERO net P&L — `0.0` is falsy, so a break-even trade silently
    reported the gross `pnl` instead. Over a ledger that is a systematic
    upward bias, and it made a candidate with net_pnl=0.0 look better than
    it was. The `is None` test below distinguishes "absent" from "zero",
    which is the same unknown-vs-default discipline used throughout this
    session.
    """
    total = 0.0
    for trade_row in trades:
        value = trade_row.get("net_pnl")
        if value is None:
            value = trade_row.get("pnl")
        if value is None:
            value = 0.0
        total += float(value)
    return total


def _profit_factor(trades):
    """Gross win / gross loss, from net_pnl where present.

    Returns None when there are no losses rather than infinity: an
    infinite profit factor is a true fact about the sample but a useless
    number to compare, and None forces the caller to handle it honestly.
    """
    values = []
    for trade_row in trades:
        value = trade_row.get("net_pnl")
        if value is None:
            value = trade_row.get("pnl")
        if value is None:
            value = 0.0
        values.append(float(value))
    wins = sum(v for v in values if v > 0)
    losses = -sum(v for v in values if v < 0)
    if losses <= 0:
        return None
    return wins / losses


def summarise(trades, label):
    net = _net_r(trades)
    return {
        "label": label,
        "n_trades": len(trades),
        "net_r": net,
        "profit_factor": _profit_factor(trades),
        # A risk-adjusted companion to net R. Reported ALONGSIDE net R,
        # never instead of it.
        "net_r_per_trade": net / len(trades) if trades else 0.0,
    }


def verdict(baseline_trades, candidate_trades, margin_r=PASS_MARGIN_R):
    """PASS/FAIL with no third outcome.

    PASS requires the candidate to beat the baseline on net R by
    `margin_r` AND not to be worse on profit factor. Reporting a config
    that wins one and loses the other as exactly that is the point: a
    bigger net R bought by trading more risk is not a better strategy.
    """
    base = summarise(baseline_trades, "baseline")
    cand = summarise(candidate_trades, "candidate")

    delta_r = cand["net_r"] - base["net_r"]
    beats_on_r = delta_r > margin_r

    base_pf = base["profit_factor"]
    cand_pf = cand["profit_factor"]
    if base_pf is None or cand_pf is None:
        pf_ok = None
    else:
        pf_ok = cand_pf >= base_pf

    reasons = []
    if not beats_on_r:
        reasons.append(
            f"candidate net R {cand['net_r']:.3f} does not beat baseline "
            f"{base['net_r']:.3f} by the required {margin_r:.3f}"
        )
    if pf_ok is False:
        reasons.append(
            f"candidate profit factor {cand_pf:.3f} is WORSE than baseline "
            f"{base_pf:.3f} — a larger net R bought with more risk is not a "
            f"better strategy"
        )
    if pf_ok is None:
        reasons.append(
            "profit factor not comparable (no losing trades on one side); "
            "the net-R comparison stands alone and is weaker for it"
        )
    if cand["n_trades"] != base["n_trades"]:
        reasons.append(
            f"trade COUNTS differ ({base['n_trades']} vs "
            f"{cand['n_trades']}) — the configs selected different trades, "
            f"so this is an entry-selection difference, not a sizing one"
        )

    return {
        "verdict": "PASS" if beats_on_r and pf_ok is not False else "FAIL",
        "baseline": base,
        "candidate": cand,
        "delta_net_r": delta_r,
        "beats_on_net_r": beats_on_r,
        "profit_factor_not_worse": pf_ok,
        "reasons": reasons,
    }