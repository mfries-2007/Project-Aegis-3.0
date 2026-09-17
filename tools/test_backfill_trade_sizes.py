"""Tests: backfill_trade_sizes JSONL healing shares the SQLite math."""

import json

from tools.backfill_trade_sizes import (
    heal_jsonl_file,
    heal_jsonl_record,
    backfill_row,
)


def test_heal_jsonl_record_computes_monetary_pnl():
    correction = heal_jsonl_record(
        {"symbol": "BTCUSD", "side": "BUY", "entry": 60000.0, "exit": 61000.0}
    )
    assert correction["quantity"] == 0.001
    assert correction["pnl_per_unit"] == 1000.0
    # 1000 x 0.001 = 1.0 gross, minus round-trip fees ~0.0714
    assert correction["pnl"] == round(1000 * 0.001 - correction["fees"], 8)
    assert correction["result"] == "WIN"


def test_heal_jsonl_record_sell_side_and_loss():
    correction = heal_jsonl_record(
        {"symbol": "BTCUSD", "side": "SELL", "entry": 61000.0, "exit": 60000.0}
    )
    assert correction["pnl_per_unit"] == 1000.0
    assert correction["result"] == "WIN"
    loss = heal_jsonl_record(
        {"symbol": "ETHUSD", "side": "BUY", "entry": 2518.95, "exit": 2515.047857142857}
    )
    assert loss["result"] == "LOSS"
    assert loss["pnl"] < 0


def test_heal_jsonl_record_skips_sized_and_incomplete():
    assert heal_jsonl_record({"quantity": 0.001, "entry": 1.0, "exit": 2.0}) is None
    assert heal_jsonl_record({"entry": 1.0, "exit": None}) is None
    assert heal_jsonl_record({"entry": None, "exit": 2.0}) is None


def test_sqlite_and_jsonl_paths_use_same_math():
    row = {
        "id": 7,
        "symbol": "BTCUSD",
        "side": "BUY",
        "entry": 60000.0,
        "stop_loss": 59500.0,
        "exit_price": 61000.0,
    }
    record = {
        "symbol": "BTCUSD",
        "side": "BUY",
        "entry": 60000.0,
        "exit": 61000.0,
    }
    sqlite_correction = backfill_row(row)
    jsonl_correction = heal_jsonl_record(record)

    assert sqlite_correction[0] == jsonl_correction["quantity"]
    assert sqlite_correction[2] == jsonl_correction["fees"]
    assert sqlite_correction[3] == jsonl_correction["pnl"]
    assert sqlite_correction[4] == jsonl_correction["pnl_per_unit"]
    assert sqlite_correction[6] == jsonl_correction["result"]


def test_heal_jsonl_file_rewrites_only_changed_lines(tmp_path):
    path = tmp_path / "completed_trades.jsonl"
    heal_me = {"signal_id": "A", "side": "BUY", "entry": 60000.0, "exit": 61000.0}
    already_sized = {"signal_id": "B", "side": "BUY", "entry": 1.0, "exit": 2.0, "quantity": 5.0}
    malformed = "{not json"
    path.write_text(
        "\n".join(
            [json.dumps(heal_me), json.dumps(already_sized), malformed]
        )
        + "\n",
        encoding="utf-8",
    )
    original_sized_line = json.dumps(already_sized)

    # Preview touches nothing.
    scanned, healed = heal_jsonl_file(path, apply=False)
    assert (scanned, healed) == (3, 1)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3

    # Apply heals the unsized record, preserves the rest byte-for-byte.
    scanned, healed = heal_jsonl_file(path, apply=True)
    assert (scanned, healed) == (3, 1)
    lines = path.read_text(encoding="utf-8").splitlines()
    healed_record = json.loads(lines[0])
    assert healed_record["quantity"] == 0.001
    assert healed_record["pnl"] == round(1000 * 0.001 - healed_record["fees"], 8)
    assert lines[1] == original_sized_line
    assert lines[2] == malformed

    # Idempotent: a second apply finds nothing to do.
    scanned, healed = heal_jsonl_file(path, apply=True)
    assert healed == 0


def test_heal_jsonl_file_missing_file_is_noop(tmp_path):
    scanned, healed = heal_jsonl_file(tmp_path / "absent.jsonl", apply=True)
    assert (scanned, healed) == (0, 0)
