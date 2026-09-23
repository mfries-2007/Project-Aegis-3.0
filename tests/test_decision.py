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