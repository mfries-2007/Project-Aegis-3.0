"""
Demo-account automation (Phases.md Step A+ / Phase 12 rehearsal).

Routes execution-ready strategy decisions into REAL demo-account
orders on Delta's testnet: risk-gated market entry (1 lot), then the
confirmed bracket attach (TP/SL onto the open position). Virtual
funds only — the environment layer hard-refuses live regardless.

Safety model, in order:
- The user must set AEGIS_EXEC_ARMED=1 AND toggle DEMO: ON in the UI.
  Both are required every time; nothing auto-reenables.
- The kill-switch file blocks everything instantly.
- The risk gate (sizing + drawdown/streak/correlation/notional) runs
  on every order before send — fail-closed.
- A product with an untracked open position is never traded (the
  service manages only positions it opened itself this session).
- Max trades per session cap; every attempt/fill lands in the
  hash-chained execution event journal.
"""

import json
import os
import threading
from datetime import datetime, timezone


def exit_side_of(side):
    """The side that closes a position opened on `side`."""
    return "SELL" if str(side).upper() == "BUY" else "BUY"


def _cancel_exit_legs(manager, symbol, state, context):
    """Cancel every recorded exit leg of one position.

    Since the attach places TWO real orders (a reduce-only target and a
    reduce-only stop), cancelling one and re-placing would leave the
    other resting and stack a second exit set on the same position --
    two stops for one lot, which the venue will happily accept and which
    turns a ratchet into a double-exit. Falls back to the single id for
    state written before the two-leg attach landed.
    """
    ids = [order_id for order_id in (state.get("bracket_order_ids") or [])]
    if not ids and state.get("bracket_order_id"):
        ids = [state["bracket_order_id"]]
    for order_id in ids:
        manager.cancel_order(symbol, order_id, context=context)
    return ids

def _lots_from_quantity(symbol, quantity):
    """Base-currency quantity -> whole tradable lots (min 1)."""
    from config.instruments import lots_for_quantity

    try:
        lots = int(lots_for_quantity(symbol, float(quantity)))
    except (TypeError, ValueError):
        return 1
    return max(1, lots)

from app.services.execution_safety_service import execution_safety_service
from core.paths import DATA_DIR

DEMO_TRADES_PATH = DATA_DIR / "execution" / "demo_trades.jsonl"
MAX_TRADES_PER_SESSION = 5

# Order states that mean the venue executed nothing. A return value in
# one of these is a refusal, not a fill: it must not consume the session
# trade cap, must not mark the symbol as tracked, must not register a
# position, and must not stamp an acknowledgement (a refusal that never
# reached the wire is how sub-millisecond "round trips" got measured).
_FAILED_ORDER_STATES = ("rejected", "cancelled", "canceled", "expired")


class DemoTradingService:
    """Demo-mode automation: decisions -> testnet orders (virtual funds)."""

    def __init__(self):
        self._enabled = False
        self._manager = None
        self._trades_today = 0
        self._day = ""
        self._tracked_symbol = None
        # Closes observed since the last drain, handed to the risk
        # stops by take_closed_trades(). Empty until a poll records one.
        self._closed_trades = []
        self._lock = threading.Lock()
        # Staged-exit state per symbol (2026-10-02). Empty unless
        # AEGIS_EXIT_LADDER=1.
        self._ladders = {}
        # Tick-level trailing anchors per symbol (2026-10-10 operator
        # order): entry/initial stop/current bracket legs for the open
        # position, so the trail has a baseline to improve on.
        self._trails = {}

    # -------------------------------------------------
    # Switches
    # -------------------------------------------------

    def set_enabled(self, enabled: bool) -> str:
        """Toggle DEMO mode. Refuses when the layer is not armed."""
        if enabled:
            if not execution_safety_service.is_armed():
                note = (
                    "DEMO refused: execution layer is not armed. Set "
                    "AEGIS_EXEC_ARMED=1 and press ARM first."
                )
                print(note)
                return note
            if execution_safety_service.is_engaged():
                note = "DEMO refused: kill switch is engaged."
                print(note)
                return note
        self._enabled = bool(enabled)
        note = f"DEMO automation {'ENABLED' if self._enabled else 'DISABLED'}"
        print("=" * 60)
        print(note, "(testnet demo account, virtual funds)")
        print("=" * 60)
        return note

    def is_enabled(self):
        return self._enabled

    def set_manager(self, manager):
        """Test seam; production resolves lazily via the safety service."""
        self._manager = manager

    def _get_manager(self):
        if self._manager is None:
            # Demo automation must stay on testnet even if another part
            # of the process selected live execution. Do not mutate the
            # process-wide environment; pin this manager's environment.
            from execution.order_manager import OrderManager

            from execution.risk_gate import RiskGate

            manager = OrderManager(
                execution_safety_service._safety, env="testnet"
            )
            gate = RiskGate()
            # Demo-rehearsal floor: on the ~$10 testnet wallet, 1% risk
            # ($0.10) can never fund one BTC/ETH lot at realistic stop
            # distances ($0.30-0.50), so pure risk-sizing refuses every
            # autopilot order (93 RISK_REFUSED rows on 2026-10-02 with
            # zero fills). The gate may fall back to the requested lot
            # when one-lot risk stays within 10% of wallet balance —
            # a capped, survivable rehearsal of the real order path.
            # Live money never sets this attribute, so its sizing is
            # untouched (pure risk-based, fail-closed).
            gate.min_risk_fraction = 0.10
            # Live open positions, read-only, so the aggregate gates
            # (max_notional / max_open_positions / correlation_exposure)
            # see what the venue actually holds. Without this the gate
            # sized every order against an empty account.
            gate.attach_position_source(self._open_positions_fn())
            try:
                gate.load_state_from_balance(self._wallet_balance_fn())
            except Exception as error:  # noqa: BLE001
                raise RuntimeError(
                    f"demo gate could not read wallet balance: {error}"
                )
            # Fail LOUD at arm time, not per order: a gate that cannot see
            # the venue should not be armed at all. Before this, the
            # position read failed on every refresh and the aggregate
            # caps happily passed against an empty list (2026-10-16).
            try:
                gate.verify_exposure()
            except Exception as error:  # noqa: BLE001
                raise RuntimeError(
                    f"demo gate cannot verify open positions, refusing to "
                    f"arm: {error}"
                )
            manager.attach_risk_gate(gate)
            self._manager = manager
        return self._manager

    def _wallet_balance_fn(self):
        from exchange.client import ExchangeClient

        client = ExchangeClient()
        client.base_url = self._testnet_base()
        client.api_key = os.environ.get("DELTA_TESTNET_API_KEY", "")
        client.api_secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")

        def read():
            # One balance rule, shared with the tools: stablecoin rows
            # first, INR fallback only when no stablecoin row exists,
            # crypto collateral ignored. A second inline copy is how two
            # readers start disagreeing about what the account holds.
            from execution.live_state import _wallet_available_balance

            payload = client.get("/v2/wallet/balances") or {}
            return _wallet_available_balance(payload.get("result") or [])

        return read

    def _open_positions_fn(self):
        """Read-only live positions for the risk gate's aggregate caps.

        Delegates normalisation to execution.live_state, so the gate and
        any other consumer cannot disagree about what a position row
        means. Returns None on failure: the gate then keeps its last
        known list rather than silently treating the account as flat,
        which is the failure this wiring exists to remove.
        """
        from exchange.client import ExchangeClient

        from execution.live_state import open_positions_reader

        client = ExchangeClient()
        client.base_url = self._testnet_base()
        client.api_key = os.environ.get("DELTA_TESTNET_API_KEY", "")
        client.api_secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")

        # ONE reader, shared with the tools. This used to call the bare
        # `/v2/positions`, which Delta refuses with `400 bad_schema,
        # "one out of product_id or underlying_asset_symbol is
        # required"` (measured on testnet 2026-10-16). The raise was
        # swallowed by the gate's contract, so `refresh_positions()`
        # returned False on every tick and the aggregate caps
        # (max_notional / max_open_positions / correlation_exposure)
        # kept passing against an empty list while the venue held three
        # legs. `open_positions_reader` uses `/v2/positions/margined` --
        # every position in one round trip, the budget the order path is
        # also held to -- and normalises the single-dict shape a
        # per-product answer can return.
        return open_positions_reader(client)

    def _testnet_base(self):
        from execution.config import TESTNET_BASE_URL

        return TESTNET_BASE_URL

    def testnet_client(self):
        """Signed testnet client (demo credentials) for read paths.

        The sanctioned testnet-access owner: other services ask this
        service instead of importing the execution layer directly
        (architecture guard, Phase 12).
        """
        from exchange.client import ExchangeClient

        client = ExchangeClient()
        client.base_url = self._testnet_base()
        client.api_key = os.environ.get("DELTA_TESTNET_API_KEY", "")
        client.api_secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")
        return client

    def testnet_product_ids(self):
        """Symbol -> product_id map for the testnet environment
        (dynamic, process-cached via the order manager resolver)."""
        from execution.order_manager import resolve_product_ids

        return resolve_product_ids("testnet") or {}

    # -------------------------------------------------
    # The tick (called beside paper automation)
    # -------------------------------------------------

    def tick(self, decision):
        """
        One automation pass. Returns a note dict or None. Every path
        is exception-safe: a demo problem must never break analysis.
        Also drives the close recorder (execution.demo_recorder) so
        fills — manual and automated alike — land in the learning feed,
        and the maker rest/replace loop when the experiment is on
        (AEGIS_MAKER_ENTRY=1; docs/MAKER_ENTRY_EXPERIMENT.md Stage 1).
        """
        self._poll_recorder()
        maker_note = self._maker_tick(decision)
        if not self._enabled:
            return maker_note
        if not execution_safety_service.is_armed():
            self._enabled = False
            return {"status": "disabled", "reason": "layer disarmed"}
        if execution_safety_service.is_engaged():
            self._enabled = False
            return {"status": "disabled", "reason": "kill switch"}
        symbol = decision.get("symbol")
        if not symbol:
            return None
        with self._lock:
            try:
                return self._tick_locked(decision, symbol)
            except Exception as error:  # noqa: BLE001
                print("[DEMO AUTOMATION]", error)
                return {"status": "error", "reason": str(error)}

    def _tick_locked(self, decision, symbol):
        # Latency origin: start the clock the moment this decision
        # reaches the autopilot, before ANY work (2026-10-02). The
        # pre-trade position read below is a network call that runs on
        # every tick, so its cost has to be inside the measured window
        # or the headline number flatters itself.
        trace = None
        try:
            from execution.latency import save as save_latency
            from execution.latency import trace_from_decision

            trace = trace_from_decision(decision, symbol=symbol)
            trace.mark_tick()
        except Exception:  # noqa: BLE001 - latency never breaks trading
            trace = None

        if self._trades_today >= MAX_TRADES_PER_SESSION:
            return {
                "status": "skipped",
                "reason": "session trade cap reached",
            }
        if self._day != datetime.now(timezone.utc).strftime("%Y%m%d"):
            self._day = datetime.now(timezone.utc).strftime("%Y%m%d")
            self._trades_today = 0
        if self._tracked_symbol and self._tracked_symbol != symbol:
            return {
                "status": "skipped",
                "reason": f"managing open demo position on {self._tracked_symbol}",
            }

        actionable = bool(
            decision.get("execution_ready")
            or decision.get("trade_management")
        )

        # The venue position read below is a BLOCKING HTTP call made on
        # the autopilot thread, and the client's timeout is 10s
        # (exchange/client.py), so one hung venue blocks the tick for ten
        # seconds: the 10,068ms pretrade_guards_ms outlier in
        # data/execution/demo_latency.jsonl is exactly that, mislabelled
        # as our own overhead because the read sits between mark_tick()
        # and mark_guards_done(). It is needed only when we might actually
        # ACT, and the silent majority of ticks (the strategy's `valid`
        # flag is False on ~99.8% of them) must not pay a round trip for
        # a question nobody is asking. So the cheap local early-outs run
        # FIRST, and the venue read only happens on the path that can
        # reach an order.
        if not actionable and not self._tracked_symbol:
            return None  # not actionable and nothing tracked; stay silent

        manager = self._get_manager()
        client = manager.client
        product_id = manager._product_id(symbol)

        position = self._read_position(client, product_id)
        if position and position.get("size", 0) > 0:
            if not self._tracked_symbol:
                return {
                    "status": "skipped",
                    "reason": (
                        "untracked position exists on demo account "
                        f"({position.get('size')} lots); close it first"
                    ),
                }
            # Our own position: exits ride on the attached bracket legs,
            # and now TRAIL them (2026-10-10 operator order: scalp exits
            # must follow price instead of only riding fixed TP/SL).
            # Pure math decides; the venue is touched only when a level
            # improves by a full tick. Any failure degrades to the old
            # static-bracket behaviour, never to a broken tick.
            try:
                trail_note = self._trail_position(
                    manager, symbol, decision, position
                )
            except Exception as error:  # noqa: BLE001 - never break the tick
                print("[DEMO TRAIL]", error)
                trail_note = None
            if trail_note:
                return trail_note
            return {"status": "managing", "symbol": symbol}

        if position is not None and position.get("size", 0) <= 0:
            # Flat on the venue: forget the last trade's anchors so a
            # future entry here starts from its own bracket, not stale
            # prices from the trade that just closed.
            self._trails.pop(symbol, None)

        entry = float(
            decision.get("entry")
            or (decision.get("levels") or {}).get("entry")
            or 0
        )
        stop_loss = float(
            decision.get("stop_loss")
            or (decision.get("levels") or {}).get("stop_loss")
            or 0
        )
        take_profit = float(
            decision.get("take_profit")
            or (decision.get("levels") or {}).get("take_profit")
            or 0
        )
        if entry <= 0 or stop_loss <= 0:
            return {"status": "skipped", "reason": "decision lacks levels"}

        side = str(
            decision.get("side")
            or decision.get("direction")
            or "BUY"
        ).upper()
        if trace is not None:
            trace.mark_guards_done()

        entry_result = manager.place_market_order(
            symbol,
            side,
            1,
            entry=entry,
            stop_loss=stop_loss,
            risk_per_trade_pct=0.01,
            context={"automation": "demo", "strategy": decision.get("strategy")},
        )
        # A REFUSED ORDER IS NOT A TRADE (2026-11-05). This block used to
        # count every return value as an entry: it incremented the
        # session cap, set _tracked_symbol (blocking every later tick
        # with "managing open demo position"), registered a position
        # with the recorder that does not exist, and stamped mark_ack()
        # on an order the venue never saw -- which is where the 0.010ms
        # "submit round-trip" rows in data/execution/demo_latency.jsonl
        # come from. A market IOC that comes back rejected/cancelled/
        # expired executed nothing, so nothing may be recorded as if it
        # did. Explicit failure states only: an unknown or empty state
        # keeps the old behaviour rather than refusing a real fill.
        entry_state = str(entry_result.get("state") or "").lower()
        if entry_state in _FAILED_ORDER_STATES:
            self._record(
                {
                    "event": "ENTRY_REFUSED",
                    "symbol": symbol,
                    "side": side,
                    "order_id": entry_result.get("order_id"),
                    "state": entry_state,
                    "strategy": decision.get("strategy"),
                }
            )
            self._notify(
                f"DEMO ENTRY REFUSED {symbol} {side} ({entry_state})"
            )
            return {"status": "rejected", "reason": entry_state}

        self._trades_today += 1
        if trace is not None:
            trace.mark_ack(order_id=entry_result.get("order_id"))
            try:
                save_latency(trace)
            except Exception:  # noqa: BLE001
                pass
        self._tracked_symbol = symbol
        # The recorder tracks this position so its close (fill or
        # manual) lands in the learning feed with corrected money math.
        try:
            from execution.demo_recorder import demo_recorder

            demo_recorder.register_entry(
                manager._product_id(symbol),
                symbol,
                side,
                1,
                entry_price=entry,
                strategy=decision.get("strategy"),
                # Hand the in-flight latency trace to the recorder: it
                # is the only component that observes the FILL (on a
                # later poll), so it is the only one that can complete
                # ack_to_fill_ms.
                pending_latency=trace,
            )
        except Exception as error:  # noqa: BLE001
            print("[DEMO AUTOMATION] recorder register failed:", error)
        self._record(
            {
                "event": "ENTRY",
                "symbol": symbol,
                "side": side,
                "order_id": entry_result.get("order_id"),
                "state": entry_result.get("state"),
                "strategy": decision.get("strategy"),
                "entry": entry,
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                # Carried so the trade log and the latency log can be
                # joined on one key without re-deriving a timestamp.
                "decided_at_epoch_ms": decision.get(
                    "decided_at_epoch_ms"
                ),
            }
        )
        self._notify(
            f"DEMO ENTRY {symbol} {side} 1 lot "
            f"(order {entry_result.get('order_id')})"
        )

        # Bracket attach (schema confirmed on testnet; attaches to the
        # just-opened position). Failure to attach leaves the position
        # with a manual exit — loud notification, never silent.
        if take_profit > 0:
            try:
                bracket_result = manager.place_bracket_order(
                    symbol,
                    "SELL" if side == "BUY" else "BUY",
                    1,
                    limit_price=entry,
                    take_profit_price=take_profit,
                    stop_loss_price=stop_loss,
                    confirm_bracket=True,
                    context={"automation": "demo_bracket"},
                )
                self._record(
                    {
                        "event": "BRACKET",
                        "symbol": symbol,
                        "take_profit": take_profit,
                        "stop_loss": stop_loss,
                        "order_id": bracket_result.get("order_id"),
                        "order_ids": bracket_result.get("order_ids"),
                    }
                )
                self._notify(
                    f"DEMO BRACKET {symbol}: TP {take_profit} / SL {stop_loss}"
                )
                leverage = None
                try:
                    leverage = float(decision.get("leverage") or 0) or None
                except (TypeError, ValueError):
                    leverage = None
                self._trails[symbol] = {
                    "side": side,
                    "entry": entry,
                    "initial_stop": stop_loss,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                    "bracket_order_id": bracket_result.get("order_id"),
                    "bracket_order_ids": bracket_result.get("order_ids") or [],
                    "leverage": leverage,
                }
            except Exception as error:  # noqa: BLE001
                self._notify(
                    f"DEMO bracket attach failed on {symbol}: {error}",
                    "warning",
                )

        return {"status": "entered", "symbol": symbol, "side": side}

    def _poll_recorder(self):
        """One close-detection pass. Returns the trades it recorded.

        The return value was being discarded, which is why nothing
        downstream ever saw a close. The recorder detects every close
        on every tick; the caller now receives the records so a risk
        stop can be fed. Failure never breaks the tick.
        """
        try:
            from execution.demo_recorder import demo_recorder

            recorded = demo_recorder.poll() or []
            if recorded:
                self._closed_trades.extend(recorded)
            return list(recorded)
        except Exception as error:  # noqa: BLE001
            print("[DEMO RECORDER]", error)
            return []

    def take_closed_trades(self):
        """Closed trades observed since the last call, then forget them.

        The autopilot drains this after each tick and feeds it to its
        risk stops. Handing the list over (rather than exposing a
        growing attribute) means a caller that never drains cannot
        accumulate an unbounded backlog.
        """
        closed = list(self._closed_trades)
        self._closed_trades.clear()
        return closed

    def poll_recorder_once(self):
        """Detect closes without placing or managing any order.

        `tick()` polls the recorder as its first act, but tick() is only
        ever called when a decision arrives. A cycle that produces no
        signal therefore detected nothing -- so the autopilot's loss
        streak could only advance on cycles that also happened to
        place an order. That is a coincidence, not a rule.

        Callers that need closes on a cadence of their own (the
        autopilot, once per cycle) call this instead. It returns the
        same list take_closed_trades() will hand back, and fails soft:
        a recorder error returns an empty list rather than raising.
        """
        return self._poll_recorder()

    def _maker_tick(self, decision):
        """Maker rest/replace lifecycle (Stage 1 trial). Off unless
        AEGIS_MAKER_ENTRY=1; a failure never breaks the demo tick."""
        try:
            from app.services.maker_rest_service import (
                maker_rest_service,
            )

            return maker_rest_service.on_decision(decision)
        except Exception as error:  # noqa: BLE001
            print("[MAKER REST]", error)
            return None

    # -------------------------------------------------
    # Tick-level trailing stop + take-profit (2026-10-10)
    # -------------------------------------------------

    TRAILING_ENV = "AEGIS_DEMO_TRAILING"

    def trailing_enabled(self):
        """ON by default: the operator ordered tick-level trailing for
        the demo path (2026-10-10) — scalp exits must follow price
        instead of only riding a fixed TP/SL. Opt out with
        AEGIS_DEMO_TRAILING=0. Mutually exclusive with the staged
        ladder: both replace the same bracket legs, and two writers
        racing one exit set would leave whichever cancel lost.
        """
        if os.environ.get(self.TRAILING_ENV, "1").strip().lower() in (
            "0", "false", "off", "no", "disabled",
        ):
            return False
        return not self.ladder_enabled()

    def _trail_position(self, manager, symbol, decision, position):
        """Trail the open demo position's stop and take-profit.

        The plan comes from decision.risk.adaptive_trailing — the same
        pure-math module the engine's trade management publishes — and
        the venue is only touched when a level improves by a full
        instrument tick. The bracket is replaced by cancelling the old
        legs and re-bracketing the remaining size at the SAME entry;
        never with a reduce-only market order, which would close the
        very position the trailing exists to protect.
        """
        if not self.trailing_enabled():
            return None
        state = self._trails.get(symbol)
        if state is None:
            state = self._recover_trail(symbol)
            if state is None:
                return None
            self._trails[symbol] = state

        price = float(decision.get("price") or 0)
        side = str(state.get("side") or "").upper()
        entry = float(state.get("entry") or 0)
        stop = state.get("stop_loss")
        tp = state.get("take_profit")
        if price <= 0 or entry <= 0 or side not in ("BUY", "SELL") or not stop:
            return None
        stop = float(stop)
        initial = float(state.get("initial_stop") or stop)

        from decision.risk.adaptive_trailing import (
            trail_stop,
            trail_take_profit,
        )

        balance = None
        try:
            reader = self._wallet_balance_fn()
            balance = float(reader() or 0.0)
        except Exception:  # noqa: BLE001 - balance only feeds the loss cap
            balance = None
        size = float(position.get("size") or 0)

        new_stop = trail_stop(
            side, entry, price, stop, initial, symbol,
            balance=balance, quantity=size or None,
            leverage=state.get("leverage"),
        )
        new_tp = (
            trail_take_profit(
                side, entry, price, float(tp), initial, symbol
            )
            if tp
            else None
        )

        from config.instruments import tick_size

        tick = tick_size(symbol) or 0.0
        if tick <= 0:
            return None
        # trail_stop can return a WORSE stop than the current one (its
        # validity clamp drops a stop at/above the market), so improvement
        # is decided HERE, by at least one tick on the improving side —
        # BUY stops and TPs only rise, SELL ones only fall.
        sign = 1.0 if side == "BUY" else -1.0
        stop_improved = (
            new_stop is not None
            and sign * (float(new_stop) - stop) >= tick - 1e-12
        )
        tp_improved = (
            new_tp is not None
            and tp
            and sign * (float(new_tp) - float(tp)) >= tick - 1e-12
        )
        if not stop_improved and not tp_improved:
            return None

        target_stop = float(new_stop) if stop_improved else stop
        target_tp = (
            float(new_tp) if tp_improved else (float(tp) if tp else None)
        )
        remaining_lots = _lots_from_quantity(symbol, size)
        if remaining_lots < 1:
            return None

        # Replace: cancel the old bracket, then re-bracket the remaining
        # size. cancel_order raises on venue/transport errors
        # (order_manager), which leaves the live bracket untouched — we
        # never stack a second exit set on top of one we failed to remove.
        old_bracket = state.get("bracket_order_id") or state.get(
            "bracket_order_ids"
        )
        if old_bracket:
            try:
                _cancel_exit_legs(
                    manager, symbol, state,
                    context={"automation": "demo_trailing"},
                )
            except Exception as error:  # noqa: BLE001
                print(f"[DEMO TRAIL] cancel failed on {symbol}: {error}")
                return None
            # The venue no longer holds the old legs. Clear the id NOW so
            # a failed place below self-heals on the next tick: the retry
            # goes straight to placement instead of re-cancelling an id
            # the venue has already forgotten.
            state["bracket_order_id"] = None
            state["bracket_order_ids"] = []
        try:
            replacement = manager.place_bracket_order(
                symbol,
                exit_side_of(side),
                remaining_lots,
                limit_price=entry,
                take_profit_price=target_tp,
                stop_loss_price=target_stop,
                confirm_bracket=True,
                context={"automation": "demo_trailing"},
            )
        except Exception as error:  # noqa: BLE001
            self._notify(
                f"DEMO TRAIL {symbol}: re-bracket failed ({error}); "
                "position is briefly uncovered, retrying next tick",
                "warning",
            )
            self._record({
                "event": "TRAIL_FAILED",
                "symbol": symbol,
                "error": str(error),
                "stop_loss": target_stop,
                "take_profit": target_tp,
            })
            return None

        prior_stop, prior_tp = stop, (float(tp) if tp else None)
        state.update({
            "stop_loss": target_stop,
            "take_profit": target_tp,
            "bracket_order_id": replacement.get("order_id"),
            "bracket_order_ids": replacement.get("order_ids") or [],
        })
        self._trails[symbol] = state
        self._record({
            "event": "TRAIL",
            "symbol": symbol,
            "side": side,
            "entry": entry,
            "price": price,
            "initial_stop": initial,
            "prior_stop": prior_stop,
            "prior_take_profit": prior_tp,
            "stop_loss": target_stop,
            "take_profit": target_tp,
            "order_id": replacement.get("order_id"),
            "leverage": state.get("leverage"),
        })
        self._notify(
            f"DEMO TRAIL {symbol}: SL {prior_stop} -> {target_stop}"
            + (f", TP {prior_tp} -> {target_tp}" if tp_improved else "")
            + f" @ {price}"
        )
        return {
            "status": "trailing",
            "symbol": symbol,
            "stop_loss": target_stop,
            "take_profit": target_tp,
        }

    def _recover_trail(self, symbol):
        """Rebuild trail anchors from the ledger after an app restart.

        Best effort and conservative: None when anything is missing
        (no proof we attached a bracket, or the trade reads closed),
        and only consulted while the venue actually reports an open,
        tracked position — a stale row can never trail a position that
        does not exist.
        """
        try:
            if not DEMO_TRADES_PATH.exists():
                return None
            rows = DEMO_TRADES_PATH.read_text(
                encoding="utf-8"
            ).splitlines()[-500:]
            entry_row = None
            exit_row = None
            bracket_id = None
            for line in reversed(rows):
                try:
                    row = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if row.get("symbol") != symbol:
                    continue
                event = row.get("event")
                if (
                    event in ("TRAIL", "BRACKET")
                    and bracket_id is None
                    and row.get("order_id")
                ):
                    bracket_id = row.get("order_id")
                if exit_row is None and event in ("TRAIL", "BRACKET"):
                    if row.get("stop_loss"):
                        exit_row = row
                if entry_row is None and event == "ENTRY":
                    if row.get("state") == "closed":
                        return None  # this trade is over
                    if row.get("entry") and row.get("stop_loss"):
                        entry_row = row
                if entry_row is not None and exit_row is not None:
                    break
            # Proof of a bracket attach is mandatory: without it there
            # is nothing on the venue to replace and nothing to trust.
            if entry_row is None or exit_row is None:
                return None
            tp = float(entry_row.get("take_profit") or 0) or None
            if exit_row.get("take_profit"):
                tp = float(exit_row["take_profit"])
            return {
                "side": entry_row.get("side"),
                "entry": float(entry_row["entry"]),
                "initial_stop": float(entry_row["stop_loss"]),
                "stop_loss": float(exit_row["stop_loss"]),
                "take_profit": tp,
                "bracket_order_id": bracket_id,
                "leverage": exit_row.get("leverage"),
            }
        except Exception:  # noqa: BLE001 - recovery never breaks trading
            return None

    # -------------------------------------------------
    # Staged exit ladder (2026-10-02)
    # -------------------------------------------------

    LADDER_ENV = "AEGIS_EXIT_LADDER"

    def ladder_enabled(self):
        """Off by default: it changes how every demo position exits, and
        the backtest has not yet measured whether scale-out beats the
        single bracket. Same dual-switch shape as the maker trial."""
        return os.environ.get(
            self.LADDER_ENV, ""
        ).strip().lower() in ("1", "true", "yes")

    def _place_exit_ladder(self, manager, symbol, side, entry, stop,
                           quantity):
        """Reduce-only take-profit legs + the ratcheting stop plan.

        Returns the placed legs for the reconcile pass, or None when
        the ladder is off or the size cannot be split.
        """
        if not self.ladder_enabled():
            return None
        try:
            from execution.exit_ladder import build_ladder
            from config.instruments import lot_size as instrument_lot

            plan = build_ladder(
                side,
                entry,
                stop,
                quantity,
                lot_size=instrument_lot(symbol),
            )
            if not plan["legs"]:
                self._record({
                    "event": "LADDER_SKIPPED",
                    "symbol": symbol,
                    "reason": plan.get("reason"),
                })
                return None

            exit_side = exit_side_of(side)
            placed = []
            for leg in plan["legs"]:
                result = manager.place_limit_order(
                    symbol,
                    exit_side,
                    _lots_from_quantity(symbol, leg["lots"]),
                    limit_price=leg["price"],
                    reduce_only=True,
                    context={
                        "automation": "demo_ladder",
                        "tier_r": leg["r"],
                    },
                )
                placed.append({**leg, "order_id": result.get("order_id")})

            self._ladders[symbol] = {
                "entry": entry,
                "stop": stop,
                "side": side,
                "entry_quantity": quantity,
                "legs": placed,
                "current_stop": stop,
            }
            self._record({
                "event": "LADDER_PLACED",
                "symbol": symbol,
                "side": side,
                "entry": entry,
                "stop": stop,
                "legs": [
                    {"r": l["r"], "price": l["price"], "lots": l["lots"]}
                    for l in placed
                ],
            })
            self._notify(
                f"DEMO LADDER {symbol}: {len(placed)} targets "
                f"(BE after 1R, trails to TP1/TP2)"
            )
            return placed
        except Exception as error:  # noqa: BLE001 - never break the tick
            self._notify(f"DEMO ladder failed on {symbol}: {error}",
                         "warning")
            return None

    def _reconcile_ladder(self, manager, symbol, size):
        """Ratchet the stop as tiers fill. Called every tick."""
        ladder = self._ladders.get(symbol)
        if not ladder or size <= 0:
            return
        try:
            from execution.exit_ladder import next_stop, tiers_filled

            filled = tiers_filled(
                ladder["entry_quantity"], size, ladder["legs"]
            )
            if not filled:
                return
            target = next_stop(
                ladder["current_stop"], ladder["side"], ladder["entry"],
                filled, ladder["legs"],
            )
            if abs(target - ladder["current_stop"]) < 1e-9:
                return
            direction = 1.0 if ladder["side"] == "BUY" else -1.0
            # SAFETY: the stop is moved by cancelling the old bracket
            # and re-bracketing the REMAINING size. It is never done
            # with a market order — a reduce_only market order closes
            # the whole position, which is the opposite of ratcheting
            # and would liquidate the trade the ladder exists to
            # protect.
            #
            # The venue has no amend/replace primitive (order_manager
            # exposes only cancel_order / cancel_all), so cancel and
            # re-place is the correct route. cancel_all is NOT used: it
            # would take the ladder's own take-profit legs with it.
            remaining_lots = _lots_from_quantity(symbol, size)
            old_bracket = ladder.get("bracket_order_id") or ladder.get(
                "bracket_order_ids"
            )
            if old_bracket:
                _cancel_exit_legs(
                    manager, symbol, ladder,
                    context={"automation": "demo_ladder_ratchet"},
                )
            replacement = manager.place_bracket_order(
                symbol,
                exit_side_of(ladder["side"]),
                remaining_lots,
                limit_price=ladder["entry"],
                take_profit_price=None,
                stop_loss_price=target,
                confirm_bracket=True,
                context={"automation": "demo_ladder_ratchet"},
            )
            ladder["current_stop"] = target
            ladder["bracket_order_id"] = replacement.get("order_id")
            ladder["bracket_order_ids"] = replacement.get("order_ids") or []
            self._record({
                "event": "LADDER_STOP_RATCHET",
                "symbol": symbol,
                "tiers_filled": filled,
                "new_stop": target,
                "remaining_lots": remaining_lots,
                "order_id": replacement.get("order_id"),
            })
            self._notify(
                f"DEMO {symbol} stop ratcheted to {target} "
                f"(tiers {filled} filled)"
            )
        except Exception as error:  # noqa: BLE001
            print("[DEMO LADDER] reconcile failed:", error)

    def latency_verdict(self):
        """Decision->ack budget verdict for the GUI.

        The latency traces are written from THIS service, so it is the
        sanctioned owner of reading them back. The terminal panel must
        not import execution.latency itself: app/widgets/ is not one of
        the Phase-12 sanctioned bridges (tests/test_execution_safety.py
        ::test_execution_layer_is_disconnected_from_trade_paths), and
        loosening that guard to accommodate a status widget would trade
        a real architectural boundary for a cosmetic one."""
        try:
            from execution.latency import load_records
            from execution.latency_budget import evaluate

            return evaluate(load_records())
        except Exception as error:  # noqa: BLE001 - a status light never breaks the UI
            print("[DEMO] latency verdict failed:", error)
            return {
                "status": "UNKNOWN",
                "samples": 0,
                "p95_ms": None,
                "budget_ms": 1000.0,
                "ok_ms": 250.0,
                "message": "latency unavailable",
            }

    def recorder_state(self):
        """Tracked demo positions for UI panels (read-only facade over
        the execution-layer recorder)."""
        try:
            from execution.demo_recorder import demo_recorder

            return demo_recorder.tracked_products()
        except Exception:  # noqa: BLE001
            return {}

    # -------------------------------------------------
    # Helpers
    # -------------------------------------------------

    def _read_position(self, client, product_id):
        try:
            payload = client.get(
                "/v2/positions", params={"product_id": product_id}
            )
        except RuntimeError:
            return None
        raw = (payload or {}).get("result")
        if isinstance(raw, dict):
            size = abs(float(raw.get("size") or 0))
            return {"size": size, "entry_price": raw.get("entry_price")}
        for row in raw or []:
            if abs(float(row.get("size") or 0)) > 0:
                return {"size": abs(float(row["size"]))}
        return {"size": 0}

    def _record(self, payload):
        try:
            from core.jsonl_append import append_jsonl

            row = {
                "at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
                **payload,
            }
            append_jsonl(row, DEMO_TRADES_PATH)
        except Exception as error:  # noqa: BLE001 - never break trading
            print("[DEMO AUTOMATION] record failed:", error)

    def _notify(self, message, level="info"):
        print("[DEMO]", message)
        try:
            from app.services.notification_service import (
                notification_service,
            )

            notification_service.automation_event(message, level)
        except Exception:  # noqa: BLE001
            pass


demo_trading_service = DemoTradingService()
