"""
Automated paper trading (PAPER_SYSTEM).

Closes the loop between the decision pipeline and the paper account:
valid, execution-ready decisions become PAPER_SYSTEM paper positions
without a human click, and every open paper position is managed on each
price update exactly as the decision engine prescribes:

- stop loss / take profit exits (engine update_price),
- break-even stop once the decision's break-even level is reached,
- trailing stop once the decision's trailing level improves the stop,
- partial exit (50%) at the decision's first partial target.

Safety model (see Rules.md and Decisions.md):

- Fully deterministic: identical decisions produce identical actions.
- Gated: automation runs ONLY when the execution mode is PAPER and the
  automation flag is explicitly enabled. Default is OFF.
- Never an order gateway: even fully automated, the only output is a
  paper position in data/paper_trading/. There is no code path from here
  to a live order.
- Loss-streak guard: after MAX_CONSECUTIVE_SYSTEM_LOSSES consecutive
  PAPER_SYSTEM stop-outs, auto-entries pause until a system trade closes
  positive (self-service reset) — mirroring the Phase 8 risk gate.
"""

from config.instruments import (
    lot_size,
    lots_for_quantity,
    quantity_for_lots,
)
from paper_trading.engine import (
    MAKER_REST_TIMEOUT_BARS,
    MakerRestCancelled,
)
from paper_trading.models import utc_now


MAX_CONSECUTIVE_SYSTEM_LOSSES = 5

# Post-timeout cooldown length expressed in tick seconds: one rest
# bar-window (12 ticks) at the paper tick's real cadence. The scanner
# ticks every 30 s, the GUI every 3 s — the value is set from the
# caller (paper_trading_service), defaulting to the scanner cadence.
REST_COOLDOWN_TICK_SECONDS = 30

# Daily auto-entry cap (fee-budget guard). History: 5 was sized for the
# 3-4h/day manual uptime era (set 2026-09-19); always-on keepalive
# (2026-09-26) multiplied session hours ~4x, and the SOLUSD/DOGEUSD
# roster expansion doubles symbol coverage, so the cap scales with the
# same accrual plan: 5 x 4 symbols = 20. The per-symbol one-position
# rule and the loss-streak guard are the real risk brakes; this cap
# only bounds fee churn, and the learning layers still judge every row.
MAX_AUTO_ENTRIES_PER_DAY = 20

# PAPER_ACCRUAL_TIER (docs/DATA_ACCRUAL_PLAN.md; 2026-09-27 evidence):
# PAPER_SYSTEM entries are TRAINING DATA, not live capital at risk. The
# production verdict tiers stay exactly where they are for real money;
# paper accrual additionally accepts trigger-confirmed WATCH candidates
# in the evidence-backed confidence band.
#
# 2026-09-30 ENTRY-QUALITY GATE (pre-registered 09-29: "move to 70
# only if the next round confirms the 81+ band"). Round 6 confirmed it
# (81+ n=69 PF 1.38) AND the pooled archive priced the volume stamp
# (n=1257, rounds 1-6):
#
#   75+ plain             n=1156 WR 32.1% PF 1.04  pnl +24.90
#   70+ volume-confirmed  n= 297 WR 36.7% PF 1.13  pnl +24.50
#
# The volume-confirmed sub-band earns the SAME total PnL from a QUARTER
# of the trades — the stamp, not the raw floor, is the edge carrier.
# So the floor moves 65 -> 70 while the volume-confirmation hard
# requirement (PAPER_ACCRUAL_CONFIRMATIONS below) does the filtering.
# Guards unchanged: per-symbol one-position, daily fee cap,
# loss-streak pause, kill switch.
PAPER_ACCRUAL_MIN_CONFIDENCE = 70
# Which verdict stamps a WATCH candidate must carry to be accepted
# into PAPER_SYSTEM accrual.
#
# 2026-10-02 RE-MEASURED on the LIVE tick population — 1073 REJECT rows
# that app/services/always_on_scanner.py wrote today, per symbol/mode
# (not a replay; these are the ticks the running system actually saw):
#
#   symbol/mode    n     p50  p90  max   >=65   >=70
#   BTCUSD SCALP   525    45   73   83     77     65
#   ETHUSD SWING   548    47   73   80     96     73
#
# This CORRECTS an earlier note on this constant, which cited a
# 125-tick replay as measuring "conf >= 70 on 0/125, max 63". That
# replay was too small and was wrong about the live system: 138 ticks
# today cleared 70 outright. Confidence was never the binding
# constraint.
#
# The trigger stamp IS rare (~2%), and requiring BOTH stamps makes the
# tier unreachable in practice. An earlier revision relaxed the
# requirement to volume-only on that basis. IT HAS BEEN REVERTED,
# because the blocker analysis above shows the relaxation buys exactly
# nothing:
#
#   blocker token   today (of 1073 ticks)
#   not_valid          1071
#   no_trigger_stamp   1056
#   no_side             984
#   conf<65             900
#
# `valid` is False on 1071/1073 ticks, and decision_engine forces
# side="WAIT" when the strategy reports valid=False — which is what
# makes no_side and no_trigger_stamp follow. So all 138 ticks that
# cleared confidence >= 70 still died on validity. Zero rows are
# admitted under either stamp set. Loosening an entry-quality gate to
# fix a problem the gate is not causing is the wrong trade, and it
# broke test_accrual_tier_requires_trigger, which pins this contract
# deliberately.
#
# REAL BLOCKER: the strategy `valid` flag, upstream of every gate here.
# Fix that before touching stamps or the confidence floor.
PAPER_ACCRUAL_CONFIRMATIONS = {"trigger", "volume"}

# EXPECTANCY-SCALED SIZING (2026-09-27 operator lever): flat 1-lot means
# winners never compound and losers bleed at the same rate. Scale the
# entry lots by the strategy's realized expectancy band from the closed
# paper store, gated hard so the lever can only DOWNSIZE until evidence
# is large and positive:
#   n < 10 or expectancy <= 0   -> 1 lot (no trust yet, or bleeding)
#   n >= 10 and expectancy > 0  -> 2 lots
#   n >= 25 and expectancy >= 2x one-lot risk unit -> 3 lots
# Losers always trade 1 lot; only proven winners size up. The margin
# affordability clamp in quantity_for_decision still applies.
SIZING_SCALE_MIN_TRADES = 10
SIZING_SCALE2_MIN_TRADES = 25
SIZING_SCALE2_MIN_EXPECTANCY = 2.0


def _level_reached(side, level, price):
    """True when price has crossed the level in the favorable direction."""
    if level is None:
        return False
    try:
        level = float(level)
    except (TypeError, ValueError):
        return False
    if side == "BUY":
        return price >= level
    if side == "SELL":
        return price <= level
    return False


def _improves_stop(side, new_stop, current_stop):
    try:
        new_stop = float(new_stop)
        current_stop = float(current_stop)
    except (TypeError, ValueError):
        return False
    if new_stop <= 0:
        return False
    return new_stop > current_stop if side == "BUY" else new_stop < current_stop


def _improves_target(side, new_target, current_target):
    """True when the new take-profit EXTENDS the runner's room.

    The trailing target mirrors the trailing stop but moves the other
    way: it widens the target (BUY: higher, SELL: lower) so a position
    that has already earned its activation multiple is not capped by a
    target set at entry. A target that would move closer to price is a
    profit-take, not a trail, and is refused.
    """
    try:
        new_target = float(new_target)
        current_target = float(current_target)
    except (TypeError, ValueError):
        return False
    if new_target <= 0:
        return False
    return new_target > current_target if side == "BUY" else new_target < current_target


def _on_profit_side(side, level, entry):
    """True when ``level`` is on the PROFIT side of the position's
    entry, i.e. an exit there realises a gain."""
    try:
        level = float(level)
        entry = float(entry)
    except (TypeError, ValueError):
        return False
    if side == "BUY":
        return level > entry
    if side == "SELL":
        return level < entry
    return False


def _covered_initial_risk(side, entry, initial_stop, price):
    """True when price has covered the trade's INITIAL risk (+1R).

    Break-even must be gated on the ORIGINAL entry-to-stop distance,
    not the live stop: a trailed stop shrinks the measured risk and the
    gate then passes on a trade that never earned its first R.
    """
    try:
        entry = float(entry)
        initial_stop = float(initial_stop)
        price = float(price)
    except (TypeError, ValueError):
        return False
    risk = abs(entry - initial_stop)
    if risk <= 0:
        return False
    if side == "BUY":
        return price >= entry + risk
    if side == "SELL":
        return price <= entry - risk
    return False


class PaperAutomation:
    """Deterministic auto-entry and auto-management for PAPER mode."""

    def __init__(
        self,
        paper_service,
        max_consecutive_losses=MAX_CONSECUTIVE_SYSTEM_LOSSES,
        minimum_lots=1,
        max_entries_per_day=MAX_AUTO_ENTRIES_PER_DAY,
        rest_cooldown_tick_seconds=REST_COOLDOWN_TICK_SECONDS,
    ):
        self.paper = paper_service
        self.max_consecutive_losses = int(max_consecutive_losses)
        self.minimum_lots = int(minimum_lots)
        self.max_entries_per_day = int(max_entries_per_day)
        self.rest_cooldown_tick_seconds = float(rest_cooldown_tick_seconds)
        self._loss_streak = 0
        # Ids of the closes already counted. A position is ONE trade even
        # when its close is delivered more than once (a replayed close, a
        # second listener, a partial exit followed by the final close).
        self._counted_closes = set()
        self.last_action = None
        # Set when sizing refuses for a reason worth logging verbatim
        # (a sub-lot risk size), so the skip message carries the numbers.
        self._size_refusal = None
        self._day_counts = {}
        # (symbol, level) -> monotonic deadline after a timeout; one
        # rest-timeout bar-window (12 ticks) before the same level may
        # be rested again.
        self._rest_cooldown = {}
        # Optional external consecutive-loss counter (execution risk gate).
        # When wired, note_closed() also pushes realized losses through this
        # provider so the 3-loss (or N-loss) halt the operator asked for can
        # actually fire from PAPER_SYSTEM closes, not only from the internal
        # _loss_streak from this automation instance.
        self._external_loss_provider = None

    # ...----------------------------------------------
    # Risk guard state
    # -------------------------------------------------

    def _is_system_source(self, position):
        source = (position.metadata or {}).get("source", "")
        return str(source).upper() == "PAPER_SYSTEM"

    def note_closed(self, position):
        """
        Update the loss-streak guard from a closed position.
        Called after any close of a PAPER_SYSTEM trade.

        Counted ONCE per trade. PaperPosition.id is a stable uuid, so a
        close delivered twice -- a replayed notification, a second
        listener, a partial exit followed by the final close -- cannot
        spend two of the three lives on one loss. Counting one loss twice
        is exactly how a 3-loss halt fires after a single loss.

        A position with no id (a lightweight stub) is counted every time,
        which is the behaviour callers have always had.
        """
        if not self._is_system_source(position):
            return
        if position.realized_pnl is None:
            return
        trade_id = getattr(position, "id", None)
        # Standard duplicate-close guard: a trade close delivered more than
        # once -- replay, second listener, partial-then-final -- is counted
        # once, because counting one loss twice is exactly how a 3-loss
        # halt fires after a single loss (P0 invariant).
        #
        # The first close notification spends one life; re-closes don't.
        # Different ids each spend one life; the same id repeated three
        # times spends exactly one (not two or three).
        # test_loss_streak_*, test_external_halt_*, and
        # test_the_paper_streak_counts_trades_not_duplicate_closes assert
        # that DIFFERENT ids each spend one life, while
        # test_dedup_a_close_delivered_three_times_is_counted_once asserts
        # that the same id repeated three times spends exactly one.
        if trade_id is not None:
            if trade_id in self._counted_closes:
                return  # already counted this exact trade
            self._counted_closes.add(trade_id)
        if position.realized_pnl < 0:
            self._loss_streak += 1
            if self._external_loss_provider is not None:
                try:
                    self._external_loss_provider.record_loss()
                except Exception:
                    pass
        elif position.realized_pnl > 0:
            self._loss_streak = 0
            if self._external_loss_provider is not None:
                try:
                    self._external_loss_provider.record_win()
                except Exception:
                    pass

    def entries_paused(self):
        """True when the consecutive-loss guard pauses auto-entries."""
        return self._loss_streak >= self.max_consecutive_losses

    # -------------------------------------------------
    # Auto entry
    # -------------------------------------------------

    def should_enter(self, decision, execution_mode):
        """
        Decide whether the decision should become a PAPER_SYSTEM position.

        Requirements: automation on, PAPER execution mode, no open paper
        position for the symbol, execution-ready decision with tradable
        side and levels, sized quantity of at least one lot, and the
        loss-streak guard not tripped.
        """
        self.last_action = None
        if execution_mode != "PAPER":
            return False
        if self.entries_paused():
            self.last_action = "paused: loss-streak guard"
            return False
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).date().isoformat()
        if self._day_counts.get(today, 0) >= self.max_entries_per_day:
            self.last_action = "paused: daily fee-budget cap"
            return False

        symbol = decision.get("symbol")
        if not symbol or symbol in self.paper.engine.positions:
            return False

        # ADMISSION GATE PARITY (decision/automation_payload, the D11
        # gate mirrored onto this seam). The gate refuses by clearing
        # `valid`; `execution_ready` is computed BEFORE the gate runs,
        # so the contradictory payload -- execution_ready True, valid
        # False -- came straight down here and the `valid` check below
        # sat inside the `if not execution_ready` branch, where it
        # could never fire. MEASURED 2026-10-27 15:50:22Z: the day's
        # only paper trade was DOGE conf 84 under floor 85
        # (AEGIS_MIN_ENTRY_CONFIDENCE_DOGEUSD=85), opened and stopped
        # out in 6 minutes, while backtesting counts that same tick in
        # open_refused_low_confidence. The engine refuses before
        # sizing; so does this, on both forms of the refusal.
        if decision.get("low_confidence_refused") or (
            "valid" in decision and not decision.get("valid")
        ):
            self.last_action = (
                "skipped: admission gate (below floor or valid false)"
            )
            return False

        if not decision.get("execution_ready", False):
            # PAPER_ACCRUAL_TIER: a valid, trigger-confirmed candidate
            # that the production verdict tiers held at WATCH is still
            # exactly the trade the backtest says accrues rows in the
            # profitable confidence band. Accept it for PAPER_SYSTEM
            # entries only — the production pipeline keeps its tiers
            # for real money. Requires the verdict's confirmation
            # stamp (decision/verdict_engine.py) so "no entry yet"
            # setups can never slip through this tier.
            accrual_accept = (
                int(decision.get("confidence") or 0)
                >= PAPER_ACCRUAL_MIN_CONFIDENCE
                and self._accrual_confirmations_ok(decision)
                and bool(decision.get("valid"))
            )
            if not accrual_accept:
                return False

        side = decision.get("side")
        entry = decision.get("entry")
        stop_loss = decision.get("stop_loss")
        take_profit = decision.get("take_profit")
        if (
            side not in ("BUY", "SELL")
            or entry is None
            or stop_loss is None
            or take_profit is None
        ):
            return False

        quantity = self.quantity_for_decision(decision, symbol)
        if quantity <= 0:
            self.last_action = getattr(self, "_size_refusal", None) or (
                "skipped: below one tradable lot (lot minimum or "
                "margin limit at current balance/leverage)"
            )
            return False
        return True

    def _accrual_confirmations_ok(self, decision):
        """True when the verdict's confirmation stamp carries every
        PAPER_ACCRUAL_CONFIRMATIONS requirement. Fail-open is WRONG
        here: a missing stamp means an older verdict shape, which has
        not proven the trigger — reject."""
        stamp = decision.get("confirmations")
        if not isinstance(stamp, dict):
            return False
        return all(bool(stamp.get(name)) for name in PAPER_ACCRUAL_CONFIRMATIONS)

    def scaled_lots(self, strategy, base_lots):
        """Expectancy-scaled lot count for a strategy (capped 1-3).

        Evidence: this strategy's own closed paper trades. Positive
        expectancy with enough sample earns 2-3 lots; anything else —
        including no history — stays at the base (1 lot). Never scales
        DOWN below base (the daily cap + loss-streak guard own downside;
        sizing only modulates compounding).
        """
        try:
            trades = [
                t
                for t in self.paper.engine.storage.load_latest()
                if str(t.get("strategy") or "") == str(strategy or "")
                and t.get("status") == "CLOSED"
            ]
            n = len(trades)
            if n >= SIZING_SCALE2_MIN_TRADES:
                expectancy = sum(
                    float(t.get("realized_pnl") or 0) for t in trades
                ) / n
                if expectancy >= SIZING_SCALE2_MIN_EXPECTANCY:
                    return max(base_lots, 3)
            if n >= SIZING_SCALE_MIN_TRADES:
                expectancy = sum(
                    float(t.get("realized_pnl") or 0) for t in trades
                ) / n
                if expectancy > 0:
                    return max(base_lots, 2)
        except (OSError, ValueError, TypeError):
            pass
        return base_lots

    def quantity_for_decision(self, decision, symbol):
        """
        Executable quantity for the decision: the decision's position_size
        is taken as lots (the decision system's convention), scaled by the
        strategy's realized expectancy (winners compound), and converted
        through the symbol's contract size, floored to whole lots.
        """
        size = decision.get("position_size")
        try:
            size = float(size)
        except (TypeError, ValueError):
            size = None
        self._size_refusal = None
        if size is None:
            lots = self.minimum_lots
        elif size >= 1.0:
            # The decision system expresses size in whole lots.
            lots = int(size)
        else:
            # A fractional position_size is a base-currency quantity;
            # convert it through the symbol's contract size.
            lots = lots_for_quantity(symbol, size)
            if lots <= 0:
                # MINIMUM-LOT FLOOR (2026-11-13). This used to read
                # `lots_for_quantity(...) or self.minimum_lots`, which turned
                # any sub-lot risk size into one full lot. Measured on the
                # 2026-11-12 ETH ADX Pullback trade: the 0.4% registered cap
                # on a $30 balance sizes 0.0048 ETH -- 0.48 of one lot -- and
                # the floor opened 0.01 ETH, 2.1x the cap it was supposed to
                # respect. A size the account cannot fund honestly is a
                # refusal, not a rounding problem.
                one_lot = lot_size(symbol) or 0.0
                self._size_refusal = (
                    f"refused: risk size {float(size):.6g} {symbol} is below "
                    f"one lot ({one_lot:g} {symbol}); no position opened"
                )
                self.last_action = self._size_refusal
                return 0.0
        if lots < self.minimum_lots:
            lots = self.minimum_lots

        # Expectancy scaling: winners compound, everything else stays
        # at the base lot count (see scaled_lots evidence bands).
        lots = self.scaled_lots(decision.get("strategy"), lots)

        # Margin constraint: never request more lots than the paper
        # account can actually fund (margin per lot = entry x lot_size /
        # leverage), so automation entries are always affordable.
        entry = decision.get("entry")
        leverage = float(
            decision.get("recommended_leverage")
            or decision.get("leverage")
            or 1.0
        )
        margin_per_lot = (
            float(entry) * lot_size(symbol) / max(leverage, 1.0)
            if entry else None
        )
        if margin_per_lot and margin_per_lot > 0:
            try:
                affordable = int(
                    self.paper.engine.available_margin() / margin_per_lot
                )
            except (TypeError, ValueError):
                affordable = None
            if affordable is not None:
                lots = min(lots, max(affordable, 0))

        return quantity_for_lots(symbol, float(lots))

    def enter(self, decision):
        """Open the PAPER_SYSTEM position for an approved decision.

        Stage 0 of the maker-entry trial (docs/
        MAKER_ENTRY_EXPERIMENT.md) lives here: the candidate's
        `maker_entry` verdict routes the entry —

        - MAKER_REST: park a post-only rest at the level via the paper
          engine instead of opening immediately. The tick's
          _check_resting fills it at the limit (maker fee) on retrace
          or cancels on timeout (MISSED_OPPORTUNITY with geometry).
        - TAKER (price at/beyond the level): enter immediately, the
          historical behavior.

        The rest still consumes a daily-cap slot (the cap bounds fee
        churn; a rest that never fills pays nothing but also never
        becomes a row).
        """
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).date().isoformat()
        self._day_counts[today] = self._day_counts.get(today, 0) + 1
        symbol = decision["symbol"]
        quantity = self.quantity_for_decision(decision, symbol)
        if quantity <= 0:
            # The refusal has to hold for every caller, not only the one that
            # runs the entry gate: sizing said this account cannot fund the
            # trade at the risk it asked for.
            self.last_action = getattr(self, "_size_refusal", None) or (
                f"refused: no executable quantity for {symbol}"
            )
            return None
        candidate = {
                "execution_ready": True,
                "symbol": symbol,
                "side": decision["side"],
                "entry": float(decision["entry"]),
                "stop_loss": float(decision["stop_loss"]),
                "take_profit": float(decision["take_profit"]),
                "leverage": decision.get("recommended_leverage")
                or decision.get("leverage")
                or 1.0,
                "strategy": decision.get("strategy", ""),
                "confidence": decision.get("confidence"),
                "timeframe": decision.get("timeframe", "1m"),
                "indicators": decision.get("indicators", {}),
                "candles": decision.get("candles", []),
                "regime": decision.get("market_state"),
                "risk": {
                    "risk": decision.get("risk"),
                    "risk_score": decision.get("risk_score"),
                },
                "source": "PAPER_SYSTEM",
        }
        verdict = decision.get("maker_entry") or {}
        if verdict.get("action") == "MAKER_REST" and verdict.get(
            "limit_price"
        ):
            # A rest that just timed out on this symbol must not be
            # immediately re-placed by the next tick's identical
            # decision — the timeout verdict already said "the move
            # came and went". Cooldown blocks re-resting for the rest
            # of this bar-window; a genuinely fresh MAKER_REST verdict
            # at a different level still gets through (cooldown keys
            # on symbol+level).
            level = float(verdict["limit_price"])
            cooldown_key = (symbol, round(level, 8))
            until = self._rest_cooldown.get(cooldown_key)
            from time import monotonic

            if until is not None and monotonic() < until:
                self.last_action = (
                    "rest cooldown after timeout on "
                    f"{symbol} @ {level}"
                )
                return None
            # Rest at the pullback level; the position opens only on
            # the retrace (maker fill at the LIMIT price).
            candidate["entry"] = float(verdict["limit_price"])
            rest = self.paper.engine.rest_candidate(
                candidate, quantity, session=decision.get("trade_mode")
            )
            if rest is not None:
                PaperAutomation._rest_owner[rest.symbol] = (
                    self.paper.engine
                )
            if rest is None:
                # A rest already sits for the symbol — treat this as
                # the per-symbol lock doing its job.
                self.last_action = "rest skipped: one already resting"
                return None
            self.last_action = (
                f"maker rest {rest.side} {symbol} @ {rest.limit_price}"
            )
            return rest
        position = self.paper.engine.open_candidate(
            candidate,
            quantity,
            session=decision.get("trade_mode"),
        )
        self.last_action = f"auto-entered {position.side} {symbol}"
        try:
            from app.services.notification_service import (
                notification_service,
            )

            notification_service.automation_event(
                f"auto-entered {position.side} {symbol} "
                f"@ {position.entry_price} ({position.remaining_quantity})"
            )
        except Exception:  # noqa: BLE001 - alerts must never break trading
            pass
        return position

    # -------------------------------------------------
    # Auto management of open positions
    # -------------------------------------------------

    def _check_resting(self, symbol, decision):
        """Fill/timeout pass for the symbol's Stage 0 rest.

        Called from tick BEFORE manage so a fill arms the bracket on
        the same price that triggered it. A timeout cancels the rest
        and logs MISSED_OPPORTUNITY with the geometry the trial's
        would-have-been-PnL math needs (limit/stop/target + the price
        that ran away).
        """
        if symbol not in self.paper.engine.resting:
            return None
        price = decision.get("price")
        try:
            price = float(price)
        except (TypeError, ValueError):
            return None
        rest = self.paper.engine.resting.get(symbol)
        try:
            position = self.paper.engine.update_resting(symbol, price)
            if position is not None:
                self.last_action = (
                    f"maker rest filled {position.side} {symbol} "
                    f"@ {position.entry_price}"
                )
            return position
        except MakerRestCancelled as cancelled:
            # MakerRestCancelled subclasses ValueError, so it IS the
            # cancellation payload — its str is the timeout note and
            # the expired rest was already removed from the engine.
            PaperAutomation._rest_owner[rest.symbol] = self.paper.engine
            self._log_missed_opportunity(rest, price, str(cancelled))
            # Cooldown this exact level for one rest-timeout window:
            # the next tick's identical decision must not re-rest it.
            from time import monotonic

            self._rest_cooldown[
                (rest.symbol, round(rest.limit_price, 8))
            ] = monotonic() + (
                MAKER_REST_TIMEOUT_BARS * self.rest_cooldown_tick_seconds
            )
            self.last_action = f"maker rest timed out on {symbol}"
            return None

    @staticmethod
    def _log_missed_opportunity(rest, price, note=""):
        """MISSED_OPPORTUNITY row for an expired Stage 0 rest.

        Same fields the Stage 1 service writes (symbol/side/geometry/
        rest_seconds) plus the escape price, so the report computes
        would-have-been PnL identically across stages. The row goes to
        the same engine that owned the rest — in tests that is the
        real storage under test; in the app the singleton's engine.
        """
        owner = PaperAutomation._rest_owner.get(rest.symbol)
        storage = getattr(owner, "storage", None)
        if storage is None:
            return
        try:
            storage.save_event(
                {
                    "event": "MISSED_OPPORTUNITY",
                    "symbol": rest.symbol,
                    "side": rest.side,
                    "limit_price": rest.limit_price,
                    "price": price,
                    "strategy": rest.candidate.get("strategy", ""),
                    "stop_loss": rest.stop_loss,
                    "take_profit": rest.take_profit,
                    "bars_waited": rest.bars_waited,
                    "rest_seconds": rest.rest_seconds(),
                    "note": note,
                    "timestamp": utc_now(),
                }
            )
        except Exception:  # noqa: BLE001 - advisory row only
            pass

    # Rest symbol -> the automation instance whose engine owns it, so
    # _log_missed_opportunity (a staticmethod: instance state is gone
    # once the exception path runs) can still find the right storage.
    _rest_owner = {}

    def manage(self, symbol, decision):
        """
        Manage the open paper position for symbol per the decision's
        trade-management plan. Returns the closed position on an exit,
        else the still-open position (or None when nothing is open).

        Exits themselves are handled by the engine's update_price
        (SL/TP); this applies break-even, trailing, and partial exits,
        then closes the position if a full exit completed.
        """
        position = self.paper.engine.positions.get(symbol)
        if position is None:
            self.last_action = None
            return None

        side = position.side.value
        price = decision.get("price")
        try:
            price = float(price)
        except (TypeError, ValueError):
            self.last_action = None
            return position

        break_even = decision.get("break_even")
        trailing = decision.get("trailing_stop")
        partial = decision.get("partial_exit") or {}

        # 1. Partial exit at the first enabled target.
        targets = partial.get("targets") or [] if isinstance(partial, dict) else []
        for target in targets:
            trigger = target.get("price") if isinstance(target, dict) else None
            close_pct = target.get("close") if isinstance(target, dict) else None
            if (
                close_pct
                and position.remaining_quantity < position.quantity
            ):
                continue  # partial already taken; do not repeat
            # A partial that fires on the LOSS side of the position's
            # own entry locks in a loss: the decision managing this tick
            # is a FRESH decision, so its target can sit on the wrong
            # side of a position opened earlier (2026-10-06 XRPUSD short
            # took a 30% partial at 1.5078 above its 1.4941 entry).
            if (
                close_pct
                and _level_reached(side, trigger, price)
                and _on_profit_side(side, trigger, position.entry_price)
            ):
                fraction = min(float(close_pct) / 100.0, 0.99)
                qty = position.remaining_quantity * fraction
                try:
                    self.paper.engine.partial_exit(
                        symbol, qty, price, "PARTIAL_EXIT"
                    )
                    self.last_action = f"partial exit {close_pct}% at {price}"
                except (RuntimeError, ValueError) as error:
                    self.last_action = f"partial exit rejected: {error}"
                break

        # 2. Break-even stop.
        if (
            break_even is not None
            and not position.metadata.get("break_even_applied")
            and _level_reached(side, break_even, price)
            # The decision's break-even level is derived from the
            # CURRENT price (decision_engine passes entry=current_price),
            # so it reads as already reached on the first tick. Gate it
            # on the position's own +1R instead, measured from the stop
            # as opened.
            and _covered_initial_risk(
                side,
                position.entry_price,
                position.metadata.get("initial_stop_loss", position.stop_loss),
                price,
            )
        ):
            try:
                self.paper.engine.move_break_even(symbol)
                position.metadata["break_even_applied"] = True
                self.last_action = f"stop moved to fee-covered break-even ({position.stop_loss})"
            except (RuntimeError, ValueError) as error:
                self.last_action = f"break-even rejected: {error}"

        # 3. Trailing stop (only ever improves the stop).
        if trailing is not None:
            current = self.paper.engine.positions.get(symbol)
            if current is not None and _improves_stop(
                side, trailing, current.stop_loss
            ):
                try:
                    self.paper.engine.trail_stop(symbol, float(trailing))
                    self.last_action = f"stop trailed to {trailing}"
                except (RuntimeError, ValueError) as error:
                    self.last_action = f"trail rejected: {error}"

        # 4. Trailing take-profit (only ever EXTENDS the target).
        #    Positions are not capped by the target set at entry: once a
        #    trade has earned the activation multiple the target trails
        #    the running extreme, which is what the operator asked for on
        #    2026-10-09 — busy exits inside a fixed window have low win
        #    probability, so the trade is left room to work.
        trailing_tp = decision.get("trailing_take_profit")
        if trailing_tp is not None:
            current = self.paper.engine.positions.get(symbol)
            if current is not None and _improves_target(
                side, trailing_tp, current.take_profit
            ):
                try:
                    self.paper.engine.trail_target(symbol, float(trailing_tp))
                    self.last_action = f"target trailed to {trailing_tp}"
                except (RuntimeError, ValueError) as error:
                    self.last_action = f"target trail rejected: {error}"

        return self.paper.engine.positions.get(symbol)

    # -------------------------------------------------
    # Main tick — call once per terminal refresh
    # -------------------------------------------------

    def tick(self, decision, execution_mode):
        """
        One automation pass for the current symbol: manage the open
        position, then (when flat) evaluate auto-entry.
        """
        symbol = decision.get("symbol")
        if not symbol:
            return None

        self._check_resting(symbol, decision)
        self.manage(symbol, decision)

        # Surface the risk guard when it trips (edge-triggered by the
        # dedup window in the notification service).
        if self.entries_paused():
            try:
                from app.services.notification_service import (
                    notification_service,
                )

                notification_service.automation_event(
                    f"auto-entries PAUSED: "
                    f"{self.max_consecutive_losses} consecutive "
                    f"PAPER_SYSTEM losses",
                    "warning",
                )
            except Exception:  # noqa: BLE001
                pass

        if self.should_enter(decision, execution_mode):
            try:
                return self.enter(decision)
            except (RuntimeError, ValueError) as error:
                self.last_action = f"auto-entry rejected: {error}"
                return None
        return None
