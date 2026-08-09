from decision.execution.dynamic_leverage import DynamicLeverage
from decision.structure.fvg_detector import FVGDetector


def test_dynamic_leverage_returns_a_positive_integer():
    leverage = DynamicLeverage().calculate(
        confidence=50,
        risk_score=50,
        market_state="RANGING",
    )

    assert isinstance(leverage, int)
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
