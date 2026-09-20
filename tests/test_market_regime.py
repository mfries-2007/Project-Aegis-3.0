"""Regime classifier priority: CHOCH must not hijack trending/ranging."""
from decision.market_regime import MarketRegime


def _analysis(adx, trend="UP"):
    return {
        "indicators": {"adx14": adx, "atr14": 30.0},
        "trend": trend,
    }


def _structure(bos=False, choch=False):
    return {"bos": bos, "choch": choch}


def test_strong_trend_with_choch_is_trending():
    # A pullback CHOCH inside a strong trend must not relabel the regime.
    out = MarketRegime().calculate(_analysis(38), _structure(bos=True, choch=True))
    assert out["name"] == "TRENDING"


def test_developing_trend_with_choch_is_developing():
    out = MarketRegime().calculate(_analysis(28), _structure(choch=True))
    assert out["name"] == "DEVELOPING"


def test_range_flip_is_ranging_not_transition():
    # The 2026-09-20 round bug: choch fired before RANGING, labeling
    # range noise TRANSITION (561/561 round trades).
    out = MarketRegime().calculate(_analysis(15), _structure(choch=True))
    assert out["name"] == "RANGING"


def test_choch_in_weak_band_is_transition():
    out = MarketRegime().calculate(_analysis(22), _structure(choch=True))
    assert out["name"] == "TRANSITION"


def test_weak_band_without_choch_is_neutral():
    out = MarketRegime().calculate(_analysis(22), _structure(choch=False))
    assert out["name"] == "NEUTRAL"


def test_none_adx_is_unknown():
    out = MarketRegime().calculate(
        {"indicators": {"adx14": None, "atr14": 30.0}, "trend": "UP"},
        _structure(),
    )
    assert out["name"] == "UNKNOWN"
