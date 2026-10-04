"""Convergence trace for the HMM EM fit.

The relative-tolerance change cut a k=2 BTCUSD fit from 38s to 23s but
still left 32 iterations, which means EM is converging SLOWLY rather
than tripping a cap. This prints the log-likelihood at each iteration so
that is measured rather than assumed: if the curve is still climbing
steeply at iteration 30 the fit genuinely needs the iterations, and if it
has flattened then the remaining work buys nothing.

Read-only.
"""
from __future__ import annotations

import time

import numpy as np

from learning.hmm_regime import (
    _forward_backward,
    _log_gaussian_diagonal,
    build_regime_observations,
    thin_series,
)
from tools.precision_methods_report import load_corpus


def trace(series, n_states=2, iterations=40):
    """Re-implements the EM loop with per-iteration logging."""
    rng = np.random.RandomState(7)
    x = np.asarray(series, dtype="float64")
    n_obs, n_dim = x.shape

    edges = np.quantile(x, np.linspace(0, 1, n_states + 1)[1:-1], axis=0)
    states = np.clip(
        np.sum(x[None, :, :] > edges[:, None, :], axis=0), 0, n_states - 1
    )
    means = np.zeros((n_states, n_dim))
    variances = np.zeros((n_states, n_dim))
    for k in range(n_states):
        members = x[states == k]
        if len(members) == 0:
            members = x[rng.choice(n_obs, size=n_obs // n_states,
                                   replace=False)]
        means[k] = members.mean(axis=0)
        variances[k] = members.var(axis=0) + 1e-9
    transition = np.full((n_states, n_states), 1.0 / n_states)
    initial = np.full(n_states, 1.0 / n_states)

    previous = None
    for step in range(1, iterations + 1):
        started = time.time()
        log_emission = _log_gaussian_diagonal(x, means, variances)
        gamma, xi_sum, ll = _forward_backward(log_emission, initial,
                                               transition)
        if previous is None:
            delta = float("nan")
        else:
            delta = ll - previous
        print(f"  iter {step:>3}  logL {ll:14.3f}  delta {delta:12.6f}  "
              f"rel {abs(delta / previous) if previous else 0:10.2e}  "
              f"{time.time() - started:5.1f}s")

        initial = gamma[0] + 1e-12
        initial /= initial.sum()
        transition = xi_sum + 1e-12
        transition /= transition.sum(axis=1, keepdims=True)
        nk = gamma.sum(axis=0) + 1e-12
        for k in range(n_states):
            w = gamma[:, k][:, None]
            means[k] = (w * x).sum(axis=0) / nk[k]
            variances[k] = np.maximum(
                (w * (x - means[k]) ** 2).sum(axis=0) / nk[k], 1e-9
            )
        previous = ll


def main():
    rows = load_corpus()
    per_symbol = build_regime_observations(rows)
    observations = per_symbol["BTCUSD"][0]
    series, stride = thin_series(observations)
    print(f"BTCUSD {len(observations):,} -> {len(series):,} (stride {stride})")
    trace(series, n_states=2, iterations=40)


if __name__ == "__main__":
    main()

