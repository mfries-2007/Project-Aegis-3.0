"""Replay the live books together on ONE balance.

WHY THIS EXISTS (2026-11-12)
----------------------------
`tools/tune_entries.py` measures one book at a time against a fresh $30. Adding
three such results (+65.410 + 17.015 + 36.850 = +119.275, "398%") is not an
account: it assumes each book gets its own $30 at every moment, so no cash is
ever shared, no two positions compete, and equity never compounds across books.
This tool runs the same signals on a single equity curve instead.

WHAT IT DOES
------------
1. Per book, walk its own bars exactly as the probe does (one position at a
   time per symbol, SL/TP/max-hold) and record the ENTRY and EXIT level of
   every trade, unsized.
2. Merge all books' trades in entry-time order. Size each from the SHARED
   equity at the moment it opens: units = equity * risk / stop_distance, capped
   by leverage, floored to whole lots (the app's rule). Cash moves only when a
   trade closes, so a long hold delays the next entry's sizing.
3. Charge fees per leg, with an explicit fill model:
     --fill-prob 1.0            every rest order fills as maker (the old claim)
     --fill-prob 0.6 --miss skip 40% of entries never happen at all
     --fill-prob 0.6 --cross    40% of entries happen, but at TAKER (crossed)
   Exit legs are maker by default; --legs taker charges taker on both legs.

WHAT IT STILL DOES NOT MODEL
----------------------------
- Book signals are generated independently of the shared equity, so a trade
  that the account could not afford is skipped at sizing time rather than
  never having been signalled (the probe has the same seam).
- Cash settles at the EXIT, in event order (fixed 2026-11-12; the earlier pass
  settled in entry order and sized 31% of entries from profits not yet banked).
  Margin is NOT modelled: at 100x the required margin is ~1% of notional, and
  peak open notional measured 25x equity across three positions, so it never
  binds -- but a lower leverage setting would need a real free-cash check.
- Fees are linear; no slippage beyond the fee, no partial fills, no funding.
- One position per symbol (the app's rule), but different symbols may hold
  positions simultaneously -- that is the app's behaviour too.
- Drawdown is on the CLOSED-equity curve, not mark-to-market intrabar.
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# (key, symbol, module, class, resolution, max_hold_bars)
BOOKS = [
    ("doge_rsi", "DOGEUSD", "strategy.doge.rsi_reversion", "DOGERSIReversion", "5m", 288),
    ("doge_squeeze", "DOGEUSD", "strategy.doge.squeeze_breakout", "DOGESqueezeBreakout", "15m", 96),
    ("eth_squeeze", "ETHUSD", "strategy.eth.squeeze_breakout", "ETHSqueezeBreakout", "15m", 96),
]


def _load_class(module_name, class_name):
    import importlib

    return getattr(importlib.import_module(module_name), class_name)


def build_trades(book, days, warmup, live_regime=False):
    """Walk one book's bars and return unsized trades (entry/exit levels)."""
    from market_data.candle_service import CandleService
    from tools.signal_probe import _indicator_series, _regime_at

    key, symbol, module_name, class_name, resolution, max_hold = book
    rows = CandleService().load(symbol=symbol, resolution=resolution)
    cutoff = rows[-1]["time"] - days * 86400
    rows = [r for r in rows if r["time"] >= cutoff]
    indicators = _indicator_series(rows)
    strategy = _load_class(module_name, class_name)()

    trades = []
    i = warmup
    n = len(rows)
    while i < n - 1:
        candle = rows[i]
        analysis = {
            "price": candle["close"],
            "symbol": symbol,
            "candles": rows[i - warmup:i + 1],
            "indicators": indicators[i],
            # live_regime=False keeps the historical RANGING stamp (the
            # published numbers); True uses the engine's classifier so the
            # replay sees the regime the app's scanner actually sees.
            "regime": (
                _regime_at(indicators[i], candle["close"]) if live_regime else "RANGING"
            ),
        }
        result = strategy.evaluate(analysis)
        i += 1
        if not result.get("valid"):
            continue
        side = result.get("side")
        stop = result.get("structural_sl")
        target = result.get("structural_tp")
        if side not in ("BUY", "SELL") or not stop or not target:
            continue

        entry = float(candle["close"])
        stop = float(stop)
        target = float(target)
        risk_per_unit = abs(entry - stop)
        if risk_per_unit <= 0:
            continue

        exit_price = exit_index = None
        for j in range(i, min(i + max_hold, n)):
            bar = rows[j]
            hit_sl = bar["low"] <= stop if side == "BUY" else bar["high"] >= stop
            hit_tp = bar["high"] >= target if side == "BUY" else bar["low"] <= target
            if hit_sl:
                exit_price, exit_index = stop, j
                break
            if hit_tp:
                exit_price, exit_index = target, j
                break
        if exit_price is None:
            exit_index = min(i + max_hold - 1, n - 1)
            exit_price = float(rows[exit_index]["close"])

        trades.append({
            "book": key,
            "symbol": symbol,
            "side": side,
            "entry_time": candle["time"],
            "exit_time": rows[exit_index]["time"],
            "entry": entry,
            "exit": float(exit_price),
            "risk_per_unit": risk_per_unit,
        })
        i = exit_index + 1
    return trades


def simulate(trades, *, balance, risk_pct, leverage, lot_of, leg_fee,
             fill_prob, miss_mode, rng):
    """Shared-equity pass. Fees are charged per leg on notional."""
    equity = float(balance)
    peak = equity
    max_dd = 0.0
    closed = []
    unsized = 0
    missed = 0

    # SETTLEMENT ORDER (2026-11-12). This used to iterate in ENTRY order and add
    # each trade's net to equity immediately, so a trade opened at 09:00 and
    # closed at 17:00 was banked before a trade that opened at 10:00 was sized.
    # Measured on the three live books: 202 of 655 entries (31%) were sized from
    # equity that contained a trade which had not closed yet -- a lookahead the
    # account cannot have. Entries and exits are now merged in TIME order, so
    # cash only moves when a position really closes.
    events = []
    for index, t in enumerate(trades):
        events.append((t["entry_time"], 0, index, True))
        events.append((t["exit_time"], 1, index, False))
    events.sort(key=lambda e: (e[0], e[1]))

    open_units = {}
    for when, kind, index, is_entry in events:
        t = trades[index]
        if is_entry:
            units = (equity * risk_pct) / t["risk_per_unit"]
            units = min(units, (equity * leverage) / t["entry"])
            lot = lot_of(t["symbol"])
            units = (int(units / lot)) * lot
            if units <= 0:
                unsized += 1
                continue

            entry_fee_rate = leg_fee(t["symbol"])
            if fill_prob < 1.0 and rng.random() > fill_prob:
                if miss_mode == "skip":
                    missed += 1
                    continue
                entry_fee_rate = leg_fee(t["symbol"], "taker")

            open_units[index] = (units, entry_fee_rate)
            continue

        sized = open_units.pop(index, None)
        if sized is None:
            continue
        units, entry_fee_rate = sized

        sign = 1.0 if t["side"] == "BUY" else -1.0
        gross = units * (t["exit"] - t["entry"]) * sign
        fees = units * t["entry"] * entry_fee_rate + units * t["exit"] * leg_fee(t["symbol"])
        net = gross - fees
        equity += net
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak if peak else 0.0)
        closed.append({**t, "units": units, "gross": gross, "fees": fees, "net": net,
                       "equity": equity})

    closed.sort(key=lambda r: r["exit_time"])
    return closed, equity, max_dd, unsized, missed


def metrics(rows, days, balance):
    if not rows:
        return {"trades": 0, "per_day": 0.0, "wr": 0.0, "net": 0.0, "pf": None,
                "fee_share": None}
    net = sum(r["net"] for r in rows)
    gross = sum(r["gross"] for r in rows)
    fees = sum(r["fees"] for r in rows)
    wins = [r["net"] for r in rows if r["net"] > 0]
    losses = [-r["net"] for r in rows if r["net"] <= 0]
    pf = (sum(wins) / sum(losses)) if losses and sum(losses) > 0 else None
    return {
        "trades": len(rows),
        "per_day": len(rows) / days if days else 0.0,
        "wr": 100.0 * len(wins) / len(rows),
        "net": net,
        "pf": pf,
        "fee_share": (100.0 * fees / gross) if gross else None,
    }


def main(argv=None):
    from config.instruments import fee_rate, lot_size

    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--balance", type=float, default=30.0)
    ap.add_argument("--risk", type=float, default=0.05)
    ap.add_argument("--leverage", type=float, default=100.0)
    ap.add_argument("--warmup", type=int, default=400)
    ap.add_argument("--legs", choices=("maker", "taker"), default="maker")
    ap.add_argument("--fill-prob", type=float, default=1.0)
    ap.add_argument("--miss-mode", choices=("skip", "cross"), default="skip")
    ap.add_argument("--only", default="",
                    help="comma-separated book keys to replay (default: all)")
    ap.add_argument("--live-regime", action="store_true",
                    help="label bars with the engine's regime classifier instead "
                         "of stamping RANGING on every bar")
    ap.add_argument("--seeds", type=int, default=1,
                    help="draws for a fill-probability run (mean reported)")
    args = ap.parse_args(argv)

    def leg_fee(symbol, leg=None):
        return fee_rate(symbol, leg or args.legs)

    def lot_of(symbol):
        return float(lot_size(symbol))

    wanted = {k.strip() for k in args.only.split(",") if k.strip()}
    unknown = wanted - {b[0] for b in BOOKS}
    if unknown:
        raise SystemExit(f"unknown book(s): {', '.join(sorted(unknown))}")

    all_trades = []
    per_book = {}
    for book in BOOKS:
        if wanted and book[0] not in wanted:
            continue
        trades = build_trades(book, args.days, args.warmup, args.live_regime)
        per_book[book[0]] = trades
        all_trades.extend(trades)
        print(f"[build] {book[0]:13} {len(trades):4} trades", flush=True)

    span = (max(t["exit_time"] for t in all_trades)
            - min(t["entry_time"] for t in all_trades)) / 86400.0

    # per-book reference: each book alone, same shared machine, its own sizing
    print(f"\n=== per-book, sized on the shared balance (no competition) ===")
    for key, trades in per_book.items():
        rows, _, _, _, _ = simulate(trades, balance=args.balance, risk_pct=args.risk,
                                    leverage=args.leverage, lot_of=lot_of,
                                    leg_fee=leg_fee, fill_prob=1.0,
                                    miss_mode="skip", rng=random.Random(1))
        m = metrics(rows, span, args.balance)
        pf = f"{m['pf']:.2f}" if m["pf"] else "n/a"
        print(f"  {key:13} n={m['trades']:4} {m['per_day']:5.2f}/d WR {m['wr']:5.1f}% "
              f"net {m['net']:8.3f} PF {pf}")

    print(f"\n=== PORTFOLIO: one ${args.balance:.0f} balance, shared cash, "
          f"one position per symbol ===")
    print(f"legs={args.legs}  fill_prob={args.fill_prob:g}  miss={args.miss_mode}  "
          f"window={span:.1f} days")

    runs = max(1, args.seeds)
    finals, dds, nets, pfs, per_days = [], [], [], [], []
    for seed in range(runs):
        rows, equity, dd, unsized, missed = simulate(
            all_trades, balance=args.balance, risk_pct=args.risk,
            leverage=args.leverage, lot_of=lot_of, leg_fee=leg_fee,
            fill_prob=args.fill_prob, miss_mode=args.miss_mode,
            rng=random.Random(20261112 + seed))
        m = metrics(rows, span, args.balance)
        finals.append(equity)
        dds.append(dd)
        nets.append(m["net"])
        if m["pf"]:
            pfs.append(m["pf"])
        per_days.append(m["per_day"])

    if runs == 1:
        print(f"  trades        : {m['trades']}  ({m['per_day']:.2f}/day)")
        print(f"  win rate      : {m['wr']:.1f}%")
        print(f"  net           : {m['net']:+.3f}  (final equity {equity:.2f})")
        print(f"  profit factor : {m['pf']:.2f}" if m["pf"] else "  profit factor : n/a")
        print(f"  fee share     : {m['fee_share']:.1f}% of gross")
        print(f"  max drawdown  : {dd * 100:.1f}% (closed equity)")
        print(f"  unsized/missed: {unsized} / {missed}")
    else:
        print(f"  net           : mean {statistics.mean(nets):+.3f}  "
              f"p10 {sorted(nets)[max(0, runs // 10)]:+.3f}  "
              f"p90 {sorted(nets)[min(runs - 1, runs * 9 // 10)]:+.3f}")
        print(f"  final equity  : mean {statistics.mean(finals):.2f}  "
              f"median {statistics.median(finals):.2f}")
        print(f"  profit factor : mean {statistics.mean(pfs):.2f}"
              if pfs else "  profit factor : n/a")
        print(f"  max drawdown  : median {statistics.median(dds) * 100:.1f}%  "
              f"worst {max(dds) * 100:.1f}% (closed equity)")
        print(f"  trades/day    : mean {statistics.mean(per_days):.2f}")
        print(f"  draws         : {runs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
