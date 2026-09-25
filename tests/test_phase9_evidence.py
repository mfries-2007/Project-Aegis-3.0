"""Phase 9 learning enrichment and strategy evidence."""

import json

from learning.database import LearningDatabase
from learning.evidence import build_evidence, print_evidence, save_evidence
from learning.features import build_feature_vector


def signal_row(pnl, **overrides):
    row = {
        "id": abs(pnl) + 0.1,
        "symbol": "BTCUSD",
        "strategy": "Trend Following",
        "side": "BUY",
        "entry": 100,
        "stop_loss": 90,
        "take_profit": 120,
        "exit_price": 120 if pnl > 0 else 85,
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
    row.update(overrides)
    return row


def paper_row(trade_id, pnl, strategy="Breakout"):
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
        "strategy": strategy,
        "timeframe": "5m",
        "leverage": 2,
        "realized_pnl": pnl,
        "fees": 0.0,
        "metadata": {"source": "PAPER_SYSTEM", "session": "morning"},
        "exits": [],
    }


def context_row(trade_id, regime="TRENDING_BULL", confidence=82):
    return {
        "trade_id": trade_id,
        "source": "PAPER_SYSTEM",
        "recorded_at": "2026-09-17T10:00:00Z",
        "symbol": "ETHUSD",
        "timeframe": "5m",
        "strategy": "Breakout",
        "decision": {"execution_ready": True, "confidence": confidence},
        "regime": {"state": regime},
    }


def make_database(tmp_path):
    return LearningDatabase(base_dir=tmp_path / "learning")


def test_paper_records_ingest_regime_and_session_from_context(tmp_path):
    database = make_database(tmp_path)
    database.ingest_all(
        completed_trades=[],
        paper_trades=[paper_row("p1", 5.0)],
        context_list=[context_row("p1", regime="TRENDING_BULL")],
    )

    records = database.load_all()

    assert len(records) == 1
    record = records[0]
    assert record["regime"] == "TRENDING_BULL"
    assert record["session"] == "morning"
    assert record["context_confidence"] == 82


def test_records_without_context_ingest_with_unknown_regime(tmp_path):
    database = make_database(tmp_path)
    database.ingest_all(
        completed_trades=[],
        paper_trades=[paper_row("p2", -3.0)],
        context_list=[],
    )

    record = database.load_all()[0]

    assert record["regime"] is None
    assert record["strategy"] == "Breakout"


def test_regime_feature_reflects_side_alignment():
    aligned_long = build_feature_vector(
        {"side": "BUY", "regime": "TRENDING_BULL", "entry": 100}
    )
    opposed_long = build_feature_vector(
        {"side": "BUY", "regime": "TRENDING_BEAR", "entry": 100}
    )
    unknown = build_feature_vector({"side": "BUY", "regime": None})

    assert aligned_long["regime_matches_side"] == 1.0
    assert opposed_long["regime_matches_side"] == 0.0
    assert unknown["regime_matches_side"] is None


def test_evidence_groups_by_strategy_and_regime_with_gates(tmp_path):
    database = make_database(tmp_path)
    records = [
        {**signal_row(10.0), "strategy": "Trend Following", "regime": "TRENDING_BULL"},
        {**signal_row(12.0), "strategy": "Trend Following", "regime": "TRENDING_BULL"},
        {**signal_row(-4.0), "strategy": "Trend Following", "regime": "TRENDING_BEAR"},
    ]

    evidence = build_evidence(records, minimum_trades=30, target_win_rate=75.0)

    bull = evidence["groups"]["Trend Following|TRENDING_BULL|BTCUSD"]
    bear = evidence["groups"]["Trend Following|TRENDING_BEAR|BTCUSD"]
    assert bull["trades"] == 2
    assert bull["reliable"] is False
    assert bull["validated"] is False
    assert bear["trades"] == 1
    assert evidence["summary"]["validated_groups"] == 0
    assert evidence["summary"]["any_group_validated"] is False


def test_evidence_flags_validated_group_when_gates_pass():
    records = [
        {**signal_row(10.0), "strategy": "S", "regime": "R"}
        for _ in range(30)
    ]

    evidence = build_evidence(records, minimum_trades=30, target_win_rate=75.0)

    group = evidence["groups"]["S|R|BTCUSD"]
    assert group["reliable"] is True
    assert group["validated"] is True
    assert evidence["summary"]["any_group_validated"] is True


def test_source_comparison_separates_manual_and_system(tmp_path):
    database = make_database(tmp_path)
    paper = [
        paper_row("m1", 10.0, strategy="Manual Strat"),
        paper_row("s1", -5.0, strategy="System Strat"),
    ]
    contexts = [
        context_row("m1", confidence=70),
        {**context_row("s1"), "source": "PAPER_SYSTEM"},
    ]
    # Make one manual context.
    contexts[0]["source"] = "PAPER_MANUAL"
    database.ingest_all(
        completed_trades=[],
        paper_trades=paper,
        context_list=contexts,
    )

    records = database.load_all()
    assert {r["source"] for r in records} == {"PAPER_MANUAL", "PAPER_SYSTEM"}

    evidence = build_evidence(records)
    sources = evidence["source_comparison"]
    assert sources["PAPER_MANUAL"]["trades"] == 1
    assert sources["PAPER_SYSTEM"]["trades"] == 1


def test_evidence_persists_and_prints(tmp_path):
    records = [signal_row(10.0)]
    evidence = build_evidence(records)

    path = save_evidence(evidence, destination=tmp_path / "evidence.json")
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["summary"]["records"] == 1

    printed = []
    print_evidence(evidence, _print=printed.append)
    assert any("Strategy evidence" in line for line in printed)


def test_learning_cli_evidence_command(tmp_path, monkeypatch):
    import learning.__main__ as cli
    import learning.database as database_module
    import learning.evidence as evidence_module

    monkeypatch.setattr(
        database_module,
        "LEARNING_DIR",
        tmp_path / "learning",
    )
    monkeypatch.setattr(
        evidence_module,
        "EVIDENCE_PATH",
        tmp_path / "evidence.json",
    )
    monkeypatch.setattr("sys.argv", ["learning", "evidence"])

    assert cli.main() == 0
    assert (tmp_path / "evidence.json").exists()
