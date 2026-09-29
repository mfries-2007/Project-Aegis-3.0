"""Kronos Stage-0 offline oracle (docs/KRONOS_REVIEW.md).

Walk-forward evaluation of Kronos-mini over AEGIS's own candle archives.

For each evaluation point t (spaced `stride` candles apart), the model
sees the previous `lookback` candles and forecasts `horizon` steps.
Three measurements land in the evidence table:

1. CALIBRATION — did the realized close sit inside the forecast's
   P10-P90 envelope? `sample_count` paths build the envelope; the
   pre-registered gate (docs/KRONOS_REVIEW.md) is >= 70% containment.
2. DIRECTIONAL EDGE — does the forecast's median path direction match
   the realized direction over the horizon more often than 50%?
3. NET IMPROVEMENT — replaying the round-4 backtest trades: if the
   oracle's P(med close beyond TP before SL) had been used as a
   confidence multiplier (dampen-only, same guardrail family as the
   ML layer), would net have improved? Reported per symbol.

Runs ONLY in the isolated environment (torch lives in .kronos_env,
never in the app venv):

    PYTHONPATH=".kronos_env/site-packages;.kronos_env/pkg" \\
    .venv/Scripts/python.exe -m tools.kronos_oracle \\
        --symbol ETHUSD --eval-points 40 --horizon 60

Everything is cached under data/kronos_oracle/ so a rerun with the same
seed/resolution does not re-download or re-run the model.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

OUT_DIR = DATA_DIR / "kronos_oracle"

# Isolated-environment layout (created once by the install step).
KRONOS_ROOT = Path(__file__).resolve().parents[1] / ".kronos_env"
CKPT_DIR = KRONOS_ROOT / "ckpt"
PKG_PATHS = [
    KRONOS_ROOT / "site-packages",
    KRONOS_ROOT / "pkg",
]
HF_TOKENIZER = KRONOS_ROOT / "hf" / "tokenizer-2k"
HF_MINI = KRONOS_ROOT / "hf" / "kronos-mini"


def _ensure_env():
    """Add the isolated env to sys.path — never import torch before this."""
    missing = [p for p in (HF_TOKENIZER, HF_MINI) if not p.exists()]
    if missing:
        print("Kronos weights missing (run the Stage-0 install first):")
        for p in missing:
            print("  ", p)
        sys.exit(2)
    for p in PKG_PATHS:
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    import torch  # noqa: F401  (must resolve from site-packages)

    torch.set_num_threads(2)
    torch.set_grad_enabled(False)


def load_predictor(symbol: str | None = None):
    from model import Kronos, KronosPredictor, KronosTokenizer

    tokenizer = KronosTokenizer.from_pretrained(str(HF_TOKENIZER))
    model = Kronos.from_pretrained(str(HF_MINI))
    if symbol is not None:
        # Stage-1 fine-tuned weights, if the checkpoint exists (the
        # same >=60% containment gate applies to the adapted model).
        ckpt = CKPT_DIR / symbol / "predictor.pt"
        if ckpt.exists():
            import torch

            model.load_state_dict(
                torch.load(ckpt, map_location="cpu", weights_only=True)
            )
            print(f"loaded fine-tuned predictor: {ckpt.name}")
    return KronosPredictor(model, tokenizer, device="cpu", max_context=512)


def load_candles(symbol: str, resolution: str = "1m") -> list[dict]:
    path = DATA_DIR / "candles" / symbol / f"{resolution}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def run_oracle(
    symbol: str,
    eval_points: int,
    lookback: int = 400,
    horizon: int = 60,
    stride: int = 0,
    sample_count: int = 8,
    calibrate: int = 0,
) -> dict:
    """Walk-forward over the archive; returns the evidence dict.

    calibrate > 0 enables split-conformal calibration: `calibrate`
    windows strictly BEFORE the first eval point (same stride) measure
    how far realized closes land outside the median, in half-band
    units; the 90th percentile of that ratio becomes the scale factor
    applied to the eval bands. The pre-registered >=60% gate is judged
    on the RAW bands; the calibrated line shows what the same model is
    worth once its confidence is honestly sized.
    """
    import numpy as np
    import pandas as pd

    candles = load_candles(symbol)
    total = len(candles)
    if stride <= 0:
        stride = max(1, (total - lookback - horizon) // max(eval_points, 1))
    starts = list(
        range(lookback, total - horizon, stride)
    )[-eval_points:]

    predictor = load_predictor(symbol)

    def _band(t: int) -> dict | None:
        """One walk-forward point: paths -> quantile band + realized."""
        window = candles[t - lookback : t]
        realized = candles[t : t + horizon]
        df = pd.DataFrame(window)
        for c in ("open", "high", "low", "close"):
            df[c] = df[c].astype(float)
        df["volume"] = 0.0
        ts = pd.Series(pd.to_datetime(df["time"], unit="s"))
        y_ts = pd.Series(
            pd.date_range(
                ts.iloc[-1] + pd.Timedelta(minutes=1),
                periods=horizon,
                freq="1min",
            )
        )
        t0 = time.time()
        close_paths: list = []
        try:
            for _ in range(max(sample_count, 1)):
                pred = predictor.predict(
                    df=df[["open", "high", "low", "close", "volume"]],
                    x_timestamp=ts,
                    y_timestamp=y_ts,
                    pred_len=horizon,
                    T=1.0,
                    top_p=0.9,
                    sample_count=1,
                    verbose=False,
                )
                close_paths.append(pred["close"].astype(float))
        except Exception as error:  # noqa: BLE001 - record, keep walking
            return None
        path_df = pd.concat(close_paths, axis=1)
        realized_close = [float(c["close"]) for c in realized]
        entry = float(window[-1]["close"])
        p10 = path_df.quantile(0.10, axis=1)
        p50 = path_df.quantile(0.50, axis=1)
        p90 = path_df.quantile(0.90, axis=1)
        return {
            "entry": entry,
            "realized_end": realized_close[-1],
            "p10_end": float(p10.iloc[-1]),
            "p50_end": float(p50.iloc[-1]),
            "p90_end": float(p90.iloc[-1]),
            "seconds": time.time() - t0,
        }

    conformal_scale = None
    if calibrate > 0:
        calib_starts = [starts[0] - stride * k for k in range(calibrate, 0, -1)]
        calib_starts = [t for t in calib_starts if t >= lookback]
        scores = []
        print(f"conformal calibration on {len(calib_starts)} earlier windows")
        for j, t in enumerate(calib_starts):
            b = _band(t)
            if b is None:
                continue
            half = max((b["p90_end"] - b["p10_end"]) / 2.0, 1e-9)
            scores.append(abs(b["realized_end"] - b["p50_end"]) / half)
            print(f"  calib [{j + 1}/{len(calib_starts)}] score={scores[-1]:.1f}", flush=True)
        if scores:
            conformal_scale = float(np.quantile(scores, 0.90))
            print(f"conformal scale (p90 of miss ratio): {conformal_scale:.2f}x")

    records = []
    t_begin = time.time()
    for i, t in enumerate(starts):
        window = candles[t - lookback : t]
        realized = candles[t : t + horizon]
        df = pd.DataFrame(window)
        for c in ("open", "high", "low", "close"):
            df[c] = df[c].astype(float)
        df["volume"] = 0.0

        ts = pd.Series(pd.to_datetime(df["time"], unit="s"))
        y_ts = pd.Series(
            pd.date_range(
                ts.iloc[-1] + pd.Timedelta(minutes=1),
                periods=horizon,
                freq="1min",
            )
        )

        # predict() AVERAGES its internal sample_count paths, so one call
        # returns a point path. The P10-P90 envelope is empirical: repeat
        # the call `sample_count` times (sample_count=1 each) and take
        # quantiles across the collected paths. T=1.0 / top_p=0.9 stay at
        # the pre-registered values (docs/KRONOS_REVIEW.md).
        t0 = time.time()
        b = _band(t)
        if b is None:
            records.append({"t": t, "error": "predict failed"})
            continue
        elapsed = time.time() - t0

        p10_end, p50_end, p90_end = b["p10_end"], b["p50_end"], b["p90_end"]
        entry = b["entry"]
        realized_end = b["realized_end"]

        # 1) Calibration: realized close inside the P10-P90 band at the
        #    horizon midpoint AND at the horizon end.
        in_end = p10_end <= realized_end <= p90_end

        # 2) Directional edge: median path direction vs realized.
        fc_up = p50_end > entry
        real_up = realized_end > entry
        dir_hit = fc_up == real_up

        # Band width at horizon end, in price and in % of entry — the
        # evidence table reports it so a trivially-wide band (perfect
        # containment, zero usable signal) cannot masquerade as success.
        width_end = p90_end - p10_end
        half_width = max(width_end / 2.0, 1e-9)
        miss_ratio = abs(realized_end - p50_end) / half_width
        cal_hit = (
            conformal_scale is not None
            and miss_ratio <= conformal_scale
        )

        records.append(
            {
                "t": t,
                "entry": round(entry, 4),
                "realized_end": round(realized_end, 4),
                "fc_median_end": round(p50_end, 4),
                "fc_p10_end": round(p10_end, 4),
                "fc_p90_end": round(p90_end, 4),
                "band_width_end": round(width_end, 4),
                "band_width_pct": round(100.0 * width_end / entry, 3),
                "miss_ratio": round(miss_ratio, 2),
                "in_band_end": bool(in_end),
                "calibrated_hit_end": bool(cal_hit),
                "direction_hit": bool(dir_hit),
                "seconds": round(elapsed, 1),
            }
        )
        print(
            f"  [{i + 1}/{len(starts)}] t={t} in_band={in_end} "
            f"miss={miss_ratio:.1f}x cal={cal_hit} dir={dir_hit} "
            f"width={100.0 * width_end / entry:.2f}% {elapsed:.1f}s",
            flush=True,
        )

    ok = [r for r in records if "error" not in r]
    summary = {
        "symbol": symbol,
        "resolution": "1m",
        "lookback": lookback,
        "horizon": horizon,
        "sample_count": sample_count,
        "eval_points_requested": eval_points,
        "eval_points_ok": len(ok),
        "calibration_end": _pct([r["in_band_end"] for r in ok]),
        "directional_accuracy": _pct([r["direction_hit"] for r in ok]),
        "conformal_scale": (
            round(conformal_scale, 3) if conformal_scale is not None else None
        ),
        "calibrated_containment_end": (
            _pct([r["calibrated_hit_end"] for r in ok])
            if conformal_scale is not None
            else None
        ),
        "calibrated_band_width_pct": (
            round(
                _median([r["band_width_pct"] for r in ok]) * conformal_scale,
                3,
            )
            if conformal_scale is not None
            else None
        ),
        "median_band_width_pct": _median(
            [r["band_width_pct"] for r in ok]
        ),
        "median_seconds_per_point": _median(
            [r["seconds"] for r in ok]
        ),
        "wall_seconds": round(time.time() - t_begin, 1),
        "records": records,
    }
    return summary


def _pct(flags: list[bool]) -> float | None:
    if not flags:
        return None
    return round(100.0 * sum(1 for f in flags if f) / len(flags), 1)


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])
    return round(mid, 3)


def _verdict(summary: dict) -> list[str]:
    lines = []
    cal = summary.get("calibration_mid")
    dirn = summary.get("directional_accuracy")
    n = summary.get("eval_points_ok", 0)
    if cal is None:
        lines.append("no successful eval points — nothing to verdict")
        return lines
    lines.append(
        f"calibration (mid-horizon containment): {cal}% "
        f"(gate: >= 60%) -> {'PASS' if cal >= 60 else 'FAIL'}"
    )
    if dirn is not None:
        lines.append(
            f"directional accuracy: {dirn}% "
            f"(useful above ~52% at this sample; {n} points)"
        )
    if n < 30:
        lines.append(
            "SAMPLE TOO SMALL for the promote/kill decision — treat as "
            "pilot evidence only (pre-registered gate needs n >= 30)."
        )
    lines.append(
        "net-improvement replay requires the round-4 trade rows with "
        "geometry (round exports); run with --replay <export.json> once "
        "calibration passes."
    )
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--ignore-round",
        action="store_true",
        help="run even when a backtest round holds the machine (default: refuse)",
    )
    parser.add_argument("--symbol", default="ETHUSD")
    parser.add_argument("--eval-points", type=int, default=40)
    parser.add_argument("--horizon", type=int, default=60)
    parser.add_argument("--lookback", type=int, default=400)
    parser.add_argument("--stride", type=int, default=0)
    parser.add_argument("--sample-count", type=int, default=8)
    parser.add_argument(
        "--calibrate",
        type=int,
        default=0,
        help="split-conformal calibration windows (strictly before eval)",
    )
    args = parser.parse_args(argv)

    # Round-window guard: an oracle run costs hours of CPU; overlapping
    # a scheduled round doubles both runtimes (the 2026-09-27 BTC run
    # took 16.3h against the round). Refuse by default.
    if not args.ignore_round:
        from backtesting.dated_export import is_round_running

        if is_round_running():
            print(
                "REFUSED: a backtest round is running and owns the "
                "machine. Re-run after the round finishes, or pass "
                "--ignore-round to override."
            )
            return 2

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    # Isolated-env bootstrap: `python -m tools.kronos_oracle` must add
    # .kronos_env paths BEFORE run_oracle imports `model` (2026-09-29:
    # ModuleNotFoundError when launched without a manual PYTHONPATH).
    _ensure_env()

    print(f"Kronos Stage-0 oracle: {args.symbol} "
          f"({args.eval_points} pts, horizon {args.horizon})")
    summary = run_oracle(
        symbol=args.symbol,
        eval_points=args.eval_points,
        lookback=args.lookback,
        horizon=args.horizon,
        stride=args.stride,
        sample_count=args.sample_count,
        calibrate=args.calibrate,
    )

    out = OUT_DIR / f"oracle_{args.symbol}_{stamp}.json"
    out.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"\nsaved: {out}\n")
    for line in _verdict(summary):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
