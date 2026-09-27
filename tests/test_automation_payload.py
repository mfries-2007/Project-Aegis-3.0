"""The automation payload: the seam between decision and execution.

The maker-entry verdict was once stamped onto the candidate but never
carried in the tick payload — the live maker loop saw nothing while
unit tests passed. These tests pin the payload contract: every field an
automation consumer reads survives the projection, especially
maker_entry.
"""

from decision.automation_payload import automation_decision


def _analysis():
    return {"symbol": "BTCUSD", "timeframe": "5m", "trade_mode": "SCALP"}


def _decision():
    return {
        "position_size": 0.001,
        "recommended_leverage": 5,
        "leverage": 5,
        "strategy": "FVG",
        "confidence": 72,
        "market_state": "TRENDING",
        "risk": {"score": 30},
        "risk_score": 30,
        "break_even": True,
        "trailing_stop": False,
        "partial_exit": None,
        "trade_management": {"move": "be"},
    }


def _candidate():
    return {
        "execution_ready": True,
        "side": "BUY",
        "entry": 99_500.0,
        "stop_loss": 99_000.0,
        "take_profit": 101_000.0,
        "maker_entry": {
            "action": "MAKER_REST",
            "post_only": True,
            "limit_price": 99_500.0,
            "reason": "level below price: rest post-only",
        },
    }


def test_tick_payload_carries_maker_verdict():
    payload = automation_decision(
        _analysis(), _decision(), _candidate(), 99_800.0
    )

    # The maker rest loop reads exactly this: the verdict object with
    # action + limit_price, on a candidate whose verdict was MAKER_REST.
    assert payload["maker_entry"] == _candidate()["maker_entry"]
    assert payload["maker_entry"]["action"] == "MAKER_REST"
    assert payload["maker_entry"]["limit_price"] == 99_500.0


def test_payload_fields_the_consumers_read_survive():
    payload = automation_decision(
        _analysis(), _decision(), _candidate(), 99_800.0
    )

    # demo_trading_service.tick reads these to place and bracket orders.
    assert payload["execution_ready"] is True
    assert payload["side"] == "BUY"
    assert payload["entry"] == 99_500.0
    assert payload["stop_loss"] == 99_000.0
    assert payload["take_profit"] == 101_000.0
    assert payload["symbol"] == "BTCUSD"
    assert payload["price"] == 99_800.0
    assert payload["strategy"] == "FVG"
    # paper_trading_service.automation_tick reads these for management.
    assert payload["break_even"] is True
    assert payload["trade_management"] == {"move": "be"}


def test_maker_entry_absent_when_candidate_has_no_verdict():
    candidate = _candidate()
    del candidate["maker_entry"]

    payload = automation_decision(_analysis(), _decision(), candidate, 1.0)

    assert payload["maker_entry"] is None


def test_tick_payload_carries_valid_and_confirmations():
    """The paper-accrual tier reads valid + confirmations from the
    payload; the fields must survive the projection like maker_entry
    did (the dead-seam class this file exists to pin)."""
    candidate = _candidate()
    candidate["valid"] = True
    candidate["confirmations"] = {
        "trigger": True,
        "volume": True,
        "mtf": False,
    }

    payload = automation_decision(
        _analysis(), _decision(), candidate, 99_800.0
    )

    assert payload["valid"] is True
    assert payload["confirmations"]["trigger"] is True
    assert payload["confirmations"]["mtf"] is False


def test_verdict_engine_stamps_confirmations_on_watch():
    """The stamp originates in the verdict engine: a WATCH verdict —
    the class the accrual tier exists to catch — must carry what was
    confirmed, otherwise the tier has nothing to read."""
    from decision.verdict_engine import VerdictEngine

    verdict = VerdictEngine().calculate(
        76,
        {"bull": 65, "bear": 35},
        "B",
        5,
        30,
        "TRENDING",
        trigger_confirmed=False,
        volume_confirmed=True,
        mtf_confirmed=False,
        mode="SCALP",
    )

    assert verdict["verdict"] == "WATCH"
    assert verdict["confirmations"] == {
        "trigger": False,
        "volume": True,
        "mtf": False,
    }
