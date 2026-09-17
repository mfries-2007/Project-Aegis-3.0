"""File-based learning database and research training."""

from learning.database import LearningDatabase
from learning.features import build_feature_vector
from learning.labels import label_record
from learning.training import (
    NaiveBayes,
    build_training_table,
    evaluate,
    load_model,
    save_model,
    threshold_table,
    train_and_save,
)


def signal_row(pnl, symbol="BTCUSD", strategy="Trend Following", rr=2.0):
    return {
        "id": pnl,
        "symbol": symbol,
        "strategy": strategy,
        "side": "BUY",
        "entry": 100,
        "stop_loss": 90,
        "take_profit": 100 + 10 * rr,
        "exit_price": 110 if pnl > 0 else 85,
        "pnl": pnl,
        "r_multiple": pnl / 10,
        "confidence": 80,
        "result": "WIN" if pnl > 0 else "LOSS",
        "timestamp": "2026-09-17T10:20:00",
        "quantity": 1,
        "leverage": 1,
        "fees": 0.0,
        "pnl_per_unit": pnl,
    }


def paper_row(trade_id, pnl):
    return {
        "id": trade_id,
        "symbol": "ETHUSD",
        "side": "SELL",
        "quantity": 1,
        "entry_price": 100,
        "stop_loss": 105,
        "take_profit": 90,
        "status": "CLOSED",
        "opened_at": "2026-09-17T10:00:00Z",
        "remaining_quantity": 0,
        "exit_price": 90 if pnl > 0 else 105,
        "closed_at": "2026-09-17T10:20:00Z",
        "close_reason": "TAKE_PROFIT",
        "strategy": "Breakout",
        "timeframe": "5m",
        "leverage": 2,
        "realized_pnl": pnl,
        "fees": 0.0,
        "metadata": {"source": "PAPER_SYSTEM"},
        "exits": [],
    }


def make_database(tmp_path):
    return LearningDatabase(base_dir=tmp_path / "learning")


def test_ingest_is_deduplicated_by_trade_id(tmp_path):
    database = make_database(tmp_path)

    first = database.ingest_all(
        completed_trades=[signal_row(10.0)], paper_trades=[]
    )
    second = database.ingest_all(
        completed_trades=[signal_row(10.0)], paper_trades=[]
    )

    assert first == {
        "added": 1,
        "duplicate": 0,
        "skipped": 0,
        "legacy_enriched": 0,
    }
    assert second == {
        "added": 0,
        "duplicate": 1,
        "skipped": 0,
        "legacy_enriched": 0,
    }


def test_records_are_stored_as_json_files_per_source(tmp_path):
    database = make_database(tmp_path)
    database.ingest_all(
        completed_trades=[signal_row(10.0)],
        paper_trades=[paper_row("p1", 5.0)],
    )

    signal_dir = tmp_path / "learning" / "trades" / "signal"
    paper_file = tmp_path / "learning" / "trades" / "paper_system" / "p1.json"

    assert any(signal_dir.glob("*.json")), "signal record stored on disk"
    assert paper_file.exists()

    record = __import__("json").loads(paper_file.read_text(encoding="utf-8"))
    assert record["pnl"] == 5.0
    assert record["source"] == "PAPER_SYSTEM"

    assert (tmp_path / "learning" / "index.jsonl").exists()


def test_load_all_returns_joined_records(tmp_path):
    database = make_database(tmp_path)
    database.ingest_all(
        completed_trades=[signal_row(10.0), signal_row(-4.0, symbol="ETHUSD")],
        paper_trades=[paper_row("p1", 5.0)],
    )

    records = database.load_all()

    assert len(records) == 3
    symbols = {record["symbol"] for record in records}
    assert symbols == {"BTCUSD", "ETHUSD"}


def test_stats_aggregate_outcomes(tmp_path):
    database = make_database(tmp_path)
    database.ingest_all(
        completed_trades=[signal_row(10.0), signal_row(-4.0)],
        paper_trades=[paper_row("p1", 5.0)],
    )

    stats = database.stats()

    assert stats["trades"] == 3
    assert stats["wins"] == 2
    assert stats["losses"] == 1
    assert stats["total_pnl"] == 11.0
    assert round(stats["win_rate"], 1) == 66.7


def test_reindex_rebuilds_index_from_files(tmp_path):
    database = make_database(tmp_path)
    database.ingest_all(completed_trades=[signal_row(10.0)], paper_trades=[])

    assert database.reindex() == 1
    assert len(database.load_all()) == 1


def test_open_trades_are_skipped(tmp_path):
    database = make_database(tmp_path)

    summary = database.ingest_all(
        completed_trades=[{**signal_row(10.0), "exit_price": None}],
        paper_trades=[{**paper_row("p1", 5.0), "status": "OPEN"}],
    )

    assert summary == {
        "added": 0,
        "duplicate": 0,
        "skipped": 0,
        "legacy_enriched": 0,
    }


def test_feature_vector_is_deterministic_and_explainable():
    record = {
        "entry": 100,
        "stop_loss": 90,
        "take_profit": 120,
        "exit_price": 120,
        "leverage": 5,
        "quantity": 1,
        "confidence": 80,
        "side": "BUY",
        "result": "WIN",
    }

    first = build_feature_vector(record)
    second = build_feature_vector(record)

    assert first == second
    assert first["risk_reward_ratio"] == 2.0
    assert first["risk_distance_pct"] == 0.1
    assert first["side_is_buy"] == 1.0
    assert first["confidence"] == 80


def test_labels_reject_unknown_pnl():
    labels, reason = label_record({"pnl": None})

    assert labels is None
    assert reason


def test_naive_bayes_separates_learns_classes():
    rows = []
    # Profitable setups: high R:R; losing setups: poor R:R.
    for _ in range(6):
        rows.append(
            {
                "risk_reward_ratio": 3.0,
                "risk_distance_pct": 0.01,
                "leverage": 1,
                "planned_risk_amount": 10,
                "fee_drag": 0.1,
                "confidence": 85,
                "side_is_buy": 1,
                "profitable": True,
                "pnl": 20,
            }
        )
    for _ in range(6):
        rows.append(
            {
                "risk_reward_ratio": 0.5,
                "risk_distance_pct": 0.01,
                "leverage": 1,
                "planned_risk_amount": 10,
                "fee_drag": 0.1,
                "confidence": 85,
                "side_is_buy": 1,
                "profitable": False,
                "pnl": -20,
            }
        )

    model = NaiveBayes()
    model.fit(rows)

    assert model.predict(rows[0]) is True
    assert model.predict(rows[-1]) is False

    evaluation = evaluate(model, rows)
    assert evaluation["accuracy"] == 1.0


def test_threshold_table_buckets_by_predicted_probability():
    rows = [
        {
            "risk_reward_ratio": 3.0,
            "risk_distance_pct": 0.01,
            "leverage": 1,
            "planned_risk_amount": 10,
            "fee_drag": 0.1,
            "confidence": 90,
            "side_is_buy": 1,
            "profitable": True,
            "pnl": 20,
        },
        {
            "risk_reward_ratio": 0.4,
            "risk_distance_pct": 0.01,
            "leverage": 1,
            "planned_risk_amount": 10,
            "fee_drag": 0.1,
            "confidence": 40,
            "side_is_buy": 0,
            "profitable": False,
            "pnl": -20,
        },
    ]

    model = NaiveBayes()
    model.fit(rows)
    table = threshold_table(rows, model)

    assert table
    high = table[-1]
    assert high["trades"] >= 1
    assert high["win_rate"] == 100.0


def test_model_save_and_load_roundtrip(tmp_path):
    records = [
        {**build_feature_vector(signal_row(10.0)), "pnl": 10.0,
         "profitable": True, "result": "WIN"},
    ]

    rows, skipped = build_training_table(records)

    assert rows, "a labelled record must produce a training row"
    assert skipped == []

    model = NaiveBayes()
    model.fit(rows)
    path = save_model(model, destination=tmp_path / "model.json")

    loaded = load_model(destination=tmp_path / "model.json")

    assert path.exists()
    assert loaded is not None
    assert loaded.trained
    assert loaded.predict(rows[0]) == model.predict(rows[0])


def test_train_and_save_pipeline_reports(tmp_path, monkeypatch):
    import learning.training as training

    records = [
        {**signal_row(10.0), "exit_price": 120, "pnl": 10.0,
         "profitable": True},
        {**signal_row(-4.0), "pnl": -4.0, "profitable": False},
    ]
    rows, skipped = training.build_training_table(records)

    assert rows, "records with pnl must produce training rows"
    assert skipped == []

    model = training.train_model(rows)
    evaluation = training.evaluate(model, rows)

    assert evaluation["rows"] == len(rows)
    assert evaluation["accuracy"] is not None
