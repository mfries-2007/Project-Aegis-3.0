"""
Anchored walk-forward windowing and stability reporting (Phase 9/10).

Implements the user's TDD contract (see tests/test_walk_forward.py):

- `generate_windows(total, train, test, step)` slices a candle count
  into anchored train/test windows; each test slice lies strictly after
  its train slice, and windows advance by `step` (default = test size).
- `WindowResult` / `WalkForwardReport` aggregate per-window strategy
  statistics and expose win-rate trajectories, stability (coefficient of
  variation of per-window win rates), and text summaries.
- `validate_minimum_samples` gates a strategy on per-window trade counts
  and profitability across windows.

Fold-based chronological evaluation of completed trades lives in
`backtesting/fold_walk_forward.py`; both feed Phase 9 evidence.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


def generate_windows(
    total: int,
    train_size: int,
    test_size: int,
    step_size: Optional[int] = None,
) -> List[Tuple[int, int, int, int]]:
    """
    Anchored-window walk-forward slices.

    Returns (train_start, train_end, test_start, test_end) tuples.
    Raises ValueError for non-positive train_size or non-positive
    test/step sizes. Returns [] when even one window cannot fit.
    """
    if train_size <= 0:
        raise ValueError("train_size must be positive")
    if test_size <= 0:
        raise ValueError("test_size must be positive")
    if step_size is None:
        step_size = test_size
    if step_size <= 0:
        raise ValueError("step_size must be positive")

    windows = []
    start = 0
    while True:
        train_start = start
        train_end = train_start + train_size
        test_start = train_end
        test_end = test_start + test_size
        if test_end > total:
            break
        windows.append((train_start, train_end, test_start, test_end))
        start += step_size
    return windows


@dataclass
class WindowResult:
    """One walk-forward window's per-strategy statistics."""

    window_index: int
    train_start: int
    train_end: int
    test_start: int
    test_end: int
    train_candles: int
    test_candles: int
    strategies: Dict[str, Dict[str, float]] = field(default_factory=dict)


@dataclass
class WalkForwardReport:
    """Aggregated anchored walk-forward results for one backtest run."""

    symbol: str
    mode: str
    total_candles: int
    train_size: int
    test_size: int
    step_size: int
    windows: List[WindowResult] = field(default_factory=list)

    @property
    def num_windows(self) -> int:
        return len(self.windows)

    def strategy_win_rates(self) -> Dict[str, List[float]]:
        """Per-window win rate (0..1) per strategy, window order."""
        rates: Dict[str, List[float]] = {}
        for window in self.windows:
            for name, stats in window.strategies.items():
                trades = float(stats.get("total_trades") or 0)
                wins = float(stats.get("wins") or 0)
                rate = wins / trades if trades else 0.0
                rates.setdefault(name, []).append(rate)
        return rates

    def strategy_stability(self) -> Dict[str, float]:
        """
        Coefficient of variation of each strategy's per-window win rate
        (population std / mean). Lower is more stable.

        Strategies measured in fewer than two windows report 0.0 (no
        dispersion observable). A zero mean win rate reports inf:
        nothing was won in any window, which is maximally unstable.
        """
        stability: Dict[str, float] = {}
        for name, rates in self.strategy_win_rates().items():
            if len(rates) < 2:
                stability[name] = 0.0
                continue
            mean = sum(rates) / len(rates)
            if mean <= 0:
                stability[name] = float("inf")
                continue
            variance = sum((r - mean) ** 2 for r in rates) / len(rates)
            stability[name] = (variance ** 0.5) / mean
        return stability

    def summary(self) -> str:
        lines = [
            f"Walk-forward: {self.symbol} | {self.mode} | "
            f"{self.total_candles} candles, "
            f"train {self.train_size}, test {self.test_size}, "
            f"step {self.step_size}",
            f"windows: {self.num_windows}",
        ]
        rates = self.strategy_win_rates()
        for name in sorted(rates):
            percents = ", ".join(f"{r:.1%}" for r in rates[name])
            lines.append(f"  {name}: win rates [{percents}]")
        return "\n".join(lines)


def validate_minimum_samples(
    report: WalkForwardReport,
    min_trades_per_window: int = 30,
) -> Dict[str, bool]:
    """
    Gate per strategy: every measured window must carry at least
    `min_trades_per_window` trades AND a positive net PnL. A strategy
    with no measured windows fails the gate.
    """
    totals: Dict[str, List[Dict[str, float]]] = {}
    for window in report.windows:
        for name, stats in window.strategies.items():
            totals.setdefault(name, []).append(stats)

    verdict = {}
    for name, entries in totals.items():
        enough = all(
            float(stats.get("total_trades") or 0) >= min_trades_per_window
            for stats in entries
        )
        profitable = all(
            float(stats.get("net_pnl") or 0) > 0 for stats in entries
        )
        verdict[name] = bool(enough and profitable)
    return verdict
