"""
Fee-share geometry model for scalps.

Question answered: at what take-profit distance do fees stop
dominating scalp losses?

Method (deliberately simple and honest about its limits):

- Entries: every Nth candle close ("every N candles" sampling), long
  and short in separate passes.
- Size: SL distance = STOP_ATR_MULT x ATR14 at entry, mirroring the
  strategies' structural-SL scale (0.25 ATR buffer beyond the level;
  observed fills ~0.5-0.9 ATR).
- Outcome: first-touch between TP and SL using each candle's high/low;
  a candle touching both counts as a LOSS (worst case, no optimism).
- Fees: taker 0.0005 x 1.18 GST per side, on notional entry price +
  exit price (verified from config/instruments.py and Delta's fee
  page, matching storage/size_math.py).

This is a market-geometry study, not a strategy backtest: it asks
"what does the fee wall look like", not "which strategy wins".
Zero-fee columns are reported alongside so fee drag is visible
explicitly.

CLI:

    python -m tools.fee_geometry_model                # both symbols
    python -m tools.fee_geometry_model --symbol ETHUSD
    python -m tools.fee_geometry_model --max-r 4.0 --step-r 0.25
"""

import argparse
import sys

from config.instruments import TAKER_FEE_RATE, FEE_GST_MULTIPLIER
from core.paths import DATA_DIR

# Geometry knobs (documented defaults; sweep varies the TP side only).
STOP_ATR_MULT = 0.75        # SL distance in ATR14 units
ATR_PERIOD = 14
ENTRY_EVERY_N = 5           # sample an entry every N candles
TIMEOUT_CANDLES = 240       # close unresolved entries at close price
MAX_TP_R = 4.0              # widest TP multiple of risk to sweep
STEP_R = 0.25

# Long/short run over the same candles must not share window state.
LONG = 1
SHORT = -1


def wilder_atr(candles, period=ATR_PERIOD):
    """Wilder ATR14 as a list (None until enough candles exist)."""
    trs = []
    atrs = [None] * len(candles)
    prev_close = None
    atr = None
    for i, candle in enumerate(candles):
        high, low = candle["high"], candle["low"]
        if prev_close is None:
            tr = high - low
        else:
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        if len(trs) >= period:
            if atr is None:
                atr = sum(trs[-period:]) / period
            else:
                atr = (atr * (period - 1) + tr) / period
            atrs[i] = atr
        prev_close = candle["close"]
    return atrs


def fee_rate():
    """Taker fee incl. GST, the rate real market orders pay."""

    return TAKER_FEE_RATE * FEE_GST_MULTIPLIER


def _trade_outcome(highs, lows, closes, start, side, sl_dist, tp_dist,
                   timeout):
    """
    First-touch resolution for one entry at closes[start].

    Returns (exit_price, reason) where reason is "tp", "sl", or
    "timeout". A candle touching both levels resolves as a loss
    (worst case). Checking starts on the candle AFTER entry: the
    entry candle's high/low already happened before its close.
    """
    entry = closes[start]
    tp = entry + side * tp_dist
    sl = entry - side * sl_dist
    end = min(start + 1 + timeout, len(closes))

    for i in range(start + 1, end):
        high, low = highs[i], lows[i]
        if side == LONG:
            hit_sl = low <= sl
            hit_tp = high >= tp
        else:
            hit_sl = high >= sl
            hit_tp = low <= tp
        if hit_sl:
            return sl, "sl"
        if hit_tp:
            return tp, "tp"
    return closes[end - 1], "timeout"


def sweep(candles, max_r=MAX_TP_R, step_r=STEP_R, entry_every=ENTRY_EVERY_N,
          stop_atr=STOP_ATR_MULT, timeout=TIMEOUT_CANDLES):
    """
    Sweep TP distances over the archive; returns one result row per R.

    Each row holds with-fee and zero-fee outcome counts and PnL so the
    fee wall is visible by comparison.
    """
    atrs = wilder_atr(candles)
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
    fee = fee_rate()
    rows = []
    steps = int(round(max_r / step_r))
    for step in range(1, steps + 1):
        tp_r = round(step * step_r, 4)
        stats = {
            "trades": 0, "wins": 0, "losses": 0, "timeouts": 0,
            "pnl": 0.0, "fees": 0.0, "gross_abs": 0.0,
            "pnl_nofee": 0.0, "wins_nofee": 0,
        }
        for start in range(ATR_PERIOD + 5, len(candles) - 1, entry_every):
            atr = atrs[start]
            if atr is None or atr <= 0:
                continue
            sl_dist = stop_atr * atr
            tp_dist = tp_r * sl_dist
            for side in (LONG, SHORT):
                entry = closes[start]
                exit_price, reason = _trade_outcome(
                    highs, lows, closes, start, side,
                    sl_dist, tp_dist, timeout,
                )
                move = side * (exit_price - entry)
                notional = entry + exit_price
                paid_fee = fee * notional
                stats["trades"] += 1
                stats["fees"] += paid_fee
                stats["gross_abs"] += abs(move)
                if reason == "timeout":
                    stats["timeouts"] += 1
                elif reason == "tp":
                    stats["wins"] += 1
                    stats["wins_nofee"] += 1
                else:
                    stats["losses"] += 1
                stats["pnl"] += move - paid_fee
                stats["pnl_nofee"] += move
        count = max(stats["trades"], 1)
        rows.append(
            {
                "tp_r": tp_r,
                "trades": stats["trades"],
                "win_rate": round(stats["wins"] / count * 100, 2),
                "win_rate_nofee": round(stats["wins_nofee"] / count * 100, 2),
                "timeouts": stats["timeouts"],
                "avg_pnl": stats["pnl"] / count,
                "avg_pnl_nofee": stats["pnl_nofee"] / count,
                "avg_fee": stats["fees"] / count,
                "fee_share_of_move": _fee_share(stats),
            }
        )
    return rows


def _fee_share(stats):
    """
    Mean fee as a share of mean |gross move|, the fee-wall metric.

    >100% means the round-trip fee exceeds the average trade's gross
    move — the scissors. Long/short netting must never enter this:
    only per-trade |move| magnitudes count.
    """
    if stats["gross_abs"] <= 0:
        return None
    return round(stats["fees"] / stats["gross_abs"] * 100, 1)


def print_report(symbol, rows, stop_atr=STOP_ATR_MULT, timeframe="1m"):
    print(f"\n=== {symbol} fee-geometry sweep "
          f"(SL={stop_atr} ATR14 on {timeframe}) ===")
    print(
        f"{'TPxR':>5} {'trades':>7} {'win%':>6} {'win%0fee':>8} "
        f"{'avgPnL':>9} {'avgPnL0fee':>10} {'avgFee':>8} {'fee/move%':>9}"
    )
    for row in rows:
        share = row["fee_share_of_move"]
        share_text = f"{share:.0f}%" if share is not None else "--"
        print(
            f"{row['tp_r']:>5} {row['trades']:>7} {row['win_rate']:>6.1f} "
            f"{row['win_rate_nofee']:>8.1f} {row['avg_pnl']:>9.5f} "
            f"{row['avg_pnl_nofee']:>10.5f} {row['avg_fee']:>8.5f} "
            f"{share_text:>9}"
        )


def _archive_path(symbol):
    return DATA_DIR / "candles" / symbol / "1m.json"


def run(symbols=("BTCUSD", "ETHUSD"), max_r=MAX_TP_R, step_r=STEP_R,
        stop_atr=STOP_ATR_MULT, timeframe="1m", timeout=TIMEOUT_CANDLES,
        entry_every=ENTRY_EVERY_N):
    for symbol in symbols:
        path = _archive_path(symbol)
        if not path.exists():
            print(f"no archive for {symbol}: {path}")
            continue
        import json

        candles = json.loads(path.read_text(encoding="utf-8"))
        if timeframe == "5m":
            from decision.risk.scalp_geometry import aggregate_5m_candles

            candles = aggregate_5m_candles(candles)
        rows = sweep(candles, max_r=max_r, step_r=step_r,
                     stop_atr=stop_atr, timeout=timeout,
                     entry_every=entry_every)
        print_report(symbol, rows, stop_atr=stop_atr, timeframe=timeframe)
        # Headline numbers.
        first_half = next(
            (r["tp_r"] for r in rows
             if r["fee_share_of_move"] is not None
             and r["fee_share_of_move"] <= 50),
            None,
        )
        first_profit = next(
            (r["tp_r"] for r in rows if r["avg_pnl"] > 0),
            None,
        )
        first_profit_nofee = next(
            (r["tp_r"] for r in rows if r["avg_pnl_nofee"] > 0),
            None,
        )
        price = candles[-1]["close"]
        round_trip_fee = 2 * fee_rate() * price
        atrs = wilder_atr(candles)
        valid = [a for a in atrs if a]
        median_sl = sorted(valid)[len(valid) // 2] * stop_atr
        fee_half_tp = 2 * round_trip_fee  # fee <= 50% of a winning move
        print(
            f"-> round-trip fee at price {price:g}: {round_trip_fee:.2f} "
            f"per 1.0 {symbol[:-3] if symbol.endswith('USD') else 'unit'}"
        )
        print(
            f"-> fee <= 50% of a WIN needs TP distance >= "
            f"{fee_half_tp:.2f} price units "
            f"(= {fee_half_tp / median_sl:.1f}R at the current "
            f"{median_sl:.2f}-unit SL distance)"
        )
        print(
            f"-> sweep: fee share <= 50% of avg move first at "
            f"TP = {first_half} R; with-fee expectancy positive first "
            f"at TP = {first_profit} R "
            f"(zero-fee baseline: {first_profit_nofee} R)"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default=None)
    parser.add_argument("--max-r", type=float, default=MAX_TP_R)
    parser.add_argument("--step-r", type=float, default=STEP_R)
    parser.add_argument("--stop-atr", type=float, default=STOP_ATR_MULT)
    parser.add_argument("--timeframe", default="1m", choices=("1m", "5m"))
    parser.add_argument("--timeout", type=int, default=TIMEOUT_CANDLES)
    parser.add_argument("--entry-every", type=int, default=ENTRY_EVERY_N)
    args = parser.parse_args()
    symbols = (args.symbol.upper(),) if args.symbol else ("BTCUSD", "ETHUSD")
    run(symbols=symbols, max_r=args.max_r, step_r=args.step_r,
        stop_atr=args.stop_atr, timeframe=args.timeframe,
        timeout=args.timeout, entry_every=args.entry_every)
    sys.exit(0)
