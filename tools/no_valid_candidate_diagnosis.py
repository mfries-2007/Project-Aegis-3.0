"""Why does every sampled tick die at `no_valid_candidate`?

`tools/execution_ready_diagnosis` answers WHICH stage consumed each tick;
`tools/_ws1_reasons` answers WHICH reason string was recorded. Neither
answers the question that decides what to do next: **how far below the
gate is the tape, and would any single change admit a tick?**

This walks the archive through the real decision path (read-only:
`backtest=True`, so the order path is unreachable) and splits the
`no_valid_candidate` population into two populations that demand
opposite responses:

* **no direction** -- no strategy setup fired at all. No floor, filter
  or threshold can fix this; the tape has to produce a setup or the
  strategy has to look for one it currently ignores.
* **died on confidence only** -- a direction existed and every other
  gate passed, but the composite score sat under the floor. Here the
  exact numbers matter: the maximum score observed is the floor that
  would admit the first tick, and the distribution says how many.
* **died on something structural** -- a direction existed and some
  other gate (leverage, margin, portfolio/performance risk) refused.
  Lowering confidence cannot save these.

Usage:
    python -X utf8 -m tools.no_valid_candidate_diagnosis \\
        --symbols XRPUSD,DOGEUSD --mode SWING --candles 1500 --stride 8
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import io
import json
import os
import re
import time
from pathlib import Path

os.environ["AEGIS_QUIET"] = "1"

from config.strategy_config import normalize_symbol  # noqa: E402
from tools import diagnosis_context  # noqa: E402
from tools.execution_ready_diagnosis import (  # noqa: E402
    GRADE_VERDICTS,
    STAGES,
    _classify,
)

CONFIDENCE_REASON = re.compile(
    r"confidence below minimum \((\d+(?:\.\d+)?)\s*<\s*(\d+(?:\.\d+)?)\)"
)


def _percentiles(values):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)

    def at(fraction):
        return ordered[min(n - 1, int(round(fraction * (n - 1))))]

    return {
        "n": n,
        "min": ordered[0],
        "p50": at(0.50),
        "p90": at(0.90),
        "max": ordered[-1],
    }


def diagnose(symbol, mode, candles_arg, stride, balance,
             snapshot=None, save_snapshot=None, higher_timeframes=True):
    from app.services.analysis_service import AnalysisService
    from market_data.candle_service import CandleService

    # The archive is LIVE: a running scan loop rewrites these files every
    # minute (measured 2026-10-17, mtimes advancing 60 s apart), so
    # `candles[-N:]` is a different window on every run. That is the whole
    # explanation for counts that move between runs on "the same" window.
    # --snapshot freezes the exact slice so a re-run is comparable.
    if snapshot:
        candles = json.loads(Path(snapshot).read_text(encoding="utf-8"))
    else:
        candles = CandleService().load(symbol=symbol, resolution="1m")
        if candles:
            candles = candles[-candles_arg:]
            if save_snapshot:
                Path(save_snapshot).write_text(
                    json.dumps(candles), encoding="utf-8"
                )
    if not candles:
        print(f"no candles for {symbol} -- nothing measured")
        return 1

    analysis_service = AnalysisService()

    # PRODUCTION PARITY (2026-10-17). `always_on_scanner` and
    # `terminal_state_service` -- the only two callers that run the real
    # decision path -- both pass `higher_timeframes={"5m": ..., "15m":
    # ...}`. Every diagnosis tool passed NOTHING, so
    # `analysis["higher_timeframes"]` was empty, the decision engine's
    # MTF branch took its `else` (confirmed=False, score=0), and the
    # measurement described a pipeline that production never runs: one
    # of the three confirmations was structurally impossible to satisfy
    # and the composite lost its 5% MTF weight on every tick. The MTF
    # half of "Trigger and MTF are zero on 100% of directional ticks"
    # is therefore a property of the HARNESS, not of the market.
    #
    # The 5m/15m bars are sliced to the same instant as the 1m window so
    # the tick cannot see the future.
    archives = {}
    if higher_timeframes:
        archives = diagnosis_context.load_archives(CandleService(), symbol)
        if not all(archives.values()):
            print(f"{symbol}: no 5m/15m archive -- MTF cannot be measured, "
                  f"which is the state every earlier run was in")
        else:
            print(f"{symbol}: higher timeframes wired "
                  f"(5m={len(archives['5m'])} bars, "
                  f"15m={len(archives['15m'])} bars)")

    def higher_for(end_time):
        """The two summaries production would pass for this instant."""
        return diagnosis_context.summaries(
            analysis_service, symbol, archives, end_time
        )

    stages = collections.Counter()
    had_direction = 0
    no_direction = 0
    # Ticks that died on the confidence floor ALONE: these are the only
    # ones a floor change can move.
    floor_only = []
    structural = collections.Counter()
    structural_ticks = 0
    all_scores = []
    ticks = 0

    started = time.perf_counter()
    for index in range(100, len(candles), stride):
        window = candles[max(0, index + 1 - 1500): index + 1]
        if len(window) < 100:
            continue
        higher = higher_for(int(window[-1].get("time") or 0))
        with contextlib.redirect_stdout(io.StringIO()):
            bundle = analysis_service.analyze(
                window,
                balance=balance,
                symbol=symbol,
                trade_mode=mode,
                backtest=True,  # never reaches the order path
                timeframe="1m",
                higher_timeframes=higher,
            )
        decision = bundle.get("decision") or {}
        candidate = decision.get("trade_candidate") or {}
        ticks += 1
        stage = _classify(candidate, mode)
        stages[stage] += 1
        if stage != "no_valid_candidate":
            continue

        side = candidate.get("side")
        if side not in ("BUY", "SELL"):
            no_direction += 1
            continue
        had_direction += 1
        score = candidate.get("confidence")
        try:
            score = float(score)
            all_scores.append(score)
        except (TypeError, ValueError):
            score = None

        reasons = [str(r) for r in (candidate.get("reasons") or [])]
        if len(reasons) == 1:
            match = CONFIDENCE_REASON.search(reasons[0])
            if match:
                # A floor change only helps if the tick would ALSO
                # clear the next gates. Grade and confirmations are
                # computed independently of `valid`, so they can be
                # read here and the hypothetical counted honestly.
                verdict = str(candidate.get("verdict", "")).upper()
                stamp = candidate.get("confirmations") or {}
                if not isinstance(stamp, dict):
                    stamp = {}
                trigger = bool(stamp.get("trigger"))
                volume = bool(stamp.get("volume"))
                mtf = bool(stamp.get("mtf"))
                if str(mode).upper() == "SCALP":
                    confirmed = trigger and (volume or mtf)
                else:
                    confirmed = trigger and volume and mtf
                would_be_ready = (
                    verdict in GRADE_VERDICTS and confirmed
                )
                floor_only.append((float(match.group(1)),
                                   would_be_ready,
                                   verdict or "<none>"))
                continue
        # Not a floor-only death: something else refused this tick, and
        # lowering the floor cannot move it.
        structural_ticks += 1
        for reason in reasons[:3]:
            text = CONFIDENCE_REASON.sub("confidence below minimum", reason)
            structural[text[:90]] += 1

    elapsed = time.perf_counter() - started
    total = sum(stages.get(s, 0) for s in STAGES)

    print()
    print("=" * 74)
    print(f"NO-VALID-CANDIDATE DIAGNOSIS -- {symbol} {mode} "
          f"(balance {balance})")
    first_ts = int(candles[0].get("time") or 0)
    last_ts = int(candles[-1].get("time") or 0)
    print(f"MTF context: {'production parity' if higher_timeframes else 'OFF'}")
    print(f"{len(candles)} candles [{first_ts}..{last_ts}], stride "
          f"{stride}, {ticks} ticks, {elapsed:.1f}s")
    print("=" * 74)
    print("\nFUNNEL")
    for stage in STAGES:
        n = stages.get(stage, 0)
        share = (100.0 * n / total) if total else 0.0
        print(f"  {stage:26s} {n:6d} {share:6.1f}%")

    print("\nWHY no_valid_candidate")
    print(f"  no strategy direction      {no_direction:6d}"
          f"  {_share(no_direction, no_direction + had_direction)}")
    print(f"  direction, floor only      {len(floor_only):6d}"
          f"  {_share(len(floor_only), no_direction + had_direction)}")
    print(f"  direction, structural      {structural_ticks:6d}"
          f"  {_share(structural_ticks, no_direction + had_direction)}")

    if all_scores:
        stats = _percentiles(all_scores)
        print("\nCOMPOSITE CONFIDENCE (ticks that HAD a direction)")
        print(f"  n={stats['n']}  min={stats['min']:.0f} "
              f"p50={stats['p50']:.0f} p90={stats['p90']:.0f} "
              f"max={stats['max']:.0f}")

    if floor_only:
        scores = [score for score, _ready, _verdict in floor_only]
        stats = _percentiles(scores)
        print()
        print("FLOOR-ONLY DEATHS (a floor change can move these)")
        print(f"  n={stats['n']}  min={stats['min']:.0f} "
              f"p50={stats['p50']:.0f} p90={stats['p90']:.0f} "
              f"max={stats['max']:.0f}")
        graded = sum(1 for _s, ready, _v in floor_only if ready)
        print(f"  already graded + confirmed (would be execution_ready "
              f"if valid): {graded}/{stats['n']}")
        verdicts = collections.Counter(
            verdict for _s, _r, verdict in floor_only
        )
        print("  their verdicts: " + ", ".join(
            f"{name}={n}" for name, n in verdicts.most_common(5)
        ))
        print("  admitted by floor (valid / actually execution_ready):")
        for floor in (75, 72, 70, 68, 65, 62, 60, 55, 50, 40):
            hits = [ready for score, ready, _v in floor_only
                    if score >= floor]
            if hits or floor in (70, 60, 50):
                print(f"    floor {floor:3d} -> {len(hits):4d} valid"
                      f" / {sum(1 for r in hits if r):3d} ready")

    if structural:
        print("\nSTRUCTURAL REFUSALS (a floor change cannot move these)")
        for reason, n in structural.most_common(8):
            print(f"  {n:5d} x {reason}")

    if stages.get("no_valid_candidate", 0) == 0:
        print("\n  every tick reached a valid candidate.")
    return 0


def _share(part, whole):
    return f"{(100.0 * part / whole):5.1f}%" if whole else "   0.0%"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="XRPUSD,DOGEUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--candles", type=int, default=1500)
    parser.add_argument("--stride", type=int, default=8)
    parser.add_argument("--balance", type=float, default=0.40)
    parser.add_argument(
        "--snapshot",
        help="read the frozen candle slice from this JSON file (comparable "
             "runs; the live archive moves every minute)",
    )
    parser.add_argument(
        "--without-higher-timeframes",
        action="store_true",
        help="measure the bare 1m path (what the earlier runs did); the "
             "default is production parity, where MTF can confirm at all",
    )
    parser.add_argument(
        "--save-snapshot",
        help="write the loaded slice here so a later run can reuse it",
    )
    args = parser.parse_args(argv)

    for raw in args.symbols.split(","):
        if not raw.strip():
            continue
        diagnose(
            normalize_symbol(raw.strip()),
            args.mode.upper(),
            args.candles,
            args.stride,
            args.balance,
            snapshot=args.snapshot,
            save_snapshot=args.save_snapshot,
            higher_timeframes=not args.without_higher_timeframes,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
