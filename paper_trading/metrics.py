"""Performance calculations for closed paper trades."""

from collections import defaultdict
from typing import Dict, Iterable

from config.win_rate_policy import LEGACY_METRICS_WIN_RATE


def calculate_metrics(trades: Iterable[Dict], initial_balance: float) -> Dict[str, float]:
    closed = [trade for trade in trades if trade.get("status") == "CLOSED"]
    pnls = [float(trade.get("realized_pnl", 0.0)) for trade in closed]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    equity = float(initial_balance)
    peak = equity
    max_drawdown = 0.0
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    equity_curve = [float(initial_balance)]
    for pnl in pnls:
        equity_curve.append(equity_curve[-1] + pnl)
    return {
        "trades": len(pnls),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": (len(wins) / len(pnls) * 100) if pnls else 0.0,
        "profit_factor": (gross_profit / gross_loss) if gross_loss else 0.0,
        "net_pnl": sum(pnls),
        "expectancy": (sum(pnls) / len(pnls)) if pnls else 0.0,
        "max_drawdown": max_drawdown,
        "ending_balance": equity,
        "equity_curve": equity_curve,
    }


def group_by_session(trades: Iterable[Dict]) -> Dict[str, Dict[str, float]]:
    """Return the same performance measures grouped by explicit session."""
    grouped = defaultdict(list)
    for trade in trades:
        if trade.get("status") == "CLOSED":
            session = trade.get("metadata", {}).get("session", "default")
            grouped[session].append(trade)
    return {
        session: calculate_metrics(records, 0.0)
        for session, records in grouped.items()
    }


def group_by(trades: Iterable[Dict], key: str) -> Dict[str, Dict[str, float]]:
    groups = defaultdict(list)
    for trade in trades:
        if trade.get("status") == "CLOSED":
            groups[str(trade.get(key) or "unknown")].append(trade)
    return {name: calculate_metrics(records, 0.0) for name, records in groups.items()}


def validation_status(
    trades: Iterable[Dict],
    # The historical default, named in config/win_rate_policy.py rather
    # than silently raised: callers pass it explicitly.
    target_win_rate: float = LEGACY_METRICS_WIN_RATE,
    minimum_trades: int = 30,
) -> Dict[str, object]:
    """Report whether a sample is large enough and meets its target."""
    metrics = calculate_metrics(trades, 0.0)
    enough_data = metrics["trades"] >= minimum_trades
    return {
        "target_win_rate": target_win_rate,
        "minimum_trades": minimum_trades,
        "sample_size": metrics["trades"],
        "win_rate": metrics["win_rate"],
        "meets_target": enough_data and metrics["win_rate"] >= target_win_rate,
        "reliable": enough_data,
    }
