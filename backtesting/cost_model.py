"""Per-leg maker/taker cost model for the backtest engine.

Until 2026-10-02 the engine priced every fill at
``instrument_fee_rate(symbol, "taker")``. That is the correct
default — a stop and a target are both marketable, so an exit is a
taker fill — but it is an assumption about the ENTRY leg that was
never stated, never swept, and never recorded. Two round-7 findings
made it expensive to leave implicit:

1. Delta charges taker 0.05% / maker 0.02% before GST, so the entry
   leg is 60% cheaper as a maker fill. On the SOL/DOGE scalp ledgers
   that is 30% of all fees paid (see tools/maker_recost.py).

2. ``AEGIS_MAKER_ENTRY`` already exists in the live/paper path
   (decision/risk/maker_entry.py decides REST vs TAKE), so the
   backtest and the executor were pricing DIFFERENT fills for the
   SAME decision. That is the worst kind of disagreement: the
   backtest cannot falsify the live path because it never modelled it.

This module makes the assumption explicit and per-leg. A leg declares
its own :class:`CostModel`; the engine asks it for each leg's rate.
The default is taker/taker, which reproduces every historical export
byte-for-byte — proven by ``tests/test_cost_model.py`` and by the
eight-leg re-export.

FILL MODEL
----------
``maker_fill_probability`` is the share of entries that rest at the
level and actually fill. A rest that never fills is not a maker fill
AND not a taker fill — the trade does not exist. Charging the maker
rate to every entry would overstate the saving; charging the taker
rate would hide it. So the model has three leg types:

    "taker"   always fills at the taker rate
    "maker"   always fills at the maker rate (the p=1.0 bound)
    "rest"    rests; fills as maker with probability
              ``maker_fill_probability``, otherwise TAKES at the
              taker rate

``rest`` is the honest default for a post-only entry (Hummingbot's
policy: cancel-and-take-if-crossed, never watch the level leave).
The take-if-crossed branch is charged the taker rate because that is
literally the fill that happens.

DETERMINISM
-----------
Whether a given entry filled is drawn from a hash of the trade's
identity (symbol, mode, entry price, entry time), NOT from a shared
RNG. Same export -> same fill map on every replay, on every machine,
in every leg — a sweepable knob that changes results when the seed
drifts is not a knob, it is a coin flip. ``fee_rate_for`` and
``leg_uses_maker`` therefore need no state.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

from config.instruments import (
    LEG_ENTRY,
    LEG_EXIT,
    fee_rate,
    scalper_offer_active,
    scalper_offer_source,
)

# Leg types.
TAKER = "taker"
MAKER = "maker"
REST = "rest"

VALID_LEG_TYPES = (TAKER, MAKER, REST)

# Env var names (sweepable without editing code).
ENTRY_LEG_ENV = "AEGIS_BACKTEST_ENTRY_LEG"
FILL_PROBABILITY_ENV = "AEGIS_MAKER_FILL_PROBABILITY"
EXIT_LEG_ENV = "AEGIS_BACKTEST_EXIT_LEG"


class CostModelError(ValueError):
    """A cost model that cannot be priced (bad leg type, bad rate)."""


def _env_float(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        # A typo'd sweep value must not silently become 0.0 (which
        # would read as "never fills" and quietly flatter every leg).
        raise CostModelError(
            f"{name}={raw!r} is not a number"
        ) from None


def _env_leg(name, default):
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw not in VALID_LEG_TYPES:
        raise CostModelError(
            f"{name}={raw!r} must be one of {VALID_LEG_TYPES}"
        )
    return raw


def _unit_interval(text):
    """Map a string to a stable value in [0, 1) via SHA-256.

    Python's ``hash()`` is salted per process (PYTHONHASHSEED), so it
    cannot be used here: the same trade would classify differently in
    the backtest and in the export verification an hour later.
    """
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    # 8 bytes -> 64-bit int -> scale into [0, 1).
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def trade_identity(symbol, mode, entry_price, entry_time):
    """The stable string a fill decision is hashed from."""
    return f"{str(symbol).upper()}|{str(mode or '').upper()}|" \
           f"{float(entry_price):.8f}|{entry_time}"


@dataclass(frozen=True)
class CostModel:
    """Fee schedule for one backtest leg.

    Immutable: a run's cost model must not be mutable mid-leg, or a
    saved export's ``cost_model`` block would not describe the run
    that produced it.

    entry_leg / exit_leg : "taker" | "maker" | "rest"
    maker_fill_probability : share of "rest" entries that fill as maker.
        Only meaningful for entry_leg == "rest"; clamped to [0, 1].
    """

    entry_leg: str = TAKER
    exit_leg: str = TAKER
    maker_fill_probability: float = 0.0
    symbol: str = None
    mode: str = None
    _label: str = field(default="", compare=False, repr=False)

    def __post_init__(self):
        for name in ("entry_leg", "exit_leg"):
            value = str(getattr(self, name)).lower()
            if value not in VALID_LEG_TYPES:
                raise CostModelError(
                    f"{name}={value!r} must be one of {VALID_LEG_TYPES}"
                )
            object.__setattr__(self, name, value)
        probability = self.maker_fill_probability
        if not isinstance(probability, (int, float)):
            raise CostModelError(
                f"maker_fill_probability={probability!r} is not a number"
            )
        if not 0.0 <= float(probability) <= 1.0:
            raise CostModelError(
                f"maker_fill_probability={probability!r} must be in [0, 1]"
            )
        object.__setattr__(
            self, "maker_fill_probability", float(probability)
        )

    # ---------------------------------------------------------
    # Per-trade fill decisions
    # ---------------------------------------------------------

    def entry_fill(self, symbol, entry_price=None, entry_time=None,
                   mode=None):
        """Which side of the entry actually filled, for this trade.

        Returns "taker" or "maker". Deterministic on the trade's
        identity, so the fill map is reproducible.

        Only ``symbol`` is positional. (entry_price, entry_time, mode)
        are keyword-only on purpose: a swap of price and time would
        still produce a plausible-looking fill map, just priced on
        the wrong identity — the failure would be silent and would
        look like a real sweep result.
        """
        leg = self.entry_leg
        if leg == TAKER:
            return TAKER
        if leg == MAKER:
            return MAKER
        try:
            identity = trade_identity(
                symbol or self.symbol,
                mode or self.mode,
                entry_price,
                entry_time,
            )
        except (TypeError, ValueError):
            raise CostModelError(
                f"entry_fill needs a numeric entry_price and an "
                f"entry_time; got entry_price={entry_price!r} "
                f"entry_time={entry_time!r}"
            ) from None
        # rest: fill-as-maker with probability, else take-if-crossed.
        if _unit_interval(identity) < self.maker_fill_probability:
            return MAKER
        return TAKER

    def exit_fill(self):
        """Side the exit filled on. Exits are marketable by default."""
        return self.exit_leg

    # ---------------------------------------------------------
    # Rates (the engine's only fee surface)
    # ---------------------------------------------------------

    def fee_rate_for(self, symbol, order_type, leg=None):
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
        return rate

    def entry_fee_rate(self, symbol, entry_price=None, entry_time=None,
                       mode=None):
        """The rate THIS trade's entry leg pays."""
        return self.fee_rate_for(
            symbol,
            self.entry_fill(
                symbol,
                entry_price=entry_price,
                entry_time=entry_time,
                mode=mode,
            ),
        )

    def exit_fee_rate(self, symbol):
        """The closing leg's rate -- 0.0 when the offer applies.

        The exit still FILLS as a taker (it crosses the spread either
        way); the offer waives what it is charged, not how it fills.
        Conflating the two would be the same error as pricing an exit as
        a maker, one level up.
        """
        return self.fee_rate_for(
            symbol, self.exit_fill(), leg=LEG_EXIT
        )

    def entry_fee(self, symbol, price, quantity, entry_time, mode=None):
        return (
            float(price)
            * float(quantity)
            * self.entry_fee_rate(
                symbol,
                entry_price=price,
                entry_time=entry_time,
                mode=mode,
            )
        )

    def exit_fee(self, symbol, price, quantity):
        return (
            float(price) * float(quantity) * self.exit_fee_rate(symbol)
        )

    def leg_uses_maker(self):
        """True when any entry can fill as maker at the current p."""
        if self.entry_leg == MAKER:
            return True
        return (
            self.entry_leg == REST
            and self.maker_fill_probability > 0.0
        )

    # ---------------------------------------------------------
    # Reporting
    # ---------------------------------------------------------

    def describe(self, symbol=None):
        """The block written into the export + experiment registry.

        Recording the ASSUMPTION is the point: a reader of a saved
        export must be able to tell whether the entry leg was priced
        as taker, as maker, or as a probabilistic rest.
        """
        symbol = symbol or self.symbol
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
            # Expected blended entry rate at this fill probability —
            # what the leg pays on average, for a quick read.
            taker = block["entry_taker_rate"]
            maker = block["entry_maker_rate"]
            block["expected_entry_rate"] = (
                taker - self.maker_fill_probability * (taker - maker)
                if self.entry_leg == REST
                else (maker if self.entry_leg == MAKER else taker)
            )
            # Round trips, WITH and WITHOUT the offer, so a reader can
            # price either world from one file. Computed last: both
            # depend on ``expected_entry_rate`` above.
            block["round_trip_rate"] = (
                block["expected_entry_rate"] + block["exit_rate"]
            )
            block["round_trip_rate_without_offer"] = (
                block["expected_entry_rate"]
                + block["exit_rate_without_offer"]
            )
        return block

    def label(self):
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
        return label


def cost_model_for_leg(symbol=None, mode=None, **overrides):
    """Build the cost model for one leg.

    Precedence: explicit kwargs > environment > taker/taker default.
    The default is deliberately the historical behaviour — a launcher
    that passes nothing gets byte-identical exports.
    """
    values = {
        "entry_leg": _env_leg(ENTRY_LEG_ENV, TAKER),
        "exit_leg": _env_leg(EXIT_LEG_ENV, TAKER),
        "maker_fill_probability": _env_float(FILL_PROBABILITY_ENV, 0.0),
    }
    values.update({k: v for k, v in overrides.items() if v is not None})
    values.setdefault("symbol", symbol)
    values.setdefault("mode", mode)
    return CostModel(**values)


def taker_taker(symbol=None, mode=None):
    """The historical cost model, named. Used by the no-op proof."""
    return CostModel(
        entry_leg=TAKER,
        exit_leg=TAKER,
        maker_fill_probability=0.0,
        symbol=symbol,
        mode=mode,
    )


def maker_entry(symbol=None, mode=None, fill_probability=1.0):
    """Every entry rests and fills as maker (the optimistic bound)."""
    return CostModel(
        entry_leg=REST,
        exit_leg=TAKER,
        maker_fill_probability=fill_probability,
        symbol=symbol,
        mode=mode,
    )


def sweep_fill_probabilities(symbol=None, mode=None,
                             probabilities=(0.0, 0.25, 0.5, 0.75, 1.0)):
    """Cost models across a maker-fill sweep, for tools to iterate."""
    return [
        maker_entry(symbol, mode, p) for p in probabilities
    ]
