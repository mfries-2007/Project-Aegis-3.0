"""Evidence-based strategy and market-regime evaluation."""

from collections import defaultdict
from typing import Dict, Iterable

from config.win_rate_policy import PAPER_VALIDATION_WIN_RATE
from paper_trading.metrics import calculate_metrics


def evaluate_strategies(
    trades: Iterable[Dict],
    contexts: Iterable[Dict],
    minimum_trades: int = 30,
    target_win_rate: float = PAPER_VALIDATION_WIN_RATE,
) -> Dict[str, Dict[str, object]]:
    """Evaluate closed trades by strategy and recorded market regime.

    This is intentionally read-only: it reports evidence and never changes
    strategy thresholds automatically.
    """
    context_by_trade = {}
    for context in contexts:
        trade_id = context.get("trade_id")
        if trade_id and "decision" in context:
            context_by_trade[trade_id] = context

    groups = defaultdict(list)
    for trade in trades:
        if trade.get("status") != "CLOSED":
            continue
        context = context_by_trade.get(trade.get("id"), {})
        regime = context.get("regime", {})
        if isinstance(regime, dict):
            regime = regime.get("state", regime.get("regime", "unknown"))
        key = (
            str(trade.get("strategy") or "unknown"),
            str(regime or "unknown"),
        )
        groups[key].append(trade)

    report = {}
    for (strategy, regime), records in groups.items():
        metrics = calculate_metrics(records, 0.0)
        sample = metrics["trades"]
        report[f"{strategy}|{regime}"] = {
            **metrics,
            "strategy": strategy,
            "regime": regime,
            "minimum_trades": minimum_trades,
            "target_win_rate": target_win_rate,
            "reliable": sample >= minimum_trades,
            "validated": (
                sample >= minimum_trades
                and metrics["win_rate"] >= target_win_rate
                and metrics["expectancy"] > 0
            ),
        }
    return report
