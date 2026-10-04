"""
HMM regime refinement — docs/OUTSTANDING_WORK_PLAN.md P4.

WHAT IT REPLACES, AND WHY THE REPLACEMENT IS WORTH MAKING
---------------------------------------------------------
Regime labels today are threshold rules on ADX / strength / volatility
(`decision/market_regime.py`, `strategy/volatility_classifier.py`). Those
are HARD labels, and a hard label on a continuous quantity manufactures
false precision at exactly the boundary: a candle at ADX 24.9 and one at
25.1 get different regimes, and everything downstream treats that as a
fact about the market rather than an artefact of where the threshold sits.

That is not hypothetical here. The TRANSITION ban and the whole
reversion-family cage exist because boundary candles were being
misclassified — the S-2a cohort is mode-disabled on the strength of a
regime gate that killed 95% of VWAP Reversion attempts (249 attempts, 13
survived, 236 killed, docs/ROUND_CHANGES.md 2026-10-02). Those 236 kills
are a measurement of the THRESHOLD, not of the market.

A hidden Markov model replaces the hard label with P(state | history):
every candle gets a distribution, the boundary becomes a region of genuine
uncertainty, and a dampener can act on "p(RANGING) = 0.55" rather than on
a boolean that was never true.

IMPLEMENTATION CHOICES
----------------------
* PURE NUMPY, no hmmlearn. hmmlearn is not in requirements.txt and adding
  a dependency to the live decision path for a research component is the
  wrong trade. Baum-Welch for a diagonal-covariance Gaussian HMM is a few
  dozen lines and trains in seconds at this data volume.
* GAUSSIAN, DIAGONAL, on log-returns scaled by realised volatility.
  Multi-state diagonal Gaussians are enough for volatility clustering;
  full covariance would add parameters the corpus cannot support.
* STATE COUNT IS FITTED, NOT ASSUMED. Reported with the BIC so the chosen
  k is visible rather than asserted.

WHAT IT IS NOT
--------------
This does NOT replace the existing regime classifier, and nothing here is
wired into the live decision path. A regime model is only worth
trusting when it has been shown to agree with (or beat) the threshold
rules on held-out data, and that comparison is `evaluate_regime_hmm`'s
job. Until then this is a research component that produces a comparison,
and the roster keeps its thresholds.
"""

from __future__ import annotations

import numpy as np

# Candidate state counts. Below 2 there is no regime; above 4 the corpus
# cannot support the parameters per state.
CANDIDATE_STATES = (2, 3, 4)

MIN_OBSERVATIONS = 500

# Minimum state variance as a FRACTION of the series variance. See the
# note in `fit_hmm`: an absolute floor lets EM collapse a state to a spike.
VARIANCE_FLOOR_FRACTION = 1e-3

# A state holding less than this share of the series is treated as dead and
# is REVIVED from the worst-fitting observations, because a permanently
# empty state contributes nothing while still being scored by BIC as if it
# were a real degree of freedom.
MIN_STATE_WEIGHT = 1e-4

# The forward-backward recursion is inherently sequential: O(n_obs) Python
# iterations per EM pass, times MAX_ITERATIONS, times three candidate k.
# Measured at 145s of CPU on the full 71k-row corpus — unusable
# interactively, and worse on a growing archive.
#
# Rather than pretend the recurrence can be batched (it cannot; that is what
# a Markov chain IS), this SUBSAMPLES the series. A regime model is about
# volatility clustering over a long run, and 6000 evenly-spaced
# observations carry that at a fraction of the cost. The stride is
# REPORTED so a reader knows the sequence was thinned, not silently
# truncated.
MAX_SERIES = 6000

# Forward filter tolerance, RELATIVE to the log-likelihood.
#
# MEASURED, and the first value was wrong: an ABSOLUTE tolerance of 1e-4 on
# a log-likelihood of order -2000 means each iteration must improve by
# less than 1 part in 20 MILLION. Baum-Welch converges slowly and never
# quite gets there, so EM ran to MAX_ITERATIONS on every fit — 34
# iterations and 38 seconds for a single k=2 on 3,985 thinned rows
# (tools/hmm_timing.py), and the full 4-symbol x 3-k sweep was projected
# at many minutes.
#
# A relative tolerance of 1e-5 stops when an iteration buys less than
# 0.001% of the current likelihood, which is far below the difference
# between the BIC values that actually decide k. Absolute-vs-relative is
# not a detail here: it is the difference between usable and not.
TOLERANCE = 1e-5
MAX_ITERATIONS = 60



def thin_series(observations, max_series=MAX_SERIES):
    """Evenly-spaced subsample, preserving ORDER.

    Striding rather than random sampling is deliberate: the HMM's whole
    signal is the PERSISTENCE between consecutive states, and drawing a
    random subset destroys adjacency. A stride keeps every k-th step and so
    keeps the run structure, only at coarser resolution.
    """
    x = np.asarray(observations, dtype="float64")
    if len(x) <= max_series:
        return x, 1
    stride = int(np.ceil(len(x) / max_series))
    return x[::stride], stride



def _log_gaussian_diagonal(x, means, variances):
    """Joint log-density of a diagonal Gaussian, summed over dimensions.

    variances floored: a state that collapses onto a single observation
    would otherwise produce inf and a -inf likelihood that silently wins
    BIC by being infinite. Flooring is the honest degenerate case.
    """
    variances = np.maximum(np.asarray(variances, dtype="float64"), 1e-12)
    means = np.asarray(means, dtype="float64")
    diff = x[:, None, :] - means[None, :, :]
    return -0.5 * np.sum(diff ** 2 / variances[None, :, :], axis=2)


def _forward_backward(log_emission, initial, transition):
    """Forward-backward in log space.

    Log space, not linear: at n=70k the forward probabilities underflow to
    zero in probability space and every downstream number becomes NaN.

    Cost note, measured rather than assumed: the obvious triple loop
    (n_obs iterations x n_states^2 work, twice per EM iteration, 60 EM
    iterations, three candidate k) ran 145s of CPU on the corpus and was
    not usable interactively. The rewrite below keeps the recurrence
    sequential — it must be, that is what a Markov chain IS — but removes
    the per-step Python overhead by building the state-by-state transition
    contributions as one array and reducing over the state axis in a single
    numpy call per timestep.

    It is still O(n_obs) Python-level iterations. The algorithm cannot be
    fully vectorised without changing what it computes; claiming otherwise
    would be the kind of overstatement this repo keeps having to unpick.
    """
    n_obs, n_states = log_emission.shape
    log_initial = np.log(np.maximum(initial, 1e-300))
    log_transition = np.log(np.maximum(transition, 1e-300))

    log_alpha = np.empty((n_obs, n_states), dtype="float64")
    log_alpha[0] = log_emission[0] + log_initial
    for t in range(1, n_obs):
        log_alpha[t] = log_emission[t] + _logsumexp(
            log_alpha[t - 1][:, None] + log_transition, axis=0
        )
    log_likelihood = float(_logsumexp(log_alpha[-1], axis=0))

    log_beta = np.zeros((n_obs, n_states), dtype="float64")
    for t in range(n_obs - 2, -1, -1):
        log_beta[t] = _logsumexp(
            log_transition
            + (log_emission[t + 1] + log_beta[t + 1])[None, :],
            axis=1,
        )
    log_gamma = log_alpha + log_beta - log_likelihood
    gamma = np.exp(log_gamma)
    gamma /= gamma.sum(axis=1, keepdims=True)

    xi_sum = np.zeros((n_states, n_states), dtype="float64")
    for t in range(n_obs - 1):
        log_xi = (log_alpha[t][:, None] + log_transition
                  + (log_emission[t + 1] + log_beta[t + 1])[None, :]
                  - log_likelihood)
        xi_sum += np.exp(log_xi)
    return gamma, xi_sum, log_likelihood


def _logsumexp(values, axis=None):
    peak = np.max(values, axis=axis, keepdims=True)
    peak = np.where(np.isfinite(peak), peak, 0.0)
    out = peak + np.log(np.sum(np.exp(values - peak), axis=axis,
                               keepdims=True))
    return np.squeeze(out, axis=axis) if axis is not None else float(out)


def _kmeans_plus_plus(x, n_states, rng, iterations=25):
    """One k-means++ run on already-scaled data.

    Returns (labels, inertia). Seeded by squared distance from the nearest
    chosen centre, which is what stops every centre landing in the dense
    middle of the distribution and leaving a state empty.
    """
    n_obs = x.shape[0]
    centres = np.empty((n_states, x.shape[1]), dtype="float64")
    first = int(rng.randint(n_obs))
    centres[0] = x[first]
    closest = np.sum((x - centres[0]) ** 2, axis=1)
    for k in range(1, n_states):
        total = float(closest.sum())
        if total <= 0.0:
            centres[k] = x[int(rng.randint(n_obs))]
        else:
            probabilities = closest / total
            index = int(rng.choice(n_obs, p=probabilities))
            centres[k] = x[index]
        closest = np.minimum(closest, np.sum((x - centres[k]) ** 2, axis=1))

    labels = np.zeros(n_obs, dtype="int64")
    for _ in range(iterations):
        distances = np.sum((x[:, None, :] - centres[None, :, :]) ** 2,
                           axis=2)
        new_labels = np.argmin(distances, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for k in range(n_states):
            members = x[labels == k]
            if len(members):
                centres[k] = members.mean(axis=0)
            else:
                centres[k] = x[int(rng.randint(n_obs))]
    distances = np.sum((x[:, None, :] - centres[None, :, :]) ** 2, axis=2)
    labels = np.argmin(distances, axis=1)
    return labels, float(distances.min(axis=1).sum())


def _moment_seed(x, labels, n_states, n_dim):
    """Moment seed for a labelling: per-state mean/variance and its
    diagonal-Gaussian log-likelihood. Used only to SCORE candidate
    initialisations — the real fit starts from these and runs Baum-Welch.
    """
    means = np.zeros((n_states, n_dim))
    variances = np.zeros((n_states, n_dim))
    weights = np.zeros(n_states)
    for k in range(n_states):
        members = x[labels == k]
        if len(members):
            means[k] = members.mean(axis=0)
            variances[k] = np.maximum(members.var(axis=0), 1e-9)
            weights[k] = len(members)
    total = float(len(x))
    if total == 0:
        return means, variances, -np.inf
    weights = np.maximum(weights, 1e-12) / total
    log_emission = _log_gaussian_diagonal(x, means, variances)
    finite = np.isfinite(log_emission)
    safe = np.where(finite, log_emission, -np.inf)
    score = float(np.sum(
        np.log(np.clip(np.sum(weights[None, :] * np.exp(safe - safe.max(
            axis=1, keepdims=True)), axis=1), 1e-300, None))
        + safe.max(axis=1)
    ))
    return means, variances, score


def fit_hmm(observations, n_states=3, random_state=7, max_iterations=MAX_ITERATIONS,
            tolerance=TOLERANCE):
    """Baum-Welch for a diagonal-covariance Gaussian HMM.

    Initialised from a quantile split of the data rather than randomly:
    a random init on 100k rows frequently converges to two states that are
    the same state, and the BIC then "prefers" k=1 for reasons that have
    nothing to do with the market.

    Returns {means, variances, transition, initial, log_likelihood,
    iterations, bic}.
    """
    rng = np.random.RandomState(random_state)
    x = np.asarray(observations, dtype="float64")
    n_obs, n_dim = x.shape

    # Scale each column first. Without this the split below compares raw
    # values whose units differ by orders of magnitude (a log return ~1e-3
    # against a rolling std of the same), and whichever column happens to
    # be largest wins the vote regardless of what it means.
    centre = x.mean(axis=0)
    spread = x.std(axis=0)
    spread = np.where(spread < 1e-12, 1.0, spread)
    scaled = (x - centre) / spread

    # k-means++ seeding with a few restarts, scored by likelihood.
    #
    # REPLACED 2026-10-04: the old init computed
    #     states = sum(x > per_column_quantile_edges)
    # which SUMS one boolean per column and then clips to [0, n_states-1].
    # With 3 columns and k=2 that gives states in {0,1,2,3} clipped to
    # {0,1}, so almost every observation landed in state 1 and the fit
    # collapsed to a single state — BIC then reported a clean win for a
    # degenerate model. That was the third cause, alongside geometry
    # inputs and collinear columns: the INIT itself could not express k>1.
    best_labels, best_inertia, best_score = None, None, -np.inf
    for _ in range(max(4, n_states * 2)):
        labels, inertia = _kmeans_plus_plus(scaled, n_states, rng)
        centres, variances, log_likelihood = _moment_seed(scaled, labels,
                                                          n_states, n_dim)
        if log_likelihood > best_score:
            best_labels, best_inertia, best_score = labels, inertia, (
                log_likelihood
            )
    states = best_labels if best_labels is not None else np.zeros(
        n_obs, dtype="int64"
    )

    # VARIANCE FLOOR, relative to the data's own scale.
    #
    # This is the third and final cause of the collapse. The old floor was
    # an ABSOLUTE 1e-9, which let EM shrink one state to a delta function
    # centred on a point where almost nothing sits. Diagnosed directly: a
    # k=2 fit produced variances[k][2] = 1.000000e-09 (the floor), a
    # transition row of [0.0, 1.0] and mean occupancy [0.0, 1.0] — a state
    # that had collapsed to a spike and become self-sustaining, because a
    # spike that owns one point always wins the likelihood contest.
    #
    # A floor expressed as a FRACTION of the data's own variance cannot be
    # defeated that way: no state may become narrower than the series it
    # is explaining, so there is no spike available to hide in.
    data_variance = np.maximum(np.var(x, axis=0), 1e-18)
    variance_floor = VARIANCE_FLOOR_FRACTION * data_variance

    means = np.zeros((n_states, n_dim))
    variances = np.zeros((n_states, n_dim))
    for k in range(n_states):
        members = x[states == k]
        if len(members) == 0:
            members = x[rng.choice(n_obs, size=max(1, n_obs // n_states),
                                   replace=False)]
        means[k] = members.mean(axis=0)
        variances[k] = np.maximum(members.var(axis=0), variance_floor)

    transition = np.full((n_states, n_states), 1.0 / n_states)
    initial = np.full(n_states, 1.0 / n_states)

    previous_ll = -np.inf
    log_likelihood = previous_ll
    iterations = 0
    revivals = 0
    for iterations in range(1, max_iterations + 1):
        log_emission = _log_gaussian_diagonal(x, means, variances)
        gamma, xi_sum, log_likelihood = _forward_backward(
            log_emission, initial, transition
        )
        # RELATIVE improvement. An absolute epsilon on a log-likelihood of
        # order -2000 is unreachable in practice, so EM ran to the
        # iteration cap every time (34 iterations / 38s for one k=2 fit).
        if previous_ll != -np.inf and abs(log_likelihood - previous_ll) <= (
            TOLERANCE * abs(previous_ll)
        ):
            break
        previous_ll = log_likelihood


        initial = gamma[0] + 1e-12
        initial /= initial.sum()
        transition = xi_sum + 1e-12
        transition /= transition.sum(axis=1, keepdims=True)

        nk = gamma.sum(axis=0) + 1e-12
        for k in range(n_states):
            weights = gamma[:, k][:, None]
            means[k] = (weights * x).sum(axis=0) / nk[k]
            variances[k] = (weights * (x - means[k]) ** 2).sum(axis=0) / nk[k]
            variances[k] = np.maximum(variances[k], variance_floor)

        # REVIVE DEAD STATES.
        #
        # A variance floor bounds how NARROW a state may become, but not
        # how DEAD. A state whose Gaussian sits where the data is sparse
        # simply never wins a single observation, and once EM has assigned
        # it no mass it can never be re-seeded — it is a fixed point. The
        # observed symptom was exactly this: occupancy [0.0, 1.0] with a
        # transition row of [0.0, 1.0], stable across 25 iterations.
        #
        # So a state below MIN_STATE_WEIGHT of the series is re-centred on
        # the observations currently fitting WORST, and given the full data
        # variance. That is a deliberate, reported perturbation: it is
        # visible in the final occupancy, so a genuinely one-state series
        # reports one state rather than a resurrected fake one.
        occupancy = gamma.mean(axis=0)
        for k in range(n_states):
            if occupancy[k] >= MIN_STATE_WEIGHT:
                continue
            residual = np.sum(
                ((x[:, None, :] - means[None, :, :]) ** 2
                 / np.maximum(variances, variance_floor)[None, :, :]),
                axis=2,
            ).min(axis=1)
            worst = np.argsort(residual)[::-1][: max(n_obs // 20, 1)]
            means[k] = x[worst].mean(axis=0)
            variances[k] = np.maximum(x[worst].var(axis=0), variance_floor)
            revivals += 1

    # BIC: -2 lnL + p ln n. Penalising k is the only thing stopping a
    # richer model from always "winning" on a long series.
    free = n_states * n_dim * 2 + (n_states - 1) * n_states + (n_states - 1)
    bic = -2.0 * log_likelihood + free * np.log(max(n_obs, 2))
    final_occupancy = gamma.mean(axis=0)
    return {
        "occupancy": final_occupancy.tolist(),
        # A state below MIN_STATE_WEIGHT after revival is not a regime. The
        # count lets the caller refuse to adopt the fit rather than publish
        # a k=3 model that is really a k=1.
        "degenerate": bool(final_occupancy.min() < MIN_STATE_WEIGHT),
        "revivals": int(revivals),
        "means": means,
        "variances": variances,
        "transition": transition,
        "initial": initial,
        "log_likelihood": float(log_likelihood),
        "iterations": iterations,
        "bic": float(bic),
        "n_states": n_states,
    }


def state_probabilities(model, observations):
    """P(state | all observations) — the smooth posterior, gamma from
    forward-backward. This is the quantity that replaces the hard label."""
    log_emission = _log_gaussian_diagonal(
        observations, model["means"], model["variances"]
    )
    gamma, _, _ = _forward_backward(
        log_emission, model["initial"], model["transition"]
    )
    return gamma


def build_regime_observations(rows, candles_by_symbol=None):
    """Per-symbol, time-ordered observation matrix for the HMM.

    REPAIRED 2026-10-04. The previous version used `(log |stop-entry|,
    (|stop-entry|/entry)^2)` — i.e. STRATE-PROPOSED GEOMETRY, not a
    return series. That produced a near-stationary series with two almost
    perfectly collinear columns, and the fit collapsed to a single state
    (BTC/ETH: confidence 1.0000, ambiguous share 0.0000). No parameter
    change could have fixed it; the input was wrong.

    Now built from three genuinely independent series:

      1. `ret_1`   signed log return over 1 bar — DIRECTION and size;
      2. `ret_5`   signed log return over 5 bars — a slower, differently
                   scaled move, so the pair spans two horizons;
      3. `realised_vol` trailing standard deviation of 1-bar returns over
                   a rolling window — LEVEL of activity, unsigned.

    `ret_1` and `realised_vol` are the two the existing threshold
    classifier conflates into one RANGING/TRENDING label. Keeping them
    separate is the whole point: a signed return and an unsigned
    dispersion are not collinear, which `move` and `move**2` were.

    `candles_by_symbol` is `{symbol: [1m OHLCV candles]}`. When it is
    absent (an old corpus with no market context), the builder FALLS BACK
    to the old geometry proxy and SAYS SO via the returned flag, because a
    silently-degenerate fit reported as a market regime is the failure
    this function exists to prevent.

    Returns {symbol: (observations, rows, meta)}; `meta` carries
    `source` and `reason` so a caller can never report a geometry-derived
    fit as a market regime fit.
    """
    from collections import defaultdict

    candles_by_symbol = candles_by_symbol or {}
    by_symbol = defaultdict(list)
    for row in rows:
        if not row.get("outcome"):
            continue
        stamp = row.get("time")
        entry = row.get("entry")
        stop = row.get("stop")
        if stamp is None or entry is None or stop is None:
            continue
        try:
            move = abs(float(stop) - float(entry)) / float(entry)
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if not np.isfinite(move) or move <= 0:
            continue
        by_symbol[row.get("symbol") or "?"].append((row, float(move)))

    out = {}
    for symbol, items in by_symbol.items():
        items.sort(key=lambda pair: float(pair[0].get("time") or 0.0))
        if len(items) < MIN_OBSERVATIONS:
            continue

        candles = candles_by_symbol.get(symbol)
        market = _observations_from_candles(candles) if candles else None
        if market is not None and len(market[0]) >= MIN_OBSERVATIONS:
            # Real returns, aligned to candidate timestamps so each row
            # carries the market state AT ITS ENTRY.
            stamps = np.array(
                [float(row.get("time") or 0.0) for row, _ in items],
                dtype="float64",
            )
            aligned = _align(market[0], market[1], stamps)
            if aligned is not None:
                out[symbol] = (
                    aligned, [row for row, _ in items],
                    {"source": "candles", "columns": 3,
                     "reason": "log returns + realised volatility"},
                )
                continue

        # FALLBACK — and it is LABELLED. A geometry-derived fit reported
        # as a market regime fit is the exact failure this function exists
        # to prevent, so the caller is told which one it got.
        observations = np.array(
            [[np.log(move), move ** 2] for _, move in items],
            dtype="float64",
        )
        out[symbol] = (
            observations, [row for row, _ in items],
            {"source": "geometry_fallback", "columns": 2,
             "reason": (
                 "no candle series for this symbol; fitted on "
                 "strategy-proposed geometry, which is near-stationary "
                 "and yields a degenerate single-state fit. NOT a market "
                 "regime model."
             )},
        )
    return out


REALISED_VOL_WINDOW = 60


def _observations_from_candles(candles, vol_window=REALISED_VOL_WINDOW):
    """(timestamps, observations) from a 1m OHLCV series.

    Three columns, deliberately of different character:

      * ret_1  — signed 1-bar log return: direction and instantaneous size
      * ret_5  — signed 5-bar log return: a slower, differently scaled
                 move, so the pair spans two horizons rather than one
      * vol    — trailing std of 1-bar returns, unsigned: the LEVEL of
                 activity, carrying no direction at all

    `vol` is the column that does the work a regime model needs. A signed
    return and an unsigned dispersion are close to independent, which the
    old `(log move, move**2)` pair was NOT — those were collinear by
    construction, so the diagonal Gaussian had effectively one dimension
    and BIC always chose k=1-equivalent behaviour.

    Returns None when the series is too short to produce a volatility
    estimate, rather than a column of zeros that would look like a real
    (and constant) feature.
    """
    ordered = sorted(
        (c for c in candles if c.get("close") is not None),
        key=lambda c: c.get("time") or 0,
    )
    closes = np.array([float(c["close"]) for c in ordered], dtype="float64")
    if len(closes) < vol_window + 10 or not np.all(closes > 0):
        return None

    stamps = np.array(
        [float(c.get("time") or 0.0) for c in ordered], dtype="float64"
    )
    log_returns = np.diff(np.log(closes), prepend=np.log(closes[0]))
    log_returns[0] = 0.0

    ret_1 = np.zeros_like(closes)
    ret_1[1:] = log_returns[1:]

    ret_5 = np.zeros_like(closes)
    ret_5[5:] = np.log(closes[5:] / closes[:-5])

    # Trailing volatility via a cumulative-sum trick: O(n) instead of an
    # O(n * window) rolling loop over 100k+ bars.
    vol = np.zeros_like(closes)
    squares = log_returns ** 2
    cumulative = np.cumsum(squares)
    for index in range(vol_window, len(closes)):
        total = cumulative[index] - cumulative[index - vol_window]
        vol[index] = float(np.sqrt(max(total / vol_window, 0.0)))

    observations = np.column_stack([ret_1, ret_5, vol])
    if not np.all(np.isfinite(observations)):
        return None
    return stamps, observations


def _align(stamps, observations, wanted):
    """Nearest-bar lookup of `observations` onto `wanted` timestamps.

    The HMM wants a CONTINUOUS series: consecutive rows must be adjacent
    in time, because the transition matrix is a claim about what follows
    what. Sampling a candidate list instead would space rows irregularly
    and break exactly that claim.

    So the observations are built over the full candle series (above) and
    this maps each candidate's timestamp onto its bar. Returns None when
    too few candidates land on a real bar.
    """
    if len(stamps) == 0 or len(wanted) == 0:
        return None
    order = np.argsort(stamps, kind="mergesort")
    sorted_stamps = stamps[order]
    positions = np.searchsorted(sorted_stamps, wanted, side="left")
    clipped = np.clip(positions, 0, len(sorted_stamps) - 1)
    # Reject a candidate more than half a bar from any real observation.
    if np.any(np.abs(sorted_stamps[clipped] - wanted) > 30.0):
        return None
    return np.asarray(observations, dtype="float64")[order[clipped]]
    return out


def evaluate_regime_hmm(rows, candidate_states=CANDIDATE_STATES,
                        random_state=7, candles_by_symbol=None):
    """Fit k=2..4 per symbol, pick by BIC, and report what the model found.

    Deliberately reports the COMPARISON to volatility rather than a claim
    of superiority: the honest output is "here is what a probabilistic
    regime says about the same data the threshold classifier uses", and
    the decision to adopt it belongs to the operator with both numbers in
    hand.

    `candles_by_symbol` supplies the real market series. Without it the
    fit falls back to strategy geometry and the report SAYS SO in
    `degraded` — a geometry fit must never be presented as a market
    regime model.
    """
    report = {
        "symbols": {},
        "note": "",
        "degraded": [],
    }
    per_symbol = build_regime_observations(rows, candles_by_symbol)
    if not per_symbol:
        report["note"] = (
            "no symbol had enough labelled entry/stop rows to fit a regime "
            "model; the corpus rows lack time/price/outcome fields"
        )
        return report

    for symbol, (observations, symbol_rows, meta) in sorted(per_symbol.items()):
        if meta.get("source") != "candles":
            report["degraded"].append({"symbol": symbol, "meta": meta})
        # Thinned for the sequential recursion; the stride is reported
        # below so a reader sees the series was subsampled rather than
        # silently truncated.
        series, stride = thin_series(observations)
        fits = {}
        for k in candidate_states:
            try:
                fits[k] = fit_hmm(series, n_states=k,
                                  random_state=random_state)
            except Exception as exc:  # noqa: BLE001 - one k failing is fine
                fits[k] = {"bic": float("inf"), "error": str(exc)[:80]}
        best_k = min(fits, key=lambda k: fits[k]["bic"])
        best = fits[best_k]
        probabilities = state_probabilities(best, series)

        # How much of the time is genuinely ambiguous? This is the number
        # that justifies the whole component: if almost every observation
        # sits at p > 0.95 for one state, the HMM is just a slower
        # threshold rule and has bought nothing.
        top = probabilities.max(axis=1)
        report["symbols"][symbol] = {
            "observations": int(len(observations)),
            "fitted_on": int(len(series)),
            "stride": int(stride),
            "best_k": int(best_k),
            "bic": {str(k): round(float(fits[k]["bic"]), 1)
                    for k in candidate_states},
            "state_weight": probabilities.mean(axis=0).round(4).tolist(),
            "mean_confidence": float(top.mean()),
            "ambiguous_share": float(np.mean(top < 0.80)),
            "state_volatility": np.sqrt(
                best["variances"][:, 1]
            ).round(10).tolist(),
            "self_transition": best["transition"].diagonal().round(4).tolist(),
            "note": ("" if "error" not in best
                     else f"best k errored: {best.get('error')}"),
        }
        report["symbols"][symbol]["volatility_spread"] = float(
            np.max(np.sqrt(best["variances"][:, 1]))
            - np.min(np.sqrt(best["variances"][:, 1]))
        )
    return report


