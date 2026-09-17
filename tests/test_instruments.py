"""Instrument-spec tests: the finance single source of truth."""

from config.instruments import (
    GST_RATE,
    INSTRUMENTS,
    fee_rate,
    lots_for_quantity,
    net_pnl,
    normalize_price,
    open_fee,
    price_near_tick,
    quantity_for_lots,
    round_quantity_to_lots,
    validate_entry_levels,
)


def test_btc_and_eth_specs_match_exchange():
    btc = INSTRUMENTS["BTCUSD"]
    eth = INSTRUMENTS["ETHUSD"]
    # Live-verified 2026-09-17 from Delta's products API.
    assert btc.lot_size == 0.001
    assert btc.tick_size == 0.5
    assert eth.lot_size == 0.01
    assert eth.tick_size == 0.05
    assert btc.taker_fee_rate == 0.0005
    assert btc.maker_fee_rate == 0.0002
    assert eth.taker_fee_rate == btc.taker_fee_rate


def test_lot_conversions_round_trip():
    assert quantity_for_lots("BTCUSD", 3) == 0.003
    assert quantity_for_lots("ETHUSD", 2) == 0.02
    assert lots_for_quantity("BTCUSD", 0.0035) == 3
    assert lots_for_quantity("BTCUSD", 0.0005) == 0
    assert round_quantity_to_lots("BTCUSD", 0.0025) == 0.002
    # Below one lot there is no executable position.
    assert round_quantity_to_lots("BTCUSD", 0.0009) == 0.0


def test_net_pnl_uses_contract_size_and_real_fees():
    # 0.001 BTC from 60000 to 70000 must be $10, not $10,000.
    # Fees are GST-inclusive: 0.05% taker x 1.18 = 0.059%.
    pnl = net_pnl("BTCUSD", "BUY", 60000, 70000, 0.001)
    gross = (70000 - 60000) * 0.001
    fees = (60000 + 70000) * 0.001 * 0.0005 * (1 + GST_RATE)
    assert pnl == round(gross - fees, 10)
    assert 9.0 < pnl < 10.0

    # ETH lot is ten times larger: same price move, ten times the PnL.
    eth_pnl = net_pnl("ETHUSD", "BUY", 3000, 3100, 0.01)
    assert abs(eth_pnl) < 2.0 and eth_pnl > 0


def test_fee_rates_are_gst_inclusive():
    # Delta India charges 18% GST on trading fees; the exchange's own
    # calculator shows $20 fee -> $23.60 total. fee_rate() must return
    # the GST-loaded rate so every notional x rate path matches it.
    gst = 1 + GST_RATE
    assert fee_rate("BTCUSD", "maker") == round(0.0002 * gst, 12)
    assert fee_rate("BTCUSD", "taker") == round(0.0005 * gst, 12)
    # Unknown symbols fall back to the default taker rate.
    assert fee_rate("SOLUSD") == round(0.0005 * gst, 12)

    # Exchange worked example: BUY 1000 BTCUSD lots at $100k as maker.
    # Notional $100000, fee 0.02% = $20, total inc. GST = $23.60.
    qty = quantity_for_lots("BTCUSD", 1000)
    fee = open_fee("BTCUSD", qty, 100000, "maker")
    assert abs(fee - 23.6) < 1e-9


def test_price_normalization_uses_tick_grid():
    assert normalize_price("BTCUSD", 60000.4) == 60000.5
    assert normalize_price("ETHUSD", 3000.04) == 3000.05
    assert price_near_tick("BTCUSD", 60000.5)
    assert not price_near_tick("BTCUSD", 60000.3)


def test_entry_level_validation():
    assert validate_entry_levels("BTCUSD", "BUY", 60000.5, 59500.0, 61000.0)
    assert not validate_entry_levels("BTCUSD", "BUY", 60000.5, 61000.0, 59500.0)
    assert validate_entry_levels("ETHUSD", "SELL", 3000.05, 3050.0, 2950.0)
    # Off-tick prices are rejected on ticked symbols.
    assert not validate_entry_levels(
        "BTCUSD", "BUY", 60000.3, 59500.0, 61000.0
    )
