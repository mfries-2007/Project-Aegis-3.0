"""
Phase 10 — statistical validation of strategy evidence.

Phase 9's evidence table answers "what do the numbers look like". This
module answers the stricter question: "are any of those numbers big
enough, and stable enough out-of-sample, to be trusted at all?"

Three explicit gates over the learning database, all read-only:

1. Minimum-sample gate: a strategy|regime group needs at least
   MINIMUM_SAMPLE closed trades before its win rate means anything.
2. Significance gate: the 95% Wilson lower bound on the win rate must
   exceed TARGET_WIN_RATE. Small samples get punished automatically —
   5 wins from 5 trades (lower bound 56.6%) fails a 75% target, while
   45 wins from 60 trades (lower bound 63.9%) still fails it, and only
   genuinely large winning samples pass.
3. Out-of-sample gate: the chronological walk-forward (learning/
   walk_forward.py) must have enough OOS folds and a mean OOS accuracy
   above CHANCE_FLOOR before ANY group can be marked trusted — a model
   that cannot beat coin-flip out-of-sample lends its evidence no
   credibility.

A group is TRUSTED only when all three gates pass. The report never
writes to the live decision path (Rules.md); it saves to
data/learning/statistical_validation.json for human review.
"""

import json
import math
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

EVIDENCE_PATH = DATA_DIR / "learning" / "statistical_validation.json"

MINIMUM_SAMPLE = 30
TARGET_WIN_RATE = 75.0
CONFIDENCE_Z = 1.96          # 95% two-sided normal quantile
CHANCE_FLOOR = 55.0          # OOS accuracy must clear this to count
MIN_OOS_FOLDS = 2


def wilson_lower_bound(wins: int, total: int, z: float = CONFIDENCE_Z) -> float:
    """
    Wilson score lower bound (percent) for a binomial proportion.

    Always defined (0.0 for an empty sample) and never spuriously high
    for small samples, unlike the raw win rate.
    """
    if total <= 0:
        return 0.0
    p = wins / total
    denominator = 1 + z * z / total
    center = p + z * z / (2 * total)
    margin = z * math.sqrt(
        (p * (1 - p) + z * z / (4 * total)) / total
    )
    return round(max(0.0, (center - margin) / denominator) * 100, 2)


def _oos_verdict(model_oos: dict) -> dict:
    """Out-of-sample gate verdict from the model walk-forward report."""
    if not model_oos.get("sufficient"):
        return {
            "passed": False,
            "folds": model_oos.get("oos_summary", {}).get(
                "folds_evaluated", 0
            ),
            "accuracy": None,
            "note": model_oos.get(
                "note", "insufficient labelled trades for walk-forward"
            ),
        }
    summary = model_oos.get("oos_summary", {})
    folds = summary.get("folds_evaluated", 0)
    accuracy = summary.get("mean_oos_accuracy")
    accuracy_pct = round(accuracy * 100, 2) if accuracy is not None else None
    passed = (
        folds >= MIN_OOS_FOLDS
        and accuracy_pct is not None
        and accuracy_pct >= CHANCE_FLOOR
    )
    return {
        "passed": passed,
        "folds": folds,
        "accuracy": accuracy_pct,
        "note": (
            "OOS accuracy above chance floor"
            if passed
            else (
                f"OOS accuracy {accuracy_pct}% below the {CHANCE_FLOOR}% "
                f"chance floor" if accuracy_pct is not None
                else "no OOS folds could be evaluated"
            )
        ),
    }


def build_statistical_validation(
    records,
    minimum_sample: int = MINIMUM_SAMPLE,
    target_win_rate: float = TARGET_WIN_RATE,
) -> dict:
    """
    Phase 10 report over learning records.

    Groups exactly like learning.evidence (strategy|regime, unknown kept)
    so the two tables can be compared side by side. `trusted` requires
    ALL three gates; `progress` shows how far each group is from the
    sample gate so it doubles as a collection to-do list.
    """
    from learning.evidence import _metrics
    from learning.training import build_training_table
    from learning.walk_forward import run_model_walk_forward

    rows, _skipped = build_training_table(records)
    model_oos = run_model_walk_forward(rows)
    oos = _oos_verdict(model_oos)

    groups = {}
    for record in records:
        strategy = str(record.get("strategy") or "unknown")
        regime = str(record.get("regime") or "unknown")
        groups.setdefault((strategy, regime), []).append(record)

    report_groups = {}
    for (strategy, regime), entries in sorted(groups.items()):
        metrics = _metrics(entries)
        trades = metrics["trades"]
        lower = wilson_lower_bound(metrics["wins"], trades)
        sample_ok = trades >= minimum_sample
        significance_ok = lower >= target_win_rate
        trusted = sample_ok and significance_ok and oos["passed"]
        report_groups[f"{strategy}|{regime}"] = {
            "strategy": strategy,
            "regime": regime,
            **metrics,
            "win_rate_lower_95": lower,
            "gates": {
                "minimum_sample": {
                    "passed": sample_ok,
                    "required": minimum_sample,
                    "have": trades,
                },
                "significance": {
                    "passed": significance_ok,
                    "lower_bound": lower,
                    "target": target_win_rate,
                },
                "out_of_sample": oos,
            },
            "trusted": trusted,
        }

    trusted_count = sum(
        1 for group in report_groups.values() if group["trusted"]
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "gates": {
            "minimum_sample": minimum_sample,
            "target_win_rate": target_win_rate,
            "confidence_z": CONFIDENCE_Z,
            "chance_floor": CHANCE_FLOOR,
            "min_oos_folds": MIN_OOS_FOLDS,
        },
        "out_of_sample": oos,
        "groups": report_groups,
        "summary": {
            "records": len(records),
            "groups": len(report_groups),
            "trusted_groups": trusted_count,
            "any_group_trusted": trusted_count > 0,
            "note": (
                "no group is statistically trusted yet — keep collecting "
                "automated paper trades"
                if trusted_count == 0
                else f"{trusted_count} group(s) passed all three gates"
            ),
        },
    }


def save_validation(report, destination=None):
    destination = Path(destination) if destination else EVIDENCE_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    return destination


def print_validation(report, _print=None) -> None:
    emit = _print or print
    gates = report["gates"]
    oos = report["out_of_sample"]
    summary = report["summary"]

    emit("=" * 64)
    emit("PHASE 10 — STATISTICAL VALIDATION")
    emit("=" * 64)
    emit(
        f"OOS gate: {'PASS' if oos['passed'] else 'FAIL'} — "
        f"{oos.get('folds', 0)} OOS folds, accuracy {oos.get('accuracy')}% "
        f"(floor {gates['chance_floor']}%, need {gates['min_oos_folds']}+ folds)"
    )
    if not oos["passed"]:
        emit(f"          {oos['note']}")
    emit(
        f"per-group gates: >= {gates['minimum_sample']} trades, "
        f"95% Wilson lower bound >= {gates['target_win_rate']}% win rate"
    )
    emit("")
    for name, group in report["groups"].items():
        verdict = "TRUSTED" if group["trusted"] else "not trusted"
        emit(
            f"{name}: {group['trades']} trades, win rate "
            f"{group['win_rate']}% [{verdict}]"
        )
        emit(
            f"    95% lower bound {group['win_rate_lower_95']}% "
            f"(target {gates['target_win_rate']}%)"
        )
        sample = group["gates"]["minimum_sample"]
        if not sample["passed"]:
            emit(
                f"    sample: {sample['have']}/{sample['required']} — "
                f"need {sample['required'] - sample['have']} more trades"
            )
    emit("")
    emit(summary["note"])
