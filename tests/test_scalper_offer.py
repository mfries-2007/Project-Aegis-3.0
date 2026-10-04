"""The Scalper Offer: zero closing fees must reach EVERY fee computation.

WHY THIS TEST EXISTS (2026-10-04)
--------------------------------
Delta runs an active promotion -- "Scalper Offer / Zero closing fees"
(delta.exchange/fees) -- that makes the CLOSING fill of a round trip
free while the opening fill still pays. For this account that halves
the round trip from 0.118% to 0.059% of notional, and therefore
halves the fee wall's stop floor from 0.472% to 0.236% of price. That
is the single largest cost lever the account has, and it was not in the
codebase at all.

THE INVARIANT THESE TESTS PIN
-----------------------------
The offer is ACCOUNT state, so it lives in ``config.instruments`` and is
resolved by every consumer rather than threaded into them. The test
that matters most is therefore the one that asserts a LEGACY
TWO-ARGUMENT CALL sees the offer without being changed: if that ever
regresses, some caller is hand-threading the schedule and the backtest
and the live path will drift apart again -- the exact failure this
system has already paid for twice.

The second invariant: only the CLOSING leg is ever free. An offer that
waived the entry too would be a much larger claim than the exchange
makes, and ``fee_rate_for`` refuses to model it.
"""

import json

import pytest

from config.instruments import (
    LEG_ENTRY,
    LEG_EXIT,
    SCALPER_OFFER_ENV,
    fee_rate,
    net_pnl,
    round_trip_fee,
    scalper_offer_active,
)
from backtesting.cost_model import CostModelError, taker_taker
from decision.risk import fee_wall as fw
from decision.risk import scalp_geometry, swing_geometry


@pytest.fixture
def offer_off(monkeypatch):
    monkeypatch.delenv(SCALPER_OFFER_ENV, raising=False)
    return False


@pytest.fixture
def offer_on(monkeypatch):
    monkeypatch.setenv(SCALPER_OFFER_ENV, "1")
    return True


# -------------------------------------------------------------
# The switch itself
# -------------------------------------------------------------

def test_offer_is_off_unless_the_operator_asserts_it(offer_off):
    """Absent env must mean "not enrolled", never "assume the promo".

    A promotion that lapses, a symbol it does not cover, or an account
    never enrolled are all ordinary states. Defaulting to ON would
    model free exits that do not happen, which is the most flattering
    error available and therefore the one the default must refuse.
    """
    assert scalper_offer_active() is False
    assert fee_rate("BTCUSD", "taker", leg=LEG_EXIT) > 0


@pytest.mark.parametrize("truthy", ["1", "true", "TRUE", "yes", "on"])
def test_offer_accepts_the_usual_truthy_spellings(monkeypatch, truthy):
    monkeypatch.setenv(SCALPER_OFFER_ENV, truthy)
    assert scalper_offer_active() is True


@pytest.mark.parametrize("falsy", ["", "0", "false", "no", "off"])
def test_offer_accepts_the_usual_falsy_spellings(monkeypatch, falsy):
    monkeypatch.setenv(SCALPER_OFFER_ENV, falsy)
    assert scalper_offer_active() is False


def test_a_typo_in_the_offer_switch_raises_rather_than_defaulting(
    monkeypatch,
):
    """A mis-typed sweep value must not read as a silent "no offer".

    Same policy as ``backtesting.cost_model._env_float``: a value the
    module cannot interpret is a bug in the operator's command line, and
    the one safe thing to do with it is refuse to run.
    """
    monkeypatch.setenv(SCALPER_OFFER_ENV, "maybe")
    with pytest.raises(ValueError):
        scalper_offer_active()


# -------------------------------------------------------------
# Only the closing leg is free
# -------------------------------------------------------------

def test_offer_never_waives_the_entry(offer_on):
    """The promo waives CLOSING fees. Entry still pays full taker."""
    entry = fee_rate("BTCUSD", "taker", leg=LEG_ENTRY)
    assert entry == pytest.approx(0.00059, rel=1e-9)


def test_offer_makes_the_exit_exactly_zero(offer_on):
    assert fee_rate("BTCUSD", "taker", leg=LEG_EXIT) == 0.0
    assert fee_rate("BTCUSD", "maker", leg=LEG_EXIT) == 0.0


def test_offer_halves_the_round_trip(offer_on):
    """One charge instead of two -- the whole point of the promotion."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv(SCALPER_OFFER_ENV, raising=False)
        before = round_trip_fee("BTCUSD", 0.01, 100_000.0, 100_500.0)
        mp.setenv(SCALPER_OFFER_ENV, "1")
        after = round_trip_fee("BTCUSD", 0.01, 100_000.0, 100_500.0)
    assert before == pytest.approx(
        100_000.0 * 0.01 * 0.00059 + 100_500.0 * 0.01 * 0.00059
    )
    assert after == pytest.approx(100_000.0 * 0.01 * 0.00059)
    # Just under half, not exactly half: the close is charged at its
    # own (higher) price, so waiving it saves slightly more than the
    # entry costs.
    assert 0.49 < (after / before) < 0.5


def test_net_pnl_improves_by_exactly_the_closing_fee(offer_on):
    """PnL is not re-derived; it just stops paying the close."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv(SCALPER_OFFER_ENV, raising=False)
        baseline = net_pnl("BTCUSD", "BUY", 100_000.0, 100_500.0, 0.01)
        mp.setenv(SCALPER_OFFER_ENV, "1")
        offered = net_pnl("BTCUSD", "BUY", 100_000.0, 100_500.0, 0.01)
    assert offered - baseline == pytest.approx(100_500.0 * 0.01 * 0.00059)


# -------------------------------------------------------------
# The wall, and the legacy two-argument call that proves the
# offer needs no threading
# -------------------------------------------------------------

def test_offer_halves_the_stop_floor(offer_on):
    assert fw.min_stop_fraction("BTCUSD") == pytest.approx(
        0.00236, rel=1e-6
    )


def test_legacy_two_argument_calls_see_the_offer_without_being_changed(
    offer_on,
):
    """THE architectural test.

    ``fee_share_of_risk`` and ``clears_fee_wall`` are called all over
    decision/decision_engine.py with two positional arguments. If the
    offer were threaded by hand into each caller, these two-argument
    calls would silently keep pricing the old two-fee round trip while
    the engine believed it had waived the close. Asserting here that
    the untouched call form follows the account schedule is what stops
    that regression coming back.
    """
    # A 0.30% stop at $100k. Without the offer the round trip is two
    # taker charges: 0.059% x 2 x 100000/300 = 39.3% of risk, well over
    # the 25% budget, so this geometry is REFUSED. With the close free
    # it is 19.7% and the same call now admits it.
    #
    # That is the entire commercial case for the promotion: a stop
    # narrower than 0.47% of price stops being tradable, and 0.47% is
    # wider than most of the setups these strategies find. Note that
    # the caller passed NO keyword arguments at all.
    price, stop = 100_000.0, 300.0
    assert fw.clears_fee_wall(price, stop) is True
    assert fw.fee_share_of_risk(price, stop) == pytest.approx(
        0.1967, rel=1e-3
    )


def test_offer_halves_the_geometry_clamps(offer_on):
    """The clamp is the ONE place a fee change moves stop distance."""
    assert scalp_geometry.stop_fraction_floor(symbol="BTCUSD") == \
        pytest.approx(0.0024, rel=1e-6)
    assert swing_geometry.stop_fraction_floor(symbol="BTCUSD") == \
        pytest.approx(0.0024, rel=1e-6)


def test_maker_entry_and_offer_stack(offer_on):
    """The offer and the maker lever are independent, and compose.

    maker entry (0.0236%) + free close is a 0.0236% round trip -- a
    quarter of the taker/taker schedule and a twentieth of what the
    round-8 legs actually paid.
    """
    assert fw.min_stop_fraction(
        "BTCUSD", entry_leg=fw.ENTRY_MAKER
    ) == pytest.approx(0.000944, rel=1e-6)


def test_an_explicit_exit_leg_overrides_the_account(offer_on):
    """So a leg can A/B 'what if this run had no offer'.

    The override has to beat the account switch, not merely name a fill
    side -- otherwise ``exit_leg="taker"`` would resolve to a free close
    and every A/B leg would report the number it was run to disprove.
    """
    assert fw.resolve_exit_leg() == fw.EXIT_FREE
    assert fw.resolve_exit_leg(fw.EXIT_TAKER) == fw.EXIT_TAKER
    assert fw.exit_rate_for("BTCUSD") == 0.0
    assert fw.exit_rate_for("BTCUSD", fw.EXIT_TAKER) == pytest.approx(
        0.00059, rel=1e-9
    )
    assert fw.min_stop_fraction("BTCUSD", exit_leg=fw.EXIT_TAKER) == \
        pytest.approx(0.00472, rel=1e-6)


def test_a_nonsense_exit_leg_raises(offer_on):
    with pytest.raises(fw.FeeWallError):
        fw.resolve_exit_leg("free_ish")


def test_offer_lowers_the_fill_rate_a_rest_must_achieve(offer_on):
    """A stop that once demanded a real maker fill rate now demands none.

    ``required_fill_probability`` is the inverse of the floor, so the
    halved floor must show up as a lower bar -- not as a stale constant
    still solved against two taker charges.
    """
    price, stop = 100_000.0, 470.0
    assert fw.required_fill_probability(price, stop, "BTCUSD") == 0.0


# -------------------------------------------------------------
# Cost model: the exit still FILLS as a taker, it is just not
# billed. Collapsing those two is the same error as pricing an
# exit as a maker, one level up.
# -------------------------------------------------------------

def test_free_exit_still_fills_as_a_taker(offer_on):
    model = taker_taker("BTCUSD", "SCALP")
    assert model.exit_fill() == "taker"
    assert model.exit_fee("BTCUSD", 100_000.0, 0.01) == 0.0


def test_entry_fee_is_untouched_by_the_offer(offer_on):
    model = taker_taker("BTCUSD", "SCALP")
    assert model.entry_fee("BTCUSD", 100_000.0, 0.01, "2026-10-04T00:00") \
        == pytest.approx(100_000.0 * 0.01 * 0.00059)


def test_an_unpriceable_entry_still_raises_under_the_offer(
    offer_on, monkeypatch
):
    """The zero-rate guard must not become a zero-rate loophole.

    Only the EXIT leg may be free. If the entry rate ever resolves to
    zero for any other reason, the trade is costing an unknown amount
    and must raise rather than quietly trade for nothing.
    """
    monkeypatch.setattr(
        "backtesting.cost_model.fee_rate", lambda *a, **k: 0.0
    )
    model = taker_taker("BTCUSD", "SCALP")
    with pytest.raises(CostModelError):
        model.entry_fee("BTCUSD", 100_000.0, 0.01, "2026-10-04T00:00")


def test_describe_records_the_offer_and_both_worlds(offer_on):
    """An export that does not say whether the offer applied is unreadable."""
    block = taker_taker("BTCUSD", "SCALP").describe()
    assert block["scalper_offer"] is True
    assert block["exit_rate"] == 0.0
    assert block["exit_rate_without_offer"] == pytest.approx(0.00059)
    assert block["round_trip_rate"] == pytest.approx(0.00059)
    assert block["round_trip_rate_without_offer"] == pytest.approx(0.00118)


def test_describe_records_the_offer_as_absent_when_it_is(offer_off):
    block = taker_taker("BTCUSD", "SCALP").describe()
    assert block["scalper_offer"] is False
    assert block["round_trip_rate"] == block["round_trip_rate_without_offer"]


def test_label_flags_the_offer(offer_on):
    """'taker/taker' on a run whose closes were free actively misleads."""
    assert taker_taker("BTCUSD", "SCALP").label() == "taker/taker+offer"


# -------------------------------------------------------------
# The tier learner must not learn the promotion
# -------------------------------------------------------------

def _leg(rate, modelled, notional=400.0):
    """Notional inside the band ``is_fixture_leg`` accepts (~$1-$500).

    Outside it these rows are rejected as scaffolding and the offer
    filter is never reached -- the test would pass for the wrong
    reason, which is worse than failing.
    """
    return {
        "realised_rate": rate,
        "modelled_rate": modelled,
        "notional_total_usd": notional,
        "fills": [{"role": "taker"}],
        "commission_total": (rate or 0.0) * notional,
    }
    return {
        "realised_rate": rate,
        "modelled_rate": modelled,
        "notional_total_usd": notional,
        "fills": [{"role": "taker"}],
        "commission_total": (rate or 0.0) * notional,
    }


def _fill_row(leg, rate, modelled=0.00059):
    return {
        "provenance": "exchange",
        "time": "2026-10-04T12:00:00+00:00",
        "symbol": "BTCUSD",
        "leg": leg,
        "legs": {leg: _leg(rate, modelled)},
    }


def test_a_free_close_does_not_become_the_account_fee_tier(
    offer_on, tmp_path
):
    """Zero-commission closes are a PROMOTION, not a tier.

    Averaging them in would discover that the account pays nothing at
    all, and ``measured_discount()`` would then take ~100% off the
    entry leg too -- where the offer does nothing.
    """
    from learning.realised_fee_tier import collect_records

    fills = tmp_path / "fees.jsonl"
    rows = [_fill_row("exit", 0.0) for _ in range(12)]
    fills.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    assert collect_records(
        trades_path=tmp_path / "none.jsonl", fills_path=fills
    ) == []


def test_the_same_rows_survive_when_the_offer_is_off(offer_off, tmp_path):
    """Guard against the filter eating real data by default."""
    from learning.realised_fee_tier import collect_records

    fills = tmp_path / "fees.jsonl"
    rows = [_fill_row("exit", 0.0) for _ in range(3)]
    fills.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    kept = collect_records(
        trades_path=tmp_path / "none.jsonl", fills_path=fills
    )
    assert len(kept) == 3
    assert all(r["offer_waived"] is False for r in kept)


def test_entry_legs_stay_measurable_under_the_offer(offer_on, tmp_path):
    """The tier now lives entirely on the entry legs. They must count."""
    from learning.realised_fee_tier import collect_records

    fills = tmp_path / "fees.jsonl"
    rows = [_fill_row("entry", 0.00059 * 0.5) for _ in range(12)]
    fills.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    kept = collect_records(
        trades_path=tmp_path / "none.jsonl", fills_path=fills
    )
    assert len(kept) == 12


@pytest.mark.parametrize(
    "row,waived",
    [
        # The only shape that is dropped: enrolled, a closing leg, the
        # model expected a real charge, and the exchange billed nothing.
        ({"leg": "exit", "modelled_rate": 0.00059, "realised_rate": 0.0},
         True),
        # Entry legs are never waived -- the offer does not touch them.
        ({"leg": "entry", "modelled_rate": 0.00059, "realised_rate": 0.0},
         False),
        # A close that really was charged is real evidence.
        ({"leg": "exit", "modelled_rate": 0.00059,
          "realised_rate": 0.0003}, False),
        # Model expected nothing either, so nothing was waived.
        ({"leg": "exit", "modelled_rate": 0.0, "realised_rate": 0.0},
         False),
        # No measurement either way.
        ({"leg": "exit", "modelled_rate": 0.00059, "realised_rate": None},
         False),
    ],
)
def test_only_a_genuinely_waived_close_is_dropped(offer_on, row, waived):
    from learning.realised_fee_tier import _offer_waived

    assert _offer_waived(row) is waived


def test_nothing_is_dropped_while_the_account_is_not_enrolled(offer_off):
    """A genuine zero-commission bug must stay visible by default."""
    from learning.realised_fee_tier import _offer_waived

    assert _offer_waived(
        {"leg": "exit", "modelled_rate": 0.00059, "realised_rate": 0.0}
    ) is False