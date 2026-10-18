"""Confidence calibration — does the score rank quality, or just gate frequency?

The question this answers
-------------------------
The per-strategy `min_confidence` floors are the single reason most
strategies never trade. The standing request is to "recalibrate the
scorer so genuine signals rank above the 70-75 floors". That request has
a trap in it, and this tool exists to make the trap visible.

A floor is only a reasonable thing to have if the number being floored
CARRIES INFORMATION. If a score of 85 and a score of 65 are equally good
bets, then lowering the floor from 75 to 65 does not admit better trades
— it admits the SAME trades, more often, and the honest description of
the change is "trade more", not "trade better". Recalibrating a scorer
that cannot rank is how a system manufactures 200 trades from an edge
that supports 20.

So this tool measures two separate things and refuses to conflate them:

  1. DISTRIBUTION — every signal each strategy actually fires, with the
     component breakdown, and how much of the population each floor
     admits. Answers "is the floor above what the scorer produces?"
  2. RANKING — realized R per signal, bucketed by score. Answers "does a
     higher score mean a better bet?" Only this licenses a change.

Validated against the two strategies with real measured edge:
  - Donchian Breakout on BTC   (swing n=38 PF 1.437, scalp n=32 PF 1.337)
  - MACD Momentum on SOL      (scalp n=41 PF 1.686, swing n=19 PF 2.11)
Both are green in BOTH modes on their own symbol. Note what that implies:
Donchian bleeds on SOL (PF 0.624 swing) and MACD bleeds on BTC (PF 0.816).
The scorer is SHARED across symbols, so any claim that confidence ranks
quality has to survive being measured on more than one of them.

Method
------
Every signal is scored by the strategy itself, then walked forward to
resolution using the strategy's OWN structural stop/target. That keeps
the outcome attached to the geometry the strategy actually proposed —
no generic 1R proxy, which would flatter or punish strategies depending
on their stop width.

Read-only: writes one JSON report, touches no trading state.

Usage
-----
    python -X utf8 -m tools.confidence_calibration --symbol BTCUSD --mode SWING
    python -X utf8 -m tools.confidence_calibration --symbol SOLUSD --mode SCALP
    python -X utf8 -m tools.confidence_calibration --propose --json out.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("AEGIS_QUIET", "1")

from config.strategy_config import (  # noqa: E402
    get_min_confidence,
    get_regime_multiplier,
    is_strategy_enabled,
)
from strategy.registry import base_strategy_name  # noqa: E402

HORIZON = 240
WINDOW = 1500
MIN_CELLS_FOR_VERDICT = 20
# A ranking claim needs to clear this before anyone acts on it. Chosen
# because a 0.3 rank correlation on n>=20 is inside the noise band for
# resampled samples of that size; below it, "recalibrate" is a guess.
MIN_RANK_CORRELATION = 0.30
# A component that fires on nearly every signal cannot ORDER anything: it
# contributes the same points to the winners and the losers and only
# compresses the rest of the scale. Measured 2026-10-02: Donchian's
# `breakout` base fired on 20/20 signals and `adx_support` on 19/20 —
# both far above this line, which is precisely why the score saturated at
# its 85 ceiling with no resolution. Any NEW component must fire on LESS
# than this share of signals or it is decoration, not information.
MAX_INFORMATIVE_FIRE_RATE = 0.60


# ----------------------------------------------------------------------
# forward outcome
# ----------------------------------------------------------------------
def _resolve_levels(raw, close, atr, tp_r=2.0, stop_mult=1.5):
    """Stop/target for one signal, preferring the strategy's own levels.

    Falls back to an ATR stop only when a strategy proposes no geometry,
    and says so via the second return value — a fallback stop is a
    DIFFERENT bet and must not be silently mixed with a real one.
    """
    stop = raw.get("structural_sl")
    target = raw.get("structural_tp")
    if stop is not None and target is not None:
        return float(stop), float(target), False
    if not atr:
        return None, None, False
    distance = stop_mult * float(atr)
    return float(close) - distance, float(close) + tp_r * distance, True


def _forward_r(candles, index, side, stop, target, horizon):
    """Realized R for a signal, or None when the horizon never resolves.

    Stop first: if a bar's range covers both the stop and the target the
    intrabar order is unknowable from OHLC alone, and taking the stop is
    the conservative reading. Stops are recorded as -1.0, never better.
    """
    entry = float(candles[index]["close"])
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    reward = abs(target - entry)
    end = min(index + horizon, len(candles) - 1)

    for j in range(index + 1, end + 1):
        high = float(candles[j]["high"])
        low = float(candles[j]["low"])
        if side == "BUY":
            if low <= stop:
                return -1.0
            if high >= target:
                return reward / risk
        else:
            if high >= stop:
                return -1.0
            if low <= target:
                return reward / risk

    exit_px = float(candles[end]["close"])
    return (exit_px - entry) / risk if side == "BUY" else (entry - exit_px) / risk


# ----------------------------------------------------------------------
# collection
# ----------------------------------------------------------------------
def collect(symbol, mode, candles, horizon=HORIZON, stride=1, symbols_only=None):
    """Drive the live strategy path over a candle slice.

    Returns one row per FIRED signal (the strategy chose a side and said
    valid), whether or not the floor later admitted it. Rows carry the
    component breakdown, so the distribution and the outcome are measured
    on exactly the same population.
    """
    from app.services.analysis_service import AnalysisService

    service = AnalysisService()
    rows = []

    for index in range(0, len(candles), stride):
        window = candles[max(0, index - WINDOW): index + 1]
        if len(window) < 60:
            continue
        result = service.analyze(
            window,
            balance=50,
            position=None,
            timeframe="1m",
            symbol=symbol,
            higher_timeframes=(),
            trade_mode=mode,
            backtest=True,
        )
        analysis = result.get("analysis") or {}
        analysis.setdefault("trade_mode", mode)
        indicators = analysis.get("indicators") or {}
        atr = indicators.get("atr14")
        regime = str(analysis.get("regime") or "").upper()
        close = float(candles[index]["close"])

        for strategy in service_strategies(symbol):
            gate = base_strategy_name(strategy.name)
            if symbols_only and gate not in symbols_only:
                continue
            if not is_strategy_enabled(symbol, gate, mode):
                continue
            try:
                raw = strategy.evaluate(analysis)
            except Exception:  # noqa: BLE001 - audit must not die
                continue
            if not raw.get("valid") or raw.get("side") not in ("BUY", "SELL"):
                continue

            side = raw["side"]
            score = int(raw.get("confidence") or 0)
            stop, target, synthetic = _resolve_levels(raw, close, atr)
            if stop is None:
                continue
            realized = _forward_r(candles, index, side, stop, target, horizon)

            # Mirror the engine's floor rule exactly: the floor is applied
            # to the regime-MULTIPLIED score, not the raw one.
            multiplier = get_regime_multiplier(regime, gate)
            adjusted = max(0, min(int(round(score * multiplier)), 95))
            threshold = get_min_confidence(symbol, gate)

            rows.append(
                {
                    "index": index,
                    "time": candles[index].get("time"),
                    "strategy": strategy.name,
                    "gate": gate,
                    "side": side,
                    "regime": regime,
                    "raw_score": score,
                    "parts": dict(raw.get("confidence_parts") or {}),
                    "multiplier": multiplier,
                    "adjusted": adjusted,
                    "threshold": threshold,
                    "passed": adjusted >= threshold,
                    "realized_r": realized,
                    "synthetic_levels": synthetic,
                    "adx14": indicators.get("adx14"),
                }
            )
    return rows


_SERVICE_STRATEGY_CACHE = {}


def service_strategies(symbol):
    """The strategy classes this symbol actually trades."""
    from strategy.registry import classes_for_symbol

    if symbol not in _SERVICE_STRATEGY_CACHE:
        _SERVICE_STRATEGY_CACHE[symbol] = classes_for_symbol(symbol)
    return _SERVICE_STRATEGY_CACHE[symbol]


# ----------------------------------------------------------------------
# statistics
# ----------------------------------------------------------------------
def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _spearman(xs, ys):
    """Rank correlation between score and realized R.

    Rank-based on purpose: R is heavy-tailed (wins cap at ~+2, losses sit
    at -1), so a Pearson correlation would be describing a handful of
    outliers rather than the ordering we actually care about.
    """
    pairs = [(x, y) for x, y in zip(xs, ys) if y is not None and x is not None]
    if len(pairs) < 6:
        return None, len(pairs)

    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            mean_rank = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                out[order[k]] = mean_rank
            i = j + 1
        return out

    rx = ranks([p[0] for p in pairs])
    ry = ranks([p[1] for p in pairs])
    n = len(pairs)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den_x = sum((a - mx) ** 2 for a in rx) ** 0.5
    den_y = sum((b - my) ** 2 for b in ry) ** 0.5
    if den_x == 0 or den_y == 0:
        return None, n
    return num / (den_x * den_y), n


def _percentile(values, pct):
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    return ordered[min(len(ordered) - 1, int(pct * (len(ordered) - 1)))]


def analyse(rows):
    """Per-strategy distribution, ranking evidence, and floor admissions."""
    by_strategy = defaultdict(list)
    for row in rows:
        by_strategy[row["gate"]].append(row)

    report = {}
    for gate, group in sorted(by_strategy.items()):
        scores = [r["raw_score"] for r in group]
        outcome = [r["realized_r"] for r in group]
        rho, paired = _spearman(scores, outcome)

        # How much of the population each candidate floor admits.
        admissions = {}
        for candidate in sorted({40, 50, 60, 65, 70, 75, 80} | {r["threshold"] for r in group}):
            admitted = [r for r in group if r["adjusted"] >= candidate]
            resolved = [r["realized_r"] for r in admitted if r["realized_r"] is not None]
            admissions[candidate] = {
                "n": len(admitted),
                "avg_r": _mean(resolved),
            }

        components = defaultdict(list)
        for row in group:
            for label, points in row["parts"].items():
                components[label].append(points)

        report[gate] = {
            "fired": len(group),
            "score_min": min(scores),
            "score_max": max(scores),
            "score_median": _percentile(scores, 0.5),
            "score_p90": _percentile(scores, 0.9),
            "configured_floor": group[0]["threshold"],
            "admitted_by_current_floor": sum(1 for r in group if r["passed"]),
            "avg_r_all": _mean(outcome),
            "avg_r_admitted": _mean(
                [r["realized_r"] for r in group
                 if r["passed"] and r["realized_r"] is not None]
            ),
            "rank_correlation": rho,
            "paired_n": paired,
            "components": {
                label: {
                    "fired_on": sum(1 for v in values if v),
                    "of": len(values),
                    "fire_rate": (
                        sum(1 for v in values if v) / len(values)
                        if values else 0.0
                    ),
                    "informative": (
                        sum(1 for v in values if v) / len(values)
                        < MAX_INFORMATIVE_FIRE_RATE
                    ),
                    "mean_when_fired": _mean([v for v in values if v]),
                }
                for label, values in sorted(components.items())
            },
            "admissions": admissions,
            "verdict": _verdict(len(group), rho, paired),
        }
    return report


def _verdict(fired, rho, paired):
    if fired < MIN_CELLS_FOR_VERDICT:
        return (
            f"INCONCLUSIVE - {fired} fired signals, need "
            f"{MIN_CELLS_FOR_VERDICT} for any verdict"
        )
    if rho is None:
        return "INCONCLUSIVE - too few resolved outcomes to rank"
    if rho >= MIN_RANK_CORRELATION:
        return (
            f"RANKING HOLDS (rho {rho:+.2f}, n={paired}) - a higher score IS "
            f"a better bet; the floor is the right control and its LEVEL is "
            f"what should be recalibrated"
        )
    if rho <= -MIN_RANK_CORRELATION:
        return (
            f"RANKING INVERTED (rho {rho:+.2f}, n={paired}) - the score "
            f"anti-predicts. Lowering the floor would admit the WORSE half."
        )
    return (
        f"NO RANKING POWER (rho {rho:+.2f}, n={paired}, below +/-"
        f"{MIN_RANK_CORRELATION:.2f}) - confidence does not order quality "
        f"here. Lowering the floor trades MORE, not better; the score must "
        f"gain information before the floor is tuned"
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--mode", default="SWING")
    ap.add_argument("--limit", type=int, default=12000)
    ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--horizon", type=int, default=HORIZON)
    ap.add_argument("--strategy", action="append", default=[],
                    help="restrict to these gate names (repeatable)")
    ap.add_argument("--json", default="", help="write the full report here")
    args = ap.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print(f"no candles for {args.symbol}")
        return 1
    candles = candles[-args.limit:] if args.limit else candles

    only = set(args.strategy) if args.strategy else None
    rows = collect(
        args.symbol, args.mode, candles,
        horizon=args.horizon, stride=args.stride, symbols_only=only,
    )

    print("=" * 74)
    print(f"CONFIDENCE CALIBRATION - {args.symbol} {args.mode} "
          f"({len(candles)} candles, stride {args.stride})")
    print("=" * 74)
    if not rows:
        print("\nno strategy fired a signal in this slice — nothing to calibrate")
        return 1

    report = analyse(rows)
    for gate, data in report.items():
        print(f"\n{gate}")
        print(f"  fired {data['fired']} signals | score {data['score_min']}"
              f"-{data['score_max']} (median {data['score_median']}, "
              f"p90 {data['score_p90']})")
        print(f"  configured floor {data['configured_floor']} admits "
              f"{data['admitted_by_current_floor']}/{data['fired']}")
        print(f"  avgR all {data['avg_r_all']} | avgR admitted "
              f"{data['avg_r_admitted']}")
        rho = data["rank_correlation"]
        print(f"  rank correlation score->R: "
              f"{'n/a' if rho is None else f'{rho:+.3f}'} (n={data['paired_n']})")
        print("  components:")
        for label, stats in data["components"].items():
            mark = "" if stats.get("informative") else "  <- always/nearly always fires"
            print(f"    {label:<20} fired on {stats['fired_on']}/{stats['of']}"
                  f"  ({100 * stats.get('fire_rate', 0):.0f}%)"
                  f"  mean {stats['mean_when_fired']}{mark}")
        print("  admissions by candidate floor:")
        for level in sorted(data["admissions"]):
            adm = data["admissions"][level]
            avg = "n/a" if adm["avg_r"] is None else f"{adm['avg_r']:+.3f}"
            print(f"    floor {level:>3}: admits {adm['n']:>4}  avgR {avg}")
        print(f"  VERDICT: {data['verdict']}")

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps({"report": report, "rows": rows}, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
