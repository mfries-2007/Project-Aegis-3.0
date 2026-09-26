"""Dated round folders + trade ranking on every backtest export.

save_run_export must keep writing the <SYMBOL>_<MODE>_latest.json the
scorecard reads, AND archive the same export under
data/backtests/output/<dd-mm-yyyy_HHMM>/ with a trade_ranking block
(operator request: every round's full history preserved per folder).
The dataset_manifest assignment must survive (it was accidentally
deleted once and nothing failed — this file exists so that can't
happen silently again).
"""
import json

from backtesting.dated_export import OUTPUT_ROOT, round_dir, trade_ranking
from backtesting.run_export import save_run_export


def _result():
    return {
        "symbol": "BTCUSD",
        "mode": "SCALP",
        "report": {
            "summary": {"net_pnl": 5.0, "total_fees": 1.0},
            "trade_summaries": [
                {
                    "trade_number": 1,
                    "strategy": "Donchian Breakout",
                    "side": "BUY",
                    "pnl": 8.0,
                    "exit_reason": "TAKE_PROFIT",
                    "regime": "TRENDING_BULL",
                    "confidence": 78,
                },
                {
                    "trade_number": 2,
                    "strategy": "MACD Momentum",
                    "side": "SELL",
                    "pnl": -3.0,
                    "exit_reason": "STOP",
                    "regime": "TRENDING_BULL",
                    "confidence": 71,
                },
            ],
        },
        "cost_model": {"taker_fee": 0.00075},
        "parameters": {},
    }


def test_trade_ranking_orders_and_splits():
    ranking = trade_ranking(_result()["report"]["trade_summaries"])
    assert ranking["best"][0]["pnl"] == 8.0
    assert ranking["worst"][0]["pnl"] == -3.0
    assert ranking["by_exit_reason"]["STOP"] == {"count": 1, "pnl": -3.0}
    assert ranking["by_exit_reason"]["TAKE_PROFIT"] == {"count": 1, "pnl": 8.0}


def test_trade_ranking_empty_safe():
    ranking = trade_ranking([])
    assert ranking["best"] == [] and ranking["worst"] == []
    assert ranking["by_exit_reason"] == {}


def test_round_dir_is_timestamped_under_output_root():
    rd = round_dir()
    assert rd.parent == OUTPUT_ROOT
    # dd-mm-yyyy_HHMM -> 10 + 1 + 4 = 15 chars
    assert len(rd.name) == 15 and rd.name[2] == rd.name[5] == "-"


def test_save_run_export_archives_and_ranks(tmp_path, monkeypatch):
    monkeypatch.setattr("backtesting.dated_export.OUTPUT_ROOT", tmp_path / "out")
    dest = tmp_path / "BTCUSD_SCALP_latest.json"

    written = save_run_export(_result(), destination=dest)

    data = json.loads(written.read_text(encoding="utf-8"))
    assert "dataset_manifest" in data
    assert data["trade_ranking"]["best"][0]["pnl"] == 8.0

    archive = tmp_path / "out" / round_dir().name / dest.name
    assert archive.exists()
    archived = json.loads(archive.read_text(encoding="utf-8"))
    assert archived["trade_ranking"]["worst"][0]["pnl"] == -3.0
