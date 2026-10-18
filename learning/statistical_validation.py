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

from config.win_rate_policy import PAPER_VALIDATION_WIN_RATE
from core.paths import DATA_DIR

EVIDENCE_PATH = DATA_DIR / "learning" / "statistical_validation.json"

MINIMUM_SAMPLE = 30
TARGET_WIN_RATE = PAPER_VALIDATION_WIN_RATE
CONFIDENCE_Z = 1.96          # 95% two-sided normal quantile
CHANCE_FLOOR = 55.0          # OOS accuracy must clear this to count
MIN_OOS_FOLDS = 2

# Power arithmetic quantiles: 95% two-sided alpha, 80% power.
POWER_Z = 0.8416212335729143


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


def minimum_detectable_win_rate(
    trades: int,
    baseline: float = 0.5,
    z_alpha: float = CONFIDENCE_Z,
    z_power: float = POWER_Z,
) -> float | None:
    """Win-rate difference (percentage points) this sample could prove.

    The question every verdict should answer first: at this sample size,
    how big a departure from `baseline` would a test reject at 95%
    confidence with 80% power? For a one-sample proportion the detectable
    difference is (z_alpha + z_power) * sqrt(p(1-p)/n) — at 41 trades and
    a coin-flip baseline that is ~22 points, i.e. a 53% win rate is
    indistinguishable from luck. Reporting the number prevents the exact
    mistake small-sample ledgers invite (reading noise as edge).
    """
    if trades <= 0:
        return None
    spread = baseline * (1.0 - baseline)
    if spread <= 0:
        return None
    return round((z_alpha + z_power) * math.sqrt(spread / trades) * 100, 2)


def minimum_detectable_expectancy(
    pnls,
    z_alpha: float = CONFIDENCE_Z,
    z_power: float = POWER_Z,
) -> float | None:
    """PnL-per-trade (same units as pnls) this sample could prove.

    Same arithmetic on the mean: (z + z) * stdev / sqrt(n). Uses the
    observed spread of outcomes, so it answers "how much money per trade
    is this sample able to distinguish from zero" rather than assuming a
    win-rate model.
    """
    values = [float(value) for value in pnls if value is not None]
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (
        len(values) - 1
    )
    if variance <= 0:
        return None
    stdev = math.sqrt(variance)
    return round(
        (z_alpha + z_power) * stdev / math.sqrt(len(values)), 6
    )


def evidence_power(records) -> dict:
    """What the current record set can and cannot prove.

    One block for the whole store (the gates above already answer the
    per-group question): sample size, plus the smallest win-rate and
    PnL-per-trade effects a sample this size could detect. Advisory — it
    never gates execution, it just stops a verdict from claiming more
    certainty than the data carries.
    """
    rows = [record for record in records if record is not None]
    trades = len(rows)
    pnls = [row.get("pnl") for row in rows]
    win_rate = minimum_detectable_win_rate(trades)
    expectancy = minimum_detectable_expectancy(pnls)
    return {
        "trades": trades,
        "detectable_win_rate_points": win_rate,
        "detectable_expectancy": expectancy,
        "note": (
            "no labelled trades yet"
            if not trades
            else (
                f"at {trades} trades this store can only prove a win-rate "
                f"edge of ~{win_rate} points and a per-trade edge of "
                f"~{expectancy} — anything smaller is indistinguishable "
                "from noise"
            )
        ),
    }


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


def group_statistics(entries) -> dict:
    """
    Planned-versus-achieved and risk-shape statistics for one group.

    - planned_rr: mean (|TP-entry| / |entry-SL|) from the levels as set
    - achieved_rr: mean win / mean |loss| (the realized counterpart)
    - exit_efficiency: aggregate |exit-entry| / |TP-entry| — how much
      of the intended move the exits actually captured (a TP exit is
      ~1.0; a stop exit is negative against the target side)
    - fee_drag_pct: fees as a share of total absolute gross movement
    - max_drawdown_units / max_losing_streak: chronological sequences
    - slippage_bps: mean entry slippage (intended vs realized fill,
      bps, positive = adverse) over records that carry it. None stays
      honest absence — records without an intended price (paper at
      mark, legacy demo) contribute nothing rather than a zero.
    """
    def _num(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    ordered = sorted(entries, key=lambda r: str(r.get("closed_at") or ""))
    planned_ratios = []
    efficiency = []
    slippages = []
    wins, losses = [], []
    gross_abs = 0.0
    fees = 0.0
    streak = longest = 0
    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0

    for record in ordered:
        entry = _num(record.get("entry"))
        stop = _num(record.get("stop_loss"))
        target = _num(record.get("take_profit"))
        exit_price = _num(record.get("exit_price"))
        pnl = _num(record.get("pnl"))
        paid = _num(record.get("fees"))
        slip = _num(record.get("entry_slippage_bps"))
        if slip is not None:
            slippages.append(slip)

        if entry is not None and stop is not None and target is not None:
            risk = abs(entry - stop)
            reward = abs(target - entry)
            if risk > 0:
                planned_ratios.append(reward / risk)
                if exit_price is not None:
                    efficiency.append(
                        (exit_price - entry) / reward
                        if reward > 0
                        else 0.0
                    )
        if pnl is not None:
            if pnl > 0:
                wins.append(pnl)
                streak = 0
            elif pnl < 0:
                losses.append(abs(pnl))
                streak += 1
                longest = max(longest, streak)
            if exit_price is not None and entry is not None:
                gross_abs += abs(exit_price - entry) * (
                    _num(record.get("quantity")) or 0.0
                )
            else:
                gross_abs += abs(pnl)
            if paid:
                fees += paid
            cumulative += pnl
            peak = max(peak, cumulative)
            max_drawdown = max(max_drawdown, peak - cumulative)

    mean_win = sum(wins) / len(wins) if wins else None
    mean_loss = sum(losses) / len(losses) if losses else None
    return {
        "planned_rr": (
            round(sum(planned_ratios) / len(planned_ratios), 3)
            if planned_ratios
            else None
        ),
        "achieved_rr": (
            round(mean_win / mean_loss, 3)
            if mean_win is not None and mean_loss
            else None
        ),
        "average_win": round(mean_win, 6) if mean_win is not None else None,
        "average_loss": (
            round(-mean_loss, 6) if mean_loss is not None else None
        ),
        "exit_efficiency": (
            round(sum(efficiency) / len(efficiency), 3)
            if efficiency
            else None
        ),
        "fee_drag_pct": (
            round(fees / gross_abs * 100, 2) if gross_abs > 0 else None
        ),
        "max_drawdown_units": round(max_drawdown, 6),
        "max_losing_streak": longest,
        "slippage_bps": (
            round(sum(slippages) / len(slippages), 2) if slippages else None
        ),
        "slippage_samples": len(slippages),
        "slippage_note": (
            "mean entry slippage over records carrying an intended price"
            if slippages
            else "no records carry an intended entry price yet "
            "(paper fills are at the mark; demo automation now records "
            "it)"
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

    # Analysis cuts (Phase 10 remainder): per-symbol, per-timeframe, and
    # per-session views. Cuts show metrics + sample progress; the trust
    # gates stay on the strategy|regime groups above, per ML_PIPELINE.md
    # ("regime x strategy is the meaningful split").
    cuts = {}
    for cut_name, key_field in (
        ("by_symbol", "symbol"),
        ("by_timeframe", "timeframe"),
        ("by_session", "session"),
    ):
        buckets = {}
        for record in records:
            key = str(record.get(key_field) or "unknown")
            buckets.setdefault(key, []).append(record)
        cuts[cut_name] = {
            key: {
                "trades": len(entries),
                "wins": sum(
                    1 for r in entries if (r.get("pnl") or 0) > 0
                ),
                "win_rate": round(
                    sum(1 for r in entries if (r.get("pnl") or 0) > 0)
                    / len(entries)
                    * 100,
                    2,
                ),
                "expectancy": round(
                    sum(r.get("pnl") or 0 for r in entries) / len(entries),
                    6,
                ),
                "net_pnl": round(
                    sum(r.get("pnl") or 0 for r in entries), 6
                ),
                "sample_progress": f"{len(entries)}/{minimum_sample}",
                **group_statistics(entries),
            }
            for key, entries in sorted(buckets.items())
        }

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
            **group_statistics(entries),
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
        "evidence_power": evidence_power(records),
        "groups": report_groups,
        "cuts": cuts,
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
    power = report.get("evidence_power") or {}
    if power.get("trades"):
        emit(
            f"evidence power: {power['trades']} trades can only prove a "
            f"~{power['detectable_win_rate_points']}-point win-rate edge "
            f"or ~{power['detectable_expectancy']} per trade"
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
        if group.get("planned_rr") is not None:
            emit(
                f"    planned R/R {group['planned_rr']} vs achieved "
                f"{group.get('achieved_rr')} | exit efficiency "
                f"{group.get('exit_efficiency')} | fee drag "
                f"{group.get('fee_drag_pct')}% | max drawdown "
                f"{group.get('max_drawdown_units')} units, "
                f"{group.get('max_losing_streak')} loss streak"
            )
    cuts = report.get("cuts") or {}
    if cuts:
        emit("")
        emit("CUTS (analysis only — no trust gate):")
        for cut_name, buckets in cuts.items():
            emit(f"  {cut_name}:")
            for key, stats in buckets.items():
                emit(
                    f"    {key}: {stats['trades']} trades "
                    f"({stats['sample_progress']}), win rate "
                    f"{stats['win_rate']}%, expectancy "
                    f"{stats['expectancy']}"
                )
    emit("")
    emit(summary["note"])
