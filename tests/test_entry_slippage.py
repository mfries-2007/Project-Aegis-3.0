"""Entry-slippage distributions: sign, sessions, sources, defaults."""

from learning.entry_slippage import (
    _session_bucket,
    _slippage_bps_of,
    default_slippage_rate,
    slippage_distribution,
)


def _row(**overrides):
    row = {
        "symbol": "BTCUSD",
        "strategy": "FVG",
        "side": "BUY",
        "intended_entry": 100.0,
        "entry_fill_price": 100.05,
        "time": "2026-09-25T03:30:00",
    }
    row.update(overrides)
    return row


def test_sign_positive_when_buy_fills_above_intended():
    # BUY filled 5bp above intent = paid slippage.
    assert _slippage_bps_of(_row()) == 5.0


def test_sign_positive_when_sell_fills_below_intended():
    bps = _slippage_bps_of(_row(side="SELL", entry_fill_price=99.95))
    assert bps == 5.0


def test_precomputed_bps_field_wins():
    assert _slippage_bps_of(_row(entry_slippage_bps=-2.5)) == -2.5


def test_unmeasured_rows_yield_none():
    assert _slippage_bps_of(_row(intended_entry=None)) is None
    assert _slippage_bps_of(_row(entry_fill_price=0)) is None


def test_session_buckets_match_trainer_boundaries():
    assert _session_bucket(3.0) == "ASIA"
    assert _session_bucket(9.0) == "EU"
    assert _session_bucket(15.0) == "US"
    assert _session_bucket(None) == "UNKNOWN"


def test_distribution_cells_and_counts():
    rows = [
        _row(),
        _row(entry_fill_price=100.10),
        _row(strategy="FVG", time="2026-09-25T09:00:00",
             entry_fill_price=99.95),
        _row(strategy="Breakout", intended_entry=None),  # unmeasured
    ]
    result = slippage_distribution(rows)

    assert result["measured_rows"] == 3
    assert result["skipped_rows"] == 1
    asia = result["cells"]["FVG|ASIA"]
    assert asia["n"] == 2
    assert asia["mean_bps"] == 7.5
    assert asia["worst_bps"] == 10.0
    eu = result["cells"]["FVG|EU"]
    assert eu["n"] == 1 and eu["mean_bps"] == -5.0


def test_default_rate_floors_at_flat_estimate_until_worse_measured():
    flat = 0.0002
    good = slippage_distribution(
        [_row(entry_fill_price=100.01) for _ in range(6)]  # 1bp mean
    )
    assert default_slippage_rate(good) == flat  # floored

    bad_rows = [_row(entry_fill_price=100.05) for _ in range(6)]
    bad = slippage_distribution(bad_rows)  # 5bp mean = 0.0005
    rate = default_slippage_rate(bad)
    assert rate == 0.0005  # capped


def test_default_rate_none_when_nothing_measured():
    assert default_slippage_rate(
        {"cells": {}, "measured_rows": 0, "skipped_rows": 0}
    ) is None
