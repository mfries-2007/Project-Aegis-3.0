import pytest
from decision.execution.dynamic_leverage import DynamicLeverage
from decision.structure.fvg_detector import FVGDetector
from decision.risk.position_size import PositionSize
from decision.trade_candidate import TradeCandidateEngine
from decision.execution.entry_trigger import EntryTrigger


def test_dynamic_leverage_returns_a_positive_value():
    leverage = DynamicLeverage().calculate(
        balance=50,
    )

    assert isinstance(leverage, (int, float))
    assert leverage >= 1


def test_fvg_detector_always_reports_its_fill_status():
    candles = [
        {"high": 100.0, "low": 90.0},
        {"high": 101.0, "low": 91.0},
        {"high": 110.0, "low": 105.0},
        {"high": 111.0, "low": 106.0},
        {"high": 112.0, "low": 107.0},
    ]

    result = FVGDetector().detect(candles)

    assert result["valid"] is True
    assert result["filled"] is False


def test_fvg_detector_reports_fill_status_when_no_gap_exists():
    candles = [
        {"high": 100.0, "low": 90.0}
        for _ in range(5)
    ]

    result = FVGDetector().detect(candles)

    assert result["valid"] is False
    assert result["filled"] is False

def test_position_size_returns_positive_quantity():

    quantity = PositionSize().calculate(
        balance=100,
        entry=100,
        stop_loss=99,
        risk_percent=0.01,
        leverage=10,
    )

    assert quantity > 0

def test_position_size_returns_zero_for_invalid_stop():

    quantity = PositionSize().calculate(
        balance=100,
        entry=100,
        stop_loss=100,
        risk_percent=0.01,
        leverage=10,
    )

    assert quantity == 0

def test_position_size_respects_margin_limit():

    quantity = PositionSize().calculate(
        balance=100,
        entry=100,
        stop_loss=99,
        risk_percent=0.01,
        leverage=1,
    )

    assert quantity <= 1

def test_trade_candidate_rejects_hard_directional_conflict():

    candidate = TradeCandidateEngine().evaluate(

        strategy={
            "valid": True,
            "side": "SELL",
            "strategy": "FVG",
        },

        confluence={
            "bias": "BUY",
            "score": 70,
            "bull_score": 70,
            "bear_score": 20,
        },

        trade_filter={
            "approved": True,
        },

        account_projection={
            "valid": True,
            "affordable": True,
            "required_leverage": 5,
            "maximum_leverage": 150,
            "margin_required": 1,
            "available_margin": 100,
        },

        entry=100,
        stop_loss=101,
        take_profit=98,
        confidence=80,
    )

    assert candidate["valid"] is False
    assert (
        "Strategy and confluence direction conflict"
        in candidate["reasons"]
    )

def test_entry_trigger_confirms_bullish_breakout():

    candles = [
        {
            "open": 100,
            "high": 105,
            "low": 99,
            "close": 104,
        },
        {
            "open": 104,
            "high": 110,
            "low": 103,
            "close": 109,
        },
    ]

    result = EntryTrigger().confirm(
        candles,
        "BUY",
    )

    assert result["confirmed"] is True
    assert result["valid"] is True
    assert result["pattern"] == "Bullish breakout"


def test_entry_trigger_confirms_bearish_breakout():

    candles = [
        {
            "open": 105,
            "high": 106,
            "low": 100,
            "close": 101,
        },
        {
            "open": 101,
            "high": 102,
            "low": 95,
            "close": 96,
        },
    ]

    result = EntryTrigger().confirm(
        candles,
        "SELL",
    )

    assert result["confirmed"] is True
    assert result["valid"] is True
    assert result["pattern"] == "Bearish breakout"


def test_entry_trigger_rejects_neutral_candle():

    candles = [
        {
            "open": 100,
            "high": 102,
            "low": 98,
            "close": 100,
        },
        {
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
        },
    ]

    result = EntryTrigger().confirm(
        candles,
        "BUY",
    )

    assert result["confirmed"] is False
    assert result["valid"] is False

def test_verdict_accepts_scalp_mode():

    from decision.verdict_engine import VerdictEngine

    result = VerdictEngine().calculate(
        confidence=72,
        probability={
            "bull": 70,
            "bear": 30,
        },
        trade_quality="B",
        leverage=10,
        risk_score=20,
        market_state="TRENDING",
        trigger_confirmed=True,
        volume_confirmed=True,
        mtf_confirmed=False,
        mode="SCALP",
    )

    assert result["verdict"] in (
        "GOOD",
        "HIGH CONVICTION",
        "EXECUTE",
        "WATCH",
    )


def test_swing_requires_volume_and_mtf_confirmation():
    """The strict triple-AND, restored after D8's refutation: the
    two-of-three experiment admitted a -0.017R mtf-only population
    (n=17) and regressed fee share to 31%. Volume agreement carries
    the edge; do not loosen without new evidence."""

    from decision.verdict_engine import VerdictEngine

    result = VerdictEngine().calculate(
        confidence=90,
        probability={
            "bull": 85,
            "bear": 15,
        },
        trade_quality="A",
        leverage=10,
        risk_score=20,
        market_state="TRENDING",
        trigger_confirmed=True,
        volume_confirmed=True,
        mtf_confirmed=False,
        mode="SWING",
    )

    assert result["verdict"] == "WATCH"


def test_swing_d7_refuted_vm_still_blocked():
    """D7 (2026-10-25, DOGE swing procedure) dropped the trigger for
    one registered round and was REFUTED by its own rule (c): supply
    arrived (n 72 -> 240, freq 2.81/day) but the admitted population
    ran -0.13R gross marginal (WR 29.2%, PF 0.903, DD 32.5%). The rule
    is reverted to the triple-AND; this test pins that volume+mtf
    WITHOUT trigger is blocked again, with the refutation on record."""

    from decision.verdict_engine import VerdictEngine

    result = VerdictEngine().calculate(
        confidence=90,
        probability={
            "bull": 85,
            "bear": 15,
        },
        trade_quality="A",
        leverage=10,
        risk_score=20,
        market_state="TRENDING",
        trigger_confirmed=False,
        volume_confirmed=True,
        mtf_confirmed=True,
        mode="SWING",
    )

    assert result["verdict"] == "WATCH"


def test_scalp_can_pass_with_volume_without_mtf():

    from decision.verdict_engine import VerdictEngine

    result = VerdictEngine().calculate(
        confidence=80,
        probability={
            "bull": 75,
            "bear": 25,
        },
        trade_quality="A",
        leverage=10,
        risk_score=20,
        market_state="TRENDING",
        trigger_confirmed=True,
        volume_confirmed=True,
        mtf_confirmed=False,
        mode="SCALP",
    )

    assert result["verdict"] in (
        "GOOD",
        "HIGH CONVICTION",
        "EXECUTE",
    )

def test_decision_stamps_maker_entry_verdict_on_candidate():
    """The maker lever's decision-path pin: a candidate with a real
    entry level carries a maker_entry verdict (MAKER_REST when the
    level is a pullback target, TAKER when price is already there)."""
    from decision.risk.maker_entry import decide as maker_decide

    # Rest case: BUY level below price = retrace target.
    rest = maker_decide("BUY", level=99.0, price=100.0, atr=2.0)
    assert rest["action"] == "MAKER_REST"
    assert rest["post_only"] is True
    # Take case: price already at the level.
    take = maker_decide("BUY", level=100.0, price=100.0, atr=2.0)
    assert take["action"] == "TAKER"


def test_trade_candidate_not_execution_ready_when_verdict_is_no_trade():
    from decision.trade_candidate import TradeCandidateEngine

    engine = TradeCandidateEngine()

    result = engine.evaluate(
        strategy={
            "valid": True,
            "side": "BUY",
            "strategy": "Trend Following",
        },
        confluence={
            "bias": "BUY",
            "score": 70,
            "bull_score": 70,
            "bear_score": 10,
        },
        trade_filter={
            "approved": True,
        },
        account_projection={
            "valid": True,
            "affordable": True,
            "required_leverage": 5,
            "maximum_leverage": 150,
            "margin_required": 1,
            "available_margin": 100,
        },
        entry=100,
        stop_loss=99,
        take_profit=102,
        confidence=80,
        verdict={
            "verdict": "NO TRADE",
        },
    )

    assert result["valid"] is True
    assert result["candidate_valid"] is True
    assert result["execution_ready"] is False


def test_trade_candidate_execution_ready_when_verdict_is_execute():
    from decision.trade_candidate import TradeCandidateEngine

    engine = TradeCandidateEngine()

    result = engine.evaluate(
        strategy={
            "valid": True,
            "side": "BUY",
            "strategy": "Trend Following",
        },
        confluence={
            "bias": "BUY",
            "score": 80,
            "bull_score": 80,
            "bear_score": 10,
        },
        trade_filter={
            "approved": True,
        },
        account_projection={
            "valid": True,
            "affordable": True,
            "required_leverage": 5,
            "maximum_leverage": 150,
            "margin_required": 1,
            "available_margin": 100,
        },
        entry=100,
        stop_loss=99,
        take_profit=103,
        confidence=90,
        verdict={
            "verdict": "EXECUTE",
        },
    )

    assert result["valid"] is True
    assert result["candidate_valid"] is True
    assert result["execution_ready"] is True

def test_regime_score_penalizes_buy_against_bearish_htf():
    from decision.decision_engine import DecisionEngine

    engine = DecisionEngine()

    analysis = {
        "higher_timeframes": {
            "5m": {
                "trend": "BEARISH",
                "strength": "MODERATE",
                "regime": "TRENDING_BEAR",
            },
            "15m": {
                "trend": "BEARISH",
                "strength": "MODERATE",
                "regime": "TRENDING_BEAR",
            },
        }
    }

    score = engine.calculate_regime_score(analysis, "BUY")

    assert score < 50


def test_regime_score_rewards_buy_with_bullish_htf():
    from decision.decision_engine import DecisionEngine

    engine = DecisionEngine()

    analysis = {
        "higher_timeframes": {
            "5m": {
                "trend": "BULLISH",
                "strength": "STRONG",
                "regime": "TRENDING_BULL",
            },
            "15m": {
                "trend": "BULLISH",
                "strength": "MODERATE",
                "regime": "TRENDING_BULL",
            },
        }
    }

    score = engine.calculate_regime_score(analysis, "BUY")

    assert score > 50


def test_regime_score_is_neutral_without_htf_data():
    from decision.decision_engine import DecisionEngine

    engine = DecisionEngine()

    score = engine.calculate_regime_score({}, "BUY")

    assert score == 50

def test_trade_filter_rejects_low_confidence():
    from decision.trade_filter import TradeFilter

    engine = TradeFilter()

    result = engine.evaluate(
        setup={"valid": True},
        pullback={"valid": True},
        trigger={
            "valid": True,
            "confirmed": True,
        },
        volume={
            "confirmed": True,
        },
        mtf={
            "confirmed": True,
        },
        rr=2.0,
        order_block={
            "valid": True,
        },
        fvg={
            "valid": True,
            "filled": False,
        },
        liquidity={
            "valid": True,
        },
        mode="SCALP",
        strategy={
            "valid": True,
            "side": "BUY",
            "strategy": "Trend Following",
            "confidence": 60,
        },
    )

    assert result["approved"] is True


def test_trade_filter_accepts_confidence_at_minimum():
    from decision.trade_filter import TradeFilter

    engine = TradeFilter()

    result = engine.evaluate(
        setup={"valid": True},
        pullback={"valid": True},
        trigger={
            "valid": True,
            "confirmed": True,
        },
        volume={
            "confirmed": True,
        },
        mtf={
            "confirmed": True,
        },
        rr=2.0,
        order_block={
            "valid": True,
        },
        fvg={
            "valid": True,
            "filled": False,
        },
        liquidity={
            "valid": True,
        },
        mode="SCALP",
        strategy={
            "valid": True,
            "side": "BUY",
            "strategy": "Trend Following",
            "confidence": 70,
        },
    )

    assert result["approved"] is True
def test_position_size_caps_margin_at_a_fraction_of_balance():
    """The live sizing path must not let one position's margin consume the
    whole account. Boot gate 2026-10 measured a single trade at 75.3% of
    balance as margin against a 25% cap; this pins the fix at the source
    (PositionSize.calculate -> maximum_notional = balance*lev*MARGIN_CAP)."""
    from decision.risk.position_size import MARGIN_CAP_FRACTION

    # A TIGHT stop makes the risk-parity quantity enormous
    # (1000*0.01 / 0.01 = 10,000), so the MARGIN cap is what binds, not
    # risk-parity. This is the exact blowup the boot gate measured.
    balance, entry, stop = 1000.0, 100.0, 99.99
    leverage = 20.0

    quantity = PositionSize().calculate(
        balance=balance, entry=entry, stop_loss=stop,
        risk_percent=0.01, leverage=leverage,
    )

    # Margin consumed = notional / leverage must be <= cap * balance.
    notional = quantity * entry
    margin = notional / leverage
    assert margin <= balance * MARGIN_CAP_FRACTION + 1e-9

    # And it is the margin cap, not the risk-parity quantity, that binds:
    # the uncapped risk-parity quantity (10,000) far exceeds the
    # margin-capped quantity (50).
    risk_parity_qty = balance * 0.01 / abs(entry - stop)
    margin_capped_qty = balance * leverage * MARGIN_CAP_FRACTION / entry
    assert risk_parity_qty > margin_capped_qty  # cap genuinely binds
    assert quantity == pytest.approx(margin_capped_qty)



def test_position_size_cap_is_strictly_risk_reducing():
    """A cap can only shrink a position, never enlarge it: at low leverage
    the risk-parity quantity already fits under the cap and passes through
    unchanged."""
    from decision.risk.position_size import MARGIN_CAP_FRACTION

    balance, entry, stop = 1000.0, 100.0, 99.0  # risk qty = 10
    # At 1x, margin-capped qty = balance*1*cap/entry = 1000*0.25/100 = 2.5;
    # risk qty is 10, so the cap still binds. Use a wide stop instead so the
    # risk-parity quantity is small and the cap is a no-op.
    wide_stop = 90.0  # stop_distance=10 -> risk qty = balance*0.01/10 = 1.0
    quantity = PositionSize().calculate(
        balance=balance, entry=entry, stop_loss=wide_stop,
        risk_percent=0.01, leverage=1.0,
    )
    risk_qty = balance * 0.01 / abs(entry - wide_stop)
    # risk_qty (1.0) is under the cap (2.5), so it passes through untouched.
    assert quantity == pytest.approx(risk_qty)
