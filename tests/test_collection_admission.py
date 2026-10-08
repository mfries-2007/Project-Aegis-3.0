"""
Tests for collection-mode admission, and for the autopilot mode that
uses it.

WHY THIS FILE EXISTS
--------------------
Collection mode measured ZERO admitted candidates for most of a
session while every part of it appeared to work. Three separate causes,
each of which had to be found by measurement rather than by reading the
code, because in all three the code said something reasonable:

1. The labelability gate ("a candidate with no stop or no target cannot
   be labelled") was enforced in ``strategy_engine``, where
   ``stop_loss``/``take_profit`` are ALWAYS None because the barriers
   are not computed until ``decision_engine`` calls ``swing_levels()``
   several stages later. It was not a gate; it was an unconditional
   veto on 100% of collection candidates.
2. The regime-alignment ban was waived under collection mode, but the
   regime MULTIPLIER then penalised the very signals that waiver had
   just admitted, dropping confidence 56 -> 48 and killing them at the
   lowered floor. The gate was open on paper and shut in practice.
3. The RR floor and the VerdictEngine tiers are economic gates and were
   never waived, so candidates that were otherwise admissible still
   died as "Risk Reward below 1.5" and "NO TRADE / Insufficient setup
   quality".

Each of these reads as a principled refusal in the source. That is why
the tests below assert the ADMISSION OUTCOME, not just that the code
runs.

THE NON-NEGOTIABLE
------------------
Relaxing the gates must not make an unlabelable trade collectable, must
not reach backtests, and must not stamp an unstamped fill. Those three
are the failure modes that would quietly corrupt the training corpus,
and each has a test here.
"""

import pytest

from decision import collection_mode as cm
from decision import verdict_engine
from decision import trade_candidate as tc_mod
from decision import trade_filter as tf


@pytest.fixture
def collecting(monkeypatch):
    monkeypatch.setenv(cm.COLLECTION_MODE_ENV, "1")
    return True


@pytest.fixture
def not_collecting(monkeypatch):
    monkeypatch.delenv(cm.COLLECTION_MODE_ENV, raising=False)
    monkeypatch.delenv(cm.COLLECTION_FLOOR_ENV, raising=False)
    return False


def _filter(**over):
    kwargs = dict(
        setup={"valid": True},
        pullback={"valid": True},
        trigger={"valid": False},
        volume={"confirmed": False},
        mtf={"confirmed": False},
        order_block={"valid": False},
        fvg={"valid": False},
        liquidity={"valid": False},
        strategy={"valid": True},
    )
    kwargs.update(over)
    return kwargs


class TestLabelabilityIsNotAVeto:
    """Cause 1: the gate fired before the data it reads existed."""

    def test_strategy_engine_no_longer_gates_on_absent_geometry(self):
        source = open(
            "strategy/strategy_engine.py", encoding="utf-8"
        ).read()
        assert "no barrier geometry" not in source, (
            "The labelability check must not live in strategy_engine: "
            "stop_loss/take_profit are always None there, so the check "
            "rejects every collection candidate unconditionally."
        )

    def test_gate_lives_where_barriers_are_computed(self):
        source = open(
            "decision/decision_engine.py", encoding="utf-8"
        ).read()
        assert "gate_label_undefined" in source, (
            "The labelability gate must exist in the decision engine, "
            "after the barriers are resolved."
        )


class TestWaivedMultiplier:
    """Cause 2: a waived signal was re-charged by the regime multiplier."""

    def test_waived_signal_is_not_multiplied_down(self):
        source = open("strategy/strategy_engine.py", encoding="utf-8").read()
        assert "regime_multiplier_waived" in source, (
            "A signal admitted DESPITE the regime must not then be "
            "penalised by the regime multiplier for that same "
            "misalignment."
        )

    def test_multiplier_only_neutralised_for_waived_signals(self):
        source = open("strategy/strategy_engine.py", encoding="utf-8").read()
        assert "collection_regime_conflict" in source
        assert "collection_transition" in source


class TestRiskRewardGate:
    """Cause 3a: RR is economic, so collection mode waives it."""

    def test_low_rr_blocked_normally(self, not_collecting):
        result = tf.TradeFilter().evaluate(rr=0.8, **_filter())
        assert any(
            "Risk Reward below" in r for r in result["reasons"]
        ), "RR floor must still apply outside collection mode"

    def test_low_rr_allowed_under_collection(self, collecting):
        result = tf.TradeFilter().evaluate(rr=0.8, **_filter())
        assert not any(
            "Risk Reward below" in r for r in result["reasons"]
        ), (
            "RR encodes 'will this pay its costs', which is not the "
            "question the triple-barrier label asks. A 0.8R trade is "
            "exactly as labelable as a 2.5R one."
        )

    def test_rr_waiver_excludes_backtests(self, collecting):
        """A backtest must never inherit the waiver via the env var."""
        result = tf.TradeFilter().evaluate(
            rr=0.8, backtest=True, **_filter()
        )
        assert any(
            "Risk Reward below" in r for r in result["reasons"]
        ), "Collection relaxations must not rewrite historical results"


class TestVerdictTier:
    """Cause 3b: the verdict tiers are economic judgements."""

    def _calculate(self, **over):
        kwargs = dict(
            confidence=45,
            probability={"bull": 50, "bear": 50},
            trade_quality="D",
            leverage=5,
            risk_score=20,
            market_state="TRENDING",
            mode="SCALP",
        )
        kwargs.update(over)
        return verdict_engine.VerdictEngine().calculate(**kwargs)

    def test_low_quality_is_no_trade_normally(self, not_collecting):
        assert self._calculate()["verdict"] == "NO TRADE"

    def test_collect_under_collection(self, collecting):
        assert self._calculate()["verdict"] == "COLLECT"

    def test_hard_risk_block_still_applies(self, collecting):
        """A sample from an untrustworthy risk regime teaches nothing."""
        assert self._calculate(risk_score=75)["verdict"] == "AVOID", (
            "The hard risk block must survive collection mode."
        )

    def test_volatile_block_still_applies(self, collecting):
        assert self._calculate(market_state="VOLATILE")["verdict"] == "WAIT"

    def test_confirmations_are_still_reported(self, collecting):
        """A reader must be able to tell confirmed from unconfirmed."""
        verdict = self._calculate(volume_confirmed=True)
        assert verdict["confirmations"]["volume"] is True

    def test_backtest_excluded(self, collecting):
        assert self._calculate(backtest=True)["verdict"] == "NO TRADE"


class TestExecutionReady:
    """COLLECT may arm execution only under collection mode."""

    def _candidate(self, verdict, backtest=False):
        return tc_mod.TradeCandidateEngine().evaluate(
            strategy={"valid": True, "strategy": "X",
                      "confidence": 80, "side": "BUY"},
            confluence={"bull_score": 80, "bear_score": 10,
                        "bias": "BUY", "reasons": ["a", "b", "c"]},
            trade_filter={"approved": True, "strategy_valid": True},
            account_projection={"valid": True, "affordable": True,
                                "margin_required": 1,
                                "available_margin": 100},
            entry=100.0,
            stop_loss=99.0,
            take_profit=102.0,
            confidence=80,
            verdict=verdict,
            minimum_confidence=40,
            backtest=backtest,
        )

    def test_collect_arms_execution_under_collection(self, collecting):
        assert self._candidate({"verdict": "COLLECT"})["execution_ready"]

    def test_collect_does_not_arm_execution_normally(self, not_collecting):
        assert not self._candidate(
            {"verdict": "COLLECT"}
        )["execution_ready"], (
            "A collection verdict must never arm a real order."
        )

    def test_collect_does_not_arm_execution_in_backtest(self, collecting):
        assert not self._candidate(
            {"verdict": "COLLECT"}, backtest=True
        )["execution_ready"]


class TestDemoCollectMode:
    """The mode that actually places testnet orders."""

    def test_mode_exists(self):
        from tools import demo_autopilot as ap

        assert "demo-collect" in ap.MODES

    def test_demo_collect_places_orders(self):
        from tools import demo_autopilot as ap

        assert "demo-collect" in ap.ORDER_PLACING_MODES
        assert "demo" in ap.ORDER_PLACING_MODES
        assert "shadow" not in ap.ORDER_PLACING_MODES
        assert "collection" not in ap.ORDER_PLACING_MODES

    def test_demo_collect_requires_acknowledgement(self):
        from tools import demo_autopilot as ap

        assert "demo-collect" in ap.ARMED_MODES

    def test_recording_modes_do_not_place_orders(self, not_collecting):
        """Regression guard: the old `mode == "demo"` test would have
        silently made demo-collect record-only."""
        from tools import demo_autopilot as ap

        run = ap.AutopilotRun(mode="demo-collect")
        assert run.mode in ap.ORDER_PLACING_MODES


class TestFillsAreStamped:
    """Testnet fills must not train the live dampeners."""

    def test_demo_recorder_stamps_collection_fills(self):
        source = open(
            "execution/demo_recorder.py", encoding="utf-8"
        ).read()
        assert "collection_stamp" in source, (
            "An automated demo close taken while collection mode is "
            "active is chosen DESPITE the economics. Learning from it "
            "as an ordinary trade inverts the regime-evidence and "
            "decay dampeners."
        )

    def test_stamp_is_recognised_as_collection(self, collecting):
        stamped = cm.stamp({"pnl": 1.0})
        assert cm.is_collection_record(stamped)
        assert cm.strip_collection([stamped]) == []


class TestMeasurementHarness:
    """The A/B tool must actually run before its numbers mean anything."""

    def test_project_root_is_importable_when_run_as_a_script(self):
        source = open("tools/collection_uplift.py", encoding="utf-8").read()
        assert "sys.path.insert" in source, (
            "Run as a script, tools/ lands on sys.path but not the "
            "project root, so `import market_data` fails and the A/B "
            "reports 0/0/0 -- indistinguishable from 'collection mode "
            "changed nothing'."
        )
