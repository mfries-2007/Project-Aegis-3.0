"""The sanctioned scope for opening a REAL position.

AMENDED 2026-10-27 on the operator's Go/No-Go sign-off
(docs/GO_LIVE_2026_10_31.md criterion 5, answer 5d): the micro-pilot
scope is the THREE FROZEN SWING cells, each exactly as it was frozen and
validated -- DOGEUSD|SWING "Order Block", ETHUSD|SWING "ADX Pullback",
XRPUSD|SWING "Order Block". The earlier §J scope (DOGEUSD and ETHUSD in
both SCALP and SWING, Order Block) is unchanged beneath it. Every
permitted order still requires its own typed confirmation.

WHY THIS EXISTS
---------------
`OrderManager._require_live_opening_disabled()` refuses every live
opening order. This module preserves the operator-approved scope: the
§J pair, plus -- since 2026-10-27 -- the three frozen SWING cells. A
frozen cell is matched EXACTLY (symbol, mode, and the strategy name its
own holdout ran under), so widening one cell can never widen another.
Every permitted order still requires its own **per-order** human
confirmation.

This module is the narrow door, not a removal of the wall:

  * every symbol here is still INTERSECTED with the live allowlist, so
    neither list alone can widen the other;
  * only the listed cells are permitted -- momentum, FVG, Donchian and
    every other strategy stay outside the live strategy scope;
  * XRPUSD is permitted in SWING ONLY, and only through its frozen cell;
  * the confirmation is a phrase derived from THIS order's own numbers
    (symbol, side, lots, entry, stop, target). A phrase copied from a
    previous ticket does not match a different one, which is what makes
    it per-order rather than per-process.

A wrong symbol, mode, strategy, or phrase raises. There is no flag that
turns it off.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


def price_precision(symbol):
    """Decimal places needed to display one venue tick exactly."""
    from config.instruments import get_spec

    exponent = Decimal(str(get_spec(symbol).tick_size)).normalize().as_tuple().exponent
    return max(0, -exponent)

from config.exec_policy import LIVE_SYMBOL_ALLOWLIST

# THE §J PAIR -- unchanged since 2026-10-19/20. Kept here as an explicit
# intersection with the live allowlist rather than as a second copy of the
# universe: editing LIVE_SYMBOL_ALLOWLIST alone must not open a live cell,
# and editing this alone must not either. The intersection with
# LIVE_SYMBOL_ALLOWLIST still applies, so this list alone can never
# authorise a symbol the allowlist refuses.
LIVE_OPENING_SYMBOLS = ("DOGEUSD", "ETHUSD")
LIVE_OPENING_MODES = ("SCALP", "SWING")
# Matched case-insensitively as a substring of the strategy's own name
# ("Order Block", "XRP Order Block").
LIVE_OPENING_STRATEGY_MARKERS = ("order block",)

# THE THREE FROZEN SWING CELLS -- operator sign-off 5d, 2026-10-27
# (docs/GO_LIVE_2026_10_31.md). Each entry is one cell EXACTLY as it was
# frozen and holdout-tested: (symbol, trade mode, strategy marker). The
# marker matches case-insensitively as a substring of the strategy name
# the cell's own holdout ran under, so "XRP Order Block" satisfies
# "order block" while "ETH ADX Pullback" needs its own marker and cannot
# be reached through the §J pair. XRP is SWING-only: its SCALP cell was
# never frozen and stays refused. Still intersected with the allowlist.
FROZEN_SWING_CELLS = (
    ("DOGEUSD", "SWING", "order block"),
    ("ETHUSD", "SWING", "adx pullback"),
    ("XRPUSD", "SWING", "order block"),
)

CONFIRM_PREFIX = "CONFIRM"


class LiveScopeRefused(RuntimeError):
    """The order is outside the amended live-opening scope."""


def _symbols() -> tuple[str, ...]:
    """The §J symbols that are both allowlisted and in the amended scope."""
    allowed = {str(s).strip().upper() for s in LIVE_SYMBOL_ALLOWLIST}
    return tuple(
        s for s in LIVE_OPENING_SYMBOLS if s.upper() in allowed
    )


def _frozen_cells() -> tuple[tuple[str, str, str], ...]:
    """The frozen micro-pilot cells whose symbol is still allowlisted."""
    allowed = {str(s).strip().upper() for s in LIVE_SYMBOL_ALLOWLIST}
    return tuple(
        cell for cell in FROZEN_SWING_CELLS if cell[0] in allowed
    )


def _permitted() -> tuple[str, ...]:
    """Every cell this scope can authorise -- named in every refusal."""
    cells = [
        f"{s}|{mode}|{marker}"
        for s in _symbols()
        for mode in LIVE_OPENING_MODES
        for marker in LIVE_OPENING_STRATEGY_MARKERS
    ]
    cells += [
        f"{s}|{mode}|{marker}" for s, mode, marker in _frozen_cells()
    ]
    return tuple(cells)


def scope_permits(symbol, trade_mode, strategy) -> tuple[bool, str]:
    """Whether (symbol, mode, strategy) is inside the sanctioned cell."""
    sym = str(symbol or "").strip().upper()
    mode = str(trade_mode or "").strip().upper()
    name = str(strategy or "").strip().lower()

    # 1. the §J pair: DOGE/ETH, both modes, Order Block (2026-10-19/20).
    if (
        sym in _symbols()
        and mode in LIVE_OPENING_MODES
        and any(marker in name for marker in LIVE_OPENING_STRATEGY_MARKERS)
    ):
        return True, ""

    # 2. a frozen micro-pilot cell (2026-10-27), matched EXACTLY:
    #    symbol, mode and strategy marker all have to line up, so
    #    admitting one cell can never admit a neighbour.
    for cell_symbol, cell_mode, cell_marker in _frozen_cells():
        if sym == cell_symbol and mode == cell_mode and cell_marker in name:
            return True, ""

    # Refused. One message shape that always names the scope it fell
    # outside of, so a caller can never mistake a refusal for a transient
    # condition: it lists the cells that ARE permitted, not a hint.
    return False, (
        f"{sym or '<empty>'}|{mode or '<empty>'}|"
        f"{strategy or '<empty>'!r} is outside the approved live-opening "
        f"scope; permitted cells are {_permitted()}"
    )


def ticket_phrase(symbol, side, lots, entry, stop_loss, take_profit) -> str:
    """The exact phrase the operator must type for THIS order.

    Prices are formatted at the precision the ticket is displayed at, so
    the phrase is reproducible by a human reading the ticket rather than
    only by a program holding the floats.
    """
    sym = str(symbol or "").strip().upper()
    direction = str(side or "").strip().upper()
    places = price_precision(sym)
    price_format = f"{{:.{places}f}}"
    return (
        f"{CONFIRM_PREFIX} {sym} {direction} {int(lots)}L "
        f"@{price_format.format(float(entry))} "
        f"SL{price_format.format(float(stop_loss))} "
        f"TP{price_format.format(float(take_profit))}"
    )


@dataclass(frozen=True)
class LiveOpeningAuthorization:
    """One order's authorisation. Constructed only after the human types."""

    symbol: str
    trade_mode: str
    strategy: str
    confirmation: str
    take_profit: float

    def enforce(self, symbol, side, lots, entry, stop_loss) -> None:
        """Raise unless this authorisation covers exactly this order."""
        ok, why = scope_permits(self.symbol, self.trade_mode, self.strategy)
        if not ok:
            raise LiveScopeRefused(why)
        if str(symbol).strip().upper() != str(self.symbol).strip().upper():
            raise LiveScopeRefused(
                f"authorisation is for {self.symbol}, order is {symbol}"
            )
        expected = ticket_phrase(
            self.symbol, side, lots, entry, stop_loss,
            self.take_profit,
        )
        if self.confirmation.strip() != expected:
            raise LiveScopeRefused(
                "operator confirmation does not match this order's "
                "ticket; a phrase from another order is refused"
            )
        # The phrase is rebuilt from the SAME inputs that were shown, so
        # a message that differs from the printed ticket is refused even
        # when it happens to contain the right words.

    @classmethod
    def from_ticket(
        cls,
        *,
        symbol,
        side,
        lots,
        entry,
        stop_loss,
        take_profit,
        trade_mode,
        strategy,
        confirmation,
    ):
        """Build an authorisation ONLY from the exact phrase shown.

        This is where the human gate actually bites: the phrase encodes
        this order's side, lots, entry, stop and target, so it cannot be
        reused for a different order and it cannot be guessed from the
        symbol alone.
        """
        ok, why = scope_permits(symbol, trade_mode, strategy)
        if not ok:
            raise LiveScopeRefused(why)
        expected = ticket_phrase(
            symbol, side, lots, entry, stop_loss, take_profit
        )
        if str(confirmation or "").strip() != expected:
            raise LiveScopeRefused(
                "confirmation must be typed exactly as printed:\n  "
                f"{expected}"
            )
        return cls(
            symbol=str(symbol).strip().upper(),
            trade_mode=str(trade_mode or "").strip().upper(),
            strategy=str(strategy or ""),
            confirmation=expected,
            take_profit=float(take_profit),
        )


__all__ = [
    "CONFIRM_PREFIX",
    "FROZEN_SWING_CELLS",
    "LIVE_OPENING_MODES",
    "LIVE_OPENING_STRATEGY_MARKERS",
    "LIVE_OPENING_SYMBOLS",
    "LiveOpeningAuthorization",
    "LiveScopeRefused",
    "scope_permits",
    "ticket_phrase",
]
