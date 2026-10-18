"""Which candle ranges actually contain DONCHIAN breakouts? (read-only audit)

The problem this attacks
------------------------
Donchian Breakout is BTC's only cell with a positive multi-round
expectancy, and it cannot reach the 20-trade verdict floor because it
fires too rarely. The reason it fires rarely has been measured but not
DECOMPOSED: of the genuine channel breakouts in a 200-bar probe, 25 of 26
were killed by one line --

    if stop_distance < self.MIN_STOP_FRACTION * close:  return ...

That single fee-wall test decides whether the strategy lives or starves,
and nobody knows WHICH bars it kills. It could be killing them uniformly
(the stop really is too tight everywhere, in which case the fix is a cost
model change and not a strategy change), or it could be killing them in a
narrow, identifiable band of conditions that the strategy could simply be
told to trade in. Those two worlds demand opposite responses, and right
now the config was tuned against a 200-bar probe -- a sample far too
small to tell them apart.

This tool answers it over the WHOLE archive by bucketing every genuine
breakout several ways and reporting, per bucket:

  * how many breakouts the bucket contains,
  * how many survive the fee wall,
  * the pass rate (viability),
  * how much of the total VIABLE signal the bucket owns (concentration),
  * and the realized R of a faithful stop/target walk on those survivors.

That last column is the point. "Where are the breakouts" is a curiosity.
"Where are the breakouts that clear costs AND make money" is a trade
selection rule with numbers attached.

Fidelity
--------
The channel test is imported from the strategy module, not reimplemented:
`_donchian` and MIN_STOP_FRACTION / STOP_ATR_MULT / TP_R are the live
values. If the strategy changes, this tool follows it automatically -- it
cannot silently report on a geometry the bot no longer trades. ATR is
Wilder-smoothed to match the indicator the strategy reads.

Usage
-----
    python -X utf8 -m tools.donchian_range_scan --symbol BTCUSD
    python -X utf8 -m tools.donchian_range_scan --symbol BTCUSD --by volatility
    python -X utf8 -m tools.donchian_range_scan --symbol BTCUSD --json out.json

TUNING MODE (added 2026-10-10, for the XRP Donchian)
----------------------------------------------------
    python -X utf8 -m tools.donchian_range_scan --symbol XRPUSD \
        --channels 20,34,55,89 --fee-wall 0.00472

`--channels` runs the same scan for several channel periods and prints
the comparison, which is how a channel period is chosen from the data
instead of from taste. `--fee-wall` OVERRIDES the wall the stop must
clear, because the strategy's own gate (`MIN_STOP_FRACTION`, 0.25%) is
LOOSER than the wall the risk module enforces on the same stop
(`decision.risk.fee_wall.min_stop_fraction(symbol)`, 0.472% at list
taker fees). A breakout that passes the 0.25% gate and then fails the
0.472% wall is a trade the engine widens or refuses downstream — so a
run whose numbers are going to be read as evidence should measure at
the wall it will actually be judged by.

Read-only: no export, no experiment registration, no round-folder writes.
Safe to run while a round is in flight.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("AEGIS_QUIET", "1")

from config.instruments import fee_rate  # noqa: E402
from strategy.donchian_breakout import (  # noqa: E402
    CHANNEL_PERIOD,
    MIN_STOP_FRACTION,
    STOP_ATR_MULT,
    TP_R,
    _donchian,
)

ATR_PERIOD = 14
DEFAULT_HORIZON = 240  # bars forward for the stop/target walk (swing-scale)


# ----------------------------------------------------------------------
# indicators
# ----------------------------------------------------------------------
def _atr_series(candles, period=ATR_PERIOD):
    """Wilder ATR for every candle. Index i is None until i >= period.

    Same smoothing the strategy's atr14 uses, so the fee-wall test here
    sees the same number the live strategy saw.
    """
    out = [None] * len(candles)
    prev_close = None
    tr_sum = 0.0
    for i, c in enumerate(candles):
        high = float(c["high"])
        low = float(c["low"])
        close = float(c["close"])
        if prev_close is None:
            tr = high - low
        else:
            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low - prev_close),
            )
        prev_close = close
        if i < period:
            tr_sum += tr
            if i == period - 1:
                out[i] = tr_sum / period
            continue
        if i == period:
            out[i] = (out[i - 1] * (period - 1) + tr) / period
            continue
        prev = out[i - 1]
        out[i] = (prev * (period - 1) + tr) / period
    return out


# Penetration-depth edges, in basis points of price past the channel edge.
# These are FIXED, not derived from the data: the point of the axis is to
# answer "how deep must a breakout be before it can pay for itself", and
# a data-fitted edge would answer a different question by construction.
DEPTH_EDGES_BPS = (5, 10, 20, 40, 80)


def _depth_band(bps):
    for i, e in enumerate(DEPTH_EDGES_BPS):
        if bps <= e:
            return i
    return len(DEPTH_EDGES_BPS)


DEPTH_LABELS = [
    f"<= {DEPTH_EDGES_BPS[0]}bps",
] + [
    f"{DEPTH_EDGES_BPS[i - 1]}-{DEPTH_EDGES_BPS[i]}bps"
    for i in range(1, len(DEPTH_EDGES_BPS))
] + [f"> {DEPTH_EDGES_BPS[-1]}bps"]


def _percentile_bands(values, bands):
    """Split a sorted value list into `bands` equal-count ranges.

    Equal-COUNT (not equal-width) so every bucket carries comparable
    statistical weight -- an equal-width split on a heavy-tailed ATR
    distribution would put 97% of bars in the first bucket and tell us
    nothing.
    """
    ordered = sorted(values)
    n = len(ordered)
    edges = []
    for i in range(1, bands):
        # -1 so that band i holds values strictly AFTER the edge: with
        # 100 values in 4 bands the edges must be 24/49/74, not 25/50/75,
        # or the first bucket swallows one extra value and the bands stop
        # being equal-count (26/25/25/24 instead of 25/25/25/25).
        edges.append(ordered[max(0, int(n * i / bands) - 1)])
    # de-duplicate degenerate edges so a bucket cannot be empty by tie
    deduped = []
    for e in edges:
        if not deduped or e > deduped[-1]:
            deduped.append(e)
    return deduped


def _band_index(value, edges):
    for i, e in enumerate(edges):
        if value <= e:
            return i
    return len(edges)


# ----------------------------------------------------------------------
# the scan
# ----------------------------------------------------------------------
def scan(
    candles,
    horizon=DEFAULT_HORIZON,
    vol_bands=5,
    price_bands=5,
    channel_period=CHANNEL_PERIOD,
    stop_atr_mult=STOP_ATR_MULT,
    fee_wall=None,
    symbol="BTCUSD",
):
    """Return (rows, meta). rows = one record per genuine breakout.

    ``channel_period`` / ``stop_atr_mult`` / ``fee_wall`` / ``symbol``
    are the tuning parameters (added 2026-10-10). All of them default to
    the live shared values, so every existing caller — and every number
    already written into docs/ROUND_CHANGES.md — is unchanged by their
    addition. ``fee_wall=None`` means the strategy's own gate; passing a
    fraction measures against a different wall (see the module docstring
    on why 0.472% is the wall an XRP run should be judged by).
    """
    atr = _atr_series(candles)
    warmup = channel_period + ATR_PERIOD + 5

    # Volatility/price bands are computed over the WHOLE archive so the
    # buckets describe the market, not the probe window.
    atr_pcts = [
        atr[i] / float(candles[i]["close"])
        for i in range(warmup, len(candles))
        if atr[i]
    ]
    closes = [float(c["close"]) for c in candles[warmup:]]
    vol_edges = _percentile_bands(atr_pcts, vol_bands)
    price_edges = _percentile_bands(closes, price_bands)
    lo, hi = min(closes), max(closes)

    fee_wall = MIN_STOP_FRACTION if fee_wall is None else float(fee_wall)
    taker_rt = 2.0 * fee_rate(symbol, "taker")  # round trip, both legs

    rows = []
    inside = 0
    no_atr = 0
    for i in range(warmup, len(candles)):
        # Only the tail can matter: _donchian reads the `period` candles
        # BEFORE the last one. Slicing the whole prefix (the first version
        # did) copies ~n/2 candles per bar — O(n^2) allocation over a 136k
        # archive to produce the same two numbers, which made a
        # multi-channel sweep unusable.
        window = candles[max(0, i - channel_period): i + 1]
        ch_high, ch_low = _donchian(window, channel_period)
        if ch_high is None or ch_low is None:
            continue
        close = float(candles[i]["close"])
        if close > ch_high:
            side = "BUY"
            level = ch_high
        elif close < ch_low:
            side = "SELL"
            level = ch_low
        else:
            inside += 1
            continue

        a = atr[i]
        if a is None or a <= 0:
            no_atr += 1
            continue

        # --- the exact fee-wall test the strategy runs ---
        stop_dist = max(stop_atr_mult * a, 0.75 * abs(close - level))
        passed = stop_dist >= fee_wall * close

        # --- faithful stop/target walk on the survivors ---
        realized_r = None
        if passed:
            stop = close - stop_dist if side == "BUY" else close + stop_dist
            target = close + TP_R * stop_dist if side == "BUY" else close - TP_R * stop_dist
            end = min(i + horizon, len(candles) - 1)
            outcome_r = None
            for j in range(i + 1, end + 1):
                hi = float(candles[j]["high"])
                lo = float(candles[j]["low"])
                if side == "BUY":
                    if lo <= stop:
                        outcome_r = -1.0
                        break
                    if hi >= target:
                        outcome_r = TP_R
                        break
                else:
                    if hi >= stop:
                        outcome_r = -1.0
                        break
                    if lo <= target:
                        outcome_r = TP_R
                        break
            if outcome_r is None:
                # unresolved at the horizon: mark out at the last close
                exit_px = float(candles[end]["close"])
                outcome_r = (
                    (exit_px - close) / stop_dist
                    if side == "BUY"
                    else (close - exit_px) / stop_dist
                )
            realized_r = outcome_r

        ts = int(candles[i]["time"])
        when = datetime.fromtimestamp(ts, tz=timezone.utc)
        atr_pct = a / close
        rows.append(
            {
                "time": ts,
                "date": when.strftime("%Y-%m-%d"),
                "hour": when.hour,
                "weekday": when.strftime("%a"),
                "side": side,
                "close": close,
                "atr_pct": atr_pct,
                "vol_band": _band_index(atr_pct, vol_edges),
                "price_band": _band_index(close, price_edges),
                # how far past the channel edge the close landed, in bps
                # of price -- depth, not just direction
                "penetration_bps": 1e4 * abs(close - level) / close,
                "depth_band": _depth_band(1e4 * abs(close - level) / close),
                "stop_frac": stop_dist / close,
                "passed": passed,
                "realized_r": realized_r,
            }
        )

    meta = {
        "symbol": symbol,
        "candles": len(candles),
        "evaluated": len(candles) - warmup,
        "warmup": warmup,
        "inside_channel": inside,
        "no_atr": no_atr,
        "breakouts": len(rows),
        "viable": sum(1 for r in rows if r["passed"]),
        "channel_period": channel_period,
        "min_stop_fraction": fee_wall,
        "stop_atr_mult": stop_atr_mult,
        "tp_r": TP_R,
        "taker_round_trip": taker_rt,
        "fee_share_of_stop": taker_rt / fee_wall,
        "horizon": horizon,
        "vol_bands": vol_bands,
        "vol_edges": vol_edges,
        "price_bands": price_bands,
        "price_edges": price_edges,
        "price_low": lo,
        "price_high": hi,
        "depth_edges_bps": list(DEPTH_EDGES_BPS),
        # the ATR leg alone would need ATR% >= MIN_STOP_FRACTION/STOP_ATR_MULT;
        # below that ONLY a deep penetration can widen the stop enough
        "atr_pct_needed_for_atr_leg": fee_wall / stop_atr_mult,
    }
    return rows, meta


# ----------------------------------------------------------------------
# reporting
# ----------------------------------------------------------------------
def _bucket(rows, keyfn, label):
    groups = defaultdict(list)
    for r in rows:
        groups[keyfn(r)].append(r)
    out = []
    for key, rs in groups.items():
        viable = [r for r in rs if r["passed"]]
        rs_r = [r["realized_r"] for r in viable if r["realized_r"] is not None]
        out.append(
            {
                "bucket": label(key),
                "breakouts": len(rs),
                "viable": len(viable),
                "pass_rate": len(viable) / len(rs) if rs else 0.0,
                "wins": sum(1 for x in rs_r if x > 0),
                "avg_r": sum(rs_r) / len(rs_r) if rs_r else None,
                "total_r": sum(rs_r),
            }
        )
    out.sort(key=lambda b: -b["viable"])
    return out


def _print_table(title, buckets, total_viable):
    print()
    print(f"  {title}")
    print(
        f"    {'bucket':<22}{'breakouts':>10}{'viable':>8}"
        f"{'pass%':>8}{'avgR':>8}{'share%':>8}"
    )
    for b in buckets:
        avg = f"{b['avg_r']:+.3f}" if b["avg_r"] is not None else "   n/a"
        share = 100.0 * b["viable"] / total_viable if total_viable else 0.0
        print(
            f"    {str(b['bucket']):<22}{b['breakouts']:>10}{b['viable']:>8}"
            f"{100 * b['pass_rate']:>7.1f}%{avg:>8}{share:>7.1f}%"
        )


def _parse_channels(raw):
    """'20,34,55' -> [20, 34, 55]; empty -> the shared channel period."""
    raw = str(raw or "").strip()
    if not raw:
        return [CHANNEL_PERIOD]
    periods = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        period = int(part)
        if period < 2:
            raise SystemExit(f"channel period {period} is not a channel")
        if period not in periods:
            periods.append(period)
    if not periods:
        return [CHANNEL_PERIOD]
    return periods


def _print_channel_sweep(runs, candles, args, wall):
    """The tuning table: which channel period pays per breakout it fires."""
    print("=" * 72)
    print(f"DONCHIAN CHANNEL SWEEP - {args.symbol} 1m (read-only)")
    print("=" * 72)
    print(f"archive      {len(candles)} candles")
    print(f"fee wall     stop must be >= {wall:.5f} of price")
    print(f"geometry     stop {STOP_ATR_MULT}xATR (or 0.75x penetration), "
          f"TP {TP_R}R, horizon {args.horizon} bars")
    header = (
        f"  {'channel':>8}{'breakouts':>11}{'viable':>8}{'pass%':>8}"
        f"{'avgR':>9}{'totalR':>9}{'R/breakout':>12}"
    )
    print()
    print(header)
    best = None
    for period, (rows, meta) in runs.items():
        rs = [
            r["realized_r"]
            for r in rows
            if r["passed"] and r["realized_r"] is not None
        ]
        total = sum(rs)
        avg = (sum(rs) / len(rs)) if rs else None
        breakouts = meta["breakouts"]
        per_break = (total / breakouts) if breakouts else 0.0
        pass_pct = (100.0 * meta["viable"] / breakouts) if breakouts else 0.0
        avg_text = f"{avg:+.3f}" if avg is not None else "n/a"
        print(
            f"  {period:>8}{breakouts:>11}{meta['viable']:>8}"
            f"{pass_pct:>7.1f}%{avg_text:>9}{total:>9.2f}{per_break:>12.4f}"
        )
        if meta["viable"] and (best is None or per_break > best[1]):
            best = (period, per_break, meta, rs)

    if best is None:
        print()
        print("  NO viable breakouts at any channel period tested.")
        return 0

    period, per_break, meta, rs = best
    wins = sum(1 for x in rs if x > 0)
    print()
    print(
        f"  best R per breakout: channel {period}  "
        f"viable {meta['viable']}/{meta['breakouts']}  "
        f"win {100.0 * wins / len(rs):.1f}%  totalR {sum(rs):+.2f}  "
        f"({per_break:+.4f} R per breakout fired)"
    )
    print()
    print("  R-per-breakout is the selection metric, not total R: a wider")
    print("  channel always carries more breakouts, so total R mostly measures")
    print("  how long the archive was. Per breakout is what has to clear the")
    print("  fee wall and beat the roster on the trades actually fired.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--limit", type=int, default=0, help="use only last N candles")
    ap.add_argument("--horizon", type=int, default=DEFAULT_HORIZON)
    ap.add_argument("--vol-bands", type=int, default=5)
    ap.add_argument("--price-bands", type=int, default=5)
    ap.add_argument("--by", default="all",
                    choices=["all", "volatility", "time", "price", "side", "depth"])
    ap.add_argument("--json", default="", help="also write full result here")
    ap.add_argument("--channels", default="",
                    help="comma-separated channel periods to compare, "
                         "e.g. 20,34,55,89 (default: the shared period)")
    ap.add_argument("--fee-wall", type=float, default=None,
                    help="fraction of price the stop must clear "
                         "(default: the strategy gate MIN_STOP_FRACTION; "
                         "the risk module's own wall is 0.00472)")
    args = ap.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print(f"no candles for {args.symbol}")
        return 1
    if args.limit:
        candles = candles[-args.limit:]

    wall = MIN_STOP_FRACTION if args.fee_wall is None else float(args.fee_wall)
    channels = _parse_channels(args.channels)
    runs = {}
    for period in channels:
        runs[period] = scan(
            candles,
            horizon=args.horizon,
            vol_bands=args.vol_bands,
            price_bands=args.price_bands,
            channel_period=period,
            fee_wall=wall,
            symbol=args.symbol,
        )

    if len(channels) > 1:
        return _print_channel_sweep(runs, candles, args, wall)

    rows, meta = runs[channels[0]]

    print("=" * 72)
    print(f"DONCHIAN RANGE SCAN - {args.symbol} 1m (read-only)")
    print("=" * 72)
    print(f"archive            {meta['candles']} candles, "
          f"{meta['evaluated']} evaluated after {meta['warmup']} warm-up")
    print(f"inside channel     {meta['inside_channel']}")
    print(f"GENUINE BREAKOUTS  {meta['breakouts']}")
    viable = meta["viable"]
    n_break = meta["breakouts"]
    if n_break:
        print(f"survive fee wall   {viable}  "
              f"({100.0 * viable / n_break:.1f}%)")
    else:
        print("survive fee wall   0")
    wall_source = (
        "override" if args.fee_wall is not None else "strategy gate"
    )
    print(f"fee wall           stop must be >= {meta['min_stop_fraction']:.4f} "
          f"of price ({wall_source})")
    print(f"                   -> the 1.5xATR leg alone needs ATR% >= "
          f"{meta['atr_pct_needed_for_atr_leg']:.5f} "
          f"({100 * meta['atr_pct_needed_for_atr_leg']:.3f}%); anything shallower "
          f"must be rescued by penetration depth")
    print(f"cost context       taker round trip {meta['taker_round_trip']:.5f} "
          f"= {100 * meta['fee_share_of_stop']:.1f}% of the minimum stop")
    print(f"horizon            {meta['horizon']} bars, TP {meta['tp_r']}R")

    if not rows:
        print("\nNO breakouts in this archive slice.")
        return 1

    total_viable = meta["viable"]
    vb, pb = args.vol_bands, args.price_bands
    axes = []

    if args.by in ("all", "volatility"):
        ve = meta["vol_edges"]
        axes.append((
            "BY VOLATILITY (ATR% equal-count bands, lowest first)",
            _bucket(
                rows,
                lambda r: r["vol_band"],
                lambda k: f"Q{k + 1} of {vb} "
                f"({ve[k - 1]:.5f}-{ve[k]:.5f})" if 0 < k < len(ve)
                else (f"Q1 (<= {ve[0]:.5f})" if k == 0
                      else f"Q{vb} (> {ve[-1]:.5f})"),
            ),
        ))
    if args.by in ("all", "time"):
        axes.append((
            "BY HOUR OF DAY (UTC)",
            _bucket(rows, lambda r: r["hour"], lambda k: f"{k:02d}:00"),
        ))
    if args.by in ("all", "price"):
        pe = meta["price_edges"]
        axes.append((
            "BY PRICE BAND (equal-count)",
            _bucket(
                rows,
                lambda r: r["price_band"],
                lambda k: f"{pe[k - 1]:,.0f}-{pe[k]:,.0f}" if 0 < k < len(pe)
                else (f"<= {pe[0]:,.0f}" if k == 0
                      else f"> {pe[-1]:,.0f}"),
            ),
        ))
    if args.by in ("all", "depth"):
        axes.append((
            "BY PENETRATION DEPTH (how far past the channel edge, bps)",
            _bucket(rows, lambda r: r["depth_band"], lambda k: DEPTH_LABELS[k]),
        ))
    if args.by in ("all", "side"):
        axes.append((
            "BY SIDE",
            _bucket(rows, lambda r: r["side"], lambda k: k),
        ))

    for title, buckets in axes:
        _print_table(title, buckets, total_viable)

    # concentration: how few buckets hold most of the viable signal?
    print()
    vol_buckets = _bucket(rows, lambda r: r["vol_band"], lambda k: k)
    cum = 0
    for k, b in enumerate(sorted(vol_buckets, key=lambda x: -x["viable"]), 1):
        cum += b["viable"]
        if total_viable and cum / total_viable >= 0.80:
            print(f"  80% of viable breakouts live in {k} of {vb} volatility "
                  f"bands (top {100.0 * k / vb:.0f}% of the distribution)")
            break

    if args.json:
        payload = {"meta": meta, "rows": rows}
        Path(args.json).write_text(
            json.dumps(payload, indent=2, default=str), encoding="utf-8"
        )
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
