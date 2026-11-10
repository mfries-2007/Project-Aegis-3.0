"""Condition coverage — how much of each market condition the corpus holds.

WHY THIS EXISTS
---------------
"Tested in every market condition" is a claim about sample size per
condition, not about effort. This tool labels every closed bar with the
SAME vocabulary the decision path uses (`market_intelligence.regime` and
`decision.market_state.MarketState`) and reports how many bars each
condition actually contains. A condition with 40 bars cannot support a
verdict; a condition with zero bars must be marked UNTESTED and the
strategy must abstain there rather than assume it would have worked.

WHAT IS LABELLED, AND ON WHICH TIMEFRAME
----------------------------------------
`market_intelligence.volatility` classifies ATR with ABSOLUTE thresholds
(>500 HIGH, >200 MEDIUM). Those numbers are calibrated to 1m bars: BTC's
1m ATR is tens of dollars, XRP's is fractions of a cent. On 1h bars the
same thresholds label almost every BTC bar HIGH and every XRP bar LOW,
which is a property of the classifier, not of the market.

So the label is applied at the resolution you ask for, and the report
PRINTS the resolution. The recent-window 1m run is the execution-
relevant one; the 1h run is the multi-year regime-breadth one. Both are
reported, never mixed.

The indicators are the engine's own formulas, vectorised once over the
whole series (EMA20/50, ATR14, ADX14 as in indicators/). Fidelity is
checked against the real `IntelligenceEngine` on sampled bars: if the
vectorised label disagrees with the engine on more than a small share
of samples, the run FAILS rather than reporting numbers under a label
it did not earn.

READ-ONLY: loads candles, writes one JSON report if asked. It never
calls the decision path (no analyze(), no order path).

Usage
-----
    python -X utf8 -m tools.condition_coverage --symbols BTCUSD,ETHUSD
    python -X utf8 -m tools.condition_coverage --resolution 1h \
        --start 2024-02-01 --json-out data/reports/condition_coverage_1h.json
    python -X utf8 -m tools.condition_coverage --resolution 1m --candles 60000
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from market_data.candle_service import CandleService  # noqa: E402
from market_intelligence.intelligence_engine import IntelligenceEngine  # noqa: E402
from market_intelligence.regime import regime as engine_regime  # noqa: E402
from market_intelligence.strength import strength as engine_strength  # noqa: E402
from market_intelligence.trend import trend as engine_trend  # noqa: E402
from market_intelligence.volatility import (  # noqa: E402
    volatility as engine_volatility,
)
from decision.market_state import MarketState  # noqa: E402

# The six conditions the roadmap tests against. A4/A5 are splits of the
# engine's RANGING label by relative volatility, because the engine's
# own classifier cannot produce "ranging high-vol" (high vol becomes
# VOLATILE first). A6 is the engine's UNKNOWN bucket, which the live
# decision path treats as TRANSITION.
CONDITIONS = (
    "TRENDING_BULL",
    "TRENDING_BEAR",
    "RANGING_LOW_VOL",
    "RANGING_HIGH_VOL",
    "VOLATILE",
    "TRANSITION",
)

MIN_BARS = 500          # below this a condition is UNTESTED for verdicts
FIDELITY_SAMPLES = 40   # bars compared against the real engine
FIDELITY_FLOOR = 0.90   # >=90% agreement or the run fails


def _float(value):
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def vectorised_indicators(candles):
    """EMA20/50, ATR14 and ADX14 exactly as indicators/ compute them."""
    high = np.fromiter((c["high"] for c in candles), dtype=float, count=len(candles))
    low = np.fromiter((c["low"] for c in candles), dtype=float, count=len(candles))
    close = np.fromiter((c["close"] for c in candles), dtype=float, count=len(candles))

    close_s = pd.Series(close)
    high_s = pd.Series(high)
    low_s = pd.Series(low)

    ema20 = close_s.ewm(span=20, adjust=False).mean().to_numpy()
    ema50 = close_s.ewm(span=50, adjust=False).mean().to_numpy()

    prev_close = close_s.shift()
    tr = pd.concat(
        [high_s - low_s, (high_s - prev_close).abs(), (low_s - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.rolling(14).mean().to_numpy()

    plus_dm = high_s.diff()
    minus_dm = -low_s.diff()
    plus_dm[plus_dm < 0] = 0
    minus_dm[minus_dm < 0] = 0
    atr_s = tr.rolling(14).mean()
    plus_di = 100 * (plus_dm.rolling(14).mean() / atr_s)
    minus_di = 100 * (minus_dm.rolling(14).mean() / atr_s)
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di)) * 100
    adx = dx.rolling(14).mean().to_numpy()

    return ema20, ema50, atr, adx


def label_bars(candles):
    """One (condition, regime, state, atr_pct, month) per closed bar."""
    ema20, ema50, atr, adx = vectorised_indicators(candles)
    state = MarketState()
    rows = []
    for i in range(len(candles)):
        e20, e50 = _float(ema20[i]), _float(ema50[i])
        a, x = _float(atr[i]), _float(adx[i])
        if e20 is None or e50 is None or a is None or x is None:
            continue
        trend = engine_trend({"ema20": e20, "ema50": e50})
        strength = engine_strength({"adx14": x})
        volatility = engine_volatility({"atr14": a})
        regime = engine_regime(trend, strength, volatility)
        market_state = state.calculate(
            {"regime": regime, "strength": strength, "volatility": volatility}
        )
        close = float(candles[i]["close"])
        atr_pct = a / close if close else None
        rows.append(
            {
                "i": i,
                "time": int(candles[i]["time"]),
                "regime": regime,
                "state": market_state,
                "atr_pct": atr_pct,
            }
        )
    return rows


def assign_conditions(rows):
    """Map engine labels onto the six condition names the roadmap tests."""
    if not rows:
        return rows
    pcts = sorted(r["atr_pct"] for r in rows if r["atr_pct"] is not None)
    median = pcts[len(pcts) // 2] if pcts else 0.0
    for r in rows:
        regime = r["regime"]
        if regime == "TRENDING_BULL":
            condition = "TRENDING_BULL"
        elif regime == "TRENDING_BEAR":
            condition = "TRENDING_BEAR"
        elif regime == "VOLATILE":
            condition = "VOLATILE"
        elif regime == "RANGING":
            condition = (
                "RANGING_HIGH_VOL"
                if (r["atr_pct"] or 0.0) >= median
                else "RANGING_LOW_VOL"
            )
        else:
            condition = "TRANSITION"
        r["condition"] = condition
    return rows


def fidelity_check(candles, rows):
    """Compare the vectorised labels against the real IntelligenceEngine."""
    if not rows:
        return {"samples": 0, "agreement": None, "ok": False}
    engine = IntelligenceEngine()
    step = max(1, len(rows) // FIDELITY_SAMPLES)
    picked = rows[::step][:FIDELITY_SAMPLES]
    agree = 0
    for r in picked:
        start = max(0, r["i"] + 1 - 500)
        window = candles[start : r["i"] + 1]
        if len(window) < 100:
            continue
        indicators = {
            "ema20": _float(pd.Series([c["close"] for c in window])
                            .ewm(span=20, adjust=False).mean().iloc[-1]),
            "ema50": _float(pd.Series([c["close"] for c in window])
                            .ewm(span=50, adjust=False).mean().iloc[-1]),
            "adx14": _float(_window_adx(window)),
            "atr14": _float(_window_atr(window)),
            # Momentum needs these two, but the REGIME label does not:
            # passing None keeps momentum NEUTRAL without changing the
            # trend/strength/volatility inputs being verified.
            "rsi14": None,
            "macd": None,
        }
        analysis = engine.analyze(indicators)
        same = analysis["regime"] == r["regime"]
        agree += 1 if same else 0
    total = len(picked)
    ratio = agree / total if total else 0.0
    return {
        "samples": total,
        "agreement": round(ratio, 3),
        "ok": ratio >= FIDELITY_FLOOR,
    }


def _window_adx(window):
    from indicators.adx import adx as adx_fn

    return adx_fn(window)


def _window_atr(window):
    from indicators.atr import atr as atr_fn

    return atr_fn(window)


def coverage_for(symbol, resolution, candles, start_ts, end_ts):
    rows = assign_conditions(label_bars(candles))
    step = {
        "1m": 60,
        "5m": 300,
        "15m": 900,
        "1h": 3600,
        "4h": 14400,
        "1d": 86400,
    }.get(resolution)
    # Coverage is measured over the window the symbol could actually
    # have: a symbol listed in Dec 2024 did not "miss" 2024-02..11.
    grid_start = max(int(start_ts), int(candles[0]["time"]))
    expected = (
        (end_ts - grid_start) // step + 1
        if (step and end_ts >= grid_start)
        else None
    )

    counts = {name: 0 for name in CONDITIONS}
    state_counts = {}
    months = {}
    atr_pcts = sorted(r["atr_pct"] for r in rows if r["atr_pct"] is not None)
    shock_cut = atr_pcts[int(0.99 * (len(atr_pcts) - 1))] if atr_pcts else None
    shock_bars = 0
    for r in rows:
        if shock_cut is not None and (r["atr_pct"] or 0.0) >= shock_cut:
            shock_bars += 1
        counts[r["condition"]] = counts.get(r["condition"], 0) + 1
        state_counts[r["state"]] = state_counts.get(r["state"], 0) + 1
        month = datetime.fromtimestamp(r["time"], tz=timezone.utc).strftime("%Y-%m")
        months.setdefault(month, {})
        months[month][r["condition"]] = months[month].get(r["condition"], 0) + 1

    present = len(rows)
    return {
        "symbol": symbol,
        "resolution": resolution,
        "bars": present,
        "expected_bars": expected,
        "coverage_pct": round(100.0 * present / expected, 2) if expected else None,
        "first": datetime.fromtimestamp(candles[0]["time"], tz=timezone.utc).isoformat()
        if candles
        else None,
        "last": datetime.fromtimestamp(candles[-1]["time"], tz=timezone.utc).isoformat()
        if candles
        else None,
        "conditions": {
            name: {
                "bars": counts.get(name, 0),
                "share": round(100.0 * counts.get(name, 0) / present, 2)
                if present
                else 0.0,
                "tested": counts.get(name, 0) >= MIN_BARS,
            }
            for name in CONDITIONS
        },
        "market_state": state_counts,
        "shock": {
            "atr_pct_cut_top_1pct": round(shock_cut, 8) if shock_cut else None,
            "bars": shock_bars,
            "share": round(100.0 * shock_bars / present, 2) if present else 0.0,
            "tested": shock_bars >= MIN_BARS,
        },
        "months": months,
        "fidelity": fidelity_check(candles, rows),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Six-condition coverage report over the local candle archive."
    )
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD,XRPUSD,DOGEUSD,SOLUSD")
    parser.add_argument("--resolution", default="1h")
    parser.add_argument("--start", help="YYYY-MM-DD (UTC)")
    parser.add_argument("--end", help="YYYY-MM-DD (UTC)")
    parser.add_argument(
        "--candles", type=int, help="use only the newest N bars (instead of a date window)"
    )
    parser.add_argument("--json-out", help="write the full report here")
    args = parser.parse_args(argv)

    start_ts = (
        int(datetime.strptime(args.start, "%Y-%m-%d")
            .replace(tzinfo=timezone.utc).timestamp())
        if args.start
        else None
    )
    end_ts = (
        int(datetime.strptime(args.end, "%Y-%m-%d")
            .replace(tzinfo=timezone.utc).timestamp())
        if args.end
        else int(time.time())
    )

    service = CandleService()
    report = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "resolution": args.resolution,
        "min_bars_for_verdict": MIN_BARS,
        "symbols": {},
    }
    failed = False
    for raw in args.symbols.split(","):
        symbol = raw.strip().upper()
        if not symbol:
            continue
        candles = service.load(symbol, args.resolution) or []
        candles = sorted(candles, key=lambda c: int(c["time"]))
        if args.candles:
            candles = candles[-args.candles :]
        elif start_ts is not None:
            candles = [c for c in candles if int(c["time"]) >= start_ts]
        if end_ts is not None:
            candles = [c for c in candles if int(c["time"]) <= end_ts]
        if len(candles) < 100:
            print(f"{symbol}: {len(candles)} bars — too few to label")
            failed = True
            continue
        result = coverage_for(
            symbol,
            args.resolution,
            candles,
            start_ts or int(candles[0]["time"]),
            end_ts,
        )
        report["symbols"][symbol] = result

        print(
            f"\n{symbol} {args.resolution}: {result['bars']} bars "
            f"({result['first'][:10]} -> {result['last'][:10]}) "
            f"coverage {result['coverage_pct']}%"
        )
        if not result["fidelity"]["ok"]:
            print(
                "  FIDELITY FAIL: vectorised labels agree with the engine on "
                f"{result['fidelity']['agreement']} of samples"
            )
            failed = True
        for name in CONDITIONS:
            cell = result["conditions"][name]
            flag = "" if cell["tested"] else "  <-- UNTESTED"
            print(
                f"  {name:18s} {cell['bars']:6d} {cell['share']:6.2f}%{flag}"
            )
        states = ", ".join(
            f"{k}={v}" for k, v in sorted(result["market_state"].items())
        )
        print(f"  market_state: {states}")
        shock = result["shock"]
        print(
            f"  shock (ATR% top 1%): {shock['bars']} bars "
            f"({shock['share']}%)"
            + ("" if shock["tested"] else "  <-- UNTESTED")
        )
        print(
            f"  fidelity: {result['fidelity']['agreement']} "
            f"({result['fidelity']['samples']} samples)"
        )

    if args.json_out:
        path = Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nreport: {path}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
