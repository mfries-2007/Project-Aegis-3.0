"""Intraday volume periodicity: profile build + ratio lookups + wiring."""
import json

import numpy as np
import pytest

import learning.periodicity as periodicity
from learning.periodicity import (
    bucket_ratio,
    build_volume_profile,
    print_profile,
    save_volume_profile,
)


def _ts(hour, minute=0, day=1):
    """Epoch seconds for 2026-09-01 + day offset at a UTC hour."""
    from datetime import datetime, timezone

    base = datetime(2026, 9, day, hour, minute, tzinfo=timezone.utc)
    return base.timestamp()


def _candles_for(hours, volume_by_hour, day=1):
    out = []
    for hour in hours:
        out.append(
            {
                "time": _ts(hour, day=day),
                "open": 1.0,
                "high": 1.0,
                "low": 1.0,
                "close": 1.0,
                "volume": volume_by_hour[hour],
            }
        )
    return out


def test_profile_builds_24_buckets_and_day_mean():
    # Two candles per hour at known volumes -> bucket means are exact.
    hours = list(range(24))
    volumes = {h: 100.0 + 10.0 * h for h in hours}
    candles = []
    for day in (1, 2):
        candles.extend(_candles_for(hours, volumes, day=day))
    profiles = build_volume_profile({"BTCUSD": candles}, days=30)
    profile = profiles["BTCUSD"]
    assert profile["buckets_filled"] == 24
    assert profile["bucket_mean_volume"][10] == pytest.approx(200.0)
    assert profile["day_mean_volume"] == pytest.approx(
        sum(volumes.values()) / 24.0, rel=1e-3
    )
    # latest candle is day 2, 23:00
    assert profile["latest_candle_ts"] == _ts(23, day=2)


def test_profile_respects_day_cutoff():
    # One candle 40 days old must be excluded by the 30-day window.
    from datetime import datetime, timezone

    old = datetime(2026, 7, 1, 5, tzinfo=timezone.utc).timestamp()
    fresh = _ts(5)
    candles = [
        {"time": old, "volume": 999999.0},
        {"time": fresh, "volume": 100.0},
    ]
    profiles = build_volume_profile({"BTCUSD": candles}, days=30)
    assert profiles["BTCUSD"]["bucket_mean_volume"][5] == pytest.approx(100.0)


def test_bucket_ratio_peak_vs_trough():
    volumes = {h: (500.0 if h in (13, 14) else 100.0) for h in range(24)}
    candles = _candles_for(range(24), volumes)
    profiles = build_volume_profile({"BTCUSD": candles})
    path = save_volume_profile(profiles, path=None) if False else None
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "vp.json"
        save_volume_profile(profiles, path=path)
        periodicity._reset_cache()
        peak_ratio, peak_bucket = bucket_ratio(
            "BTCUSD", _ts(13), path=path
        )
        base_ratio, _ = bucket_ratio("BTCUSD", _ts(3), path=path)
    assert peak_bucket == 13
    # Day mean = (500*2 + 100*22)/24 = 133.33 -> peak 500/133.33 = 3.75.
    assert peak_ratio == pytest.approx(3.75, rel=1e-3)
    assert base_ratio == pytest.approx(0.75, rel=1e-3)
    assert peak_ratio > base_ratio


def test_ratio_fails_open_without_profile():
    with pytest.MonkeyPatch.context() as m:
        m.setattr(
            periodicity,
            "VOLUME_PROFILE_PATH",
            periodicity.Path("Z:/definitely/missing.json"),
        )
        periodicity._reset_cache()
        ratio, bucket = bucket_ratio("BTCUSD", _ts(10))
    assert ratio is None


def test_ratio_handles_unknown_symbol_and_bad_time():
    import tempfile
    from pathlib import Path

    volumes = {h: 100.0 for h in range(24)}
    profiles = build_volume_profile({"BTCUSD": _candles_for(range(24), volumes)})
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "vp.json"
        save_volume_profile(profiles, path=path)
        periodicity._reset_cache()
        assert bucket_ratio("SOLUSD", _ts(10), path=path) == (None, None)
        # Malformed/None candle times fall back to wall-clock UTC by
        # design (fail-open): a valid hour key and ratio come back.
        ratio, hour = bucket_ratio("BTCUSD", "not-a-time", path=path)
        assert ratio is not None and 0 <= hour <= 23
        ratio, hour = bucket_ratio("BTCUSD", None, path=path)
        assert ratio is not None and 0 <= hour <= 23


def test_context_join_flattens_volume_ratio():
    from learning.context_join import extract_market_state

    context = {
        "decision": {"confidence": 80, "volume_bucket_ratio": 1.47},
        "regime": "TRENDING_BULL",
    }
    fields = extract_market_state(context)
    assert fields["volume_bucket_ratio"] == pytest.approx(1.47)


def test_trainer_emits_volume_bucket_ratio_feature():
    from learning.model_trainer import NUMERIC_FEATURES, _numeric_features

    assert "volume_bucket_ratio" in NUMERIC_FEATURES
    import pandas as pd

    frame = pd.DataFrame(
        [
            {"rsi": 55.0, "volume_bucket_ratio": 1.2},
            {"rsi": 65.0, "volume_bucket_ratio": None},
        ]
    )
    out = _numeric_features(frame)
    assert "volume_bucket_ratio" in out.columns
    assert out["volume_bucket_ratio"].iloc[0] == pytest.approx(1.2)
    assert np.isnan(out["volume_bucket_ratio"].iloc[1])


def test_print_profile_smoke(capsys):
    volumes = {h: 100.0 for h in range(24)}
    print_profile(build_volume_profile({"BTCUSD": _candles_for(range(24), volumes)}))
    out = capsys.readouterr().out
    assert "24/24 buckets" in out
