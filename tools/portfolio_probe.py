"""Merge several single-strategy books into one portfolio book.

The gate judges one strategy on one symbol at a time, but the account trades a
portfolio. At $5 with the 8x fee floor intact, no single book reaches 1
trade/day, so the honest route to the 2/day benchmark is several books that
each trade a few tenths of a day, merged under a one-position-at-a-time rule.

That rule is what makes the merge honest: two models that fire on the same
candle are one trade, not two. Overlapping entries across the whole portfolio
are dropped (the earliest entry wins) and the drop count is reported, so a
merged frequency can never be inflated by double-counting one open position.

A book spec is SYMBOL:strategy:resolution:max_hold[:Class=Value,...]:

    python -m tools.portfolio_probe --days 90 \
        --book ETHUSD:eth_ou:1m:240 \
        --book ETHUSD:btc_ou:1m:240 \
        --book ETHUSD:eth_ou:5m:48:PROCESS_FRAC=0.008

Measured 2026-11-10 at $5/100x over 90 days: that three-book ETH portfolio
trades 1.02/day at PF 1.291 with both halves positive, where the best single
book is 0.40/day at PF 1.49.
"""

from __future__ import annotations

import argparse
import sys

if __package__ in (None, ""):
    sys.path.insert(0, ".")

import tools.signal_probe as probe
from config.instruments import fee_rate, lot_size
from market_data.candle_service import CandleService
from tools.signal_probe import WARMUP, _metrics, _run_one
from tools.tune_entries import _load


def _parse_book(text):
    parts = text.split(":")
    if len(parts) not in (4, 5):
        raise SystemExit(
            f"--book wants symbol:strategy:resolution:max_hold, got {text!r}"
        )
    symbol, name, resolution, hold = parts[0], parts[1], parts[2], int(parts[3])
    overrides = {}
    if len(parts) == 5 and parts[4]:
        for item in parts[4].split(","):
            key, _, value = item.partition("=")
            if not value:
                raise SystemExit(f"bad override {item!r} in {text!r}")
            overrides[key.strip()] = float(value)
    return symbol, name, resolution, hold, overrides


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--leverage", type=float, default=100.0)
    parser.add_argument("--balance", type=float, default=5.0)
    parser.add_argument("--risk", type=float, default=0.05)
    parser.add_argument(
        "--book",
        action="append",
        required=True,
        help="symbol:strategy:resolution:max_hold[:Class=Value], repeatable",
    )
    args = parser.parse_args(argv)

    books = []
    days = None

    for spec in args.book:
        symbol, name, resolution, hold, overrides = _parse_book(spec)
        _default_symbol, cls = _load(name)
        rows = CandleService().load(symbol=symbol, resolution=resolution)
        window = [
            r for r in rows if r["time"] >= rows[-1]["time"] - args.days * 86400
        ]
        strategy = cls()
        strategy.MODEL_TARGET_ONLY = True
        for key, value in overrides.items():
            setattr(strategy, key, value)
        probe.MAX_HOLD = hold
        trades, skipped = _run_one(
            symbol,
            strategy,
            window,
            balance=args.balance,
            leverage=args.leverage,
            risk_pct=args.risk,
            fee_rate=fee_rate(symbol, "taker") * 2,
            lot=lot_size(symbol),
        )
        book_days = (window[-1]["time"] - window[WARMUP]["time"]) / 86400
        days = book_days if days is None else min(days, book_days)
        start, end = window[WARMUP]["time"], window[-1]["time"]
        # Record the span so the merged book is judged on one clock.
        for trade in trades:
            trade["symbol"] = symbol
        m = _metrics(trades, book_days)
        label = f"{symbol[:4]} {name} {resolution}"
        print(
            f"{label:22} trades={m['trades']:4} "
            f"{m['trades_per_day']:.2f}/d WR={m['win_rate']:5.1f}% "
            f"net={m['net']:+7.3f} PF={m['profit_factor']} unsized={skipped}"
        )
        books.append((trades, start, end))

    span_start = max(b[1] for b in books)
    span_end = min(b[2] for b in books)
    merged, dropped = [], 0
    last_exit = -1
    all_trades = sorted(
        (t for book, _s, _e in books for t in book if span_start <= t["time"] <= span_end),
        key=lambda t: t["time"],
    )
    for trade in all_trades:
        if trade["time"] < last_exit:
            dropped += 1
            continue
        merged.append(trade)
        last_exit = trade["exit_time"]

    span_days = (span_end - span_start) / 86400
    m = _metrics(merged, span_days)
    print(
        f"{'PORTFOLIO':22} trades={m['trades']:4} "
        f"{m['trades_per_day']:.2f}/d WR={m['win_rate']:5.1f}% "
        f"net={m['net']:+7.3f} PF={m['profit_factor']} "
        f"dropped_overlap={dropped}"
    )

    # Sizing scales with balance, so the linear net above (every trade sized
    # off the starting balance) understates a real account, and a raise of the
    # risk fraction scales every trade linearly. Report both, plus the equity
    # path and its worst drawdown, because a PF near 1.3 has to survive one.
    for risk in (0.05, 0.10, 0.15):
        equity = peak = args.balance
        worst = 0.0
        for trade in merged:
            equity *= 1.0 + (trade["net"] / args.balance) * (risk / 0.05)
            peak = max(peak, equity)
            worst = min(worst, equity / peak - 1.0)
        print(
            f"compounded risk={risk:.0%}".ljust(22)
            + f" ${args.balance:.2f} -> ${equity:.2f} "
            f"({equity / args.balance - 1:+.1%}) max_dd={worst:.1%}"
        )

    # The gate needs both halves of the window positive, so report them.
    mid = span_start + (span_end - span_start) / 2
    first = [t for t in merged if t["time"] < mid]
    second = [t for t in merged if t["time"] >= mid]
    for label, part in (("half 1", first), ("half 2", second)):
        hm = _metrics(part, span_days / 2)
        print(
            f"{label:22} trades={hm['trades']:4} net={hm['net']:+7.3f} "
            f"PF={hm['profit_factor']}"
        )

    both_halves = all(p and sum(t["net"] for t in p) > 0 for p in (first, second))
    print(
        f"gate: frequency {'PASS' if m['trades_per_day'] >= 2 else 'FAIL'} "
        f"({m['trades_per_day']:.2f}/d) | "
        f"net {'PASS' if m['net'] > 0 else 'FAIL'} | "
        f"PF {'PASS' if (m['profit_factor'] or 0) >= 1.3 else 'FAIL'} | "
        f"both_halves {'PASS' if both_halves else 'FAIL'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
