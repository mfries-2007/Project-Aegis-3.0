"""Tick-level trailing stop + trailing take-profit on the demo path.

What is defended here (2026-10-10 operator order — scalp exits must
follow price instead of only riding a fixed TP/SL):

1. Trailing is ON by default, opt-out only, and mutually exclusive
   with the staged ladder (two writers racing one bracket).
2. The venue is touched ONLY when the pure-math plan improves a level
   by a full instrument tick — the quiet tick pays zero API calls.
3. Replacement is cancel + re-bracket at the same entry, never a
   market order; a failed cancel leaves the live bracket untouched.
4. A failed placement self-heals on the next tick instead of
   re-cancelling an id the venue has already forgotten.
"""

import json

import pytest

from app.services import demo_trading_service as module
from app.services.demo_trading_service import DemoTradingService


class FakeManager:
    def __init__(self, position_size=1):
        self.position_size = position_size
        self.cancels = []
        self.brackets = []
        self.fail_cancel = False
        self.fail_place = False
        self._product = 84

    @property
    def client(self):
        return self

    def _product_id(self, symbol):
        return self._product

    def get(self, path, params=None):
        if "positions" in path:
            return {"result": {"size": self.position_size}}
        return {"result": []}

    def place_market_order(self, symbol, side, lots, **kwargs):
        return {"order_id": 111, "state": "filled"}

    def place_bracket_order(self, symbol, side, lots, **kwargs):
        if self.fail_place:
            raise RuntimeError("venue down")
        self.brackets.append((symbol, side, lots, kwargs))
        return {"order_id": 300 + len(self.brackets), "state": "open"}

    def cancel_order(self, symbol, order_id, context=None):
        if self.fail_cancel:
            raise RuntimeError("cancel rejected")
        self.cancels.append((symbol, order_id))
        return {"order_id": order_id, "state": "cancelled"}


def make_service(monkeypatch, tmp_path, manager=None):
    from app.services import execution_safety_service as safety_module

    monkeypatch.setattr(
        safety_module.execution_safety_service, "is_armed", lambda: True
    )
    monkeypatch.setattr(
        safety_module.execution_safety_service, "is_engaged", lambda: False
    )
    monkeypatch.setattr(
        module, "DEMO_TRADES_PATH", tmp_path / "demo_trades.jsonl"
    )
    monkeypatch.delenv("AEGIS_DEMO_TRAILING", raising=False)
    monkeypatch.delenv("AEGIS_EXIT_LADDER", raising=False)
    service = DemoTradingService()
    if manager:
        service.set_manager(manager)
    # Balance reader stub: large enough that the margin-loss cap never
    # binds (cap distance = 0.5 x balance / qty would otherwise tighten
    # the stop on its own and pollute every expectation below).
    service._wallet_balance_fn = lambda: (lambda: 100_000.0)
    return service


def btc_state():
    return {
        "side": "BUY",
        "entry": 80_000.0,
        "initial_stop": 79_500.0,
        "stop_loss": 79_500.0,
        "take_profit": 81_000.0,
        "bracket_order_id": 222,
        "leverage": 20.0,
    }


class TestSwitches:
    def test_trailing_on_by_default(self, monkeypatch, tmp_path):
        service = make_service(monkeypatch, tmp_path)
        assert service.trailing_enabled() is True

    def test_env_opt_out(self, monkeypatch, tmp_path):
        service = make_service(monkeypatch, tmp_path)
        monkeypatch.setenv("AEGIS_DEMO_TRAILING", "0")
        assert service.trailing_enabled() is False

    def test_ladder_mutex(self, monkeypatch, tmp_path):
        """Ladder on => trailing off: both replace the same bracket."""
        service = make_service(monkeypatch, tmp_path)
        monkeypatch.setenv("AEGIS_EXIT_LADDER", "1")
        assert service.trailing_enabled() is False


class TestTrailMathWiring:
    def test_buy_trails_up_and_replaces_bracket(
        self, monkeypatch, tmp_path
    ):
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is not None
        assert note["status"] == "trailing"
        # Old legs cancelled, new bracket on the remaining size at the
        # SAME entry (limit_price=entry), reduce semantics kept.
        assert manager.cancels == [("BTCUSD", 222)]
        assert len(manager.brackets) == 1
        symbol, side, lots, kwargs = manager.brackets[0]
        assert symbol == "BTCUSD" and side == "SELL" and lots >= 1
        assert kwargs["limit_price"] == 80_000.0
        # trail_stop: 0.3% lock below the extreme (88,000 x 0.997).
        # trail_take_profit: extreme x 1.004 once past +1.5R.
        assert kwargs["stop_loss_price"] == pytest.approx(87_736.0)
        assert kwargs["take_profit_price"] == pytest.approx(88_352.0)
        assert kwargs["confirm_bracket"] is True
        # State moved with the venue.
        state = service._trails["BTCUSD"]
        assert state["stop_loss"] == pytest.approx(87_736.0)
        assert state["take_profit"] == pytest.approx(88_352.0)
        assert state["bracket_order_id"] == 301
        assert state["entry"] == 80_000.0
        assert state["initial_stop"] == 79_500.0

    def test_buy_trail_recorded_in_ledger(self, monkeypatch, tmp_path):
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        rows = [
            json.loads(line)
            for line in (tmp_path / "demo_trades.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        trail = [r for r in rows if r.get("event") == "TRAIL"]
        assert len(trail) == 1
        assert trail[0]["symbol"] == "BTCUSD"
        assert trail[0]["prior_stop"] == 79_500.0
        assert trail[0]["stop_loss"] == pytest.approx(87_736.0)
        assert trail[0]["take_profit"] == pytest.approx(88_352.0)
        assert trail[0]["order_id"] == 301
        assert trail[0]["initial_stop"] == 79_500.0

    def test_sell_trails_down(self, monkeypatch, tmp_path):
        manager = FakeManager(position_size=10)
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["XRPUSD"] = {
            "side": "SELL",
            "entry": 1.50,
            "initial_stop": 1.515,
            "stop_loss": 1.515,
            "take_profit": 1.47,
            "bracket_order_id": 555,
            "leverage": 10.0,
        }
        note = service._trail_position(
            manager,
            "XRPUSD",
            {"symbol": "XRPUSD", "price": 1.44},
            {"size": 10},
        )
        assert note is not None
        symbol, side, lots, kwargs = manager.brackets[0]
        assert side == "BUY"  # SELL position exits are BUY-side
        assert kwargs["stop_loss_price"] == pytest.approx(1.4443)
        assert kwargs["take_profit_price"] == pytest.approx(1.4342)
        # SELL: both levels only ever fall.
        assert kwargs["stop_loss_price"] < 1.515
        assert kwargs["take_profit_price"] < 1.47

    def test_no_move_touches_nothing(self, monkeypatch, tmp_path):
        """Price retrace below the trail level: plan proposes nothing,
        the venue sees zero calls, tick keeps managing."""
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 79_600.0},
            {"size": 1},
        )
        assert note is None
        assert manager.cancels == []
        assert manager.brackets == []
        assert service._trails["BTCUSD"]["stop_loss"] == 79_500.0

    def test_no_price_never_touches_venue(self, monkeypatch, tmp_path):
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        note = service._trail_position(
            manager, "BTCUSD", {"symbol": "BTCUSD"}, {"size": 1}
        )
        assert note is None
        assert manager.cancels == []
        assert manager.brackets == []

    def test_trailing_disabled_touches_nothing(self, monkeypatch, tmp_path):
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        monkeypatch.setenv("AEGIS_DEMO_TRAILING", "0")
        service._trails["BTCUSD"] = btc_state()
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is None
        assert manager.brackets == []


class TestFailureModes:
    def test_failed_cancel_keeps_old_bracket(self, monkeypatch, tmp_path):
        manager = FakeManager(position_size=1)
        manager.fail_cancel = True
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is None
        # No placement on top of a bracket we could not remove, and the
        # state keeps its old anchors so the next tick can retry.
        assert manager.brackets == []
        state = service._trails["BTCUSD"]
        assert state["bracket_order_id"] == 222
        assert state["stop_loss"] == 79_500.0

    def test_failed_place_self_heals_next_tick(
        self, monkeypatch, tmp_path
    ):
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        manager.fail_place = True
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is None
        # The old bracket WAS cancelled, and the id is cleared so the
        # retry does not re-cancel a forgotten order.
        assert manager.cancels == [("BTCUSD", 222)]
        assert service._trails["BTCUSD"]["bracket_order_id"] is None
        # Retry next tick: straight to placement, no second cancel.
        manager.fail_place = False
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is not None
        assert manager.cancels == [("BTCUSD", 222)]
        assert len(manager.brackets) == 1
        assert service._trails["BTCUSD"]["bracket_order_id"] == 301

    def test_trail_failed_row_written(self, monkeypatch, tmp_path):
        manager = FakeManager(position_size=1)
        manager.fail_place = True
        service = make_service(monkeypatch, tmp_path, manager)
        service._trails["BTCUSD"] = btc_state()
        service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        rows = [
            json.loads(line)
            for line in (tmp_path / "demo_trades.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        assert any(r.get("event") == "TRAIL_FAILED" for r in rows)


class TestRecovery:
    def _write_ledger(self, tmp_path):
        path = tmp_path / "demo_trades.jsonl"
        rows = [
            {
                "event": "ENTRY",
                "symbol": "BTCUSD",
                "side": "BUY",
                "order_id": 111,
                "state": "open",
                "entry": 80_000.0,
                "stop_loss": 79_500.0,
                "take_profit": 81_000.0,
            },
            {
                "event": "BRACKET",
                "symbol": "BTCUSD",
                "stop_loss": 79_500.0,
                "take_profit": 81_000.0,
            },
            {
                "event": "TRAIL",
                "symbol": "BTCUSD",
                "side": "BUY",
                "entry": 80_000.0,
                "price": 82_000.0,
                "initial_stop": 79_500.0,
                "stop_loss": 81_500.0,
                "take_profit": 82_328.0,
                "order_id": 400,
            },
        ]
        path.write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
        )

    def test_rebuilds_anchors_after_restart(self, monkeypatch, tmp_path):
        self._write_ledger(tmp_path)
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        # No in-memory state: the app restarted mid-position.
        assert service._trails == {}
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is not None
        # The latest TRAIL row's bracket was the one replaced.
        assert manager.cancels == [("BTCUSD", 400)]
        state = service._trails["BTCUSD"]
        assert state["stop_loss"] == pytest.approx(87_736.0)
        assert state["initial_stop"] == 79_500.0

    def test_closed_trade_never_trails(self, monkeypatch, tmp_path):
        path = tmp_path / "demo_trades.jsonl"
        path.write_text(
            json.dumps(
                {
                    "event": "ENTRY",
                    "symbol": "BTCUSD",
                    "side": "BUY",
                    "state": "closed",
                    "entry": 80_000.0,
                    "stop_loss": 79_500.0,
                    "take_profit": 81_000.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is None
        assert manager.brackets == []

    def test_no_bracket_row_means_no_recovery(self, monkeypatch, tmp_path):
        """A bracket attach we cannot prove never gets replaced."""
        path = tmp_path / "demo_trades.jsonl"
        path.write_text(
            json.dumps(
                {
                    "event": "ENTRY",
                    "symbol": "BTCUSD",
                    "side": "BUY",
                    "state": "open",
                    "entry": 80_000.0,
                    "stop_loss": 79_500.0,
                    "take_profit": 81_000.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        note = service._trail_position(
            manager,
            "BTCUSD",
            {"symbol": "BTCUSD", "price": 88_000.0},
            {"size": 1},
        )
        assert note is None
        assert manager.brackets == []


class TestEntryIntegration:
    def test_entry_bracket_seeds_trail_state(self, monkeypatch, tmp_path):
        """A full entry tick leaves the trail anchors behind."""
        manager = FakeManager(position_size=0)
        service = make_service(monkeypatch, tmp_path, manager)
        service._enabled = True
        decision = {
            "symbol": "BTCUSD",
            "execution_ready": True,
            "strategy": "Breakout",
            "side": "BUY",
            "entry": 80_000.0,
            "stop_loss": 79_500.0,
            "take_profit": 81_000.0,
            "price": 80_000.0,
        }
        result = service.tick(decision)
        assert result["status"] == "entered"
        state = service._trails.get("BTCUSD")
        assert state is not None
        assert state["side"] == "BUY"
        assert state["entry"] == 80_000.0
        assert state["initial_stop"] == 79_500.0
        assert state["stop_loss"] == 79_500.0
        assert state["take_profit"] == 81_000.0
        assert state["bracket_order_id"] == 301

    def test_flat_position_forgets_stale_anchors(
        self, monkeypatch, tmp_path
    ):
        manager = FakeManager(position_size=0)
        service = make_service(monkeypatch, tmp_path, manager)
        service._enabled = True
        service._trails["BTCUSD"] = btc_state()
        result = service.tick(
            {
                "symbol": "BTCUSD",
                "execution_ready": True,
                "side": "BUY",
                "entry": 80_000.0,
                "stop_loss": 79_500.0,
                "take_profit": 81_000.0,
                "price": 80_000.0,
            }
        )
        assert result["status"] == "entered"
        # Fresh entry reseeds the anchors — the old trade's levels are
        # gone even though the dict key was occupied before the tick.
        assert service._trails["BTCUSD"]["stop_loss"] == 79_500.0

    def test_managing_tick_trails_when_price_moved(
        self, monkeypatch, tmp_path
    ):
        manager = FakeManager(position_size=1)
        service = make_service(monkeypatch, tmp_path, manager)
        service._enabled = True
        service._tracked_symbol = "BTCUSD"
        service._trails["BTCUSD"] = btc_state()
        result = service.tick(
            {"symbol": "BTCUSD", "price": 88_000.0}
        )
        assert result["status"] == "trailing"
        assert len(manager.brackets) == 1
