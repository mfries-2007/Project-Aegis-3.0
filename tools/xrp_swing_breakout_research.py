"""Research-only XRP daily trading-range breakout experiment.

This is not registered with the live or paper strategy roster. It is a
single frozen hypothesis inspired by published crypto trading-range
breakout research, evaluated on complete UTC daily bars aggregated from
1-hour XRP candles. It is deliberately not a parameter sweep.

Usage:
    python -X utf8 -m tools.xrp_swing_breakout_research --output path/to/report.json --snapshot path/to/candles.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from backtesting.cost_model import CostModel, TAKER
from backtesting.dataset_manifest import build_dataset_manifest
from config.instruments import lot_size
from core.code_fingerprint import code_fingerprint
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
MODE = "SWING"
INPUT_RESOLUTION = "1h"
ENTRY_LOOKBACK_DAYS = 20
EXIT_LOOKBACK_DAYS = 10
ATR_PERIOD_DAYS = 20
STOP_ATR_MULTIPLE = 2.0
RISK_FRACTION = 0.005
MAX_NOTIONAL_MULTIPLE = 1.0
SLIPPAGE_BPS_PER_SIDE = 5.0
MIN_TRADES_FOR_READINESS = 100
MIN_CHRONOLOGICAL_WINDOWS = 3


def aggregate_complete_utc_days(hourly):
    """Aggregate gap-free hourly bars; discard only partial edge days."""
    rows = list(hourly or [])
    if len(rows) < 24:
        raise ValueError("need at least 24 one-hour candles")
    parsed = []
    previous = None
    for index, row in enumerate(rows):
        try:
            stamp = int(row["time"])
            o, h, low, close = (float(row[key]) for key in ("open", "high", "low", "close"))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"invalid OHLC row at index {index}: {error}") from error
        if not all(math.isfinite(value) and value > 0 for value in (o, h, low, close)):
            raise ValueError(f"non-positive or non-finite OHLC at index {index}")
        if h < max(o, close, low) or low > min(o, close, h):
            raise ValueError(f"inconsistent OHLC at index {index}")
        if stamp % 3600:
            raise ValueError(f"hourly timestamp is not UTC-hour aligned at index {index}")
        if previous is not None and stamp - previous != 3600:
            raise ValueError(f"hourly archive has a gap or duplicate at index {index}")
        previous = stamp
        parsed.append({"time": stamp, "open": o, "high": h, "low": low, "close": close})

    days = []
    start = 0
    while start < len(parsed):
        day_start = parsed[start]["time"] // 86400 * 86400
        stop = start
        while stop < len(parsed) and parsed[stop]["time"] // 86400 * 86400 == day_start:
            stop += 1
        chunk = parsed[start:stop]
        expected = list(range(day_start, day_start + 86400, 3600))
        if [bar["time"] for bar in chunk] == expected:
            days.append({
                "time": day_start,
                "open": chunk[0]["open"],
                "high": max(bar["high"] for bar in chunk),
                "low": min(bar["low"] for bar in chunk),
                "close": chunk[-1]["close"],
                "hourly_candles": len(chunk),
            })
        elif start != 0 and stop != len(parsed):
            raise ValueError(f"incomplete internal UTC day at {day_start}")
        start = stop
    return days


def wilder_atr(daily, period=ATR_PERIOD_DAYS):
    """Wilder ATR aligned to daily bars, using only data through each close."""
    if period <= 0:
        raise ValueError("ATR period must be positive")
    result = [None] * len(daily)
    true_ranges = []
    previous_close = None
    for bar in daily:
        high, low, close = float(bar["high"]), float(bar["low"]), float(bar["close"])
        tr = high - low if previous_close is None else max(
            high - low, abs(high - previous_close), abs(low - previous_close)
        )
        true_ranges.append(tr)
        previous_close = close
    if len(daily) >= period:
        result[period - 1] = sum(true_ranges[:period]) / period
        for index in range(period, len(daily)):
            result[index] = (result[index - 1] * (period - 1) + true_ranges[index]) / period
    return result


def wilson_interval(wins, trades, z=1.959963984540054):
    if trades <= 0:
        return None
    p = wins / trades
    denominator = 1.0 + z * z / trades
    center = (p + z * z / (2.0 * trades)) / denominator
    half = z * math.sqrt(p * (1.0 - p) / trades + z * z / (4.0 * trades * trades)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


def chronological_entry_cohorts(daily, trades, count=MIN_CHRONOLOGICAL_WINDOWS):
    """Describe the full run by entry date; these are not independent OOS tests."""
    if count <= 0:
        raise ValueError("window count must be positive")
    start = int(daily[0]["time"])
    end = int(daily[-1]["time"]) + 86400
    duration = end - start
    cohorts = []
    for index in range(count):
        window_start = start + duration * index // count
        window_end = start + duration * (index + 1) // count
        selected = [trade for trade in trades if window_start <= trade["opened_at"] < window_end]
        wins = sum(trade["net_pnl"] > 0 for trade in selected)
        count_trades = len(selected)
        cohorts.append({
            "window": index + 1,
            "start_utc": datetime.fromtimestamp(window_start, timezone.utc).isoformat(),
            "end_utc_exclusive": datetime.fromtimestamp(window_end, timezone.utc).isoformat(),
            "trade_count": count_trades,
            "win_rate_percent": 100.0 * wins / count_trades if count_trades else None,
            "mean_net_r": (
                sum(trade["net_r"] for trade in selected if trade["net_r"] is not None)
                / sum(trade["net_r"] is not None for trade in selected)
                if any(trade["net_r"] is not None for trade in selected) else None
            ),
            "net_pnl": sum(trade["net_pnl"] for trade in selected),
        })
    return cohorts


def _adverse_fill(raw_price, side, entry, slippage_rate):
    sign = 1.0 if side == "BUY" else -1.0
    direction = sign if entry else -sign
    return float(raw_price) * (1.0 + direction * slippage_rate)


def simulate(daily, cost_model=None, starting_balance=1000.0,
             slippage_bps_per_side=SLIPPAGE_BPS_PER_SIDE):
    """Run the frozen daily breakout with next-open fills and 1x notional cap."""
    bars = list(daily or [])
    if len(bars) < ENTRY_LOOKBACK_DAYS + 2:
        raise ValueError("insufficient daily bars")
    if starting_balance <= 0 or slippage_bps_per_side < 0:
        raise ValueError("starting balance must be positive and slippage non-negative")
    for previous, current in zip(bars, bars[1:]):
        if int(current["time"]) - int(previous["time"]) != 86400:
            raise ValueError("daily bars must be consecutive complete UTC days")
    model = cost_model or CostModel(
        entry_leg=TAKER, exit_leg=TAKER, symbol=SYMBOL, mode=MODE
    )
    atrs = wilder_atr(bars)
    slip = slippage_bps_per_side / 10000.0
    unit = float(lot_size(SYMBOL))
    cash = float(starting_balance)
    position = None
    pending_entry = None
    pending_exit = None
    trades = []
    equity_peak = cash
    max_drawdown = 0.0
    skipped_below_minimum_lot = 0

    def mark_equity(mark_price, adverse_price=None):
        nonlocal equity_peak, max_drawdown
        equity = cash
        adverse_equity = cash
        if position:
            sign = 1.0 if position["side"] == "BUY" else -1.0
            equity += sign * (float(mark_price) - position["entry_fill"]) * position["quantity"]
            adverse = float(adverse_price if adverse_price is not None else mark_price)
            adverse_equity += sign * (adverse - position["entry_fill"]) * position["quantity"]
            adverse_equity -= position["entry_fee"]
        equity -= position["entry_fee"] if position else 0.0
        worst = min(equity, adverse_equity)
        equity_peak = max(equity_peak, equity)
        max_drawdown = max(max_drawdown, equity_peak - worst)

    def close_position(raw_exit, exit_time, reason):
        nonlocal cash, position
        side = position["side"]
        exit_fill = _adverse_fill(raw_exit, side, False, slip)
        exit_slippage = abs(exit_fill - float(raw_exit)) * position["quantity"]
        exit_fee = model.exit_fee(SYMBOL, exit_fill, position["quantity"])
        sign = 1.0 if side == "BUY" else -1.0
        gross_mid = sign * (float(raw_exit) - position["raw_entry"]) * position["quantity"]
        total_slippage = position["entry_slippage"] + exit_slippage
        total_fees = position["entry_fee"] + exit_fee
        net = gross_mid - total_slippage - total_fees
        risk = position["risk_amount"]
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
            "quantity_xrp": position["quantity"],
            "notional_at_entry": position["entry_fill"] * position["quantity"],
            "gross_pnl_before_costs": gross_mid,
            "fees": total_fees,
            "assumed_slippage_cost": total_slippage,
            "net_pnl": net,
            "initial_risk_usd": risk,
            "net_r": net / risk if risk > 0 else None,
            "holding_days": (int(exit_time) - position["opened_at"]) / 86400.0,
            "exit_reason": reason,
            "equity_before": before,
            "equity_after": cash,
        })
        position = None

    first_signal_index = max(ENTRY_LOOKBACK_DAYS, ATR_PERIOD_DAYS - 1)
    for index, bar in enumerate(bars):
        day_open = float(bar["open"])
        exited_today = False

        if position and pending_exit:
            side_sign = 1 if position["side"] == "BUY" else -1
            stop_gapped = day_open <= position["stop"] if side_sign > 0 else day_open >= position["stop"]
            if stop_gapped:
                close_position(day_open, int(bar["time"]), "STOP_GAP")
            else:
                close_position(day_open, int(bar["time"]), pending_exit)
            pending_exit = None
            exited_today = True

        if pending_entry and position is None:
            side, signal_atr, signal_time = pending_entry
            pending_entry = None
            raw_entry = day_open
            entry_fill = _adverse_fill(raw_entry, side, True, slip)
            stop_distance = STOP_ATR_MULTIPLE * float(signal_atr)
            risk_budget = cash * RISK_FRACTION
            risk_limited_qty = risk_budget / stop_distance if stop_distance > 0 else 0.0
            exposure_limited_qty = cash * MAX_NOTIONAL_MULTIPLE / entry_fill
            quantity = math.floor(min(risk_limited_qty, exposure_limited_qty) / unit) * unit
            if quantity < unit:
                skipped_below_minimum_lot += 1
                exited_today = True
            else:
                entry_fee = model.entry_fee(
                    SYMBOL, entry_fill, quantity, int(bar["time"]), mode=MODE
                )
                entry_slippage = abs(entry_fill - raw_entry) * quantity
                sign = 1.0 if side == "BUY" else -1.0
                stop = entry_fill - sign * stop_distance
                position = {
                    "side": side,
                    "opened_at": int(bar["time"]),
                    "raw_entry": raw_entry,
                    "entry_fill": entry_fill,
                    "entry_fee": entry_fee,
                    "entry_slippage": entry_slippage,
                    "quantity": quantity,
                    "stop": stop,
                    "risk_amount": stop_distance * quantity,
                }

        if position:
            side_sign = 1 if position["side"] == "BUY" else -1
            open_hit = day_open <= position["stop"] if side_sign > 0 else day_open >= position["stop"]
            intraday_hit = float(bar["low"]) <= position["stop"] if side_sign > 0 else float(bar["high"]) >= position["stop"]
            if open_hit:
                close_position(day_open, int(bar["time"]), "STOP_GAP")
                exited_today = True
            elif intraday_hit:
                close_position(position["stop"], int(bar["time"]), "STOP")
                exited_today = True

        if position:
            adverse = float(bar["low"]) if position["side"] == "BUY" else float(bar["high"])
            mark_equity(float(bar["close"]), adverse)
            if index >= EXIT_LOOKBACK_DAYS:
                previous_window = bars[index - EXIT_LOOKBACK_DAYS:index]
                if position["side"] == "BUY":
                    exit_signal = float(bar["close"]) < min(float(item["low"]) for item in previous_window)
                else:
                    exit_signal = float(bar["close"]) > max(float(item["high"]) for item in previous_window)
                if exit_signal:
                    pending_exit = "CHANNEL_EXIT"
        elif index >= first_signal_index and not exited_today and index < len(bars) - 1:
            atr = atrs[index]
            if atr is not None and atr > 0:
                entry_window = bars[index - ENTRY_LOOKBACK_DAYS:index]
                upper = max(float(item["high"]) for item in entry_window)
                lower = min(float(item["low"]) for item in entry_window)
                if float(bar["close"]) > upper:
                    pending_entry = ("BUY", atr, int(bar["time"]))
                elif float(bar["close"]) < lower:
                    pending_entry = ("SELL", atr, int(bar["time"]))
        if position is None:
            equity_peak = max(equity_peak, cash)
            max_drawdown = max(max_drawdown, equity_peak - cash)

    if position:
        final_bar = bars[-1]
        close_position(float(final_bar["close"]), int(final_bar["time"]) + 86400, "END_OF_DATA")

    wins = sum(trade["net_pnl"] > 0 for trade in trades)
    losses = len(trades) - wins
    net_values = [trade["net_pnl"] for trade in trades]
    net_r_values = [trade["net_r"] for trade in trades if trade["net_r"] is not None]
    gross_wins = sum(value for value in net_values if value > 0)
    gross_losses = abs(sum(value for value in net_values if value < 0))
    pf = gross_wins / gross_losses if gross_losses else (math.inf if gross_wins else None)
    span_days = max(1.0, (int(bars[-1]["time"]) - int(bars[0]["time"])) / 86400.0)
    return {
        "symbol": SYMBOL,
        "mode": MODE,
        "daily_bars": len(bars),
        "period_start_utc": datetime.fromtimestamp(int(bars[0]["time"]), timezone.utc).isoformat(),
        "period_end_utc": datetime.fromtimestamp(int(bars[-1]["time"]), timezone.utc).isoformat(),
        "starting_balance": starting_balance,
        "ending_balance": cash,
        "net_pnl": cash - starting_balance,
        "return_percent": (cash / starting_balance - 1.0) * 100.0,
        "trade_count": len(trades),
        "chronological_entry_cohorts": chronological_entry_cohorts(bars, trades),
        "minimum_chronological_windows": MIN_CHRONOLOGICAL_WINDOWS,
        "win_rate_percent": 100.0 * wins / len(trades) if trades else None,
        "win_rate_wilson_95": wilson_interval(wins, len(trades)),
        "mean_net_r": sum(net_r_values) / len(net_r_values) if net_r_values else None,
        "profit_factor_on_net_trades": pf,
        "max_drawdown_usd_daily_mark": max_drawdown,
        "trades_per_year": len(trades) * 365.25 / span_days,
        "skipped_due_to_minimum_lot": skipped_below_minimum_lot,
        "fees_total": sum(trade["fees"] for trade in trades),
        "assumed_slippage_total": sum(trade["assumed_slippage_cost"] for trade in trades),
        "funding_status": "EXCLUDED: no verified timestamp-aligned historical XRP funding series",
        "trades": trades,
        "minimum_trades_for_readiness": MIN_TRADES_FOR_READINESS,
        "verdict": "INCONCLUSIVE" if len(trades) < MIN_TRADES_FOR_READINESS else "REQUIRES INDEPENDENT OOS REVIEW",
    }


def _buy_and_hold(daily, cost_model, starting_balance, slip_bps):
    first, last = daily[0], daily[-1]
    slip = slip_bps / 10000.0
    entry = _adverse_fill(float(first["open"]), "BUY", True, slip)
    quantity = math.floor((starting_balance / entry) / float(lot_size(SYMBOL))) * float(lot_size(SYMBOL))
    if quantity <= 0:
        return {"net_pnl": None, "quantity_xrp": 0}
    exit_fill = _adverse_fill(float(last["close"]), "BUY", False, slip)
    gross = (float(last["close"]) - float(first["open"])) * quantity
    fees = cost_model.entry_fee(SYMBOL, entry, quantity, int(first["time"]), mode=MODE)
    fees += cost_model.exit_fee(SYMBOL, exit_fill, quantity)
    slippage = abs(entry - float(first["open"])) * quantity + abs(exit_fill - float(last["close"])) * quantity
    return {"quantity_xrp": quantity, "net_pnl": gross - fees - slippage,
            "return_percent": 100.0 * (gross - fees - slippage) / starting_balance,
            "fees": fees, "assumed_slippage": slippage}


def save_verified_snapshot(hourly, destination):
    payload = json.dumps(
        hourly, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + ".staged")
    staged.write_bytes(gzip.compress(payload, mtime=0))
    os.replace(staged, path)
    verified = gzip.decompress(path.read_bytes())
    if hashlib.sha256(verified).hexdigest() != digest:
        raise RuntimeError("saved 1h research snapshot failed SHA-256 verification")
    return {"path": str(path.resolve()), "format": "gzip-compressed canonical JSON", "sha256": digest, "uncompressed_bytes": len(payload)}


def build_report(hourly, daily, result, cost_model, snapshot):
    manifest = build_dataset_manifest(hourly, SYMBOL, resolution=INPUT_RESOLUTION)
    daily_payload = json.dumps(daily, sort_keys=True, separators=(",", ":")).encode("utf-8")
    cost = cost_model.describe(SYMBOL)
    return {
        "experiment": "xrp_swing_daily_range_breakout_v1",
        "classification": "EXPLORATORY HISTORICAL RESEARCH ONLY; not a final untouched holdout",
        "fixed_rules": {
            "entry_lookback_days": ENTRY_LOOKBACK_DAYS,
            "exit_lookback_days": EXIT_LOOKBACK_DAYS,
            "atr_period_days": ATR_PERIOD_DAYS,
            "initial_stop_atr_multiple": STOP_ATR_MULTIPLE,
            "risk_fraction": RISK_FRACTION,
            "max_notional_multiple": MAX_NOTIONAL_MULTIPLE,
            "entry_timing": "next UTC day open after close-confirmed breakout",
            "slippage_bps_per_side_assumed": SLIPPAGE_BPS_PER_SIDE,
            "leverage": 1.0,
        },
        "research_basis": [
            {"citation": "Gerritsen, Bouri, Ramezanifar & Roubaud (2020), The profitability of technical trading rules in the Bitcoin market, Finance Research Letters 34, 101263. DOI: 10.1016/j.frl.2019.08.011", "url": "https://doi.org/10.1016/j.frl.2019.08.011"},
            {"citation": "Hudson & Urquhart (2021), Technical trading and cryptocurrencies, Annals of Operations Research 297, 191-220. DOI: 10.1007/s10479-019-03357-1", "url": "https://doi.org/10.1007/s10479-019-03357-1"},
        ],
        "dataset_manifest_hourly": manifest,
        "hourly_snapshot": snapshot,
        "derived_daily_candle_sha256": hashlib.sha256(daily_payload).hexdigest(),
        "source_fingerprint": code_fingerprint(),
        "research_tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "cost_model": cost,
        "baseline_buy_and_hold": _buy_and_hold(daily, cost_model, result["starting_balance"], SLIPPAGE_BPS_PER_SIDE),
        "result": result,
        "limitations": [
            "The papers motivate the trading-range-breakout family; they do not validate these exact XRP rules, horizons, stop, costs, or position limits.",
            "The project has already inspected XRP history, so these results are exploratory and cannot be called a clean final out-of-sample test.",
            "Funding is excluded because there is no verified timestamp-aligned historical XRP funding series; the current cached snapshot is stale.",
            "Five basis points of slippage per side is a fixed stress assumption, not a measured execution statistic. Run further stress only as a predeclared sensitivity, never to select the best result.",
            "Daily OHLC cannot resolve within-day path ordering except that stop hits are conservatively given priority.",
            "High win rate and >1R expectancy are not promised; trend breakouts often accept frequent small losses to capture occasional large trends.",
        ],
        "live_trading_authorized": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, help="JSON report path; use a research artifact path, not a trading-state file")
    parser.add_argument("--snapshot", required=True, help="gzip snapshot path for the exact 1h input candles")
    parser.add_argument("--starting-balance", type=float, default=1000.0)
    args = parser.parse_args(argv)
    candles = CandleService().load(symbol=SYMBOL, resolution=INPUT_RESOLUTION)
    if not candles:
        raise SystemExit("No XRP 1h candles available")
    snapshot = save_verified_snapshot(candles, args.snapshot)
    daily = aggregate_complete_utc_days(candles)
    if len(daily) < max(ENTRY_LOOKBACK_DAYS, ATR_PERIOD_DAYS) + 2:
        raise SystemExit(f"Too few complete daily bars for the frozen candidate: {len(daily)}")
    cost_model = CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol=SYMBOL, mode=MODE)
    result = simulate(daily, cost_model=cost_model, starting_balance=args.starting_balance)
    report = build_report(candles, daily, result, cost_model, snapshot)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False), encoding="utf-8")
    print(f"report: {output}")
    print(f"XRPUSD SWING daily breakout: trades={result['trade_count']} "
          f"win_rate={result['win_rate_percent']}% mean_net_R={result['mean_net_r']} "
          f"net_pnl={result['net_pnl']:.4f} max_dd={result['max_drawdown_usd_daily_mark']:.4f} "
          f"verdict={result['verdict']}")
    print("Funding excluded; slippage is assumed; this is exploratory and not live authorization.")


if __name__ == "__main__":
    main()
