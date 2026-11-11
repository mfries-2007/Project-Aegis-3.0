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
}


def _load(key):
    import importlib

    symbol, module_name, class_name = PAIRS[key]
    module = importlib.import_module(module_name)
    return symbol, getattr(module, class_name)


def _parse_sets(raw):
    configs = []
    for block in (raw or "").split(";"):
        block = block.strip()
        if not block:
            continue
        spec = []
        for pair in block.split(","):
            name, _, value = pair.partition("=")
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
    args = parser.parse_args(argv)

    symbol, cls = _load(args.strategy)
    symbol = args.symbol or symbol
    if args.max_hold:
        import tools.signal_probe as probe

        probe.MAX_HOLD = args.max_hold
    rows = CandleService().load(symbol=symbol, resolution=args.resolution)
    window = [r for r in rows if r["time"] >= rows[-1]["time"] - args.days * 86400]
    days = (window[-1]["time"] - window[WARMUP]["time"]) / 86400
    fee = fee_rate(symbol, "taker") * 2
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


if __name__ == "__main__":
    main()
