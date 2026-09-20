"""
Feature drift monitor (overfit guard #2 — silent model death).

The nightly trainer ships a model trained on a window; markets move.
This module asks, every night: has the feature distribution the model
sees drifted away from the window it was trained on? Population
Stability Index (PSI) per numeric feature — reference bins from the
older slice of eligible records (or the reference stats persisted by a
previous training run), recent = the newest slice.

Verdicts and the confidence multiplier:

- WATCH:   PSI above its own null-expected level (the PSI of two
           samples from the SAME distribution grows as (k-1)/n_recent,
           so fixed 0.1/0.25 bands are meaningless at small n — at
           n=30 the null mean IS 0.1). Thresholds are chi-square
           calibrated: WATCH at ~2 sigma above the null mean, DRIFTED
           at ~6 sigma, with industry-scale floors (0.05 / 0.15).
- DRIFTED: also when >50% of recent values fall outside the
           reference range (robust at any sample size).

STABLE -> multiplier 1.0, WATCH -> 0.9, DRIFTED -> 0.75.

The multiplier is NOT wired into the live decision path (Rules.md:
nothing changes live thresholds automatically). It is persisted in
data/learning/drift_report.json and the trainer metadata for the
decision layer to consume when the P(profitable) integration ships,
and surfaced in the nightly notification for human review.

Vectorized: whole-column numpy over the frame, no per-record loops.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

DRIFT_REPORT_PATH = DATA_DIR / "learning" / "drift_report.json"

# PSI verdict floors (industry-scale lower bounds; the working
# thresholds scale with the recent sample size, see _psi_thresholds).
PSI_WATCH_FLOOR = 0.05
PSI_DRIFT_FLOOR = 0.15
PSI_WATCH_SIGMA = 2.0
PSI_DRIFT_SIGMA = 6.0

# Recent window: the newest slice of eligible rows.
RECENT_FRACTION = 0.3
MIN_RECENT_ROWS = 10

# Minimum eligible rows before any drift verdict means anything.
MIN_CHECK_ROWS = 30

# Reference bins: quartile buckets of the reference slice. Deciles are
# the textbook default but are unstable below a few hundred recent
# samples — one empty decile inflates PSI by ~1.2 through the epsilon
# floor (observed on identical distributions with n=30). Quartiles +
# an explicit minimum recent sample keep the verdict honest at the
# scale AEGIS actually has.
PSI_BINS = 4
PSI_EPSILON = 1e-6

# Recent finite values required before PSI verdict bands apply. Below
# this, per-feature verdicts are LOW SAMPLE (raw PSI still reported);
# the distribution-range check below remains active at any size.
PSI_MIN_RECENT = 30

# Share of recent values outside the reference [min, max] range that
# forces a DRIFTED verdict regardless of PSI (catches constant-feature
# collapse where PSI alone would read 0).
OUTSIDE_RANGE_DRIFT = 0.5

MULTIPLIERS = {
    "STABLE": 1.0,
    "WATCH": 0.9,
    "DRIFTED": 0.75,
    "LOW SAMPLE": 1.0,  # fail-open: no verdict, no invented penalty
}
HISTORY_LIMIT = 90


def _utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _bucket_shares(values, interior_edges):
    """Share of values per bucket for edges (open-ended tails)."""
    import numpy as np

    finite = values[np.isfinite(values)]
    if not len(finite):
        return np.array([1.0]), 1.0
    null_rate = 1.0 - len(finite) / max(len(values), 1)
    if not len(interior_edges):
        return np.array([1.0]), null_rate
    buckets = np.searchsorted(interior_edges, finite, side="right")
    counts = np.bincount(buckets, minlength=len(interior_edges) + 1)
    return counts / len(finite), null_rate


def _reference_profile(values, bins=PSI_BINS):
    """
    Quantile edges + bucket shares + range for one feature's reference
    values. Returns None when too few finite values to profile.
    """
    import numpy as np

    finite = values[np.isfinite(values)]
    if len(finite) < 2 * MIN_RECENT_ROWS:
        return None
    edges = np.unique(
        np.quantile(finite, np.linspace(0.0, 1.0, PSI_BINS + 1))
    )
    interior = edges[1:-1] if len(edges) > 2 else np.array([])
    shares, null_rate = _bucket_shares(values, interior)
    return {
        "interior_edges": [float(edge) for edge in interior],
        "shares": [float(share) for share in shares],
        "min": float(finite.min()),
        "max": float(finite.max()),
        "null_rate": round(float(null_rate), 6),
        "n": int(len(finite)),
    }


def _psi_thresholds(k, n_recent):
    """
    Sample-size-calibrated PSI verdict thresholds.

    Under the null (same distribution), PSI ~ chi2(k-1)/n, so its null
    mean is (k-1)/n and its sd sqrt(2(k-1))/n. WATCH fires ~2 sigma
    above the null mean, DRIFTED ~6 sigma, never below the industry
    floors. At n=30 with quartile buckets: WATCH >= 0.26, DRIFTED >=
    0.59; at n=500: WATCH >= 0.05, DRIFTED >= 0.15.
    """
    if n_recent <= 0:
        return PSI_WATCH_FLOOR, PSI_DRIFT_FLOOR
    dof = max(k - 1, 1)
    mean = dof / n_recent
    sd = (2.0 * dof) ** 0.5 / n_recent
    watch = max(PSI_WATCH_FLOOR, mean + PSI_WATCH_SIGMA * sd)
    drift = max(PSI_DRIFT_FLOOR, mean + PSI_DRIFT_SIGMA * sd)
    return watch, max(watch, drift)


def _psi(ref_profile, values):
    """PSI of recent values against a stored reference profile."""
    import numpy as np

    interior = np.asarray(ref_profile["interior_edges"], dtype="float64")
    recent_shares, recent_null_rate = _bucket_shares(values, interior)
    ref_shares = np.asarray(ref_profile["shares"], dtype="float64")
    if len(recent_shares) != len(ref_shares):
        return None, recent_null_rate, 0.0
    finite_values = values[np.isfinite(values)]
    # Per-side epsilon floors (0.5/n): a hard 1e-6 floor turns one
    # empty small-sample bucket into PSI ~1.2 even when the
    # distributions are identical.
    ref_floor = max(
        PSI_EPSILON, 0.5 / max(int(ref_profile.get("n") or 1), 1)
    )
    rec_floor = max(
        PSI_EPSILON, 0.5 / max(len(finite_values), 1)
    )
    ref = np.clip(ref_shares, ref_floor, None)
    rec = np.clip(recent_shares, rec_floor, None)
    psi = float(np.sum((ref - rec) * np.log(ref / rec)))
    outside = (
        float(
            np.mean(
                (finite_values < ref_profile["min"])
                | (finite_values > ref_profile["max"])
            )
        )
        if len(finite_values)
        else 0.0
    )
    return psi, recent_null_rate, outside


def check_frame(frame, reference_stats=None,
                recent_fraction=RECENT_FRACTION):
    """
    Drift check over an eligible training frame (model_trainer.build_frame
    output). reference_stats: {feature: profile} from a previous run's
    metadata; when absent, the reference is the OLDER slice of the frame
    and the used profiles are returned for persistence.

    Never raises into the caller's training path.
    """
    import numpy as np

    report = {
        "generated_at": _utc_now_iso(),
        "evaluated": False,
        "verdict": "NOT EVALUATED",
        "confidence_multiplier": None,
        "features": [],
        "drifted": [],
        "note": "",
    }
    try:
        from learning.model_trainer import NUMERIC_FEATURES

        eligible = frame[frame["eligible"]] if "eligible" in frame else frame
        count = len(eligible)
        report["eligible_rows"] = int(count)
        if count < MIN_CHECK_ROWS:
            report["note"] = (
                f"only {count} eligible rows (< {MIN_CHECK_ROWS}); "
                "drift verdict deferred"
            )
            return report

        eligible = eligible.sort_values("closed_at", kind="mergesort")
        recent_count = max(MIN_RECENT_ROWS, int(count * recent_fraction))
        if recent_count >= count:
            report["note"] = "recent window covers the whole frame"
            return report
        reference = eligible.iloc[: count - recent_count]
        recent = eligible.iloc[count - recent_count :]
        report["recent_rows"] = int(len(recent))
        report["reference_rows"] = int(len(reference))

        from learning.model_trainer import _numeric_features

        # Rebuild the same numeric columns the trainer sees, over the
        # sorted eligible rows (build_frame output already carries them,
        # but the frame may arrive raw from callers).
        if {"rsi_14", "atr_pct"}.issubset(eligible.columns):
            numeric = eligible
        else:
            numeric = _numeric_features(eligible)

        features_report = []
        drifted = []
        worst = "STABLE"
        any_scored = False
        stored_reference = {}
        for name in NUMERIC_FEATURES:
            if name not in numeric.columns:
                continue
            values = numeric[name].to_numpy(dtype="float64")
            ref_values = values[: len(reference)]
            recent_values = values[len(reference) :]
            profile = (
                (reference_stats or {}).get(name)
                or _reference_profile(ref_values)
            )
            if profile is None:
                features_report.append(
                    {
                        "feature": name,
                        "psi": None,
                        "verdict": "LOW SAMPLE",
                    }
                )
                continue
            stored_reference[name] = profile
            psi, recent_null_rate, outside = _psi(profile, recent_values)
            recent_finite = int(np.isfinite(recent_values).sum())
            if psi is None:
                verdict = "LOW SAMPLE"
            elif outside > OUTSIDE_RANGE_DRIFT:
                # Wholesale distribution break: robust at any sample size.
                verdict = "DRIFTED"
            elif recent_finite < PSI_MIN_RECENT:
                # PSI bands need a real sample; pronouncing drift on a
                # dozen rows is astrology. Raw PSI is still reported.
                verdict = "LOW SAMPLE"
            else:
                watch_threshold, drift_threshold = _psi_thresholds(
                    len(profile["shares"]), recent_finite
                )
                if psi >= drift_threshold:
                    verdict = "DRIFTED"
                elif psi >= watch_threshold:
                    verdict = "WATCH"
                else:
                    verdict = "STABLE"
            features_report.append(
                {
                    "feature": name,
                    "psi": round(psi, 4) if psi is not None else None,
                    "outside_reference_range": round(outside, 4),
                    "ref_null_rate": profile.get("null_rate"),
                    "recent_null_rate": round(recent_null_rate, 6),
                    "verdict": verdict,
                }
            )
            if verdict in ("STABLE", "WATCH", "DRIFTED"):
                any_scored = True
            if verdict == "DRIFTED":
                drifted.append(name)
                worst = "DRIFTED"
            elif verdict == "WATCH" and worst != "DRIFTED":
                worst = "WATCH"

        report["features"] = features_report
        report["drifted"] = drifted
        report["evaluated"] = True
        if not any_scored:
            # Every feature sat below the PSI sample floor and none
            # tripped the range check: no verdict is possible.
            worst = "LOW SAMPLE"
        report["verdict"] = worst
        report["confidence_multiplier"] = MULTIPLIERS[worst]
        report["reference_stats"] = stored_reference
        report["note"] = (
            f"{len(drifted)} drifted features; worst verdict {worst}"
            if drifted
            else f"all features {worst.lower()}"
        )
        return report
    except Exception as error:  # noqa: BLE001 - never break the caller
        report["note"] = f"drift check failed: {error}"
        return report


def save_drift_report(report, path=None):
    """Persist {latest, history} with a capped history (memory.py style)."""
    path = Path(path) if path else DRIFT_REPORT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    history = data.get("history", [])
    history.append(
        {key: value for key, value in report.items()}
    )
    data["latest"] = report
    data["history"] = history[-HISTORY_LIMIT:]
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True), encoding="utf-8"
    )
    return path


def load_latest(path=None):
    """Latest drift report, or None when absent/unreadable."""
    path = Path(path) if path else DRIFT_REPORT_PATH
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("latest")
    except (OSError, ValueError):
        return None


def confidence_multiplier(report=None):
    """
    Confidence multiplier from the latest drift report (1.0 when no
    report or not evaluated — fail-open to unbiased, per Rules.md: the
    monitor informs humans, it never invents a penalty).
    """
    report = report if report is not None else load_latest()
    if not report or not report.get("evaluated"):
        return 1.0
    return float(
        report.get("confidence_multiplier") or MULTIPLIERS["STABLE"]
    )
