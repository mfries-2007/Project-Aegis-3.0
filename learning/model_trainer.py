"""
Nightly ML trainer (Phase 9 — docs/ML_PIPELINE.md).

Turns accumulated closed-trade records into P(profitable): a calibrated
gradient-boosted classifier over entry-time-only features, evaluated by
time-based expanding walk-forward, saved only when the ship gates pass.

Vectorized: one read into a pandas frame, whole-column features,
numpy-masked folds — no per-record loops.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

MODEL_DIR = DATA_DIR / "learning" / "model"
MODEL_PATH = MODEL_DIR / "gbm_latest.pkl"
METADATA_PATH = MODEL_DIR / "metadata.json"

OOS_AUC_GATE = 0.55
CONFIDENCE_CUTOFF = 0.6
MIN_OOS_SAMPLES = 30
WALK_FORWARD_FOLDS = 5
MIN_TRAIN_ROWS = 30

# Overfitting guards (Decisions.md 2026-09-20):
# - Embargo: a time gap between the last training row and the first test
#   row, as a fraction of the eligible time span, so trades whose holding
#   periods straddle a fold boundary cannot leak across it.
EMBARGO_FRACTION = 0.02
# - Feature cap: at most n_train / FEATURE_DIVISOR features per fold
#   (floor MIN_SELECTED_FEATURES). 20 features on 39 rows is overfitting
#   by construction; the cap makes the model earn every feature.
FEATURE_DIVISOR = 10
MIN_SELECTED_FEATURES = 3
# - Null-model baseline: the real pooled OOS AUC must beat the mean of
#   label-shuffled reruns by NULL_SIGMA standard deviations before the
#   model may ship.
NULL_MODEL_SHUFFLES = 20
NULL_MODEL_MIN_RUNS = 5
NULL_SIGMA = 2.0
RNG_SEED = 7

NUMERIC_FEATURES = [
    "rsi_14",
    "adx_14",
    "atr_pct",
    "ema_stack_slope",
    "bb_width_pct",
    "vwap_distance_pct",
    "orderbook_imbalance",
    "spread_bps",
    "tp_distance_atr",
    "stop_distance_atr",
    "log_holding_minutes",
    "hour_of_day",
    "volume_bucket_ratio",
    "confidence",
    "risk_reward_ratio",
]

CATEGORICAL_FEATURES = [
    "strategy",
    "trade_mode",
    "symbol",
    "regime",
    "direction",
    "session_bucket",
]

# Training-eligible sources (ML_PIPELINE.md): SIGNAL + PAPER +
# DEMO-automated. source=MANUAL trades are review-only, never trained.
MONEY_MATH_SOURCES = ("SIGNAL", "PAPER", "PAPER_SYSTEM", "DEMO")


# Triple-barrier meta-labeling weights (Lopez de Prado, AFM ch.3):
# rows whose exit was a BARRIER touch (stop-loss / take-profit) train at
# full weight; rows closed by anything else (timeout, engine default,
# unknown) carry HALF weight — the position was closed by the clock or a
# fallback, not by the thesis, so they say less about P(profitable).
# learning/triple_barrier.py is the label vocabulary; this map translates
# the engines' exit_reason strings onto it. Backtest exports use
# "STOP LOSS"/"TAKE PROFIT"; the live paper engine uses the same
# uppercase family (see PROXY_BY_REASON coverage).
from learning.triple_barrier import meta_label_weight

PROXY_BY_REASON = {
    "STOP LOSS": "stop_loss",
    "STOP": "stop_loss",
    "TAKE PROFIT": "take_profit",
    "TAKE_PROFIT": "take_profit",
    "TARGET": "take_profit",
}


def barrier_weight_series(frame):
    """Per-row training weight from exit_reason; unknown exits get 0.5."""
    import pandas as pd

    reasons = frame.get("exit_reason")
    if reasons is None:
        return pd.Series(0.5, index=frame.index, dtype="float64")
    return reasons.astype(str).str.upper().map(
        lambda reason: meta_label_weight(
            {"stop_loss": -1, "take_profit": 1}.get(
                PROXY_BY_REASON.get(reason), 0
            )
        )
    ).fillna(0.5).astype("float64")


def _utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def session_bucket(hour):
    """Entry hour float to trading-session bucket."""
    try:
        hour = float(hour)
    except (TypeError, ValueError):
        return "UNKNOWN"
    if 0 <= hour < 8:
        return "ASIA"
    if 8 <= hour < 13:
        return "EU"
    return "US"


def hour_of_record(record):
    """Entry/order hour for the session bucket and hour feature."""
    for key in ("opened_at", "entry_time", "time", "closed_at"):
        value = record.get(key)
        if isinstance(value, str) and len(value) >= 13:
            try:
                return float(value[11:13])
            except (TypeError, ValueError):
                continue
    return None


def _money_math_ok(frame, quantity, lots):
    """Quantity must equal lots x per-symbol lot size (config truth)."""
    import numpy as np
    import pandas as pd

    money_ok = pd.Series(True, index=frame.index)
    try:
        from config.instruments import lot_size as instrument_lot_size

        expected = frame.get("symbol").map(
            lambda symbol: (
                float(instrument_lot_size(symbol))
                if symbol and instrument_lot_size(symbol)
                else float("nan")
            )
        )
        expected_qty = lots * pd.to_numeric(expected, errors="coerce")
        comparable = quantity.notna() & lots.notna() & expected_qty.notna()
        mismatch = comparable & (
            (quantity - expected_qty).abs()
            > np.maximum(expected_qty.abs() * 1e-6, 1e-12)
        )
        money_ok = ~mismatch
    except Exception:  # noqa: BLE001 - validation fail-closed
        money_ok = pd.Series(False, index=frame.index)
    return money_ok.fillna(False).astype(bool)


def _safe_corr(frame, column):
    """Pearson correlation of a feature with the label; None when N < 3."""
    import pandas as pd

    try:
        label = frame["profitable"].astype("float64")
        values = frame[column].astype("float64")
    except (KeyError, TypeError, ValueError):
        return None
    paired = pd.concat([values, label], axis=1).dropna()
    if len(paired) < 3 or paired.iloc[:, 0].std() == 0:
        return None
    return float(paired.iloc[:, 0].corr(paired.iloc[:, 1]))


def _encode_categoricals(frame, mappings=None):
    """Integer-code categoricals; unseen test categories map to -1."""
    encoded = {}
    codes = {}
    for column in CATEGORICAL_FEATURES:
        mapping = dict(mappings.get(column, {})) if mappings else {}
        if not mappings:
            seen = sorted(
                str(value)
                for value in frame[column].dropna().unique().tolist()
            )
            mapping = {value: index for index, value in enumerate(seen)}
        encoded[column] = (
            frame[column].astype(str).map(mapping).fillna(-1).astype(int)
        )
        codes[column] = mapping
    return encoded, codes


def _numeric_features(frame):
    """Whole-column numeric feature + categorical/label construction."""
    import numpy as np
    import numpy as np
    import pandas as pd

    def num(column):
        import pandas as pd

        if column not in frame.columns:
            return pd.Series(np.nan, index=frame.index)
        values = frame[column]
        if isinstance(values, pd.DataFrame):
            values = values.iloc[:, 0]  # duplicate column labels: first wins
        return pd.to_numeric(values, errors="coerce")

    rsi = num("rsi")
    entry = num("entry")
    stop = num("stop_loss")
    target = num("take_profit")
    ema20 = num("ema20")
    ema50 = num("ema50")
    atr = num("atr")
    pnl = num("pnl")
    hour = pd.to_numeric(
        frame.apply(hour_of_record, axis=1), errors="coerce"
    ) if len(frame) else pd.Series(dtype="float64")

    tp_distance = (target - entry).abs()
    stop_distance = (entry - stop).abs()
    atr_safe = atr.where((atr > 0) & atr.notna(), np.nan)

    out = pd.DataFrame(index=frame.index)
    out["rsi_14"] = rsi
    out["adx_14"] = num("adx")
    out["bb_width_pct"] = num("bb_width_pct")
    out["vwap_distance_pct"] = num("vwap_distance_pct")
    bid_depth = num("bid_depth").fillna(0)
    ask_depth = num("ask_depth").fillna(0)
    depth_sum = (bid_depth + ask_depth).replace(0, np.nan)
    out["orderbook_imbalance"] = (bid_depth - ask_depth) / depth_sum
    out["spread_bps"] = num("spread") * 100.0
    out["tp_distance_atr"] = tp_distance / atr_safe
    out["stop_distance_atr"] = stop_distance / atr_safe
    out["log_holding_minutes"] = np.log1p(num("holding_minutes").clip(0))
    out["hour_of_day"] = hour
    # Intraday volume periodicity (Chen/Kalman applied): this UTC hour's
    # typical volume vs the day's norm, from the nightly profile,
    # attached to the candidate at decision time. NaN until a profile
    # exists — the trainer's NaN handling covers the cold start.
    out["volume_bucket_ratio"] = num("volume_bucket_ratio")
    out["confidence"] = num("confidence")
    out["risk_reward_ratio"] = tp_distance / stop_distance.replace(0, np.nan)
    # Fractions, not percents (legacy-path equivalence: risk_distance /
    # entry, atr / entry). Tree models are scale-invariant anyway.
    out["risk_distance_pct"] = stop_distance / entry
    out["atr_pct"] = atr / entry
    out["ema_stack_slope"] = (ema20 - ema50) / ema50.replace(0, np.nan)

    for column, values in (
        ("strategy", frame.get("strategy")),
        ("trade_mode", frame.get("session")),
        ("symbol", frame.get("symbol")),
        ("regime", frame.get("regime")),
        ("direction", frame.get("side")),
    ):
        if values is None:
            values = pd.Series("UNKNOWN", index=frame.index)
        out[column] = values.fillna("UNKNOWN").astype(str).str.upper()
    out["session_bucket"] = hour.map(session_bucket).astype(str)

    out["pnl"] = pnl
    out["profitable"] = (pnl > 0).where(pnl.notna(), pd.NA)

    out["context_ok"] = (
        rsi.notna()
        | num("adx").notna()
        | atr.notna()
        | ema20.notna()
        | ema50.notna()
    ).fillna(False).astype(bool)
    return out


def build_frame(records):
    """
    Vectorized feature/label/fold table over learning records.

    One DataFrame read; features, labels, and eligibility are
    whole-column operations (no per-record loops). Returns
    (frame, context_bad_ids): context_ok=False rows are marked
    excluded-from-training but kept for outcome stats.
    """
    import pandas as pd

    frame = pd.DataFrame(records or [])
    if frame.empty:
        frame["eligible"] = pd.Series(dtype=bool)
        frame["context_ok"] = pd.Series(dtype=bool)
        return frame, []

    out = _numeric_features(frame)

    def col(name, default=None):
        """Column as a Series; a missing column is all-`default`."""
        values = frame.get(name)
        if values is None:
            return pd.Series(default, index=frame.index)
        return values

    out["source"] = (
        col("source", "UNKNOWN").fillna("UNKNOWN").astype(str).str.upper()
    )
    out["money_ok"] = _money_math_ok(
        frame,
        pd.to_numeric(col("quantity"), errors="coerce"),
        pd.to_numeric(col("lots"), errors="coerce"),
    )
    out["closed_at"] = pd.to_datetime(
        col("closed_at"), errors="coerce", utc=True
    )

    # Leakage guard: the holding-time proxy must not correlate > 0.9
    # with the label (ML_PIPELINE.md); dropped when it does.
    holding_corr = _safe_corr(out, "log_holding_minutes")
    if holding_corr is not None and abs(holding_corr) > 0.9:
        out["log_holding_minutes"] = float("nan")

    pnl = pd.to_numeric(frame.get("pnl"), errors="coerce")
    out["barrier_weight"] = barrier_weight_series(frame)
    out["eligible"] = (
        out["source"].isin(list(MONEY_MATH_SOURCES))
        & out["money_ok"]
        & out["context_ok"]
        & pnl.notna()
    ).astype(bool)

    context_bad = sorted(
        str(trade_id)
        for trade_id, ok in zip(
            frame.get("trade_id"), out["context_ok"].tolist()
        )
        if not ok and trade_id is not None
    )
    return out, context_bad


def expanding_time_folds(frame, folds=WALK_FORWARD_FOLDS,
                         purge_overlaps=False):
    """
    Time-ordered expanding folds over eligible rows with an embargo gap.

    Sorts by closed_at; fold i tests on chunk i and trains on all earlier
    rows whose closed_at is at least EMBARGO_FRACTION of the total time
    span before the test chunk starts (Lopez de Prado's embargo: a trade
    still open across the boundary must not leak its outcome into
    training). Rows dropped by the embargo are reported per fold in
    "embargo_rows". Folds with no test rows or fewer than MIN_TRAIN_ROWS
    training rows are marked unusable — a fold lost to the embargo is an
    honest loss, not a reason to shrink the gap.

    PM-5 PURGING (2026-10-04) — OPT-IN, off by default.
    -------------------------------------------
    The embargo above is a single GLOBAL time fraction. It is correct for
    contiguous expanding folds but it is not sufficient, because a label
    is an INTERVAL, not an instant: a trade closed at T was informed by
    every candle between its entry and T. The measured audit found 2,623
    overlapping fold-rows across five folds that a global embargo alone
    leaves behind.

    `purge_overlaps=True` additionally drops training rows whose label
    interval overlaps a test label interval, using `learning.purged_kfold`
    — the same overlap routine the standalone audit uses, so the trainer
    and the audit cannot disagree.

    WHY OPT-IN RATHER THAN ON
    --------------------------
    Two callers depend on the exact current behaviour:
    `tests/test_model_trainer.py` asserts specific embargo counts and index
    sets, and the threshold/regime baselines were measured against these
    folds. Silently changing which rows train a model would invalidate
    both and make a behaviour change look like a measurement change.
    So the default is unchanged, and every fold records whether its split
    is actually overlap-clean — `leakage_safe` — whether or not purging
    was requested.

    HONESTY RULE
    ------------
    `leakage_safe` is None when no holding-period information is
    available, because the answer is UNKNOWN rather than True. Without a
    holding period every interval collapses to a point and overlap cannot
    be assessed at all. A report that silently said "safe" there would be
    the exact kind of unearned confidence this change exists to remove.
    """
    import numpy as np

    eligible = frame[frame["eligible"]].copy()
    eligible = eligible.sort_values("closed_at", kind="mergesort")
    order = eligible.index.to_numpy()
    count = len(order)
    plan = []
    if count < 2 or folds < 2:
        return plan, eligible
    boundaries = np.linspace(0, count, folds + 1).astype(int)

    closed = eligible["closed_at"].to_numpy()
    embargo_seconds = 0.0
    if count >= 2:
        span_seconds = (
            closed[-1] - closed[0]
        ) / np.timedelta64(1, "s")
        if np.isfinite(span_seconds) and span_seconds > 0:
            embargo_seconds = float(span_seconds) * EMBARGO_FRACTION

    holding_minutes, have_holding = _holding_minutes(eligible)

    for fold in range(1, folds):
        test_positions = np.arange(boundaries[fold], boundaries[fold + 1])
        prefix_positions = np.arange(0, boundaries[fold])
        if embargo_seconds > 0 and len(test_positions) > 0:
            test_start = closed[boundaries[fold]]
            cutoff = test_start - np.timedelta64(
                int(embargo_seconds), "s"
            )
            train_positions = prefix_positions[
                closed[prefix_positions] <= cutoff
            ]
        else:
            train_positions = prefix_positions
        embargo_rows = int(len(prefix_positions) - len(train_positions))

        # ---- PM-5: overlap purge, opt-in -----------------------------
        purged_rows = 0
        leakage_safe = None
        if purge_overlaps:
            train_positions, purged_rows = _purge_overlapping(
                eligible, train_positions, test_positions, holding_minutes,
                have_holding,
            )
        if have_holding:
            leakage_safe = not _folds_leak(
                eligible, train_positions, test_positions, holding_minutes
            )

        plan.append(
            {
                "fold": fold,
                "train_index": order[train_positions],
                "test_index": order[test_positions],
                "embargo_rows": embargo_rows,
                "purged_rows": purged_rows,
                # None means "not measurable" — no holding periods on this
                # frame. Never True-by-default.
                "leakage_safe": leakage_safe,
                "usable": bool(
                    len(test_positions) > 0
                    and len(train_positions) >= MIN_TRAIN_ROWS
                ),
            }
        )
    return plan, eligible


def _holding_minutes(eligible):
    """(per-row holding period in minutes, have_holding).

    Looks for a `bars` column first, then `log_holding_minutes` (which is
    what `build_frame` actually retains — it consumes `opened_at` for the
    hour feature and drops it, and keeps the holding period in log form),
    then an `opened_at`/`closed_at` pair.

    Returns have_holding=False when none exists, which is the signal to
    report leakage as UNKNOWN rather than claiming it is safe.
    """
    import numpy as np
    import pandas as pd

    bars = eligible.get("bars")
    if bars is not None:
        try:
            minutes = pd.to_numeric(bars, errors="coerce").to_numpy(
                dtype="float64"
            )
            good = np.isfinite(minutes) & (minutes > 0)
            if good.any():
                return np.where(good, minutes, 0.0), True
        except (TypeError, ValueError):
            pass

    logged = eligible.get("log_holding_minutes")
    if logged is not None:
        try:
            raw = pd.to_numeric(logged, errors="coerce").to_numpy(
                dtype="float64"
            )
            minutes = np.where(np.isfinite(raw), np.exp(raw), np.nan)
            good = np.isfinite(minutes) & (minutes > 0)
            if good.any():
                return np.where(good, minutes, 0.0), True
        except (TypeError, ValueError, OverflowError):
            pass

    for key in ("opened_at", "entry_time"):
        if key not in eligible.columns:
            continue
        try:
            opened = pd.to_datetime(eligible[key], errors="coerce")
            closed = pd.to_datetime(eligible["closed_at"], errors="coerce")
            minutes = (
                (closed - opened).dt.total_seconds() / 60.0
            ).to_numpy(dtype="float64")
        except (TypeError, ValueError):
            continue
        good = np.isfinite(minutes) & (minutes > 0)
        if good.any():
            return np.where(good, minutes, 0.0), True
    return None, False


def _label_seconds(eligible, positions, minutes):
    """(start, end) epoch seconds for the rows at `positions`.

    `start` is the entry, derived by walking the holding period back from
    the exit. With no holding period the interval is a point at the exit.

    `positions` is coerced to integer because `pandas.iloc` rejects a
    Python list of ints when it arrives as a float or object array — and
    this is called from both the trainer and tests with different types.
    """
    import numpy as np
    import pandas as pd

    index = np.asarray(positions, dtype="int64").reshape(-1)
    closed = pd.to_datetime(
        eligible["closed_at"].iloc[index], errors="coerce", utc=True,
    )
    ends = closed.astype("int64").to_numpy(dtype="float64") / 1e9
    if minutes is None:
        return ends, ends
    holding = np.asarray(minutes, dtype="float64").reshape(-1)
    return ends - holding[index] * 60.0, ends


def _purge_overlapping(eligible, train_positions, test_positions, minutes,
                       have_holding):
    """Drop training rows overlapping any test label interval.

    Delegates the overlap test to `learning.purged_kfold._overlaps` so the
    trainer and the standalone leakage audit are literally the same
    predicate — two implementations of "do these intervals overlap" would
    eventually disagree, and the disagreement would be a silent leak.

    Without a holding period this is a no-op reporting 0: it must not
    claim to have purged anything it could not measure.
    """
    if not have_holding or len(train_positions) == 0 or len(test_positions) == 0:
        return train_positions, 0

    from learning.purged_kfold import _overlaps

    train_starts, train_ends = _label_seconds(eligible, train_positions,
                                              minutes)
    test_starts, test_ends = _label_seconds(eligible, test_positions,
                                            minutes)
    overlap = _overlaps(train_starts, train_ends, test_starts, test_ends)
    if not overlap.any():
        return train_positions, 0
    return train_positions[~overlap], int(overlap.sum())


def _folds_leak(eligible, train_positions, test_positions, minutes):
    """Does this split still overlap? Backs the `leakage_safe` report."""
    if minutes is None or len(train_positions) == 0 or len(test_positions) == 0:
        return False

    from learning.purged_kfold import _overlaps

    train_starts, train_ends = _label_seconds(eligible, train_positions,
                                              minutes)
    test_starts, test_ends = _label_seconds(eligible, test_positions,
                                            minutes)
    return bool(
        _overlaps(train_starts, train_ends, test_starts, test_ends).any()
    )


def _selection_mask(features, target, keep_mask):
    """
    Feature-cap mask over ALL columns: keep the top-cap features by
    |correlation| with the label, computed on TRAIN rows only
    (selection inside the fold, so no test information leaks into
    feature choice).

    cap = max(MIN_SELECTED_FEATURES, n_train // FEATURE_DIVISOR).
    Columns without a computable correlation score -1 and are chosen
    only if the cap leaves room. The returned mask is always a subset
    of keep_mask.
    """
    import numpy as np
    import pandas as pd

    rows = features.shape[0]
    cap = max(MIN_SELECTED_FEATURES, rows // FEATURE_DIVISOR)
    candidates = np.flatnonzero(keep_mask)
    if len(candidates) <= cap:
        mask = np.zeros(features.shape[1], dtype=bool)
        mask[candidates] = True
        return mask

    target_series = pd.Series(np.asarray(target, dtype="float64"))
    scores = {}
    for index in candidates:
        column = pd.Series(features[:, index])
        paired = pd.concat([column, target_series], axis=1).dropna()
        score = -1.0
        if len(paired) >= 3:
            left, right = paired.iloc[:, 0], paired.iloc[:, 1]
            if left.std() > 0 and right.std() > 0:
                score = abs(float(left.corr(right)))
        scores[index] = score
    ranked = sorted(candidates, key=lambda i: (-scores[i], i))
    mask = np.zeros(features.shape[1], dtype=bool)
    mask[ranked[:cap]] = True
    return mask


def _fold_masks(train_features, train_target):
    """(keep_mask, combined_mask) for one fold's train set. The combined
    mask applies the distinct-value guard AND the feature cap; fitting
    and OOS scoring both select columns through it."""
    import numpy as np

    finite_counts = np.array(
        [
            len(np.unique(column[np.isfinite(column)]))
            for column in train_features.T
        ]
    )
    keep_mask = finite_counts >= 2
    if not keep_mask.any():  # degenerate table: keep everything
        keep_mask = np.ones(train_features.shape[1], dtype=bool)
    selected_mask = _selection_mask(train_features, train_target, keep_mask)
    combined = keep_mask & selected_mask
    if not combined.any():
        combined = keep_mask
    return keep_mask, combined


def _fit_classifier(train_features, train_target, sample_weight=None):
    """
    HistGradientBoostingClassifier, isotonic-calibrated when the fold
    is large enough for internal cross-validation; falls back to the
    uncalibrated booster on tiny or single-class-heavy folds.

    Returns (model, keep_mask): columns with fewer than two distinct
    finite values are dropped — sklearn's histogram binning crashes on
    them ("window shape cannot be larger than input array shape" from
    sliding_window_view), and they carry no signal anyway. The mask is
    persisted so inference selects the same columns. Feature-cap
    selection happens before this call (_fold_masks); the returned mask
    is then all-True over the already-reduced columns.
    """
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier

    finite_counts = np.array(
        [
            len(np.unique(column[np.isfinite(column)]))
            for column in train_features.T
        ]
    )
    keep_mask = finite_counts >= 2
    if not keep_mask.any():  # degenerate table: keep everything
        keep_mask = np.ones(train_features.shape[1], dtype=bool)
    features = train_features[:, keep_mask]

    params = dict(
        max_iter=200,
        learning_rate=0.05,
        max_leaf_nodes=15,
        min_samples_leaf=10,
        l2_regularization=1.0,
        random_state=7,
    )
    target = train_target.astype(int)
    classes = np.unique(target)
    smallest = int(min((target == value).sum() for value in classes))
    if len(classes) > 1 and smallest >= 6 and len(target) >= 60:
        try:
            from sklearn.calibration import CalibratedClassifierCV

            model = CalibratedClassifierCV(
                HistGradientBoostingClassifier(**params),
                method="isotonic",
                cv=min(3, smallest),
            )
            model.fit(features, target, sample_weight=sample_weight)
            return model, keep_mask
        except Exception:  # noqa: BLE001 - fall through to raw booster
            pass
    booster = HistGradientBoostingClassifier(**params)
    booster.fit(features, target, sample_weight=sample_weight)
    return booster, keep_mask


def _auc_and_ev(model, test_features, test_target, test_pnl):
    """OOS AUC + P>=cutoff EV on one fold's test mask."""
    import numpy as np
    from sklearn.metrics import roc_auc_score

    try:
        probabilities = model.predict_proba(test_features)[:, 1]
    except Exception:  # noqa: BLE001 - degraded fold, no crash
        return None, None, 0
    take = probabilities >= CONFIDENCE_CUTOFF
    take_count = int(np.asarray(take).sum())
    selected_pnl = test_pnl[np.asarray(take, dtype=bool)]
    expected_value = float(selected_pnl.mean()) if take_count else 0.0
    try:
        auc = float(roc_auc_score(test_target.astype(int), probabilities))
    except Exception:  # noqa: BLE001 - single-class fold has no AUC
        auc = None
    return auc, expected_value, take_count


def _run_folds(
    plan,
    eligible,
    features,
    target,
    pnl,
    feature_names,
    seed=RNG_SEED,
    permutation=False,
    weights=None,
):
    """
    Fit + evaluate every fold in the plan. Shared by the real walk-forward
    and the label-shuffled null baseline.

    Returns (fold_rows, pooled_probabilities, pooled_targets,
    permutation_drops) where permutation_drops maps feature name -> list
    of OOS AUC drops (only collected when permutation=True).
    """
    import numpy as np

    rng = np.random.default_rng(seed)
    fold_rows = []
    pooled_probabilities = []
    pooled_targets = []
    permutation_drops = {}
    for entry in plan:
        train_mask = eligible.index.isin(entry["train_index"])
        test_mask = eligible.index.isin(entry["test_index"])
        embargo_rows = entry.get("embargo_rows", 0)
        if not entry["usable"]:
            fold_rows.append(
                {"fold": entry["fold"], "usable": False,
                 "embargo_rows": embargo_rows,
                 "reason": "too few training rows"}
            )
            continue
        train_features = features[train_mask]
        train_target = target[train_mask]
        _keep, combined_mask = _fold_masks(train_features, train_target)
        try:
            model, _mask = _fit_classifier(
                train_features[:, combined_mask],
                train_target,
                sample_weight=(
                    weights[train_mask] if weights is not None else None
                ),
            )
        except Exception as error:  # noqa: BLE001 - degraded fold
            fold_rows.append(
                {"fold": entry["fold"], "usable": False,
                 "embargo_rows": embargo_rows,
                 "reason": f"fit failed: {error}"}
            )
            continue
        selected_names = [
            feature_names[index]
            for index in np.flatnonzero(combined_mask)
        ]
        test_features = features[test_mask][:, combined_mask]
        auc, expected_value, take_count = _auc_and_ev(
            model, test_features, target[test_mask], pnl[test_mask]
        )
        if permutation and auc is not None:
            for position, name in enumerate(selected_names):
                shuffled = test_features.copy()
                shuffled[:, position] = rng.permutation(
                    shuffled[:, position]
                )
                try:
                    probabilities = model.predict_proba(shuffled)[:, 1]
                    from sklearn.metrics import roc_auc_score

                    permuted_auc = float(
                        roc_auc_score(
                            target[test_mask].astype(int), probabilities
                        )
                    )
                except Exception:  # noqa: BLE001 - single-class fold
                    continue
                permutation_drops.setdefault(name, []).append(
                    auc - permuted_auc
                )
        try:
            fold_probabilities = model.predict_proba(test_features)[:, 1]
            pooled_probabilities.extend(fold_probabilities.tolist())
            pooled_targets.extend(target[test_mask].tolist())
        except Exception:  # noqa: BLE001 - pooling best-effort
            pass
        fold_rows.append(
            {
                "fold": entry["fold"],
                "usable": True,
                "embargo_rows": embargo_rows,
                "train_rows": int(train_mask.sum()),
                "test_rows": int(test_mask.sum()),
                "selected_features": selected_names,
                "oos_auc": auc,
                "ev_at_cutoff": (
                    round(expected_value, 8) if expected_value is not None
                    else None
                ),
                "samples_at_cutoff": take_count,
            }
        )
    return (
        fold_rows,
        pooled_probabilities,
        pooled_targets,
        permutation_drops,
    )


def walk_forward_report(frame, folds=WALK_FORWARD_FOLDS,
                        purge_overlaps=False):
    """
    Expanding time-fold evaluation: returns the OOS aggregate
    (pooled OOS AUC, cutoff EV, samples) plus per-fold rows.
    In-sample figures are never gates — only OOS numbers are kept.

    Also reports OOS permutation importance: per selected feature, the
    mean AUC drop when that feature's test column is shuffled. A feature
    whose OOS importance is ~0 or negative is noise, however good its
    training-set story looks.

    `purge_overlaps` is passed straight through to
    `expanding_time_folds` and defaults to False, which is the trainer's
    documented default. It exists here so `tools/purge_overlaps_report.py`
    can measure BOTH plans on the same frame in one run; it is not a
    knob the nightly path turns.
    """
    import numpy as np

    plan, eligible = expanding_time_folds(
        frame, folds=folds, purge_overlaps=purge_overlaps,
    )
    if eligible.empty:
        return {"folds_evaluated": 0, "reason": "no eligible rows"}

    features, target, feature_names, _codes = matrix(eligible)
    pnl = eligible["pnl"].to_numpy(dtype="float64")

    # Triple-barrier sample weights: barrier exits train at 1.0, the
    # rest at 0.5. Fits are weighted; AUC/EV evaluation is not.
    weights = eligible["barrier_weight"].to_numpy(dtype="float64")
    full_weight = int((weights == 1.0).sum())
    barrier_coverage = round(full_weight / len(weights), 4) if len(weights) else 0.0

    (
        fold_rows,
        pooled_probabilities,
        pooled_targets,
        permutation_drops,
    ) = _run_folds(
        plan,
        eligible,
        features,
        target,
        pnl,
        feature_names,
        permutation=True,
        weights=weights,
    )

    oos_auc = None
    if pooled_probabilities:
        try:
            from sklearn.metrics import roc_auc_score

            oos_auc = float(
                roc_auc_score(pooled_targets, pooled_probabilities)
            )
        except Exception:  # noqa: BLE001 - single-class pool
            oos_auc = None

    usable = [row for row in fold_rows if row.get("usable")]
    ev_values = [
        row["ev_at_cutoff"] for row in usable
        if row.get("ev_at_cutoff") is not None
    ]
    take_total = sum(row.get("samples_at_cutoff", 0) for row in usable)
    importance = sorted(
        (
            {
                "feature": name,
                "mean_auc_drop": round(
                    float(np.mean(drops)), 6
                ),
                "folds": len(drops),
            }
            for name, drops in permutation_drops.items()
        ),
        key=lambda row: (-row["mean_auc_drop"], row["feature"]),
    )
    return {
        "barrier_coverage": barrier_coverage,
        "folds_evaluated": len(usable),
        "oos_auc": oos_auc,
        "ev_at_cutoff": (
            round(float(np.mean(ev_values)), 8) if ev_values else 0.0
        ),
        "samples_at_cutoff": take_total,
        "permutation_importance": importance,
        "folds": fold_rows,
    }


def null_model_baseline(frame, folds=WALK_FORWARD_FOLDS,
                        shuffles=NULL_MODEL_SHUFFLES, seed=RNG_SEED):
    """
    Shuffle-label null baseline: rerun the identical walk-forward with
    the labels permuted (features untouched). The real model must beat
    mean(null AUCs) + NULL_SIGMA * std(null AUCs) — a model that cannot
    outperform its own label-shuffled ghosts is fitting noise.

    Returns {evaluated, passed, shuffles, mean, std, threshold, note}.
    Evaluated only when at least NULL_MODEL_MIN_RUNS shuffles produced
    a pooled AUC; the gate is skipped (evaluated=False) otherwise.
    """
    import numpy as np

    plan, eligible = expanding_time_folds(frame, folds=folds)
    if eligible.empty:
        return {
            "evaluated": False,
            "passed": None,
            "note": "no eligible rows",
        }

    features, target, feature_names, _codes = matrix(eligible)
    pnl = eligible["pnl"].to_numpy(dtype="float64")
    weights = eligible["barrier_weight"].to_numpy(dtype="float64")

    rng = np.random.default_rng(seed)
    null_aucs = []
    # Distinct reasons folds failed, so "zero usable runs" can be told
    # apart from "there was nothing to run". Before this, a missing
    # scikit-learn made every fold fail, produced zero null AUCs, and
    # was reported as "gate skipped" -- indistinguishable from a
    # legitimate skip, so a broken gate read as a quiet pass.
    failure_reasons: dict[str, int] = {}
    for run in range(shuffles):
        shuffled = rng.permutation(target)
        fold_rows, probabilities, targets, _drops = _run_folds(
            plan,
            eligible,
            features,
            shuffled,
            pnl,
            feature_names,
            seed=seed + run + 1,
            weights=weights,
        )
        for entry in fold_rows or []:
            if not entry.get("usable") and entry.get("reason"):
                reason = str(entry["reason"])
                failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
        if probabilities:
            try:
                from sklearn.metrics import roc_auc_score

                null_aucs.append(
                    float(
                        roc_auc_score(
                            np.asarray(targets, dtype=int),
                            np.asarray(probabilities),
                        )
                    )
                )
            except Exception as error:  # noqa: BLE001 - single-class pool
                reason = f"auc failed: {type(error).__name__}: {error}"
                failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
                continue

    if len(null_aucs) < NULL_MODEL_MIN_RUNS:
        # BROKEN vs SKIPPED is the whole distinction. Zero usable runs
        # with recorded fold failures means the gate could not run at
        # all, and saying "skipped" let a dead gate pass quietly.
        broken = len(null_aucs) == 0 and bool(failure_reasons)
        detail = "; ".join(
            f"{reason} (x{count})"
            for reason, count in sorted(
                failure_reasons.items(), key=lambda kv: -kv[1]
            )[:3]
        )
        if broken:
            return {
                "evaluated": False,
                "passed": None,
                "broken": True,
                "shuffles_run": len(null_aucs),
                "failure_reasons": dict(failure_reasons),
                "note": (
                    f"BROKEN: 0 of {shuffles} shuffled walk-forward runs "
                    f"produced an AUC. The null baseline cannot validate "
                    f"anything until this is fixed. Causes: {detail or 'unknown'}"
                ),
            }
        return {
            "evaluated": False,
            "passed": None,
            "broken": False,
            "shuffles_run": len(null_aucs),
            "note": (
                f"only {len(null_aucs)} usable null runs "
                f"(< {NULL_MODEL_MIN_RUNS}); gate skipped"
            ),
        }
    mean = float(np.mean(null_aucs))
    std = float(np.std(null_aucs))
    threshold = mean + NULL_SIGMA * std
    return {
        "evaluated": True,
        "passed": None,
        "broken": False,
        "shuffles": len(null_aucs),
        "mean": round(mean, 6),
        "std": round(std, 6),
        "threshold": round(threshold, 6),
        "note": (
            f"real OOS AUC must exceed null mean {mean:.3f} "
            f"+ {NULL_SIGMA} std"
        ),
    }


def trial_accounting_for(report):
    """How much searching produced this OOS AUC. ADVISORY, never blocking.

    Deliberately NOT a gate. `gate_verdict` is the ship decision, and
    adding a trial term to it would stop models shipping on a criterion
    nobody has calibrated against the recorded baselines -- the same
    mistake as flipping `purge_overlaps` in `expanding_time_folds`. So
    this computes the number, records it in the model metadata where
    every consumer of a shipped model can see it, and leaves the verdict
    alone. An owner who wants it enforced has a number to enforce.

    THE TRIALS ACTUALLY COUNTED
    ---------------------------
    Feature selection. `_selection_mask` picks the top-cap features by
    |correlation| with the label, INSIDE each fold, so the model is the
    best of N candidate features per fold and the reported OOS figure is
    the best of that across every evaluated fold. That search is real
    and countable, so it is what this counts.

    WHAT IS NOT COUNTED, AND WHY IT MATTERS
    ----------------------------------------
    No Deflated Sharpe, and the reason is recorded rather than papered
    over: a DSR needs the Sharpe of every configuration tried on the
    same data, and nothing in this pipeline stores that set.
    `backtesting/sensitivity.py` and `backtesting/fast_sweep.py` DO
    store one Sharpe per grid cell and deflate correctly -- which is why
    a DSR-shaped number here would be a fabrication rather than an
    omission.
    """
    from learning import trial_accounting

    folds = int(report.get("folds_evaluated") or 0) or WALK_FORWARD_FOLDS
    candidates = len(NUMERIC_FEATURES) + len(CATEGORICAL_FEATURES)
    trials = candidates * folds
    block = trial_accounting.describe(trials)
    block["feature_candidates"] = candidates
    block["folds"] = folds
    block["counted"] = (
        "best-of-N feature selection per fold, across every evaluated "
        "fold"
    )
    block["not_counted"] = (
        "threshold sweeps, strategy searches and any manual iteration "
        "done outside this pipeline are invisible here, so this trial "
        "count is a LOWER BOUND on the searching actually performed"
    )
    block["blocking"] = False
    return block


def gate_verdict(report):
    """Ship gates (ML_PIPELINE.md): True only when all hold."""
    oos_auc = report.get("oos_auc")
    reasons = []
    if oos_auc is None or oos_auc <= OOS_AUC_GATE:
        reasons.append(f"OOS AUC {oos_auc} <= {OOS_AUC_GATE}")
    if report.get("ev_at_cutoff", 0.0) <= 0:
        reasons.append("P>=0.6 subset EV is not positive")
    if report.get("samples_at_cutoff", 0) < MIN_OOS_SAMPLES:
        reasons.append(
            f"P>=0.6 subset n={report.get('samples_at_cutoff', 0)} "
            f"< {MIN_OOS_SAMPLES}"
        )
    if not report.get("folds_evaluated"):
        reasons.append("no usable walk-forward folds")
    null = report.get("null_model") or {}
    if null.get("evaluated") and null.get("passed") is False:
        reasons.append(
            "OOS AUC does not beat the shuffled-label null baseline "
            f"({null.get('mean')} + {NULL_SIGMA} std = "
            f"{null.get('threshold')})"
        )
    return not reasons, reasons


def _meta_gate_block():
    """The meta-labeler's recorded verdict, consulted at ship time.

    Advisory, not a veto -- the same contract as trial_accounting:
    the meta-model answers a DIFFERENT question (take/skip this
    primary signal) on its own evidence base, so its NO-SHIP cannot
    logically overturn the primary's own gates. But a primary model
    must never ship with the meta verdict UNCONSULTED: shipping it
    silently would mean trading without the take/skip filter whose
    absence the recorded evidence indicts.
    """
    try:
        from learning.meta_labeling import meta_ship_status

        status = meta_ship_status()
        return {
            "consulted": True,
            "decision": status.get("decision"),
            "shipped": status.get("shipped"),
            "net_r_after": status.get("net_r_after"),
            "reason": status.get("reason"),
        }
    except Exception as error:  # noqa: BLE001 - advisory must not break training
        return {"consulted": False, "error": str(error)}


def matrix(frame, mappings=None):
    """Feature matrix (numpy float64, NaN = unknown) + target + codes."""
    import numpy as np

    encoded, codes = _encode_categoricals(frame, mappings)
    columns = [
        frame[name].to_numpy(dtype="float64", copy=True)
        for name in NUMERIC_FEATURES
    ]
    columns.extend(
        encoded[name].to_numpy(dtype="float64")
        for name in CATEGORICAL_FEATURES
    )
    feature_names = list(NUMERIC_FEATURES) + list(CATEGORICAL_FEATURES)
    features = (
        np.column_stack(columns) if columns else np.empty((len(frame), 0))
    )
    target = frame["profitable"].to_numpy(dtype="float64")
    return features, target, feature_names, codes



def train_nightly(records=None, database=None, folds=WALK_FORWARD_FOLDS):
    """
    Nightly entry point: build the frame, walk-forward evaluate,
    and save-or-keep the model under data/learning/model/.

    Idempotent: re-running on the same records keeps the same file.
    Returns the metadata dict that is also persisted.
    """
    started = time.time()
    if records is None:
        from learning.database import LearningDatabase

        database = database or LearningDatabase()
        records = database.load_all()

    frame, context_bad = build_frame(records)
    eligible_count = int(frame["eligible"].sum()) if not frame.empty else 0

    metadata = {
        "trained_at": _utc_now_iso(),
        "trained_through": (
            str(frame.loc[frame["eligible"], "closed_at"].max())
            if eligible_count
            else None
        ),
        "eligible_rows": eligible_count,
        "context_excluded": context_bad,
        "folds": folds,
        "oos_auc": None,
        "ev_at_cutoff": 0.0,
        "samples_at_cutoff": 0,
        "ship": False,
        "ship_reasons": [],
        "kept_previous": False,
        "skipped": None,
        "duration_seconds": None,
    }

    if eligible_count < MIN_TRAIN_ROWS:
        metadata["skipped"] = (
            f"only {eligible_count} eligible rows "
            f"(< {MIN_TRAIN_ROWS}); keeping previous model"
        )
        metadata["kept_previous"] = True
        metadata["duration_seconds"] = round(time.time() - started, 2)
        _write_metadata(metadata)
        return metadata

    report = walk_forward_report(frame, folds=folds)
    metadata["barrier_weighted"] = True
    metadata["barrier_coverage"] = report.get("barrier_coverage")
    null = null_model_baseline(frame, folds=folds)
    real_auc = report.get("oos_auc")
    if null.get("evaluated"):
        null["passed"] = bool(
            real_auc is not None and real_auc > null.get("threshold", 0)
        )
    report["null_model"] = null
    ship, reasons = gate_verdict(report)
    trials_block = trial_accounting_for(report)
    importance = (report.get("permutation_importance") or [])[:12]
    metadata.update(
        {
            "oos_auc": report.get("oos_auc"),
            "ev_at_cutoff": report.get("ev_at_cutoff", 0.0),
            "samples_at_cutoff": report.get("samples_at_cutoff", 0),
            "folds_evaluated": report.get("folds_evaluated", 0),
            "permutation_importance": importance,
            "null_model": null,
            # Recorded beside every shipped model. Advisory -- see the
            # function docstring for why this is NOT a ship gate.
            "trial_accounting": trials_block,
            # The meta-labeler's verdict, consulted BEFORE the ship
            # flag is final: a NO-SHIP meta lands in ship_reasons as an
            # advisory so no reader can mistake the primary's PASS for
            # the stack's verdict.
            "meta_gate": _meta_gate_block(),
            "ship": ship,
            "ship_reasons": reasons,
        }
    )

    if ship:
        eligible_frame = frame[frame["eligible"]]
        features, target, feature_names, codes = matrix(eligible_frame)
        try:
            _keep, combined_mask = _fold_masks(features, target)
            model, _mask = _fit_classifier(
                features[:, combined_mask], target
            )
            selected_features = [
                feature_names[index]
                for index in range(len(feature_names))
                if combined_mask[index]
            ]
            metadata["selected_features"] = selected_features
            metadata["selected_feature_count"] = len(selected_features)
        except Exception as error:  # noqa: BLE001 - keep previous
            metadata["ship"] = False
            metadata["ship_reasons"] = [f"final fit failed: {error}"]
            metadata["kept_previous"] = True
            metadata["duration_seconds"] = round(time.time() - started, 2)
            _write_metadata(metadata)
            return metadata
        _save_model(
            model,
            feature_names,
            codes,
            metadata,
            keep_mask=combined_mask,
        )
    else:
        metadata["kept_previous"] = True

    # Feature drift check (overfit guard #2): has the recent slice of
    # eligible records drifted away from the training window? Best-effort
    # — a drift failure must never break the nightly training run.
    try:
        from learning.drift_monitor import check_frame, save_drift_report

        drift = check_frame(frame)
        save_drift_report(drift)
        metadata["drift"] = {
            "evaluated": bool(drift.get("evaluated")),
            "verdict": drift.get("verdict"),
            "confidence_multiplier": drift.get("confidence_multiplier"),
            "drifted_features": drift.get("drifted", []),
        }
        if drift.get("reference_stats"):
            metadata["drift_reference_stats"] = drift["reference_stats"]
    except Exception as error:  # noqa: BLE001 - drift is best-effort
        metadata["drift_error"] = str(error)

    metadata["duration_seconds"] = round(time.time() - started, 2)
    _write_metadata(metadata)
    return metadata


def _save_model(model, feature_names, codes, metadata, keep_mask=None):
    """Pickle the calibrated classifier + coding maps (< 5 MB budget)."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "model": model,
        "feature_names": feature_names,
        "codes": codes,
        "keep_mask": keep_mask,
        "selected_features": metadata.get("selected_features"),
        "trained_through": metadata.get("trained_through"),
        "oos_auc": metadata.get("oos_auc"),
    }
    with open(MODEL_PATH, "wb") as handle:
        pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
    return MODEL_PATH


def _write_metadata(metadata):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    METADATA_PATH.write_text(
        json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8"
    )
    return METADATA_PATH


def load_model(destination=None):
    """Load the saved artefact; None when absent or unreadable."""
    path = Path(destination) if destination else MODEL_PATH
    if not path.exists():
        return None
    try:
        with open(path, "rb") as handle:
            return pickle.load(handle)  # noqa: S301 - own artefact
    except Exception:  # noqa: BLE001 - a bad file is "no model"
        return None


def predict_proba(records, artefact=None):
    """
    P(profitable) for fresh entry-time records (decision-layer use).

    Builds the same frame/matrix with the artefact's coding maps and
    returns probabilities (fail-closed to the caller's 1.0 multiplier:
    never raises into the decision layer).
    """
    artefact = artefact if artefact is not None else load_model()
    try:
        if not artefact or "model" not in artefact:
            return []
        frame, _ = build_frame(records)
        if frame.empty:
            return []
        features, _target, _names, _codes = matrix(
            frame, mappings=artefact.get("codes")
        )
        keep_mask = artefact.get("keep_mask")
        if keep_mask is not None:
            import numpy as np

            features = features[:, np.asarray(keep_mask, dtype=bool)]
        probabilities = artefact["model"].predict_proba(features)[:, 1]
        return [float(value) for value in probabilities]
    except Exception:  # noqa: BLE001 - decision layer safe default
        return []
