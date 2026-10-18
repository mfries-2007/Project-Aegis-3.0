"""
Replay REAL strategy candidates over REAL candles.

    python -X utf8 -m tools.maker_candidate_replay --symbol BTCUSD --bars 400

WHY THIS EXISTS
---------------
tools/maker_floor_ab.py needs candidates to measure against, and the
obvious source -- synthesising a stop from the bar's ATR -- is worthless
here. A stop built as ``k x ATR`` is almost always WIDER than any fee
floor, so it lands outside the band the maker floor moves and the
comparison answers a question nobody asked. The three floors in play are
0.1888% / 0.3304% / 0.4720%; a candidate only distinguishes them if its
stop distance sits INSIDE that band.

The candidates that actually distinguish them are the ones the strategies
emit as ``structural_sl``, because those come from swing structure, band
edges and pullback lows -- distances set by the chart, not by an ATR
multiplier. And the strategies are permitted to emit them that tight:
every strategy's own floor is MIN_STOP_FRACTION = 0.0025 (0.25%), which
is BELOW even the true maker-entry floor of 0.3304%. So the band is
genuinely populated, and decision/decision_engine.py:536 is genuinely the
binding gate on it.

So this module drives the real StrategyEngine over the real candle
archive and returns what the strategies actually emitted.

THE ANALYSIS DICT
-----------------
Built here with the project's own indicator functions (indicators/*.py),
not with re-derived math, so the numbers the strategies score themselves
against are the project's numbers. StrategyEngine.evaluate() is the real
orchestrator -- roster gating, per-mode enablement, regime multipliers,
confidence floors and the per-symbol parameter moulding all run, because
those gates decide which candidates exist in the first place and a
replay that skipped them would count candidates the live engine never
sees.

Regime is derived from the same ADX/ATR/trend inputs the live path uses
(decision/market_regime.py) with ``structure`` stubbed to no BOS/CHoCH,
which is the CONSERVATIVE direction: a live BOS promotes a bar to
TRENDING and TRENDING attracts different strategies, so this replay can
only under-count, never invent. Every count here is a lower bound on
what the live engine sees.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from indicators.adx import adx as adx_of          # noqa: E402
from indicators.atr import atr as atr_of          # noqa: E402
from indicators.bollinger import bollinger         # noqa: E402
from indicators.ema import ema                     # noqa: E402
from indicators.macd import macd as macd_of        # noqa: E402
from indicators.rsi import rsi as rsi_of          # noqa: E402
from indicators.vwap import vwap                   # noqa: E402

CANDLE_DIR = Path("data/candles")

# A candle history long enough that the longest channel/lookback in the
# roster is warm. Donchian wants CHANNEL_PERIOD + 15; Keltner/BB/RSI want
# 20-26; ADX needs 2x14. 60 covers every strategy in the roster with
# room, and the replay skips bars below it rather than counting
# "Need more candles" as a decision.
WARMUP_BARS = 60


def load_candles(symbol, timeframe="5m"):
    """Real archived candles, oldest first."""
    path = CANDLE_DIR / symbol.upper() / f"{timeframe}.json"
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        for key in ("candles", "data", "bars"):
            if isinstance(raw.get(key), list):
                return raw[key]
        raise ValueError(f"{path} has no candle list")
    return raw


def _trend(candles, price, adx_value):
    """
    The coarse trend label strategies branch on.

    Live this arrives pre-computed from the higher-timeframe analysis
    service; here it is derived from the same primitives that service
    feeds on, so it moves with the tape instead of being a constant.
    """
    fast = ema(candles, 20)
    slow = ema(candles, 50)
    if fast is None or slow is None:
        return "SIDEWAYS"
    if fast > slow and adx_value is not None and adx_value >= 25:
        return "UPTREND"
    if fast < slow and adx_value is not None and adx_value >= 25:
        return "DOWNTREND"
    return "SIDEWAYS"


def _regime(adx_value, trend):
    """
    decision/market_regime.py's ladder, with structure stubbed empty.

    A live BOS lifts the label to TRENDING; leaving bos/choch false keeps
    this at DEVELOPING/RANGING, which is the honest floor rather than the
    flattering one. Under-counting is the safe direction for a tool whose
    job is to justify admitting MORE trades.
    """
    if adx_value is None:
        return "UNKNOWN"
    if adx_value >= 35:
        return "TRENDING"
    if adx_value >= 25 and trend != "SIDEWAYS":
        return "DEVELOPING"
    return "RANGING"


def build_analysis(candles, symbol, trade_mode="SCALP"):
    """The analysis mapping a strategy scores itself against."""
    indicators = {
        "atr14": atr_of(candles),
        "adx14": adx_of(candles),
        "rsi14": rsi_of(candles),
        "bollinger": bollinger(candles),
        "macd": macd_of(candles),
        "vwap": vwap(candles),
    }
    indicators["ema20"] = ema(candles, 20)
    indicators["ema50"] = ema(candles, 50)

    price = float(candles[-1]["close"])
    trend = _trend(candles, price, indicators["adx14"])

    return {
        "symbol": symbol.upper(),
        "price": price,
        "candles": list(candles),
        "indicators": indicators,
        "trend": trend,
        "regime": _regime(indicators["adx14"], trend),
        "trade_mode": trade_mode,
        "structure": {},
        "premium_discount": {},
        "supply_demand": {},
        "order_block": {},
        "fvg": {},
        "liquidity_sweep": {},
        "bos": False,
        "choch": False,
        "backtest": False,
        "volume": {},
    }


def replay(symbol="BTCUSD", timeframe="5m", bars=None, trade_mode="SCALP",
           stride=1, emission_only=True):
    """
    Every candidate the real roster emits, oldest bar first.

    EMISSION LEVEL (default)
    ------------------------
    Each enabled strategy is called directly and anything that carries
    ``structural_sl`` + ``structural_tp`` is recorded, together with
    whether the strategy itself marked it ``valid``.

    This is the right population to measure a fee FLOOR against. The
    wall is geometric -- it reads ``structural_sl`` and nothing else --
    and the strategies' own floor is MIN_STOP_FRACTION = 0.0025, which
    sits BELOW the maker-entry floor of 0.3304%. So the strategies
    genuinely emit candidates inside the band the maker floor moves,
    and those candidates exist on the tape whether or not a
    confidence gate downstream likes them. Gating the population by
    confidence BEFORE measuring the floor would throw away exactly the
    rows that distinguish 0.3304% from 0.4720%, and the tool would
    report zero for both -- the circularity that made the previous
    version of this measurement worthless.

    ENGINE LEVEL (``emission_only=False``)
    --------------------------------------
    Falls back to ``StrategyEngine.evaluate`` and reads
    ``result["candidates"]`` -- every survivor on the bar, not just the
    engine's chosen winner, because winner-selection is by confidence
    and is orthogonal to the fee wall. Every gate has run: roster,
    mode-scoped enablement, regime alignment, regime multiplier,
    confidence floor, ML / evidence / decay dampeners.

    The two levels are reported side by side so the funnel is visible:
    how many geometries exist, versus how many survive to be gated.

    ``stride`` steps the bar index. The full archive is thousands of
    bars; stepping by 3 still leaves hundreds of candidates while
    cutting runtime. It changes WHICH bars are sampled, never the
    arithmetic on a sampled bar, so the stop-distance distribution is
    unbiased -- only the absolute counts scale with the stride and are
    reported per stride.
    """
    from config.strategy_config import is_strategy_enabled
    from strategy.registry import base_strategy_name, classes_for_symbol

    candles = load_candles(symbol, timeframe)
    total = len(candles)
    if bars:
        candles = candles[-bars:]
        total = len(candles)
    start = max(WARMUP_BARS, 0)

    emitted = []
    engine = None
    if not emission_only:
        from strategy.strategy_engine import StrategyEngine
        engine = StrategyEngine(symbol=symbol.upper())

    for index in range(start, len(candles), max(int(stride), 1)):
        window = candles[max(0, index - 200): index + 1]
        analysis = build_analysis(window, symbol, trade_mode=trade_mode)

        if engine is not None:
            result = engine.evaluate(analysis, symbol=symbol.upper())
            rows = (result.get("candidates") or []) if result else []
        else:
            rows = []
            for instance in classes_for_symbol(symbol.upper()):
                gate_name = base_strategy_name(instance.name)
                if not is_strategy_enabled(
                    symbol.upper(), gate_name, trade_mode
                ):
                    continue
                row = instance.evaluate(analysis)
                if not row:
                    continue
                row = dict(row)
                row.setdefault("strategy", instance.name)
                rows.append(row)

        for candidate in rows:
            sl = candidate.get("structural_sl")
            tp = candidate.get("structural_tp")
            if sl is None or tp is None:
                continue
            emitted.append({
                "bar": index,
                "time": window[-1].get("time"),
                "price": analysis["price"],
                "strategy": candidate.get("strategy"),
                "valid": bool(candidate.get("valid")),
                "side": candidate.get("side"),
                "confidence": candidate.get("confidence"),
                "structural_sl": float(sl),
                "structural_tp": float(tp),
                "rest_level": candidate.get("rest_level"),
                "stop_frac": abs(analysis["price"] - float(sl)) / analysis["price"],
                "tp_frac": abs(float(tp) - float(sl)) / abs(float(sl)),
            })

    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "trade_mode": trade_mode,
        "emission_only": bool(emission_only),
        "candles": total,
        "stride": int(stride),
        "bars_evaluated": len(range(start, len(candles), max(int(stride), 1))),
        "candidates": emitted,
    }


def band_histogram(candidates, edges=None):
    """
    How many candidates fall in each fee-floor band.

    ``edges`` are stop fractions as fractions of price, ascending. The
    default brackets are the three floors this project actually argues
    about -- the naive 2x-maker floor (wrong: it prices the exit as
    maker), the honest maker-entry floor at p=1, and the legacy taker
    floor -- plus a catch-all "narrower than any floor" bucket, because
    candidates below 0.1888% are dead under every configuration and
    hiding them would overstate what any floor admits.
    """
    if edges is None:
        edges = [0.0, 0.001888, 0.003304, 0.004720, 1.0]
    counts = [0] * (len(edges) - 1)
    for candidate in candidates:
        frac = candidate["stop_frac"]
        for index in range(len(counts)):
            if edges[index] <= frac < edges[index + 1]:
                counts[index] += 1
                break
        else:
            counts[-1] += 1
    return list(zip(edges[:-1], edges[1:], counts))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Replay real strategy candidates over real candles.")
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--timeframe", default="5m")
    parser.add_argument("--bars", type=int, default=600)
    parser.add_argument("--stride", type=int, default=5)
    parser.add_argument("--mode", default="SCALP")
    parser.add_argument(
        "--engine-level", action="store_true",
        help="apply the engine's confidence/regime gates, not just emission")
    args = parser.parse_args(argv)

    result = replay(
        symbol=args.symbol,
        timeframe=args.timeframe,
        bars=args.bars,
        trade_mode=args.mode,
        stride=args.stride,
        emission_only=not args.engine_level,
    )
    cands = result["candidates"]
    level = "engine" if result["emission_only"] is False else "emission"
    print(
        f"{result['symbol']} {result['timeframe']} {result['trade_mode']} "
        f"[{level}]: {result['bars_evaluated']} bars evaluated, "
        f"{len(cands)} structural candidates"
    )
    if not cands:
        print("  (no candidate geometry on this slice)")
        return 0
    fracs = sorted(c["stop_frac"] for c in cands)
    for name, value in (
        ("min", fracs[0]),
        ("p10", fracs[len(fracs) // 10]),
        ("median", fracs[len(fracs) // 2]),
        ("p90", fracs[len(fracs) * 9 // 10]),
        ("max", fracs[-1]),
    ):
        print(f"  stop_frac {name:>6}: {value * 100:.4f}%")
    print("  bands:")
    for low, high, count in band_histogram(cands):
        print(f"    [{low * 100:.4f}%, {high * 100:.4f}%) -> {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
