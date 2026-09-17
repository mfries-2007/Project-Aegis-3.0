"""
Research-only training over the learning database.

Trains an explainable, pure-Python Naive Bayes classifier that predicts
whether a trade setup is profitable from its features, and produces a
decision-threshold research table. Nothing here changes live decision
thresholds automatically (see Rules.md and Decisions.md): all outputs are
saved under data/learning/models/ for human review only.
"""

import json
import math
from pathlib import Path

from core.paths import DATA_DIR

from learning.database import LearningDatabase
from learning.features import FEATURE_NAMES, build_feature_vector
from learning.labels import PROFITABILITY_LABEL, label_record
from learning.walk_forward import (
    print_model_walk_forward,
    run_model_walk_forward,
)

MODELS_DIR = DATA_DIR / "learning" / "models"
DEFAULT_MODEL_NAME = "naive_bayes_latest.json"


def build_training_table(records=None):
    """
    Join learning records, features, and labels into training rows.

    Returns (rows, skipped_reasons). Rows carry the feature vector, the
    profitability label, and the realized PnL.
    """
    if records is None:
        records = LearningDatabase().load_all()

    rows = []
    skipped = []
    for record in records:
        features = build_feature_vector(record)
        labels, reason = label_record(record)
        if labels is None or labels[PROFITABILITY_LABEL] is None:
            skipped.append(reason or "record cannot be labelled")
            continue
        row = {name: features.get(name) for name in FEATURE_NAMES}
        row[PROFITABILITY_LABEL] = labels[PROFITABILITY_LABEL]
        row["pnl"] = labels["pnl"]
        row["closed_at"] = record.get("closed_at") or ""
        rows.append(row)
    return rows, skipped


class NaiveBayes:
    """
    Gaussian Naive Bayes over explainable numeric features.

    Missing feature values (None) are skipped per record instead of being
    imputed, so the model never invents data. Booleans enter as 0/1.
    """

    def __init__(self):
        self.class_stats = {}
        self.class_counts = {}
        self.trained = False

    def fit(self, rows):
        grouped = {}
        for row in rows:
            grouped.setdefault(bool(row[PROFITABILITY_LABEL]), []).append(row)

        if not grouped:
            raise ValueError("no labelled rows available for training")

        for label, group in grouped.items():
            self.class_counts[label] = len(group)
            stats = {}
            for name in FEATURE_NAMES:
                values = [
                    row[name] for row in group if row.get(name) is not None
                ]
                if not values:
                    stats[name] = None
                    continue
                mean = sum(values) / len(values)
                variance = (
                    sum((value - mean) ** 2 for value in values) / len(values)
                    if len(values) > 1
                    else 0.0
                )
                stats[name] = (mean, variance, len(values))
            self.class_stats[label] = stats

        self.trained = True

    def _log_likelihood(self, value, stats):
        if stats is None or value is None:
            return 0.0
        mean, variance, _count = stats
        variance = max(variance, 1e-6)
        return (
            -0.5 * math.log(2 * math.pi * variance)
            - ((value - mean) ** 2) / (2 * variance)
        )

    def predict_proba(self, row):
        """Return {class: probability} for one feature row."""
        if not self.trained:
            raise RuntimeError("model is not trained")

        total = sum(self.class_counts.values())
        log_posteriors = {}
        for label, count in self.class_counts.items():
            log_posterior = math.log(count / total)
            for name in FEATURE_NAMES:
                log_posterior += self._log_likelihood(
                    row.get(name), self.class_stats[label][name]
                )
            log_posteriors[label] = log_posterior

        peak = max(log_posteriors.values())
        exp = {
            label: math.exp(value - peak)
            for label, value in log_posteriors.items()
        }
        normalization = sum(exp.values())
        return {label: value / normalization for label, value in exp.items()}

    def predict(self, row):
        probabilities = self.predict_proba(row)
        return max(probabilities, key=probabilities.get)


def train_model(rows):
    model = NaiveBayes()
    model.fit(rows)
    return model


def evaluate(model, rows):
    """Confusion counts and accuracy over the given rows."""
    if not rows:
        return {
            "rows": 0,
            "accuracy": None,
            "true_positive": 0,
            "false_positive": 0,
            "true_negative": 0,
            "false_negative": 0,
        }

    tp = fp = tn = fn = 0
    for row in rows:
        prediction = bool(model.predict(row))
        actual = bool(row[PROFITABILITY_LABEL])
        if prediction and actual:
            tp += 1
        elif prediction and not actual:
            fp += 1
        elif not prediction and not actual:
            tn += 1
        else:
            fn += 1

    return {
        "rows": len(rows),
        "accuracy": (tp + tn) / len(rows),
        "true_positive": tp,
        "false_positive": fp,
        "true_negative": tn,
        "false_negative": fn,
    }


def threshold_table(rows, model=None):
    """
    Group trades by predicted P(profitable) bucket and report the realized
    win rate and PnL per bucket. This is the honest check on whether the
    model's confidence is predictive; in-sample by construction and for
    research review only.
    """
    if model is None:
        model = train_model(rows)

    buckets = {}
    for row in rows:
        probability = model.predict_proba(row).get(True, 0.0)
        bucket = round(probability * 10) / 10
        entry = buckets.setdefault(
            bucket, {"trades": 0, "wins": 0, "pnl": 0.0}
        )
        entry["trades"] += 1
        entry["pnl"] += row.get("pnl") or 0.0
        if row[PROFITABILITY_LABEL]:
            entry["wins"] += 1

    table = []
    for bucket in sorted(buckets):
        entry = buckets[bucket]
        table.append(
            {
                "p_profitable_min": round(max(bucket - 0.05, 0.0), 2),
                "trades": entry["trades"],
                "win_rate": (
                    round(entry["wins"] / entry["trades"] * 100, 1)
                    if entry["trades"]
                    else 0.0
                ),
                "total_pnl": round(entry["pnl"], 8),
            }
        )
    return table


def save_model(model, destination=None):
    """Persist a trained model as readable JSON for review."""
    destination = (
        Path(destination) if destination else MODELS_DIR / DEFAULT_MODEL_NAME
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "label": PROFITABILITY_LABEL,
        "feature_names": FEATURE_NAMES,
        "trained": model.trained,
        "class_counts": {
            str(label): count
            for label, count in model.class_counts.items()
        },
        "class_stats": {
            str(label): {
                name: (list(stats) if stats else None)
                for name, stats in per_feature.items()
            }
            for label, per_feature in model.class_stats.items()
        },
    }
    destination.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    return destination


def load_model(destination=None):
    """Load a saved model; returns None when no model file exists."""
    destination = (
        Path(destination) if destination else MODELS_DIR / DEFAULT_MODEL_NAME
    )
    if not destination.exists():
        return None

    payload = json.loads(destination.read_text(encoding="utf-8"))
    model = NaiveBayes()
    model.trained = payload.get("trained", False)
    model.class_counts = {
        key == "True": value
        for key, value in payload.get("class_counts", {}).items()
    }
    model.class_stats = {
        key == "True": {
            name: (tuple(stats) if stats else None)
            for name, stats in per_feature.items()
        }
        for key, per_feature in payload.get("class_stats", {}).items()
    }
    return model


def train_and_save(records=None, folds=3):
    """
    Convenience pipeline: build table, train, evaluate, save, and return
    a review report. In-sample metrics are reported separately from the
    chronological out-of-sample walk-forward; only the OOS section may be
    read as predictive evidence, and only once enough trades accumulate.
    """
    rows, skipped = build_training_table(records)
    if not rows:
        return {"rows": 0, "skipped": len(skipped), "model_path": None}

    model = train_model(rows)
    evaluation = evaluate(model, rows)
    path = save_model(model)
    return {
        "rows": len(rows),
        "skipped": len(skipped),
        "evaluation": evaluation,
        "evaluation_note": "in-sample fit; NOT validation",
        "walk_forward": run_model_walk_forward(rows, folds=folds),
        "thresholds": threshold_table(rows, model),
        "model_path": str(path),
    }
