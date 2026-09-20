"""Nightly ML trainer tests (docs/ML_PIPELINE.md).

Locks in: the vectorized frame build (equivalence with the per-record
legacy path for the overlap features), money-math and source
exclusions, time-ordered folds, and ship gates.
"""

from learning import model_trainer as trainer
from learning.features import build_feature_vector


def _record(trade_id=1, **overrides):
    record = {
        "trade_id": str(trade_id),
        "source": "SIGNAL",
        "symbol": "BTCUSD",
        "strategy": "Trend Following",
        "side": "BUY",
        "session": "SCALP",
        "regime": "TRENDING_BULL",
        "entry": 60000.0,
        "stop_loss": 59900.0,
        "take_profit": 60300.0,
        "exit_price": 60200.0,
        "leverage": 1.0,
        "quantity": 0.001,
        "lots": 1,
        "fees": 0.07,
        "confidence": 75.0,
        "rsi": 55.0,
        "adx": 25.0,
        "atr": 120.0,
        "ema20": 60100.0,
        "ema50": 59900.0,
        "spread": 0.01,
        "bid_depth": 3.0,
        "ask_depth": 2.0,
        "holding_minutes": 40.0,
        "opened_at": "2026-09-18T10:00:00",
        "closed_at": f"2026-09-18T10:{trade_id:02d}:00",
        "pnl": 10.0,
        "result": "WIN",
    }
    record.update(overrides)
    return record


def test_frame_build_matches_legacy_path_on_overlap():
    """Vectorized features equal the per-record legacy values."""
    record = _record()
    frame, context_bad = trainer.build_frame([record])

    legacy = build_feature_vector(record)
    row = frame.iloc[0]

    assert context_bad == []
    assert bool(row["eligible"]) is True
    assert bool(row["profitable"]) is True
    assert row["risk_reward_ratio"] == legacy["risk_reward_ratio"] == 3.0
    assert (
        row["risk_distance_pct"]
        == legacy["risk_distance_pct"]
        == (100.0 / 60000.0)
    )


def test_frame_excludes_bad_source_money_and_context():
    good = _record(1)
    manual = _record(2, source="MANUAL")
    bad_money = _record(3, quantity=0.005)  # not 1 lot x 0.001
    no_context = _record(4)
    for key in ("rsi", "adx", "atr", "ema20", "ema50"):
        no_context.pop(key)

    frame, context_bad = trainer.build_frame(
        [good, manual, bad_money, no_context]
    )

    assert bool(frame.loc[0, "eligible"]) is True
    assert bool(frame.loc[1, "eligible"]) is False  # MANUAL review-only
    assert bool(frame.loc[2, "eligible"]) is False  # money math fails
    assert bool(frame.loc[3, "eligible"]) is False  # context missing
    assert "4" in context_bad


def test_folds_are_chronological_and_masks_split_rows():
    records = [
        _record(trade_id=index, closed_at=f"2026-09-18T1{index // 10}:00:00")
        for index in range(1, 61)
    ]
    frame, _ = trainer.build_frame(records)
    plan, eligible = trainer.expanding_time_folds(frame, folds=3)

    assert len(plan) == 2
    train_times = eligible.loc[plan[1]["train_index"], "closed_at"]
    test_times = eligible.loc[plan[1]["test_index"], "closed_at"]
    assert train_times.max() <= test_times.min()
    assert set(plan[0]["train_index"]) | set(plan[0]["test_index"]) == set(
        eligible.index[:40]
    )


def test_gate_verdict_needs_all_three_conditions():
    ship, _ = trainer.gate_verdict(
        {"oos_auc": 0.7, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 40, "folds_evaluated": 2}
    )
    assert ship is True

    for report in (
        {"oos_auc": 0.5, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 40, "folds_evaluated": 2},
        {"oos_auc": 0.7, "ev_at_cutoff": -0.1,
         "samples_at_cutoff": 40, "folds_evaluated": 2},
        {"oos_auc": 0.7, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 5, "folds_evaluated": 2},
        {"oos_auc": None, "ev_at_cutoff": 0.0,
         "samples_at_cutoff": 0, "folds_evaluated": 0},
    ):
        ship, reasons = trainer.gate_verdict(report)
        assert ship is False
        assert reasons


def test_nightly_skips_and_keeps_previous_on_few_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(trainer, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(trainer, "METADATA_PATH", tmp_path / "metadata.json")

    metadata = trainer.train_nightly(records=[_record(1)])
    assert metadata["eligible_rows"] == 1
    assert metadata["kept_previous"] is True
    assert metadata["ship"] is False
    assert "only 1 eligible rows" in metadata["skipped"]


def test_predict_proba_never_raises_without_model(tmp_path, monkeypatch):
    monkeypatch.setattr(trainer, "MODEL_PATH", tmp_path / "missing.pkl")
    assert trainer.predict_proba([_record(1)]) == []
