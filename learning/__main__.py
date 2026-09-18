"""
CLI for the learning database.

    python -m learning ingest     # store every closed trade as a JSON record
    python -m learning stats      # print aggregate outcome statistics
    python -m learning train      # train, evaluate, walk-forward, save
    python -m learning evidence   # per strategy|regime evidence + OOS + gates
    python -m learning memory     # nightly snapshot: trends + keep/pause/accumulate
    python -m learning all        # ingest, stats, train, evidence, memory
"""

import sys

from learning.database import LearningDatabase


def _print_ingest(summary):
    print(
        "Learning records: "
        f"{summary['added']} added, "
        f"{summary['duplicate']} duplicate, "
        f"{summary['skipped']} skipped"
    )


def _ingest():
    summary = LearningDatabase().ingest_all()
    _print_ingest(summary)
    return summary


def _stats():
    stats = LearningDatabase().stats()
    print(f"Trades:    {stats['trades']}")
    print(f"Wins:      {stats['wins']}")
    print(f"Losses:    {stats['losses']}")
    print(f"Win rate:  {stats['win_rate']:.1f}%")
    print(f"Total PnL: {stats['total_pnl']:.2f}")
    print(f"Expectancy per trade: {stats['expectancy']:.4f}")
    return stats


def _train():
    from learning.training import train_and_save

    report = train_and_save()
    if report["rows"] == 0:
        print("No labelled training rows available yet.")
        return report

    evaluation = report["evaluation"]
    print(f"Training rows: {report['rows']} (skipped {report['skipped']})")
    print(f"In-sample accuracy: {evaluation['accuracy']:.1%}")
    print(
        "true_positive "
        f"{evaluation['true_positive']} / false_positive {evaluation['false_positive']}"
    )
    print(
        "true_negative "
        f"{evaluation['true_negative']} / false_negative {evaluation['false_negative']}"
    )
    print()
    from learning.walk_forward import print_model_walk_forward

    print_model_walk_forward(report["walk_forward"])
    print()
    print("P(profitable) buckets -> realized win rate (research only):")
    for bucket in report["thresholds"]:
        print(
            f"  >= {bucket['p_profitable_min']:.2f} : "
            f"{bucket['trades']} trades, "
            f"win rate {bucket['win_rate']}%, "
            f"PnL {bucket['total_pnl']:.2f}"
        )
    print(f"Model saved: {report['model_path']}")
    return report


def _evidence():
    from learning.evidence import build_evidence, print_evidence, save_evidence

    database = LearningDatabase()
    summary = database.ingest_all()
    _print_ingest(summary)
    evidence = build_evidence(database.load_all())
    print()
    print_evidence(evidence)
    path = save_evidence(evidence)
    print(f"Evidence saved: {path}")
    return evidence


def _memory():
    from learning.database import LearningDatabase as DB
    from learning.memory import (
        build_memory,
        load_memory,
        print_memory,
        save_memory,
    )

    snapshot = build_memory(DB().load_all())
    save_memory(snapshot)
    print_memory(snapshot)
    print()
    print(f"Snapshots stored: {len(load_memory())} (90-night retention)")
    print("Paused strategies are enforced by config.strategy_config.")
    return snapshot


def main():
    command = sys.argv[1].lower() if len(sys.argv) > 1 else "all"
    if command == "ingest":
        _ingest()
    elif command == "stats":
        _stats()
    elif command == "train":
        _train()
    elif command == "evidence":
        _evidence()
    elif command == "memory":
        _memory()
    elif command == "all":
        _ingest()
        print()
        _stats()
        print()
        _train()
        print()
        _evidence()
        print()
        _memory()
    else:
        print("Usage: python -m learning [ingest|stats|train|evidence|memory|all]")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
