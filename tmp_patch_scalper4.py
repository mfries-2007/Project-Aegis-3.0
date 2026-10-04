"""Vocabulary fix: exit FILL type (taker/maker/free) vs LEG_* names."""
import ast
import io


def patch(path, pairs):
    with io.open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    for i, (old, new) in enumerate(pairs):
        n = src.count(old)
        if n != 1:
            raise SystemExit(
                "ANCHOR %d in %s matched %d times (need 1):\n%r"
                % (i, path, n, old[:200])
            )
        src = src.replace(old, new, 1)
    ast.parse(src, filename=path)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(src)
    print("OK", path)


# --- instruments: drop the unused leg_fee_rate helper --------------------
patch("config/instruments.py", [
    (
        '''def leg_fee_rate(symbol, leg, order_type="taker"):
    """Resolve a LEG_* name to a rate, accepting ``LEG_FREE`` as 0.0.

    ``LEG_FREE`` is spelled out here rather than inside fee_rate because
    it is a claim about a CALLER's schedule (decision/risk/fee_wall
    deciding an exit is free), not about the account. Two different
    routes to the same zero, deliberately distinguished: the offer's
    zero is account state and is recorded; a caller's zero is an
    assertion and must be visible at the call site.
    """
    resolved = str(leg).strip().lower()
    if resolved == LEG_FREE:
        return 0.0
    if resolved not in VALID_LEGS:
        raise ValueError("leg=%r must be one of %s" % (leg, VALID_LEGS))
    return fee_rate(symbol, order_type, leg=resolved)''',
        '''# NOTE ON TWO VOCABULARIES (2026-10-04)
# --------------------------------------
# ``LEG_ENTRY``/``LEG_EXIT`` name WHICH SIDE of the round trip a rate is
# for; "maker"/"taker" name HOW it filled. They are different axes and
# are deliberately not collapsed: under the Scalper Offer an exit is
# still a taker FILL and a free CHARGE at the same time. ``fee_rate``
# takes one from each axis, and passing the fill side where the leg
# side belongs raises rather than quietly pricing a close at an entry
# rate.''',
    ),
])

# --- fee_wall: map the resolved exit FILL type to a rate -----------------
patch("decision/risk/fee_wall.py", [
    (
        '''from config.instruments import (
    LEG_EXIT,
    fee_rate,
    leg_fee_rate,
    scalper_offer_active,
)''',
        '''from config.instruments import (
    LEG_EXIT,
    fee_rate,
    scalper_offer_active,
)''',
    ),
    (
        '''def exit_rate_for(symbol=None, exit_leg=None):
    """The closing leg's rate under a resolved exit-leg schedule."""
    return leg_fee_rate(symbol, resolve_exit_leg(exit_leg))''',
        '''def exit_rate_for(symbol=None, exit_leg=None):
    """The closing leg's rate under a resolved exit-leg schedule.

    ``resolve_exit_leg`` speaks in FILL types (taker/maker/free);
    ``fee_rate`` wants one of those as ``order_type`` plus the round-trip
    side as ``leg``. Keeping the two axes separate is the whole reason a
    free exit is still modelled as a taker exit that happens to be
    billed nothing.
    """
    resolved = resolve_exit_leg(exit_leg)
    if resolved == EXIT_FREE:
        return 0.0
    return fee_rate(symbol, resolved, leg=LEG_EXIT)''',
    ),
])