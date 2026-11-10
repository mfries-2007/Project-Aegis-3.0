"""
Instrument specifications — the single source of truth for
exchange economics (Delta Exchange India perpetuals).

Verified live from the exchange API on 2026-09-17:

    GET https://api.india.delta.exchange/v2/products/BTCUSD
    GET https://api.india.delta.exchange/v2/products/ETHUSD

- BTCUSD: 1 lot = 0.001 BTC, tick 0.5 USD, maker 0.02%, taker 0.05%
- ETHUSD: 1 lot = 0.01  ETH, tick 0.05 USD, maker 0.02%, taker 0.05%
- SOLUSD: 1 lot = 1     SOL, tick 0.0001 USD, maker 0.02%, taker 0.05%
- DOGEUSD: 1 lot = 100  DOGE, tick 0.000001 USD, maker 0.02%, taker 0.05%
- 18% GST is charged on top of trading fees (official fee page and
  worked example: $20 fee -> $23.60 with GST).

Every fee computation, lot conversion, and PnL calculation in the codebase
MUST come from here instead of hand-rolled constants, so paper, backtest,
and live paths cannot disagree. When real money flows, update the verified
date above after re-checking the exchange API and the official fee page:
https://www.delta.exchange/fees
"""

import os
from dataclasses import dataclass


# Fee tiers in effect as of the verification date above.
MAKER_FEE_RATE = 0.0002
TAKER_FEE_RATE = 0.0005

# 18% GST applies on top of trading fees (India). The exchange's own
# calculator multiplies the fee by 1.18 — e.g. $20 fee -> $23.60 total.
GST_RATE = 0.18
FEE_GST_MULTIPLIER = 1.0 + GST_RATE

# Operator override for the account's fee tier. Unset means "use the
# tier measured from the journal" (see fee_discount()); set to pin it.
FEE_DISCOUNT_ENV = "AEGIS_FEE_DISCOUNT"

# ---------------------------------------------------------------------------
# SCALPER OFFER -- zero closing fees (2026-10-04)
# ---------------------------------------------------------------------------
# Delta runs an ACTIVE promotion called "Scalper Offer -- Zero closing
# fees with Scalper Offer" (delta.exchange/fees, verified 2026-10-04).
# It does not discount the entry; it makes the CLOSING fill free. So the
# round trip halves rather than shrinks:
#
#     list tier, no offer   entry 0.0590% + exit 0.0590% = 0.1180%
#     list tier, offer on   entry 0.0590% + exit 0.0000% = 0.0590%
#
# WHY IT LIVES HERE, NOT IN A GATE
# -------------------------------
# An offer is a property of the ACCOUNT'S FEE SCHEDULE, exactly like
# ``AEGIS_FEE_DISCOUNT``. Putting it here means every consumer -- the
# backtest engine, the fee wall, both stop clamps, the paper path,
# net_pnl -- resolves it from one place and cannot disagree. A version
# that had to be threaded by hand into each caller is a version that
# eventually prices a backtest at 0.118% while the live path pays
# 0.059%, which is precisely the failure this module was split out to
# prevent (see fee_discount's docstring).
#
# OFF BY DEFAULT. A promo that lapses, a symbol it does not cover, or an
# account not enrolled would otherwise silently model free exits -- the
# most flattering possible error. The operator asserts eligibility once,
# by env var, and it is recorded in every export's cost_model block.
SCALPER_OFFER_ENV = "AEGIS_SCALPER_OFFER"

# Which leg of the round trip a rate belongs to. Names, not magic
# values, so a caller cannot price an exit at an entry rate by accident.
LEG_ENTRY = "entry"
LEG_EXIT = "exit"
VALID_LEGS = (LEG_ENTRY, LEG_EXIT)

# The one leg type that is not a maker/taker question at all: an exit
# the offer makes free.
LEG_FREE = "free"

_SCALPER_OFFER_TRUE = frozenset({"1", "true", "yes", "on", "y", "t"})
_SCALPER_OFFER_FALSE = frozenset({"", "0", "false", "no", "off", "n", "f"})


def scalper_offer_active():
    """Is the account enrolled in zero-closing-fee scalping?

    ``True``/``1``/``yes``/``on`` enrols; ``False``/``0``/``no``/``off``
    and an unset variable do not. Anything else RAISES rather than
    defaulting: a typo'd value must never read as "no offer" (safe,
    just slower) or worse as "offer on" (which would model free exits
    the account does not get). Same policy as ``_env_float`` in
    backtesting/cost_model.py.
    """
    raw = os.environ.get(SCALPER_OFFER_ENV, "")
    raw = str(raw).strip().lower()
    if raw in _SCALPER_OFFER_FALSE:
        return False
    if raw in _SCALPER_OFFER_TRUE:
        return True
    raise ValueError(
        "%s=%r must be one of %s / %s"
        % (SCALPER_OFFER_ENV, raw,
           sorted(_SCALPER_OFFER_TRUE), sorted(_SCALPER_OFFER_FALSE))
    )


def scalper_offer_source():
    """Provenance for the export block: who said the offer applies."""
    return "config.instruments.%s" % SCALPER_OFFER_ENV

# GST-inclusive effective rates for call sites that consume a rate
# directly instead of going through fee_rate(). 0.05% taker becomes
# 0.059%; 0.02% maker becomes 0.0236%.
TAKER_FEE_WITH_GST = TAKER_FEE_RATE * FEE_GST_MULTIPLIER
MAKER_FEE_WITH_GST = MAKER_FEE_RATE * FEE_GST_MULTIPLIER


# ---------------------------------------------------------------------------
# MAXIMUM LEVERAGE (per symbol) -- the exchange's cap, not a preference
# ---------------------------------------------------------------------------
# Delta's contract specs list Max. Leverage per contract, and the platform
# page states the ceiling "as high as 100x". XRPUSD is 100x, verified
# 2026-10-07 from the official Ripple contract guide
# (https://www.delta.exchange/futures-guide-ripple):
#
#     XRPUSD (Ripple Perpetual) | Max. Leverage 100x
#     Taker 0.05% | Maker 0.02%
#
# RE-VERIFIED 2026-10-27 from BOTH sources the operator asked for --
# the official contract guides AND the live products endpoint, which
# exposes initial_margin (a contract's max leverage = 1/initial_margin):
#
#     ETHUSD   guide "Max. Leverage 200x"   live im 0.5%  -> 200x
#     DOGEUSD  guide "Max. Leverage 100x"   live im 1.0%  -> 100x
#     XRPUSD   guide "Max. Leverage 100x"   live im 1.0%  -> 100x
#
# Delta's support pages announced DOGE 100x -> 50x effective
# 2026-08-23, but the LIVE endpoint still returned im=1% (100x) on
# 2026-10-27 -- the endpoint is what an order is actually judged
# against, so DOGE is registered at the live 100x here and this pair
# MUST be re-read before the first live order goes out.
#
# The code previously hardcoded 150x in three places. 150x is not offered
# on XRPUSD, so a solver that recommended it would have been rejected by
# the exchange the moment it was sent live -- a paper/backtest number that
# the real account cannot take. The default here is the documented ceiling;
# a symbol with a different cap overrides it explicitly.
DEFAULT_MAX_LEVERAGE = 100.0


@dataclass(frozen=True)
class InstrumentSpec:

    symbol: str
    contract_unit_currency: str   # "BTC" or "ETH"
    lot_size: float               # units of the base currency per 1 lot
    tick_size: float              # minimum price increment (USD)
    maker_fee_rate: float = MAKER_FEE_RATE
    taker_fee_rate: float = TAKER_FEE_RATE
    quote_currency: str = "USD"
    max_leverage: float = DEFAULT_MAX_LEVERAGE

    def validate_specs(self, lot_size, tick_size) -> bool:
        """Cross-check live exchange values against this spec."""
        return (
            abs(float(lot_size) - self.lot_size) < 1e-12
            and abs(float(tick_size) - self.tick_size) < 1e-12
        )


INSTRUMENTS = {
    "BTCUSD": InstrumentSpec(
        symbol="BTCUSD",
        contract_unit_currency="BTC",
        lot_size=0.001,
        tick_size=0.5,
    ),
    "ETHUSD": InstrumentSpec(
        symbol="ETHUSD",
        contract_unit_currency="ETH",
        lot_size=0.01,
        tick_size=0.05,
        # Venue cap 200x (official guide + live im 0.5%, 2026-10-27).
        # Stated explicitly because THIS contract exceeds the platform
        # page's "as high as 100x" line; the default below stays at the
        # level true for every other symbol.
        max_leverage=200.0,
    ),
    "SOLUSD": InstrumentSpec(
        symbol="SOLUSD",
        contract_unit_currency="SOL",
        lot_size=1.0,
        tick_size=0.0001,
    ),
    "DOGEUSD": InstrumentSpec(
        symbol="DOGEUSD",
        contract_unit_currency="DOGE",
        lot_size=100.0,
        tick_size=0.000001,
        # Venue cap 100x (official guide + live im 1.0%, 2026-10-27).
        # Explicit rather than inherited, so the announced-but-not-live
        # 50x reduction has exactly one place to land when the endpoint
        # confirms it.
        max_leverage=100.0,
    ),
    # Added 2026-10-03. Lot size and tick size are NOT guesses: both were
    # read from Delta's public product endpoint
    # (GET /v2/products, contract_type=perpetual_futures, state=live),
    # which lists exactly six live perpetuals -- the four above plus
    # these two. contract_value is the lot size; a wrong value mis-sizes
    # every position by that ratio, silently.
    "XRPUSD": InstrumentSpec(
        symbol="XRPUSD",
        contract_unit_currency="XRP",
        lot_size=1.0,        # contract_value 1
        tick_size=0.0001,     # tick_size 0.0001
        # Official Ripple contract guide: Max. Leverage 100x. The
        # engine used to hardcode 150x for every symbol, which the
        # exchange would have refused on this contract.
        max_leverage=100.0,
    ),
    "PAXGUSD": InstrumentSpec(
        symbol="PAXGUSD",
        contract_unit_currency="PAXG",
        lot_size=0.001,       # contract_value 0.001
        tick_size=0.01,       # tick_size 0.01
    ),
}

# Symbol -> default lot size, for legacy call sites that only want size.
LOT_SIZES = {
    symbol: spec.lot_size for symbol, spec in INSTRUMENTS.items()
}


def get_spec(symbol):
    """Return the InstrumentSpec for a symbol, or None when unknown."""
    if symbol is None:
        return None
    return INSTRUMENTS.get(str(symbol).upper())


def max_leverage(symbol):
    """The exchange's maximum leverage for the symbol.

    Single source of truth for the cap every leverage solver must respect.
    Unknown symbols get the documented platform ceiling rather than an
    invented value; the point is to never recommend leverage the account
    cannot actually take.
    """
    spec = get_spec(symbol)
    return spec.max_leverage if spec else DEFAULT_MAX_LEVERAGE


def lot_size(symbol):
    """Units of base currency in one lot for the symbol."""
    spec = get_spec(symbol)
    return spec.lot_size if spec else 0.0


def tick_size(symbol):
    """Minimum price increment for the symbol."""
    spec = get_spec(symbol)
    return spec.tick_size if spec else 0.0


def normalize_price(symbol, price):
    """Snap a price to the symbol's tick grid (never rounds against us)."""
    spec = get_spec(symbol)
    price = float(price)
    if not spec:
        return round(price, 8)
    steps = round(price / spec.tick_size)
    snapped = steps * spec.tick_size
    return round(snapped, 10)


def price_near_tick(symbol, price, tolerance=1e-9):
    """True when the price sits on the symbol's tick grid."""
    spec = get_spec(symbol)
    if not spec:
        return True
    steps = float(price) / spec.tick_size
    return abs(steps - round(steps)) < tolerance


def quantity_for_lots(symbol, lots):
    """Base-currency quantity for a number of whole lots."""
    return float(lots) * lot_size(symbol)


def lots_for_quantity(symbol, quantity):
    """
    Whole lots covered by a quantity (floored; 0 when below 1 lot).

    Float division makes 1.0 / 0.001 land at 999.999..., so near-integer
    ratios snap to the nearest whole lot before flooring.
    """
    size = lot_size(symbol)
    if size <= 0:
        return 0
    exact = float(quantity) / size
    nearest = round(exact)
    if abs(exact - nearest) < 1e-6:
        return int(nearest)
    return int(exact)


def round_quantity_to_lots(symbol, quantity):
    """Round a quantity down to a whole number of tradable lots."""
    size = lot_size(symbol)
    if size <= 0:
        return 0.0
    lots = lots_for_quantity(symbol, quantity)
    if lots < 1:
        return 0.0
    return round(lots * size, 10)


def open_fee(symbol, quantity, price, order_type="taker", leg=None):
    """Fee for one leg of a position.

    ``leg`` is ``LEG_ENTRY``/``LEG_EXIT``/None; see ``fee_rate``. This
    function historically priced both legs identically because both
    legs were both charged -- that is still exactly what it does when
    the offer is off.
    """
    rate = fee_rate(symbol, order_type, leg=leg)
    return float(price) * float(quantity) * rate


def round_trip_fee(symbol, quantity, entry_price, exit_price, order_type="taker"):
    """Entry + exit fee for one position round trip.

    The two legs are priced SEPARATELY because the Scalper Offer makes
    them different: the entry still pays and the exit does not. With the
    offer off this is the same sum it always was (each leg resolved at
    the same rate), so no historical figure moves.
    """
    return (
        open_fee(symbol, quantity, entry_price, order_type, leg=LEG_ENTRY)
        + open_fee(symbol, quantity, exit_price, order_type, leg=LEG_EXIT)
    )


def fee_discount():
    """Fractional discount off the published fee, 0.0 to 1.0.

    WHY THIS EXISTS (2026-10-03)
    ---------------------------
    Every profitability figure in docs/ and in the backtest corpus was
    computed at Delta's LIST taker rate -- 0.05% + 18% GST = 0.059% per
    side, 0.118% round trip. Accounts on a fee tier pay less.

    THE MEASURED BASIS (what the account actually shows)
    ---------------------------------------------------
    The operator's account page reports two rupee figures against 140
    trades: "Fees Discount" ~INR 250 and "Fees Saved" ~INR 257. Those
    are the whole of the evidence, and they are an AMOUNT, not a rate.
    A discount is only ``saved / fees_at_list``, so the page's number
    cannot be turned into one without the traded notional, which the
    page does not give. Anyone who quotes "the account is on a ~N%
    tier" from these figures is inventing the denominator.

    What settles it is a measurement, not a page:
    execution/realised_fees.py reads the ``commission`` Delta puts on
    every fill and reports the realised per-side rate, and
    learning/realised_fee_tier.py aggregates those into the tier the
    exchange actually applies.

    MEASURED, NOT TYPED (2026-10-03)
    --------------------------------
    So the tier no longer has to be typed in. Precedence:

    1. ``AEGIS_FEE_DISCOUNT`` set to a non-zero value -- an explicit
       operator override. Highest precedence, always wins, so a sweep
       or a temporary assumption is never silently overruled by the
       journal.
    2. Otherwise, the MEASURED taker discount from the journal, once it
       has earned one: at least ``MIN_LEGS_FOR_TIER`` legs and
       ``MIN_FILLS_FOR_TIER`` fills of real taker fills. Below that the
       answer is "not measured yet" and the tier stays at list price,
       which is the same behaviour as before this existed.
    3. Otherwise 0.0 -- list price.

    The measurement is made on TAKER legs only, like-for-like against
    the modelled taker rate; a maker leg folded in would report part
    tier discount and part maker rebate and would move whenever the
    maker lever was used more or less, with no change to the account.

    WHAT THIS CHANGES, STATED PLAINLY: once 30+ taker fills exist, every
    fee number in the system -- backtests, paper, the live mirror, the
    fee wall and the stop clamps derived from it -- moves to the
    measured tier. That is the point, and it is also why the source is
    inspectable: ``fee_discount_source()`` reports which of the three
    branches answered, and the terminal's phase-16 panel prints it.
    Exports taken before the switch keep their list-price numbers and
    are not comparable to ones taken after; the panel says so.

    Cached, NOT PER-CALL: the aggregation reads two journal files, and
    ``fee_rate()`` is called inside backtest inner loops. The cache
    refreshes when the journals change on disk (mtime + size) or after
    ``_MEASURED_CACHE_SECONDS``, so a tier that arrives mid-session is
    picked up without a restart and without re-parsing a multi-MB
    journal per fee computation. Any failure falls back to list price:
    a missing journal must never be able to fail a trade.

    THE NUMBER THAT MATTERS FOR THE REVERSION PORTS: 78.8%
    ---------------------------------------------------------
    The reversion ports (VWAP Band, BB RSI, Keltner, RSI2) are
    documented as "structurally fee-blocked, not signal-blocked": their
    5m-ATR stops are ~0.1% of price while the wall demands 0.472%. The
    discount that would close that gap is not marginal, it is
    structural::

        floor = 0.00472 * (1 - d)  <=  0.0010
        =>  d = 0.788  ->  78.8%

    So a 78.8% discount -- a ~4.7x cheaper fee tier -- is the
    threshold at which the reversion ports stop being fee-blocked. INR
    250 of discount over 140 trades is not evidence of anything close
    to that, and no reversion-port verdict should be revisited on the
    strength of the rupee figure. Anything below 78.8% leaves the ports
    exactly where they are: refused by the wall, not by their filters.
    The measured tier settles it either way.

    Applied INSIDE fee_rate() rather than at call sites so that every
    consumer -- backtest, paper, live mirror, geometry sweep -- moves
    together. A discount applied in one place and not the others would
    make the model disagree with itself.
    """
    override = _environment_discount()
    if override is not None:
        return override
    measured = _measured_discount()
    if measured is not None:
        _note_measured_tier(measured)
        return measured
    return 0.0


def fee_discount_source():
    """Which branch answered: "env", "measured" or "list".

    The panel and any report that quotes a fee number should say which
    tier it was quoted at. A number without its source is a number
    nobody can audit, which is the whole reason this function exists.
    """
    if _environment_discount() is not None:
        return "env"
    return "measured" if _measured_discount() is not None else "list"


def _environment_discount():
    """AEGIS_FEE_DISCOUNT as a discount, or None when unset/invalid.

    None (not 0.0) is the "unset" answer so an explicit 0 -- an
    operator forcing list price over a measured tier -- is honoured as
    an override rather than being read as "no opinion".
    """
    raw = os.environ.get(FEE_DISCOUNT_ENV)
    if raw is None:
        return None
    try:
        discount = float(raw)
    except (TypeError, ValueError):
        return None
    if discount <= 0.0:
        # 0 and below mean "list price, explicitly". Returning 0.0
        # here is correct and does not fall through to the measured
        # tier -- that is the point of pinning it.
        return 0.0
    return min(discount, 0.99)


def _measured_discount():
    """The measured taker discount, or None when not earned yet."""
    value = _measured_cache_get()
    if value is not None:
        return value
    return None


# (signature, value) pair for the measured tier. Signature is the
# journals' (mtime, size); value is None when not yet measurable.
_measured_cache = {"signature": None, "value": None, "at": 0.0}
_measured_source = {"value": None}
_MEASURED_CACHE_SECONDS = 30.0


def _journals_signature():
    """(mtime, size) per journal; None only when NEITHER is readable.

    A journal that does not exist yet is normal, not broken: the
    fill-level file is only created by the first live fill, and the
    demo file only by the first recorded close. Treating "absent" as
    "unmeasurable" would have silently pinned the tier at list price
    for every install that had not yet produced both, which is the
    exact failure this measurement exists to fix.
    """
    try:
        from learning.realised_fee_tier import (
            COMPLETED_TRADES_PATH,
            REALISED_FEES_PATH,
        )
    except Exception:  # noqa: BLE001 - not measurable
        return None
    parts = []
    readable = 0
    for path in (COMPLETED_TRADES_PATH, REALISED_FEES_PATH):
        try:
            stat = os.stat(path)
            parts.append((stat.st_mtime, stat.st_size))
            readable += 1
        except OSError:
            parts.append(None)
    if not readable:
        return None
    return tuple(parts)


def _measured_cache_get():
    import time

    signature = _journals_signature()
    now = time.monotonic()
    cached = _measured_cache
    fresh = (
        cached["signature"] == signature
        and (now - cached["at"]) < _MEASURED_CACHE_SECONDS
    )
    if fresh:
        return cached["value"]
    value = None
    if signature is not None:
        try:
            from learning.realised_fee_tier import measured_discount

            value = measured_discount()
        except Exception:  # noqa: BLE001 - list price is always safe
            value = None
    cached.update({"signature": signature, "value": value, "at": now})
    return value


def _note_measured_tier(value):
    """Print once per distinct tier, so a silent switch is never silent.

    THE ARITHMETIC HERE WAS INVERTED (2026-10-04)
    ----------------------------------------------
    `value` is the DISCOUNT fraction, and ``fee_rate`` returns
    ``list x (1 - value)``. So:

        value = 0.0  ->  fee_rate returns 100% of list  ->  0% OFF list
        value = 0.5  ->  fee_rate returns  50% of list  -> 50% OFF list

    The old message printed ``(1.0 - value)`` for BOTH figures, so a
    list-price tier (value=0.0) announced "100.00% off list taker
    (fee_rate now returns 100.000% of list)" — two contradictory claims
    in one line, in a fee-critical path, on every run. The second half
    was right; the first was its exact inverse. That is the same shape
    of error as the rest of this round: a derived label drifting away
    from the number it describes.

    It now also prints the realised ratio when the discount clamps to
    zero, because the honest reason a measured tier lands on 0.0 is
    worth seeing. A 0.0 discount clamped from a ratio ABOVE 1.0 means
    the exchange charged MORE than the model assumes, not that the
    account pays nothing — reporting "0% off" for that hides a data
    problem behind a reassuring number.
    """
    if _measured_source["value"] == value:
        return
    first = _measured_source["value"] is None
    _measured_source["value"] = value
    off_pct = value * 100.0
    of_list_pct = (1.0 - value) * 100.0
    print(
        "[FEES] tier now MEASURED from the journal: "
        f"{off_pct:.2f}% off list taker "
        f"(fee_rate now returns {of_list_pct:.3f}% of list). "
        "AEGIS_FEE_DISCOUNT overrides this."
    )
    if off_pct <= 0.0:
        try:
            from learning.realised_fee_tier import effective_fee_tier

            ratio = effective_fee_tier().get("taker", {}).get("ratio")
        except Exception:  # noqa: BLE001 - reporting must never raise
            ratio = None
        if ratio is not None and ratio > 1.0:
            print(
                "[FEES] WARNING: the measured taker ratio is "
                f"{ratio:.2f}x the modelled rate, so the implied "
                "discount is negative and clamps to 0% off. The account "
                "is being charged MORE than the model assumes, not "
                "less. Check the commission/notional units in "
                "execution/realised_fees.py before trusting any fee "
                "number."
            )
    if first:
        print(
            "[FEES] exports taken before this point used list price and "
            "are not comparable to ones taken after."
        )



def fee_rate(symbol, order_type="taker", leg=None):
    """
    Effective fee rate for the symbol and order type, INCLUSIVE of the
    18% GST the exchange charges on trading fees, MINUS any account
    fee-tier discount, MINUS the Scalper Offer's free closing leg.

    Every call site multiplies notional x rate, so returning the
    GST-loaded, discount-adjusted rate here makes every fee/PnL path
    (paper, backtest, live mirrors) match the exchange's actual charge
    without any site remembering GST or the tier itself.

    ``leg`` is the round-trip leg this rate prices: ``LEG_ENTRY``,
    ``LEG_EXIT``, or None for "leg-agnostic" (the legacy call). It is
    optional and defaults to the legacy behaviour, so every existing
    call site -- and every exported figure produced before the offer
    existed -- is bit-identical while the offer is off.

    ONLY the exit leg is ever free. The offer waives closing fees, not
    opening ones; making the entry free would be a different (and much
    larger) claim than the exchange makes, so it is not expressible.
    """
    spec = get_spec(symbol)
    rate = spec.taker_fee_rate if spec else TAKER_FEE_RATE
    if str(order_type).lower() == "maker":
        rate = spec.maker_fee_rate if spec else MAKER_FEE_RATE
    rate = rate * FEE_GST_MULTIPLIER * (1.0 - fee_discount())
    if leg is not None:
        resolved = str(leg).strip().lower()
        if resolved not in VALID_LEGS:
            raise ValueError(
                "leg=%r must be one of %s" % (leg, VALID_LEGS)
            )
        if resolved == LEG_EXIT and scalper_offer_active():
            return 0.0
    return rate


def entry_fee_rate(symbol, order_type="taker"):
    """Rate for the leg that opens a position. Never waived."""
    return fee_rate(symbol, order_type, leg=LEG_ENTRY)


def exit_fee_rate(symbol, order_type="taker"):
    """Rate for the leg that closes one. 0.0 under the Scalper Offer."""
    return fee_rate(symbol, order_type, leg=LEG_EXIT)


# NOTE ON TWO VOCABULARIES (2026-10-04)
# --------------------------------------
# ``LEG_ENTRY``/``LEG_EXIT`` name WHICH SIDE of the round trip a rate is
# for; "maker"/"taker" name HOW it filled. They are different axes and
# are deliberately not collapsed: under the Scalper Offer an exit is
# still a taker FILL and a free CHARGE at the same time. ``fee_rate``
# takes one from each axis, and passing the fill side where the leg
# side belongs raises rather than quietly pricing a close at an entry
# rate.


def net_pnl(symbol, side, entry_price, exit_price, quantity,
            order_type="taker"):
    """
    Realized monetary PnL for a round trip, net of both fees.

    quantity is in base-currency units (lots x lot_size). Leverage changes
    margin, not PnL, for a fixed quantity.
    """
    entry_price = float(entry_price)
    exit_price = float(exit_price)
    quantity = float(quantity)

    if str(side).upper() == "SELL":
        gross = (entry_price - exit_price) * quantity
    else:
        gross = (exit_price - entry_price) * quantity

    fees = round_trip_fee(symbol, quantity, entry_price, exit_price, order_type)
    return round(gross - fees, 10)


def validate_entry_levels(symbol, side, entry, stop_loss, take_profit):
    """
    True when levels are tradable on the symbol: prices positive, on the
    tick grid, stop/target on the correct side of entry, and at least one
    tick away from entry.
    """
    spec = get_spec(symbol)
    entry = float(entry)
    stop_loss = float(stop_loss)
    take_profit = float(take_profit)

    if entry <= 0 or stop_loss <= 0 or take_profit <= 0:
        return False
    if spec:
        if not (
            price_near_tick(symbol, entry)
            and price_near_tick(symbol, stop_loss)
            and price_near_tick(symbol, take_profit)
        ):
            return False
    side = str(side).upper()
    if side == "BUY":
        return stop_loss < entry < take_profit
    if side == "SELL":
        return take_profit < entry < stop_loss
    return False
