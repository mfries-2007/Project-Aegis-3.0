"""Round folders + trade ranking on every backtest export.

save_run_export must keep writing the <SYMBOL>_<MODE>_latest.json the
scorecard reads, AND archive the same export under
data/backtests/output/<round folder>/ with a trade_ranking block
(operator request: every round's full history preserved, ONE folder
per round holding all legs, named 'n dd-mm-yy HHMM to HHMM' —
serial FIRST, 2026-10-02, so a filename sort orders rounds by
number).
The dataset_manifest assignment must survive (it was accidentally
deleted once and nothing failed — this file exists so that can't
happen silently again).
"""
import json

import pytest

import backtesting.dated_export as dated_export
from backtesting.dated_export import OUTPUT_ROOT, round_dir, trade_ranking
from backtesting.run_export import save_run_export


@pytest.fixture(autouse=True)
def _isolated_round_root(tmp_path, monkeypatch):
    """Run every test in this file against a tmp round root.

    save_run_export's archive step writes into dated_export.round_dir(),
    which resolves to the REAL active round folder when unpatched — on
    2026-10-02 pytest created a real round folder mid-day, rewrote the
    real .round_state.json (serial 7, 10:30:53) and dropped fixture
    junk (run.json + a hollow BTCUSD_SCALP_latest.json) into the live
    round folder.
    """
    out = tmp_path / "output"
    out.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(dated_export, "OUTPUT_ROOT", out)
    monkeypatch.setattr(
        dated_export, "ROUND_STATE", out / ".round_state.json"
    )
    monkeypatch.setattr(
        dated_export, "RUNNER_LOCK", tmp_path / "round.lock"
    )
    return out


def _result():
    return {
        "symbol": "BTCUSD",
        "mode": "SCALP",
        # The hollow-export guard needs a candle window + complete
        # summary whenever trades are claimed (2026-10-02 rules).
        "result": {"total_candles": 500},
        "report": {
            # The real BacktestReport shape: summary keys FLAT on report.
            "net_pnl": 5.0,
            "total_fees": 1.0,
            "total_trades": 2,
            "win_rate": 50.0,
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
    # dated_export.OUTPUT_ROOT (patched per-test by the isolation
    # fixture) — the module-level import above is the REAL path.
    assert rd.parent == dated_export.OUTPUT_ROOT
    # Serial-first 'n dd-mm-yy HHMM to HHMM' (2026-10-02): serial
    # leads, then dd-mm-yy(8) + ' ' + HHMM(4) + ' to '(4) + HHMM(4).
    name = rd.name
    head, _, rest = name.partition(" ")
    assert head.isdigit() and len(name) >= 23
    assert rest[2] == rest[5] == "-"
    assert rest[9:13].isdigit() and " to " in rest


def test_save_run_export_archives_and_ranks(tmp_path, monkeypatch):
    monkeypatch.setattr("backtesting.dated_export.OUTPUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(
        "backtesting.dated_export.ROUND_STATE", tmp_path / "out" / ".state.json"
    )
    dest = tmp_path / "BTCUSD_SCALP_latest.json"

    written = save_run_export(_result(), destination=dest)

    data = json.loads(written.read_text(encoding="utf-8"))
    assert "dataset_manifest" in data
    assert data["trade_ranking"]["best"][0]["pnl"] == 8.0

    archive = tmp_path / "out" / round_dir().name / dest.name
    assert archive.exists()
    archived = json.loads(archive.read_text(encoding="utf-8"))
    assert archived["trade_ranking"]["worst"][0]["pnl"] == -3.0


def test_round_serial_is_monotonic_and_folders_reuse_name(tmp_path, monkeypatch):
    monkeypatch.setattr("backtesting.dated_export.OUTPUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(
        "backtesting.dated_export.ROUND_STATE", tmp_path / "out" / ".state.json"
    )
    monkeypatch.setattr("backtesting.dated_export.RUNNER_LOCK", tmp_path / "lock")

    first = round_dir()
    second = round_dir()  # no lock change: same round
    assert first == second

    (tmp_path / "lock").write_text("12345")  # runner lock on: join the round
    assert round_dir() == first

    from backtesting.dated_export import end_round, begin_round

    final = end_round()
    assert final is not None and final.exists()

    begin_round()
    nxt = round_dir()
    # Serial strictly increases across rounds (the minute-stamps can
    # coincide in a fast test; the leading serial is the identity in
    # the serial-first name 'n dd-mm-yy HHMM to HHMM').
    n1 = int(first.name.partition(" ")[0])
    n2 = int(nxt.name.partition(" ")[0])
    assert n2 == n1 + 1


def test_hollow_export_fails_loudly(tmp_path, monkeypatch):
    """A summary claiming trades but carrying an EMPTY ledger must raise,
    not write a file that looks like a legitimate zero-trade run
    (2026-09-27: exactly that happened and poisoned downstream reads)."""
    import pytest

    monkeypatch.setattr("backtesting.dated_export.OUTPUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(
        "backtesting.dated_export.ROUND_STATE", tmp_path / "out" / ".state.json"
    )
    dest = tmp_path / "BTCUSD_SCALP_latest.json"

    result = _result()
    result["report"]["total_trades"] = 9  # claims trades...
    result["report"]["trade_summaries"] = []  # ...but no ledger

    from backtesting.run_export import HollowExportError

    with pytest.raises(HollowExportError, match="hollow"):
        save_run_export(result, destination=dest)
    assert not dest.exists(), "nothing may be written for a hollow export"


def test_honest_zero_trade_export_passes(tmp_path, monkeypatch):
    """A REAL zero-trade run (summary 0, ledger 0) must still export."""
    monkeypatch.setattr("backtesting.dated_export.OUTPUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(
        "backtesting.dated_export.ROUND_STATE", tmp_path / "out" / ".state.json"
    )
    dest = tmp_path / "BTCUSD_SCALP_latest.json"

    result = _result()
    result["report"]["total_trades"] = 0
    result["report"]["trade_summaries"] = []

    written = save_run_export(result, destination=dest)
    assert written.exists()


def test_end_round_renames_to_final_window(tmp_path, monkeypatch):
    """end_round stamps the END time (and renames both trees) — the
    operator's 'start to end' window, not a start-stamped name."""
    import os
    from datetime import datetime, timedelta

    monkeypatch.setattr("backtesting.dated_export.OUTPUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(
        "backtesting.dated_export.ROUND_STATE", tmp_path / "out" / ".state.json"
    )
    monkeypatch.setattr(
        "backtesting.dated_export.PROGRESS_ROOT", tmp_path / "progress"
    )
    monkeypatch.setattr("backtesting.dated_export.RUNNER_LOCK", tmp_path / "lock")

    from backtesting.dated_export import (
        begin_round,
        end_round,
        round_dir,
        _read_state,
        _write_state,
    )

    (tmp_path / "lock").write_text("1")
    begin_round()
    provisional = round_dir()
    (tmp_path / "progress" / provisional.name).mkdir(parents=True)
    # Round started two minutes ago so END > START minute.
    state = _read_state()
    state["active"]["start"] = (
        datetime.now() - timedelta(minutes=2)
    ).isoformat(timespec="seconds")
    _write_state(state)
    provisional = round_dir()

    final = end_round()
    assert final is not None
    assert final.name != provisional.name, "end stamp must differ"
    assert final.exists() and (tmp_path / "progress" / final.name).exists()
    assert not (tmp_path / "out" / provisional.name).exists()
    # Idempotent: a second call after close reports nothing.
    assert end_round() is None
