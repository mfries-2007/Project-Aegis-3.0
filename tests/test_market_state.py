"""Market state mapping: strong developing trends are not TRANSITION."""
from decision.market_state import MarketState


def _analysis(regime, strength, volatility="LOW"):
    return {
        "regime": regime,
        "strength": strength,
        "volatility": volatility,
    }


def test_trending_strong_is_expansion():
    assert MarketState().calculate(_analysis("TRENDING", "STRONG")) == "EXPANSION"


def test_developing_strong_is_expansion():
    # Before the 2026-09-20 fix this fell through to TRANSITION and the
    # decision-layer TRANSITION ban blocked every such trade.
    assert MarketState().calculate(_analysis("DEVELOPING", "STRONG")) == "EXPANSION"


def test_developing_weak_falls_through():
    assert MarketState().calculate(_analysis("DEVELOPING", "WEAK")) == "TRANSITION"


def test_ranging_is_consolidation():
    assert MarketState().calculate(_analysis("RANGING", "WEAK")) == "CONSOLIDATION"


def test_high_volatility_is_volatile():
    assert (
        MarketState().calculate(_analysis("NEUTRAL", "WEAK", volatility="HIGH"))
        == "VOLATILE"
    )
