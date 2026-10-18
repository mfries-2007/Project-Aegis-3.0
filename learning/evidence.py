"""
Phase 9 strategy evidence from the learning database.

Groups closed-trade learning records by strategy, market regime, and
source, then applies the explicit validation gates:

- minimum sample size,
- target win rate,
- positive expectancy (PnL is net of fees by Schema.md semantics),
- separate visibility for PAPER_MANUAL vs PAPER_SYSTEM evidence.

Read-only research: nothing here labels a strategy "validated" in the
live path or changes any threshold. Results persist to
`data/learning/evidence.json` for human review.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from config.win_rate_policy import VALIDATION_GATE_WIN_RATE
from core.paths import DATA_DIR
from learning import trial_accounting

EVIDENCE_PATH = DATA_DIR / "learning" / "evidence.json"

MINIMUM_TRADES = 50
TARGET_WIN_RATE = VALIDATION_GATE_WIN_RATE

# Kept explicit and named because TARGET_WIN_RATE is NOT the bar any
# longer. It is the raw win rate a group must clear; on top of that the
# group has to survive having been the best of `trials` of them. See
# learning/trial_accounting.py for why one constant cannot serve both
# one group examined and four hundred.


def _metrics(records):
    pnls = [float(r.get("pnl") or 0.0) for r in records]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    gross_loss = abs(sum(losses))
    count = len(pnls)
    return {
        "trades": count,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / count * 100, 2) if count else 0.0,
        "net_pnl": round(sum(pnls), 8),
        "expectancy": round(sum(pnls) / count, 8) if count else 0.0,
        "profit_factor": (
            round(sum(wins) / gross_loss, 4) if gross_loss else 0.0
        ),
    }


def build_evidence(
    records,
    minimum_trades=MINIMUM_TRADES,
    target_win_rate=TARGET_WIN_RATE,
):
    """
    Build the per strategy|regime|symbol evidence table.

    Symbol is a first-class dimension (the 2026-09-25 round proved it
    discriminating: Donchian +4.02 net on BTC swing vs -4.81 on ETH
    swing, identical rules). Records missing strategy or regime are
    grouped under "unknown" so no observation is silently dropped.

    DATA-COLLECTION TRADES ARE EXCLUDED (2026-10-03)
    -------------------------------------------------
    decision/collection_mode.py takes trades specifically BECAUSE they
    ignore the fee wall, and this table is what decision/
    regime_evidence.py uses to dampen live candidates. Feeding it those
    trades would teach the engine that the trades it should refuse are
    the trades worth taking -- inverting the signal rather than diluting
    it.

    The filter lives HERE, at the consumer, not at the loader in
    nightly_learning.py. A loader-side filter can be bypassed by any new
    caller of build_evidence (there are five in this repo, plus the
    backtest launchers); filtering inside the function that turns
    closed trades into a decision input cannot be forgotten without
    editing the thing it protects.
    """
    from decision.collection_mode import strip_collection

    records = strip_collection(records)

    groups = {}
    for record in records:
        strategy = str(record.get("strategy") or "unknown")
        regime = str(record.get("regime") or "unknown")
        symbol = str(record.get("symbol") or "unknown")
        source = str(record.get("source") or "unknown")
        groups.setdefault((strategy, regime, symbol), []).append(
            (record, source)
        )

    report_groups = {}
    # Every group in this table is a trial. Calling the best of them a
    # winner without saying how many were examined is the whole bug.
    trials = len(groups)
    for (strategy, regime, symbol), entries in sorted(groups.items()):
        records_in_group = [record for record, _ in entries]
        metrics = _metrics(records_in_group)
        reliable = metrics["trades"] >= minimum_trades
        # TRIAL ACCOUNTING (2026-10-05). Additional term, not a
        # replacement: the win rate and expectancy gates still stand,
        # and every number is still reported, so a reader can see which
        # gate a group failed. This can only ever REMOVE groups that
        # the old flat 80% would have accepted -- it is a tightening,
        # never a loosening dressed as rigour.
        trials_block = trial_accounting.describe(
            trials,
            wins=metrics["wins"],
            observations=metrics["trades"],
        )
        survives_trials = bool(trials_block["best_of_n"]["significant"])
        validated = (
            reliable
            and metrics["win_rate"] >= target_win_rate
            and metrics["expectancy"] > 0
            and survives_trials
        )
        source_counts = {}
        for _, source in entries:
            source_counts[source] = source_counts.get(source, 0) + 1
        report_groups[f"{strategy}|{regime}|{symbol}"] = {
            "strategy": strategy,
            "regime": regime,
            "symbol": symbol,
            **metrics,
            "sources": source_counts,
            "minimum_trades": minimum_trades,
            "target_win_rate": target_win_rate,
            "reliable": reliable,
            # The trial-adjusted bar is what a hand-checkable reader
            # wants next to the raw target: "the best of N clears X% by
            # luck alone".
            "trials": trials,
            "trials_survived": survives_trials,
            "best_of_n_significance": trials_block["best_of_n"][
                "significance"
            ],
            "expected_best_win_rate": trials_block[
                "expected_best_win_rate"
            ],
            "validated": validated,
        }

    source_comparison = {
        source: _metrics(
            [r for r in records if str(r.get("source") or "unknown") == source]
        )
        for source in sorted({str(r.get("source") or "unknown") for r in records})
    }

    validated_count = sum(
        1 for group in report_groups.values() if group["validated"]
    )
    reliable_count = sum(
        1 for group in report_groups.values() if group["reliable"]
    )

    # Out-of-sample section: chronological walk-forward of the research
    # model over the same records. Realized paper evidence above is one
    # population; the model's OOS accuracy is a different question and is
    # kept clearly separated (and honestly empty while data is scarce).
    from learning.training import build_training_table
    from learning.walk_forward import run_model_walk_forward

    rows, _skipped = build_training_table(records)
    model_oos = run_model_walk_forward(rows)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "minimum_trades": minimum_trades,
        "target_win_rate": target_win_rate,
        "trials": trials,
        "trials_note": (
            f"{trials} strategy|regime|symbol group(s) were examined. "
            "TARGET_WIN_RATE is the RAW bar; every group is also scored "
            "against the best of this many by chance alone. No Deflated "
            "Sharpe: the learning pipeline records no per-configuration "
            "trial Sharpe to deflate against."
        ),
        "groups": report_groups,
        "source_comparison": source_comparison,
        "out_of_sample": {
            "model_oos": model_oos,
            "note": (
                "realized paper evidence is in-live-sample by definition; "
                "model OOS accuracy is the chronological check"
            ),
        },
        "summary": {
            "records": len(records),
            "groups": len(report_groups),
            "reliable_groups": reliable_count,
            "validated_groups": validated_count,
            "any_group_validated": validated_count > 0,
            "model_oos_accuracy": model_oos["oos_summary"].get(
                "mean_oos_accuracy"
            ),
        },
    }


def save_evidence(evidence, destination=None):
    destination = Path(destination) if destination else EVIDENCE_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8"
    )
    return destination


def print_evidence(evidence, _print=None):
    emit = _print or print
    summary = evidence["summary"]
    emit(
        f"Strategy evidence: {summary['records']} records in "
        f"{summary['groups']} strategy|regime|symbol groups"
    )
    emit(
        f"  reliable groups : {summary['reliable_groups']} "
        f"(minimum {evidence['minimum_trades']} trades)"
    )
    emit(
        f"  validated groups: {summary['validated_groups']} "
        f"(target win rate {evidence['target_win_rate']}%, "
        f"positive expectancy after fees)"
    )
    out_of_sample = evidence.get("out_of_sample", {}).get("model_oos", {})
    if out_of_sample.get("sufficient"):
        emit(
            f"  model OOS accuracy: "
            f"{summary.get('model_oos_accuracy')} "
            f"(chronological walk-forward)"
        )
    else:
        emit(f"  model OOS: {out_of_sample.get('note', 'insufficient data')}")
    emit("  source comparison:")
    for source, metrics in evidence["source_comparison"].items():
        emit(
            f"    {source:<13}: {metrics['trades']} trades, "
            f"win rate {metrics['win_rate']}%, "
            f"expectancy {metrics['expectancy']}"
        )
    emit("  groups:")
    for name, group in evidence["groups"].items():
        flags = []
        if group["reliable"]:
            flags.append("reliable")
        if group["validated"]:
            flags.append("VALIDATED")
        flag_text = f" [{', '.join(flags)}]" if flags else ""
        emit(
            f"    {name}: {group['trades']} trades, "
            f"win rate {group['win_rate']}%, "
            f"expectancy {group['expectancy']}{flag_text}"
        )


def main():
    from learning.database import LearningDatabase

    database = LearningDatabase()
    summary = database.ingest_all()
    print(
        f"Ingest: {summary['added']} added, "
        f"{summary['duplicate']} duplicate, {summary['skipped']} skipped"
    )
    evidence = build_evidence(database.load_all())
    print_evidence(evidence)
    path = save_evidence(evidence)
    print(f"Evidence saved: {path}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
