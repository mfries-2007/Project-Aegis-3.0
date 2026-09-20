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


def expanding_time_folds(frame, folds=WALK_FORWARD_FOLDS):
    """
    Time-ordered expanding folds over eligible rows.

    Sorts by closed_at; fold i tests on chunk i, trains on all earlier
    chunks (train on folds 0..i-1, test on fold i). numpy masks keep it
    vectorized. Folds with no test rows or fewer than MIN_TRAIN_ROWS
    training rows are marked unusable.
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
    for fold in range(1, folds):
        test_positions = np.arange(boundaries[fold], boundaries[fold + 1])
        train_positions = np.arange(0, boundaries[fold])
        plan.append(
            {
                "fold": fold,
                "train_index": order[train_positions],
                "test_index": order[test_positions],
                "usable": bool(
                    len(test_positions) > 0
                    and len(train_positions) >= MIN_TRAIN_ROWS
                ),
            }
        )
    return plan, eligible


def _fit_classifier(train_features, train_target):
    """
    HistGradientBoostingClassifier, isotonic-calibrated when the fold
    is large enough for internal cross-validation; falls back to the
    uncalibrated booster on tiny or single-class-heavy folds.

    Returns (model, keep_mask): columns with fewer than two distinct
    finite values are dropped — sklearn's histogram binning crashes on
    them ("window shape cannot be larger than input array shape" from
    sliding_window_view), and they carry no signal anyway. The mask is
    persisted so inference selects the same columns.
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
            model.fit(features, target)
            return model, keep_mask
        except Exception:  # noqa: BLE001 - fall through to raw booster
            pass
    booster = HistGradientBoostingClassifier(**params)
    booster.fit(features, target)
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


def walk_forward_report(frame, folds=WALK_FORWARD_FOLDS):
    """
    Expanding time-fold evaluation: returns the OOS aggregate
    (pooled OOS AUC, cutoff EV, samples) plus per-fold rows.
    In-sample figures are never gates — only OOS numbers are kept.
    """
    import numpy as np

    plan, eligible = expanding_time_folds(frame, folds=folds)
    if eligible.empty:
        return {"folds_evaluated": 0, "reason": "no eligible rows"}

    features, target, _names, _codes = matrix(eligible)
    pnl = eligible["pnl"].to_numpy(dtype="float64")

    fold_rows = []
    pooled_probabilities = []
    pooled_targets = []
    for entry in plan:
        train_mask = eligible.index.isin(entry["train_index"])
        test_mask = eligible.index.isin(entry["test_index"])
        if not entry["usable"]:
            fold_rows.append(
                {"fold": entry["fold"], "usable": False,
                 "reason": "too few training rows"}
            )
            continue
        try:
            model, keep_mask = _fit_classifier(
                features[train_mask], target[train_mask]
            )
        except Exception as error:  # noqa: BLE001 - degraded fold
            fold_rows.append(
                {"fold": entry["fold"], "usable": False,
                 "reason": f"fit failed: {error}"}
            )
            continue
        auc, expected_value, take_count = _auc_and_ev(
            model, features[test_mask][:, keep_mask], target[test_mask],
            pnl[test_mask],
        )
        try:
            fold_probabilities = model.predict_proba(
                features[test_mask][:, keep_mask]
            )[:, 1]
            pooled_probabilities.extend(fold_probabilities.tolist())
            pooled_targets.extend(target[test_mask].tolist())
        except Exception:  # noqa: BLE001 - pooling best-effort
            pass
        fold_rows.append(
            {
                "fold": entry["fold"],
                "usable": True,
                "train_rows": int(train_mask.sum()),
                "test_rows": int(test_mask.sum()),
                "oos_auc": auc,
                "ev_at_cutoff": (
                    round(expected_value, 8) if expected_value is not None
                    else None
                ),
                "samples_at_cutoff": take_count,
            }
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
    return {
        "folds_evaluated": len(usable),
        "oos_auc": oos_auc,
        "ev_at_cutoff": (
            round(float(np.mean(ev_values)), 8) if ev_values else 0.0
        ),
        "samples_at_cutoff": take_total,
        "folds": fold_rows,
    }


def gate_verdict(report):
    """Ship gates (ML_PIPELINE.md): True only when all three hold."""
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
    return not reasons, reasons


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
    ship, reasons = gate_verdict(report)
    metadata.update(
        {
            "oos_auc": report.get("oos_auc"),
            "ev_at_cutoff": report.get("ev_at_cutoff", 0.0),
            "samples_at_cutoff": report.get("samples_at_cutoff", 0),
            "folds_evaluated": report.get("folds_evaluated", 0),
            "ship": ship,
            "ship_reasons": reasons,
        }
    )

    if ship:
        features, target, feature_names, codes = matrix(
            frame[frame["eligible"]]
        )
        try:
            model, keep_mask = _fit_classifier(features, target)
        except Exception as error:  # noqa: BLE001 - keep previous
            metadata["ship"] = False
            metadata["ship_reasons"] = [f"final fit failed: {error}"]
            metadata["kept_previous"] = True
            metadata["duration_seconds"] = round(time.time() - started, 2)
            _write_metadata(metadata)
            return metadata
        _save_model(model, feature_names, codes, metadata, keep_mask)
    else:
        metadata["kept_previous"] = True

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
