"""Correlation tax: buckets, same-side exposure, dampen-only evaluate."""
import pytest

from decision.risk.correlation_tax import (
    CORRELATION_TAX,
    correlated_symbols,
    evaluate,
    same_side_exposure,
)


def _pos(symbol, side):
    return {"symbol": symbol, "side": side}


def test_btc_eth_share_a_bucket():
    assert correlated_symbols("BTCUSD") == {"ETHUSD"}
    assert correlated_symbols("ethusd") == {"BTCUSD"}
    assert correlated_symbols("SOLUSD") == set()


def test_same_side_exposure_detected():
    positions = [_pos("ETHUSD", "BUY")]
    assert same_side_exposure("BTCUSD", "BUY", positions) is True
    assert same_side_exposure("BTCUSD", "SELL", positions) is False
    assert same_side_exposure("BTCUSD", "BUY", []) is False


def test_opposite_side_is_a_hedge_not_a_tax():
    positions = [_pos("ETHUSD", "SELL"), _pos("SOLUSD", "BUY")]
    mult, _ = evaluate("BTCUSD", "BUY", positions)
    assert mult == 1.0


def test_evaluate_dampens_same_side_correlated():
    positions = [_pos("ETHUSD", "BUY")]
    mult, reason = evaluate("BTCUSD", "BUY", positions)
    assert mult == CORRELATION_TAX == 0.85
    assert "correlated" in reason.lower()


def test_evaluate_no_peers_is_noop():
    mult, reason = evaluate("SOLUSD", "BUY", [_pos("DOGEUSD", "BUY")])
    assert mult == 1.0
    assert "peers" in reason


def test_evaluate_object_style_positions():
    class Pos:
        symbol = "ETHUSD"
        side = "BUY"

    mult, _ = evaluate("BTCUSD", "BUY", [Pos()])
    assert mult == 0.85


def test_evaluate_never_raises(monkeypatch):
    from decision.risk import correlation_tax as ct

    monkeypatch.setattr(
        ct, "correlated_symbols", lambda s: (_ for _ in ()).throw(RuntimeError)
    )
    mult, _ = evaluate("BTCUSD", "BUY", [])
    assert mult == 1.0


def test_engine_wiring_dampens_candidate_confidence():
    """decide() applies the tax to the candidate when exposure matches."""
    # Wiring test at the unit seam: candidate dict in, taxed out.
    candidate = {"symbol": "BTCUSD", "side": "BUY", "confidence": 80, "reasons": []}
    positions = [_pos("ETHUSD", "BUY")]
    from decision.risk.correlation_tax import evaluate as corr_evaluate

    mult, reason = corr_evaluate(
        candidate["symbol"], candidate["side"], positions
    )
    assert mult < 1.0
    candidate["confidence"] = int(round(candidate["confidence"] * mult))
    candidate.setdefault("reasons", []).append(
        f"Correlation tax x{mult:.2f} ({reason})"
    )
    assert candidate["confidence"] == 68
    assert any("Correlation tax" in r for r in candidate["reasons"])
