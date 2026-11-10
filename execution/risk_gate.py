"""
Risk gate for the execution layer (Step 6 of the readiness doc).

Bridges the risk engine (Step 5) into the order path: every order is
gated before send, fail-closed — any input problem (bad symbol, bad
levels, missing balance, missing state) blocks the order rather than
defaulting to allow. Still disconnected from strategies until the user
arms the layer; the import-hygiene test keeps that true.

State ownership: this module owns NOTHING persistent. The caller (app
session, future execution service) supplies the account state and
records realized outcomes through the provider's updater methods.
"""

from dataclasses import dataclass, field
from typing import Callable, Optional

from risk.risk_engine import (
    AccountState,
    RiskLimits,
    RiskViolation,
    calculate_position_size,
    enforce_risk_limits,
)


class RiskGateBlocked(RuntimeError):
    """Raised when an order fails the risk gate (fail-closed)."""


@dataclass(frozen=True)
class OrderRiskRequest:
    """What the risk gate needs to know about one proposed order."""

    symbol: str
    side: str  # "BUY"/"SELL" (informational; sizing is side-agnostic)
    entry: float
    stop_loss: float
    lots: Optional[int] = None  # requested size, validated against risk max
    leverage: float = 1.0
    risk_per_trade_pct: float = 0.01  # default 1%, inside the 2% cap
    # Reduce-only closes shrink exposure — they cannot open risk. The
    # 2026-09-28 canary rehearsal found a real deadlock: the $15 demo
    # balance fails sizing for ANY 1-lot BTCUSD bracket, so a position
    # opened earlier (before a balance drop / different geometry) could
    # never be closed through the gate. Reduce-only orders skip sizing
    # entirely but keep every other limit.
    reduce_only: bool = False


@dataclass
class AccountStateProvider:
    """
    Mutable account state the caller keeps current between orders.

    Single exchange-truth fallback: build from a balance callable.
    Finer control: update via record_win/record_loss/record_equity and
    replace open_positions as positions open and close.
    """

    balance: float
    peak_equity: float
    daily_start_equity: float
    current_equity: float
    consecutive_losses: int = 0
    open_positions: list = field(default_factory=list)

    def to_account_state(self) -> AccountState:
        return AccountState(
            balance=self.balance,
            peak_equity=self.peak_equity,
            daily_start_equity=self.daily_start_equity,
            current_equity=self.current_equity,
            consecutive_losses=self.consecutive_losses,
            open_positions=list(self.open_positions),
        )

    def record_win(self):
        self.consecutive_losses = 0
        self._persist()

    def record_loss(self):
        self.consecutive_losses += 1
        self._persist()

    def record_equity(self, equity: float):
        self.current_equity = float(equity)
        self.peak_equity = max(self.peak_equity, self.current_equity)
        self._persist()

    def _persist(self, path=None):
        """Write the anchors so a restart cannot reset them.

        Best-effort: losing the file must never stop a trade, so a
        failure is logged and swallowed. The consequence of losing it
        is documented rather than silent -- the next boot falls back to
        the balance-anchored behaviour this replaced.
        """
        try:
            from execution.risk_state_store import record

            return record(self, path=path)
        except Exception:  # noqa: BLE001 - persistence never blocks trading
            return False

    def set_open_positions(self, positions: list):
        self.open_positions = list(positions)


def build_state_from_balance(balance_fn: Callable[[], float]) -> AccountState:
    """
    Exchange-truth state: wallet balance is the anchor; peak and daily
    anchors start at the current balance (fresh session), streak at 0.
    """
    try:
        balance = float(balance_fn())
    except Exception as error:  # noqa: BLE001 - fail-closed
        raise RiskGateBlocked(f"could not read account balance: {error}") from error
    if balance <= 0:
        raise RiskGateBlocked(
            f"wallet balance must be positive to arm the risk gate, got {balance}"
        )
    # Restore the day's anchors rather than re-basing them on the live
    # balance. Anchoring at `balance` is right for a first boot and wrong
    # for every boot after one: it re-based the daily drawdown limit on
    # whatever the balance happened to be, so a restart mid-session made
    # a 5%-down system look flat and let it trade. See
    # execution/risk_state_store.py.
    from execution.risk_state_store import restore

    peak, daily_start, losses = restore(balance)
    return AccountState(
        balance=balance,
        peak_equity=peak,
        daily_start_equity=daily_start,
        current_equity=balance,
        consecutive_losses=losses,
        open_positions=[],
    )


class RiskGate:
    """Per-session gate: limits + current account state, fail-closed."""

    def __init__(self, limits=None, state=None,
                 unverified_exposure_reason=None):
        self.limits = limits or RiskLimits()
        self.state = state
        self._position_source = None
        # False until a source has actually answered. "No data yet" and
        # "the account is flat" are different states, and the gate used
        # to conflate them: a source that could not read the venue left
        # open_positions == [] looking exactly like a flat account.
        self._positions_verified = False
        # Escape hatch for OFFLINE callers only -- backtests, replay,
        # unit tests that isolate sizing math from exposure. It requires a
        # reason string, so the choice is greppable and cannot be reached
        # by passing a bare flag. Never set this on a venue path: it is
        # exactly the state in which the aggregate caps cannot fire.
        self.unverified_exposure_reason = unverified_exposure_reason

    def load_state_from_balance(self, balance_fn: Callable[[], float]):
        self.state = build_state_from_balance(balance_fn)
        return self.state

    def attach_position_source(self, source):
        """Register the callable that reports live open positions.

        THE POINT. `load_state_from_balance` builds its state with
        `open_positions=[]`, and nothing in production ever filled that
        list -- `live_state.refresh_state` populates a separate
        AccountStateProvider that the gate never reads. Three gates
        read this list: max_notional, max_open_positions and
        correlation_exposure. With it permanently empty, all three
        passed on an empty account no matter what the venue held:
        measured, a $2,200 aggregate was accepted against a $250 cap.

        `source` must return position dicts shaped
        {"symbol", "side", "quantity", "notional"}. Returning None or
        raising leaves the last known list in place, so a transient
        exchange read cannot silently reopen the cap.
        """
        self._position_source = source
        # `_positions_verified` is deliberately NOT reset here. It means
        # "this gate has a known book", not "this exact callable has
        # answered": a transient failure after a successful read keeps
        # the last known list AND keeps the caps binding, which is the
        # documented fail-closed behaviour. Only a gate that has never
        # read successfully is treated as blind.
        return self

    def refresh_positions(self):
        """Pull live positions into the gate's state. Never raises.

        Returns True when positions were refreshed, False when the
        source was unavailable -- so a caller can log a gate that is
        running on stale exposure rather than pretending otherwise.
        """
        source = getattr(self, "_position_source", None)
        if source is None or self.state is None:
            return False
        try:
            positions = source()
        except Exception:  # noqa: BLE001 - a bad read must not arm trading
            return False
        if positions is None:
            # "No data" is NOT "no positions". Treating it as a flat
            # account would reopen the very cap this method exists to
            # hold, so the last known list stands.
            return False
        try:
            self.state.open_positions = list(positions)
        except TypeError:
            return False
        self._positions_verified = True
        return True

    def verify_exposure(self):
        """Read the venue once and REFUSE to proceed if it cannot be read.

        The order path already refreshes per order, but a failed refresh
        only left the last known list in place -- and on a fresh gate that
        list is empty, which looks like a flat account. Measured
        2026-10-16: the reader was calling an endpoint the venue refuses,
        so every refresh failed and the aggregate caps passed against an
        account holding three legs. Call this at arm time: an armed gate
        that cannot see the venue is not armed, it is guessing.

        Returns the verified positions. Raises RiskGateBlocked unless an
        offline caller declared `unverified_exposure_reason`, which stays
        the one documented escape hatch.
        """
        if self._position_source is None:
            if self.unverified_exposure_reason:
                return list(getattr(self.state, "open_positions", []) or [])
            raise RiskGateBlocked(
                "cannot verify exposure: no position source attached"
            )
        if not self.refresh_positions():
            if self.unverified_exposure_reason:
                return list(getattr(self.state, "open_positions", []) or [])
            raise RiskGateBlocked(
                "cannot verify exposure: the position source could not "
                "read the venue, so open positions are unknown. Refusing "
                "to arm rather than trade against an assumed flat book."
            )
        return list(self.state.open_positions)

    def require_state(self) -> AccountState:
        if self.state is None:
            raise RiskGateBlocked(
                "risk gate has no account state; call load_state_from_"
                "balance() before attempting orders"
            )
        return self.state

    def check_order(self, request: OrderRiskRequest) -> dict:
        """
        Gate one order. Returns the risk-based sizing dict (lots,
        quantity, notional, risk_amount). Raises RiskGateBlocked on
        any violation — the order must not be sent.
        """
        symbol = str(request.symbol or "").strip().upper()
        if not symbol:
            raise RiskGateBlocked("order symbol missing")
        # THE REAL-MONEY UNIVERSE (operator decision, 2026-10-14): initial
        # live farming is XRPUSD + DOGEUSD. Demo and paper keep the full
        # symbol list so the other four keep accruing evidence; real orders
        # do not.
        #
        # Keyed off the live gate rather than a caller-supplied flag, so a
        # new order path cannot forget it: while LIVE_ALLOWED is False this
        # cannot fire, and the moment live opens it fires on every real
        # order. Reduce-only is EXEMPT for the same reason it is exempt
        # below -- refusing a close would strand a position on a symbol that
        # was authorised when it was opened.
        from config.exec_policy import (
            LIVE_ALLOWED,
            LIVE_MAX_OPEN_LOTS,
            LIVE_SYMBOL_ALLOWLIST,
            live_symbol_allowed,
            requested_env,
        )

        live_opening = (
            LIVE_ALLOWED
            and requested_env() == "live"
            and not request.reduce_only
        )
        if live_opening and request.lots is not None:
            try:
                requested_live_lots = int(request.lots)
            except (TypeError, ValueError) as error:
                raise RiskGateBlocked(
                    f"invalid requested lot count: {request.lots!r}"
                ) from error
            if requested_live_lots > LIVE_MAX_OPEN_LOTS:
                raise RiskGateBlocked(
                    f"live opening orders are limited to "
                    f"{LIVE_MAX_OPEN_LOTS} lot(s); requested "
                    f"{requested_live_lots}"
                )
        if live_opening and not live_symbol_allowed(symbol):
            raise RiskGateBlocked(
                f"{symbol} is not in the live symbol allowlist "
                f"({', '.join(LIVE_SYMBOL_ALLOWLIST)}): real orders are "
                "limited to those two, demo and paper are not."
            )
        # Refresh BEFORE sizing, so the aggregate gates see what the
        # venue actually holds rather than what it held at boot.
        self.refresh_positions()
        entry = float(request.entry or 0)
        stop = float(request.stop_loss or 0)
        if entry <= 0:
            raise RiskGateBlocked(f"invalid entry for risk sizing: {entry}")

        # --- Venue drift checks (tick size, lot size, min notional) ---
        from config.instruments import get_spec, lot_size, tick_size, price_near_tick
        spec = get_spec(symbol)
        if not spec:
            raise RiskGateBlocked(f"unknown symbol {symbol}: cannot validate venue drift")

        # Tick size validation: entry and stop must be on the tick grid
        entry = float(request.entry or 0)
        stop = float(request.stop_loss or 0)
        if spec and not price_near_tick(symbol, entry):
            raise RiskGateBlocked(
                f"entry price not on tick grid for {symbol}: entry={entry}\n"
                f"  tick_size={spec.tick_size}\n"
            )
        if spec and not price_near_tick(symbol, stop):
            raise RiskGateBlocked(
                f"stop price not on tick grid for {symbol}: stop={stop}\n"
                f"  tick_size={spec.tick_size}\n"
            )

        # Lot size validation: requested lots must be positive whole number
        requested_lots = request.lots
        if requested_lots is not None and int(requested_lots) < 1:
            raise RiskGateBlocked(
                f"requested lots must be >= 1, got {requested_lots}\n"
            )

        # Min notional validation: ensure order notional meets minimum lot-based notional
        if spec:
            min_lot_notional = spec.lot_size * entry  # minimum notional for 1 lot
            if request.reduce_only:
                # For reduce-only, notional reflects what's being closed; already validated elsewhere
                pass
            else:
                order_notional = (int(requested_lots) if requested_lots else 1) * spec.lot_size * entry
                if order_notional < min_lot_notional:
                    raise RiskGateBlocked(
                        f"order notional {order_notional:.4f} below minimum lot-based notional {min_lot_notional:.4f} for {symbol}\n"
                        f"  lot_size={spec.lot_size}, tick_size={spec.tick_size}\n"
                    )

        state = self.require_state()
        # Fail closed on an OPENING order with no position source. Placed
        # AFTER require_state so a missing account state keeps reporting
        # as the more fundamental fault it is.
        #
        # The aggregate caps read open_positions; with no source that list
        # is empty forever, so max_notional / max_open_positions /
        # correlation_exposure would pass on an account the gate believes
        # is flat. Measured before this guard: $200 open plus $200 more
        # was accepted against a $250 cap.
        #
        # Reduce-only is EXEMPT on purpose. A close shrinks exposure and
        # cannot open risk, so refusing it would strand a position
        # precisely when the system is least able to reduce it.
        if not request.reduce_only and not self.unverified_exposure_reason:
            if self._position_source is None:
                raise RiskGateBlocked(
                    "no position source attached: the aggregate caps "
                    "(max_notional, max_open_positions, "
                    "correlation_exposure) would read an account this gate "
                    "believes is flat. Call attach_position_source(...) "
                    "before arming, or pass unverified_exposure_reason for "
                    "an offline caller only."
                )
            # A source that RAISED or answered None is not a flat account.
            # This is the state that let three real legs sit behind an
            # empty list; the refresh above has just failed, so the book
            # is unknown and an opening order has to be refused.
            if not self._positions_verified:
                raise RiskGateBlocked(
                    "position source could not read the venue, so open "
                    "positions are unknown; refusing an OPENING order. A "
                    "reduce-only close is still allowed."
                )
        if request.reduce_only:
            # Exposure-shrinking: no new risk, sizing is meaningless.
            # Notional reflects the lots actually being closed.
            #
            # reduce_only=True also exempts the growth caps the candidate
            # is otherwise measured against. They read the CURRENT book,
            # so on an account already over a cap they refuse the very
            # order that reduces it: measured 2026-10-16, the demo
            # account's three stale legs against max_open_positions=1
            # were refused on every close. The halt guards are
            # deliberately NOT exempt -- see risk.enforce_risk_limits.
            from config.instruments import get_spec

            lots = int(request.lots or 1)
            lot_size = float(get_spec(symbol).lot_size)
            close_notional = lots * lot_size * entry
            try:
                enforce_risk_limits(
                    {
                        "symbol": symbol,
                        "risk_per_trade_pct": 0.0,
                        "leverage": float(request.leverage or 1.0),
                        "notional": close_notional,
                    },
                    state,
                    self.limits,
                    reduce_only=True,
                )
            except RiskViolation as error:
                raise RiskGateBlocked(str(error)) from error
            return {
                "symbol": symbol,
                "lots": lots,
                "quantity": lots * lot_size,
                "risk_amount": 0.0,
                "stop_distance": abs(entry - stop) if stop else 0.0,
                "notional": close_notional,
                "lot_size": lot_size,
                "reduce_only": True,
            }
        if stop <= 0 or entry == stop:
            raise RiskGateBlocked(
                f"invalid entry/stop for risk sizing: entry={entry} stop={stop}"
            )

        try:
            size = calculate_position_size(
                state.balance,
                float(request.risk_per_trade_pct or 0.01),
                entry,
                stop,
                symbol,
            )
        except RiskViolation as error:
            # Demo-rehearsal floor (2026-10-02): the testnet wallet's
            # real balance (~$10) can never fund one lot of a BTC/ETH
            # bracket at 1% risk ($0.10 budget vs $0.30-0.50 per-lot
            # risk), so the autopilot rehearsal was refused 93 times in
            # a row and never traded. On TESTNET ONLY (the demo service
            # sets min_risk_fraction; live never does), a 0-lot sizing
            # falls back to the requested 1 lot PROVIDED the one-lot
            # risk is survivable (<= fraction of balance AND <= the
            # whole balance). Live keeps pure risk sizing, fail-closed.
            from config.instruments import get_spec

            fallback_fraction = getattr(self, "min_risk_fraction", None)
            one_lot = float(get_spec(symbol).lot_size)
            one_lot_risk = one_lot * abs(entry - stop)
            if (
                fallback_fraction is not None
                and "cannot fund one lot" in str(error)
                and int(request.lots or 1) >= 1
                and state.balance > 0
                and one_lot_risk <= state.balance
                and one_lot_risk / state.balance <= float(fallback_fraction)
            ):
                size = {
                    "symbol": symbol,
                    "lots": 1,
                    "quantity": one_lot,
                    "risk_amount": one_lot_risk,
                    "stop_distance": abs(entry - stop),
                    "notional": one_lot * entry,
                    "lot_size": one_lot,
                    "demo_min_lot_fallback": True,
                }
            else:
                raise RiskGateBlocked(f"sizing refused: {error}") from error

        requested_lots = request.lots
        if requested_lots is not None:
            if int(requested_lots) > size["lots"]:
                raise RiskGateBlocked(
                    f"requested {requested_lots} lots exceeds risk-based "
                    f"maximum {size['lots']} lots"
                )
            # Gate the order we are actually sending, not the risk max.
            order_notional = int(requested_lots) * size["lot_size"] * entry
        else:
            order_notional = size["notional"]

        candidate = {
            "symbol": symbol,
            "risk_per_trade_pct": float(request.risk_per_trade_pct or 0.01),
            "leverage": float(request.leverage or 1.0),
            "notional": order_notional,
        }
        try:
            enforce_risk_limits(candidate, state, self.limits)
        except RiskViolation as error:
            raise RiskGateBlocked(str(error)) from error

        return size
