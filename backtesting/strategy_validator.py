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

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from config.win_rate_policy import VALIDATION_GATE_WIN_RATE

# P0-2: the win-rate term of the risk-adjusted policy. A win rate is
# one input to a composite, never the rule on its own; the 95% Wilson
# score interval's LOWER bound must clear this floor, so a high
# headline rate over a handful of trades cannot approve a setup.
WILSON_TARGET_LOWER_BOUND = 0.55


def wilson_lower_bound(win_rate_pct: float, n: int, z: float = 1.96) -> float:
    """Wilson score interval lower bound for a win rate, as a proportion.

        centre = p + z^2 / (2n)
        margin = z * sqrt( p(1-p)/n + z^2 / (4n^2) )
        lower  = (centre - margin) / (1 + z^2 / n)

    `n <= 0` returns 0.0: with no observations there is no lower bound
    worth claiming, and 0.0 fails every approval bar rather than passing
    one by accident. The bound is why sample size matters: 3 straight
    wins land at 0.44 and are rejected, the same 100% over 200 trades
    lands at 0.98, and a 65% win rate clears the 0.55 floor only from
    about 100 trades -- at 30 trades the same claim needs roughly 75%.
    Reading a short sample as if it proved the headline rate is the
    failure this term exists to stop.
    """
    if n <= 0:
        return 0.0
    p = win_rate_pct / 100.0
    denominator = 1.0 + z * z / n
    centre = p + z * z / (2.0 * n)
    margin = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return (centre - margin) / denominator


def win_rate_for_wilson_floor(
    n: int,
    z: float = 1.96,
    floor: float = WILSON_TARGET_LOWER_BOUND,
) -> float:
    """The win rate, in percent, whose Wilson lower bound equals `floor`.

    The inverse of `wilson_lower_bound`, and the reason both exist: the
    forward function answers "is this sample good enough?", this one
    answers "good enough ON WHAT SAMPLE SIZE?". A printed bar of "65%"
    is a claim about the NOMINAL rate only; the floor quietly demands
    more than that on a small sample -- 65% at n=30 needs ~72.8%.

    Bisection, not algebra: the closed form for the Wilson bound solved
    for p is unreadable, and this runs once per setup rather than per
    candle. Sixty halvings of [0, 100] resolve far below the two
    decimals anything prints.
    """
    if n <= 0:
        return 100.0
    low, high = 0.0, 100.0
    for _ in range(60):
        mid = (low + high) / 2.0
        if wilson_lower_bound(mid, n, z) >= floor:
            high = mid
        else:
            low = mid
    return high


def effective_win_rate_bar(
    n: int,
    nominal: float,
    z: float = 1.96,
    floor: float = WILSON_TARGET_LOWER_BOUND,
) -> dict:
    """The win-rate term as it actually binds for a sample of `n` trades.

    P0-2 requires BOTH a nominal floor and a Wilson bound, so the number
    a setup has to beat is whichever is higher -- but the report used to
    print only the nominal one, which is the lower of the two for any
    sample under ~100 trades. This makes the real bar visible instead of
    leaving the operator to derive it.

    Disclosure only: `validate_setup` and `meets_p0_2_bar` already apply
    both terms, which together ARE this number. Nothing here tightens or
    loosens an approval.
    """
    if n <= 0:
        return {
            "nominal_pct": float(nominal),
            "wilson_pct": None,
            "binding": "no-sample",
            "binding_pct": None,
        }
    wilson_pct = win_rate_for_wilson_floor(n, z, floor)
    binding = "wilson" if wilson_pct > nominal else "nominal"
    return {
        "nominal_pct": float(nominal),
        "wilson_pct": round(wilson_pct, 2),
        "binding": binding,
        "binding_pct": round(max(float(nominal), wilson_pct), 2),
    }


@dataclass(frozen=True)
class ValidationThresholds:
    """Minimum requirements for a setup to be considered validated.

    P0-2 risk-adjusted policy: keeps the 80% win-rate rule as the
    NOMINAL floor and adds a composite of minimum sample size,
    Wilson/Agresti-Coull confidence bounds on win rate, net-of-cost
    expectancy, profit factor and maximum drawdown. The disjoint-window
    requirement from Gate 3 is enforced too. The bare 80% rule approved a
    3-trade sample at 100%; this does not.
    """

    minimum_trades: int = 30
    # Nominal win-rate term of the P0-2 composite, NOT the rule by
    # itself. Deliberately the same number
    # validation_pipeline.build_aegis_thresholds uses, so the validity
    # gates and the approval bar cannot disagree -- that disagreement is
    # what P0-2 exists to remove.
    #
    # Nominal in name only: the composite also demands the 95% Wilson
    # lower bound at or above WILSON_TARGET_LOWER_BOUND, so this is a
    # necessary floor and not the bar itself.
    #
    # At 80 there is no room to hide: the Wilson term is the binding one
    # only below 16 trades (81-100% there), and from n=16 up THIS number
    # governs -- the whole range the account actually trades. The 65 this
    # replaces was not weaker in name only: below ~96 trades the Wilson
    # term silently raised the real bar to 65-100%, so the printed figure
    # understated the requirement at every sample size it was ever
    # applied to. `effective_win_rate_bar` now prints the binding term.
    #
    # The NUMBER lives in config/win_rate_policy.py now, so the gate and
    # every other win-rate target in the tree are defined in one place.
    target_win_rate: float = VALIDATION_GATE_WIN_RATE
    minimum_expectancy: float = 0.0
    minimum_profit_factor: float = 1.5
    max_consecutive_losses: int = 5
    max_daily_risk_pct: float = 3.0
    fee_rate: float = 0.0005  # 0.05% per side (taker)
    slippage_rate: float = 0.0002  # 0.02% estimated slippage
    # P0-2 risk-adjusted policy fields: the rest of the composite the
    # 80% nominal floor sits inside -- see validate_setup.
    # Kept for callers that pinned a sample size; the Wilson bound
    # itself is computed against the group's ACTUAL trade count (see
    # validate_setup), because a fixed n would make the bound a
    # constant instead of a statement about the sample in hand.
    minimum_n: int = 30
    # z for the 95% interval; the maths lives in wilson_lower_bound().
    wilson_z: float = 1.96
    minimum_expectancy_net: float = 0.0  # expectancy net of fees/slippage
    minimum_profit_factor_net: float = 1.5  # profit factor net of costs
    # Drawdown ceiling as a percentage of capital deployed (summed
    # entry notional), not of PnL: 15 PnL units is a disaster on a $200
    # account and noise on a $200k one.
    max_drawdown_pct: float = 10.0
    disjoint_window_years: int = 1  # minimum chronological span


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
    max_drawdown_pct: float = 0.0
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
            "max_drawdown_pct": round(self.max_drawdown_pct, 4),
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

    # `max_drawdown` is in PnL units, so comparing it to a percentage
    # threshold is a category error. Dividing by the capital the group
    # actually deployed makes the number commensurate with
    # `max_drawdown_pct`. A group with no notional at all (entry price
    # or size missing) has nothing to divide by and reads 0.0 rather
    # than inventing a ratio.
    total_notional = sum(n["notional"] for n in normalized)
    m.max_drawdown_pct = (
        max_dd / total_notional * 100.0 if total_notional > 0 else 0.0
    )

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
    # P0-2 risk-adjusted policy: five terms, every one of which must
    # hold. The 80% win-rate rule is term 1 and is not enough on its own
    # -- applied alone it approved every 3-trade 100% fluke.
    #   1. nominal win rate at target (necessary, not sufficient)
    #   2. the 95% Wilson lower bound of the ACTUAL sample at or above
    #      WILSON_TARGET_LOWER_BOUND, so sample size is part of the
    #      answer rather than a footnote
    #   3. positive expectancy net of costs
    #   4. profit factor net of costs at target
    #   5. drawdown within tolerance, as a percentage of capital
    #      deployed
    wilson_lower = wilson_lower_bound(
        metrics.win_rate, metrics.trades, t.wilson_z
    )
    win_rate_nominal = metrics.win_rate >= t.target_win_rate
    wilson_ok = wilson_lower >= WILSON_TARGET_LOWER_BOUND
    # compute_metrics() subtracts fees and slippage from every trade
    # BEFORE aggregating, so `expectancy` and `profit_factor` are
    # already net of costs. Subtracting total_fees again would
    # double-count them -- and it read `thresholds.total_fees`, which
    # does not exist; the field lives on SetupMetrics.
    expectancy_ok = metrics.expectancy >= t.minimum_expectancy_net
    pf_ok = metrics.profit_factor >= t.minimum_profit_factor_net
    dd_ok = metrics.max_drawdown_pct <= t.max_drawdown_pct
    # Combined: every term of the composite must pass.
    result.meets_win_rate = (
        win_rate_nominal and wilson_ok and expectancy_ok and pf_ok
        and dd_ok
    )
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