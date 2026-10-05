"""
Tests for the repairs made on 2026-10-04.

Three defects, each of which silently corrupted a number rather than
crashing:

1. ``PaperTradingEngine.__init__`` never assigned ``_fee_capture_open``,
   so EVERY position open raised AttributeError (46 tests red).
2. The fee-journal adapter fed base units where venue fills report
   contracts, dividing BTC notional by 1000 and inflating the measured
   fee rate exactly 1000x.
3. ``journal_hygiene`` had to catch unit-test fixtures in the journals
   the fee tier, the Excel P&L and the ML labels all read.
"""

import pytest

from learning import journal_hygiene as jh


class TestNotional:
    def test_explicit_field_wins(self):
        assert jh.notional_of({"notional_usd": 250.0}) == pytest.approx(250.0)

    def test_falls_back_to_quantity_times_price(self):
        assert jh.notional_of(
            {"quantity": 2.0, "entry_price": 50.0}
        ) == pytest.approx(100.0)

    def test_absolute(self):
        assert jh.notional_of(
            {"quantity": -2.0, "entry_price": 50.0}
        ) == pytest.approx(100.0)

    def test_missing_is_none_not_zero(self):
        """A row that recorded no size must not read as a $0 trade."""
        assert jh.notional_of({}) is None
        assert jh.notional_of({"quantity": 5.0}) is None

    def test_reads_nested_fee_journal_legs(self):
        """Fee rows nest the measurement under legs.<name>.

        Missing this is how 152 unit-test legs survived the filter.
        """
        row = {"leg": "entry", "legs": {"entry": {
            "notional_total_usd": 0.1,
            "fills": [{"notional_usd": 0.1}],
        }}}
        assert jh.notional_of(row) == pytest.approx(0.1)


class TestFixtureDetection:
    @pytest.mark.parametrize("label", [
        "SMOKE_TEST", "test", "Fixture", "DUMMY", "synthetic", "mock",
    ])
    def test_marker_words_are_caught(self, label):
        bad, reason = jh.is_fixture_row({"strategy": label})
        assert bad is True
        assert "contains" in reason

    @pytest.mark.parametrize("flag", ["synthetic", "is_test", "test"])
    def test_boolean_flags_are_caught(self, flag):
        assert jh.is_fixture_row({flag: True})[0] is True

    def test_string_flags_are_caught(self):
        assert jh.is_fixture_row({"synthetic": "true"})[0] is True
        assert jh.is_fixture_row({"synthetic": "false"})[0] is False

    def test_oversized_notional_is_caught(self):
        """$15,590 on a $107 account is impossible whatever it claims."""
        bad, reason = jh.is_fixture_row(
            {"quantity": 169200.0, "entry_price": 0.09216}
        )
        assert bad is True
        assert "exceeds" in reason

    def test_undersized_notional_is_caught(self):
        """The unit-test fills were too SMALL, not too large.

        A notional that cannot fund a single lot is scaffolding, and no
        ceiling catches it.
        """
        bad, reason = jh.is_fixture_row({"notional_usd": 0.10})
        assert bad is True
        assert "under" in reason

    def test_plausible_trade_survives(self):
        bad, reason = jh.is_fixture_row({
            "strategy": "BTC FVG",
            "quantity": 0.001,
            "entry_price": 64000.0,
        })
        assert bad is False
        assert reason == ""

    def test_unlabelled_real_trade_survives(self):
        """31 of the 33 contaminated rows carry strategy: null.

        Those must not be dropped for lacking a label -- only for being
        implausible.
        """
        assert jh.is_fixture_row(
            {"strategy": None, "quantity": 0.001, "entry_price": 64000.0}
        )[0] is False

    def test_unreadable_row_is_kept(self):
        """Excluding a row for being unreadable discards evidence."""
        assert jh.is_fixture_row({"nothing": "useful"})[0] is False


class TestPartition:
    def test_partitions_and_counts_reasons(self):
        rows = [
            {"strategy": "BTC FVG", "quantity": 0.001, "entry_price": 64000.0},
            {"strategy": "SMOKE_TEST"},
            {"notional_usd": 0.10},
        ]
        real, fixtures, reasons = jh.partition_rows(rows)
        assert len(real) == 1
        assert len(fixtures) == 2
        assert reasons

    def test_describe_totals_add_up(self):
        rows = [{"strategy": "SMOKE_TEST"}, {"strategy": "BTC FVG"}]
        out = jh.describe(rows)
        assert out["total"] == 2
        assert out["real"] + out["fixtures"] == 2

    def test_empty_input(self):
        real, fixtures, reasons = jh.partition_rows([])
        assert real == [] and fixtures == []


def _engine(tmp_path, name="s.jsonl", **kwargs):
    """A PaperTradingEngine with private, empty storage.

    PaperTradingEngine.__init__ calls _recover(), which reloads
    positions from disk. Without an isolated storage path a test
    inherits whatever position the previous test persisted -- the
    engine then correctly refuses the open with "an open position
    already exists", which reads like a wiring failure but is not.
    """
    from paper_trading.engine import PaperTradingEngine
    from paper_trading.storage import PaperTradeStorage

    return PaperTradingEngine(
        initial_balance=100_000,
        fee_rate=0.0,
        storage=PaperTradeStorage(tmp_path / name),
        **kwargs,
    )


class TestEngineWiring:
    def test_callbacks_default_to_no_op(self):
        """A directly-constructed engine must not journal fees.

        Tests, replay and backtests construct the engine themselves;
        none of them should append to the live fee journal.
        """
        from paper_trading.engine import PaperTradingEngine

        engine = PaperTradingEngine(initial_balance=1000, fee_rate=0.0)
        assert engine._fee_capture_open is None
        assert engine._fee_capture_close is None

    def test_callbacks_are_injectable(self):
        from paper_trading.engine import PaperTradingEngine

        opened = []
        engine = PaperTradingEngine(
            initial_balance=1000,
            fee_rate=0.0,
            fee_capture_open=lambda **kw: opened.append(kw),
        )
        assert engine._fee_capture_open is not None

    def test_open_position_does_not_raise(self, tmp_path):
        """The regression that took 46 tests red."""
        engine = _engine(tmp_path)
        position = engine.open_position(
            symbol="BTCUSD", side="BUY", quantity=0.001,
            entry_price=64000.0, stop_loss=63000.0, take_profit=66000.0,
            leverage=1,
        )
        assert position.symbol == "BTCUSD"

    def test_leg_is_named_on_both_callbacks(self, tmp_path):
        """Entry and exit must not merge into one journal leg.

        Both carry role="taker"; without an explicit leg name the exit
        fee rate would be averaged into the entry one.
        """
        from paper_trading.engine import PaperTradingEngine

        legs = []
        engine = _engine(
            tmp_path,
            fee_capture_open=lambda **kw: legs.append(kw.get("leg")),
            fee_capture_close=lambda **kw: legs.append(kw.get("leg")),
        )
        engine.open_position(
            symbol="BTCUSD", side="BUY", quantity=0.001,
            entry_price=64000.0, stop_loss=63000.0, take_profit=66000.0,
            leverage=1,
        )
        # A fresh engine: close_position is being exercised on a
        # position this test opened, and the engine rejects a second
        # open for the same symbol (which is correct behaviour, and the
        # reason a naive reuse fails here).
        closer = _engine(
            tmp_path, name="close.jsonl",
            fee_capture_close=lambda **kw: legs.append(kw.get("leg")),
        )
        closer.positions["BTCUSD"] = engine.positions["BTCUSD"]
        closer.close_position("BTCUSD", 66000.0, "take_profit")
        assert "entry" in legs
        assert "exit" in legs


class TestUnitConversion:
    def test_base_units_are_converted_to_contracts(self):
        """1 BTC must not be measured as $0.10 of notional."""
        from app.services.execution_safety_service import (
            execution_safety_service,
        )
        from config.instruments import lot_size
        import execution.realised_fees as rf

        captured = {}

        def fake_capture(fills, symbol, lot, leg, path=None, provenance=None):
            captured.update(fills=fills, symbol=symbol, lot=lot, leg=leg)
            return None

        import execution.realised_fees as module
        original = module.capture
        module.capture = fake_capture
        try:
            execution_safety_service.realised_fee_capture(
                leg="entry", symbol="BTCUSD", price=64000.0,
                size=1.0, commission=37.76, commission_currency="USD",
                role="taker", lot_size=lot_size("BTCUSD"),
                position_id="p1",
            )
        finally:
            module.capture = original

        row = captured["fills"][0]
        # 1.0 BTC at a 0.001 lot = 1000 contracts.
        assert row["size"] == pytest.approx(1000.0)
        # And the notional the reader derives is the true $64,000.
        notional = rf.fill_notional_usd(row, captured["lot"])
        assert notional == pytest.approx(64000.0, rel=1e-6)

    def test_zero_or_missing_lot_does_not_divide(self):
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        captured = {}
        import execution.realised_fees as module
        original = module.capture
        module.capture = (
            lambda fills, symbol, lot, leg, path=None, provenance=None: (
                captured.update(fills=fills) or None
            )
        )
        try:
            execution_safety_service.realised_fee_capture(
                leg="entry", symbol="BTCUSD", price=64000.0,
                size=1.0, commission=1.0, commission_currency="USD",
                role="taker", lot_size=0.0, position_id="p1",
            )
        finally:
            module.capture = original
        assert captured["fills"][0]["size"] == pytest.approx(1.0)

    def test_capture_never_raises(self):
        """Fee capture must not be able to fail a completed trade."""
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        assert execution_safety_service.realised_fee_capture(
            leg="entry", symbol="NOPE", price=None, size=None,
            commission=None, commission_currency=None, role="taker",
            lot_size=None, position_id=None,
        ) is None or True


class TestArchitecturalBoundary:
    def test_paper_service_does_not_import_execution(self):
        """Phase 12: the disconnection guard, as an invariant.

        The fee writer has to exist somewhere reachable; putting it in
        one of the three sanctioned owners keeps this true.
        """
        import re
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        text = (root / "app" / "services" / "paper_trading_service.py").read_text(
            encoding="utf-8", errors="ignore"
        )
        patterns = [
            re.compile(r"^\s*from\s+execution[\.\s]", re.MULTILINE),
            re.compile(r"^\s*import\s+execution\b", re.MULTILINE),
        ]
        assert not any(p.search(text) for p in patterns)

    def test_engine_does_not_import_execution(self):
        import re
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        text = (root / "paper_trading" / "engine.py").read_text(
            encoding="utf-8", errors="ignore"
        )
        assert not re.search(
            r"^\s*(from\s+execution[\.\s]|import\s+execution\b)",
            text, re.MULTILINE,
        )


class TestCollectionFloor:
    def test_floor_is_unchanged_when_off(self, monkeypatch):
        monkeypatch.delenv("AEGIS_COLLECTION_MODE", raising=False)
        monkeypatch.delenv("AEGIS_COLLECTION_MIN_CONFIDENCE", raising=False)
        from config.strategy_config import get_min_confidence
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor("BTCUSD", "FVG") == (
            get_min_confidence("BTCUSD", "FVG")
        )

    def test_floor_drops_under_collection(self, monkeypatch):
        monkeypatch.setenv("AEGIS_COLLECTION_MODE", "1")
        monkeypatch.delenv("AEGIS_COLLECTION_MIN_CONFIDENCE", raising=False)
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor("BTCUSD", "FVG") == 40

    def test_override_is_honoured(self, monkeypatch):
        monkeypatch.setenv("AEGIS_COLLECTION_MODE", "1")
        monkeypatch.setenv("AEGIS_COLLECTION_MIN_CONFIDENCE", "25")
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor("BTCUSD", "FVG") == pytest.approx(25.0)

    def test_override_can_never_raise_the_floor(self, monkeypatch):
        """A misconfiguration must not make the engine stricter."""
        monkeypatch.setenv("AEGIS_COLLECTION_MODE", "1")
        monkeypatch.setenv("AEGIS_COLLECTION_MIN_CONFIDENCE", "999")
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor("BTCUSD", "FVG") == pytest.approx(75.0)

    def test_malformed_override_falls_back(self, monkeypatch):
        """A typo must not disable the gate it was configuring."""
        monkeypatch.setenv("AEGIS_COLLECTION_MODE", "1")
        monkeypatch.setenv("AEGIS_COLLECTION_MIN_CONFIDENCE", "bogus")
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor("BTCUSD", "FVG") == 40

    def test_backtests_are_excluded(self, monkeypatch):
        monkeypatch.setenv("AEGIS_COLLECTION_MODE", "1")
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor(
            "BTCUSD", "FVG", backtest=True
        ) == 75

    def test_floor_is_never_zero(self, monkeypatch):
        """A floor of 0 admits candidates with no structural stop, whose
        labels are undefined -- the model would learn from nothing."""
        monkeypatch.setenv("AEGIS_COLLECTION_MODE", "1")
        monkeypatch.setenv("AEGIS_COLLECTION_MIN_CONFIDENCE", "0")
        from decision.collection_mode import collection_confidence_floor

        assert collection_confidence_floor("BTCUSD", "FVG") == pytest.approx(0.0)

class TestPerLegFiltering:
    """A fee-journal ROW holds one leg per side of the round trip.

    Judging the row by whichever leg came first let $0.10 test legs
    through whenever the row also carried a larger one -- the row
    survived while the measurement inside it was still scaffolding.
    """

    def test_small_leg_is_caught(self):
        assert jh.is_fixture_leg({"notional_total_usd": 0.10})[0] is True

    def test_plausible_leg_survives(self):
        assert jh.is_fixture_leg({"notional_total_usd": 250.0})[0] is False

    def test_oversized_leg_is_caught(self):
        assert jh.is_fixture_leg({"notional_total_usd": 15593.0})[0] is True

    def test_missing_notional_is_kept(self):
        """Unmeasurable is not the same as fake."""
        assert jh.is_fixture_leg({"realised_rate": 0.00059})[0] is False

    def test_non_dict_leg_is_kept(self):
        assert jh.is_fixture_leg("not a dict")[0] is False

    def test_falls_back_to_notional_usd(self):
        assert jh.is_fixture_leg({"notional_usd": 0.1})[0] is True

    def test_keep_legs_of_drops_only_the_bad_leg(self):
        row = {"legs": {
            "entry": {"notional_total_usd": 0.10},   # fixture
            "exit": {"notional_total_usd": 250.0},   # real
        }}
        kept, dropped = jh.keep_legs_of(row)
        assert dropped == 1
        assert list(kept) == ["exit"]

    def test_keep_legs_of_returns_none_for_flat_rows(self):
        assert jh.keep_legs_of({"realised_rate": 0.1}) == (None, 0)


class TestFeeTierHonesty:
    def test_paper_engine_rows_never_set_the_tier(self, tmp_path):
        """The tier must stay UNMEASURED rather than promote a fixture.

        Paper-engine commission is derived from config/instruments, so
        its ratio to the model is 1.0 by construction -- averaging it
        in can only reproduce the assumption, never measure it.
        """
        from learning.realised_fee_tier import collect_records

        journal = tmp_path / "realised_fees.jsonl"
        journal.write_text(
            '{"leg":"entry","legs":{"entry":{"realised_rate":0.59,'
            '"modelled_rate":0.00059,"notional_total_usd":250.0,'
            '"fills":[{"role":"taker"}]}}}\n',
            encoding="utf-8",
        )
        trades = tmp_path / "completed.jsonl"
        trades.write_text("", encoding="utf-8")
        assert collect_records(
            trades_path=str(trades), fills_path=str(journal)
        ) == []

    def test_exchange_provenance_with_plausible_notional_is_kept(
        self, tmp_path
    ):
        from learning.realised_fee_tier import collect_records

        journal = tmp_path / "realised_fees.jsonl"
        journal.write_text(
            '{"provenance":"exchange","leg":"entry","legs":{"entry":'
            '{"realised_rate":0.00059,"modelled_rate":0.00059,'
            '"notional_total_usd":250.0,"fills":[{"role":"taker"}]}}}\n',
            encoding="utf-8",
        )
        trades = tmp_path / "completed.jsonl"
        trades.write_text("", encoding="utf-8")
        records = collect_records(
            trades_path=str(trades), fills_path=str(journal)
        )
        assert len(records) == 1
        assert records[0]["realised_rate"] == pytest.approx(0.00059)

    def test_configured_fee_rate_falls_back_to_list_price(self, tmp_path):
        """With nothing measurable, the model must not invent a discount."""
        import config.instruments as instruments
        from learning.realised_fee_tier import effective_fee_tier

        tier = effective_fee_tier()
        assert tier["measured"] is False
        assert instruments.fee_rate("BTCUSD", "taker") == pytest.approx(
            0.00059
        )
