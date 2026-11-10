"""Fast, lock-free signal probe — pre-gate triage, NOT the gate.

WHY THIS EXISTS
---------------
`tools.strategy_gate` runs the real engine, and the engine takes a
machine-wide lock: exactly one backtest at a time. When a round holds it
for 25+ minutes there is no way to learn anything about a new strategy
without pretending to be a second engine, which the lock exists to stop.

This tool answers a narrower question, quickly: *after fees and whole-lot
rounding, does this signal have positive expectancy at $5 with the chosen
leverage?* It walks the same candles, uses the same fee schedule
(config.instruments), the same lot sizes and the same stop/target the
strategy emits.

It is NOT a substitute for the gate. It ignores the engine's exit policy
(trailing, partials), regime gate, evidence/decay layers and confidence
floor. A result here is evidence about the SIGNAL, not about the strategy
as the app would trade it. Label it accordingly: "probe", never "passed".

    python -X utf8 -m tools.signal_probe --days 90 --leverage 100
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]

WARMUP = 200
MAX_HOLD = 240          # bars; a 1m trade held longer than 4h is not this book


def _strategies():
    from strategy.btc.garch_breakout import BTCGARCHBreakout
    from strategy.btc.ou_kalman import BTCOUKalman
    from strategy.eth.hawkes_burst import ETHHawkesBurst
    from strategy.eth.variance_ratio import ETHVarianceRatio
    from strategy.xrp.ou_kalman import XRPOUKalman
    from strategy.xrp.range_expansion import XRPRangeExpansion

    return [
        ("BTCUSD", BTCOUKalman()),
        ("BTCUSD", BTCGARCHBreakout()),
        ("ETHUSD", ETHHawkesBurst()),
        ("ETHUSD", ETHVarianceRatio()),
        ("XRPUSD", XRPOUKalman()),
        ("XRPUSD", XRPRangeExpansion()),
    ]


def _run_one(symbol, strategy, rows, *, balance, leverage, risk_pct, fee_rate, lot):
    """Walk bars, take one position at a time, settle at SL/TP/max-hold."""

    trades = []
    i = WARMUP
    n = len(rows)
    skipped_small = 0

    while i < n - 1:
        candle = rows[i]
        analysis = {
            "price": candle["close"],
            "candles": rows[i - WARMUP:i + 1],
            "regime": "RANGING",
        }
        result = strategy.evaluate(analysis)

        if not result.get("valid"):
            i += 1
            continue

        side = result.get("side")
        stop = result.get("structural_sl")
        target = result.get("structural_tp")
        if side not in ("BUY", "SELL") or not stop or not target:
            i += 1
            continue

        entry = float(candle["close"])
        stop = float(stop)
        target = float(target)
        risk_per_unit = abs(entry - stop)
        if risk_per_unit <= 0:
            i += 1
            continue

        # Same sizing rule as the app: risk a fixed fraction of the balance.
        units = (balance * risk_pct) / risk_per_unit
        # Venue/leverage ceiling on notional.
        units = min(units, (balance * leverage) / entry)
        # Exchange lot rounding -- whole lots or no trade.
        units = int(units // lot) * lot
        if units <= 0:
            skipped_small += 1
            i += 1
            continue

        sign = 1.0 if side == "BUY" else -1.0
        exit_price = None
        exit_index = None

        for j in range(i + 1, min(i + 1 + MAX_HOLD, n)):
            bar = rows[j]
            hit_sl = (
                bar["low"] <= stop if side == "BUY" else bar["high"] >= stop
            )
            hit_tp = (
                bar["high"] >= target if side == "BUY" else bar["low"] <= target
            )
            # Conservative: when both are inside one bar, the stop fills.
            if hit_sl:
                exit_price, exit_index = stop, j
                break
            if hit_tp:
                exit_price, exit_index = target, j
                break

        if exit_price is None:
            exit_index = min(i + MAX_HOLD, n - 1)
            exit_price = float(rows[exit_index]["close"])

        gross = units * (exit_price - entry) * sign
        fees = units * entry * fee_rate
        trades.append(
            {
                "time": candle["time"],
                # Exit bar, so merged books can tell real extra frequency
                # from two models re-trading the same open position.
                "exit_time": rows[exit_index]["time"],
                "side": side,
                "units": units,
                "gross": gross,
                "fees": fees,
                "net": gross - fees,
                "outcome": "WIN" if gross - fees > 0 else "LOSS",
            }
        )

        # One position at a time: resume after the exit bar.
        i = exit_index + 1

    return trades, skipped_small


def _metrics(trades, days):
    if not trades:
        return {
            "trades": 0,
            "trades_per_day": 0.0,
            "win_rate": 0.0,
            "net": 0.0,
            "gross": 0.0,
            "fees": 0.0,
            "fee_share_of_gross_pct": None,
            "profit_factor": None,
        }
    net = sum(t["net"] for t in trades)
    gross = sum(t["gross"] for t in trades)
    fees = sum(t["fees"] for t in trades)
    wins = [t["net"] for t in trades if t["net"] > 0]
    losses = [t["net"] for t in trades if t["net"] <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) else float("inf")
    return {
        "trades": len(trades),
        "trades_per_day": round(len(trades) / days, 2),
        "win_rate": round(len(wins) / len(trades) * 100, 2),
        "net": round(net, 4),
        "gross": round(gross, 4),
        "fees": round(fees, 4),
        "fee_share_of_gross_pct": (
            round(fees / abs(gross) * 100, 1) if gross else None
        ),
        "profit_factor": round(pf, 3) if pf != float("inf") else None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--balance", type=float, default=5.0)
    parser.add_argument("--leverage", type=float, default=100.0)
    parser.add_argument("--risk", type=float, default=0.05)
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    sys.path.insert(0, str(WORKSPACE))

    from config.instruments import fee_rate, lot_size
    from market_data.candle_service import CandleService

    service = CandleService()
    cache = {}
    # fee_rate() already includes the 18% GST (config.instruments); adding
    # it again here would overstate every cost by that factor.
    print(
        f"[probe] {args.days}d  balance=${args.balance:.2f}  "
        f"leverage={args.leverage:g}x  risk={args.risk:.0%}",
        flush=True,
    )

    out = {}
    for symbol, strategy in _strategies():
        if symbol not in cache:
            cache[symbol] = service.load(symbol=symbol, resolution="1m")
        rows = cache[symbol]
        cutoff = rows[-1]["time"] - args.days * 86400
        window = [r for r in rows if r["time"] >= cutoff]
        if len(window) < WARMUP + 100:
            print(f"[probe] {symbol}: insufficient candles", flush=True)
            continue

        started = time.time()
        round_trip = fee_rate(symbol, "taker") * 2
        trades, small = _run_one(
            symbol,
            strategy,
            window,
            balance=args.balance,
            leverage=args.leverage,
            risk_pct=args.risk,
            fee_rate=round_trip,
            lot=lot_size(symbol),
        )
        days = (window[-1]["time"] - window[WARMUP]["time"]) / 86400
        summary = _metrics(trades, days)
        summary.update(
            {
                "symbol": symbol,
                "strategy": strategy.name,
                "days": round(days, 1),
                "skipped_below_one_lot": small,
                "elapsed_s": round(time.time() - started, 1),
            }
        )
        out[f"{symbol}|{strategy.name}"] = summary
        print(
            f"{symbol:7} {strategy.name:22} trades={summary['trades']:5} "
            f"({summary['trades_per_day']:5.2f}/d) WR={summary['win_rate']:5.1f}% "
            f"net={summary['net']:8.3f} PF={summary['profit_factor']} "
            f"fee/gross={summary['fee_share_of_gross_pct']}% "
            f"small={small} {summary['elapsed_s']}s",
            flush=True,
        )

    tag = f"_{args.tag}" if args.tag else ""
    path = WORKSPACE / "data" / "backtests" / "gate" / f"probe_{args.leverage:g}x{tag}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"[probe] saved {path}")


if __name__ == "__main__":
    main()
