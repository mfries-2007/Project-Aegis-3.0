"""
Fee-to-risk wall — the 2026-09-20 round's dominant loss mechanism.

At Delta India taker-taker fees (0.05% + 18% GST = 0.059% per side,
0.118% round trip), every trade pays 2 x taker x price in fees while
risking |entry - stop| on the chart. The fee share of risk is
quantity-independent — sizing cancels — so it is a pure property of the
entry geometry:

    fee_share = 2 x TAKER_FEE_WITH_GST x entry / stop_distance

The 2026-09-20 round paid 46.80 in fees for -3.26 of gross pnl on BTC
swing (fee share ~42% of risk per trade) and 27.20 in fees for +19.08 of
gross on BTC swing. When the fee share exceeds FEE_TO_RISK_MAX of the
risk distance, the trade structurally cannot clear its own costs and the
decision layer refuses it instead of feeding the churn.

MAKER-AWARE FLOORS (2026-10-03)
------------------------------
The wall above prices BOTH legs as taker. That is correct for a stop
and a target — both are marketable, so an exit really is a taker fill —
and it was correct for entries only because every entry used to be a
market order. Now that decision/risk/maker_entry.py rests entries
post-only, the entry leg can be a MAKER fill, which is 60% cheaper per
side (0.0236% vs 0.059% GST-inclusive).

The naive change — "floor = 2 x MAKER / FEE_TO_RISK_MAX" — is WRONG in
two independent ways, and both are load-bearing:

1. It prices the EXIT leg as maker. The exit is a stop or a target;
   either one crosses the spread. A maker floor of 2 x maker presumes
   an exit fill that does not happen. The honest maker-entry floor is
   (MAKER + TAKER) / FEE_TO_RISK_MAX = 0.3304% of price, not 0.1888%.

2. More seriously, it presumes the REST FILLED AS MAKER. Under the
   take-if-crossed policy that is a probability, not a fact: a rest that
   is never touched times out, and a rest the market crosses is
   cancelled and taken at TAKER. Admitting geometry on a p=1.0 maker
   floor therefore admits trades that can pay 0.357 of risk in fees on
   a 0.25 budget — the wall silently inverted.

So the maker-aware floor is computed from the EXPECTED round trip at a
stated fill probability, which degrades to the legacy taker floor at
p=0 and to the true maker-entry floor only at p=1:

    round_trip = p x MAKER + (1 - p) x TAKER  +  TAKER
    floor      = round_trip / FEE_TO_RISK_MAX

    p=0.00 -> 0.4720%   (identical to the legacy wall, exactly)
    p=0.50 -> 0.4012%
    p=0.70 -> 0.3729%
    p=1.00 -> 0.3304%

Nothing here decides WHETHER to rest. That verdict belongs to
decision/risk/maker_entry.py and is dampen-only by design; this module
only answers "given this entry leg's fee schedule, how wide must the
stop be for the trade to be able to pay for itself".

DEFAULTS ARE UNCHANGED
----------------------
``fee_share_of_risk`` and ``clears_fee_wall`` keep their exact
two-argument signature and their exact taker-only arithmetic. Every
pre-existing call site and test keeps its meaning, and the symbol-aware
path resolves through config.instruments.fee_rate, which returns the
identical float for every instrument currently listed.

THE TIER NOW REACHES THE ``symbol=None`` PATH TOO (2026-10-03)
-------------------------------------------------------------
Both branches below resolve through ``config.instruments.fee_rate``.
The ``symbol=None`` branch used to read the raw ``*_FEE_WITH_GST``
constants, which are GST-loaded but NOT discount-aware — so a
configured ``AEGIS_FEE_DISCOUNT`` moved every per-symbol call site
while the symbol-less path, including the stop clamps in
scalp_geometry/swing_geometry, kept pricing the list tier. That is
precisely the disagreement this module exists to prevent: the floor a
trade is clamped to and the wall that trade must clear would be
computed from two different fee schedules.

With ``AEGIS_FEE_DISCOUNT`` unset the two are bit-identical
(``TAKER_FEE_RATE * 1.18 * (1 - 0.0)`` is the same double as
``TAKER_FEE_WITH_GST``), so an unconfigured process is unaffected.
"""

import math

from config.instruments import (
    LEG_EXIT,
    fee_rate,
    scalper_offer_active,
    tick_size,
)

# Reject entries whose round-trip fees exceed 25% of the stop distance.
# The 2026-09-20 round: swing averaged ~42% (wall active), the 5m scalp
# redesign sits at ~20-22% (passes), the 1m warm-up fallback sits at
# ~42% (correctly refused).
FEE_TO_RISK_MAX = 0.25

# Entry-leg fill types. Mirrors backtesting/cost_model.py's vocabulary
# so one name means one thing across the decision layer and the engine.
ENTRY_TAKER = "taker"
ENTRY_MAKER = "maker"
ENTRY_REST = "rest"

VALID_ENTRY_LEGS = (ENTRY_TAKER, ENTRY_MAKER, ENTRY_REST)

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
    return resolved


class FeeWallError(ValueError):
    """An entry-leg schedule that cannot be priced."""


def round_trip_rate(symbol=None, entry_leg=ENTRY_TAKER,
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
        )

    if symbol is None:
        taker = fee_rate(None, ENTRY_TAKER)
        maker = fee_rate(None, ENTRY_MAKER)
    else:
        taker = fee_rate(symbol, ENTRY_TAKER)
        maker = fee_rate(symbol, ENTRY_MAKER)

    if taker <= 0:
        raise FeeWallError(f"no taker fee rate for {symbol!r}")

    # The docstring above specifies this branch order; the code had
    # drifted back to the pre-fix form, so ENTRY_MAKER ignored p and
    # priced a guaranteed maker fill. "maker" and "rest" are the same
    # intent under two names -- a post-only rest that fills at the maker
    # rate with probability p -- so both take the probability path.
    if leg == ENTRY_TAKER:
        entry_rate = taker
    else:
        probability = float(maker_fill_probability)
        if not 0.0 <= probability <= 1.0:
            raise FeeWallError(
                f"maker_fill_probability={maker_fill_probability!r} "
                f"must be in [0, 1]"
            )
        # take-if-crossed: fills maker with probability p, else the
        # level was crossed and we cancel and take at taker.
        entry_rate = probability * maker + (1.0 - probability) * taker

    return entry_rate + exit_rate_for(symbol, exit_leg)


def exit_rate_for(symbol=None, exit_leg=None):
    """The closing leg's rate under a resolved exit-leg schedule.

    ``resolve_exit_leg`` speaks in FILL types (taker/maker/free);
    ``fee_rate`` wants one of those as ``order_type`` plus the
    round-trip side as ``leg``. Keeping those two axes separate is the
    whole reason a free exit is still modelled as a taker exit that
    happens to be billed nothing.
    """
    explicit = exit_leg is not None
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
    )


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


def fee_covered_stop_price(
    entry_price, side, entry_rate, exit_rate, symbol=None
):
    """Return the first valid tick whose round-trip PnL covers both fees.

    This excludes slippage and funding, which remain separate costs.
    """
    entry = float(entry_price)
    entry_rate = float(entry_rate)
    exit_rate = float(exit_rate)
    side = str(side or "").strip().upper()
    if entry <= 0 or side not in ("BUY", "SELL"):
        raise FeeWallError(
            "entry_price must be positive and side must be BUY/SELL"
        )
    if not 0.0 <= entry_rate < 1.0 or not 0.0 <= exit_rate < 1.0:
        raise FeeWallError(
            "entry and exit fee rates must be in [0, 1)"
        )

    if side == "BUY":
        raw = entry * (1.0 + entry_rate) / (1.0 - exit_rate)
    else:
        raw = entry * (1.0 - entry_rate) / (1.0 + exit_rate)

    tick = tick_size(symbol)
    if tick > 0:
        steps = raw / tick
        raw = (
            math.ceil(steps - 1e-12) * tick
            if side == "BUY"
            else math.floor(steps + 1e-12) * tick
        )
    return round(raw, 10)


def min_stop_fraction(symbol=None, entry_leg=ENTRY_TAKER,
                      maker_fill_probability=0.0, exit_leg=None):
    """The narrowest stop, as a fraction of price, that pays for itself.

    This is the number decision/risk/scalp_geometry.py and
    swing_geometry.py clamp their ATR stop UP to. It is DERIVED there
    (their ``MIN_VIABLE_STOP_FRACTION`` calls this and rounds up), so
    the clamp and the wall are the same number by construction and
    move together when the fee tier moves — maker-awareness included,
    which is the single lever that actually moves the stop distance.
    """
    return round_trip_rate(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
        exit_leg=exit_leg,
    ) / FEE_TO_RISK_MAX


def min_target_fraction(symbol=None, entry_leg=ENTRY_TAKER,
                        maker_fill_probability=0.0, exit_leg=None):
    """The narrowest TARGET, as a fraction of price, that pays for itself.

    Same arithmetic as :func:`min_stop_fraction` — the move a trade
    banks must cover its round trip inside FEE_TO_RISK_MAX — but applied
    to the winning leg, which is the leg that sets the win rate.

    The decision layer used to gate the target on a hardcoded 0.0045,
    which is the TAKER/Taker number rounded down. That is correct only
    when both legs are taker: under a maker entry and a resting maker
    target the same 25% budget admits a 0.19% target, and the hardcoded
    value refused it — making every target tighter than ~1R
    unrepresentable regardless of what the trade actually paid. The
    break-even win rate is 1/(1+TP_R), so that one constant, not any
    filter, is what pinned every cell near a 30% win rate.

    Symbols and callers that do not pass legs keep the taker schedule,
    so an unconfigured process is unchanged apart from the 0.45% ->
    0.472% alignment with the existing stop floor.
    """
    return min_stop_fraction(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
        exit_leg=exit_leg,
    )


def required_fill_probability(entry_price, stop_distance, symbol=None,
                               exit_leg=None):
    """The fill rate a rest must achieve to pay for the trade itself.

    The exact inverse of :func:`min_stop_fraction`, and the only honest
    way to read a maker-admitted trade. A stop admitted on a maker floor
    is by construction NARROWER than the taker floor, so it can never pay
    taker fees on both legs -- asking ``clears_fee_wall`` about the taker
    schedule is asking a question whose answer is always False, and any
    report that presents that as a measurement is reporting the
    definition back to itself.

    What is NOT tautological is the fill rate the geometry demands.
    Solving ``(p*maker + (1-p)*taker + exit) * price / distance <=
    FEE_TO_RISK_MAX`` for p gives the rate below, where ``exit`` is the
    resolved closing-leg rate -- a second taker charge until the
    Scalper Offer makes it 0.0. That number is what a demo trial has to
    beat before the trade may be taken, and it is what
    decision/maker_trial.py compares a measured fill rate against.

    Returns ``None`` when no fill rate can save the trade:

    * a zero or negative stop distance has no schedule that clears it;
    * a distance already at or beyond the entry-leg floor needs
      nothing, so it returns 0.0 (already covered at p=0). Under the
      Scalper Offer that floor is HALF the taker one, so a great many
      geometries that used to demand a real fill rate now demand none;
    * a maker rebate that does not beat the taker fee (maker >= taker)
      cannot be rescued by any fill rate.
    """
    entry_price = float(entry_price)
    stop_distance = float(stop_distance)
    if stop_distance <= 0 or entry_price <= 0:
        return None

    if symbol is None:
        taker = fee_rate(None, ENTRY_TAKER)
        maker = fee_rate(None, ENTRY_MAKER)
    else:
        taker = fee_rate(symbol, ENTRY_TAKER)
        maker = fee_rate(symbol, ENTRY_MAKER)

    spread = maker - taker
    if spread >= 0:
        return None

    # The exit is no longer necessarily a second taker charge: under
    # the Scalper Offer it is free, which both lowers the bar and makes
    # ``2.0 * taker`` the wrong constant. Solved generally:
    #   budget = p*maker + (1-p)*taker + exit
    #          = taker + exit + p*(maker - taker)
    exit_rate = exit_rate_for(symbol, exit_leg)
    budget = FEE_TO_RISK_MAX * stop_distance / entry_price
    p = (budget - exit_rate - taker) / spread
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return None
    return p


def fee_share_of_risk(entry_price, stop_distance, symbol=None,
                      entry_leg=ENTRY_TAKER, maker_fill_probability=0.0,
                      exit_leg=None):
    """
    Round-trip fees as a fraction of the risk (stop) distance.

    Both arguments in price units. Pure arithmetic; quantity and symbol
    cancel (see module docstring).

    The two-argument call is the legacy taker-only wall and is
    unchanged: it resolves round_trip_rate() to 2 x TAKER_FEE_WITH_GST
    exactly as the original expression did.
    """
    entry_price = float(entry_price)
    stop_distance = float(stop_distance)
    if stop_distance <= 0:
        return None
    rate = round_trip_rate(
        symbol,
        entry_leg=entry_leg,
        maker_fill_probability=maker_fill_probability,
        exit_leg=exit_leg,
    )
    return rate * entry_price / stop_distance


def clears_fee_wall(entry_price, stop_distance, symbol=None,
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
    )
    if share is None:
        return False
    return share <= FEE_TO_RISK_MAX
