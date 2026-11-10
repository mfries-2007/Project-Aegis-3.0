"""Paper-trading automation tests: auto-entry, auto-management, guard."""

from paper_trading.engine import PaperTradingEngine
from paper_trading.storage import PaperTradeStorage
from app.services.paper_trading_service import PaperTradingService
from paper_trading.automation import PaperAutomation


def make_service(tmp_path):
    return PaperTradingService(
        fee_rate=0.0,
        storage_path=tmp_path / "trades.jsonl",
    )


def decision(symbol="BTCUSD", **overrides):
    base = {
        "symbol": symbol,
        "price": 60000,
        "execution_ready": True,
        "side": "BUY",
        "entry": 60000,
        "stop_loss": 59000,
        "take_profit": 62000,
        "position_size": 1,
        "recommended_leverage": 50,  # 1 lot margin = 60000*0.001/50 = $1.20
        "strategy": "Pullback",
        "confidence": 80,
        "timeframe": "1m",
        "trade_mode": "SCALP",
        "market_state": "TRENDING_BULL",
        "break_even": 61000,
        "trailing_stop": None,
        "partial_exit": {"enabled": True, "targets": []},
        "trade_management": {"status": "OPEN"},
        "indicators": {},
        "candles": [],
    }
    base.update(overrides)
    return base


def test_paper_service_uses_configured_account_fee_schedule_by_default(tmp_path):
    service = PaperTradingService(storage_path=tmp_path / "trades.jsonl")
    assert service.engine.fee_rate is None


def test_auto_entry_opens_system_position_when_ready(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    position = automation.tick(decision(), "PAPER")
    assert position is not None
    stored = service.engine.positions["BTCUSD"]
    assert (stored.metadata or {}).get("source") == "PAPER_SYSTEM"
    assert stored.quantity == 0.001  # one lot from the instrument spec


def test_auto_entry_requires_paper_mode_and_ready(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    assert automation.tick(decision(), "ANALYSIS") is None
    assert not service.engine.positions
    assert automation.tick(decision(execution_ready=False), "PAPER") is None
    assert not service.engine.positions


# ---------------------------------------------------------------
# PAPER_ACCRUAL_TIER (2026-09-27): trigger-confirmed WATCH
# candidates become PAPER_SYSTEM rows — the evidence-backed band
# (conf 70-79 net +9.08 over 89 backtest trades) that the
# production tiers otherwise hold at WATCH forever.
# ---------------------------------------------------------------


def _accrual_decision(**overrides):
    """A production-tier WATCH: valid candidate, entry confirmed by
    price, but the verdict held it (no execution_ready). Confidence 76
    sits in the evidence-backed 75-79 band (net +9.08, WR 33.7%)."""
    fields = {
        "execution_ready": False,
        "valid": True,
        "confidence": 76,
        "confirmations": {
            "trigger": True,
            "volume": True,
            "mtf": False,
        },
    }
    fields.update(overrides)
    return decision(**fields)


def test_accrual_tier_enters_trigger_confirmed_watch(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    position = automation.tick(_accrual_decision(), "PAPER")
    assert position is not None
    stored = service.engine.positions["BTCUSD"]
    assert (stored.metadata or {}).get("source") == "PAPER_SYSTEM"


def test_accrual_tier_requires_confirmation_stamp(tmp_path):
    """No stamp (older verdict shape) means the trigger was never
    proven — fail closed, never enter."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    d = _accrual_decision()
    del d["confirmations"]
    assert automation.tick(d, "PAPER") is None
    assert not service.engine.positions


def test_accrual_tier_requires_trigger(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    d = _accrual_decision(
        confirmations={"trigger": False, "volume": True, "mtf": True}
    )
    assert automation.tick(d, "PAPER") is None
    assert not service.engine.positions


def test_accrual_tier_requires_volume_stamp(tmp_path):
    """Volume confirmation is the edge carrier (2026-09-30 gate): the
    pooled archive shows 70+ volume-confirmed earns the same PnL as ALL
    75+ plain trades from a quarter of the trades. A candidate without
    the volume stamp is exactly the noise the gate exists to drop."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    d = _accrual_decision(
        confirmations={"trigger": True, "volume": False, "mtf": True}
    )
    assert automation.tick(d, "PAPER") is None
    assert not service.engine.positions


def test_accrual_tier_respects_confidence_floor(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    # Floor is 70 with trigger+volume stamps (2026-09-30 entry-quality
    # gate: the pooled archive priced 70+ volume-confirmed at PF 1.13
    # vs 1.04 plain — the stamp, not the raw floor, is the edge). Below
    # the floor is rejected even with a perfect stamp.
    assert automation.tick(_accrual_decision(confidence=60), "PAPER") is None
    assert not service.engine.positions
    assert automation.tick(_accrual_decision(confidence=69), "PAPER") is None
    assert not service.engine.positions


def test_accrual_tier_requires_valid_candidate(tmp_path):
    """valid=False means a structural gate failed (RR, margin) —
    the tier never overrides those."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    assert automation.tick(_accrual_decision(valid=False), "PAPER") is None
    assert not service.engine.positions


def test_execution_ready_entry_is_refused_below_the_admission_floor(
    tmp_path,
):
    """Parity with the engine's D11 admission gate.

    MEASURED 2026-10-27 15:50:22Z: the only paper trade of XRP step 8's
    first scored day was DOGE confidence 84 under the registered floor
    of 85. The gate (decision/automation_payload) refuses by clearing
    `valid`, but `execution_ready` is built before the gate runs, so the
    entry path received execution_ready=True / valid=False and opened --
    while backtesting counts that exact tick in
    open_refused_low_confidence. Both forms of the refusal must stop
    the entry: the explicit stamp, and a bare valid=False.
    """
    service = make_service(tmp_path)
    automation = PaperAutomation(service)

    # Form 1: the gate's own stamp.
    stamped = decision(
        valid=False,
        confidence=84,
        low_confidence_refused=True,
        min_entry_confidence=85.0,
    )
    assert automation.tick(stamped, "PAPER") is None
    assert not service.engine.positions

    # Form 2: valid False with no stamp (any other reason).
    invalid = decision(valid=False, confidence=91)
    assert automation.tick(invalid, "PAPER") is None
    assert not service.engine.positions

    # The stamp alone refuses even if `valid` were still True.
    stamp_only = decision(
        valid=True, confidence=84, low_confidence_refused=True
    )
    assert automation.tick(stamp_only, "PAPER") is None
    assert not service.engine.positions

    # And a clean execution-ready candidate is unaffected.
    good = automation.tick(decision(valid=True, confidence=84), "PAPER")
    assert good is not None
    assert "BTCUSD" in service.engine.positions


def test_auto_entry_skips_when_position_open(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    automation.tick(decision(), "PAPER")
    action = automation.tick(
        decision(side="SELL", entry=60000, stop_loss=61000, take_profit=59000),
        "PAPER",
    )
    assert action is None
    assert list(service.engine.positions) == ["BTCUSD"]


def test_loss_streak_guard_pauses_and_resets(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service, max_consecutive_losses=2)

    class FakePosition:
        def __init__(self, pnl):
            self.realized_pnl = pnl
            self.metadata = {"source": "PAPER_SYSTEM"}

    automation.note_closed(FakePosition(-5))
    assert not automation.entries_paused()
    automation.note_closed(FakePosition(-5))
    assert automation.entries_paused()
    assert automation.tick(decision(), "PAPER") is None
    # A system win resets the guard.
    automation.note_closed(FakePosition(7))
    assert not automation.entries_paused()


def test_three_loss_halt_counts_unique_trades_only(tmp_path):
    """One loss delivered three times is still ONE of the three lives.

    2026-10-12: a single XRPUSD position was journaled twice (store ids
    128/129, one signal id, one opened_at) and twice in the TradeLogger
    feed. Counted per delivery, one loss trips a 3-loss stop.
    """
    service = make_service(tmp_path)
    automation = PaperAutomation(service, max_consecutive_losses=3)

    class TrackedPosition:
        def __init__(self, pnl, position_id):
            self.realized_pnl = pnl
            self.metadata = {"source": "PAPER_SYSTEM"}
            self.id = position_id

    for _ in range(3):
        automation.note_closed(TrackedPosition(-5, "a4f1c9"))
    assert not automation.entries_paused()

    # Two more REAL losses do trip it.
    automation.note_closed(TrackedPosition(-5, "bb02e1"))
    automation.note_closed(TrackedPosition(-5, "cc71d0"))
    assert automation.entries_paused()


def test_the_paper_streak_counts_trades_not_duplicate_closes(tmp_path):
    """Duplicates interleaved with real losses must not short-circuit."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service, max_consecutive_losses=3)

    class TrackedPosition:
        def __init__(self, pnl, position_id):
            self.realized_pnl = pnl
            self.metadata = {"source": "PAPER_SYSTEM"}
            self.id = position_id

    automation.note_closed(TrackedPosition(-5, "t1"))
    automation.note_closed(TrackedPosition(-5, "t1"))
    automation.note_closed(TrackedPosition(-5, "t2"))
    assert not automation.entries_paused()
    automation.note_closed(TrackedPosition(-5, "t3"))
    assert automation.entries_paused()


def test_an_untracked_close_is_still_counted_every_time(tmp_path):
    """A stub with no id keeps the previous behaviour."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service, max_consecutive_losses=3)

    class StubPosition:
        def __init__(self, pnl):
            self.realized_pnl = pnl
            self.metadata = {"source": "PAPER_SYSTEM"}

    for _ in range(3):
        automation.note_closed(StubPosition(-5))
    assert automation.entries_paused()


def test_manage_applies_break_even_and_partial(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    automation.enter(decision())
    service.engine.prices["BTCUSD"] = 60000

    # Price reaches the break-even level: stop moves to entry.
    automation.manage(
        "BTCUSD",
        decision(price=61000, break_even=61000),
    )
    position = service.engine.positions["BTCUSD"]
    assert position.stop_loss == 60000
    assert position.metadata.get("break_even_applied") is True

    # First partial target: half the position exits, never repeated.
    plan = decision(
        price=61300,
        break_even=61000,
        partial_exit={
            "enabled": True,
            "targets": [{"price": 61300, "close": 50}],
        },
    )
    automation.manage("BTCUSD", plan)
    position = service.engine.positions["BTCUSD"]
    assert position.remaining_quantity == 0.0005

    automation.manage("BTCUSD", plan)
    assert service.engine.positions["BTCUSD"].remaining_quantity == 0.0005


def test_trailing_only_improves_stop(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    automation.enter(decision())

    automation.manage("BTCUSD", decision(price=60000, trailing_stop=59500))
    position = service.engine.positions["BTCUSD"]
    assert position.stop_loss == 59500

    # A worse stop is never applied.
    automation.manage("BTCUSD", decision(price=60000, trailing_stop=58000))
    assert service.engine.positions["BTCUSD"].stop_loss == 59500


def test_break_even_waits_for_the_trades_own_first_r(tmp_path):
    """The decision's break-even level is derived from the CURRENT price
    (decision_engine passes entry=current_price), so it reads as already
    reached on the first tick. Break-even must instead wait until the
    POSITION has covered its own initial risk (entry 60000, stop 59000 ->
    +1R at 61000). At 60500 (0.5R) the stop must not move."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    automation.enter(decision())
    service.engine.prices["BTCUSD"] = 60000

    automation.manage("BTCUSD", decision(price=60500, break_even=60500))
    position = service.engine.positions["BTCUSD"]
    assert position.stop_loss == 59000, "break-even fired before +1R"
    assert not position.metadata.get("break_even_applied")

    # At exactly +1R it is allowed to move to entry.
    automation.manage("BTCUSD", decision(price=61000, break_even=61000))
    position = service.engine.positions["BTCUSD"]
    assert position.stop_loss == 60000
    assert position.metadata.get("break_even_applied") is True


def test_partial_never_fires_on_the_loss_side_of_entry(tmp_path):
    """The decision managing a tick is a FRESH decision, so its partial
    target can sit on the wrong side of a position opened earlier. A 30%
    partial fired there locks in a loss (the 2026-10-06 XRPUSD short took
    one at 1.5078 above its 1.4941 entry). A loss-side target must never
    fire; a profit-side one still does."""
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    short = decision(
        side="SELL",
        entry=60000,
        stop_loss=61000,
        take_profit=58000,
        market_state="TRENDING_BEAR",
    )
    automation.enter(short)
    service.engine.prices["BTCUSD"] = 60000
    position = service.engine.positions["BTCUSD"]
    assert position.side.value == "SELL"

    # Target ABOVE a SELL entry = a loss level; must be refused.
    automation.manage(
        "BTCUSD",
        decision(
            side="SELL",
            entry=60000,
            stop_loss=61000,
            take_profit=58000,
            price=60500,
            partial_exit={
                "enabled": True,
                "targets": [{"price": 60500, "close": 50}],
            },
        ),
    )
    assert service.engine.positions["BTCUSD"].remaining_quantity == 0.001

    # Target BELOW the SELL entry = a profit level; it fires.
    automation.manage(
        "BTCUSD",
        decision(
            side="SELL",
            entry=60000,
            stop_loss=61000,
            take_profit=58000,
            price=59000,
            partial_exit={
                "enabled": True,
                "targets": [{"price": 59000, "close": 50}],
            },
        ),
    )
    assert service.engine.positions["BTCUSD"].remaining_quantity == 0.0005


def test_service_automation_flag_gates_tick(tmp_path):
    service = make_service(tmp_path)
    assert not service.automation_enabled()
    assert service.automation_tick(decision()) is None
    assert not service.engine.positions

    service.set_automation(True)
    assert service.automation_enabled()
    try:
        # PAPER accrual is mode-independent (2026-09-26 fix): the tick
        # no longer consults the operator's execution mode at all —
        # it must enter even while the operator sits in ANALYSIS/DEMO.
        service.execution_mode_snapshot = lambda: "ANALYSIS"
        service.automation_tick(decision())
        assert list(service.engine.positions) == ["BTCUSD"]
    finally:
        service.set_automation(False)


# ---------------------------------------------------------------
# Expectancy-scaled sizing: winners compound, unproven stays 1 lot.
# ---------------------------------------------------------------


def test_scaled_lots_unproven_strategy_stays_base(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    assert automation.scaled_lots("Donchian Breakout", 1) == 1


def test_scaled_lots_positive_expectancy_scales_up(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    strategy = "Donchian Breakout"
    # 12 closed trades, net positive → 2 lots.
    for i in range(12):
        service.engine.storage.save({
            "id": f"t{i}", "symbol": "BTCUSD", "side": "BUY",
            "status": "CLOSED", "strategy": strategy,
            "realized_pnl": 1.0 if i % 3 else -0.5,
            "opened_at": f"2026-09-27T0{i % 9}:00:00+00:00",
            "closed_at": f"2026-09-27T0{i % 9}:10:00+00:00",
        })
    assert automation.scaled_lots(strategy, 1) == 2


def test_scaled_lots_bleeding_strategy_never_scales(tmp_path):
    service = make_service(tmp_path)
    automation = PaperAutomation(service)
    strategy = "MACD Momentum"
    for i in range(15):
        service.engine.storage.save({
            "id": f"m{i}", "symbol": "BTCUSD", "side": "SELL",
            "status": "CLOSED", "strategy": strategy,
            "realized_pnl": -1.0,
            "opened_at": f"2026-09-27T0{i % 9}:00:00+00:00",
            "closed_at": f"2026-09-27T0{i % 9}:10:00+00:00",
        })
    assert automation.scaled_lots(strategy, 1) == 1
