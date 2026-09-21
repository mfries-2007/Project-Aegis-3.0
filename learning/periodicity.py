"""Intraday volume periodicity (Chen, SSRN 3101695 applied).

The Kalman paper's durable insight: intraday volume has a strong
DETERMINISTIC periodic component plus a dynamic one. Crypto has no
open/close U-shape, but it has documented seasonality (Asia/EU/US
opens, funding timestamps, weekend thinning), so the same method
transfers: profile typical volume per UTC-hour bucket from stored
candles, then score the CURRENT hour against it.

Consumers:
- Decision context: decision_engine attaches `volume_bucket_ratio`
  (this hour's typical volume / the day's typical volume) to every
  candidate; the ML trainer consumes it as a numeric feature.
- Session research: the ratio is the paper's periodicity applied to
  volume; the same profile supports hour-bucketed expectancy cuts.
- Nightly: build_volume_profile() runs in the nightly job and persists
  data/learning/volume_profile.json (24 buckets per symbol, trailing
  PROFILE_DAYS).

Design choices:
- The FEATURE is the profile-relative ratio (hour's typical volume /
  the day's typical volume), not the raw ratio with a partial current
  hour — deterministic at decision time, no lookahead, no noise from
  an in-progress hour.
- Profiles are per-symbol (BTC and ETH seasonality differ) and keyed
  by UTC hour; DOW refinement is deliberately deferred until row
  volume justifies it (24 buckets first).
- Fail-open everywhere: no profile file, no candles, or malformed
  data yields None and consumers skip the feature. Research output
  never mutates execution.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

VOLUME_PROFILE_PATH = DATA_DIR / "learning" / "volume_profile.json"
PROFILE_DAYS = 30
BUCKETS = 24

_cache = {"mtime": None, "profiles": None}


def _reset_cache():
    """Test hook: forget the cached profile table."""
    _cache["mtime"] = None
    _cache["profiles"] = None


def _utc_hour(candle_time):
    """UTC hour (0-23) from a candle epoch-seconds timestamp."""
    try:
        return datetime.fromtimestamp(
            float(candle_time), tz=timezone.utc
        ).hour
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def build_volume_profile(candles_by_symbol, days=PROFILE_DAYS):
    """24-bucket mean-volume profile per symbol from stored candles.

    `candles_by_symbol`: {symbol: [candle, ...]} with `time` (epoch
    seconds) and `volume` fields. Only the trailing `days` of candles
    contribute. Buckets with no data are None (never invented).
    """
    cutoff = None
    profiles = {}
    for symbol, candles in (candles_by_symbol or {}).items():
        if not candles:
            continue
        latest = max(
            (float(c.get("time") or 0.0) for c in candles), default=0.0
        )
        if latest <= 0:
            continue
        if cutoff is None:
            cutoff = latest - days * 86400.0
        sums = [0.0] * BUCKETS
        counts = [0] * BUCKETS
        for candle in candles:
            try:
                ts = float(candle.get("time") or 0.0)
                volume = float(candle.get("volume") or 0.0)
            except (TypeError, ValueError):
                continue
            if ts < cutoff or ts <= 0:
                continue
            hour = _utc_hour(ts)
            if hour is None:
                continue
            sums[hour] += volume
            counts[hour] += 1
        bucket_means = [
            round(sums[h] / counts[h], 4) if counts[h] else None
            for h in range(BUCKETS)
        ]
        filled = sum(1 for value in bucket_means if value is not None)
        if not filled:
            continue
        day_mean = (
            sum(value for value in bucket_means if value is not None)
            / filled
        )
        profiles[str(symbol).strip().upper()] = {
            "bucket_mean_volume": bucket_means,
            "day_mean_volume": round(day_mean, 4),
            "buckets_filled": filled,
            "profile_days": int(days),
            "latest_candle_ts": latest,
            "generated_at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            ),
        }
    return profiles


def save_volume_profile(profiles, path=None):
    path = Path(path) if path else VOLUME_PROFILE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(profiles, indent=2, sort_keys=True), encoding="utf-8"
    )
    return path


def _load_profiles(path=None):
    """Profiles cached on file mtime; None-safe."""
    path = Path(path) if path else VOLUME_PROFILE_PATH
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    if _cache["mtime"] == mtime and _cache["profiles"] is not None:
        return _cache["profiles"]
    try:
        profiles = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _cache["mtime"] = mtime
        _cache["profiles"] = None
        return None
    _cache["mtime"] = mtime
    _cache["profiles"] = profiles
    return profiles


def bucket_ratio(symbol, candle_time=None, path=None):
    """(ratio, bucket) for one symbol at one candle time.

    ratio = this UTC hour's typical volume / the day's typical volume
    (>1 = this hour usually trades heavier than a normal hour).
    Returns (None, None) when anything is missing — fail-open.
    """
    try:
        profiles = _load_profiles(path)
        if not profiles:
            return None, None
        profile = profiles.get(str(symbol or "").strip().upper())
        if not isinstance(profile, dict):
            return None, None
        hour = _utc_hour(candle_time)
        if hour is None:
            # Fall back to wall-clock UTC when no candle time is given.
            hour = datetime.now(timezone.utc).hour
        day_mean = profile.get("day_mean_volume")
        buckets = profile.get("bucket_mean_volume") or []
        bucket_mean = (
            buckets[hour] if isinstance(buckets, list) and hour < len(buckets)
            else None
        )
        if not day_mean or not bucket_mean:
            return None, hour
        return round(float(bucket_mean) / float(day_mean), 4), hour
    except Exception:  # noqa: BLE001 - context enrichment never blocks
        return None, None


def print_profile(profiles) -> None:
    """Compact per-symbol printout for nightly logs."""
    for symbol, profile in (profiles or {}).items():
        buckets = profile.get("bucket_mean_volume") or []
        filled = profile.get("buckets_filled", 0)
        print(
            f"{symbol}: {filled}/24 buckets, day mean "
            f"{profile.get('day_mean_volume')}"
        )
        if filled:
            peak = max(
                (v for v in buckets if v is not None), default=None
            )
            if peak:
                print(f"  peak bucket volume: {peak}")
