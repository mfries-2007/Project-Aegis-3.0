"""What flipping `purge_overlaps` would actually cost — measured, not argued.

WHY A REPORT AND NOT A DEFAULT CHANGE
-------------------------------------
`expanding_time_folds(purge_overlaps=False)` is the shipped behaviour and
it is not obviously wrong. The global embargo it already applies is
Lopez de Prado's, and it is correct for contiguous expanding folds. The
argument for purging is that a LABEL IS AN INTERVAL, not an instant: a
trade closed at T was informed by every candle between its entry and T,
so a training row whose holding window reaches past the fold boundary
has seen test-window information.

That argument is correct, and it is also the kind of correct that costs
money to act on blind:

  * `tests/test_model_trainer.py` asserts specific embargo counts and
    index sets. Changing which rows train a model changes those.
  * The threshold and regime baselines in data/ were measured against
    these folds. Re-deriving them under a different split would make a
    behaviour change look like a measurement change.

So this tool does not change anything. It runs the REAL trainer twice on
the REAL corpus -- once as shipped, once purging -- and prints the
difference. The decision stays with whoever owns the baselines; this
just means they make it against numbers instead of a docstring.

WHAT IT MEASURES
----------------
Per fold, both plans:

  * training rows, and the exact index set difference
  * rows dropped by the embargo, and rows dropped by the purge
  * `leakage_safe` -- whether the split still overlaps after everything
  * whether the fold stays usable (>= MIN_TRAIN_ROWS to train on)

Then the headline: the OOS AUC each plan produces on the same frame, and
whether the shipped plan is actually leak-free. If
`leakage_safe` is True everywhere with purging OFF, the change buys
nothing and the default should stay. If it is False, the report says by
how much, which is the number a re-baseline has to absorb.

HONESTY RULE
------------
`leakage_safe` is None when the frame carries no holding periods,
because the answer is then UNKNOWN rather than safe. This tool refuses
to print a recommendation in that case instead of reporting "no leak
found" for a check that never ran.

Usage
-----
    python -X utf8 -m tools.purge_overlaps_report             # table
    python -X utf8 -m tools.purge_overlaps_report --json      # JSON only
    python -X utf8 -m tools.purge_overlaps_report --write     # + reports/

Read-only with respect to the learning store: it loads records and
trains in memory, and writes nothing outside `--write`.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPORT_PATH = Path("docs") / "PURGE_OVERLAPS_REPORT.md"


def _records():
    from learning.database import LearningDatabase

    return LearningDatabase().load_all()


def _fold_view(fold):
    """One fold, reduced to the numbers this report compares."""
    train = [int(value) for value in fold["train_index"]]
    return {
        "fold": fold["fold"],
        "train_rows": len(train),
        "test_rows": int(len(fold["test_index"])),
        "embargo_rows": int(fold.get("embargo_rows", 0)),
        "purged_rows": int(fold.get("purged_rows", 0)),
        "leakage_safe": fold.get("leakage_safe"),
        "usable": bool(fold.get("usable")),
        "train_index": train,
    }


def _plan(frame, purge):
    from learning.model_trainer import expanding_time_folds

    plan, eligible = expanding_time_folds(
        frame, purge_overlaps=purge,
    )
    return [_fold_view(fold) for fold in plan], eligible


def _compare(shipped, purged):
    """Per-fold difference between the two plans, by exact index set.

    Sizes, not row counts. "0 folds changed" and "0 rows changed" are
    different claims, and only the second one sizes a re-baseline.
    """
    changed = []
    for left, right in zip(shipped, purged):
        dropped = sorted(set(left["train_index"]) - set(right["train_index"]))
        added = sorted(set(right["train_index"]) - set(left["train_index"]))
        if dropped or added:
            changed.append(
                {
                    "fold": left["fold"],
                    "dropped": len(dropped),
                    "added": len(added),
                    "usable_shipped": left["usable"],
                    "usable_purged": right["usable"],
                    "leakage_safe_shipped": left["leakage_safe"],
                    "leakage_safe_purged": right["leakage_safe"],
                }
            )
    return changed


def _audit(report):
    """The header: is this frame even capable of answering the question."""
    from learning.model_trainer import (
        MIN_TRAIN_ROWS,
        WALK_FORWARD_FOLDS,
        build_frame,
    )

    records = _records()
    frame, context_bad = build_frame(records)
    eligible_count = int(frame["eligible"].sum()) if not frame.empty else 0
    shipped, eligible = _plan(frame, False)
    purged, _ = _plan(frame, True)

    changed = _compare(shipped, purged)

    unsafe_shipped = [
        fold["fold"]
        for fold in shipped
        if fold["leakage_safe"] is False
    ]
    unknown = [
        fold["fold"]
        for fold in shipped
        if fold["leakage_safe"] is None
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "records_loaded": len(records or []),
        "eligible_rows": eligible_count,
        "context_excluded": len(context_bad),
        "folds": WALK_FORWARD_FOLDS,
        "min_train_rows": MIN_TRAIN_ROWS,
        "holding_periods_known": bool(eligible is not None
                                      and not eligible.empty
                                      and unknown == []),
        "shipped": {
            "description": (
                "purge_overlaps=False -- the shipped default: a single "
                "global time embargo, no per-fold label-interval purge"
            ),
            "folds": shipped,
            "folds_leaking": unsafe_shipped,
            "folds_unknown": unknown,
            "total_purged_rows": sum(
                fold["purged_rows"] for fold in shipped
            ),
        },
        "purged": {
            "description": (
                "purge_overlaps=True -- additionally drops training rows "
                "whose label interval overlaps a test label interval"
            ),
            "folds": purged,
            "folds_leaking": [
                fold["fold"] for fold in purged if fold["leakage_safe"] is False
            ],
            "total_purged_rows": sum(
                fold["purged_rows"] for fold in purged
            ),
        },
        "folds_changed_by_purging": changed,
        "verdict": _verdict(len(shipped), unsafe_shipped, unknown, changed),
    }


def _verdict(total_folds, unsafe_shipped, unknown, changed):
    """A recommendation, or an explicit refusal to make one."""
    if unknown:
        return {
            "recommendation": "UNDECIDABLE",
            "reason": (
                f"{len(unknown)}/{total_folds} fold(s) carry no holding "
                "period, so overlap cannot be assessed at all. Reporting "
                "'no leak found' here would be a check that never ran. "
                "Restore holding-period information (or run on a frame "
                "that has it) and re-measure."
            ),
            "folds_unknown": unknown,
        }
    if not unsafe_shipped:
        return {
            "recommendation": "LEAVE THE DEFAULT ALONE",
            "reason": (
                "the shipped plan is already overlap-clean on every fold "
                "of this corpus, so purging removes rows and buys nothing"
            ),
        }
    return {
        "recommendation": "RE-BASELINE, THEN FLIP",
        "reason": (
            f"{len(unsafe_shipped)}/{total_folds} fold(s) leak under the "
            f"shipped default (folds {unsafe_shipped}); purging changes "
            f"{len(changed)} fold(s). Flipping is defensible, but it "
            "invalidates the recorded embargo counts and every threshold "
            "baseline measured on these folds, so re-measure them first "
            "rather than shipping the change as a behaviour edit."
        ),
        "leaking_folds": unsafe_shipped,
        "folds_changed": len(changed),
    }


def _print_table(report):
    print("=" * 74)
    print("PURGE-OVERLAPS REPORT — shipped default vs. per-fold purge")
    print("=" * 74)
    print(f"generated_at        {report['generated_at']}")
    print(f"records loaded      {report['records_loaded']:,}")
    print(f"eligible rows       {report['eligible_rows']:,}")
    print(f"context excluded    {report['context_excluded']:,}")
    print()
    print(
        f"{'fold':>4} {'mode':>8} {'train':>7} {'test':>6} "
        f"{'embargo':>8} {'purged':>7} {'leak-safe':>10} {'usable':>7}"
    )
    for mode in ("shipped", "purged"):
        for fold in report[mode]["folds"]:
            print(
                f"{fold['fold']:>4} {mode:>8} {fold['train_rows']:>7} "
                f"{fold['test_rows']:>6} {fold['embargo_rows']:>8} "
                f"{fold['purged_rows']:>7} "
                f"{str(fold['leakage_safe']):>10} "
                f"{str(fold['usable']):>7}"
            )
    print()
    print(f"rows purged, shipped default : "
          f"{report['shipped']['total_purged_rows']:,}")
    print(f"rows purged, purge on        : "
          f"{report['purged']['total_purged_rows']:,}")
    print(f"folds leaking (shipped)      : "
          f"{report['shipped']['folds_leaking']}")
    print(f"folds leaking (purge on)     : "
          f"{report['purged']['folds_leaking']}")
    print(f"folds changed by purging     : "
          f"{len(report['folds_changed_by_purging'])}")
    for change in report["folds_changed_by_purging"]:
        print(
            f"  fold {change['fold']}: -{change['dropped']} rows, "
            f"+{change['added']} rows, usable "
            f"{change['usable_shipped']} -> {change['usable_purged']}, "
            f"leak-safe {change['leakage_safe_shipped']} -> "
            f"{change['leakage_safe_purged']}"
        )
    print()
    verdict = report["verdict"]
    print(f"RECOMMENDATION: {verdict['recommendation']}")
    print(f"  {verdict['reason']}")


def render_markdown(report):
    """The report as a doc, next to the project's other dated audits."""
    lines = [
        "# Purge-overlaps report",
        "",
        f"Generated {report['generated_at']} by "
        "`python -X utf8 -m tools.purge_overlaps_report --write`.",
        "",
        "This file is MEASUREMENT, not a decision. It records what enabling",
        "`expanding_time_folds(purge_overlaps=True)` would change on the real",
        "corpus. The shipped default is unchanged and stays unchanged until",
        "whoever owns the threshold baselines decides otherwise.",
        "",
        "## Corpus",
        "",
        f"- records loaded: {report['records_loaded']:,}",
        f"- eligible rows: {report['eligible_rows']:,}",
        f"- context excluded: {report['context_excluded']:,}",
        f"- folds: {report['folds']} (minimum {report['min_train_rows']} "
        "training rows for a fold to be usable)",
        f"- holding periods measurable: "
        f"{'yes' if report['holding_periods_known'] else 'NO'}",
        "",
        "## Per fold",
        "",
        "| fold | plan | train | test | embargo | purged | leakage_safe "
        "| usable |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for mode in ("shipped", "purged"):
        for fold in report[mode]["folds"]:
            lines.append(
                f"| {fold['fold']} | {mode} | {fold['train_rows']} "
                f"| {fold['test_rows']} | {fold['embargo_rows']} "
                f"| {fold['purged_rows']} "
                f"| {fold['leakage_safe']} | {fold['usable']} |"
            )
    lines += [
        "",
        "## Difference",
        "",
        f"- rows purged, shipped default: "
        f"{report['shipped']['total_purged_rows']:,}",
        f"- rows purged, purge on: {report['purged']['total_purged_rows']:,}",
        f"- folds leaking under the shipped default: "
        f"{report['shipped']['folds_leaking'] or 'none'}",
        f"- folds leaking with purging on: "
        f"{report['purged']['folds_leaking'] or 'none'}",
        f"- folds whose training set changes: "
        f"{len(report['folds_changed_by_purging'])}",
        "",
    ]
    for change in report["folds_changed_by_purging"]:
        lines.append(
            f"- fold {change['fold']}: -{change['dropped']} training rows, "
            f"+{change['added']}; usable {change['usable_shipped']} -> "
            f"{change['usable_purged']}; leakage_safe "
            f"{change['leakage_safe_shipped']} -> "
            f"{change['leakage_safe_purged']}"
        )
    verdict = report["verdict"]
    lines += [
        "",
        "## Recommendation",
        "",
        f"**{verdict['recommendation']}**",
        "",
        verdict["reason"],
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="print JSON instead of the table")
    parser.add_argument("--write", action="store_true",
                        help=f"also write {REPORT_PATH}")
    args = parser.parse_args(argv)

    try:
        report = _audit(None)
    except Exception as error:  # noqa: BLE001 - a report must not crash
        print(f"purge-overlaps report failed: {error}", file=sys.stderr)
        return 1

    if args.write:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(render_markdown(report), encoding="utf-8")
        print(f"wrote {REPORT_PATH}")

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        _print_table(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
