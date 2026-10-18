"""End-to-end validation pipeline for Phase 10.

Reads closed trade records from the JournalEngine or PaperTradeStorage,
normalizes them into the format expected by strategy_validator, computes
R-multiple / MFE / MAE enriched metrics, and produces a consolidated
validation report under the P0-2 risk-adjusted approval policy.

No GUI interaction. Research-only, read-only operations.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from backtesting.strategy_validator import (
    WILSON_TARGET_LOWER_BOUND,
    ValidationThresholds,
    effective_win_rate_bar,
    generate_validation_report,
    validate_with_oos,
    wilson_lower_bound,
)


# ------------------------------------------------------------------
# The approval bar, in one place
# ------------------------------------------------------------------
#
# `build_aegis_thresholds()` holds the validity gate's numbers. These
# are the approval bar's copy of the SAME policy, and the two are
# kept equal on purpose: before P0-2 the gate asked for 80% while the
# approval bar asked for something else, and a setup could be
# 'validated' and 'not approved' at once with no way to read which
# question was being answered. A change to either is a policy change
# and belongs in one review, not two.
# Borrowed from the gate's dataclass, not repeated: these two were
# separate literals through the 65 -> 80 change, and the only thing
# holding them together was the comment above. Now a change to either
# is a change to both.
P0_2_NOMINAL_WIN_RATE = ValidationThresholds.target_win_rate
P0_2_MIN_TRADES = 30
P0_2_MIN_PROFIT_FACTOR = 1.5
P0_2_MAX_DRAWDOWN_PCT = 10.0


def meets_p0_2_bar(entry: Dict[str, Any]) -> bool:
    """The P0-2 risk-adjusted approval bar for one scorecard entry.

    A nominal win rate alone approves nothing: the 95% Wilson lower
    bound (from the same helper the validity gate calls), positive
    net-of-cost expectancy, profit factor and drawdown percentage
    must all hold, and the group must already be `validated`.
    """
    win_rate = float(entry.get("win_rate") or 0.0)
    trades = int(entry.get("trades") or 0)
    return (
        win_rate >= P0_2_NOMINAL_WIN_RATE
        and trades >= P0_2_MIN_TRADES
        and wilson_lower_bound(win_rate, trades)
        >= WILSON_TARGET_LOWER_BOUND
        and float(entry.get("expectancy") or 0.0) > 0
        and float(entry.get("profit_factor") or 0.0)
        >= P0_2_MIN_PROFIT_FACTOR
        and float(entry.get("max_drawdown_pct") or 0.0)
        <= P0_2_MAX_DRAWDOWN_PCT
        and bool(entry.get("validated", False))
    )


# ------------------------------------------------------------------
# Normalization: journal record -> strategy_validator trade dict
# ------------------------------------------------------------------

def normalize_journal_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Map a JournalEngine record to strategy_validator trade format."""
    return {
        "symbol": record.get("symbol", "UNKNOWN"),
        "strategy": record.get("strategy", "unknown"),
        "timeframe": record.get("timeframe", "unknown"),
        "side": _infer_side(record),
        "entry_price": float(record.get("entry_price", 0)),
        "exit_price": float(record.get("exit_price", 0)),
        "stop_loss": float(record.get("stop_loss", 0)),
        "take_profit": _first_tp(record),
        "quantity": float(record.get("quantity", 1)),
        "realized_pnl": float(record.get("realized_pnl", 0)),
        "status": "CLOSED" if record.get("exit_price", 0) > 0 else "OPEN",
        "closed_at": record.get("timestamp", ""),
        "opened_at": record.get("timestamp", ""),
        "metadata": {
            "session": record.get("session", "default"),
            "regime": record.get("market_regime", "unknown"),
        },
        "context": {
            "regime": record.get("market_regime", "unknown"),
        },
        "high_water_mark": record.get("drawdown_context", {}).get(
            "high_water_mark", 0
        ),
        "low_water_mark": record.get("drawdown_context", {}).get(
            "low_water_mark", 0
        ),
    }


def normalize_paper_trade(trade: Dict[str, Any]) -> Dict[str, Any]:
    """Map a PaperTradeStorage record to strategy_validator trade format."""
    return {
        "symbol": trade.get("symbol", "UNKNOWN"),
        "strategy": trade.get("strategy", "unknown"),
        "timeframe": trade.get("timeframe", trade.get("resolution", "unknown")),
        "side": str(trade.get("direction", trade.get("side", "BUY"))).upper(),
        "entry_price": float(trade.get("entry_price", trade.get("entry", 0))),
        "exit_price": float(trade.get("exit_price", trade.get("exit", 0))),
        "stop_loss": float(trade.get("stop_loss", trade.get("sl", 0))),
        "take_profit": float(trade.get("take_profit", trade.get("tp", 0))),
        "quantity": float(trade.get("quantity", trade.get("qty", 1))),
        "realized_pnl": float(trade.get("realized_pnl", trade.get("pnl", 0))),
        "status": str(trade.get("status", "CLOSED")).upper(),
        "closed_at": trade.get("closed_at", trade.get("time", "")),
        "opened_at": trade.get("opened_at", trade.get("time", "")),
        "metadata": trade.get("metadata", {}),
        "context": trade.get("context", {}),
        "high_water_mark": trade.get("high_water_mark", 0),
        "low_water_mark": trade.get("low_water_mark", 0),
    }


def _infer_side(record: Dict[str, Any]) -> str:
    signal = str(record.get("signal", record.get("recommendation", ""))).upper()
    if "SHORT" in signal or "SELL" in signal:
        return "SELL"
    return "BUY"


def _first_tp(record: Dict[str, Any]) -> float:
    targets = record.get("take_profit_targets", [])
    if isinstance(targets, list) and targets:
        return float(targets[0])
    return float(record.get("take_profit", 0))


# ------------------------------------------------------------------
# Pipeline functions
# ------------------------------------------------------------------

def build_aegis_thresholds(
    **overrides: Any,
) -> ValidationThresholds:
    """Create P0-2 risk-adjusted ValidationThresholds.

    Keeps the 80% win-rate rule as the NOMINAL floor and refuses to let
    it be the whole bar: minimum sample size, Wilson/Agresti-Coull
    confidence bounds on win rate, net-of-cost expectancy, profit factor
    and maximum drawdown must hold as well. The disjoint-window
    requirement from Gate 3 is enforced too.

    Args:
        **overrides: Any ValidationThresholds field to override.
    """
    defaults = {
        "minimum_trades": 30,
        "target_win_rate": P0_2_NOMINAL_WIN_RATE,  # the gate's own number
        "minimum_n": 30,  # minimum trades for statistical significance
        "wilson_z": 1.96,  # z-score for Wilson score interval (95% conf)
        "minimum_expectancy_net": 0.0,  # expectancy net of fees/slippage
        "minimum_profit_factor_net": 1.5,  # profit factor net of costs
        "max_drawdown_pct": 10.0,  # max drawdown percentage tolerated
        "disjoint_window_years": 1,  # minimum chronological span
        "fee_rate": 0.0005,
        "slippage_rate": 0.0002,
    }
    # Measured slippage beats the flat guess: when the demo records have
    # produced a distribution (learning.entry_slippage), its conservative
    # worst-cell rate replaces the 0.0002 default. Unmeasured -> the
    # hook returns None and the flat default stands.
    if "slippage_rate" not in overrides:
        from learning.entry_slippage import default_slippage_rate

        measured = default_slippage_rate()
        if measured is not None:
            defaults["slippage_rate"] = measured
    defaults.update(overrides)
    return ValidationThresholds(**defaults)


def validate_from_journal(
    journal_records: Sequence[Dict[str, Any]],
    thresholds: Optional[ValidationThresholds] = None,
    group_by: Sequence[str] = ("strategy", "symbol"),
) -> Dict[str, Any]:
    """Run full validation on journal engine records.

    Args:
        journal_records: Raw dicts from JournalEngine.load_closed_trades().
        thresholds: Custom thresholds; uses AEGIS defaults if None.
        group_by: Grouping keys for analysis.

    Returns:
        Full validation report dict.
    """
    t = thresholds or build_aegis_thresholds()
    normalized = [
        normalize_journal_record(r)
        for r in journal_records
        if r.get("exit_price", 0) > 0
    ]
    return generate_validation_report(normalized, group_by=group_by, thresholds=t)


def validate_from_paper_trading(
    paper_trades: Sequence[Dict[str, Any]],
    thresholds: Optional[ValidationThresholds] = None,
    group_by: Sequence[str] = ("strategy", "symbol"),
) -> Dict[str, Any]:
    """Run full validation on paper trading storage records.

    Args:
        paper_trades: Raw dicts from PaperTradeStorage.load().
        thresholds: Custom thresholds; uses AEGIS defaults if None.
        group_by: Grouping keys for analysis.

    Returns:
        Full validation report dict.
    """
    t = thresholds or build_aegis_thresholds()
    normalized = [
        normalize_paper_trade(tr)
        for tr in paper_trades
        if str(tr.get("status", "")).upper() == "CLOSED"
    ]
    return generate_validation_report(normalized, group_by=group_by, thresholds=t)


def validate_with_out_of_sample(
    records: Sequence[Dict[str, Any]],
    source: str = "journal",
    thresholds: Optional[ValidationThresholds] = None,
    group_by: Sequence[str] = ("strategy", "symbol"),
    train_ratio: float = 0.7,
    split_date=None,
) -> Dict[str, Dict[str, Any]]:
    """Run in-sample / out-of-sample validation split.

    Args:
        records: Raw trade records from journal or paper trading.
        source: 'journal' or 'paper' — selects normalization function.
        thresholds: Custom thresholds.
        group_by: Grouping keys.
        train_ratio: Fraction for in-sample.
        split_date: Explicit IS/OOS cut (ISO timestamp or epoch).
            When set, trusted = IS_pass and OOS_pass on that cut;
            no group is TRUSTED on IS alone.

    Returns:
        Per-group dict with in_sample, out_of_sample, consistent, both_validated.
    """
    t = thresholds or build_aegis_thresholds()
    normalizer = (
        normalize_journal_record if source == "journal" else normalize_paper_trade
    )
    status_field = "exit_price" if source == "journal" else "status"

    normalized = []
    for r in records:
        if source == "journal":
            if r.get(status_field, 0) > 0:
                normalized.append(normalizer(r))
        else:
            if str(r.get(status_field, "")).upper() == "CLOSED":
                normalized.append(normalizer(r))

    return validate_with_oos(normalized, group_by=group_by, thresholds=t, train_ratio=train_ratio)


def generate_strategy_scorecard(
    report: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Produce a ranked scorecard from a validation report.

    Each entry contains the group key, win rate, R-multiple, MFE/MAE ratio,
    profit factor, and whether it clears the P0-2 risk-adjusted bar
    (`meets_p0_2_bar`). The nominal win rate on its own approves nothing.

    Args:
        report: Output from generate_validation_report.

    Returns:
        Sorted list of scorecard entries (best first).
    """
    groups = report.get("groups", {})
    scorecard = []

    for key, result in groups.items():
        metrics = result.get("metrics", {})
        win_rate = metrics.get("win_rate", 0.0)
        entry = {
            "setup": key,
            "trades": metrics.get("trades", 0),
            "win_rate": win_rate,
            "avg_r_multiple": metrics.get("avg_r_multiple", 0.0),
            "avg_mfe": metrics.get("avg_mfe", 0.0),
            "avg_mae": metrics.get("avg_mae", 0.0),
            "mfe_mae_ratio": metrics.get("mfe_mae_ratio", 0.0),
            "profit_factor": metrics.get("profit_factor", 0.0),
            "expectancy": metrics.get("expectancy", 0.0),
            "max_drawdown": metrics.get("max_drawdown", 0.0),
            "max_drawdown_pct": metrics.get("max_drawdown_pct", 0.0),
            "validated": result.get("validated", False),
        }
        # What the win-rate term actually demands for THIS sample size.
        # Disclosure, not a new constraint: meets_p0_2_bar already applies
        # both the nominal floor and the Wilson bound, which together are
        # this number -- it was simply not visible in the report.
        entry["effective_win_rate_bar"] = effective_win_rate_bar(
            entry["trades"], P0_2_NOMINAL_WIN_RATE
        )
        # The bar is evaluated from the entry itself, so the scorecard
        # and the filter cannot drift apart: one predicate, one answer.
        entry["meets_p0_2_bar"] = meets_p0_2_bar(entry)
        scorecard.append(entry)

    scorecard.sort(key=lambda x: (x["win_rate"], x["avg_r_multiple"]), reverse=True)
    return scorecard


def filter_approved_setups(
    scorecard: List[Dict[str, Any]],
    min_win_rate: float = P0_2_NOMINAL_WIN_RATE,
    min_trades: int = P0_2_MIN_TRADES,
) -> List[Dict[str, Any]]:
    """Return only setups meeting the P0-2 risk-adjusted quality bar.

    Delegates to `meets_p0_2_bar`, so this cannot disagree with the
    scorecard's own verdict. The two arguments RAISE the nominal win
    rate and the sample-size floor for a stricter caller; they do not
    remove the Wilson bound, expectancy, profit-factor or drawdown
    terms, because those are the terms that stop a small sample of
    lucky wins from clearing the bar.

    Args:
        scorecard: Output from generate_strategy_scorecard.
        min_win_rate: Minimum nominal win rate threshold (raise only).
        min_trades: Minimum trade count for statistical significance.

    Returns:
        Filtered list of approved setup dicts.
    """
    return [
        entry for entry in scorecard
        if float(entry.get("win_rate") or 0.0) >= min_win_rate
        and int(entry.get("trades") or 0) >= min_trades
        and meets_p0_2_bar(entry)
    ]
