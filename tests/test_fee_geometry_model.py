"""
Tests for the fee-geometry model: touch semantics, fee math, sweep
aggregation, and report sanity on synthetic archives.
"""

import json

from tools.fee_geometry_model import (
    LONG,
    SHORT,
    _fee_share,
    _trade_outcome,
    fee_rate,
    sweep,
    wilder_atr,
)


def make_candles(rows):
    return [
        {"high": h, "low": l, "close": c, "open": o, "time": i}
        for i, (o, h, l, c) in enumerate(rows)
    ]


def test_both_touch_resolves_as_loss_first():
    candles = make_candles(
        [
            (100, 100.5, 99.5, 100),
            (100.8, 101.0, 100.2, 100.8),
            (101.5, 102.0, 99.0, 101.5),  # touches both -> worst case
        ]
    )
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
    exit_price, reason = _trade_outcome(highs, lows, closes, 0, LONG, 1.0, 2.0, 10)
    assert (exit_price, reason) == (99.0, "sl")


def test_short_symmetry():
    candles = make_candles(
        [
            (100, 100.5, 99.5, 100),
            (100.8, 101.0, 100.2, 100.8),
            (101.5, 102.0, 99.0, 101.5),
        ]
    )
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
    exit_price, reason = _trade_outcome(highs, lows, closes, 0, SHORT, 1.0, 2.0, 10)
    assert (exit_price, reason) == (101.0, "sl")


def test_entry_candle_does_not_resolve_itself():
    # SL far below; entry candle's own low must NOT stop it out.
    candles = make_candles(
        [
            (100, 100.5, 90.0, 100),
            (100.2, 100.4, 100.0, 100.2),
        ]
    )
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
    exit_price, reason = _trade_outcome(highs, lows, closes, 0, LONG, 1.0, 2.0, 10)
    assert reason == "timeout"
    assert exit_price == 100.2


def test_tp_hit_before_sl():
    candles = make_candles(
        [
            (100, 100.5, 99.5, 100),
            (100.8, 102.5, 99.8, 102.0),  # hits TP=+2, never SL=-1
        ]
    )
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
    exit_price, reason = _trade_outcome(highs, lows, closes, 0, LONG, 1.0, 2.0, 10)
    assert (exit_price, reason) == (102.0, "tp")


def test_fee_rate_matches_instrument_spec():
    assert abs(fee_rate() - 0.0005 * 1.18) < 1e-12


def test_fee_share_uses_gross_move_denominator():
    # 5.0 fees over 50.0 summed |move| = 10%; long/short netting must
    # never enter (a naive summed-PnL denominator would explode here).
    stats = {"trades": 10, "pnl_nofee": 0.0, "fees": 5.0, "gross_abs": 50.0}
    assert _fee_share(stats) == 10.0


def test_wilder_atr_converges_to_constant_range():
    candles = make_candles([(100, 101, 99, 100)] * 50)  # constant 2.0 TR
    atrs = wilder_atr(candles, period=14)
    assert atrs[13] is not None
    assert abs(atrs[-1] - 2.0) < 1e-9
    assert all(a is None for a in atrs[:13])


def test_sweep_on_synthetic_archive(tmp_path, monkeypatch):
    # Trendless random-ish walk: 400 candles, mild oscillation.
    rows = []
    price = 100.0
    for i in range(400):
        step = 0.5 if (i // 7) % 2 == 0 else -0.5
        o = price
        c = price + step
        h = max(o, c) + 0.3
        low = min(o, c) - 0.3
        rows.append((o, h, low, c))
        price = c
    path = tmp_path / "1m.json"
    path.write_text(json.dumps(make_candles(rows)), encoding="utf-8")

    from tools import fee_geometry_model as model

    monkeypatch.setattr(
        model, "_archive_path", lambda symbol: path
    )
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        model.run(symbols=("TESTUSD",), max_r=2.0, step_r=0.5)
    output = buffer.getvalue()
    assert "TESTUSD" in output
    assert "TP = " in output  # headline line rendered
