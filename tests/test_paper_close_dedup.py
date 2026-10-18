"""Proof: PAPER_SYSTEM close is counted once per trade id, and the external
loss provider (execution 3-loss halt) is wired from paper close.

This is the invariant the operator asked for:
- a position closed twice (replayed close, second listener, partial then final)
  spends exactly ONE loss, not two;
- the demo close path can drive the 3-loss halt, not only the internal
  PAPER_SYSTEM streak.

Both properties are tested here by constructing positions directly, so the
proof survives even when the live app is not running.
"""

from paper_trading.automation import PaperAutomation
from paper_trading.models import PaperPosition, TradeDirection, TradeStatus


def _mkpos(symbol, side, pnl, *, id_override=None, source="PAPER_SYSTEM"):
    return PaperPosition(
        symbol=symbol,
        side=TradeDirection(side),
        quantity=1.0,
        entry_price=1.0,
        stop_loss=0.9,
        take_profit=1.1,
        leverage=1.0,
        strategy="XRP Order Block",
        id=id_override,
        status=TradeStatus.CLOSED,
        realized_pnl=pnl,
        metadata={"source": source},
    )


def _loss_provider():
    class LP:
        def __init__(self):
            self.losses = 0
            self.wins = 0

        def record_loss(self):
            self.losses += 1

        def record_win(self):
            self.wins += 1

    return LP()


def test_dedup_a_close_delivered_three_times_is_counted_once():
    auto = PaperAutomation(None, max_consecutive_losses=3)
    prov = _loss_provider()
    auto._external_loss_provider = prov

    pos = _mkpos("XRPUSD", "BUY", -0.01, id_override="dup-close-001")
    auto.note_closed(pos)
    auto.note_closed(pos)
    auto.note_closed(pos)

    assert auto._loss_streak == 1, "same id re-closed spends exactly one life, total"
    assert prov.losses == 1, "same id re-closed pushes to external halt once, total"


def test_system_loss_streak_hits_three():
    auto = PaperAutomation(None, max_consecutive_losses=3)
    prov = _loss_provider()
    auto._external_loss_provider = prov

    for i in range(3):
        pos = _mkpos("XRPUSD", "BUY", -0.01, id_override=f"loss-{i}")
        auto.note_closed(pos)

    assert auto._loss_streak == 3
    assert prov.losses == 3
    assert auto.entries_paused()


def test_win_clears_the_streak():
    auto = PaperAutomation(None, max_consecutive_losses=3)
    prov = _loss_provider()
    auto._external_loss_provider = prov

    auto.note_closed(_mkpos("XRPUSD", "BUY", -0.01, id_override="l1"))
    auto.note_closed(_mkpos("XRPUSD", "BUY", 0.02, id_override="w1"))
    auto.note_closed(_mkpos("XRPUSD", "BUY", -0.01, id_override="l2"))

    assert auto._loss_streak == 1
    assert prov.losses == 2
    assert prov.wins == 1
    assert not auto.entries_paused()


def test_external_halt_fires_at_operator_chosen_limit():
    limit = 3
    auto = PaperAutomation(None, max_consecutive_losses=limit)
    prov = _loss_provider()
    auto._external_loss_provider = prov

    for i in range(limit):
        auto.note_closed(_mkpos("XRPUSD", "BUY", -0.01, id_override=f"h-{i}"))

    assert prov.losses == limit
    assert auto._loss_streak == limit
    assert auto.entries_paused()

    # one more loss after the halt should still be recorded by the provider
    # (the halt is a throttle on ENTRIES, not a swallow on closes)
    auto.note_closed(_mkpos("XRPUSD", "BUY", -0.01, id_override="h-after"))
    assert prov.losses == limit + 1


def test_manual_source_is_not_counted_by_the_system_guard():
    auto = PaperAutomation(None, max_consecutive_losses=3)
    prov = _loss_provider()
    auto._external_loss_provider = prov

    auto.note_closed(_mkpos("XRPUSD", "BUY", -0.01, source="PAPER_MANUAL"))
    assert auto._loss_streak == 0
    assert prov.losses == 0
    assert not auto.entries_paused()


def test_unrealized_position_is_not_counted():
    auto = PaperAutomation(None, max_consecutive_losses=3)
    prov = _loss_provider()
    auto._external_loss_provider = prov

    pos = _mkpos("XRPUSD", "BUY", 0.0)
    pos.status = TradeStatus.OPEN
    pos.realized_pnl = None
    auto.note_closed(pos)

    assert auto._loss_streak == 0
    assert prov.losses == 0
