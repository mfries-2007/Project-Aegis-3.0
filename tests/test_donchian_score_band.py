"""Donchian's confidence score must be a GRADIENT, not a cliff.

2026-10-02 measurement (tools/confidence_funnel.py, BTC swing + BTC
scalp, 93 evaluated candles each): Donchian produced ZERO valid
signals — 81 of them "Inside the Donchian channel". And of the six
score paths its scoring could reach, exactly ONE cleared its floor:

    breakout only                   40
    breakout + ranging              50
    breakout + ADX>=20              55
    breakout + ranging + ADX>=20    65   <- 10 UNDER BTC's floor of 75
    breakout + aligned              65   <- 10 UNDER
    breakout + aligned + ADX>=20    80   <- the ONLY path over the floor

So the strategy traded only when the regime was aligned AND ADX was
>=20 simultaneously, and on ETH the floor (80) sat EXACTLY on the
ceiling (80) — one rounding change and it could never fire at all.

These tests pin the rescale so that pathology cannot come back. They
are deliberately about the SHAPE of the score distribution (ceiling
above floor, more than one path over it), not about any specific
number, so a future re-tune can move the bands without re-deriving
the requirement.
"""

import pytest

from config.strategy_config import get_min_confidence
from strategy.helpers import clamp

# The scoring bands, mirrored from strategy/donchian_breakout.py.
# If the strategy is re-tuned, this block is the thing that must be
# re-derived — and test_ceiling_clears_every_floor is the assertion
# that says whether the new numbers are usable.
BASE = 45
ALIGNED = 18
RANGING = 10
ADX_20 = 15
ADX_30 = 7

PATHS = {
    "breakout only": BASE,
    "breakout + ADX>=20": BASE + ADX_20,
    "breakout + ADX>=30": BASE + ADX_20 + ADX_30,
    "breakout + ranging + ADX>=20": BASE + RANGING + ADX_20,
    "breakout + ranging + ADX>=30": BASE + RANGING + ADX_20 + ADX_30,
    "breakout + aligned + ADX>=20": BASE + ALIGNED + ADX_20,
    "breakout + aligned + ADX>=30": BASE + ALIGNED + ADX_20 + ADX_30,
}

SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD")


def _max_score():
    return BASE + ALIGNED + ADX_20 + ADX_30


def _read_bands():
    """Pull the constants out of the strategy module itself."""
    from strategy import donchian_breakout as module

    source = module.__file__
    with open(source, encoding="utf-8") as handle:
        return handle.read()


# -------------------------------------------------------------
# The shape requirements
# -------------------------------------------------------------

@pytest.mark.parametrize("symbol", SYMBOLS)
def test_ceiling_clears_every_symbols_floor(symbol):
    """The strategy's maximum score must EXCEED its floor.

    Before the rescale ETH's floor (80) equalled the ceiling (80), so
    the strategy was structurally incapable of trading there.
    """
    floor = get_min_confidence(symbol, "Donchian Breakout")
    ceiling = _max_score()
    assert ceiling > floor, (
        f"{symbol}: Donchian's maximum score {ceiling} does not exceed "
        f"its own floor {floor} — the strategy cannot trade by "
        f"construction"
    )


@pytest.mark.parametrize("symbol", SYMBOLS)
def test_headroom_is_not_razer_thin(symbol):
    """A single point of headroom is one edit away from silence."""
    headroom = _max_score() - get_min_confidence(symbol, "Donchian Breakout")
    assert headroom >= 5, (
        f"{symbol}: only {headroom} points of headroom — one scoring "
        f"tweak can silence the strategy"
    )


def test_more_than_one_path_clears_the_floor():
    """A cliff is not a gradient.

    The old scoring had exactly one qualifying path out of six, which
    meant one boolean combination decided whether the strategy existed
    at all.
    """
    floor = get_min_confidence("BTCUSD", "Donchian Breakout")
    qualifying = [name for name, score in PATHS.items() if score >= floor]
    assert len(qualifying) >= 2, (
        f"only {len(qualifying)} score path(s) clear BTC's floor of "
        f"{floor}: {qualifying}"
    )


def test_scores_are_strictly_ordered_by_confirmation_strength():
    """More confirmation must never score lower."""
    assert PATHS["breakout only"] < PATHS["breakout + ADX>=20"]
    assert PATHS["breakout + ADX>=20"] < PATHS["breakout + ADX>=30"]
    assert (
        PATHS["breakout + ranging + ADX>=20"]
        < PATHS["breakout + ranging + ADX>=30"]
    )
    assert (
        PATHS["breakout + aligned + ADX>=20"]
        < PATHS["breakout + aligned + ADX>=30"]
    )
    # Regime alignment is worth more than the ranging bonus.
    assert PATHS["breakout + aligned + ADX>=20"] > PATHS[
        "breakout + ranging + ADX>=20"
    ]


def test_no_path_exceeds_the_clamp():
    assert _max_score() <= 100
    assert clamp(_max_score()) == _max_score()


# -------------------------------------------------------------
# The module actually carries these bands
# -------------------------------------------------------------

def test_strategy_source_matches_the_pinned_bands():
    """Catch the mirrored constants drifting from the real scoring.

    The source form changed on 2026-10-02 when scoring became AUDITABLE:
    `score += 18` became `score.add(18, "regime_aligned")` so every
    component survives into `confidence_parts`. The arithmetic is
    identical — tests/test_confidence_score.py pins the totals
    behaviourally (45 / 70 / 77 / 85) — but this test still guards the
    thing it always guarded: that the numbers in this file and the numbers
    the bot scores with are the SAME numbers.

    Both the value AND the component label are asserted, because a band
    that keeps its points but loses its name is a band nobody can audit.
    """
    source = _read_bands()
    assert f'ConfidenceScore({BASE}, "breakout")' in source
    assert f'add({ALIGNED}, "regime_aligned")' in source
    assert f'add({RANGING}, "range_expansion")' in source
    assert f'add({ADX_20}, "adx_support")' in source
    assert f'add({ADX_30}, "adx_strong")' in source


def test_strategy_source_still_uses_the_auditable_scorer():
    """The band form must stay in the ConfidenceScore idiom.

    Without this, a future edit could quietly reintroduce a bare
    `score = 45` (losing the base component's label) or, worse, an
    opaque total with no parts at all — and every other test in this
    file would still pass, because they all reason about the mirrored
    constants rather than the real call.
    """
    source = _read_bands()
    assert "ConfidenceScore" in source
    assert "confidence_parts" in source or "score.as_extra()" in source
    assert "score += " not in source, (
        "an additive score edit bypasses the audit trail — use "
        "score.add(points, label) so the component is recorded"
    )


def test_btc_floor_allows_the_aligned_adx_path():
    """The path that carries the strategy must actually clear."""
    floor = get_min_confidence("BTCUSD", "Donchian Breakout")
    assert PATHS["breakout + aligned + ADX>=20"] >= floor
