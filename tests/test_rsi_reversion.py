"""RSI(2) Scalp Reversion — signal, geometry, and mould contracts."""
import math

from strategy.btc.rsi_reversion import BTCRSIReversion
from strategy.eth.rsi_reversion import ETHRSIReversion
import strategy.rsi_reversion as rsi_mod
from strategy.rsi_reversion import RSIScalpReversionStrategy, _rsi


def _candles(closes, spike_last=False):
    out = []
    for i, c in enumerate(closes):
        vol = 100.0
        if spike_last and i == len(closes) - 1:
            vol = 300.0
        out.append({
            "time": 1790670000 + i * 60,
            "open": c,
            "high": c * 1.001,
            "low": c * 0.999,
            "close": c,
            "volume": vol,
        })
    return out


def test_rsi2_bounds_and_direction():
    up = [100 + i * 0.5 for i in range(50)]
    rsi = _rsi(up, 2)
    assert rsi[-1] is not None and rsi[-1] > 90
    down = [100 - i * 0.5 for i in range(50)]
    rsi_dn = _rsi(down, 2)
    assert rsi_dn[-1] is not None and rsi_dn[-1] < 10


def test_fades_deep_pullback_in_range():
    # Flat base, sharp 1.5% capitulation dip -> BUY reversion.
    closes = [100.0] * 70 + [100 * (1 - 0.005 * i) for i in range(1, 11)]
    s = RSIScalpReversionStrategy()
    res = s.evaluate({
        "regime": "RANGING",
        "price": closes[-1],
        "candles": _candles(closes),
        "indicators": {"atr14": 0.4, "vwap": 100.0},
    })
    assert res["valid"] is True
    assert res["side"] == "BUY"
    # 1R geometry: TP distance == SL distance from the entry close
    entry = closes[-1]
    tp_dist = res["structural_tp"] - entry   # BUY: TP above entry
    sl_dist = entry - res["structural_sl"]
    assert abs(tp_dist - sl_dist) < 1e-6     # 1R target


def test_refuses_trend_and_quiet_tape():
    # Trending regime -> refuse (dip-buying in a trend is knife-catching).
    s = RSIScalpReversionStrategy()
    res = s.evaluate({
        "regime": "TRENDING",
        "price": 99.0,
        "candles": _candles([100.0 - i * 0.1 for i in range(80)]),
        "indicators": {"atr14": 0.4},
    })
    assert res["valid"] is False
    # Range but no stretch extreme -> refuse.
    res2 = s.evaluate({
        "regime": "RANGING",
        "price": 100.0,
        "candles": _candles([100.0] * 80),
        "indicators": {"atr14": 0.4},
    })
    assert res2["valid"] is False


def test_moulds_differ_by_symbol():
    assert BTCRSIReversion.RSI_EXTREME_BUY < rsi_mod.RSI_EXTREME_BUY
    assert ETHRSIReversion.RSI_EXTREME_BUY > rsi_mod.RSI_EXTREME_BUY
    assert BTCRSIReversion().name == "BTC RSI Reversion"
    assert ETHRSIReversion().name == "ETH RSI Reversion"


def test_scores_cap_below_trend_conviction():
    assert rsi_mod.MAX_SCORE <= 86
