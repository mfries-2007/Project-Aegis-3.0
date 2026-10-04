"""PM-3 and PM-4 unit contracts: quantile ladder and HMM correctness.

The HMM is the one component with real numerical machinery, so it is
checked against data with a KNOWN answer: two well-separated Gaussian
states must be recovered, and the posterior must be a valid distribution.

Run:
    python -m pytest tests/test_precision_methods_models.py -q
"""

import numpy as np

from learning.hmm_regime import (
    MAX_SERIES,
    fit_hmm,
    state_probabilities,
    thin_series,
)
from learning.hold_time_quantiles import (
    HOLD_FEATURE_NAMES,
    QUANTILES,
    build_hold_time_dataset,
    fit_quantile_models,
    predict_quantiles,
    quantile_pinball_loss,
)


def _row(bars=10, stop=0.002, tp=0.006, outcome="target", time=0,
         mfe=1.0, mae=0.5):
    return {
        "time": time, "symbol": "BTCUSD", "mode": "SCALP", "side": "BUY",
        "strategy": "Test", "confidence": 70, "entry": 100.0,
        "stop": 100.0 * (1 - stop), "target": 100.0 * (1 + tp),
        "stop_fraction": stop, "tp_fraction": tp,
        "mfe_r": mfe, "mae_r": mae, "bars": bars, "outcome": outcome,
    }


# ------------------------------------------------------------------ PM-3

def test_hold_time_dataset_excludes_the_target_from_features():
    """LEAKAGE GUARD, same shape as the meta-label one: `bars` IS the
    prediction target and must never appear as an input."""
    rows = [_row(bars=10 + i, time=i * 60) for i in range(10)]
    X, y, keep = build_hold_time_dataset(rows)
    assert X.shape[1] == len(HOLD_FEATURE_NAMES)
    for leaked in ("bars", "mfe_r", "mae_r", "outcome"):
        assert leaked not in HOLD_FEATURE_NAMES, (
            f"{leaked} is the target or post-outcome, never a feature"
        )
    assert len(X) == len(y) == int(keep.sum())


def test_hold_time_target_is_in_minutes():
    rows = [_row(bars=15, time=i * 60) for i in range(5)]
    _X, y, _keep = build_hold_time_dataset(rows)
    assert np.allclose(y, 900.0), "bars must be converted to minutes"


def test_quantile_models_are_ordered():
    """A quantile LADDER must be monotone: the 10th percentile cannot sit
    above the 90th. Skewed GBMs can produce crossings, and a crossing
    ladder silently inverts every downstream tail question."""
    rng = np.random.RandomState(3)
    X = rng.normal(size=(600, 3))
    y = rng.lognormal(mean=4.0, sigma=1.0, size=600)
    predictions = predict_quantiles(fit_quantile_models(X, y), X)
    ordered = sorted(QUANTILES)
    for lower, higher in zip(ordered, ordered[1:]):
        assert np.all(predictions[lower] <= predictions[higher] + 1e-6), (
            f"quantile {lower} exceeds {higher} — the ladder is crossed"
        )


def test_quantile_predictions_are_never_negative():
    """Hold time cannot be negative; a quantile model will occasionally
    claim it is and predict_quantiles must clip."""
    rng = np.random.RandomState(4)
    X = rng.normal(size=(300, 3))
    y = rng.normal(loc=1.0, scale=0.1, size=300)   # near-zero holds
    predictions = predict_quantiles(fit_quantile_models(X, y), X)
    for values in predictions.values():
        assert np.all(values >= 0.0), "a negative hold time was predicted"


def test_pinball_loss_is_zero_at_a_perfect_prediction():
    y = np.array([1.0, 2.0, 3.0, 4.0])
    for q in QUANTILES:
        assert abs(quantile_pinball_loss(y, y, q)) < 1e-12


# ------------------------------------------------------------------ PM-4

def test_thin_series_preserves_order_and_reports_stride():
    x = np.arange(1000, dtype="float64").reshape(-1, 1)
    thinned, stride = thin_series(x, max_series=100)
    assert stride == 10
    assert len(thinned) <= 100
    # Order must survive: a random subset would destroy the run structure
    # the HMM exists to measure.
    assert np.all(np.diff(thinned[:, 0]) > 0), "thinning reordered the series"


def test_thin_series_is_a_noop_when_short_enough():
    x = np.arange(50, dtype="float64").reshape(-1, 1)
    thinned, stride = thin_series(x, max_series=100)
    assert stride == 1 and len(thinned) == 50
    assert MAX_SERIES >= 100


def test_hmm_recovers_two_separated_states():
    """The core claim, checked against a known answer.

    Two well-separated Gaussians in long runs must be recovered as two
    states with high self-transition (a regime PERSISTS) and means near
    the truth. If this fails the model is not modelling regimes at all,
    and every downstream use of it would be decoration.
    """
    rng = np.random.RandomState(11)
    quiet = rng.normal(0.0, 0.05, size=(600, 2))
    loud = rng.normal(1.0, 0.05, size=(600, 2))
    series = np.vstack([quiet[:300], loud[:300], quiet[300:], loud[300:]])

    model = fit_hmm(series, n_states=2)
    probabilities = state_probabilities(model, series)

    assert probabilities.shape == series.shape, "posterior shape mismatch"
    assert np.allclose(probabilities.sum(axis=1), 1.0), (
        "state probabilities must sum to 1 on every row"
    )
    assert np.all(probabilities >= 0.0), "negative probability"

    means = np.sort(model["means"][:, 0])
    assert means[1] - means[0] > 0.5, f"states did not separate: {means}"
    assert np.all(np.diag(model["transition"]) > 0.9), (
        f"regimes are not persistent: self-transition "
        f"{np.diag(model['transition'])}"
    )


def test_hmm_bic_penalises_extra_states():
    """BIC must prefer the simpler model when the data does not warrant
    the complexity. Without the penalty, k=4 always 'wins' on a long
    series and the fitted state count is meaningless."""
    rng = np.random.RandomState(12)
    series = rng.normal(0.0, 1.0, size=(1500, 2))    # one blob
    two = fit_hmm(series, n_states=2)
    four = fit_hmm(series, n_states=4)
    assert two["bic"] <= four["bic"], (
        f"BIC preferred the 4-state model ({four['bic']:.1f}) over the "
        f"2-state one ({two['bic']:.1f}) on single-blob data"
    )
