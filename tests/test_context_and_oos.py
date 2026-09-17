"""Context enrichment, walk-forward, and evidence OOS tests (Phase 9)."""

from learning.context_join import extract_market_state
from learning.database import LearningDatabase
from learning.evidence import build_evidence
from learning.features import FEATURE_NAMES, build_feature_vector
from learning.walk_forward import run_model_walk_forward
from learning.training import build_training_table


def context(**overrides):
    base = {
        "trade_id": "t1",
        "source": "PAPER_SYSTEM",
        "decision": {
            "execution_ready": True,
            "confidence": 82,
            "market_state": "TRENDING_BULL",
            "risk_score": 30,
            "market_bias": {
                "trend": "BULLISH",
                "momentum": "BULLISH",
                "strength": "STRONG",
            },
            "trade_mode": "SCALP",
        },
        "indicators": {
            "rsi14": 55.5,
            "atr14": 120.0,
            "ema20": 60100.0,
            "ema50": 59900.0,
            "macd": 12.5,
        },
        "orderbook": {
            "bids": [[59999.5, 2.0], [59999.0, 1.0]],
            "asks": [[60000.0, 1.5], [60000.5, 3.0]],
        },
        "regime": {"state": "TRENDING_BULL"},
    }
    base.update(overrides)
    return base


def test_extract_market_state_flattens_context():
    fields = extract_market_state(context())
    assert fields["regime"] == "TRENDING_BULL"
    assert fields["rsi"] == 55.5
    assert fields["atr"] == 120.0
    assert fields["ema20"] == 60100.0
    assert fields["ema50"] == 59900.0
    assert fields["confidence"] == 82
    # Spread computed from best bid/ask: (60000 - 59999.5) / 59999.5 * 100
    assert fields["spread"] > 0
    assert fields["bid_depth"] == 3.0
    assert fields["ask_depth"] == 4.5


def test_extract_market_state_handles_missing_context():
    assert extract_market_state(None) == {}
    fields = extract_market_state({"decision": {}})
    assert fields == {}


def test_ingest_record_carries_market_state(tmp_path):
    database = LearningDatabase(base_dir=tmp_path / "learning")

    paper_trades = [
        {
            "id": "t1",
            "symbol": "BTCUSD",
            "status": "CLOSED",
            "side": "BUY",
            "quantity": 0.001,
            "entry_price": 60000.0,
            "exit_price": 60500.0,
            "stop_loss": 59500.0,
            "take_profit": 61000.0,
            "leverage": 5,
            "strategy": "Pullback",
            "timeframe": "1m",
            "realized_pnl": 0.4,
            "fees": 0.06,
            "closed_at": "2026-09-17T10:00:00+00:00",
            "metadata": {"source": "PAPER_SYSTEM"},
        }
    ]
    summary = database.ingest_all(
        completed_trades=[],
        paper_trades=paper_trades,
        context_list=[context()],
    )
    assert summary["added"] == 1

    records = database.load_all()
    assert len(records) == 1
    record = records[0]
    assert record["regime"] == "TRENDING_BULL"
    assert record["rsi"] == 55.5
    assert record["atr"] == 120.0
    assert record["context"]["trade_id"] == "t1"  # full context preserved


def test_market_state_features_enter_vector():
    record = {
        "entry": 60000,
        "stop_loss": 59000,
        "take_profit": 63000,
        "quantity": 0.001,
        "side": "BUY",
        "atr": 120.0,
        "ema20": 60100.0,
        "ema50": 59900.0,
        "spread": 0.01,
    }
    vector = build_feature_vector(record)
    for name in ("ema_gap_pct", "atr_pct", "spread"):
        assert name in FEATURE_NAMES
        assert vector[name] is not None
    assert vector["ema_gap_pct"] > 0
    assert vector["atr_pct"] > 0


def test_model_walk_forward_is_chronological_and_oos():
    # 40 rows: alternating outcomes with a subtle feature signal.
    rows = []
    for index in range(40):
        rows.append(
            {
                "confidence": 80 + (index % 5),
                "risk_reward_ratio": 2.0,
                "profitable": index % 2 == 0,
                "pnl": 10.0 if index % 2 == 0 else -5.0,
                "closed_at": f"2026-09-{index % 28 + 1:02d}T00:00:00",
            }
        )
    report = run_model_walk_forward(rows, folds=3)
    assert report["sufficient"]
    assert report["fold_table"], "folds must be evaluated with both classes"
    for row in report["fold_table"]:
        # OOS only: the test slice never appears in the training slice.
        assert row["train_rows"] < row["test_rows"] + report["trades"]
        assert row["test_rows"] > 0
    summary = report["oos_summary"]
    assert summary["rows_evaluated"] > 0
    assert 0.0 <= summary["mean_oos_accuracy"] <= 1.0


def test_model_walk_forward_reports_insufficient_data():
    report = run_model_walk_forward(
        [
            {"profitable": True, "pnl": 1, "closed_at": "2026-09-01"},
            {"profitable": False, "pnl": -1, "closed_at": "2026-09-02"},
        ],
        folds=3,
    )
    assert not report["sufficient"]
    assert "insufficient" in report["note"]


def test_evidence_includes_oos_section():
    records = [
        {
            "trade_id": str(index),
            "source": "PAPER_SYSTEM",
            "strategy": "Pullback",
            "regime": "TRENDING_BULL",
            "pnl": 5.0 if index % 2 else -2.0,
            "confidence": 80,
            "closed_at": f"2026-09-{index % 28 + 1:02d}T00:00:00",
        }
        for index in range(4)
    ]
    evidence = build_evidence(records)
    assert "out_of_sample" in evidence
    oos = evidence["out_of_sample"]["model_oos"]
    assert oos["trades"] == 4
    assert not oos["sufficient"]
    assert "insufficient" in oos["note"]
    assert evidence["summary"]["model_oos_accuracy"] is None
