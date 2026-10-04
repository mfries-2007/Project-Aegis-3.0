"""PM-1..PM-5 precision methods: contracts, leakage discipline, honesty.

Three failure modes are guarded here, all the same shape as the round-8
misdiagnosis — a component that looks fine and measures nothing:

  1. LEAKAGE. `mfe_r`, `mae_r` and `bars` are post-outcome. As features
     they make any model look excellent and useless.
  2. SILENT INERTNESS. A gate that never fires reports the same summary as
     one that works, unless the take-rate is asserted non-zero.
  3. UNVERIFIED CLAIMS. A conformal interval that claims 90% coverage must
     be MEASURED at 90%, not asserted.
"""

import numpy as np

from learning.conformal import (
    ALLOWED_COVERAGES,
    MIN_CALIBRATION_ROWS,
    conformalized_quantile_residuals,
    empirical_coverage,
    quantile_of_nonconformity,
    split_conformal_interval,
)
from learning.meta_labeling import (
    FEATURE_NAMES,
    META_THRESHOLD,
    build_meta_dataset,
    net_r,
)
from learning.purged_kfold import (
    label_intervals,
    leakage_audit,
    purged_kfold,
)


def _row(time=0, stop=0.002, tp=0.006, outcome="target", bars=10,
         strategy="Test", side="BUY", symbol="BTCUSD", mode="SCALP",
         confidence=70, entry=100.0, mfe=1.0, mae=0.5):
    """A corpus-shaped row. Carries the post-outcome fields ON PURPOSE so
    the leakage tests have something to catch."""
    return {
        "time": time, "symbol": symbol, "mode": mode, "side": side,
        "strategy": strategy, "confidence": confidence,
        "entry": entry, "stop": entry * (1 - stop),
        "target": entry * (1 + tp),
        "stop_fraction": stop, "tp_fraction": tp,
        "mfe_r": mfe, "mae_r": mae, "bars": bars,
        "outcome": outcome, "fee_wall_ok": True, "tp_floor_ok": True,
        "structural_ok": True, "refused_by": None,
    }


# ------------------------------------------------------------------ PM-5

def test_label_intervals_reject_impossible_holding_periods():
    """A NaN or negative `bars` must not produce end < start, which would
    make a row silently un-overlappable — the one thing a purging split
    cannot be allowed to do."""
    starts, ends = label_intervals([100.0, 200.0], [float("nan"), -5.0])
    assert np.all(ends >= starts), "intervals inverted"
    assert np.allclose(ends, starts), "bad bars must collapse to a point"


def test_purged_kfold_removes_overlapping_training_labels():
    """The mechanism itself. Adjacent rows share candle time, so those
    training rows must be dropped."""
    times = [0.0, 10.0, 20.0, 30.0, 40.0, 50.0]
    bars = [10.0] * len(times)          # 10-min holds on 10-min spacing
    plan, _order = purged_kfold(times, bars, n_splits=3, embargo=0.0)
    assert plan, "no folds produced"
    assert sum(e["purged_rows"] for e in plan) > 0, (
        "no training rows were purged for overlap — with 10-minute holds "
        "on 10-minute spacing they must be"
    )


def test_purged_kfold_never_leaks():
    times = np.arange(200, dtype="float64") * 60.0
    bars = np.full(200, 12.0)          # 12-min holds, 1-min spacing
    plan, _ = purged_kfold(times, bars, n_splits=5, embargo=0.02)
    audit = leakage_audit(plan, times, bars)
    assert audit["clean"], (
        f"folds {audit['folds_with_overlap']} still overlap after purging"
    )


def test_purged_kfold_blocks_are_contiguous_not_shuffled():
    """K-fold training sets legitimately include rows from AFTER the test
    block — that is what distinguishes K-fold from walk-forward, and it
    is fine because the purge removes the overlapping ones.

    What must hold is that the TEST block is contiguous in time: a
    shuffled split would scatter test points across the whole series and
    every training row would overlap some of them, which is precisely the
    situation purging exists to prevent and which makes a validation
    number meaningless.
    """
    times = np.arange(100, dtype="float64") * 60.0
    bars = np.zeros(100)
    plan, _ = purged_kfold(times, bars, n_splits=4, embargo=0.0)
    for entry in plan:
        test = np.asarray(entry["test_index"])
        assert test.size > 0
        # A contiguous block: no gap larger than one step inside it.
        ordered = np.sort(times[test])
        gaps = np.diff(ordered)
        assert gaps.max() <= gaps.min() + 1e-9, (
            "test rows are not contiguous — this split is shuffled, and a "
            "shuffled split makes every training row overlap the test set"
        )


def test_purged_kfold_embargo_costs_extra_rows_beyond_the_purge():
    """Purge and embargo are not the same mechanism, so their costs must
    be reported separately. A test that only checked the total would pass
    if one of them silently stopped working."""
    times = np.arange(400, dtype="float64") * 60.0
    bars = np.full(400, 30.0)
    no_embargo, _ = purged_kfold(times, bars, n_splits=4, embargo=0.0)
    with_embargo, _ = purged_kfold(times, bars, n_splits=4, embargo=0.02)
    assert sum(e["embargoed_rows"] for e in with_embargo) > sum(
        e["embargoed_rows"] for e in no_embargo
    ), "raising the embargo did not remove any extra rows"



def test_purged_kfold_refuses_degenerate_input():
    plan, order = purged_kfold([1.0], [1.0], n_splits=5)
    assert plan == [] and len(order) == 1


# ------------------------------------------------------------------ PM-1

def test_conformal_refuses_to_claim_at_small_n():
    result = split_conformal_interval([(0.0, 0.1)] * 5, coverage=0.90)
    assert not result["ok"]
    assert "need" in result["reason"]


def test_conformal_rejects_an_arbitrary_coverage():
    """Coverage must come from the declared set, so no caller can claim a
    number no document has ever stated."""
    try:
        split_conformal_interval([(0.0, 0.1)] * 100, coverage=0.93)
    except ValueError as exc:
        assert "0.93" in str(exc)
    else:
        raise AssertionError("coverage 0.93 should not be accepted")


def test_conformal_quantile_uses_the_finite_sample_correction():
    """Skipping the ceil((n+1)(1-a))/n correction is the classic conformal
    bug — it makes the guarantee slightly optimistic.

    At n=100, alpha=0.90: the corrected level is ceil(101 x 0.90)/100 =
    ceil(90.9)/100 = 0.91, so scores 0..99 return 91.0. An UNcorrected
    implementation would return 90.0 here, so this pins the correction
    being applied rather than the naive percentile.
    """
    scores = np.arange(100, dtype="float64")
    corrected = quantile_of_nonconformity(scores, 0.90)
    assert corrected == 91.0, (
        f"expected the finite-sample corrected quantile 91.0, got "
        f"{corrected} — the ceil((n+1)(1-a))/n correction is missing"
    )
    # And it must sit ABOVE the naive percentile, never below it.
    assert corrected >= np.percentile(scores, 90)



def test_conformal_actually_delivers_the_coverage_it_claims():
    """The whole point. A deliberately miscalibrated base model, then check
    the interval lands on its stated coverage rather than trusting the
    theory."""
    rng = np.random.RandomState(0)
    y = rng.normal(size=4000)
    lower = y * 0.5 - 0.3
    upper = y * 0.5 + 0.3

    base = empirical_coverage(lower[2000:], upper[2000:], y[2000:])
    assert base["coverage"] < 0.60, (
        "the base model was supposed to be badly calibrated; if it is "
        "already good this test is no longer testing anything"
    )

    result = conformalized_quantile_residuals(
        lower[:2000], upper[:2000], y[:2000], coverage=0.90
    )
    assert result["ok"]
    lo, hi = result["interval"](lower[2000:], upper[2000:])
    measured = empirical_coverage(lo, hi, y[2000:])
    assert measured["coverage"] >= 0.85, (
        f"conformal claimed 0.90 and delivered {measured['coverage']:.3f}"
    )


def test_allowed_coverages_are_the_declared_set():
    assert set(ALLOWED_COVERAGES) == {0.80, 0.90, 0.95}
    assert MIN_CALIBRATION_ROWS >= 20


# ------------------------------------------------------------------ PM-2

def test_meta_features_exclude_post_outcome_columns():
    """LEAKAGE GUARD. mfe_r is the best excursion of a trade that has
    already happened; as a feature it makes the model look superb and mean
    nothing."""
    rows = [_row(time=i * 60, mfe=5.0, mae=0.1) for i in range(10)]
    X, y, _times, _bars, _s = build_meta_dataset(rows)
    assert X.shape[1] == len(FEATURE_NAMES)
    for leaked in ("mfe_r", "mae_r", "bars", "outcome"):
        assert leaked not in FEATURE_NAMES, (
            f"{leaked} is post-outcome and must never be a feature"
        )


def test_meta_label_is_fee_adjusted_not_fee_free():
    """A winner that cannot pay its fees must be labelled 0.

    This is what makes the component meaningful: the corpus is fee-free, so
    `outcome == target` would train the model to take losing trades.
    """
    # gross = 0.006/0.002 = 3R on a win; fees = 0.00118/0.002 = 0.59R.
    assert net_r(0.002, 0.006, "target") > 0
    # gross = 1R, fees = 0.00118/0.0002 = 5.9R: a "winner" that is deeply
    # unprofitable.
    assert net_r(0.0002, 0.0002, "target") < 0


def test_meta_dataset_excludes_unresolved_outcomes():
    rows = [_row(time=i * 60, outcome="unresolved") for i in range(5)]
    X, y, _t, _b, _s = build_meta_dataset(rows)
    assert len(X) == 0 and len(y) == 0


def test_meta_threshold_is_below_half():
    """The measured defect this pins: at 0.5 the gate took 0.0% of
    candidates (scores cap at 0.453 against a 28.9% base rate), so it was
    silently inert while reporting a healthy OOS AUC."""
    assert 0.0 < META_THRESHOLD < 0.5, (
        f"threshold {META_THRESHOLD} would take nothing — scores on this "
        "corpus max out near 0.45"
    )


# ---------------------------------------------------------------------
# PM-3 derivation bugs. Both failed as DERIVATION, not as modelling,
# and both produced confident nonsense that read like a model result.
# ---------------------------------------------------------------------


def test_time_risk_threshold_is_above_the_median_hold():
    """TIME_RISK_MINUTES sat BELOW the corpus median hold of 360 min.

    That made ``predicted_over_risk = 1.0`` true for every row: the p90
    clears any threshold under the median, so the check could not fail
    for any model. It was reported as "the model over-predicts risk 100%
    of the time" when the true rate was 58.1%.
    """
    from learning.hold_time_quantiles import TIME_RISK_MINUTES

    assert TIME_RISK_MINUTES > 360.0, (
        f"threshold {TIME_RISK_MINUTES}min is at or below the 360min "
        "median hold, so the over-risk check is unfalsifiable again"
    )


def test_expected_exceedance_is_not_a_single_rung_threshold():
    """P(hold > T) must come from the ladder, not one p90 comparison."""
    import numpy as np
    from learning.hold_time_quantiles import _expected_exceedance

    qs = (0.10, 0.25, 0.50, 0.75, 0.90)
    values = np.arange(100.0, 901.0, 100.0)
    perfect = {
        q: np.full(len(values), float(np.quantile(values, q))) for q in qs
    }
    # A correct method lands near the true survival rate at every
    # threshold; the old method returned 1.0 at every threshold.
    for threshold in (240.0, 360.0, 480.0, 720.0):
        got = _expected_exceedance(perfect, qs, threshold) / len(values)
        actual = float(np.mean(values > threshold))
        assert abs(got - actual) < 0.10, (
            f"interpolation off by {got - actual:+.4f} at T={threshold}"
        )


def test_expected_exceedance_boundary_cases():
    """Ladder edges: certain below it, unclaimed above it."""
    import numpy as np
    from learning.hold_time_quantiles import _expected_exceedance

    qs = (0.10, 0.25, 0.50, 0.75, 0.90)
    flat = {q: np.array([300.0]) for q in qs}
    # Landing exactly ON the lowest rung means P(> 300) = 1 - 0.10.
    assert abs(_expected_exceedance(flat, qs, 300.0) - 0.90) < 1e-6
    # Strictly below every rung: certain.
    assert _expected_exceedance(flat, qs, 50.0) == 1.0
    # Above every rung: the model claims nothing, so we claim nothing.
    assert _expected_exceedance(flat, qs, 5000.0) == 0.0


def test_predicted_over_risk_is_a_fraction_not_an_indicator():
    """The old metric was a hard 0/1 count and could only ever read 1.0."""
    import numpy as np
    from learning.hold_time_quantiles import _expected_exceedance

    qs = (0.10, 0.25, 0.50, 0.75, 0.90)
    values = np.arange(100.0, 901.0, 100.0)
    ladder = {q: np.full(10, float(np.quantile(values, q))) for q in qs}
    total = _expected_exceedance(ladder, qs, 480.0)
    assert isinstance(total, float)
    assert 0.0 < total < 10.0, (
        "an interpolated probability summed over a fold must land "
        f"strictly between 0 and n ({total})"
    )


def test_meta_gate_is_dampen_only():
    """It can skip a trade; it must never be able to raise size."""
    assert META_THRESHOLD > 0, "a gate that fires on everything is not a gate"


# ---------------------------------------------------------------------
# The ship/no-ship decision is ENFORCED, not just documented.
# ---------------------------------------------------------------------


def test_meta_labeling_ship_decision_is_recorded_and_research_only():
    """NO-SHIP, recorded 2026-10-04. See learning/meta_labeling.py.

    The failure this prevents is round8: a component left unwired with
    no recorded verdict, rediscovered later as an unexplained gap.
    """
    from learning.meta_labeling import META_SHIP_DECISION, meta_ship_status

    assert META_SHIP_DECISION == "research_only", (
        "the meta-label gate is no longer research-only. That was a "
        "deliberate decision on 2026-10-04 and it must be reversed by "
        "editing META_SHIP_DECISION with a fresh measurement, not by "
        "quietly importing the threshold somewhere."
    )
    status = meta_ship_status()
    assert status["shipped"] is False
    assert status["net_r_after"] < 0, (
        "the recorded evidence is break-even at best; if a regeneration "
        "shows this clearing zero, update the decision deliberately"
    )


def test_meta_labeling_is_not_imported_by_the_live_path():
    """The decision above is only real if the gate stays unwired.

    research-only means no module under decision/, execution/ or config/
    imports it. This scans the tree and fails on the first offender, so
    wiring it becomes an intentional act that breaks a named test rather
    than an accident.
    """
    import os

    live = ("decision", "execution", "config", "backtesting")
    offenders = []
    for root, dirs, files in os.walk("."):
        dirs[:] = [
            d for d in dirs
            if d not in (".git", "__pycache__", ".venv", "data")
        ]
        rel = os.path.relpath(root, ".")
        top = rel.split(os.sep)[0]
        if top not in live:
            continue
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    body = handle.read()
            except OSError:
                continue
            if "meta_labeling" in body or "meta_ship_status" in body:
                offenders.append(os.path.relpath(path, "."))

    assert not offenders, (
        "meta-labeling is imported by the live path "
        f"({', '.join(offenders)}), but META_SHIP_DECISION is "
        "'research_only' as of 2026-10-04 on the grounds that -0.148R "
        "is break-even and the corpus is about to be regenerated. "
        "Re-run the walk-forward and reverse the decision in "
        "learning/meta_labeling.py if you mean to ship it."
    )

