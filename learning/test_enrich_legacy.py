"""Legacy record enrichment: signal-history join, fill-only-missing."""

import json

from learning.enrich_legacy import (
    build_signal_index,
    enrich_legacy_records,
    enrich_record,
    legacy_extra_for,
    load_signals,
    match_signal,
    signal_fields,
)


def signal(symbol, side, entry, time, strategy="Pullback", regime="TRENDING_BULL", mode="SCALP"):
    return {
        "id": f"{symbol}-{side}-{time}",
        "time": time,
        "symbol": symbol,
        "side": side,
        "entry": entry,
        "strategy": strategy,
        "mode": mode,
        "confidence": 81,
        "analysis": {
            "regime": regime,
            "trend": "BULLISH",
            "momentum": "STRONG_BULLISH",
            "strength": "STRONG",
            "indicators": {
                "atr14": 2.5,
                "ema20": 100.0,
                "ema50": 99.0,
                "macd": {"macd": 1.5, "signal": 1.0, "histogram": 0.5},
            },
        },
    }


def make_signal_store(tmp_path, signals):
    path = tmp_path / "signals.jsonl"
    path.write_text(
        "\n".join(json.dumps(s) for s in signals) + "\n", encoding="utf-8"
    )
    return path


def test_load_signals_skips_bad_lines(tmp_path):
    path = tmp_path / "signals.jsonl"
    path.write_text('{"broken"\n\n{"a": 1}\n', encoding="utf-8")
    signals = load_signals(path)
    assert signals == [{"a": 1}]
    assert load_signals(tmp_path / "missing.jsonl") == []


def test_build_signal_index_groups_and_sorts():
    index = build_signal_index(
        [
            signal("BTCUSD", "BUY", 100.0, "2026-09-02T10:00:00"),
            signal("BTCUSD", "BUY", 100.0, "2026-09-01T10:00:00"),
            signal("ETHUSD", "SELL", 50.0, "2026-09-01T09:00:00", strategy=None),
        ]
    )
    group = index[("BTCUSD", "BUY", 100.0)]
    assert [item["time"] for item in group] == [
        "2026-09-01T10:00:00",
        "2026-09-02T10:00:00",
    ]
    # A signal without strategy still indexes (fields just stay None).
    assert ("ETHUSD", "SELL", 50.0) in index


def test_match_signal_picks_latest_preceding():
    index = build_signal_index(
        [
            signal("BTCUSD", "BUY", 100.0, "2026-09-01T10:00:00"),
            signal("BTCUSD", "BUY", 100.0, "2026-09-03T10:00:00"),
        ]
    )
    matched = match_signal(
        index, "BTCUSD", "BUY", 100.0, at="2026-09-02T00:00:00"
    )
    assert matched["time"] == "2026-09-01T10:00:00"
    # Without a timestamp: latest of the key.
    assert match_signal(index, "BTCUSD", "BUY", 100.0)["time"] == (
        "2026-09-03T10:00:00"
    )
    # Different entry price: no match.
    assert match_signal(index, "BTCUSD", "BUY", 101.0) is None


def test_signal_fields_maps_indicators():
    # signal_fields consumes the index-item shape returned by
    # match_signal (regime/indicators lifted out of `analysis`).
    index = build_signal_index(
        [signal("BTCUSD", "BUY", 100.0, "2026-09-01T10:00:00")]
    )
    fields = signal_fields(match_signal(index, "BTCUSD", "BUY", 100.0))
    assert fields["strategy"] == "Pullback"
    assert fields["regime"] == "TRENDING_BULL"
    assert fields["session"] == "SCALP"
    assert fields["atr"] == 2.5
    assert fields["macd"] == 1.5  # flattened from the dict


def test_enrich_record_is_fill_only_missing():
    index = build_signal_index(
        [signal("BTCUSD", "BUY", 100.0, "2026-09-01T10:00:00")]
    )
    record = {"strategy": "Existing", "regime": None, "atr": None}
    changed = enrich_record(
        record,
        match_signal(index, "BTCUSD", "BUY", 100.0),
    )
    assert changed is True
    assert record["strategy"] == "Existing"  # untouched
    assert record["regime"] == "TRENDING_BULL"
    assert record["atr"] == 2.5


def test_enrich_legacy_records_sweeps_and_is_idempotent(tmp_path):
    learning = tmp_path / "learning"
    trade_dir = learning / "trades" / "signal"
    trade_dir.mkdir(parents=True)
    record = {
        "trade_id": "11",
        "source": "SIGNAL",
        "symbol": "BTCUSD",
        "side": "BUY",
        "entry": 100.0,
        "closed_at": "2026-09-02T00:00:00",
        "strategy": None,
        "regime": None,
    }
    path = trade_dir / "11.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    signals_path = make_signal_store(
        tmp_path,
        [signal("BTCUSD", "BUY", 100.0, "2026-09-01T10:00:00")],
    )

    first = enrich_legacy_records(
        base_dir=learning, signals_path=signals_path
    )
    assert first["scanned"] == 1
    assert first["enriched"] == 1
    healed = json.loads(path.read_text(encoding="utf-8"))
    assert healed["strategy"] == "Pullback"
    assert healed["regime"] == "TRENDING_BULL"

    # Second run: nothing left to change.
    second = enrich_legacy_records(
        base_dir=learning, signals_path=signals_path
    )
    assert second["enriched"] == 0
    assert second["unmatched"] == 0


def test_ingest_all_backfills_legacy_strategy_from_signals(tmp_path, monkeypatch):
    from learning.database import LearningDatabase

    signals_path = make_signal_store(
        tmp_path,
        [signal("BTCUSD", "BUY", 100.0, "2026-08-01T10:00:00")],
    )
    monkeypatch.setattr(
        "learning.enrich_legacy.SIGNALS_PATH", signals_path
    )

    database = LearningDatabase(base_dir=tmp_path / "learning")
    summary = database.ingest_all(
        completed_trades=[
            {
                "id": 7,
                "symbol": "BTCUSD",
                "strategy": None,
                "side": "BUY",
                "entry": 100.0,
                "timestamp": "2026-08-02T00:00:00",
                "exit_price": 101.0,
                "pnl": 5.0,
            }
        ],
        paper_trades=[],
    )
    assert summary["legacy_enriched"] == 0  # healed at build time, not on disk
    records = database.load_all()
    assert records[0]["strategy"] == "Pullback"
    assert records[0]["regime"] == "TRENDING_BULL"
    assert records[0]["session"] == "SCALP"


def test_legacy_extra_for_prefers_preceding_signal():
    index = build_signal_index(
        [
            signal("BTCUSD", "BUY", 100.0, "2026-09-01T10:00:00", mode="SCALP"),
            signal("BTCUSD", "BUY", 100.0, "2026-09-05T10:00:00", mode="SWING"),
        ]
    )
    extra = legacy_extra_for(
        index, "BTCUSD", "BUY", 100.0, closed_at="2026-09-02T00:00:00"
    )
    assert extra["session"] == "SCALP"
    assert extra["strategy"] == "Pullback"
    # No match at all -> empty extra, builder defaults stand.
    assert legacy_extra_for(index, "XRPUSD", "BUY", 1.0) == {}


def test_ingest_all_heals_legacy_paper_trades_without_context(
    tmp_path, monkeypatch
):
    """Legacy PAPER rows (no decision context, empty-string strategy)
    must heal from the signal history, not land in unknown groups."""
    from learning.database import LearningDatabase

    signals_path = make_signal_store(
        tmp_path,
        [signal("ETHUSD", "SELL", 100.0, "2026-09-16T09:00:00")],
    )
    monkeypatch.setattr(
        "learning.enrich_legacy.SIGNALS_PATH", signals_path
    )

    database = LearningDatabase(base_dir=tmp_path / "learning")
    summary = database.ingest_all(
        completed_trades=[],
        paper_trades=[
            {
                "id": "legacy-1",
                "symbol": "ETHUSD",
                "side": "SELL",
                "entry_price": 100,
                "stop_loss": 105,
                "take_profit": 90,
                "status": "CLOSED",
                "opened_at": "2026-09-16T10:00:00Z",
                "remaining_quantity": 0,
                "exit_price": 90,
                "closed_at": "2026-09-16T10:20:00Z",
                "close_reason": "TAKE_PROFIT",
                "strategy": "",
                "timeframe": "1m",
                "leverage": 2,
                "realized_pnl": 8.0,
                "fees": 0.0,
                "metadata": {"source": "PAPER_MANUAL"},
                "exits": [],
            }
        ],
    )
    assert summary["added"] == 1
    records = database.load_all()
    assert records[0]["strategy"] == "Pullback"
    assert records[0]["regime"] == "TRENDING_BULL"
