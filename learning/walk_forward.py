"""
Chronological walk-forward evaluation for the learning model.

The honest question for any learned model is not "how well does it fit
the data it saw" but "how well does it predict data strictly after the
data that trained it". This module trains on the earliest slice of
closed trades and evaluates on each subsequent slice, in time order, so
every prediction is out-of-sample. No fold's test data ever precedes its
training data.

With few closed trades the fold count exceeds the data; the report then
says so explicitly instead of presenting in-sample numbers as validation.
"""

DEFAULT_FOLDS = 3


def run_model_walk_forward(rows, folds=DEFAULT_FOLDS):
    """
    Chronological train/test folds over learning rows.

    rows: training table rows (see learning.training.build_training_table),
    ordered by closed_at when present, otherwise in the given order
    (the learning index is chronological by construction).

    Returns {trades, folds, sufficient, note, fold_table, oos_summary}.
    Folds whose training slice is single-class are skipped (a Naive Bayes
    needs both classes) and reported in the note.
    """
    from learning.training import evaluate, train_model

    rows = list(rows)
    rows.sort(key=lambda row: row.get("closed_at") or "")
    folds = max(int(folds), 2)
    total = len(rows)

    report = {
        "trades": total,
        "folds": folds,
        "sufficient": total >= folds * 2,
        "note": "",
        "fold_table": [],
        "oos_summary": {},
    }
    if not report["sufficient"]:
        report["note"] = (
            f"insufficient labelled trades for {folds}-fold walk-forward "
            f"(need at least {folds * 2}); in-sample numbers are NOT "
            f"validation — accumulate more paper trades"
        )
        return report

    boundaries = [total * index // folds for index in range(folds + 1)]
    accuracies = []
    oos_rows = 0
    skipped_folds = []

    for index in range(folds):
        train = rows[: boundaries[index]]
        test = rows[boundaries[index]: boundaries[index + 1]]
        if not test:
            continue
        if (
            not train
            or len({bool(row["profitable"]) for row in train}) < 2
        ):
            # No training data yet, or a single-class slice a Naive
            # Bayes cannot train on: report the fold as skipped.
            skipped_folds.append(index + 1)
            continue
        model = train_model(train)
        evaluation = evaluate(model, test)
        report["fold_table"].append(
            {
                "fold": index + 1,
                "train_rows": len(train),
                "test_rows": evaluation["rows"],
                "accuracy": (
                    round(evaluation["accuracy"], 4)
                    if evaluation["accuracy"] is not None else None
                ),
                "true_positive": evaluation["true_positive"],
                "false_positive": evaluation["false_positive"],
                "true_negative": evaluation["true_negative"],
                "false_negative": evaluation["false_negative"],
            }
        )
        if evaluation["accuracy"] is not None:
            accuracies.append(evaluation["accuracy"])
            oos_rows += evaluation["rows"]

    report["oos_summary"] = {
        "rows_evaluated": oos_rows,
        "folds_evaluated": len(accuracies),
        "folds_skipped_single_class": skipped_folds,
        "mean_oos_accuracy": (
            round(sum(accuracies) / len(accuracies), 4)
            if accuracies else None
        ),
    }
    return report


def print_model_walk_forward(report, _print=None):
    emit = _print or print
    if not report.get("sufficient"):
        emit(f"Model walk-forward: {report['note']}")
        return
    summary = report["oos_summary"]
    emit(
        f"Model walk-forward: {report['trades']} trades, "
        f"{summary['folds_evaluated']} OOS folds evaluated"
        + (
            f" ({len(summary['folds_skipped_single_class'])} skipped: "
            f"single-class training slice)"
            if summary["folds_skipped_single_class"] else ""
        )
    )
    for row in report["fold_table"]:
        emit(
            f"  fold {row['fold']}: train {row['train_rows']} rows -> "
            f"test {row['test_rows']} rows, accuracy {row['accuracy']}"
        )
    emit(
        f"  mean OOS accuracy: {summary['mean_oos_accuracy']} "
        f"over {summary['rows_evaluated']} predictions "
        f"(in-sample fit is reported separately and is NOT validation)"
    )
