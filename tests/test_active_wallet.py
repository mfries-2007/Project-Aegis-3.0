"""Active wallet — the capital allocation the autopilot is allowed to trade.

The contract these tests pin:

    - An UNCONFIGURED rail fails safe: a quarter of the balance, never
      the whole account. A missing or damaged file must not become
      "trade everything".
    - An explicitly configured amount is used as-is (capped by the real
      balance); it is NOT also squeezed by the default fraction.
    - The effective wallet can never exceed the real balance and never
      goes negative, whatever is configured.
"""

import json
from pathlib import Path

import pytest

from app.services.active_wallet_service import (
    DEFAULT_FRACTION,
    MAX_FRACTION,
    ActiveWalletService,
)


@pytest.fixture
def wallet(tmp_path):
    return ActiveWalletService(path=str(tmp_path / "active_wallet.json"))


# ------------------------------------------------------------------
# Fail safe when unconfigured
# ------------------------------------------------------------------


def test_unconfigured_defaults_to_a_fraction_not_the_whole_balance(wallet):
    assert wallet.effective_balance(1.0) == pytest.approx(DEFAULT_FRACTION)
    assert wallet.effective_balance(1.0) < 1.0


def test_unconfigured_scales_with_the_balance(wallet):
    assert wallet.effective_balance(8.0) == pytest.approx(8.0 * DEFAULT_FRACTION)


def test_non_positive_or_unparseable_balance_is_zero(wallet):
    assert wallet.effective_balance(0.0) == 0.0
    assert wallet.effective_balance(-5.0) == 0.0
    assert wallet.effective_balance(None) == 0.0
    assert wallet.effective_balance("nonsense") == 0.0


def test_a_damaged_file_falls_back_to_the_safe_default(tmp_path):
    path = tmp_path / "active_wallet.json"
    path.write_text("{ this is not json", encoding="utf-8")
    wallet = ActiveWalletService(path=str(path))
    assert wallet.effective_balance(1.0) == pytest.approx(DEFAULT_FRACTION)


# ------------------------------------------------------------------
# Fraction mode
# ------------------------------------------------------------------


def test_fraction_is_applied_to_the_balance(wallet):
    wallet.set_allocation(fraction=0.5)
    assert wallet.effective_balance(1.0) == pytest.approx(0.5)
    assert wallet.effective_balance(10.0) == pytest.approx(5.0)


def test_fraction_is_persisted_and_reloaded(tmp_path):
    path = tmp_path / "active_wallet.json"
    ActiveWalletService(path=str(path)).set_allocation(fraction=0.2)
    assert json.loads(path.read_text(encoding="utf-8"))["fraction"] == 0.2
    reloaded = ActiveWalletService(path=str(path))
    assert reloaded.effective_balance(1.0) == pytest.approx(0.2)


# ------------------------------------------------------------------
# Absolute amount mode
# ------------------------------------------------------------------


def test_an_explicit_amount_is_not_squeezed_by_the_default_fraction(wallet):
    wallet.set_allocation(amount=0.25)
    assert wallet.effective_balance(1.0) == pytest.approx(0.25)


def test_an_amount_larger_than_the_balance_is_capped_by_the_balance(wallet):
    wallet.set_allocation(amount=999.0)
    assert wallet.effective_balance(1.0) == pytest.approx(1.0)


def test_both_set_uses_the_smaller(wallet):
    wallet.set_allocation(fraction=0.5, amount=0.10)
    assert wallet.effective_balance(1.0) == pytest.approx(0.10)
    wallet.set_allocation(fraction=0.10, amount=0.50)
    assert wallet.effective_balance(1.0) == pytest.approx(0.10)


# ------------------------------------------------------------------
# Bounds and lifecycle
# ------------------------------------------------------------------


def test_zero_and_out_of_range_fractions_are_refused(wallet):
    for bad in (0.0, -0.2, MAX_FRACTION + 0.01, 2.0):
        with pytest.raises(ValueError):
            wallet.set_allocation(fraction=bad)


def test_a_non_positive_amount_is_refused(wallet):
    with pytest.raises(ValueError):
        wallet.set_allocation(amount=0.0)


def test_set_allocation_requires_something(wallet):
    with pytest.raises(ValueError):
        wallet.set_allocation()


def test_clear_restores_the_safe_default(wallet):
    wallet.set_allocation(fraction=0.9)
    wallet.clear()
    assert wallet.effective_balance(2.0) == pytest.approx(2.0 * DEFAULT_FRACTION)


def test_snapshot_reports_both_total_and_active(wallet):
    wallet.set_allocation(fraction=0.25, label="Bot")
    snap = wallet.snapshot(4.0)
    assert snap["configured"] is True
    assert snap["label"] == "Bot"
    assert snap["total_balance"] == pytest.approx(4.0)
    assert snap["active_balance"] == pytest.approx(1.0)


def test_snapshot_in_absolute_mode_reports_no_fraction(wallet):
    """An absolute cap must never be DISPLAYED as a fraction of
    balance. effective_balance() applies the amount alone, so a
    snapshot claiming "25% of balance" would describe a rule that is
    not in force and the operator could not audit the rail."""
    wallet.set_allocation(amount=0.60, label="APPROVED TO TRADE")
    snap = wallet.snapshot(1.0)
    assert snap["configured"] is True
    assert snap["amount"] == pytest.approx(0.60)
    assert snap["fraction"] is None, "the default fraction is not in force"
    assert snap["active_balance"] == pytest.approx(0.60)


def test_snapshot_unconfigured_does_not_claim_a_configured_fraction(wallet):
    snap = wallet.snapshot(1.0)
    assert snap["configured"] is False
    assert snap["fraction"] is None
    assert snap["active_balance"] == pytest.approx(0.25)
