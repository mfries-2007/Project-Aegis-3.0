"""Grid harness for tuning a research strategy's entry/exit attributes.

It reuses `tools.signal_probe._run_one` (same fee schedule, lot rounding,
one-position-at-a-time walk) and only overrides class attributes, so a
result here is directly comparable with the probe's published numbers.

    python -X utf8 -m tools.tune_entries --strategy xrp_ou --days 90 \
        --leverage 100 --sets "Z_ENTRY=2.4;Z_ENTRY=2.9"

    # several attributes per config:
    --sets "TREND_ABOVE=1.8,REVERT_BELOW=0.45;TREND_ABOVE=1.9,REVERT_BELOW=0.4"

Not the gate: this measures the SIGNAL after costs, not the app's exit
policy, regime gate or evidence layers.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

PAIRS = {
    "btc_ou": ("BTCUSD", "strategy.btc.ou_kalman", "BTCOUKalman"),
    "btc_garch": ("BTCUSD", "strategy.btc.garch_breakout", "BTCGARCHBreakout"),
    "eth_hawkes": ("ETHUSD", "strategy.eth.hawkes_burst", "ETHHawkesBurst"),
    "eth_vr": ("ETHUSD", "strategy.eth.variance_ratio", "ETHVarianceRatio"),
    "eth_ou": ("ETHUSD", "strategy.eth.ou_kalman", "ETHOUKalman"),
    "eth_ou_5m": (
        "ETHUSD",
        "strategy.eth.ou_kalman_5m",
        "ETHOUKalman5m",
    ),
    "xrp_ou": ("XRPUSD", "strategy.xrp.ou_kalman", "XRPOUKalman"),
    "xrp_range": ("XRPUSD", "strategy.xrp.range_expansion", "XRPRangeExpansion"),
    # Generic, symbol-agnostic roster: every one of these runs on any symbol
    # via --symbol. Defaulted to DOGEUSD because that is the fine-lot symbol
    # the 2026-11-11 measurement picked (5m median ATR 0.125% vs PAXG 0.061%,
    # and 100-unit lots leave a 3.65% sizeable stop against ETH's 1.24%).
    "gen_donchian": ("DOGEUSD", "strategy.donchian_breakout", "DonchianBreakoutStrategy"),
    "gen_keltner": ("DOGEUSD", "strategy.keltner_squeeze", "KeltnerSqueezeStrategy"),
    "gen_macd": ("DOGEUSD", "strategy.macd_momentum", "MACDMomentumStrategy"),
    "gen_rsi": ("DOGEUSD", "strategy.rsi_reversion", "RSIScalpReversionStrategy"),
    "gen_bbrsi": ("DOGEUSD", "strategy.bb_rsi_reversion", "BollingerRSIReversionStrategy"),
    "gen_adx": ("DOGEUSD", "strategy.adx_pullback", "ADXPullbackStrategy"),
    "gen_vwap": ("DOGEUSD", "strategy.vwap_band_scalp", "VWAPBandScalpStrategy"),
    "gen_squeeze": ("DOGEUSD", "strategy.squeeze_breakout", "SqueezeBreakoutStrategy"),
    "gen_breakout": ("DOGEUSD", "strategy.breakout", "BreakoutStrategy"),
    "gen_range": ("DOGEUSD", "strategy.range", "RangeStrategy"),
    "doge_wick": ("DOGEUSD", "strategy.doge.wick_reversion", "DOGEWickReversion"),
    "doge_regime": ("DOGEUSD", "strategy.doge.regime_reversion", "DOGERegimeReversion"),
    "doge_rsi": ("DOGEUSD", "strategy.doge.rsi_reversion", "DOGERSIReversion"),
    # Literal per-symbol books. Reaching these through a PAIRS key (rather than
    # gen_squeeze plus a --sets prefix on every block) keeps each cell to the
    # one attribute being varied, so a printed label names the only difference
    # from the book in the repo.
    "eth_squeeze": ("ETHUSD", "strategy.eth.squeeze_breakout", "ETHSqueezeBreakout"),
    "eth_rsi": ("ETHUSD", "strategy.eth.rsi_reversion", "ETHRSIReversion"),
    "btc_squeeze": ("BTCUSD", "strategy.btc.squeeze_breakout", "BTCSqueezeBreakout"),
}


def _load(key):
    import importlib

    symbol, module_name, class_name = PAIRS[key]
    module = importlib.import_module(module_name)
    return symbol, getattr(module, class_name)


def _anchored(cls, fee_mult=8.0, rr=2.0):
    """Keep a strategy's ENTRY, replace its EXIT with the fee-floor RR geometry.

    Entry quality is otherwise unmeasurable against the walls this project
    actually has: every roster mechanism aims at its own ATR target, which on
    DOGE 1m/5m sits far below the 0.944% fee floor, so its hit rate is the hit
    rate of a target the trade could not afford to reach.

    With --anchor the probe's win rate becomes the hit rate AT a fee-clearing
    target with the stop derived at RR 2. That is the number the filter
    (MIN_RR 2.0) and the lot wall require, so it is directly comparable across
    mechanisms.
    """

    from strategy.geometry import fit_stop_to_target
    from strategy.helpers import resolve_price, safe_dict
    from strategy.math_kernel import fee_floor

    class Anchored(cls):

        def evaluate(self, analysis):
            result = super().evaluate(analysis)
            if not isinstance(result, dict) or not result.get("valid"):
                return result

            info = safe_dict(analysis)
            price = resolve_price(info)
            side = result.get("side")
            if price is None or side not in ("BUY", "SELL"):
                return result

            target = fee_floor(price, fee_mult)
            stop = fit_stop_to_target(
                price, target, symbol=info.get("symbol"), rr=rr
            )

            out = dict(result)
            if stop is None:
                out.update(
                    valid=False,
                    side=None,
                    reason="Stop too wide for one lot at this balance",
                )
                return out

            sign = 1.0 if side == "BUY" else -1.0
            out["structural_sl"] = price - sign * stop
            out["structural_tp"] = price + sign * target
            return out

    return Anchored


def _regime_gated(cls, score_min):
    """Require strategy.regime.regime_score >= score_min before the entry runs.

    The reusable form of the filter that first made a DOGE book positive,
    applied to ANY roster mechanism: a below-par strategy can be re-measured
    with the same regime gate instead of being re-tuned from scratch, which is
    the difference between fixing a book and fitting a new one.
    """

    from strategy.regime import regime_score

    class Gated(cls):

        def evaluate(self, analysis):
            measured = regime_score(analysis)
            if measured is None or measured[0] < score_min:
                return {
                    "valid": False,
                    "strategy": getattr(self, "name", cls.__name__),
                    "side": None,
                    "confidence": 0,
                    "reason": "Regime score below threshold",
                }
            return super().evaluate(analysis)

    return Gated


def _stretch_gated(cls, min_atr, ema_period=50):
    """Refuse entries unless price sits at least min_atr ATRs from the EMA.

    The reusable form of the filter that made the DOGE RSI book work: its
    ENTRY threshold, not its exit geometry, was what the 0.944% target
    punished (10/90 RSI at a 1.2-ATR stretch measured PF 0.96; 5/95 at a
    3.5-ATR stretch measures PF 1.17). Wrapping a class lets any roster
    mechanism be re-measured under the SAME gate instead of being re-tuned
    from scratch -- which is the difference between fixing a book and fitting
    a new one.

    The measurement is |price - EMA{ema_period}| / ATR14 from the probe's
    indicator bundle. The period matters: the book that measured PF 1.17
    anchors on EMA50 (strategy.rsi_reversion.EMA_ANCHOR_PERIOD), so measuring
    another book against EMA20 would compare different quantities and blame
    the book for the ruler.
    A bar the bundle cannot measure is never silently widened: the signal
    passes through ungated and the caller sees its own numbers.
    """

    from strategy.helpers import resolve_price, safe_dict

    def _f(value):
        try:
            out = float(value)
        except (TypeError, ValueError):
            return None
        return out if out == out else None

    class Stretched(cls):

        def evaluate(self, analysis):
            result = super().evaluate(analysis)
            if not isinstance(result, dict) or not result.get("valid"):
                return result

            info = safe_dict(analysis)
            price = resolve_price(info)
            ind = safe_dict(info.get("indicators"))
            atr = _f(ind.get("atr14"))
            anchor = _f(ind.get(f"ema{ema_period}"))
            if price is None or atr is None or atr <= 0 or anchor is None:
                return result

            stretch = abs(price - anchor) / atr
            if stretch >= min_atr:
                return result

            out = dict(result)
            out.update(
                valid=False,
                side=None,
                reason=f"Stretch {stretch:.2f} ATR below {min_atr:g}",
            )
            return out

    return Stretched


def _parse_sets(raw):
    configs = []
    for block in (raw or "").split(";"):
        block = block.strip()
        if not block:
            continue
        spec = []
        for pair in block.split(","):
            name, _, value = pair.partition("=")
            value = value.strip()
            # --sets is typed by float(); a switch like RESAMPLE_MINUTES is
            # turned OFF with None and a flag with True/False, so accept those
            # literal words instead of dying inside float().
            if value.lower() in ("none", "null"):
                spec.append((name.strip(), None))
            elif value.lower() in ("true", "false"):
                spec.append((name.strip(), value.lower() == "true"))
            else:
                spec.append((name.strip(), float(value)))
        configs.append(spec)
    return configs


def main(argv=None):
    from config.instruments import fee_rate, lot_size
    from market_data.candle_service import CandleService
    from tools.signal_probe import WARMUP, _metrics, _run_one

    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", required=True, choices=sorted(PAIRS))
    parser.add_argument(
        "--symbol",
        default=None,
        help="run the strategy on a different symbol (cross-symbol test)",
    )
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--leverage", type=float, default=100.0)
    parser.add_argument("--balance", type=float, default=5.0)
    parser.add_argument("--risk", type=float, default=0.05)
    parser.add_argument("--sets", default="")
    parser.add_argument(
        "--anchor",
        action="store_true",
        help="keep the entry, impose a fee-floor target with an RR-2 stop",
    )
    parser.add_argument("--fee-mult", type=float, default=8.0)
    parser.add_argument("--rr", type=float, default=2.0)
    parser.add_argument(
        "--regime-gate",
        action="store_true",
        help="refuse entries whose continuous chop/volatility score is low",
    )
    parser.add_argument("--score-min", type=float, default=0.80)
    parser.add_argument(
        "--stretch-ema",
        type=int,
        default=50,
        choices=(20, 50),
        help="EMA period the stretch gate measures distance from (default 50, "
        "the anchor the winning DOGE book uses)",
    )
    parser.add_argument(
        "--stretch-min",
        type=float,
        default=None,
        help=(
            "refuse entries closer than this many ATRs to the EMA20 anchor; "
            "the gate that turned the DOGE RSI book from PF 0.96 into PF 1.17"
        ),
    )
    parser.add_argument(
        "--live-regime",
        action="store_true",
        help=(
            "label each bar with the engine's own regime classifier "
            "(TRENDING_BULL/RANGING/...) instead of stamping RANGING on every "
            "bar. Use this to measure what the LIVE gate would actually allow; "
            "the default stamp measures a market that does not exist."
        ),
    )
    parser.add_argument(
        "--halves",
        action="store_true",
        help="print the pooled book's first/second half nets",
    )
    parser.add_argument(
        "--leg",
        choices=("taker", "maker"),
        default="taker",
        help=(
            "execution leg for BOTH entry and exit. Maker is the resting-order "
            "model the forward cells already use; it sets the round trip the "
            "fee wall is measured against, not just the probe's fee line."
        ),
    )
    parser.add_argument(
        "--round-trip",
        type=float,
        default=None,
        help="override the round-trip fee fraction (e.g. 0.000472)",
    )
    parser.add_argument(
        "--resolution",
        default="1m",
        help=(
            "candle size to signal on. The fee floor is a percentage of "
            "price, so a coarser bar carries a larger move and the same "
            "floor becomes reachable -- measured 2026-11-10: XRP's 1m "
            "Kalman forecast is 0.36x the 8x floor at the median, which is "
            "why that book never fires."
        ),
    )
    parser.add_argument(
        "--max-hold",
        type=int,
        default=None,
        help="bar cap per trade; scale it with --resolution (240 1m bars = 4h)",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=None,
        help=(
            "bars of history handed to each evaluate() call. The probe defaults "
            "to 200, which is enough for a 1m book but silently kills any "
            "book that RESAMPLES: a 15m squeeze needs 35 fifteen-minute bars = "
            "525 one-minute candles, so at 200 every cell measured 0 trades "
            "(2026-11-12). The live scanner hands 1000 minutes of history "
            "(config.analysis_timeframe.window_minutes), so a measurement "
            "should pass at least that: --warmup 1500 for 15m resampling."
        ),
    )
    args = parser.parse_args(argv)

    symbol, cls = _load(args.strategy)
    symbol = args.symbol or symbol
    if args.anchor:
        cls = _anchored(cls, args.fee_mult, args.rr)
    if args.regime_gate:
        cls = _regime_gated(cls, args.score_min)
    if args.stretch_min is not None:
        cls = _stretch_gated(cls, args.stretch_min, args.stretch_ema)
    if args.live_regime or args.max_hold or args.warmup:
        import tools.signal_probe as probe

        if args.live_regime:
            probe.REGIME_MODE = "live"

        if args.max_hold:
            probe.MAX_HOLD = args.max_hold
        if args.warmup:
            probe.WARMUP = args.warmup
    rows = CandleService().load(symbol=symbol, resolution=args.resolution)
    window = [r for r in rows if r["time"] >= rows[-1]["time"] - args.days * 86400]
    days = (window[-1]["time"] - window[WARMUP]["time"]) / 86400
    fee = fee_rate(symbol, args.leg) * 2
    if args.round_trip:
        fee = float(args.round_trip)
    # The fee WALL is a percentage of price, so a maker leg does not merely
    # shrink the probe's cost line: it moves the target the geometry aims at
    # (0.944% at 8x taker -> 0.378% at 8x maker) and the stop derived from it.
    # Both modules read their constant at call time, so this is enough.
    import strategy.geometry as _geometry
    import strategy.math_kernel as _math

    _geometry.ROUND_TRIP_FEE = fee
    _math.ROUND_TRIP_FEE = fee
    lot = lot_size(symbol)

    configs = _parse_sets(args.sets) or [[]]
    for spec in configs:
        strategy = cls()
        label = ",".join(f"{k}={v:g}" for k, v in spec) or "(defaults)"
        for name, value in spec:
            if not hasattr(strategy, name):
                raise SystemExit(f"{cls.__name__} has no attribute {name}")
            setattr(strategy, name, value)
        trades, small = _run_one(
            symbol,
            strategy,
            window,
            balance=args.balance,
            leverage=args.leverage,
            risk_pct=args.risk,
            fee_rate=fee,
            lot=lot,
        )
        m = _metrics(trades, days)
        pf = m["profit_factor"]
        pf_text = f"{pf:6.2f}" if isinstance(pf, (int, float)) else "  None"
        share = m["fee_share_of_gross_pct"]
        share_text = f"{share:6.1f}%" if isinstance(share, (int, float)) else "   n/a"
        print(
            f"{args.strategy:11} {label:42} trades={m['trades']:4} "
            f"({m['trades_per_day']:5.2f}/d) WR={m['win_rate']:5.1f}% "
            f"net={m['net']:9.3f} PF={pf_text} fee/gross={share_text} "
            f"unsized={small}",
            flush=True,
        )
        if args.halves and trades:
            stamps = sorted(t["time"] for t in trades)
            cut = stamps[len(stamps) // 2]
            first = [t for t in trades if t["time"] < cut]
            second = [t for t in trades if t["time"] >= cut]
            print(
                f"    halves: first n={len(first)} "
                f"net={sum(t['net'] for t in first):+.3f} | "
                f"second n={len(second)} "
                f"net={sum(t['net'] for t in second):+.3f}",
                flush=True,
            )


if __name__ == "__main__":
    main()
