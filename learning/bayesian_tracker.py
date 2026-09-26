"""
Bayesian win-rate tracker + Kelly position sizing (Phase 9/10 upgrade).

Two classical results, combined:

1. **Beta-Binomial posterior** on each strategy|regime group's win
   rate. Prior Beta(0.5, 0.5) (Jeffreys — maximally uninformative),
   updated by every closed trade: alpha += wins, beta += losses. The
   posterior mean is the shrunk win rate; the 95% credible interval
   comes from the Beta quantiles, so a 3/3 group reports ~[19%, 96%]
   instead of a lying "100%".

2. **Kelly criterion** (Thorp 1966/2006): for a bet that wins `b`
   units per unit risked with probability p and loses 1,

       f* = p - (1 - p) / b

   is the growth-optimal fraction of the account to risk. Full Kelly
   is famously too aggressive for estimated parameters (a 5-point
   win-rate estimation error can push f* past the ruin boundary), so
   this module computes FRACTIONAL Kelly: KELLY_FRACTION x f*, capped
   at KELLY_MAX_FRACTION, floored at 0, and refused outright when the
   sample is below MIN_SAMPLE_FOR_KELLY (prior-dominated posterior).

Outputs are recommendations only — the risk engine stays the
enforcement point (Rules.md: no automatic threshold changes).
State persists to data/learning/bayes.json nightly.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from core.paths import DATA_DIR

BAYES_PATH = DATA_DIR / "learning" / "bayes.json"

PRIOR_ALPHA = 0.5            # Jeffreys prior
PRIOR_BETA = 0.5
CREDIBLE_INTERVAL = 0.95
KELLY_FRACTION = 0.25        # quarter Kelly: growth vs estimation error
KELLY_MAX_FRACTION = 0.02    # hard cap: never recommend > 2% risk
MIN_SAMPLE_FOR_KELLY = 10    # below this the posterior is prior-dominated


def beta_pdf(x, alpha, beta):
    """Exact Beta density (log-gamma normalizer)."""
    if x <= 0.0 or x >= 1.0:
        return 0.0
    return math.exp(
        (alpha - 1) * math.log(x)
        + (beta - 1) * math.log(1.0 - x)
        - (math.lgamma(alpha) + math.lgamma(beta) - math.lgamma(alpha + beta))
    )


def _normalizer(alpha, beta):
    return math.exp(
        math.lgamma(alpha) + math.lgamma(beta) - math.lgamma(alpha + beta)
    )


def beta_cdf(value, alpha, beta, steps=256):
    """Trapezoid CDF of the Beta density on [0, value] (the pdf is
    already normalized — no extra scaling)."""
    if value <= 0.0:
        return 0.0
    if value >= 1.0:
        return 1.0
    width = value / steps
    total = 0.0
    for i in range(steps):
        x0 = i * width
        total += (
            beta_pdf(x0, alpha, beta)
            + beta_pdf(x0 + width, alpha, beta)
        ) * width / 2.0
    return total


def beta_quantile(alpha, beta, probability, tolerance=1e-7):
    """
    Inverse CDF of the Beta distribution at `probability`.

    scipy's beta.ppf is the exact reference; the bisection fallback
    keeps the module usable without scipy.
    """
    if alpha <= 0 or beta <= 0:
        return 0.5
    try:
        from scipy.stats import beta as scipy_beta

        return float(scipy_beta.ppf(probability, alpha, beta))
    except Exception:  # noqa: BLE001 - fallback below
        low, high = 0.0, 1.0
        for _ in range(64):
            mid = (low + high) / 2.0
            if beta_cdf(mid, alpha, beta) < probability:
                low = mid
            else:
                high = mid
            if high - low < tolerance:
                break
        return (low + high) / 2.0


def posterior(wins, losses, alpha0=PRIOR_ALPHA, beta0=PRIOR_BETA):
    """
    Beta posterior summary for one group.

    `mean` is the posterior mean (the shrunk win rate), lower/upper
    the central credible band, `sample` the observed trade count, and
    `shrinkage` how far the prior pulled the raw frequency toward 50%.
    """
    alpha = alpha0 + max(0, int(wins))
    beta = beta0 + max(0, int(losses))
    total = alpha + beta
    mean = alpha / total
    tail = (1.0 - CREDIBLE_INTERVAL) / 2.0
    lower = beta_quantile(alpha, beta, tail)
    upper = beta_quantile(alpha, beta, 1.0 - tail)
    observed = wins + losses
    raw = (wins / observed) if observed else None
    return {
        "alpha": round(alpha, 4),
        "beta": round(beta, 4),
        "mean": round(mean, 4),
        "lower": round(lower, 4),
        "upper": round(upper, 4),
        "sample": observed,
        "raw_win_rate": round(raw, 4) if raw is not None else None,
        "shrinkage": round(mean - raw, 4) if raw is not None else None,
    }


def kelly_fraction(p, b, sample=None):
    """
    Fractional Kelly risk fraction for one trade.

    p: probability of winning (posterior mean preferred)
    b: payoff ratio — average win / average loss, per unit risked
    sample: observed trade count (None = trust p fully)

    Guards, in order: b <= 0 -> no recommendation; p at/below the
    break-even 1/(1+b) -> fraction 0; thin sample -> fraction 0; then
    full Kelly x KELLY_FRACTION, capped at KELLY_MAX_FRACTION.
    """
    result = {
        "p": p,
        "b": b,
        "kelly_raw": None,
        "fraction": 0.0,
        "cap": KELLY_MAX_FRACTION,
        "note": "",
    }
    if not b or b <= 0:
        result["note"] = "no measurable payoff ratio"
        return result
    breakeven = 1.0 / (1.0 + b)
    if p is None or p <= breakeven:
        result["note"] = (
            f"posterior p {p} at/below break-even {breakeven:.3f}"
        )
        return result
    kelly = p - (1.0 - p) / b
    result["kelly_raw"] = round(kelly, 4)
    if sample is not None and sample < MIN_SAMPLE_FOR_KELLY:
        result["note"] = (
            f"sample {sample} < {MIN_SAMPLE_FOR_KELLY}: posterior too "
            "thin to size from"
        )
        return result
    applied = min(max(0.0, kelly) * KELLY_FRACTION, KELLY_MAX_FRACTION)
    result["fraction"] = round(applied, 4)
    return result

def group_recommendations(records):
    """
    Per strategy|regime group: Beta posterior + Kelly recommendation.

    Wins/losses are pnl > 0 / pnl < 0; break-even updates neither.
    Payoff ratio b = mean win / mean |loss| of the group.
    """
    groups = {}
    for record in records:
        strategy = str(record.get("strategy") or "unknown")
        regime = str(record.get("regime") or "unknown")
        pnl = record.get("pnl")
        if pnl is None:
            continue
        key = (strategy, regime)
        stats = groups.setdefault(
            key,
            {"wins": 0, "losses": 0, "win_pnls": [], "loss_pnls": []},
        )
        if pnl > 0:
            stats["wins"] += 1
            stats["win_pnls"].append(float(pnl))
        elif pnl < 0:
            stats["losses"] += 1
            stats["loss_pnls"].append(abs(float(pnl)))

    output = {}
    for (strategy, regime), stats in sorted(groups.items()):
        post = posterior(stats["wins"], stats["losses"])
        mean_win = (
            sum(stats["win_pnls"]) / len(stats["win_pnls"])
            if stats["win_pnls"]
            else None
        )
        mean_loss = (
            sum(stats["loss_pnls"]) / len(stats["loss_pnls"])
            if stats["loss_pnls"]
            else None
        )
        payoff = (
            mean_win / mean_loss
            if mean_win is not None and mean_loss
            else None
        )
        kelly = kelly_fraction(post["mean"], payoff, post["sample"])
        output[f"{strategy}|{regime}"] = {
            "posterior": post,
            "avg_win": round(mean_win, 6) if mean_win is not None else None,
            "avg_loss": (
                round(-mean_loss, 6) if mean_loss is not None else None
            ),
            "payoff_ratio": round(payoff, 3) if payoff else None,
            "kelly": kelly,
        }
    return output


def save_recommendations(recommendations, destination=None):
    destination = Path(destination) if destination else BAYES_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(recommendations, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return destination


def load_recommendations(destination=None):
    destination = Path(destination) if destination else BAYES_PATH
    if not destination.exists():
        return {}
    try:
        return json.loads(destination.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
