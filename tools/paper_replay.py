"""Parallel paper books: N strategies x M symbols, one account each.

WHY ONE ENGINE PER BOOK
-----------------------
`PaperTradingEngine.open_position` refuses a second position for a symbol
("an open position already exists"), which is correct for the live account
but means six strategies on one symbol cannot share an engine -- whichever
fired first would silently block the other five. So each (strategy,
symbol) pair gets its own PaperTradingEngine with its own balance, its own
journal file and its own lot accounting. That is 6 x 3 = 18 books for the
current roster, and it is the only arrangement in which "which strategy
actually works" is answerable.

WHAT THIS IS, AND IS NOT
------------------------
This replays recorded 1m candles through the real paper engine: real fee
schedule, real lot rounding, real SL/TP lifecycle, compounding balance.
It is paper trading on the archive, not on a live feed. The forward run
(the app's PaperTradingService on live ticks) is what validates fills and
slippage; this answers "does the book survive a month of real candles".

    python -X utf8 -m tools.paper_replay --days 30 --balance 5 \
        --leverage 100 --symbols BTCUSD,ETHUSD,XRPUSD
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]

WARMUP = 200
MAX_HOLD = 240          # bars; matches the probe's horizon discipline


def _strategies():
    """(harness key, instance) pairs, keyed exactly like tune_entries.PAIRS."""

    from strategy.btc.garch_breakout import BTCGARCHBreakout
    from strategy.btc.ou_kalman import BTCOUKalman
    from strategy.eth.hawkes_burst import ETHHawkesBurst
    from strategy.eth.ou_kalman import ETHOUKalman
    from strategy.eth.variance_ratio import ETHVarianceRatio
    from strategy.xrp.ou_kalman import XRPOUKalman
    from strategy.xrp.range_expansion import XRPRangeExpansion

    return [
        ("btc_ou", BTCOUKalman()),
        ("btc_garch", BTCGARCHBreakout()),
        ("eth_hawkes", ETHHawkesBurst()),
        ("eth_vr", ETHVarianceRatio()),
        ("eth_ou", ETHOUKalman()),
        ("xrp_ou", XRPOUKalman()),
        ("xrp_range", XRPRangeExpansion()),
    ]


def _size(symbol, entry, stop, balance, leverage, risk_pct, lot):
    risk_per_unit = abs(entry - stop)
    if risk_per_unit <= 0:
        return 0.0
    units = (balance * risk_pct) / risk_per_unit
    units = min(units, (balance * leverage) / entry)
    return int(units // lot) * lot


def _manage_trailing(engine, symbol, price):
    """Break-even once +1R is banked; lock +1R once +2R is banked.

    Uses the engine's own trail_stop()/move_break_even() rather than
    editing position.stop_loss, so the same bracket rules apply as in the
    live path (a stop may never cross the target). Both calls are no-ops
    when the new stop does not improve.

    The round before this one had NO exit management at all: fixed SL/TP
    or a 4h timeout. That is why every book showed a symmetric loss --
    the winners were cut at 2 ATR while the fee ate 0.118% of notional.
    """

    position = engine.positions.get(symbol)
    if position is None:
        return

    entry = position.entry_price
    initial_stop = float(
        position.metadata.get("initial_stop_loss") or position.stop_loss
    )
    risk = abs(entry - initial_stop)
    if risk <= 0:
        return

    side = position.side.value if hasattr(position.side, "value") else str(position.side)
    progress = (price - entry) if side == "BUY" else (entry - price)

    if progress >= 2.0 * risk:
        engine.trail_stop(
            symbol, entry + risk if side == "BUY" else entry - risk
        )
    elif progress >= 1.0 * risk:
        engine.move_break_even(symbol)


def run_book(strategy, symbol, rows, args, lot):
    from paper_trading.engine import PaperTradingEngine
    from paper_trading.models import TradeStatus
    from paper_trading.storage import PaperTradeStorage
    from paper_trading.models import utc_now

    safe = f"{symbol}_{strategy.name.replace(' ', '_')}"
    journal = WORKSPACE / "data" / "paper_trading" / "replay" / f"{safe}.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    if journal.exists():
        journal.unlink()

    engine = PaperTradingEngine(
        initial_balance=args.balance,
        storage=PaperTradeStorage(path=journal),
    )

    trades = []
    entry_index = None

    for i in range(WARMUP, len(rows)):
        bar = rows[i]
        price = float(bar["close"])

        # Manage an open position first: a bar can stop us out before a new
        # signal is considered, which is the order the live tick does it in.
        if engine.positions:
            before = engine.balance
            closed = engine.update_price(symbol, price, utc_now())
            if closed is not None and closed.status == TradeStatus.CLOSED:
                trades.append(
                    {
                        "net": round(engine.balance - before, 6),
                        "reason": closed.close_reason,
                        "fees": round(closed.fees, 6),
                        "time": closed.closed_at,
                    }
                )
                entry_index = None
            elif entry_index is not None:
                # Trailing ladder on the same bar the position survived.
                _manage_trailing(engine, symbol, price)
                if i - entry_index >= MAX_HOLD:
                    before = engine.balance
                    closed = engine.close_position(symbol, price, "MAX_HOLD")
                    trades.append(
                        {
                            "net": round(engine.balance - before, 6),
                            "reason": "MAX_HOLD",
                            "fees": round(closed.fees, 6),
                            "time": closed.closed_at,
                        }
                    )
                    entry_index = None
            continue

        result = strategy.evaluate(
            {"price": price, "candles": rows[i - WARMUP:i + 1], "regime": "RANGING"}
        )
        if not result.get("valid"):
            continue
        side = result.get("side")
        stop = result.get("structural_sl")
        target = result.get("structural_tp")
        if side not in ("BUY", "SELL") or not stop or not target:
            continue

        stop = float(stop)
        target = float(target)
        # Engine requires a representable bracket.
        if side == "BUY" and not stop < target:
            continue
        if side == "SELL" and not target < stop:
            continue

        quantity = _size(
            symbol, price, stop, engine.balance, args.leverage, args.risk, lot
        )
        if quantity <= 0:
            continue

        try:
            engine.open_position(
                symbol=symbol,
                side=side,
                quantity=quantity,
                entry_price=price,
                stop_loss=stop,
                take_profit=target,
                leverage=float(args.leverage),
                strategy=strategy.name,
                timeframe="1m",
                metadata={"source": "PAPER_SYSTEM"},
            )
            entry_index = i
        except ValueError:
            continue

    net = engine.balance - args.balance
    wins = sum(1 for t in trades if t["net"] > 0)
    losses = sum(1 for t in trades if t["net"] <= 0)
    gross_win = sum(t["net"] for t in trades if t["net"] > 0)
    gross_loss = abs(sum(t["net"] for t in trades if t["net"] <= 0))
    days = (rows[-1]["time"] - rows[WARMUP]["time"]) / 86400

    return {
        "symbol": symbol,
        "strategy": strategy.name,
        "days": round(days, 1),
        "trades": len(trades),
        "trades_per_day": round(len(trades) / days, 2) if days else 0.0,
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / len(trades) * 100, 2) if trades else 0.0,
        "net": round(net, 4),
        "final_balance": round(engine.balance, 4),
        "return_pct": round(net / args.balance * 100, 1),
        "fees": round(sum(t["fees"] for t in trades), 4),
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss else None,
        "journal": str(journal.relative_to(WORKSPACE)),
        "trades_head": trades[:3],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--balance", type=float, default=5.0)
    parser.add_argument("--leverage", type=float, default=100.0)
    parser.add_argument("--risk", type=float, default=0.05)
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD,XRPUSD")
    # Restrict the run to a subset of the harness's strategy keys (see
    # tools.tune_entries.PAIRS), e.g. --strategies eth_ou. Without it every
    # key is replayed against every symbol, which is the full sweep but too
    # slow to iterate on a single newly-registered book.
    parser.add_argument("--strategies", default="")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()
    wanted = {
        s.strip()
        for s in str(args.strategies or "").split(",")
        if s.strip()
    }

    sys.path.insert(0, str(WORKSPACE))

    from config.instruments import lot_size
    from market_data.candle_service import CandleService

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    service = CandleService()
    cache = {}
    for symbol in symbols:
        rows = service.load(symbol=symbol, resolution="1m")
        cutoff = rows[-1]["time"] - args.days * 86400
        cache[symbol] = [r for r in rows if r["time"] >= cutoff + WARMUP * 60]

    books = []
    print(
        f"[paper] {args.days}d x {len(symbols)} symbols x strategies "
        f"| balance=${args.balance:.2f} leverage={args.leverage:g}x "
        f"risk={args.risk:.0%}",
        flush=True,
    )

    for key, strategy in _strategies():
        if wanted and key not in wanted:
            continue
        for symbol in symbols:
            started = time.time()
            book = run_book(
                strategy, symbol, cache[symbol], args, lot_size(symbol)
            )
            books.append(book)
            print(
                f"{symbol:7} {strategy.name:22} trades={book['trades']:4} "
                f"({book['trades_per_day']:5.2f}/d) WR={book['win_rate']:5.1f}% "
                f"net={book['net']:8.3f} ({book['return_pct']:6.1f}%) "
                f"PF={book['profit_factor']} {time.time()-started:.0f}s",
                flush=True,
            )

    tag = f"_{args.tag}" if args.tag else ""
    out = WORKSPACE / "data" / "backtests" / "gate" / (
        f"paper_replay_{args.days}d_{args.leverage:g}x{tag}.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(books, indent=2), encoding="utf-8")

    survivors = [
        b
        for b in books
        if b["net"] > 0 and b["trades"] >= args.days and b["win_rate"] > 0
    ]
    print(f"\n[paper] books={len(books)}  positive_and_frequent={len(survivors)}")
    for b in survivors:
        print(
            f"   {b['symbol']:7} {b['strategy']:22} net={b['net']:+.3f} "
            f"{b['trades']} trades, WR {b['win_rate']}%"
        )
    print(f"[paper] saved {out}")


if __name__ == "__main__":
    main()
