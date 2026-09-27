"""Correlation tax: buckets, exposure, dampen-only evaluate, real decide() path."""
import json

from decision import decision_engine as de_engine
from decision.risk import open_paper_positions as opp_module
from decision.risk.correlation_tax import (
    CORRELATION_TAX,
    correlated_symbols,
    evaluate,
    same_side_exposure,
)
from decision.risk.open_paper_positions import open_paper_positions


def _pos(symbol, side):
    return {"symbol": symbol, "side": side}


def test_btc_eth_share_a_bucket():
    # 2026-09-26: the bucket is now all four crypto majors — SOL/DOGE
    # correlate ~0.8+ pairwise with BTC/ETH, so they belong in the same
    # one-exposure bucket.
    assert correlated_symbols("BTCUSD") == {"ETHUSD", "SOLUSD", "DOGEUSD"}
    assert correlated_symbols("ethusd") == {"BTCUSD", "SOLUSD", "DOGEUSD"}
    assert correlated_symbols("SOLUSD") == {"BTCUSD", "ETHUSD", "DOGEUSD"}


def test_same_side_exposure_detected():
    positions = [_pos("ETHUSD", "BUY")]
    assert same_side_exposure("BTCUSD", "BUY", positions) is True
    assert same_side_exposure("BTCUSD", "SELL", positions) is False
    assert same_side_exposure("BTCUSD", "BUY", []) is False


def test_opposite_side_is_a_hedge_not_a_tax():
    # ETH SELL is a hedge (no tax); SOL BUY is same-side correlated
    # (taxed) since SOL joined the majors bucket on 2026-09-26.
    positions = [_pos("ETHUSD", "SELL")]
    mult, _ = evaluate("BTCUSD", "BUY", positions)
    assert mult == 1.0


def test_evaluate_dampens_same_side_correlated():
    positions = [_pos("ETHUSD", "BUY")]
    mult, reason = evaluate("BTCUSD", "BUY", positions)
    assert mult == CORRELATION_TAX == 0.85
    assert "correlated" in reason.lower()


def test_evaluate_no_peers_is_noop():
    mult, reason = evaluate("SOLUSD", "BUY", [])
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


# ---------------------------------------------------------------------------
# open_paper_positions: the real exposure source (append-log, last wins)
# ---------------------------------------------------------------------------


def _store(tmp_path, records):
    path = tmp_path / "trades.jsonl"
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in records), encoding="utf-8"
    )
    return path


def test_reader_missing_file_is_no_exposure(tmp_path):
    assert open_paper_positions(tmp_path / "missing.jsonl") == []


def test_reader_empty_file_is_no_exposure(tmp_path):
    path = tmp_path / "trades.jsonl"
    path.write_text("", encoding="utf-8")
    assert open_paper_positions(path) == []


def test_reader_last_record_wins_and_filters(tmp_path):
    path = _store(
        tmp_path,
        [
            {"symbol": "ETHUSD", "side": "BUY", "status": "OPEN"},
            {"symbol": "ETHUSD", "side": "BUY", "status": "CLOSED"},
            {"symbol": "BTCUSD", "side": "SELL", "status": "OPEN"},
            {"symbol": "DOGEUSD", "side": "BUY"},  # no status -> not open
            {"symbol": "SOLUSD", "side": "HOLD", "status": "OPEN"},  # bad side
        ],
    )
    assert open_paper_positions(path) == [{"symbol": "BTCUSD", "side": "SELL"}]


def test_reader_skips_malformed_lines(tmp_path):
    path = tmp_path / "trades.jsonl"
    path.write_text(
        "not json\n"
        + json.dumps({"symbol": "ethusd", "side": "buy", "status": "OPEN"})
        + "\n",
        encoding="utf-8",
    )
    assert open_paper_positions(path) == [{"symbol": "ETHUSD", "side": "BUY"}]


def test_reader_never_raises_on_directory(tmp_path):
    # A directory path makes open() raise OSError; reader must fail open.
    assert open_paper_positions(tmp_path) == []


def test_reader_roundtrip_with_real_paper_engine(tmp_path):
    """The reader's contract against the engine that writes the bytes.

    Pins what the reader depends on from the real paper engine: the
    OPEN/CLOSED status vocabulary, last-record-per-symbol dedupe
    (a same-symbol reopen reports the NEW trade, not the old trade's
    shadow — safe because open_position refuses a second same-symbol
    position), and persist-before-event ordering (the CLOSED record is
    durable before close returns). Fixtures above prove the reader's
    parsing; this proves the engine↔reader contract end to end.
    """
    from journal.journal_engine import JournalEngine
    from paper_trading import journal_bridge
    from paper_trading.engine import PaperTradingEngine
    from paper_trading.storage import PaperTradeStorage

    store = tmp_path / "trades.jsonl"
    engine = PaperTradingEngine(storage=PaperTradeStorage(path=store))
    # The engine's close_position journals through the bridge's
    # DEFAULT_JOURNAL (falling back to the production journal when
    # unset) — redirect it to tmp so the test cannot leak rows into
    # data/journal/trades.jsonl.
    journal_bridge.set_default_journal(JournalEngine(tmp_path / "journal.jsonl"))

    engine.open_position(
        symbol="ETHUSD", side="BUY", quantity=0.01,
        entry_price=3000.0, stop_loss=2900.0, take_profit=3200.0,
        strategy="tax-roundtrip",
    )
    positions = open_paper_positions(store)
    assert positions == [{"symbol": "ETHUSD", "side": "BUY"}]
    assert evaluate("BTCUSD", "BUY", positions)[0] == CORRELATION_TAX

    # Close: the CLOSED final record masks the older OPEN record.
    engine.close_position("ETHUSD", 3100.0, "TEST")
    assert open_paper_positions(store) == []
    assert evaluate("BTCUSD", "BUY", open_paper_positions(store))[0] == 1.0

    # Same-symbol reopen: the new trade's side, not the old shadow.
    engine.open_position(
        symbol="ETHUSD", side="SELL", quantity=0.01,
        entry_price=3000.0, stop_loss=3100.0, take_profit=2900.0,
        strategy="tax-roundtrip",
    )
    assert open_paper_positions(store) == [
        {"symbol": "ETHUSD", "side": "SELL"}
    ]


# ---------------------------------------------------------------------------
# Real decide() path: the RETURNED decision carries the taxed confidence.
# The strategy layer is stubbed (its detectors have their own suites);
# everything between the confidence blend and the return dict is real.
# ---------------------------------------------------------------------------


class _ForcedStrategy:
    """Deterministic strategy layer: always a valid SELL candidate."""

    def evaluate(self, analysis, symbol=None):
        return {
            "strategy": "TestForce",
            "valid": True,
            "side": "SELL",
            "confidence": 90,
            "reason": "test fixture",
        }


def _analysis():
    return {
        "symbol": "BTCUSD",
        "regime": "RANGING",
        "trend": "SIDEWAYS",
        "momentum": "NEUTRAL",
        "strength": "WEAK",
        "volatility": "LOW",
        "price": 103.0,
        "close": 103.0,
        "recommendation": "HOLD",
        "indicators": {
            "vwap": 100.0,
            "atr14": 1.0,
            "rsi14": 72.0,
            "adx14": 20.0,
            "close": 103.0,
        },
        "candles": [
            {"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}
        ]
        * 45,
    }


def _decision_inputs():
    """Structure/setup dicts with the keys hard-indexed downstream."""
    structure = {"bos": {}, "choch": {}, "liquidity": {}}
    return (
        structure,
        {"valid": False},
        {"valid": False},
        {"valid": False},
    )


def _decide(symbol, trade_mode="SCALP"):
    engine = de_engine.DecisionEngine()
    engine.strategy = _ForcedStrategy()
    analysis = _analysis()
    analysis["symbol"] = symbol
    structure, setup, pullback, trigger = _decision_inputs()
    return engine.decide(
        analysis,
        100.0,
        500.0,
        analysis["candles"],  # the real payload passes the same candles
        structure,
        setup,
        pullback,
        trigger,
        {"valid": False, "quality": "LOW"},  # order_block
        {"valid": False, "filled": False},   # fvg
        # liquidity: a weak bearish sweep (one confluence reason)
        {
            "valid": True,
            "direction": "SELL",
            "score": 10,
            "quality": "HIGH",
            "buy_side": False,
            "sell_side": False,
        },
        {"zone": "PREMIUM"},  # premium_discount: second bearish reason
        {"valid": False},     # supply_demand
        trade_mode=trade_mode,
        backtest=True,
    )


def test_decide_untaxed_without_exposure():
    decision = _decide("BTCUSD")
    assert decision["confidence"] == decision["trade_candidate"]["confidence"]


def test_decide_returns_taxed_confidence_with_exposure(monkeypatch, tmp_path):
    baseline = _decide("BTCUSD")["confidence"]
    store = _store(
        tmp_path,
        [{"symbol": "ETHUSD", "side": "SELL", "status": "OPEN"}],
    )
    monkeypatch.setattr(
        opp_module, "PAPER_TRADES_PATH", store
    )
    taxed = _decide("BTCUSD")["confidence"]
    assert taxed == int(round(baseline * CORRELATION_TAX))
    assert taxed < baseline  # baseline must be positive for the tax to matter


# ---------------------------------------------------------------------------
# Dampen-only semantics, made precise: a fixed x0.85 can never ZERO a
# candidate (multiplicative veto is impossible), but — like every other
# confidence-influencing layer — it CAN demote a candidate across a
# verdict band, and the standing verdict thresholds then govern
# execution. Band demotion is the intended Markowitz behavior: a
# conviction-grade entry on a correlated-exposed portfolio IS a riskier
# entry. These two tests pin that contract.
# ---------------------------------------------------------------------------


def test_tax_cannot_zero_confidence():
    """Property: one application of the tax never zeroes or boosts.
    Tiny baselines (1-3) can round back to themselves — rounding
    swamps the tax at trivial sizes, which only reinforces the
    no-zero property."""
    for baseline in range(1, 101):
        taxed = int(round(baseline * CORRELATION_TAX))
        assert 0 < taxed <= baseline
    for baseline in range(4, 101):
        assert int(round(baseline * CORRELATION_TAX)) < baseline


def test_tax_demotes_verdict_band():
    """The audit's exact crossing, pinned at the seam where it happens.

    Confidence 81, SCALP, fully confirmed, benign risk: the verdict
    engine returns HIGH CONVICTION. The same setup at the taxed value
    round(81*0.85)=69 falls below the good band (70) -> WATCH. The
    verdict thresholds govern execution; the tax feeds them
    deliberately (band demotion is the Markowitz point). Combined with
    the real-path tests above — which prove the decision's confidence
    BECOMES round(baseline*0.85) — this pins the full chain.
    """
    verdict_engine = de_engine.VerdictEngine()
    kwargs = {
        "probability": {"bull": 0.0, "bear": 95.0},
        "trade_quality": "A",
        "leverage": 10,
        "risk_score": 10,
        "market_state": "CONSOLIDATION",
        "trigger_confirmed": True,
        "volume_confirmed": True,
        "mtf_confirmed": True,
        "mode": "SCALP",
    }
    assert verdict_engine.calculate(81, **kwargs)[
        "verdict"
    ] == "HIGH CONVICTION"
    taxed = int(round(81 * CORRELATION_TAX))
    assert taxed == 69
    assert verdict_engine.calculate(taxed, **kwargs)["verdict"] == "WATCH"
