"""One-shot patcher for the Scalper Offer. Exact-match + assert count."""
import ast
import io
import sys

NL = chr(10)


def patch(path, pairs):
    with io.open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    for i, (old, new) in enumerate(pairs):
        n = src.count(old)
        if n != 1:
            raise SystemExit(
                "ANCHOR %d in %s matched %d times (need 1):\n%r"
                % (i, path, n, old[:160])
            )
        src = src.replace(old, new, 1)
    ast.parse(src, filename=path)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(src)
    print("OK", path)


# =====================================================================
# 1. config/instruments.py -- the offer is an ACCOUNT fee schedule.
# =====================================================================
OFFER_BLOCK = '''FEE_DISCOUNT_ENV = "AEGIS_FEE_DISCOUNT"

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
'''

patch("config/instruments.py", [
    ('FEE_DISCOUNT_ENV = "AEGIS_FEE_DISCOUNT"', OFFER_BLOCK.rstrip()),
    (
        '''def fee_rate(symbol, order_type="taker"):
    """
    Effective fee rate for the symbol and order type, INCLUSIVE of the
    18% GST the exchange charges on trading fees, MINUS any account
    fee-tier discount.

    Every call site multiplies notional x rate, so returning the
    GST-loaded, discount-adjusted rate here makes every fee/PnL path
    (paper, backtest, live mirrors) match the exchange's actual charge
    without any site remembering GST or the tier itself.
    """
    spec = get_spec(symbol)
    rate = spec.taker_fee_rate if spec else TAKER_FEE_RATE
    if str(order_type).lower() == "maker":
        rate = spec.maker_fee_rate if spec else MAKER_FEE_RATE
    return rate * FEE_GST_MULTIPLIER * (1.0 - fee_discount())''',
        '''def fee_rate(symbol, order_type="taker", leg=None):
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


def leg_fee_rate(symbol, leg, order_type="taker"):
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
    ),
    (
        '''def open_fee(symbol, quantity, price, order_type="taker"):
    """Fee for opening (or closing one side of) a position."""
    rate = fee_rate(symbol, order_type)
    return float(price) * float(quantity) * rate''',
        '''def open_fee(symbol, quantity, price, order_type="taker", leg=None):
    """Fee for one leg of a position.

    ``leg`` is ``LEG_ENTRY``/``LEG_EXIT``/None; see ``fee_rate``. This
    function historically priced both legs identically because both
    legs were both charged -- that is still exactly what it does when
    the offer is off.
    """
    rate = fee_rate(symbol, order_type, leg=leg)
    return float(price) * float(quantity) * rate''',
    ),
    (
        '''def round_trip_fee(symbol, quantity, entry_price, exit_price, order_type="taker"):
    """Entry + exit fee for one position round trip."""
    return (
        open_fee(symbol, quantity, entry_price, order_type)
        + open_fee(symbol, quantity, exit_price, order_type)
    )''',
        '''def round_trip_fee(symbol, quantity, entry_price, exit_price, order_type="taker"):
    """Entry + exit fee for one position round trip.

    The two legs are priced SEPARATELY because the Scalper Offer makes
    them different: the entry still pays and the exit does not. With the
    offer off this is the same sum it always was (each leg resolved at
    the same rate), so no historical figure moves.
    """
    return (
        open_fee(symbol, quantity, entry_price, order_type, leg=LEG_ENTRY)
        + open_fee(symbol, quantity, exit_price, order_type, leg=LEG_EXIT)
    )''',
    ),
])

# =====================================================================
# 2. backtesting/cost_model.py -- charge zero on the close.
# =====================================================================
patch("backtesting/cost_model.py", [
    (
        "from config.instruments import fee_rate",
        '''from config.instruments import (
    LEG_ENTRY,
    LEG_EXIT,
    fee_rate,
    scalper_offer_active,
    scalper_offer_source,
)''',
    ),
    (
        '''    def fee_rate_for(self, symbol, order_type):
        """GST-inclusive rate for a filled leg."""
        rate = fee_rate(symbol, order_type)
        if rate <= 0:
            raise CostModelError(
                f"no fee rate for {symbol!r} {order_type!r}"
            )
        return rate''',
        '''    def fee_rate_for(self, symbol, order_type, leg=None):
        """GST-inclusive, discount-aware rate for a filled leg.

        A rate of exactly 0.0 is only ever legal on the EXIT leg under
        the Scalper Offer. The original guard rejected any
        non-positive rate because a leg that cannot be priced is a leg
        whose cost is unknown, and an unknown cost silently modelled as
        free is the most flattering error this engine can make. That
        guard stays, with one named exception -- so a genuinely
        unpriced ENTRY still raises instead of trading for nothing.
        """
        rate = fee_rate(symbol, order_type, leg=leg)
        if rate <= 0:
            if leg == LEG_EXIT and scalper_offer_active():
                return 0.0
            raise CostModelError(
                f"no fee rate for {symbol!r} {order_type!r} "
                f"leg={leg!r}"
            )
        return rate''',
    ),
    (
        '''    def exit_fee_rate(self, symbol):
        return self.fee_rate_for(symbol, self.exit_fill())''',
        '''    def exit_fee_rate(self, symbol):
        """The closing leg's rate -- 0.0 when the offer applies.

        The exit still FILLS as a taker (it crosses the spread either
        way); the offer waives what it is charged, not how it fills.
        Conflating the two would be the same error as pricing an exit as
        a maker, one level up.
        """
        return self.fee_rate_for(
            symbol, self.exit_fill(), leg=LEG_EXIT
        )''',
    ),
    (
        '''        symbol = symbol or self.symbol
        block = {
            "entry_leg": self.entry_leg,
            "exit_leg": self.exit_leg,
            "maker_fill_probability": self.maker_fill_probability,
            "leg_type_source": "backtesting.cost_model",
            "fee_instrument_source": "config.instruments",
        }
        if symbol:
            block["entry_taker_rate"] = self.fee_rate_for(symbol, TAKER)
            block["entry_maker_rate"] = self.fee_rate_for(symbol, MAKER)
            block["exit_rate"] = self.exit_fee_rate(symbol)''',
        '''        symbol = symbol or self.symbol
        block = {
            "entry_leg": self.entry_leg,
            "exit_leg": self.exit_leg,
            "maker_fill_probability": self.maker_fill_probability,
            "leg_type_source": "backtesting.cost_model",
            "fee_instrument_source": "config.instruments",
            # The offer halves the round trip, so an export that does
            # not say whether it was active is unreadable: the same
            # pnl means two completely different things.
            "scalper_offer": scalper_offer_active(),
            "scalper_offer_source": scalper_offer_source(),
        }
        if symbol:
            block["entry_taker_rate"] = self.fee_rate_for(symbol, TAKER)
            block["entry_maker_rate"] = self.fee_rate_for(symbol, MAKER)
            block["exit_rate"] = self.exit_fee_rate(symbol)
            # What the close WOULD have cost without the offer, so the
            # saving this run actually banked is readable off the file.
            block["exit_rate_without_offer"] = self.fee_rate_for(
                symbol, self.exit_fill()
            )
            block["round_trip_rate"] = (
                block["expected_entry_rate"] + block["exit_rate"]
            )
            block["round_trip_rate_without_offer"] = (
                block["expected_entry_rate"]
                + block["exit_rate_without_offer"]
            )''',
    ),
    (
        '''    def label(self):
        """Short human label for logs and round manifests."""
        if self.entry_leg == TAKER:
            return "taker/taker"
        if self.entry_leg == MAKER:
            return "maker/taker"
        return f"rest@{self.maker_fill_probability:.2f}/taker"''',
        '''    def label(self):
        """Short human label for logs and round manifests.

        Suffixed with the offer when it applies, because
        "taker/taker" on a run whose exits were free is a label that
        actively misleads a person skimming a manifest.
        """
        if self.entry_leg == TAKER:
            label = "taker/taker"
        elif self.entry_leg == MAKER:
            label = "maker/taker"
        else:
            label = f"rest@{self.maker_fill_probability:.2f}/taker"
        if scalper_offer_active():
            label += "+offer"
        return label''',
    ),
])

# =====================================================================
# 3. decision/risk/fee_wall.py -- the floor halves.
# =====================================================================
patch("decision/risk/fee_wall.py", [
    (
        "from config.instruments import fee_rate",
        '''from config.instruments import (
    LEG_EXIT,
    LEG_FREE,
    fee_rate,
    leg_fee_rate,
    scalper_offer_active,
)''',
    ),
    (
        '''VALID_ENTRY_LEGS = (ENTRY_TAKER, ENTRY_MAKER, ENTRY_REST)''',
        '''VALID_ENTRY_LEGS = (ENTRY_TAKER, ENTRY_MAKER, ENTRY_REST)

# Exit-leg types. Same vocabulary discipline as the entry side, plus
# "free" -- the Scalper Offer's zero closing fee. An exit still FILLS as
# a taker under the offer (it crosses the spread either way); what
# changes is what it is charged, so "free" is a cost type, not a fill
# type, and is deliberately not an entry-leg name.
EXIT_TAKER = "taker"
EXIT_MAKER = "maker"
EXIT_FREE = "free"

VALID_EXIT_LEGS = (EXIT_TAKER, EXIT_MAKER, EXIT_FREE)''',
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
        '''