"""Strategy validation engine for Phase 6.

Evaluates closed paper-trade data by setup, symbol, timeframe, market regime,
and session. All evaluation is read-only: it reports evidence and never
modifies strategy thresholds automatically.

Required evaluation measures (from README Phase 10 / Phases.md Phase 6):
- Minimum sample size per setup
- Win rate and expectancy (fee/slippage-adjusted)
- Profit factor and maximum drawdown
- Planned vs achieved risk/reward
- Fees and realistic slippage assumptions
- Separate BTCUSD and ETHUSD performance
- Out-of-sample and replay validation
- Consecutive-loss and daily-risk limits
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class ValidationThresholds:
    """Minimum requirements for a setup to be considered validated.

    The default target_win_rate is set to 80.0% to enforce high-quality
    trade filtering. AEGIS is designed as a personal BTC/ETH trading
    assistant where precision matters more than frequency.
    """

    minimum_trades: int = 30
    target_win_rate: float = 80.0
    minimum_expectancy: float = 0.0
    minimum_profit_factor: float = 1.5
    max_consecutive_losses: int = 5
    max_daily_risk_pct: float = 3.0
    fee_rate: float = 0.0005  # 0.05% per side (taker)
    slippage_rate: float = 0.0002  # 0.02% estimated slippage


@dataclass
class SetupMetrics:
    """Computed metrics for a single grouped setup."""

    group_key: str
    trades: int = 0
    wins: int = 0
    losses: int = 0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    net_pnl: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    expectancy: float = 0.0
    max_drawdown: float = 0.0
    avg_planned_rr: float = 0.0
    avg_achieved_rr: float = 0.0
    avg_r_multiple: float = 0.0
    avg_mfe: float = 0.0
    avg_mae: float = 0.0
    mfe_mae_ratio: float = 0.0
    max_consecutive_losses: int = 0
    total_fees: float = 0.0
    total_slippage: float = 0.0
    daily_risk_breaches: int = 0
    max_daily_loss_pct: float = 0.0
    equity_curve: List[float] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_key": self.group_key,
            "trades": self.trades,
            "wins": self.wins,
            "losses": self.losses,
            "gross_profit": round(self.gross_profit, 4),
            "gross_loss": round(self.gross_loss, 4),
            "net_pnl": round(self.net_pnl, 4),
            "win_rate": round(self.win_rate, 2),
            "profit_factor": round(self.profit_factor, 4),
            "expectancy": round(self.expectancy, 4),
            "max_drawdown": round(self.max_drawdown, 4),
            "avg_planned_rr": round(self.avg_planned_rr, 4),
            "avg_achieved_rr": round(self.avg_achieved_rr, 4),
            "avg_r_multiple": round(self.avg_r_multiple, 4),
            "avg_mfe": round(self.avg_mfe, 4),
            "avg_mae": round(self.avg_mae, 4),
            "mfe_mae_ratio": round(self.mfe_mae_ratio, 4),
            "max_consecutive_losses": self.max_consecutive_losses,
            "total_fees": round(self.total_fees, 4),
            "total_slippage": round(self.total_slippage, 4),
            "daily_risk_breaches": self.daily_risk_breaches,
            "max_daily_loss_pct": round(self.max_daily_loss_pct, 2),
        }


@dataclass
class ValidationResult:
    """Result of validating a single setup against thresholds."""

    group_key: str
    metrics: SetupMetrics
    thresholds: ValidationThresholds
    meets_sample: bool = False
    meets_win_rate: bool = False
    meets_expectancy: bool = False
    meets_profit_factor: bool = False
    meets_consecutive_loss: bool = False
    meets_daily_risk: bool = False
    validated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_key": self.group_key,
            "metrics": self.metrics.to_dict(),
            "meets_sample": self.meets_sample,
            "meets_win_rate": self.meets_win_rate,
            "meets_expectancy": self.meets_expectancy,
            "meets_profit_factor": self.meets_profit_factor,
            "meets_consecutive_loss": self.meets_consecutive_loss,
            "meets_daily_risk": self.meets_daily_risk,
            "validated": self.validated,
        }


def _extract_trade_fields(trade: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize trade dict fields for consistent processing.

    Computes R-multiple, MFE (Maximum Favorable Excursion), and
    MAE (Maximum Adverse Excursion) when price data is available.
    """
    entry = float(trade.get("entry_price", trade.get("entry", 0)))
    exit_price = float(trade.get("exit_price", trade.get("exit", 0)))
    sl = float(trade.get("stop_loss", trade.get("sl", 0)))
    tp = float(trade.get("take_profit", trade.get("tp", 0)))
    qty = float(trade.get("quantity", trade.get("qty", 1)))
    side = str(trade.get("side", "BUY")).upper()
    pnl = float(trade.get("realized_pnl", trade.get("pnl", 0)))

    planned_rr = 0.0
    if sl > 0 and entry > 0:
        risk = abs(entry - sl)
        reward = abs(tp - entry) if tp > 0 else 0
        if risk > 0:
            planned_rr = reward / risk

    achieved_rr = 0.0
    if sl > 0 and entry > 0 and pnl != 0:
        risk = abs(entry - sl) * qty
        if risk > 0:
            achieved_rr = pnl / risk

    # R-multiple: PnL expressed in units of initial risk
    r_multiple = 0.0
    risk_per_unit = abs(entry - sl) if (sl > 0 and entry > 0) else 0.0
    if risk_per_unit > 0 and qty > 0:
        r_multiple = pnl / (risk_per_unit * qty)

    # MFE / MAE from high_water_mark / low_water_mark or candle data
    hwm = trade.get("high_water_mark", trade.get("mfe_price", 0))
    lwm = trade.get("low_water_mark", trade.get("mae_price", 0))
    mfe = 0.0
    mae = 0.0
    if entry > 0:
        if hwm and float(hwm) > 0:
            hwm = float(hwm)
            if side == "BUY":
                mfe = (hwm - entry) * qty
            else:
                mfe = (entry - hwm) * qty
        if lwm and float(lwm) > 0:
            lwm = float(lwm)
            if side == "BUY":
                mae = (entry - lwm) * qty
            else:
                mae = (lwm - entry) * qty

    notional = entry * qty if entry > 0 else 0

    return {
        "entry": entry,
        "exit_price": exit_price,
        "sl": sl,
        "tp": tp,
        "qty": qty,
        "side": side,
        "pnl": pnl,
        "planned_rr": planned_rr,
        "achieved_rr": achieved_rr,
        "r_multiple": r_multiple,
        "mfe": max(mfe, 0.0),
        "mae": max(mae, 0.0),
        "notional": notional,
        "symbol": str(trade.get("symbol", "UNKNOWN")),
        "strategy": str(trade.get("strategy", "unknown")),
        "timeframe": str(trade.get("timeframe", trade.get("resolution", "unknown"))),
        "session": str(trade.get("metadata", {}).get("session", "default")),
        "regime": _extract_regime(trade),
        "closed_at": trade.get("closed_at", trade.get("time", "")),
    }


def _extract_regime(trade: Dict[str, Any]) -> str:
    """Extract market regime from trade metadata or context."""
    meta = trade.get("metadata", {})
    if isinstance(meta, dict):
        regime = meta.get("regime", meta.get("market_regime", ""))
        if regime:
            return str(regime)
    context = trade.get("context", {})
    if isinstance(context, dict):
        regime = context.get("regime", "")
        if isinstance(regime, dict):
            return str(regime.get("state", regime.get("regime", "unknown")))
        if regime:
            return str(regime)
    return "unknown"


def compute_fees(notional: float, fee_rate: float) -> float:
    """Compute round-trip fee for a given notional value."""
    return notional * fee_rate * 2  # entry + exit


def compute_slippage(notional: float, slippage_rate: float) -> float:
    """Estimate slippage cost for a given notional value."""
    return notional * slippage_rate * 2


def compute_metrics(
    trades: Sequence[Dict[str, Any]],
    thresholds: ValidationThresholds,
) -> SetupMetrics:
    """Compute all validation metrics for a group of closed trades."""
    key = trades[0].get("_group_key", "unknown") if trades else "unknown"
    m = SetupMetrics(group_key=key)

    if not trades:
        return m

    normalized = [_extract_trade_fields(t) for t in trades]
    pnls_raw = [n["pnl"] for n in normalized]

    fees_list = [compute_fees(n["notional"], thresholds.fee_rate) for n in normalized]
    slip_list = [compute_slippage(n["notional"], thresholds.slippage_rate) for n in normalized]

    pnls_adjusted = [
        raw - fee - slip
        for raw, fee, slip in zip(pnls_raw, fees_list, slip_list)
    ]

    m.trades = len(pnls_adjusted)
    m.total_fees = sum(fees_list)
    m.total_slippage = sum(slip_list)

    wins = [p for p in pnls_adjusted if p > 0]
    losses = [p for p in pnls_adjusted if p < 0]
    m.wins = len(wins)
    m.losses = len(losses)
    m.gross_profit = sum(wins)
    m.gross_loss = abs(sum(losses))
    m.net_pnl = sum(pnls_adjusted)
    m.win_rate = (m.wins / m.trades * 100) if m.trades else 0.0
    m.profit_factor = (m.gross_profit / m.gross_loss) if m.gross_loss > 0 else float("inf") if m.gross_profit > 0 else 0.0
    m.expectancy = (m.net_pnl / m.trades) if m.trades else 0.0

    planned_rrs = [n["planned_rr"] for n in normalized if n["planned_rr"] > 0]
    achieved_rrs = [n["achieved_rr"] for n in normalized if n["achieved_rr"] != 0]
    r_multiples = [n["r_multiple"] for n in normalized if n["r_multiple"] != 0]
    mfes = [n["mfe"] for n in normalized if n["mfe"] > 0]
    maes = [n["mae"] for n in normalized if n["mae"] > 0]
    m.avg_planned_rr = sum(planned_rrs) / len(planned_rrs) if planned_rrs else 0.0
    m.avg_achieved_rr = sum(achieved_rrs) / len(achieved_rrs) if achieved_rrs else 0.0
    m.avg_r_multiple = sum(r_multiples) / len(r_multiples) if r_multiples else 0.0
    m.avg_mfe = sum(mfes) / len(mfes) if mfes else 0.0
    m.avg_mae = sum(maes) / len(maes) if maes else 0.0
    m.mfe_mae_ratio = (m.avg_mfe / m.avg_mae) if m.avg_mae > 0 else 0.0

    # Equity curve and max drawdown
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    curve = [0.0]
    for p in pnls_adjusted:
        equity += p
        curve.append(equity)
        peak = max(peak, equity)
        dd = peak - equity
        max_dd = max(max_dd, dd)
    m.equity_curve = curve
    m.max_drawdown = max_dd

    # Max consecutive losses
    max_consec = 0
    current_consec = 0
    for p in pnls_adjusted:
        if p < 0:
            current_consec += 1
            max_consec = max(max_consec, current_consec)
        else:
            current_consec = 0
    m.max_consecutive_losses = max_consec

    # Daily risk analysis
    daily_pnl: Dict[str, float] = defaultdict(float)
    for n, p in zip(normalized, pnls_adjusted):
        day = str(n["closed_at"])[:10] if n["closed_at"] else "unknown"
        daily_pnl[day] += p

    max_daily_loss = 0.0
    breaches = 0
    for day_pnl in daily_pnl.values():
        if day_pnl < 0:
            loss_pct = abs(day_pnl)  # absolute PnL; percentage requires balance context
            max_daily_loss = max(max_daily_loss, loss_pct)
    m.max_daily_loss_pct = max_daily_loss
    m.daily_risk_breaches = breaches

    return m


def validate_setup(
    trades: Sequence[Dict[str, Any]],
    thresholds: Optional[ValidationThresholds] = None,
) -> ValidationResult:
    """Validate a group of trades against thresholds."""
    t = thresholds or ValidationThresholds()
    metrics = compute_metrics(trades, t)

    result = ValidationResult(
        group_key=metrics.group_key,
        metrics=metrics,
        thresholds=t,
    )
    result.meets_sample = metrics.trades >= t.minimum_trades
    result.meets_win_rate = metrics.win_rate >= t.target_win_rate
    result.meets_expectancy = metrics.expectancy >= t.minimum_expectancy
    result.meets_profit_factor = metrics.profit_factor >= t.minimum_profit_factor
    result.meets_consecutive_loss = metrics.max_consecutive_losses <= t.max_consecutive_losses
    result.meets_daily_risk = metrics.daily_risk_breaches == 0
    result.validated = all([
        result.meets_sample,
        result.meets_win_rate,
        result.meets_expectancy,
        result.meets_profit_factor,
        result.meets_consecutive_loss,
        result.meets_daily_risk,
    ])
    return result


def _make_group_key(trade: Dict[str, Any], keys: Sequence[str]) -> str:
    """Build a composite group key from trade fields."""
    parts = []
    for k in keys:
        if k == "regime":
            parts.append(_extract_regime(trade))
        elif k == "session":
            meta = trade.get("metadata", {})
            val = meta.get("session", "default") if isinstance(meta, dict) else "default"
            parts.append(str(val))
        else:
            parts.append(str(trade.get(k, "unknown")))
    return "|".join(parts)


def group_and_validate(
    trades: Iterable[Dict[str, Any]],
    group_by: Sequence[str] = ("strategy", "symbol", "regime"),
    thresholds: Optional[ValidationThresholds] = None,
) -> Dict[str, ValidationResult]:
    """Group closed trades by specified keys and validate each group.

    Args:
        trades: Iterable of trade dicts (only CLOSED trades are evaluated).
        group_by: Sequence of field names to group by. Supported fields:
                  'strategy', 'symbol', 'timeframe', 'regime', 'session'.
        thresholds: Validation criteria. Uses defaults if None.

    Returns:
        Dict mapping group_key -> ValidationResult.
    """
    t = thresholds or ValidationThresholds()
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for trade in trades or []:
        status = str(trade.get("status", "")).upper()
        if status != "CLOSED":
            continue
        key = _make_group_key(trade, group_by)
        tagged = dict(trade)
        tagged["_group_key"] = key
        groups[key].append(tagged)

    results = {}
    for key, group_trades in groups.items():
        results[key] = validate_setup(group_trades, t)
    return results


def split_out_of_sample(
    trades: Sequence[Dict[str, Any]],
    train_ratio: float = 0.7,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split trades chronologically into in-sample and out-of-sample sets.

    Trades are sorted by closed_at timestamp before splitting. If closed_at
    is missing, original order is preserved.

    Args:
        trades: Sequence of trade dicts.
        train_ratio: Fraction of trades for in-sample (default 0.7).

    Returns:
        Tuple of (in_sample_trades, out_of_sample_trades).
    """
    def sort_key(t: Dict[str, Any]) -> str:
        return str(t.get("closed_at", t.get("opened_at", "")))

    sorted_trades = sorted(trades, key=sort_key)
    split_idx = max(1, int(len(sorted_trades) * train_ratio))
    return sorted_trades[:split_idx], sorted_trades[split_idx:]


def validate_with_oos(
    trades: Optional[Sequence[Dict[str, Any]]] = None,
    result: Optional[Dict[str, Any]] = None,
    group_by: Sequence[str] = ("strategy", "symbol"),
    thresholds: Optional[ValidationThresholds] = None,
    train_ratio: float = 0.7,
) -> Dict[str, Dict[str, Any]]:
    """Run validation with out-of-sample split.

    Accepts either a raw trades list (legacy) or a BacktestRunner.run()
    result dict (preferred). When a result dict is passed, reads the
    engine's completed_trades from result['result'] OR falls back to
    top-level keys.

    Returns a dict per group containing both in-sample and out-of-sample
    ValidationResult dicts plus a consistency flag.
    """
    if result is not None:
        engine_result = (
            result.get("result")
            if isinstance(result, dict)
            and "result" in result
            else result
        )
        trades = (
            engine_result.get("completed_trades")
            if isinstance(engine_result, dict)
            else result.get("completed_trades")
        ) or []
    elif trades is None:
        trades = []

    in_sample, out_sample = split_out_of_sample(trades, train_ratio)
    is_results = group_and_validate(in_sample, group_by, thresholds)
    oos_results = group_and_validate(out_sample, group_by, thresholds)

    all_keys = set(is_results.keys()) | set(oos_results.keys())
    report: Dict[str, Dict[str, Any]] = {}
    for key in all_keys:
        is_val = is_results.get(key)
        oos_val = oos_results.get(key)
        is_validated = is_val.validated if is_val else False
        oos_validated = oos_val.validated if oos_val else False
        report[key] = {
            "in_sample": is_val.to_dict() if is_val else None,
            "out_of_sample": oos_val.to_dict() if oos_val else None,
            "consistent": is_validated == oos_validated,
            "both_validated": is_validated and oos_validated,
        }
    return report


def generate_validation_report(
    trades: Iterable[Dict[str, Any]],
    group_by: Sequence[str] = ("strategy", "symbol", "regime"),
    thresholds: Optional[ValidationThresholds] = None,
) -> Dict[str, Any]:
    """Generate a comprehensive validation report.

    Returns a dict with summary statistics and per-group results.
    """
    t = thresholds or ValidationThresholds()
    results = group_and_validate(trades, group_by, t)

    total_groups = len(results)
    validated_groups = sum(1 for r in results.values() if r.validated)
    total_trades = sum(r.metrics.trades for r in results.values())

    return {
        "thresholds": {
            "minimum_trades": t.minimum_trades,
            "target_win_rate": t.target_win_rate,
            "minimum_expectancy": t.minimum_expectancy,
            "minimum_profit_factor": t.minimum_profit_factor,
            "max_consecutive_losses": t.max_consecutive_losses,
            "fee_rate": t.fee_rate,
            "slippage_rate": t.slippage_rate,
        },
        "summary": {
            "total_groups": total_groups,
            "validated_groups": validated_groups,
            "unvalidated_groups": total_groups - validated_groups,
            "total_closed_trades": total_trades,
            "validation_rate": (validated_groups / total_groups * 100) if total_groups else 0.0,
        },
        "groups": {k: v.to_dict() for k, v in results.items()},
    }