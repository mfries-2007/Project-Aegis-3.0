"""End-to-end validation pipeline for Phase 10.

Reads closed trade records from the JournalEngine or PaperTradeStorage,
normalizes them into the format expected by strategy_validator, computes
R-multiple / MFE / MAE enriched metrics, and produces a consolidated
validation report with an 80% win-rate gate.

No GUI interaction. Research-only, read-only operations.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from backtesting.strategy_validator import (
    ValidationThresholds,
    generate_validation_report,
    validate_with_oos,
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
    target_win_rate: float = 80.0,
    **overrides: Any,
) -> ValidationThresholds:
    """Create ValidationThresholds tuned for AEGIS 80% win-rate goal.

    Args:
        target_win_rate: Minimum acceptable win rate (default 80%).
        **overrides: Any ValidationThresholds field to override.
    """
    defaults = {
        "minimum_trades": 30,
        "target_win_rate": target_win_rate,
        "minimum_expectancy": 0.0,
        "minimum_profit_factor": 1.5,
        "max_consecutive_losses": 5,
        "max_daily_risk_pct": 3.0,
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
    profit factor, and whether it passes the 80% win-rate gate.

    Args:
        report: Output from generate_validation_report.

    Returns:
        Sorted list of scorecard entries (best first).
    """
    groups = report.get("groups", {})
    scorecard = []

    for key, result in groups.items():
        metrics = result.get("metrics", {})
        scorecard.append({
            "setup": key,
            "trades": metrics.get("trades", 0),
            "win_rate": metrics.get("win_rate", 0.0),
            "avg_r_multiple": metrics.get("avg_r_multiple", 0.0),
            "avg_mfe": metrics.get("avg_mfe", 0.0),
            "avg_mae": metrics.get("avg_mae", 0.0),
            "mfe_mae_ratio": metrics.get("mfe_mae_ratio", 0.0),
            "profit_factor": metrics.get("profit_factor", 0.0),
            "expectancy": metrics.get("expectancy", 0.0),
            "max_drawdown": metrics.get("max_drawdown", 0.0),
            "validated": result.get("validated", False),
            "meets_80pct_winrate": metrics.get("win_rate", 0.0) >= 80.0,
        })

    scorecard.sort(key=lambda x: (x["win_rate"], x["avg_r_multiple"]), reverse=True)
    return scorecard


def filter_approved_setups(
    scorecard: List[Dict[str, Any]],
    min_win_rate: float = 80.0,
    min_trades: int = 30,
) -> List[Dict[str, Any]]:
    """Return only setups meeting the AEGIS quality bar.

    Filters for minimum 80% win rate and sufficient sample size.
    These are the setups safe to trade live.

    Args:
        scorecard: Output from generate_strategy_scorecard.
        min_win_rate: Minimum win rate threshold.
        min_trades: Minimum trade count for statistical significance.

    Returns:
        Filtered list of approved setup dicts.
    """
    return [
        entry for entry in scorecard
        if entry["win_rate"] >= min_win_rate
        and entry["trades"] >= min_trades
        and entry["validated"]
    ]
