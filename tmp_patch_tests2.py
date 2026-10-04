"""Fix explicit paid-exit override + the round-trip comparison test."""
import ast
import io
import os


def patch(path, pairs):
    handle = io.open(path, encoding="utf-8")
    src = handle.read()
    handle.close()
    for i, (old, new) in enumerate(pairs):
        count = src.count(old)
        if count != 1:
            raise SystemExit(
                "%s anchor %d matched %d times:\n%r"
                % (path, i, count, old[:180])
            )
        src = src.replace(old, new, 1)
    ast.parse(src, filename=path)
    tmp = path + ".tmp"
    handle = io.open(tmp, "w", encoding="utf-8", newline="")
    handle.write(src)
    handle.close()
    os.replace(tmp, path)
    print("OK", path)


patch("decision/risk/fee_wall.py", [
    (
        '''    resolved = resolve_exit_leg(exit_leg)
    if resolved == EXIT_FREE:
        return 0.0
    return fee_rate(symbol, resolved, leg=LEG_EXIT)''',
        '''    explicit = exit_leg is not None
    resolved = resolve_exit_leg(exit_leg)
    if resolved == EXIT_FREE:
        return 0.0
    # An EXPLICIT paid exit is a deliberate counterfactual -- "price
    # this run as if the offer did not apply" -- so it must bypass the
    # account switch rather than be zeroed by it. Only an UNSPECIFIED
    # exit leg lets the account decide, and that is the only place the
    # waiver belongs. Without this the override silently returned the
    # waived rate, which would make every A/B leg report the same
    # number as the run it was meant to contrast against.
    return fee_rate(
        symbol, resolved, leg=None if explicit else LEG_EXIT
    )''',
    ),
])

patch("tests/test_scalper_offer.py", [
    (
        '''def test_offer_halves_the_round_trip(offer_on):
    """One charge instead of two -- the whole point of the promotion."""
    without = round_trip_fee("BTCUSD", 0.01, 100_000.0, 100_500.0)
    assert without == pytest.approx(
        100_000.0 * 0.01 * 0.00059 + 100_500.0 * 0.01 * 0.00059
    )
    assert without > 0''',
        '''def test_offer_halves_the_round_trip(offer_on):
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
    # Not exactly half: the entry and exit notionals differ, so the
    # saving is the close charged at its own price.
    assert 0.5 < (after / before) < 1.0''',
    ),
    (
        '''def test_an_explicit_exit_leg_overrides_the_account(offer_on):
    """So a leg can A/B 'what if this run had no offer'."""
    assert fw.resolve_exit_leg() == fw.EXIT_FREE
    assert fw.resolve_exit_leg(fw.EXIT_TAKER) == fw.EXIT_TAKER
    without = fw.min_stop_fraction("BTCUSD", exit_leg=fw.EXIT_TAKER)
    assert without == pytest.approx(0.00472, rel=1e-6)''',
        '''def test_an_explicit_exit_leg_overrides_the_account(offer_on):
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
    assert fw.min_stop_fraction("BTCUSD", exit_leg=fw.EXIT_TAKER) == \\
        pytest.approx(0.00472, rel=1e-6)''',
    ),
])