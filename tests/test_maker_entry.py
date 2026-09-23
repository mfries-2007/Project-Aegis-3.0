"""Maker-entry lever: rest-vs-take policy + paper resting-limit fills."""

import pytest

from config.instruments import fee_rate
from decision.risk.maker_entry import (
    MAX_REST_DISTANCE_ATR,
    decide,
    maker_fee_savings,
)
from paper_trading.engine import (
    MAKER_REST_TIMEOUT_BARS,
    MakerRestCancelled,
    PaperTradingEngine,
    RestingEntry,
)
from paper_trading.storage import PaperTradeStorage


def _candidate(symbol="BTCUSD", side="BUY", entry=100.0, sl=99.0, tp=101.0, **extra):
    return {
        "symbol": symbol,
        "side": side,
        "entry": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "strategy": "FVG",
        **extra,
    }


# ---------------------------------------------------------------
# decision/risk/maker_entry.decide
# ---------------------------------------------------------------


def test_maker_rest_when_level_below_price_for_buy():
    verdict = decide("BUY", level=99.0, price=100.0, atr=2.0)
    assert verdict["action"] == "MAKER_REST"
    assert verdict["post_only"] is True
    assert verdict["limit_price"] == 99.0


def test_maker_rest_when_level_above_price_for_sell():
    verdict = decide("SELL", level=101.0, price=100.0, atr=2.0)
    assert verdict["action"] == "MAKER_REST"
    assert verdict["post_only"] is True


def test_take_if_crossed_when_price_already_beyond_level():
    # BUY level at/above price: post-only would be rejected; take.
    assert decide("BUY", level=100.5, price=100.0, atr=2.0)["action"] == "TAKER"
    # SELL level at/below price: same.
    assert decide("SELL", level=99.5, price=100.0, atr=2.0)["action"] == "TAKER"


def test_stale_level_falls_back_to_taker():
    verdict = decide("BUY", level=90.0, price=100.0, atr=2.0)
    assert verdict["action"] == "TAKER"
    assert "ATR" in verdict["reason"]


def test_bad_inputs_degrade_to_taker_never_raise():
    assert decide("SIDEWAYS", 1.0, 1.0)["action"] == "TAKER"
    assert decide("BUY", None, 1.0)["action"] == "TAKER"
    assert decide("BUY", 1.0, None)["action"] == "TAKER"


def test_maker_savings_fraction_between_zero_and_one():
    for symbol in ("BTCUSD", "ETHUSD"):
        savings = maker_fee_savings(symbol)
        assert 0.0 < savings < 1.0
        assert savings == pytest.approx(
            1.0 - fee_rate(symbol, "maker") / fee_rate(symbol, "taker")
        )


# ---------------------------------------------------------------
# Paper engine: resting-limit fills with maker fee
# ---------------------------------------------------------------


def make_engine(tmp_path):
    return PaperTradingEngine(
        1_000,
        fee_rate=0.0,
        storage=PaperTradeStorage(tmp_path / "trades.jsonl"),
    )


def test_rest_then_fill_on_retrace_uses_limit_price(tmp_path):
    engine = make_engine(tmp_path)
    rest = engine.rest_candidate(_candidate(entry=100.0), quantity=1)
    assert rest is not None

    # Price stays above the level: no fill.
    assert engine.update_resting("BTCUSD", 100.8) is None
    assert "BTCUSD" in engine.resting

    # Retrace to the level: fills at the LIMIT, not the touch price.
    position = engine.update_resting("BTCUSD", 100.0)
    assert position is not None
    assert position.entry_price == 100.0
    assert "BTCUSD" not in engine.resting
    assert position.metadata["entry_order_type"] == "maker"


def test_sell_rest_fills_on_rally_to_level(tmp_path):
    engine = make_engine(tmp_path)
    engine.rest_candidate(
        _candidate(side="SELL", entry=102.0, sl=103.0, tp=100.0), quantity=1
    )
    assert engine.update_resting("BTCUSD", 101.0) is None
    position = engine.update_resting("BTCUSD", 102.0)
    assert position is not None
    assert position.side.value == "SELL"


def test_rest_timeout_never_chases(tmp_path):
    engine = make_engine(tmp_path)
    engine.rest_candidate(_candidate(entry=99.0), quantity=1)
    cancelled = None
    try:
        for _ in range(MAKER_REST_TIMEOUT_BARS + 1):
            engine.update_resting("BTCUSD", 100.5)
    except MakerRestCancelled as error:
        cancelled = error
    assert cancelled is not None
    assert "BTCUSD" not in engine.resting
    assert not engine.positions


def test_second_rest_same_symbol_rejected(tmp_path):
    engine = make_engine(tmp_path)
    assert engine.rest_candidate(_candidate(entry=99.0), quantity=1) is not None
    assert engine.rest_candidate(_candidate(entry=99.5), quantity=1) is None


def test_maker_entry_fee_beats_taker_in_realized_pnl(tmp_path):
    """The lever's whole point: identical trade, maker entry pays less
    in fees than the taker entry — measured in closed-trade net PnL."""
    rate = 0.001  # test-controlled base rate

    maker_engine = PaperTradingEngine(
        1_000,
        fee_rate=rate,
        maker_fee_rate=rate * 0.4,  # Delta-shaped: maker ~60% cheaper
        storage=PaperTradeStorage(tmp_path / "maker.jsonl"),
    )
    maker_engine.rest_candidate(_candidate(entry=100.0), quantity=1)
    maker_pos = maker_engine.update_resting("BTCUSD", 100.0)
    maker_closed = maker_engine.close_position("BTCUSD", 110.0, "TP")
    assert maker_pos.metadata["entry_order_type"] == "maker"

    taker_engine = PaperTradingEngine(
        1_000,
        fee_rate=rate,
        storage=PaperTradeStorage(tmp_path / "taker.jsonl"),
    )
    taker_engine.open_candidate({**_candidate(entry=100.0), "execution_ready": True}, 1)
    taker_closed = taker_engine.close_position("BTCUSD", 110.0, "TP")

    # Same gross, maker's fee bill strictly smaller.
    assert taker_closed.fees > maker_closed.fees
    assert maker_closed.realized_pnl > taker_closed.realized_pnl


def test_position_from_rest_survives_restart_with_maker_stamp(tmp_path):
    engine = PaperTradingEngine(
        1_000,
        fee_rate=0.0,
        storage=PaperTradeStorage(tmp_path / "trades.jsonl"),
    )
    engine.rest_candidate(_candidate(entry=100.0), quantity=1)
    engine.update_resting("BTCUSD", 100.0)

    recovered = PaperTradingEngine(
        1_000,
        fee_rate=0.0,
        storage=PaperTradeStorage(tmp_path / "trades.jsonl"),
    )
    assert "BTCUSD" in recovered.positions
    assert recovered.positions["BTCUSD"].metadata["entry_order_type"] == "maker"
