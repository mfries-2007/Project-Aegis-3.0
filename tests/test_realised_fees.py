"""Tests for realised fee measurement from exchange fills.

The distinction these exist to protect: a rate of 0.0 means "the
exchange charged nothing", and None means "we cannot know". Collapsing
the two would let an unmeasured account masquerade as a free one --
the exact failure the P0 fee-tier work was opened to close.
"""

import pytest

from execution.realised_fees import (
    FX_ENV,
    commission_of,
    fill_notional_usd,
    inr_per_usd,
    line_for,
    realised_rate_for_row,
    summarise,
)

BTC_LOT = 0.001
BTC_PRODUCT = 84


@pytest.fixture(autouse=True)
def _no_fx(monkeypatch):
    """No FX unless a test opts in -- there is deliberately no default."""
    monkeypatch.delenv(FX_ENV, raising=False)


def _fill(**over):
    row = {
        "id": "f1",
        "product_id": BTC_PRODUCT,
        "side": "buy",
        "price": 60000.0,
        "size": 5,
        "role": "taker",
    }
    row.update(over)
    return row


# ---------------------------------------------------------------- numbers


def test_notional_is_price_times_contracts_times_lot_size():
    # 60000 * 5 contracts * 0.001 BTC = 300 USD
    assert fill_notional_usd(_fill(), BTC_LOT) == pytest.approx(300.0)


def test_notional_none_without_price_or_size():
    assert fill_notional_usd(_fill(price=None), BTC_LOT) is None
    assert fill_notional_usd(_fill(size=None), BTC_LOT) is None


def test_notional_none_on_bad_lot_size():
    assert fill_notional_usd(_fill(), 0) is None
    assert fill_notional_usd(_fill(), None) is None


# ------------------------------------------------------------ commission


def test_delta_string_commission_is_parsed():
    amount, currency, assumed = commission_of(_fill(commission="15.222"))
    assert amount == pytest.approx(15.222)
    assert currency == "INR"
    assert assumed is True


def test_stated_currency_is_not_flagged_assumed():
    _amount, currency, assumed = commission_of(
        _fill(commission="1", commission_currency="USD")
    )
    assert currency == "USD"
    assert assumed is False


def test_stablecoin_settlement_reads_as_usd():
    _amount, currency, _assumed = commission_of(
        _fill(commission="1", settlement_currency="USDT")
    )
    assert currency == "USD"


def test_absent_commission_is_none_not_zero():
    amount, _currency, _assumed = commission_of(_fill())
    assert amount is None


# ------------------------------------------------------------- the rate


def test_usd_commission_needs_no_fx():
    # Currency must be STATED as USD -- an unstated currency defaults to
    # INR and then correctly refuses to divide without an FX rate.
    entry = realised_rate_for_row(
        _fill(commission="0.177", commission_currency="USD"), BTC_LOT
    )
    assert entry["realised_rate"] == pytest.approx(0.00059)
    assert entry["reason"] is None


def test_unstated_currency_does_not_silently_divide_inr_by_usd(monkeypatch):
    """The unit trap: no currency stated and no FX -> no rate at all.

    15.222 INR / 300 USD is 0.0507, which would read as a plausible but
    ~86x-inflated fee rate. Refusing is the correct answer.
    """
    monkeypatch.delenv(FX_ENV, raising=False)
    entry = realised_rate_for_row(_fill(commission="15.222"), BTC_LOT)
    assert entry["realised_rate"] is None
    assert entry["commission_currency_assumed"] is True


def test_inr_commission_with_fx_converts_before_dividing(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    # 300 USD notional -> 25800 INR; 15.222 INR is exactly list taker.
    entry = realised_rate_for_row(_fill(commission="15.222"), BTC_LOT)
    assert entry["realised_rate"] == pytest.approx(0.00059, rel=1e-9)
    assert entry["fx_inr_per_usd"] == 86.0
    assert entry["reason"] is None


def test_missing_fx_yields_none_and_a_reason_not_a_fake_rate(monkeypatch):
    monkeypatch.delenv(FX_ENV, raising=False)
    entry = realised_rate_for_row(_fill(commission="15.222"), BTC_LOT)
    assert entry["realised_rate"] is None
    assert entry["reason"] == f"fx_missing:{FX_ENV}"
    # The raw charge is still recorded -- only the rate is unavailable.
    assert entry["commission"] == pytest.approx(15.222)


def test_zero_commission_is_a_real_zero_rate(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    entry = realised_rate_for_row(_fill(commission="0"), BTC_LOT)
    assert entry["realised_rate"] == 0.0
    assert entry["reason"] is None
    # This is the whole point: 0.0 is measured, None is unknown.
    assert entry["realised_rate"] is not None


def test_no_commission_field_is_distinct_from_zero(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    entry = realised_rate_for_row(_fill(), BTC_LOT)
    assert entry["realised_rate"] is None
    assert entry["reason"] == "no_commission_field"


def test_unsupported_currency_is_reported_not_guessed(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    entry = realised_rate_for_row(
        _fill(commission="1", commission_currency="EUR"), BTC_LOT
    )
    assert entry["realised_rate"] is None
    assert entry["reason"] == "unsupported_currency:EUR"


def test_fx_helper_rejects_junk(monkeypatch):
    assert inr_per_usd() is None
    monkeypatch.setenv(FX_ENV, "not-a-number")
    assert inr_per_usd() is None
    monkeypatch.setenv(FX_ENV, "0")
    assert inr_per_usd() is None
    monkeypatch.setenv(FX_ENV, "-5")
    assert inr_per_usd() is None


# ------------------------------------------------------------ aggregate


def test_summary_weights_rate_by_notional(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    rows = [
        # 60 USD notional -> 3.0444 INR at list taker and FX 86
        _fill(id="a", price=60000.0, size=1, commission="3.0444"),
        # 240 USD notional -> 12.1776 INR; the 4:1 size skew is what
        # makes this a real weighting test rather than a mean test.
        _fill(id="b", price=60000.0, size=4, commission="12.1776"),
    ]
    summary = summarise(rows, "BTCUSD", BTC_LOT, "entry")
    assert summary["fill_count"] == 2
    assert summary["notional_total_usd"] == pytest.approx(300.0)
    assert summary["commission_total"] == pytest.approx(15.222)
    assert summary["realised_rate"] == pytest.approx(0.00059, rel=1e-6)
    assert summary["realised_rate_bps"] == pytest.approx(5.9, abs=0.01)
    assert summary["realised_over_modelled"] == pytest.approx(1.0, rel=1e-3)


def test_weighting_beats_a_naive_mean_when_fills_disagree(monkeypatch):
    """A cheap small fill must not drag the aggregate like a plain mean."""
    monkeypatch.setenv(FX_ENV, "86.0")
    rows = [
        # 60 USD at half the list rate -> 0.000295
        _fill(id="a", price=60000.0, size=1, commission="1.5222"),
        # 240 USD at the list rate -> 0.00059
        _fill(id="b", price=60000.0, size=4, commission="12.1776"),
    ]
    summary = summarise(rows, "BTCUSD", BTC_LOT, "entry")
    naive_mean = (0.000295 + 0.00059) / 2
    assert summary["realised_rate"] != pytest.approx(naive_mean)
    # Notional weights are 60/300 and 240/300:
    #   0.2 * 0.000295 + 0.8 * 0.00059 = 0.000531
    assert summary["realised_rate"] == pytest.approx(0.000531, rel=1e-6)


def test_summary_carries_the_modelled_rate_for_comparison(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    summary = summarise([_fill(commission="15.222")], "BTCUSD", BTC_LOT, "entry")
    assert summary["modelled_rate"] == pytest.approx(0.00059)
    assert summary["realised_over_modelled"] == pytest.approx(1.0, rel=1e-3)


def test_summary_of_no_fills_is_reasoned_not_silently_zero(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    summary = summarise([], "BTCUSD", BTC_LOT, "exit")
    assert summary["fill_count"] == 0
    assert summary["realised_rate"] is None
    assert summary["reason"] == "no_fills"
    assert summary["realised_over_modelled"] is None


def test_summary_labels_the_assumed_currency(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    summary = summarise([_fill(commission="15.222")], "BTCUSD", BTC_LOT, "entry")
    assert summary["commission_currency"] == "INR_ASSUMED"


def test_summary_is_json_serialisable(monkeypatch):
    """The journal writer json.dumps this verbatim."""
    import json

    monkeypatch.setenv(FX_ENV, "86.0")
    summary = summarise([_fill(commission="15.222")], "BTCUSD", BTC_LOT, "entry")
    assert json.loads(json.dumps(summary))["fill_count"] == 1


def test_summarise_never_raises_on_a_junk_symbol(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    summary = summarise([_fill(commission="15.222")], None, BTC_LOT, "entry")
    assert summary["realised_rate"] == pytest.approx(0.00059, rel=1e-6)


# ---------------------------------------------------------------- output


def test_line_for_prints_the_rate_when_known(monkeypatch):
    monkeypatch.setenv(FX_ENV, "86.0")
    text = line_for(realised_rate_for_row(_fill(commission="15.222"), BTC_LOT))
    assert "realised_rate=0.05900%" in text
    assert "taker" in text


def test_line_for_says_why_it_is_unavailable(monkeypatch):
    monkeypatch.delenv(FX_ENV, raising=False)
    text = line_for(realised_rate_for_row(_fill(commission="15.222"), BTC_LOT))
    assert "unavailable" in text
    assert FX_ENV in text