"""
Acceptance checks for the repaired PM-4 HMM (2026-10-04).

The OLD model was fitted on strategy-proposed geometry and degenerated to
a single state. These checks encode the acceptance criteria stated for the
repair:

  A. non-degenerate state weights -- no state above MAX_DOMINANT, every
                                     state keeps >= MIN_STATE_WEIGHT
  B. BIC selects meaningfully      -- the winner is a real choice, not
                                     always the smallest k
  C. non-collinear features        -- worst |corr| < MAX_COLLINEARITY.
                                     The old (log move, move**2) pair was
                                     ~1.0 BY CONSTRUCTION — the second
                                     named cause of the collapse
  D. causal inference              -- filtering at t equals smoothing at
                                     the final step (no future exists
                                     there), and inference is
                                     deterministic on repeat calls
  E. candles path actually taken   -- source == "candles", never the
                                     geometry fallback
  F. no post-outcome leakage       -- context never carries an outcome

Run:  python -m tools.pm4_acceptance
"""

from __future__ import annotations

import math
import random
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MAX_DOMINANT = 0.985          # a "regime" holding 98.5% of bars is a threshold
MIN_STATE_WEIGHT = 0.02       # every state must be genuinely inhabited
MAX_COLLINEARITY = 0.95
MIN_BIC_SPREAD = 1.0

RESULTS = []


def record(name, passed, detail):
    RESULTS.append((name, bool(passed), detail))
    print(f"[{'PASS' if passed else 'FAIL'}] {name}\n       {detail}")


def synthetic_candles(n=1400, seed=11):
    """A price series with two genuine volatility regimes.

    Low-vol and high-vol segments alternate with runs of 70-200 bars and
    volatility autocorrelates the way intraday volatility actually does,
    so a regime model has something real to separate on the `vol` column.
    """
    rng = random.Random(seed)
    price, out = 100.0, []
    stamp = 1788100320
    in_high, remaining = False, 0
    for _ in range(n):
        if remaining <= 0:
            in_high = not in_high
            remaining = rng.randint(70, 200)
        sigma = 0.0016 if in_high else 0.00035
        remaining -= 1
        price *= math.exp(rng.gauss(0.0, sigma))
        out.append({
            "time": stamp, "close": price,
            "high": price * (1 + abs(rng.gauss(0, sigma))),
            "low": price * (1 - abs(rng.gauss(0, sigma))),
            "volume": 100 + rng.random() * 50,
        })
        stamp += 60
    return out


def synthetic_rows(candles, symbol="BTCUSD"):
    """Candidate rows aligned to the candles, each carrying a real outcome.

    Density matters: MIN_OBSERVATIONS is 500, so `every 2nd bar` is used
    rather than `every 7th` — the fit legitimately refuses anything
    smaller, and a test should respect the real gate rather than raise it.
    """
    rows = []
    for index, candle in enumerate(candles):
        if index % 2:
            continue
        entry = candle["close"]
        rows.append({
            "symbol": symbol, "time": candle["time"],
            "entry": entry, "stop": entry * 0.995, "target": entry * 1.01,
            "outcome": "WIN" if index % 3 else "LOSS",
            "r": 1.0 if index % 3 else -1.0,
        })
    return rows


def check_e_and_fit(candles, rows):
    """The candles path, then fit k=2 and k=3 and pick by BIC."""
    from learning.hmm_regime import (
        build_regime_observations, fit_hmm, state_probabilities,
        thin_series,
    )

    symbols = {r["symbol"] for r in rows}
    per_symbol = build_regime_observations(
        rows, {symbol: candles for symbol in symbols}
    )
    if not per_symbol:
        record("E. candles path actually taken", False,
               "no symbols produced observations at all")
        return None

    symbol = sorted(per_symbol)[0]
    observations, _, meta = per_symbol[symbol]
    record(
        "E. candles path actually taken",
        meta.get("source") == "candles",
        f"source={meta.get('source')!r}, columns={observations.shape[1]}, "
        f"observations={len(observations)}",
    )

    series, stride = thin_series(observations)
    fits = {}
    for k in (2, 3):
        try:
            fits[k] = fit_hmm(series, n_states=k)
        except Exception as exc:  # noqa: BLE001 - one k failing is not fatal
            fits[k] = {"bic": float("inf"), "error": str(exc)[:90],
                       "log_likelihood": -float("inf")}
    if all("error" in f for f in fits.values()):
        record("A. non-degenerate state weights", False,
               "every k failed to fit: "
               + str({k: f.get("error") for k, f in fits.items()}))
        return None

    best_k = min(fits, key=lambda k: fits[k]["bic"])
    best = fits[best_k]
    probabilities = state_probabilities(best, series)

    dominant = float(probabilities.max(axis=1).mean())
    per_state = [float(p) for p in probabilities.mean(axis=0)]
    record(
        "A. non-degenerate state weights",
        dominant < MAX_DOMINANT and min(per_state) >= MIN_STATE_WEIGHT,
        f"dominant-state mean={dominant:.4f} (limit {MAX_DOMINANT}); "
        f"per-state={[round(p, 4) for p in per_state]} "
        f"(floor {MIN_STATE_WEIGHT}); k={best_k}",
    )

    bics = {k: round(float(fits[k]["bic"]), 1) for k in sorted(fits)}
    spread = max(bics.values()) - min(bics.values())
    record(
        "B. BIC selection is meaningful",
        best_k != min(fits) or spread > MIN_BIC_SPREAD,
        f"chosen k={best_k}, BIC={bics}, spread={spread:.1f}",
    )
    return observations, series, best


def check_c(observations):
    """Non-collinearity of the observation columns."""
    columns = np.asarray(observations, dtype="float64").T
    worst, pair = 0.0, None
    for i in range(columns.shape[0]):
        for j in range(i + 1, columns.shape[0]):
            a, b = columns[i], columns[j]
            if a.std() < 1e-12 or b.std() < 1e-12:
                continue
            r = float(abs(np.corrcoef(a, b)[0, 1]))
            if r > worst:
                worst, pair = r, (i, j)
    record(
        "C. observation columns are non-collinear",
        worst < MAX_COLLINEARITY,
        f"worst |corr|={worst:.4f} between columns {pair} "
        f"(limit {MAX_COLLINEARITY}; the old geometry pair was ~1.0)",
    )


def check_d(series, best):
    """Causality and determinism of the inference path."""
    from learning.hmm_regime import (
        _log_gaussian_diagonal, _forward_backward, state_probabilities,
    )

    log_emission = _log_gaussian_diagonal(
        series, best["means"], best["variances"]
    )
    filtered = _forward_backward(
        log_emission, best["initial"], best["transition"]
    )[0]
    smoothed = state_probabilities(best, series)

    # Filtering and smoothing differ in the INTERIOR by design — that is
    # the whole point of using a smoother for research. They must agree at
    # the FINAL step, where no future exists for either to use.
    last_gap = float(np.abs(filtered[-1] - smoothed[-1]).max())
    drift = float(np.abs(state_probabilities(best, series) - smoothed).max())
    interior_gap = float(np.abs(filtered - smoothed).mean())
    record(
        "D. causal filtering, deterministic inference",
        last_gap < 1e-6 and drift < 1e-9,
        f"filtered vs smoothed at final step={last_gap:.2e} (must be ~0 — "
        f"no future data available there); mean interior gap="
        f"{interior_gap:.4f} (expected, smoother sees the future); "
        f"repeat-call drift={drift:.2e}",
    )


def check_f():
    from learning.corpus_schema import MARKET_FIELDS, POST_OUTCOME_FIELDS

    leaked = set(MARKET_FIELDS) & set(POST_OUTCOME_FIELDS)
    record(
        "F. no post-outcome field in context",
        not leaked,
        f"MARKET_FIELDS={len(MARKET_FIELDS)} fields; "
        f"post-outcome={sorted(POST_OUTCOME_FIELDS)}; "
        f"overlap={sorted(leaked)}",
    )


def main():
    print("=" * 72)
    print("PM-4 acceptance checks — repaired HMM regime model")
    print("=" * 72)

    candles = synthetic_candles()
    rows = synthetic_rows(candles)
    print(f"\nsynthetic market: {len(candles):,} bars, "
          f"{len(rows):,} labelled candidates\n")

    outcome = check_e_and_fit(candles, rows)
    if outcome is not None:
        check_c(outcome[0])
        check_d(outcome[1], outcome[2])
    check_f()

    print("\n" + "=" * 72)
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED: " + "; ".join(failed))
    else:
        print("ALL CHECKS PASSED — non-degenerate, non-collinear, causal.")
    print("=" * 72)
    return 1 if failed else 0


def diagnose():
    """Why does the EM still collapse? Measure instead of guessing."""
    from learning.hmm_regime import (
        build_regime_observations, thin_series, fit_hmm,
        _observations_from_candles, _kmeans_plus_plus, state_probabilities,
    )
    import numpy as np

    candles = synthetic_candles()
    rows = synthetic_rows(candles)
    per_symbol = build_regime_observations(
        rows, {r["symbol"]: candles for r in rows}
    )
    symbol = sorted(per_symbol)[0]
    obs = per_symbol[symbol][0]
    print("observation matrix:", obs.shape)
    print("per-column mean :", np.round(obs.mean(axis=0), 8))
    print("per-column std  :", np.round(obs.std(axis=0), 8))

    series, stride = thin_series(obs)
    print(f"thinned to {series.shape} (stride {stride})")

    # Does the data actually HAVE two clusters, before any HMM?
    from learning.hmm_regime import _moment_seed
    rng = np.random.RandomState(7)
    scaled = (series - series.mean(axis=0)) / series.std(axis=0)
    for k in (2, 3):
        labels, inertia = _kmeans_plus_plus(scaled, k, rng)
        counts = np.bincount(labels, minlength=k)
        _, _, score = _moment_seed(scaled, labels, k, series.shape[1])
        print(f"k-means k={k}: inertia={inertia:.2f} counts={counts} "
              f"moment_loglik={score:.1f}")

    fit = fit_hmm(series, n_states=2, random_state=7)
    print("\nEM result:")
    print("  iterations :", fit["iterations"])
    print("  log_lik    :", round(fit["log_likelihood"], 2))
    print("  means      :", np.round(fit["means"], 8))
    print("  variances  :", np.round(fit["variances"], 12))
    print("  transition :", np.round(fit["transition"], 4).tolist())
    print("  initial    :", np.round(fit["initial"], 4).tolist())
    prob = state_probabilities(fit, series)
    print("  per-state mean occupancy:",
          np.round(prob.mean(axis=0), 6).tolist())


if __name__ == "__main__":
    raise SystemExit(main())