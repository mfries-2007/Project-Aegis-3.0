"""AEGIS Session Trip-Cap Policy

Counts LIVE TRADES OPENED (not signals fired) per session and per symbol,
and blocks further opens when either:

    - the daily trip cap is hit (default 3 opens/day/symbol), or
    - the session stop-out limit is hit (default 2 stop-outs/session),
      which HALTS the session instead of letting it bleed.

This is the missing rail behind the 2026-10-06 XRP session: four Order
Block sells opened in ~8 minutes, all four stopped out, and nothing
counted the trips or the stops. 4cae5d5 added the per-symbol re-fire
cooldown to TradeManager (15 min after a stop); this module adds the
session-level trip and stop-out counting that the cooldown alone does not
provide (the cooldown blocks same-symbol re-entry for 15 min, but a NEW
symbol, or the same symbol after 15 min, would still be unbounded without
a trip cap).

Design notes
------------

- Counts OPENS, not signals. A signal that is filtered or WAITed does not
  count. Only a trade that reaches TradeManager.open_trade counts.
- Per-symbol trip cap (3/day/symbol) is the primary rail: it is the one
  that would have blocked the 4th XRP Order Block on 2026-10-06 even if
  the cooldown had expired.
- Session stop-out limit (2 stop-outs/session, across all symbols) is the
  HALTING rail: after 2 stops in a session, the session is halted and no
  further opens are allowed until the session is reset. This is the rail
  that says "a bad session stops instead of bleeding".
- Daily reset: the trip counter resets at the daily loss-limit boundary
  (DrawdownController's daily_start_balance) OR on explicit reset. The
  stop-out counter resets on explicit reset only (a session stop-out
  should require an explicit operator reset, not silently auto-reset).
- This module is AGNOSTIC of the book-keeping mechanism: it does not know
  how opens/stops are recorded. It only counts what it is told. The
  caller (analysis_service / TradeManager seam) is responsible for
  incrementing the counters when a trade opens or a stop closes.

Defaults
---------
MAX_TRIPS_PER_SYMBOL_PER_DAY   = 3     # opens per symbol per day
MAX_SESSION_STOP_OUTS         = 2     # stop-outs per session (halts)

These defaults are the DEMO operator's policy for a small-account demo
path. They are inspectable and overridable per symbol via the config in
this module. They are NOT measured edge parameters; they are session
discipline knobs.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Default session trip-cap policy (demo operator default for XRP path).
# ---------------------------------------------------------------------------

# Maximum live trades opened per symbol per day. After this many opens of
# the same symbol in a session day, that symbol is capped for the rest of
# the day (regardless of cooldown expiry).
MAX_TRIPS_PER_SYMBOL_PER_DAY: int = 3

# Maximum stop-outs across ALL symbols in a session before the session is
# HALTED. After this many stops, no further opens are allowed until the
# session is reset.
MAX_SESSION_STOP_OUTS: int = 2

# When True, hitting the session stop-out limit raises instead of returning
# a blocked result. Set False for the soft-block path (return BLOCKED) and
# True for the hard-halt path (raise SessionHalted). The demo path uses
# soft-block at the decision seam and hard-halt at the live-open seam.
RAISE_ON_SESSION_HALT: bool = False


class SessionHalted(Exception):
    """Raised when the session stop-out limit is hit and RAISE_ON_SESSION_HALT
    is True. The live-open seam can let this propagate to halt the session
    rather than opening another trade."""


class SessionTripCap:
    """Session trip-cap state and policy.

    Callers must explicitly record opens and stop-outs as they happen:

        policy = SessionTripCap()
        policy.record_open("XRPUSD")     # when a trade opens
        policy.record_stop_out()          # when a stop closes a trade

    and consult the policy before opening:

        if not policy.may_open("XRPUSD"):
            # blocked: daily trip cap or session stop-out
            ...

    The policy does NOT persist across process restarts by itself; the
    caller is responsible for re-hydrating the counters from the journal
    on restart if a cross-restart cap is desired. For the demo path, the
    live process is long-running, so in-memory counters are sufficient.
    """

    def __init__(
        self,
        *,
        max_trips_per_symbol_per_day: int = MAX_TRIPS_PER_SYMBOL_PER_DAY,
        max_session_stop_outs: int = MAX_SESSION_STOP_OUTS,
        raise_on_session_halt: bool = RAISE_ON_SESSION_HALT,
    ):
        self.max_trips_per_symbol_per_day = max_trips_per_symbol_per_day
        self.max_session_stop_outs = max_session_stop_outs
        self.raise_on_session_halt = raise_on_session_halt

        # symbol -> count of opens today (resettable per day)
        self._trip_counts: dict[str, int] = {}
        # total stop-outs this session (resettable only on explicit reset)
        self._stop_out_count: int = 0
        # symbol -> day stamp (ISO date) when the trip count was last reset
        self._trip_day: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def may_open(self, symbol: str) -> bool:
        """May the symbol open another trade today?

        Returns False when:
            - the symbol's daily trip cap is hit, OR
            - the session stop-out limit is hit (any symbol).
        """
        if self._stop_out_count >= self.max_session_stop_outs:
            return False
        return self._trip_counts.get(symbol.upper(), 0) < self.max_trips_per_symbol_per_day

    def is_halted(self) -> bool:
        """Is the session halted by the stop-out limit?"""
        return self._stop_out_count >= self.max_session_stop_outs

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def record_open(self, symbol: str) -> None:
        """Record that a live trade opened for the symbol.

        Increments the per-symbol trip count (and resets it to 1 if this
        is a new session day for the symbol).

        When RAISE_ON_SESSION_HALT is True and the session is halted by the
        stop-out limit, raises SessionHalted instead of recording the open.
        """
        if self.raise_on_session_halt and self.is_halted():
            raise SessionHalted(
                f"Session halted: {self._stop_out_count} stop-out(s) reached "
                f"the limit of {self.max_session_stop_outs}"
            )
        symbol = symbol.upper()
        today = self._today()
        prev_day = self._trip_day.get(symbol)
        if prev_day != today:
            self._trip_counts[symbol] = 1
            self._trip_day[symbol] = today
        else:
            self._trip_counts[symbol] = self._trip_counts.get(symbol, 0) + 1

    def record_stop_out(self) -> None:
        """Record that a trade stopped out this session.

        Increments the session-wide stop-out counter. When the counter
        reaches the limit, further may_open() calls return False (and,
        if RAISE_ON_SESSION_HALT, record_open raises SessionHalted).
        """
        self._stop_out_count += 1

    # ------------------------------------------------------------------
    # Reset
    # ------------------------------------------------------------------

    def reset_trip_count(self, symbol: str) -> None:
        """Reset the per-symbol trip count (e.g. on daily boundary)."""
        symbol = symbol.upper()
        self._trip_counts[symbol] = 0
        self._trip_day[symbol] = self._today()

    def reset_stop_out_count(self) -> None:
        """Reset the session stop-out counter (operator reset after a halt)."""
        self._stop_out_count = 0

    def reset(self) -> None:
        """Full session reset — zeroes both counters."""
        self._trip_counts.clear()
        self._trip_day.clear()
        self._stop_out_count = 0

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def snapshot(self) -> dict:
        """Current counters for reporting / journaling."""
        return {
            "trips_per_symbol": dict(self._trip_counts),
            "trip_day_per_symbol": dict(self._trip_day),
            "stop_out_count": self._stop_out_count,
            "max_trips_per_symbol_per_day": self.max_trips_per_symbol_per_day,
            "max_session_stop_outs": self.max_session_stop_outs,
            "halted": self.is_halted(),
        }

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _today() -> str:
        """ISO date stamp for the current UTC day."""
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).date().isoformat()
