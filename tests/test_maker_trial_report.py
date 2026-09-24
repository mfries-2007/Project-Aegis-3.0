"""Maker trial report: the experiment's dependent variables, computed.

Fill-rate cells, adverse selection in ATR units (sign + magnitude on
hand-built candles), torn-line tolerance, and the empty-state message.
"""

import math

from tools.maker_trial_report import (
    ADVERSE_WINDOW,
    adverse_selection,
    fill_rate,
    load_events,
    print_report,
)


def _events():
    return [
        {"event": "REST_PLACED", "strategy": "FVG", "side": "BUY"},
        {"event": "REST_PLACED", "strategy": "FVG", "side": "BUY"},
        {"event": "REST_PLACED", "strategy": "FVG", "side": "SELL"},
        {"event": "REST_PLACED", "strategy": "Pullback", "side": "BUY"},
        {"event": "REST_FILLED", "strategy": "FVG", "side": "BUY",
         "symbol": "BTCUSD", "limit_price": 100.0,
         "at": "2026-09-24T10:00:00+00:00"},
        {"event": "REST_CANCELLED_TIMEOUT", "strategy": "FVG", "side": "BUY"},
        {"event": "REST_CANCELLED_CROSSED", "strategy": "FVG", "side": "SELL"},
        # Untracked stray row: must not crash the aggregation.
        {"event": "SOMETHING_ELSE"},
    ]


def test_fill_rate_counts_placements_and_outcomes():
    cells = fill_rate(_events())
    assert cells[("FVG", "BUY")]["placed"] == 2
    assert cells[("FVG", "BUY")]["filled"] == 1
    assert cells[("FVG", "BUY")]["timeout"] == 1
    assert cells[("FVG", "SELL")]["placed"] == 1
    assert cells[("FVG", "SELL")]["crossed"] == 1
    assert cells[("Pullback", "BUY")]["placed"] == 1
    assert cells[("Pullback", "BUY")]["filled"] == 0


def test_load_events_skips_torn_lines(tmp_path):
    path = tmp_path / "maker_events.jsonl"
    path.write_text(
        '{"event": "REST_PLACED", "strategy": "FVG", "side": "BUY"}\n'
        '{"event": "REST_FIL',  # torn writer
        encoding="utf-8",
    )
    rows = load_events(path)
    assert len(rows) == 1
    assert rows[0]["event"] == "REST_PLACED"
    assert load_events(tmp_path / "missing.jsonl") == []


def _btc_candles(start_epoch, count, base=100.0, step=-1.0):
    """A gentle trend starting AFTER start_epoch: candle i closes at
    base + step*i. For a BUY filled at 100 the drift is adverse."""
    candles = []
    for i in range(1, count + 1):
        close = base + step * i
        candles.append(
            {
                "time": start_epoch + i * 60,
                "open": close,
                "high": close + 0.5,
                "low": close - 0.5,
                "close": close,
                "volume": 1.0,
            }
        )
    return candles


def test_adverse_selection_is_positive_when_market_moves_against():
    from datetime import datetime, timezone

    fill_at = "2026-09-24T10:00:00+00:00"
    epoch = int(
        datetime(2026, 9, 24, 10, 0, tzinfo=timezone.utc).timestamp()
    )
    events = [
        {
            "event": "REST_FILLED",
            "strategy": "FVG",
            "side": "BUY",
            "symbol": "BTCUSD",
            "limit_price": 100.0,
            "at": fill_at,
        }
    ]
    # 6 candles after the fill drifting down 1/candle: adverse (price -
    # min(low))/atr is positive for a BUY.
    candles = {"BTCUSD": _btc_candles(epoch, 6)}
    result = adverse_selection(events, window=ADVERSE_WINDOW,
                               candles=candles)
    stats = result[("FVG", "BUY")]
    assert stats["fills"] == 1
    assert stats["mean_adverse_atr"] > 0
    assert stats["worst_adverse_atr"] >= stats["mean_adverse_atr"]


def test_adverse_selection_sells_measured_against_too():
    from datetime import datetime, timezone

    epoch = int(
        datetime(2026, 9, 24, 10, 0, tzinfo=timezone.utc).timestamp()
    )
    events = [
        {
            "event": "REST_FILLED",
            "strategy": "Pullback",
            "side": "SELL",
            "symbol": "BTCUSD",
            "limit_price": 100.0,
            "at": "2026-09-24T10:00:00+00:00",
        }
    ]
    # For a SELL filled at 100 with prices RISING after the fill,
    # adverse = (max(high) - price)/atr > 0.
    candles = {
        "BTCUSD": _btc_candles(epoch, 6, base=95.0, step=1.0)
    }
    result = adverse_selection(events, window=ADVERSE_WINDOW,
                               candles=candles)
    assert result[("Pullback", "SELL")]["mean_adverse_atr"] > 0


def test_adverse_selection_reports_unavailable_without_candles():
    assert adverse_selection(_events(), candles=None) == {}
    assert adverse_selection([], candles={"BTCUSD": []}) == {}


def test_report_prints_empty_state_and_cells(capsys):
    print_report([], {}, _print=print)
    out = capsys.readouterr().out
    assert "no rests placed yet" in out

    print_report(_events(), {}, _print=print)
    out = capsys.readouterr().out
    assert "FVG|BUY" in out
    assert "50%" in out
    assert "adverse selection: unavailable" in out
    assert "PROMOTE" in out
