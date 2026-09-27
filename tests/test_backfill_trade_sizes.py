"""Tests: per-symbol backfill healing (BTC 0.001, ETH 0.01 lots)."""

import json

from tools.backfill_trade_sizes import (
    correction_for_record,
    heal_jsonl_file,
    heal_jsonl_record,
    backfill_row,
)
from config.instruments import lot_size


def test_btc_and_eth_get_their_own_minimum_lots():
    assert lot_size("BTCUSD") == 0.001
    assert lot_size("ETHUSD") == 0.01

    btc = correction_for_record(
        {"symbol": "BTCUSD", "side": "BUY", "entry": 60000.0, "exit": 61000.0}
    )
    assert btc["quantity"] == 0.001
    assert btc["pnl"] == round(1000 * 0.001 - btc["fees"], 8)

    eth = correction_for_record(
        {"symbol": "ETHUSD", "side": "BUY", "entry": 2500.0, "exit": 2600.0}
    )
    assert eth["quantity"] == 0.01
    assert eth["pnl"] == round(100 * 0.01 - eth["fees"], 8)


def test_eth_row_sized_with_btc_lot_is_restamped():
    """A legacy ETH row under-sized with 0.001 (BTC lot) is corrected."""
    record = {
        "symbol": "ETHUSD",
        "side": "BUY",
        "entry": 2518.95,
        "exit": 2515.047857142857,
        "quantity": 0.001,  # wrong: below ETH minimum lot
        "fees": 0.0029700587,
        "pnl": -0.0068722,
    }
    correction = correction_for_record(record)
    assert correction is not None
    assert correction["quantity"] == 0.01

    # A correctly sized ETH row is left alone.
    fixed = dict(record)
    fixed.update({"quantity": 0.01, "pnl": -0.0687, "fees": 0.0297})
    assert correction_for_record(fixed) is None


def test_unknown_symbol_is_never_assumed():
    # A symbol with NO instrument spec must never be assumed.
    assert (
        correction_for_record(
            {"symbol": "NOTAREALSYMBOL", "side": "BUY", "entry": 100.0, "exit": 110.0}
        )
        is None
    )
    assert (
        correction_for_record(
            {"side": "BUY", "entry": 100.0, "exit": 110.0}
        )
        is not None  # missing symbol defaults to BTCUSD (documented)
    )


def test_sol_doge_known_symbols_are_sized_from_their_specs():
    # Stale-premise regression: written 09-17 when SOL/DOGE had no specs
    # ("unknown symbol is never assumed"). The 09-26 roster expansion
    # gave them real specs (SOL lot 1.0, DOGE lot 100.0), so the healer
    # MUST size them now — refusing them would strand legacy rows.
    sol = correction_for_record(
        {"symbol": "SOLUSD", "side": "BUY", "entry": 100.0, "exit": 110.0}
    )
    assert sol is not None
    assert sol["quantity"] == 1.0

    doge = correction_for_record(
        {"symbol": "DOGEUSD", "side": "BUY", "entry": 0.2, "exit": 0.21}
    )
    assert doge is not None
    assert doge["quantity"] == 100.0


def test_open_or_incomplete_records_untouched():
    assert (
        correction_for_record({"symbol": "BTCUSD", "entry": 1.0, "exit": None})
        is None
    )
    assert (
        correction_for_record({"symbol": "BTCUSD", "entry": None, "exit": 2.0})
        is None
    )


def test_sqlite_and_jsonl_paths_use_same_math():
    row = {
        "id": 7,
        "symbol": "ETHUSD",
        "side": "BUY",
        "entry": 2500.0,
        "stop_loss": 2450.0,
        "exit_price": 2600.0,
    }
    record = {
        "symbol": "ETHUSD",
        "side": "BUY",
        "entry": 2500.0,
        "exit": 2600.0,
    }
    sqlite_correction = backfill_row(row)
    jsonl_correction = heal_jsonl_record(record)

    assert sqlite_correction[0] == jsonl_correction["quantity"] == 0.01
    assert sqlite_correction[2] == jsonl_correction["fees"]
    assert sqlite_correction[3] == jsonl_correction["pnl"]
    assert sqlite_correction[4] == jsonl_correction["pnl_per_unit"]
    assert sqlite_correction[6] == jsonl_correction["result"]


def test_heal_jsonl_file_rewrites_only_changed_lines(tmp_path):
    path = tmp_path / "completed_trades.jsonl"
    heal_btc = {"signal_id": "A", "symbol": "BTCUSD", "side": "BUY", "entry": 60000.0, "exit": 61000.0}
    heal_eth = {"signal_id": "E", "symbol": "ETHUSD", "side": "BUY", "entry": 2500.0, "exit": 2600.0}
    already_sized = {
        "signal_id": "B",
        "symbol": "BTCUSD",
        "side": "BUY",
        "entry": 1.0,
        "exit": 2.0,
        "quantity": 0.005,
    }
    malformed = "{not json"
    path.write_text(
        "\n".join([json.dumps(heal_btc), json.dumps(heal_eth), json.dumps(already_sized), malformed])
        + "\n",
        encoding="utf-8",
    )
    original_sized_line = json.dumps(already_sized)

    scanned, healed = heal_jsonl_file(path, apply=False)
    assert (scanned, healed) == (4, 2)

    scanned, healed = heal_jsonl_file(path, apply=True)
    assert (scanned, healed) == (4, 2)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["quantity"] == 0.001
    assert json.loads(lines[1])["quantity"] == 0.01
    assert lines[2] == original_sized_line
    assert lines[3] == malformed

    # Idempotent: a second apply finds nothing to do.
    scanned, healed = heal_jsonl_file(path, apply=True)
    assert healed == 0


def test_trade_logger_stamps_correct_size_at_write_time():
    """New JSONL records are born with the shared, symbol-aware math —
    they never need legacy healing."""
    import json
    import pathlib

    from storage.data_manager import DataManager
    from storage.trade_logger import TradeLogger

    logger = TradeLogger()
    saved = []
    try:
        saved.append(
            logger.save(
                {
                    "signal_id": "TEST-WRITE-BTC",
                    "state": "CLOSED",
                    "symbol": "BTCUSD",
                    "side": "BUY",
                    "entry": 60000.0,
                    "exit": 61000.0,
                }
            )
        )
        saved.append(
            logger.save(
                {
                    "signal_id": "TEST-WRITE-ETH",
                    "state": "CLOSED",
                    "symbol": "ETHUSD",
                    "side": "BUY",
                    "entry": 2500.0,
                    "exit": 2600.0,
                }
            )
        )

        assert saved[0]["quantity"] == 0.001
        assert saved[0]["pnl"] == round(1000 * 0.001 - saved[0]["fees"], 8)
        assert saved[1]["quantity"] == 0.01
        assert saved[1]["pnl"] == round(100 * 0.01 - saved[1]["fees"], 8)

        # The on-disk lines agree with the returned records.
        path = DataManager().trade_file
        lines = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        by_id = {r["signal_id"]: r for r in lines}
        assert by_id["TEST-WRITE-ETH"]["quantity"] == 0.01
    finally:
        if saved:
            path = DataManager().trade_file
            ids = {r["signal_id"] for r in saved}
            kept = [
                line
                for line in path.read_text(encoding="utf-8").splitlines()
                if (json.loads(line)["signal_id"] if line.strip() else None) not in ids
            ]
            path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
            for signal_id in ids:
                logger._saved_signal_ids.discard(signal_id)
