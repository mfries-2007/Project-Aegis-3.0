"""Scalper Offer, part 2: fee wall, geometry clamps, tier learner."""
import ast
import io

NL = chr(10)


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


# =====================================================================
# 3. decision/risk/fee_wall.py -- the stop floor halves.
# =====================================================================
patch("decision/risk/fee_wall.py", [
    (
        "from config.instruments import fee_rate",
        '''from config.instruments import (
    LEG_EXIT,
    fee_rate,
    leg_fee_rate,
    scalper_offer_active,
)''',
    ),
    (
        "VALID_ENTRY_LEGS = (ENTRY_TAKER, ENTRY_MAKER, ENTRY_REST)",
        '''VALID_ENTRY_LEGS = (ENTRY_TAKER, ENTRY_MAKER, ENTRY_REST)

# Exit-leg types. Same vocabulary discipline as the entry side, plus
# "free" -- the Scalper Offer's zero closing fee. An exit still FILLS as
# a taker under the offer (it crosses the spread either way); what
# changes is what it is charged. So "free" is a COST type, not a fill
# type, and is deliberately not given an entry-leg name.
EXIT_TAKER = "taker"
EXIT_MAKER = "maker"
EXIT_FREE = "free"

VALID_EXIT_LEGS = (EXIT_TAKER, EXIT_MAKER, EXIT_FREE)


def resolve_exit_leg(exit_leg=None):
    """The exit leg this schedule actually pays.

    ``None`` means "ask the account", and the answer is a single source
    of truth: config.instruments.scalper_offer_active(). Not a default
    argument of ``"taker"`` -- that would have made the offer something
    each caller opts into, which is the hand-threading this module's
    whole design exists to avoid.

    An explicit value overrides the account, which is what lets a leg
    A/B "what if this run had NO offer" against the live schedule.
    """
    if exit_leg is None:
        return EXIT_FREE if scalper_offer_active() else EXIT_TAKER
    resolved = str(exit_leg).strip().lower()
    if resolved not in VALID_EXIT_LEGS:
        raise FeeWallError(
            f"exit_leg={exit_leg!r} must be one of {VALID_EXIT_LEGS}"
        )
    return resolved''',
    ),
    (
        '''def round_trip_rate(symbol=None, entry_leg=ENTRY_TAKER,
                    maker_fill_probability=0.0):
    """Expected round-trip fee rate for one entry-leg schedule.

    The exit leg is TAKER under every schedule, and that is not a
    modelling convenience: a stop and a target are both marketable, so
    an exit really is a taker fill. Only the entry leg varies.

    symbol=None resolves the shared list rates through
    ``config.instruments.fee_rate``, which is what the legacy
    two-argument callers want: identical to the pre-maker arithmetic
    for every instrument currently listed, and sensitive to the
    account's fee tier in the same way every other call site is.
    """
    leg = str(entry_leg or ENTRY_TAKER).strip().lower()
    if leg not in VALID_ENTRY_LEGS:
        raise FeeWallError(
            f"entry_leg={entry_leg!r} must be one of {VALID_ENTRY_LEGS}"
        )''',
        '''def round_trip_rate(symbol=None, entry_leg=ENTRY_TAKER,
                    maker_fill_probability=0.0, exit_leg=None):
    """Expected round-trip fee rate for one fee schedule.

    THE EXIT LEG IS NO LONGER ALWAYS TAKER-PAID (2026-10-04)
    -------------------------------------------------------
    Every previous revision of this docstring said the exit leg is
    TAKER "under every schedule", and that was true: a stop and a
    target both cross the spread, so an exit really is a taker FILL.
    What was silently assumed on top of that was that an exit is also
    always taker CHARGED. Delta's active Scalper Offer breaks exactly
    that assumption and nothing else -- the exit still fills as a
    taker, it is simply not billed. So the fill and the cost are now
    separate questions, and this function prices the cost.

    symbol=None resolves the shared list rates through
    ``config.instruments.fee_rate``, which is what the legacy
    two-argument callers want: identical to the pre-maker arithmetic
    for every instrument currently listed, and sensitive to the
    account's fee tier in the same way every other call site is.
    """
    leg = str(entry_leg or ENTRY_TAKER).strip().lower()
    if leg not in VALID_ENTRY_LEGS:
        raise FeeWallError(
            f"entry_leg={entry_leg!r} must be one of {VALID_ENTRY_LEGS}"
        )''',
    ),
    (
        '''        entry_rate = probability * maker + (1.0 - probability) * taker

    return entry_rate + taker''',
        '''        entry_rate = probability * maker + (1.0 - probability) * taker

    return entry_rate + exit_rate_for(symbol, exit_leg)''',
    ),
    (
        '''def min_stop_fraction(symbol=None, entry_leg=ENTRY_TAKER,
                      maker_fill_probability=0.0):
    """The narrowest stop, as a fraction of price, that pays for itself.''',
        '''def exit_rate_for(symbol=None, exit_leg=None):
    """The closing leg's rate under a resolved exit-leg schedule."""
    return leg_fee_rate(symbol, resolve_exit_leg(exit_leg))


def round_trip_composition(symbol=None, entry_leg=ENTRY_TAKER,
                           maker_fill_probability=0.0, exit_leg=None):
    """(entry_rate, exit_rate) for one schedule. For reporting only."""
    return (
        round_trip_rate(
            symbol,
            entry_leg=entry_leg,
            maker_fill_probability=maker_fill_probability,
            exit_leg=exit_leg,
        ) - exit_rate_for(symbol, exit_leg),
        exit_rate_for(symbol, exit_leg),
    )


def min_stop_fraction(symbol=None, entry_leg=ENTRY_TAKER,
                      maker_fill_probability=0.0, exit_leg=None):
    """The narrowest stop, as a fraction of price, that pays for itself.''',
    ),
    (
        '''    return round_trip_rate(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
    ) / FEE_TO_RISK_MAX''',
        '''    return round_trip_rate(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
        exit_leg=exit_leg,
    ) / FEE_TO_RISK_MAX''',
    ),
    (
        '''def required_fill_probability(entry_price, stop_distance, symbol=None):''',
        '''def required_fill_probability(entry_price, stop_distance, symbol=None,
                               exit_leg=None):''',
    ),
    (
        '''    budget = FEE_TO_RISK_MAX * stop_distance / entry_price
    # budget = p*maker + (1-p)*taker + taker
    #        = taker*2 + p*(maker - taker)
    p = (budget - 2.0 * taker) / spread''',
        '''    # The exit is no longer necessarily a second taker charge: under
    # the Scalper Offer it is free, which both lowers the bar and makes
    # ``2.0 * taker`` the wrong constant. Solved generally:
    #   budget = p*maker + (1-p)*taker + exit
    #          = taker + exit + p*(maker - taker)
    exit_rate = exit_rate_for(symbol, exit_leg)
    budget = FEE_TO_RISK_MAX * stop_distance / entry_price
    p = (budget - exit_rate - taker) / spread''',
    ),
    (
        '''def fee_share_of_risk(entry_price, stop_distance, symbol=None,
                      entry_leg=ENTRY_TAKER, maker_fill_probability=0.0):''',
        '''def fee_share_of_risk(entry_price, stop_distance, symbol=None,
                      entry_leg=ENTRY_TAKER, maker_fill_probability=0.0,
                      exit_leg=None):''',
    ),
    (
        '''    rate = round_trip_rate(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
    )
    return rate * entry_price / stop_distance''',
        '''    rate = round_trip_rate(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
        exit_leg=exit_leg,
    )
    return rate * entry_price / stop_distance''',
    ),
    (
        '''def clears_fee_wall(entry_price, stop_distance, symbol=None,
                    entry_leg=ENTRY_TAKER, maker_fill_probability=0.0):
    """True when the entry geometry can clear its own round-trip fees."""
    share = fee_share_of_risk(
        entry_price,
        stop_distance,
        symbol=symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
    )''',
        '''def clears_fee_wall(entry_price, stop_distance, symbol=None,
                    entry_leg=ENTRY_TAKER, maker_fill_probability=0.0,
                    exit_leg=None):
    """True when the entry geometry can clear its own round-trip fees."""
    share = fee_share_of_risk(
        entry_price,
        stop_distance,
        symbol=symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
        exit_leg=exit_leg,
    )''',
    ),
])

# =====================================================================
# 4. The two stop clamps derive their floor from the wall, so they
#    need no offer-specific code -- only the parameter to pass through.
# =====================================================================
CLAMP_OLD = '''def stop_fraction_floor(entry_leg="taker", maker_fill_probability=0.0,
                        symbol=None):'''

CLAMP_NEW = '''def stop_fraction_floor(entry_leg="taker", maker_fill_probability=0.0,
                        symbol=None, exit_leg=None):'''

CALL_OLD = '''    return _round_up(
        min_stop_fraction(
            symbol,
            entry_leg=entry_leg,
            maker_fill_probability=maker_fill_probability,
        )
    )'''

CALL_NEW = '''    return _round_up(
        min_stop_fraction(
            symbol,
            entry_leg=entry_leg,
            maker_fill_probability=maker_fill_probability,
            exit_leg=exit_leg,
        )
    )'''

for module in ("decision/risk/scalp_geometry.py",
               "decision/risk/swing_geometry.py"):
    patch(module, [(CLAMP_OLD, CLAMP_NEW), (CALL_OLD, CALL_NEW)])