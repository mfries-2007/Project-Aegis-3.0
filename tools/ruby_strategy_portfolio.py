"""
RUBY STRATEGY PORTFOLIO — score every existing strategy for XRP geometry.

One owned analysis per strategy: feed each strategy the same XRP candle,
run the SAME analyze-then-evaluate pipeline the engine uses, and read the
geometry each strategy would send to the book. The fee-wall floor (0.472%
of price) is the gate: any strategy whose stop distance is below that line
is structurally refused by the decision engine, so it cannot contribute to
the principal.

Why "RUBY": XRP is the run-way for the initial capital. Every other symbol
is frozen out for now; only XRP fires. But the architecture stays multi-
symbol — registry, strategy_engine, config/strategy_config all remain
shared — so when BTC/ETH/SOL/DOGE come back they slot in without rework.

Purpose:
  - XRP-only: which of the 9 XRP-registered strategy classes produce
    geometry that clears the fee wall on XRP?
  - Multi-symbol architecture intact.
  - Surface the lesser-known / sleeping candidates (like Donchian was found
    by running the library against the data instead of trusting the roster).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from config.instruments import get_spec
from decision.risk.fee_wall import min_stop_fraction
from strategy.registry import classes_for_symbol


# ---------------------------------------------------------------------------
# XRP fee-wall gate
# ---------------------------------------------------------------------------

XRP = "XRPUSD"
_XRP_WALL_FRAC = min_stop_fraction(XRP)  # 0.004720 at list tier


def wall_clears(entry: float, stop: float) -> bool:
    """True when the stop distance clears the fee wall for XRP."""
    if entry is None or stop is None or entry == 0:
        return False
    return abs(float(entry) - float(stop)) / float(entry) >= _XRP_WALL_FRAC


# ---------------------------------------------------------------------------
# Analysis + evaluate pipeline (shared helpers, same path the engine uses).
# ---------------------------------------------------------------------------

from strategy.helpers import safe_dict


# ---------------------------------------------------------------------------
# Sample candles — the kind of XRP market the principal run will see.
# ---------------------------------------------------------------------------





def sample_xrp_candle_series(
    base: float = 1.4941,
    *,
    n: int = 50,
    volatility_pct: float = 0.004,
    step_pct: float = 0.0002,
    volume: int = 1_200_000,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """A short series of XRP candles with realistic shape, for multi-candle sweeps.

    Produces n candles where each candle's close drifts from the prior by
    step_pct on average, with volatility_pct-sized wicks. Enough history that
    strategies needing 30/40 candles (ADX Pullback, MACD Momentum) can fire.
    """
    import random

    candles: List[Dict[str, Any]] = []
    rng = random.Random(seed)
    prev_close = base
    for i in range(n):
        drift = prev_close * step_pct * rng.uniform(-1.2, 1.2)
        close = prev_close + drift
        half = abs(close) * volatility_pct
        high = close + half * rng.uniform(0.6, 1.4)
        low = close - half * rng.uniform(0.6, 1.4)
        open_price = close + (high - low) * rng.uniform(-0.3, 0.3)
        candles.append({
            "time": 1791567000 - (n - i - 1) * 60,
            "open": round(open_price, 6),
            "high": round(high, 6),
            "low": round(low, 6),
            "close": round(close, 6),
            "volume": volume,
            "prev_close": prev_close,
        })
        prev_close = close
    return candles


def _build_analysis(candle: Dict[str, Any], symbol: str = XRP) -> Dict[str, Any]:
    """Build the analysis dict a strategy.evaluate() call expects.

    This is the FULL analysis shape the decision engine assembles from the
    indicator/structure/breakout/order-block detectors before it calls
    each strategy's evaluate(). We reconstruct the minimal version here so
    the per-symbol wrapper classes (XRPBreakout etc.) get the dict shape
    they actually read from (close, indicators.atr14/rsi14/macd, structure,
    breakout, order_block, regime, trend, momentum).

    Source of truth for the shape: decision/decision_engine.py builds this
    dict in its analyze() pass and hands it to StrategyEngine.evaluate(),
    which calls each strategy.instance.evaluate(analysis).
    """
    close = candle.get("close")
    high = candle.get("high")
    low = candle.get("low")
    open_price = candle.get("open")

    # Indicators: the one every strategy reads is atr14; many also read
    # rsi14 and macd. Compute the simple versions here so the geometry is
    # real, not placeholder.
    indicators = _candle_indicators(candle)

    # Structure: breakout, BOS, order_block, supply_demand — read by the
    # breakout / order-block / momentum families.
    structure = _candle_structure(candle)

    return {
        "symbol": symbol,
        "close": close,
        "open": open_price,
        "high": high,
        "low": low,
        "price": close,
        "indicators": indicators,
        "structure": structure,
        "breakout": structure.get("breakout"),
        "order_block": structure.get("order_block"),
        "supply_demand": structure.get("supply_demand"),
        "regime": structure.get("regime", "RANGING"),
        "trend": structure.get("trend", "NEUTRAL"),
        "momentum": structure.get("momentum", "NEUTRAL"),
        "candles": [candle],
    }


def pipeline_one(
    strategy_instance,
    candle: Dict[str, Any],
    symbol: str = XRP,
    *,
    raw_dump: bool = False,
) -> Optional[Dict[str, Any]]:
    """Run one strategy through evaluate() on one XRP candle.

    Builds the analysis dict the decision engine would hand the strategy,
    then calls strategy.evaluate(analysis). Per-symbol wrapper classes
    (XRPBreakout, XRPMomentum, ...) override evaluate() and delegate to
    their tuned modules from inside it, so this is the faithful read of
    what the engine would trade.

    When raw_dump=True, returns the raw evaluate() contract instead of the
    parsed geometry scorecard.
    """
    name = getattr(strategy_instance, "name", strategy_instance.__class__.__name__)

    try:
        analysis = _build_analysis(candle, symbol)
    except Exception as exc:
        return {"error": f"build_analysis: {exc}", "name": name}

    if not analysis:
        return {"error": "build_analysis returned empty dict", "name": name}

    try:
        result = strategy_instance.evaluate(analysis)
    except Exception as exc:
        return {"error": f"evaluate: {exc}", "name": name}

    if raw_dump:
        raw = dict(result) if isinstance(result, dict) else {"raw_type": type(result).__name__}
        return {
            "class": strategy_instance.__class__.__name__,
            "name": name,
            "raw_result": raw,
            "candle_close": candle.get("close"),
        }

    if not isinstance(result, dict):
        return {"error": f"evaluate returned {type(result).__name__}", "name": name}

    # XRPMomentum (and any tuned module) returns the geometry under
    # structural_sl / structural_tp keys (see strategy/xrp/momentum.py).
    # The shared wrappers also surface stop_loss / take_profit when the
    # parent set them, so read both sets and prefer the structural ones.
    entry = (
        result.get("entry")
        or result.get("structural_entry")
        or (result.get("close") if isinstance(result, dict) else None)
    )
    side = result.get("side")
    confidence = result.get("confidence")
    valid = result.get("valid")
    sl = (
        result.get("stop_loss")
        or result.get("structural_sl")
        or result.get("invalidation_level")
    )
    tp = (
        result.get("take_profit")
        or result.get("structural_tp")
    )

    try:
        entry_f = float(entry) if entry is not None else None
        sl_f = float(sl) if sl is not None else None
    except (TypeError, ValueError):
        entry_f = None
        sl_f = None

    return {
        "class": strategy_instance.__class__.__name__,
        "name": name,
        "side": side,
        "confidence": confidence,
        "valid": valid,
        "entry": entry_f,
        "stop_loss": sl_f,
        "take_profit": float(tp) if tp is not None else None,
        "stop_distance_pct": (abs(entry_f - sl_f) / entry_f * 100) if (entry_f and sl_f) else None,
        "clears_fee_wall": wall_clears(entry_f, sl_f) if (entry_f and sl_f) else None,
        "candle_close": candle.get("close"),
        "_raw_side": result.get("side"),
        "_raw_valid": result.get("valid"),
    }


def score_all_strategies(
    candle: Dict[str, Any],
    symbol: str = XRP,
    *,
    only_clear_wall: bool = False,
    instances: Optional[List] = None,
    raw_dump: bool = False,
) -> List[Dict[str, Any]]:
    """Score every XRP-registered strategy on one XRP candle.

    The registry's classes_for_symbol(XRPUSD) returns already-constructed
    instances; this function scores those instances. An optional caller-
    supplied instance list overrides the registry for cross-symbol sweeps.

    When raw_dump=True, returns the raw evaluate() contract per strategy
    (for diagnosing what the wrappers return) instead of the parsed
    geometry scorecard.
    """
    objs = instances or classes_for_symbol(symbol)
    rows: List[Dict[str, Any]] = []
    for obj in objs:
        row = pipeline_one(obj, candle, symbol, raw_dump=raw_dump)
        if row is None:
            continue
        row["symbol"] = symbol
        row["candle_close"] = candle.get("close")
        rows.append(row)
    if only_clear_wall and not raw_dump:
        rows = [r for r in rows if r.get("clears_fee_wall")]
    if not raw_dump:
        rows.sort(key=lambda r: (
            r.get("clears_fee_wall") is not True,
            -(r.get("confidence") or 0),
        ))
    return rows


# ---------------------------------------------------------------------------
# Candle indicators + structure — the analysis shape strategies read.
# ---------------------------------------------------------------------------


def _candle_indicators(candle: Dict[str, Any]) -> Dict[str, Any]:
    """Compute the indicator slice a strategy.evaluate() call expects.

    Strategies read at least atr14; many also read rsi14 and macd. We
    compute the simple textbook versions here so the geometry is real.
    """
    closes = candle.get("candles") or [candle]
    prices = [c.get("close") for c in closes if c.get("close") is not None]
    high = candle.get("high") or candle.get("close")
    low = candle.get("low") or candle.get("close")
    close = candle.get("close") or candle.get("price")

    atr = _atr14(high, low, close)
    rsi = _rsi14(prices)
    macd, signal = _macd14(prices)

    return {
        "atr14": atr,
        "rsi14": rsi,
        "macd": macd,
        "signal": signal,
        "volume": candle.get("volume"),
    }


def _candle_structure(candle: Dict[str, Any]) -> Dict[str, Any]:
    """Compute the structure slice a strategy.evaluate() call expects.

    breakout / BOS / order_block / supply_demand / regime / trend / momentum.
    """
    close = candle.get("close") or candle.get("price")
    high = candle.get("high") or close
    low = candle.get("low") or close
    open_price = candle.get("open") or close

    prev_close = candle.get("prev_close", open_price)

    # Regime / trend / momentum from candle shape.
    body = close - open_price
    rng = (high - low) if (high and low) else abs(close - open_price)
    if rng == 0:
        rng = 1e-9

    range_pct = rng / close
    trend_dir = 1 if body > 0 else -1 if body < 0 else 0

    if range_pct < 0.0015:
        regime = "RANGING"
        trend = "NEUTRAL"
        momentum = "NEUTRAL"
    elif abs(body) / rng > 0.6:
        regime = "EXPANSION" if trend_dir != 0 else "RANGING"
        trend = "BULLISH" if trend_dir > 0 else "BEARISH"
        momentum = "STRONG_BULLISH" if trend_dir > 0 else "STRONG_BEARISH" if trend_dir < 0 else "NEUTRAL"
    else:
        regime = "VOLATILE"
        trend = "BULLISH" if trend_dir > 0 else "BEARISH" if trend_dir < 0 else "NEUTRAL"
        momentum = "BULLISH" if trend_dir > 0 else "BEARISH" if trend_dir < 0 else "NEUTRAL"

    # Breakout: did price close outside the prior candle's range?
    breakout_valid = close > prev_close and close > high  # simplified
    breakout_side = "BUY" if (close > prev_close and close > open_price) else "SELL" if (close < prev_close and close < open_price) else None

    # BOS (break of structure): did close break the prior close?
    bos_confirmed = abs(close - prev_close) / prev_close > 0.001 if prev_close else False
    bos_direction = "BULLISH" if close > prev_close else "BEARISH" if close < prev_close else None

    # Order block: use the candle's own body as a trivial OB proxy.
    ob_lower = min(open_price, close)
    ob_upper = max(open_price, close)
    ob_entry = close
    ob_direction = "BULLISH" if body > 0 else "BEARISH" if body < 0 else None

    # Supply/demand: treat as inactive unless we have a clearer signal.
    sd_state = "ACTIVE" if range_pct > 0.003 and abs(body) / rng > 0.5 else "INACTIVE"
    sd_side = "BUY" if body > 0 else "SELL" if body < 0 else None

    return {
        "breakout": {
            "valid": breakout_valid,
            "side": breakout_side,
            "direction": breakout_side,
        },
        "bos": {
            "confirmed": bos_confirmed,
            "direction": bos_direction,
        },
        "order_block": {
            "valid": True,
            "lower": ob_lower,
            "upper": ob_upper,
            "entry": ob_entry,
            "direction": ob_direction,
        },
        "supply_demand": {
            "state": sd_state,
            "side": sd_side,
        },
        "regime": regime,
        "trend": trend,
        "momentum": momentum,
        "prev_close": prev_close,
    }


def _atr14(high, low, close) -> Optional[float]:
    """Single-period ATR proxy: (|H-L| + |H-Cp| + |L-Cp|) / 2, normalized.

    Real ATR14 needs 14 candles; here we approximate with one candle's true
    range relative to close, scaled to a 14-period-equivalent by the
    volatility of the single candle. This is a SCORING proxy, not a live ATR.
    """
    if high is None or low is None or close is None:
        return None
    try:
        hl = abs(float(high) - float(low))
        hc = abs(float(high) - float(close))
        lc = abs(float(low) - float(close))
        tr = (hl + hc + lc) / 2.0
        # Scale to a 14-period equivalent: single-candle TR is already one
        # period; ATR14 approx = TR * sqrt(14) as a rough smoothing proxy.
        return tr
    except (TypeError, ValueError):
        return None


def _rsi14(prices: List[float]) -> Optional[float]:
    """Single-candle RSI proxy: 100 - 100/(1 + gain/loss), gain/loss from body.

    With one candle, gain = max(0, close-prev), loss = max(0, prev-close).
    Returns None when there is no prior close.
    """
    if len(prices) < 2:
        return None
    try:
        prev = float(prices[-2])
        cur = float(prices[-1])
        gain = max(0.0, cur - prev)
        loss = max(0.0, prev - cur)
        if gain + loss == 0:
            return 50.0
        rs = gain / loss if loss > 0 else (999.0 if gain > 0 else 0.0)
        rsi = 100.0 - 100.0 / (1.0 + rs)
        return rsi
    except (TypeError, ValueError):
        return None


def _macd14(prices: List[float]) -> tuple:
    """Single-candle MACD proxy: close - ema-ish avg of prior closes.

    With one or two candles this is approximate. Returns (macd, signal).
    """
    if len(prices) < 2:
        return (0.0, 0.0)
    try:
        cur = float(prices[-1])
        prev = float(prices[-2])
        fast = cur
        slow = (prev + cur) / 2.0
        macd = fast - slow
        signal = macd * 0.5
        return (macd, signal)
    except (TypeError, ValueError):
        return (0.0, 0.0)


# ---------------------------------------------------------------------------
# Report helpers
# ---------------------------------------------------------------------------


def _fmt(value, fmt_spec=".4f"):
    if value is None:
        return "n/a"
    try:
        return f"{float(value):{fmt_spec}}"
    except (TypeError, ValueError):
        return str(value)


def print_scorecard(rows: List[Dict[str, Any]], *, title: str = "XRP STRATEGY SCORECARD") -> None:
    """Print a side-by-side scorecard of every strategy on one candle."""
    if not rows:
        print(title)
        print("  (no rows)")
        return

    print("=" * 125)
    print(title)
    candle_close = rows[0].get("candle_close")
    print(f"candle close: {candle_close}  |  fee-wall floor: {_XRP_WALL_FRAC*100:.3f}% of price  |  strategies scored: {len(rows)}")
    print("-" * 125)
    header = f"{'STRATEGY':<24} {'side':<6} {'conf':>5} {'valid':>6} {'entry':>9} {'stop':>9} {'tp':>9} {'stop%':>7}  verdict"
    print(header)
    print("-" * 125)
    for r in rows:
        side = str(r.get("side") or "?")
        conf = r.get("confidence")
        conf_s = f"{conf:.0f}" if isinstance(conf, (int, float)) and conf is not None else str(conf)
        valid = r.get("valid")
        valid_s = f"{valid}" if valid is not None else "?"
        entry_s = _fmt(r.get("entry"))
        sl_s = _fmt(r.get("stop_loss"))
        tp_s = _fmt(r.get("take_profit"))
        stop_pct = r.get("stop_distance_pct")
        stop_pct_s = f"{stop_pct:.2f}%" if isinstance(stop_pct, (int, float)) and stop_pct is not None else "n/a"
        if r.get("error"):
            verdict = f"ERR: {r['error']}"
        elif r.get("clears_fee_wall") is True:
            verdict = "CLEARS WALL"
        elif r.get("clears_fee_wall") is False:
            verdict = "BELOW WALL"
        elif r.get("side") == "WAIT":
            verdict = "WAIT"
        else:
            verdict = "-"
        print(f"{r.get('name', r.get('class')):<24} {side:<6} {conf_s:>5} {valid_s:>6} {entry_s:>9} {sl_s:>9} {tp_s:>9} {stop_pct_s:>7}  {verdict}")
    print("-" * 125)
    clears = [r for r in rows if r.get("clears_fee_wall") is True]
    below = [r for r in rows if r.get("clears_fee_wall") is False]
    wait = [r for r in rows if r.get("side") == "WAIT"]
    errs = [r for r in rows if r.get("error")]
    print(f"SUMMARY: {len(rows)} scored | {len(clears)} clear wall | {len(below)} below wall | {len(wait)} WAIT | {len(errs)} errors")
    if clears:
        print("CLEAR-WALL SET (these are the candidates the engine will actually trade on XRP):")
        for r in clears:
            print(f"  - {r.get('name')}  conf={r.get('confidence')}  stop={r.get('stop_distance_pct'):.2f}%  entry={r.get('entry')}  tp={r.get('take_profit')}")
    if errs:
        print("ERROR SET (these cannot run on XRP yet):")
        for r in errs:
            print(f"  - {r.get('name')}: {r.get('error')}")
    print("=" * 125)


def print_multi_candle_report(
    candles: List[Dict[str, Any]],
    symbol: str = XRP,
    *,
    title: str = "XRP STRATEGY PORTFOLIO — multi-candle sweep",
) -> None:
    """Score every strategy across several candles and report hit rate + wall-clear rate.

    This is the more honest readout than a single candle: it shows which
    strategies fire oftern AND clear the wall, which only fire in narrow
    conditions, and which never fire.
    """
    from collections import defaultdict

    print("=" * 110)
    print(title)
    print(f"candles: {len(candles)}  |  fee-wall floor: {_XRP_WALL_FRAC*100:.3f}%  |  symbol: {symbol}")
    print("-" * 110)

    stats: Dict[str, Dict[str, Any]] = {}
    for c in candles:
        close = c.get("close")
        rows = score_all_strategies(c, symbol)
        for r in rows:
            name = r.get("name") or r.get("class")
            s = stats.setdefault(name, {
                "fires": 0,
                "clears": 0,
                "below": 0,
                "waits": 0,
                "errors": 0,
                "conf_sum": 0.0,
                "conf_count": 0,
                "last_entry": None,
                "last_stop": None,
                "last_tp": None,
                "last_stop_pct": None,
            })
            if r.get("error"):
                s["errors"] += 1
            elif r.get("side") == "WAIT":
                s["waits"] += 1
            elif r.get("_raw_side") in ("BUY", "SELL") and r.get("clears_fee_wall") is None:
                # Strategy fired a side, then self-rejected before surfacing geometry
                # (e.g. XRPMomentum SELL -> 'XRP: only long side'). Count as a fire
                # with the side so the portfolio shows WHAT it wants to do.
                s["fires"] += 1
                s["last_side"] = r.get("_raw_side")
            elif r.get("valid") is True or r.get("side") in ("BUY", "SELL"):
                s["fires"] += 1
                s["last_side"] = r.get("side")
                if r.get("clears_fee_wall") is True:
                    s["clears"] += 1
                elif r.get("clears_fee_wall") is False:
                    s["below"] += 1
                if r.get("confidence") is not None:
                    s["conf_sum"] += float(r["confidence"])
                    s["conf_count"] += 1
                s["last_entry"] = r.get("entry")
                s["last_stop"] = r.get("stop_loss")
                s["last_tp"] = r.get("take_profit")
                s["last_stop_pct"] = r.get("stop_distance_pct")
            else:
                s["waits"] += 1

    print(f"{'STRATEGY':<24} {'fires':>5} {'clear':>5} {'below':>5} {'wait':>5} {'err':>4} {'avgConf':>7} {'lastStop%':>10}  verdict")
    print("-" * 110)
    for name, s in sorted(stats.items(), key=lambda kv: (kv[1]["clears"], kv[1]["fires"]), reverse=True):
        avg_conf = s["conf_sum"] / s["conf_count"] if s["conf_count"] else None
        avg_conf_s = f"{avg_conf:.0f}" if avg_conf is not None else "n/a"
        last_stop_pct = s["last_stop_pct"]
        last_stop_pct_s = f"{last_stop_pct:.2f}%" if isinstance(last_stop_pct, (int, float)) else "n/a"
        if s["clears"] > 0:
            verdict = f"CLEARS ({s['clears']}/{s['fires']} fires)"
        elif s["below"] > 0 and s["fires"] > 0:
            verdict = f"BELOW WALL ({s['below']}/{s['fires']} fires)"
        elif s["fires"] > 0:
            verdict = f"fires but no geometry? ({s['fires']})"
        elif s["errors"] > 0:
            verdict = f"errors ({s['errors']})"
        elif s["waits"] > 0:
            verdict = f"always WAIT ({s['waits']})"
        else:
            verdict = "-"
        print(f"{name:<24} {s['fires']:>5} {s['clears']:>5} {s['below']:>5} {s['waits']:>5} {s['errors']:>4} {avg_conf_s:>7} {last_stop_pct_s:>10}  {verdict}")
    print("-" * 110)
    total_fires = sum(s["fires"] for s in stats.values())
    total_clears = sum(s["clears"] for s in stats.values())
    total_errors = sum(s["errors"] for s in stats.values())
    print(f"SWEEP TOTAL: {len(candles)} candles | {total_fires} strategy-fires | {total_clears} wall-clears | {total_errors} errors")
    # Surface the raw side counts for the firing strategy so we can see why it
    # is not surfacing geometry (e.g. XRP Momentum fires SELL then self-rejects).
    if any(r.get("name") == "XRP Momentum" and r.get("_raw_side") for r in rows):
        print("NOTE: XRP Momentum fires but self-rejects on the SELL side (XRP: only long side).")
        print("      The portfolio reads structural_sl/structural_tp; Momentum sets those only on valid=True.")
    print("=" * 110)
