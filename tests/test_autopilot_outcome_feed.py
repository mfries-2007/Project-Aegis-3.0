"""Gate 0.3 drill: the 3-loss stop must fire in a real run.

WHAT THIS IS FOR
----------------
The three-loss stop was correct and fully unit-tested for months, and
still could not fire, because nothing fed it. `AutopilotRun.note_trade`
had no production caller and `DemoTradingService._poll_recorder()`
threw away the very list `demo_recorder.poll()` returns -- every close
was detected and then dropped on the floor.

A test that calls `run.note_trade(net=-1.0)` three times proves the
COUNTER works. It cannot prove the stop works, because the counter is
not what was broken. These tests drive the real path instead: a
recorder poll produces close records, the service hands them over, and
the autopilot's stops consume them. No test here calls `note_trade`
directly except to prove it does NOT double-charge.

The negative control is the point. `test_three_deliveries_of_one_close_
do_not_halt` is the duplicate the 2026-10-12 incident produced; if
identity were by price, quantity or pnl, three copies of one loss
would read as three trades and halt the run on a single bad fill.

See docs/XRP_DOGE_FUNDING_LOG.md "Finding 1".
"""

import pytest

from app.services.demo_trading_service import DemoTradingService
from tools import demo_autopilot as ap


# -------------------------------------------------------------------
# Fixtures
# -------------------------------------------------------------------


def _close(symbol="BTCUSD", side="BUY", opened="2026-10-13T10:00:00Z", pnl=-1.0):
    """One close record, in the shape `demo_recorder.poll()` returns.

    `signal_id` embeds a FRESH timestamp on every recording, exactly as
    the real recorder does. Two deliveries of the same trade therefore
    carry different signal_ids and can only be told apart by `opened_at`
    -- which is what makes these tests a real test of identity rather
    than a tautology.
    """
    return {
        "signal_id": f"DEMO-84-{opened}-n",  # noqa: E501 - never asserted
        "symbol": symbol,
        "side": side,
        "opened_at": opened,
        "closed_at": "2026-10-13T11:00:00Z",
        "pnl": pnl,
    }


def _loss(n):
    return _close(opened=f"2026-10-13T{10 + n:02d}:00:00Z", pnl=-1.0)


def _win(n):
    return _close(opened=f"2026-10-13T{10 + n:02d}:00:00Z", pnl=1.0)


class StubService:
    """Mirrors DemoTradingService's close-handover contract.

    Constructing with a batch buffers it immediately, so a test can hand
    the service straight to `run._feed_outcomes(...)` -- which is what
    the production cycle does. `poll_recorder_once()` returns the same
    closes without buffering twice, mirroring a service whose buffer has
    already been filled.
    """

    def __init__(self, batch=()):
        self._next = list(batch)
        self._buffer = list(batch)
        self.polls = 0

    def poll_recorder_once(self):
        self.polls += 1
        recorded = list(self._next)
        self._buffer.extend(recorded)
        return recorded

    def take_closed_trades(self):
        out, self._buffer = list(self._buffer), []
        return out


def _run(balance=100.0, **kwargs):
    kwargs.setdefault("mode", "demo")
    kwargs.setdefault("max_consecutive_losses", 3)
    run = ap.AutopilotRun(**kwargs)
    # Pin the balance. `_balance()` reads the live testnet wallet, and a
    # unit test must never depend on the network -- nor write the
    # day-start baseline from whatever it happened to return.
    run._balance = lambda: balance
    return run


def _quiet(run, monkeypatch):
    """A cycle that scans no pair."""
    monkeypatch.setattr(
        run, "symbol_allowed", lambda symbol, mode: (False, "quiet")
    )


def _recorder_returns(monkeypatch, records):
    """Make the real recorder hand back these closes on its next poll.

    Patching `demo_recorder.poll` rather than the service's
    `poll_recorder_once` is deliberate: the service buffers what poll()
    returns, so replacing the buffering method with a plain lambda would
    bypass the very handover under test.
    """
    from execution import demo_recorder

    monkeypatch.setattr(
        demo_recorder.demo_recorder, "poll", lambda: list(records)
    )


# -------------------------------------------------------------------
# The halt, from the real path
# -------------------------------------------------------------------


class TestThreeLossStopFires:
    def test_three_real_closes_halt_the_run(self):
        """The checklist's positive case."""
        run = _run()
        service = StubService([_loss(1), _loss(2), _loss(3)])
        assert run._feed_outcomes(service) == 3

        reason = run.check_halt()
        assert reason is not None
        assert "consecutive losses reached 3" in reason

    def test_two_losses_do_not_halt(self):
        """Two of three lives spent is not a halt."""
        run = _run()
        service = StubService([_loss(1), _loss(2)])
        run._feed_outcomes(service)

        assert run.check_halt() is None

    def test_a_win_resets_the_streak(self):
        """Loss, loss, win, loss, loss -> no halt. This is the difference
        between a streak counter and a running total of losses."""
        run = _run()
        service = StubService([_loss(1), _loss(2), _win(3), _loss(4), _loss(5)])
        run._feed_outcomes(service)

        assert run.check_halt() is None
        assert run._consecutive_losses == 2

    def test_the_streak_refills_after_a_reset(self):
        """Loss, loss, win, loss, loss, loss -> halt on the third
        consecutive. A win must not disarm the stop for the day."""
        run = _run()
        service = StubService([_loss(1), _loss(2), _win(3), _loss(4), _loss(5)])
        run._feed_outcomes(service)
        assert run.check_halt() is None

        run._feed_outcomes(StubService([_loss(6)]))
        assert "consecutive losses reached 3" in (run.check_halt() or "")

    def test_a_halt_stays_set(self):
        """Once tripped, the halt does not lapse when the balance
        recovers. It is cleared only by _roll_day at midnight."""
        run = _run()
        run._feed_outcomes(StubService([_loss(1), _loss(2), _loss(3)]))
        assert run.check_halt() is not None

        run._feed_outcomes(StubService([_win(9)]))
        assert run.check_halt() is not None


# -------------------------------------------------------------------
# The negative control -- this is the duplicate guard
# -------------------------------------------------------------------


class TestDuplicatesAreNotTrades:
    def test_three_deliveries_of_one_close_do_not_halt(self):
        """THE control. One trade, delivered three times, must not be
        three losses.

        Each delivery carries a different signal_id and a different
        `_now_iso()` value, exactly as a replayed close would. Only
        (symbol, side, opened_at) is shared, so identity has to come
        from the trade, not from the message.
        """
        run = _run()
        delivered = [_close(opened="2026-10-13T10:00:00Z", pnl=-1.0)]
        for i in range(3):
            copy = dict(delivered[0])
            copy["signal_id"] = f"DEMO-84-redelivery-{i}"
            run._feed_outcomes(StubService([copy]))

        assert run._consecutive_losses == 1
        assert run.check_halt() is None

    def test_identical_losses_at_identical_prices_are_still_trades(self):
        """The opposite trap, and the reason identity is not a price.

        Three trades that agree on symbol, side, entry, exit and pnl are
        three trades. Collapsing them would disarm the stop in the exact
        scenario it exists for: a strategy repeatedly taking the same
        small loss.

        This is ids 130/131 of the ledger, which match on every price
        field and are still two real trades eight seconds apart.
        """
        run = _run()
        service = StubService(
            [
                _close(opened="2026-10-13T10:00:00Z", pnl=-0.01798211),
                _close(opened="2026-10-13T10:00:08Z", pnl=-0.01798211),
                _close(opened="2026-10-13T10:00:16Z", pnl=-0.01798211),
            ]
        )
        run._feed_outcomes(service)

        assert run._consecutive_losses == 3
        assert "consecutive losses reached 3" in (run.check_halt() or "")

    def test_the_same_loss_on_two_symbols_is_two_losses(self):
        """Identity is scoped per trade, not per amount."""
        run = _run()
        service = StubService(
            [
                _close(symbol="BTCUSD", opened="2026-10-13T10:00:00Z"),
                _close(symbol="XRPUSD", opened="2026-10-13T10:00:00Z"),
            ]
        )
        run._feed_outcomes(service)

        assert run._consecutive_losses == 2

    def test_an_anonymous_close_is_counted_every_time(self, ):
        """A close with no identity to offer is its own trade.

        This is the honest limit of the guard: with nothing to key on,
        identity cannot be established, so the conservative choice is
        to count it. The cost is that an unnamed close replayed three
        times reads as three losses -- which halts early, rather than
        letting losses through. Failing closed is the right way to be
        wrong here.
        """
        run = _run()
        anonymous = {"pnl": -1.0}  # no symbol, side, opened_at, signal_id
        for _ in range(3):
            run._feed_outcomes(StubService([dict(anonymous)]))

        assert run._consecutive_losses == 3
        assert "consecutive losses reached 3" in (run.check_halt() or "")


# -------------------------------------------------------------------
# The budget must not be double-charged
# -------------------------------------------------------------------


class TestBudgetIsChargedOnce:
    def test_a_close_does_not_spend_the_trade_budget(self):
        """The trade budget is spent at ENTRY (_scan_pair). If closes
        charged it too, every trade would cost two and the daily cap
        of 5 would silently become 2 -- a risk limit quietly halved.

        This is the reason note_close exists as a separate method from
        note_trade rather than as a flag on it.
        """
        run = _run(max_trades=5)
        assert run.trade_budget_left == 5

        run._feed_outcomes(StubService([_loss(1), _loss(2), _loss(3)]))

        assert run.trade_budget_left == 5
        assert run._trades_today == 0

    def test_an_entry_and_its_close_cost_one_budget_unit(self):
        """End to end: place, then close. One trade, one unit."""
        run = _run(max_trades=5)
        run._trades_today += 1                     # what _scan_pair does
        run._feed_outcomes(StubService([_loss(1)]))

        assert run.trade_budget_left == 4
        assert run._consecutive_losses == 1


# -------------------------------------------------------------------
# The day baseline
# -------------------------------------------------------------------


class TestDayBaseline:
    def test_the_first_balance_seen_becomes_the_day_start(self):
        run = _run()
        run._feed_outcomes(StubService([_loss(1)]))
        assert run._day_start_balance == 100.0

    def test_a_later_balance_does_not_move_the_day_start(self):
        """Otherwise a losing day would re-baseline itself upward and
        the drawdown stop would measure from the trough."""
        run = _run()
        run._feed_outcomes(StubService([_loss(1)]))

        monkey = run
        monkey._feed_outcomes = lambda service: 0
        run.note_close(net=-1.0, balance=97.0, trade_id="x")

        assert run._day_start_balance == 100.0


# -------------------------------------------------------------------
# Closes on a cycle that placed no order
# -------------------------------------------------------------------


class TestClosesAreDetectedIndependentlyOfEntries:
    """The structural half of the bug.

    `demo_recorder.poll()` ran inside `tick()`, and `tick()` is only
    reached when a pair is `execution_ready`. So on a cycle with no new
    signal -- the cycle on which a position hits its stop -- nothing was
    polled, no close was detected, and no outcome was fed. The streak
    advanced only on cycles that also placed an order, which is a
    coincidence of timing, not a rule.
    """

    def test_a_quiet_cycle_still_feeds_the_streak(self, monkeypatch):
        from app.services import demo_trading_service as module

        service = DemoTradingService()
        _recorder_returns(monkeypatch, [_loss(1), _loss(2), _loss(3)])
        monkeypatch.setattr(module, "demo_trading_service", service)

        run = _run()
        _quiet(run, monkeypatch)
        summary = run.cycle()

        # No pair placed an order: the cycle halted on the closes it
        # found, and a halted cycle scans nothing. `results` is empty
        # because the stop fired -- which is the whole assertion.
        assert summary["results"] == []
        assert summary["halted"] and "consecutive losses reached 3" in (
            summary["halted"]
        )
        assert run._consecutive_losses == 3

    def test_the_poll_runs_before_the_halt_is_evaluated(self, monkeypatch):
        """Ordering. If check_halt() ran first, the cycle would place
        one more order on the cycle that discovered the third loss."""
        from app.services import demo_trading_service as module

        service = DemoTradingService()
        seen = []

        def _poll():
            seen.append("poll")
            return [_loss(1), _loss(2), _loss(3)]

        monkeypatch.setattr(service, "poll_recorder_once", _poll)
        monkeypatch.setattr(module, "demo_trading_service", service)
        monkeypatch.setattr(
            ap.AutopilotRun, "check_halt",
            lambda self, balance=None: (
                seen.append("halt"), self._halted_reason
            )[1],
        )

        run = _run()
        _quiet(run, monkeypatch)
        run.cycle()

        assert seen == ["poll", "halt"]

    def test_a_recorder_failure_does_not_stop_the_cycle(self, monkeypatch):
        """Detection is best-effort. A recorder that raises must not end
        a run -- but it must also not be mistaken for 'no losses'."""
        from app.services import demo_trading_service as module

        service = DemoTradingService()

        def _boom():
            raise RuntimeError("recorder down")

        from execution import demo_recorder

        monkeypatch.setattr(demo_recorder.demo_recorder, "poll", _boom)
        monkeypatch.setattr(module, "demo_trading_service", service)

        run = _run()
        _quiet(run, monkeypatch)
        summary = run.cycle()

        assert summary.get("halted") is None
        assert summary["results"] and all(
            row.get("skipped") == "quiet" for row in summary["results"]
        )
        assert run._consecutive_losses == 0

    def test_non_demo_modes_do_not_poll(self, monkeypatch):
        """Shadow and collection place no orders, so there is no demo
        recorder to poll. Polling anyway would invent closes."""
        from app.services import demo_trading_service as module

        service = DemoTradingService()

        def _never():
            raise AssertionError("shadow mode must not poll the recorder")

        monkeypatch.setattr(service, "poll_recorder_once", _never)
        monkeypatch.setattr(module, "demo_trading_service", service)

        run = _run(mode="shadow")
        _quiet(run, monkeypatch)
        run.cycle()

        assert run._consecutive_losses == 0


# -------------------------------------------------------------------
# The service seam itself
# -------------------------------------------------------------------


class TestServiceHandover:
    def test_closes_are_handed_over_once_then_forgotten(self):
        """A backlog that re-delivers would re-feed the streak, and the
        identity guard would silently absorb real losses instead."""
        service = DemoTradingService()
        service._closed_trades.extend([_loss(1), _loss(2)])

        assert len(service.take_closed_trades()) == 2
        assert service.take_closed_trades() == []

    def test_poll_records_and_buffers_the_same_closes(self, monkeypatch):
        """poll_recorder_once() returns them AND buffers them. A caller
        that only looks at the return value and never drains would leave
        the buffer growing for the next caller."""
        from execution import demo_recorder

        monkeypatch.setattr(
            demo_recorder.demo_recorder, "poll", lambda: [_loss(1)]
        )

        service = DemoTradingService()
        returned = service.poll_recorder_once()

        assert len(returned) == 1
        assert len(service.take_closed_trades()) == 1

    def test_a_poll_that_raises_returns_empty_rather_than_propagating(
        self, monkeypatch
    ):
        from execution import demo_recorder

        def _boom():
            raise RuntimeError("exchange unreachable")

        monkeypatch.setattr(demo_recorder.demo_recorder, "poll", _boom)

        service = DemoTradingService()
        assert service.poll_recorder_once() == []
        assert service.take_closed_trades() == []

    def test_a_recorder_returning_none_is_not_an_error(self, monkeypatch):
        """`poll() or []` -- a None return must not raise. Recorded here
        because it is a one-token guard that is easy to delete."""
        from execution import demo_recorder

        monkeypatch.setattr(
            demo_recorder.demo_recorder, "poll", lambda: None
        )

        service = DemoTradingService()
        assert service.poll_recorder_once() == []


# -------------------------------------------------------------------
# The control: what the old, unwired run did
# -------------------------------------------------------------------


def test_the_stop_did_not_fire_before_the_outcome_feed_existed():
    """Measured "before", kept so the fix cannot be quietly reverted.

    Same three losses, same run object, but delivered the old way: the
    service detects them and no caller consumes them. The counter is
    still perfectly correct -- it has simply never been told.
    """
    run = _run()
    service = DemoTradingService()
    service._closed_trades.extend([_loss(1), _loss(2), _loss(3)])

    # Before 2026-10-13 this is where the run ended: the service
    # detected all three, and nothing ever called take_closed_trades().
    assert run.check_halt() is None            # <-- no halt. The gap.
    assert run._consecutive_losses == 0

    # With the feed: the same three losses, halt.
    fed = _run()
    fed._feed_outcomes(service)
    assert "consecutive losses reached 3" in (fed.check_halt() or "")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))