"""Research-only XRP trend-conditioned pullback/reclaim experiment.

One frozen exploratory hypothesis. It is intentionally isolated from the
live and paper strategy rosters and must not be treated as validated edge.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from backtesting.cost_model import CostModel, TAKER
from backtesting.dataset_manifest import build_dataset_manifest
from config.instruments import lot_size, normalize_price, tick_size
from core.code_fingerprint import code_fingerprint
from tools.xrp_swing_breakout_research import (
    aggregate_complete_utc_days,
    chronological_entry_cohorts,
    wilson_interval,
    wilder_atr,
)

SYMBOL = "XRPUSD"
MODE = "SWING"
INPUT_RESOLUTION = "1h"
TREND_SMA_DAYS = 100
TREND_SLOPE_DAYS = 20
PULLBACK_EMA_DAYS = 20
ATR_DAYS = 20
STOP_ATR_MULTIPLE = 1.0
TARGET_R_MULTIPLE = 2.0
MAX_HOLDING_SESSIONS = 10
RISK_FRACTION = 0.005
MAX_NOTIONAL_MULTIPLE = 1.0
SLIPPAGE_BPS_PER_SIDE = 5.0
MIN_TRADES_FOR_READINESS = 100


def simple_moving_average(values, period):
    if period <= 0:
        raise ValueError("SMA period must be positive")
    result = [None] * len(values)
    for index in range(period - 1, len(values)):
        window = values[index - period + 1:index + 1]
        result[index] = sum(window) / period
    return result


def exponential_moving_average(values, period):
    if period <= 0:
        raise ValueError("EMA period must be positive")
    result = [None] * len(values)
    if len(values) < period:
        return result
    result[period - 1] = sum(values[:period]) / period
    alpha = 2.0 / (period + 1.0)
    for index in range(period, len(values)):
        result[index] = alpha * values[index] + (1.0 - alpha) * result[index - 1]
    return result


def signal_for_index(bars, index, trend_sma, pullback_ema, atrs):
    """Return (side, ATR) from the signal-day close, or None."""
    if index < TREND_SMA_DAYS - 1 + TREND_SLOPE_DAYS:
        return None
    if trend_sma[index] is None or trend_sma[index - TREND_SLOPE_DAYS] is None:
        return None
    if pullback_ema[index] is None or atrs[index] is None or atrs[index] <= 0:
        return None
    bar = bars[index]
    close, open_price = float(bar["close"]), float(bar["open"])
    ema = float(pullback_ema[index])
    long_regime = close > trend_sma[index] and trend_sma[index] > trend_sma[index - TREND_SLOPE_DAYS]
    short_regime = close < trend_sma[index] and trend_sma[index] < trend_sma[index - TREND_SLOPE_DAYS]
    if long_regime and float(bar["low"]) <= ema and close > ema and close > open_price:
        return "BUY", float(atrs[index])
    if short_regime and float(bar["high"]) >= ema and close < ema and close < open_price:
        return "SELL", float(atrs[index])
    return None


def _adverse_fill(raw_price, side, is_entry, slip):
    sign = 1.0 if side == "BUY" else -1.0
    direction = sign if is_entry else -sign
    return float(raw_price) * (1.0 + direction * slip)


def simulate(daily, cost_model=None, starting_balance=1000.0,
             slippage_bps_per_side=SLIPPAGE_BPS_PER_SIDE):
    bars = list(daily or [])
    minimum_bars = TREND_SMA_DAYS + TREND_SLOPE_DAYS + 2
    if len(bars) < minimum_bars:
        raise ValueError(f"need at least {minimum_bars} complete daily bars")
    if starting_balance <= 0 or slippage_bps_per_side < 0:
        raise ValueError("starting balance must be positive and slippage non-negative")
    for previous, current in zip(bars, bars[1:]):
        if int(current["time"]) - int(previous["time"]) != 86400:
            raise ValueError("daily bars must be consecutive complete UTC days")
    model = cost_model or CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol=SYMBOL, mode=MODE)
    closes = [float(bar["close"]) for bar in bars]
    trend_sma = simple_moving_average(closes, TREND_SMA_DAYS)
    pullback_ema = exponential_moving_average(closes, PULLBACK_EMA_DAYS)
    atrs = wilder_atr(bars, ATR_DAYS)
    slip = slippage_bps_per_side / 10000.0
    unit = float(lot_size(SYMBOL))
    cash = float(starting_balance)
    position = None
    pending_entry = None
    pending_time_exit = False
    trades = []
    equity_peak = cash
    max_drawdown = 0.0
    skipped_below_minimum_lot = 0

    def mark_equity(mark_price, adverse_price):
        nonlocal equity_peak, max_drawdown
        equity = cash
        adverse_equity = cash
        if position:
            sign = 1.0 if position["side"] == "BUY" else -1.0
            entry_cost = position["entry_fee"]
            equity += sign * (float(mark_price) - position["entry_fill"]) * position["quantity"] - entry_cost
            adverse_equity += sign * (float(adverse_price) - position["entry_fill"]) * position["quantity"] - entry_cost
        equity_peak = max(equity_peak, equity)
        max_drawdown = max(max_drawdown, equity_peak - min(equity, adverse_equity))

    def close_position(raw_exit, exit_time, reason):
        nonlocal cash, position, pending_time_exit
        side = position["side"]
        exit_fill = _adverse_fill(raw_exit, side, False, slip)
        exit_slippage = abs(exit_fill - float(raw_exit)) * position["quantity"]
        exit_fee = model.exit_fee(SYMBOL, exit_fill, position["quantity"])
        sign = 1.0 if side == "BUY" else -1.0
        gross = sign * (float(raw_exit) - position["raw_entry"]) * position["quantity"]
        fees = position["entry_fee"] + exit_fee
        slippage = position["entry_slippage"] + exit_slippage
        net = gross - fees - slippage
        before = cash
        cash += net
        trades.append({
            "side": side,
            "opened_at": position["opened_at"],
            "closed_at": int(exit_time),
            "raw_entry": position["raw_entry"],
            "entry_fill": position["entry_fill"],
            "raw_exit": float(raw_exit),
            "exit_fill": exit_fill,
            "stop": position["stop"],
            "target": position["target"],
            "quantity_xrp": position["quantity"],
            "notional_at_entry": position["entry_fill"] * position["quantity"],
            "gross_pnl_before_costs": gross,
            "fees": fees,
            "assumed_slippage_cost": slippage,
            "net_pnl": net,
            "initial_risk_usd": position["risk_amount"],
            "net_r": net / position["risk_amount"] if position["risk_amount"] else None,
            "holding_days": (int(exit_time) - position["opened_at"]) / 86400.0,
            "exit_reason": reason,
            "equity_before": before,
            "equity_after": cash,
        })
        position = None
        pending_time_exit = False

    for index, bar in enumerate(bars):
        day_open = float(bar["open"])
        exited_today = False

        if position:
            side = position["side"]
            if side == "BUY":
                stop_gapped = day_open <= position["stop"]
                target_gapped = day_open >= position["target"]
            else:
                stop_gapped = day_open >= position["stop"]
                target_gapped = day_open <= position["target"]
            if stop_gapped:
                close_position(day_open, int(bar["time"]), "STOP_GAP")
                exited_today = True
            elif target_gapped:
                close_position(day_open, int(bar["time"]), "TARGET_GAP")
                exited_today = True
            elif pending_time_exit:
                close_position(day_open, int(bar["time"]), "TIME_EXIT")
                exited_today = True

        if pending_entry is not None and position is None:
            side, signal_atr = pending_entry
            pending_entry = None
            raw_entry = day_open
            entry_fill = _adverse_fill(raw_entry, side, True, slip)
            stop_distance = STOP_ATR_MULTIPLE * signal_atr
            sign = 1.0 if side == "BUY" else -1.0
            stop_price = normalize_price(SYMBOL, entry_fill - sign * stop_distance)
            target_price = normalize_price(
                SYMBOL, entry_fill + sign * TARGET_R_MULTIPLE * stop_distance
            )
            actual_risk_distance = abs(entry_fill - stop_price)
            risk_budget = cash * RISK_FRACTION
            risk_qty = risk_budget / actual_risk_distance if actual_risk_distance > 0 else 0.0
            notional_qty = cash * MAX_NOTIONAL_MULTIPLE / entry_fill
            quantity = math.floor(min(risk_qty, notional_qty) / unit) * unit
            if quantity < unit:
                skipped_below_minimum_lot += 1
                exited_today = True
            else:
                sign = 1.0 if side == "BUY" else -1.0
                entry_fee = model.entry_fee(SYMBOL, entry_fill, quantity, int(bar["time"]), mode=MODE)
                entry_slippage = abs(entry_fill - raw_entry) * quantity
                position = {
                    "side": side,
                    "opened_at": int(bar["time"]),
                    "opened_index": index,
                    "raw_entry": raw_entry,
                    "entry_fill": entry_fill,
                    "entry_fee": entry_fee,
                    "entry_slippage": entry_slippage,
                    "quantity": quantity,
                    "stop": stop_price,
                    "target": target_price,
                    "risk_amount": actual_risk_distance * quantity,
                }

        if position:
            side = position["side"]
            open_stop_hit = day_open <= position["stop"] if side == "BUY" else day_open >= position["stop"]
            open_target_hit = day_open >= position["target"] if side == "BUY" else day_open <= position["target"]
            low, high = float(bar["low"]), float(bar["high"])
            stop_hit = low <= position["stop"] if side == "BUY" else high >= position["stop"]
            target_hit = high >= position["target"] if side == "BUY" else low <= position["target"]
            if open_stop_hit:
                close_position(day_open, int(bar["time"]), "STOP_GAP")
                exited_today = True
            elif open_target_hit:
                close_position(day_open, int(bar["time"]), "TARGET_GAP")
                exited_today = True
            elif stop_hit:
                close_position(position["stop"], int(bar["time"]), "STOP")
                exited_today = True
            elif target_hit:
                close_position(position["target"], int(bar["time"]), "TARGET")
                exited_today = True

        if position:
            adverse = float(bar["low"]) if position["side"] == "BUY" else float(bar["high"])
            mark_equity(float(bar["close"]), adverse)
            if index - position["opened_index"] + 1 >= MAX_HOLDING_SESSIONS:
                pending_time_exit = True
        elif index < len(bars) - 1 and not exited_today:
            signal = signal_for_index(bars, index, trend_sma, pullback_ema, atrs)
            if signal is not None:
                pending_entry = signal
        if position is None:
            equity_peak = max(equity_peak, cash)
            max_drawdown = max(max_drawdown, equity_peak - cash)

    if position:
        last = bars[-1]
        close_position(float(last["close"]), int(last["time"]) + 86400, "END_OF_DATA")

    wins = sum(trade["net_pnl"] > 0 for trade in trades)
    net_values = [trade["net_pnl"] for trade in trades]
    net_r = [trade["net_r"] for trade in trades if trade["net_r"] is not None]
    profit = sum(value for value in net_values if value > 0)
    loss = abs(sum(value for value in net_values if value < 0))
    profit_factor = profit / loss if loss else (math.inf if profit else None)
    period_days = max(1.0, (int(bars[-1]["time"]) - int(bars[0]["time"])) / 86400.0)
    return {
        "symbol": SYMBOL,
        "mode": MODE,
        "daily_bars": len(bars),
        "period_start_utc": datetime.fromtimestamp(int(bars[0]["time"]), timezone.utc).isoformat(),
        "period_end_utc": datetime.fromtimestamp(int(bars[-1]["time"]), timezone.utc).isoformat(),
        "starting_balance": starting_balance,
        "ending_balance": cash,
        "net_pnl": cash - starting_balance,
        "return_percent": 100.0 * (cash / starting_balance - 1.0),
        "trade_count": len(trades),
        "win_rate_percent": 100.0 * wins / len(trades) if trades else None,
        "win_rate_wilson_95": wilson_interval(wins, len(trades)),
        "mean_net_r": sum(net_r) / len(net_r) if net_r else None,
        "profit_factor_on_net_trades": profit_factor,
        "max_drawdown_usd_daily_mark": max_drawdown,
        "trades_per_year": len(trades) * 365.25 / period_days,
        "chronological_entry_cohorts": chronological_entry_cohorts(bars, trades),
        "skipped_due_to_minimum_lot": skipped_below_minimum_lot,
        "fees_total": sum(trade["fees"] for trade in trades),
        "assumed_slippage_total": sum(trade["assumed_slippage_cost"] for trade in trades),
        "funding_status": "EXCLUDED: no verified timestamp-aligned historical XRP funding series",
        "trades": trades,
        "minimum_trades_for_readiness": MIN_TRADES_FOR_READINESS,
        "verdict": "INCONCLUSIVE" if len(trades) < MIN_TRADES_FOR_READINESS else "REQUIRES INDEPENDENT OOS REVIEW",
    }


def _buy_and_hold(daily, model, starting_balance):
    first, last = daily[0], daily[-1]
    entry = _adverse_fill(float(first["open"]), "BUY", True, SLIPPAGE_BPS_PER_SIDE / 10000.0)
    quantity = math.floor(starting_balance / entry / float(lot_size(SYMBOL))) * float(lot_size(SYMBOL))
    if quantity <= 0:
        return {"quantity_xrp": 0, "net_pnl": None}
    exit_price = _adverse_fill(float(last["close"]), "BUY", False, SLIPPAGE_BPS_PER_SIDE / 10000.0)
    gross = (float(last["close"]) - float(first["open"])) * quantity
    fees = model.entry_fee(SYMBOL, entry, quantity, int(first["time"]), mode=MODE)
    fees += model.exit_fee(SYMBOL, exit_price, quantity)
    slip_cost = (abs(entry - float(first["open"])) + abs(exit_price - float(last["close"]))) * quantity
    return {"quantity_xrp": quantity, "net_pnl": gross - fees - slip_cost,
            "return_percent": 100.0 * (gross - fees - slip_cost) / starting_balance,
            "fees": fees, "assumed_slippage": slip_cost}


def load_snapshot(path):
    snapshot_path = Path(path)
    payload = gzip.decompress(snapshot_path.read_bytes())
    digest = hashlib.sha256(payload).hexdigest()
    candles = json.loads(payload)
    manifest = build_dataset_manifest(candles, SYMBOL, resolution=INPUT_RESOLUTION)
    if manifest["candle_hash"] != digest:
        raise ValueError("snapshot SHA-256 does not match normalized candle manifest")
    return candles, {"path": str(snapshot_path.resolve()), "sha256": digest,
                     "uncompressed_bytes": len(payload), "format": "gzip-compressed canonical JSON"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", required=True, help="exact gzip 1h snapshot to evaluate")
    parser.add_argument("--output", required=True, help="research report JSON path")
    parser.add_argument("--starting-balance", type=float, default=1000.0)
    args = parser.parse_args(argv)
    candles, snapshot = load_snapshot(args.snapshot)
    daily = aggregate_complete_utc_days(candles)
    model = CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol=SYMBOL, mode=MODE)
    result = simulate(daily, model, args.starting_balance)
    report = {
        "experiment": "xrp_swing_trend_pullback_reclaim_v1",
        "classification": "EXPLORATORY HISTORICAL RESEARCH ONLY; this XRP history was already inspected",
        "fixed_rules": {
            "trend_sma_days": TREND_SMA_DAYS,
            "trend_slope_days": TREND_SLOPE_DAYS,
            "pullback_ema_days": PULLBACK_EMA_DAYS,
            "atr_days": ATR_DAYS,
            "stop_atr_multiple": STOP_ATR_MULTIPLE,
            "target_r_multiple": TARGET_R_MULTIPLE,
            "trigger_price_tick_size": tick_size(SYMBOL),
            "trigger_price_rounding": "repository normalize_price to nearest venue tick; size uses rounded stop distance",
            "max_holding_sessions": MAX_HOLDING_SESSIONS,
            "risk_fraction": RISK_FRACTION,
            "max_notional_multiple": MAX_NOTIONAL_MULTIPLE,
            "slippage_bps_per_side_assumed": SLIPPAGE_BPS_PER_SIDE,
            "leverage": 1.0,
        },
        "research_basis": [
            {"citation": "Moskowitz, Ooi & Pedersen (2012), Time series momentum, Journal of Financial Economics 104(2), 228-250. DOI: 10.1016/j.jfineco.2011.11.003", "url": "https://doi.org/10.1016/j.jfineco.2011.11.003"},
            {"citation": "Hudson & Urquhart (2021), Technical trading and cryptocurrencies, Annals of Operations Research 297, 191-220. DOI: 10.1007/s10479-019-03357-1", "url": "https://doi.org/10.1007/s10479-019-03357-1"},
        ],
        "dataset_manifest_hourly": build_dataset_manifest(candles, SYMBOL, resolution=INPUT_RESOLUTION),
        "snapshot": snapshot,
        "source_fingerprint": code_fingerprint(),
        "research_tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "cost_model": model.describe(SYMBOL),
        "baseline_buy_and_hold": _buy_and_hold(daily, model, args.starting_balance),
        "result": result,
        "limitations": [
            "The cited time-series-momentum paper studies diversified futures, not this XRP setup; it only motivates the trend-regime concept.",
            "The history has already been inspected and cannot be used as untouched final validation.",
            "The fixed 5 bps per-side slippage is assumed, not empirically measured; funding is excluded due missing verified historical rates.",
            "Daily OHLC bars cannot identify the intraday order of stop and target touches; stop is deliberately prioritized when both occur.",
            "The candidate was selected after diagnosing the failed breakout; this is an exploratory new hypothesis, not proof of an edge.",
        ],
        "live_trading_authorized": False,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False), encoding="utf-8")
    print(f"report: {output}")
    print(f"trades={result['trade_count']} win_rate={result['win_rate_percent']}% "
          f"mean_net_R={result['mean_net_r']} net_pnl={result['net_pnl']:.4f} "
          f"verdict={result['verdict']}")
    print("Exploratory only; assumed slippage, funding excluded, no live authorization.")


if __name__ == "__main__":
    main()
