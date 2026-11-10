"""The classic internet rule set, tested on XRP with identical accounting.

Twelve rules that are published all over the web, each implemented with its
canonical parameters, then run through the same harness used everywhere else
in this repo: signal on bar close, fill at the next open, stop checked before
target, 0.0525% round-trip cost, 60/40 in-sample / held-out split.

An independent eight-timeframe study of the same indicator families found
they lose heavily on 1m-1h bars and only turn positive on 4h, so all three
bar lengths are tested here.

Usage:  ./.venv/Scripts/python.exe -X utf8 tools/xrp_internet_rules.py
"""

from __future__ import annotations

import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd

from market_data.candle_service import CandleService

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


es = _load("es", "xrp_edge_search.py")
bound = _load("bound", "xrp_double_bound.py")
COST = es.COST
GEOMETRIES = ((0.5, 2.0), (0.75, 3.0), (1.25, 4.0))
MIN_PER_WEEK = 3.5


def frame_for(rows) -> pd.DataFrame:
    f = pd.DataFrame(rows)
    c, h, l, v = f["close"], f["high"], f["low"], f["volume"]

    f["ema20"] = c.ewm(span=20, adjust=False).mean()
    f["ema50"] = c.ewm(span=50, adjust=False).mean()
    f["ema200"] = c.ewm(span=200, adjust=False).mean()
    prev = c.shift()
    tr = pd.concat([h - l, (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
    f["atr14"] = tr.ewm(alpha=1.0 / 14, adjust=False).mean()
    atr = f["atr14"].replace(0.0, np.nan)

    d = c.diff()
    ag = d.clip(lower=0.0).ewm(alpha=1.0 / 14, adjust=False).mean()
    al = (-d).clip(lower=0.0).ewm(alpha=1.0 / 14, adjust=False).mean()
    f["rsi14"] = (100.0 - 100.0 / (1.0 + ag / al.replace(0.0, np.nan))).fillna(50.0)

    up, dn = h.diff(), -l.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdi = 100.0 * pd.Series(pdm).ewm(alpha=1.0 / 14, adjust=False).mean() / atr
    mdi = 100.0 * pd.Series(mdm).ewm(alpha=1.0 / 14, adjust=False).mean() / atr
    dx = 100.0 * (pdi - mdi).abs() / (pdi + mdi).replace(0.0, np.nan)
    f["adx14"] = dx.fillna(0.0).ewm(alpha=1.0 / 14, adjust=False).mean().to_numpy()

    # Bollinger 20 / 2
    sma = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    f["bb_mid"], f["bb_up"], f["bb_lo"] = sma, sma + 2 * sd, sma - 2 * sd

    # Keltner: EMA20 +/- 2 ATR
    f["kc_up"] = f["ema20"] + 2 * f["atr14"]
    f["kc_lo"] = f["ema20"] - 2 * f["atr14"]

    # MACD 12/26/9
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    sig = macd.ewm(span=9, adjust=False).mean()
    f["macd"], f["macd_sig"] = macd, sig

    # Stochastic 14 / 3
    ll, hh = l.rolling(14).min(), h.rolling(14).max()
    f["stoch_k"] = (100.0 * (c - ll) / (hh - ll).replace(0.0, np.nan)).fillna(50.0)

    # Williams %R 14
    f["willr"] = (-100.0 * (hh - c) / (hh - ll).replace(0.0, np.nan)).fillna(-50.0)

    # CCI 20
    tp = (h + l + c) / 3.0
    ma = tp.rolling(20).mean()
    md = (tp - ma).abs().rolling(20).mean()
    f["cci"] = ((tp - ma) / (0.015 * md.replace(0.0, np.nan))).fillna(0.0)

    # Donchian 20 and 55
    for n in (20, 55):
        f[f"dc{n}_hi"] = h.rolling(n).max().shift(1)
        f[f"dc{n}_lo"] = l.rolling(n).min().shift(1)

    # Session VWAP (UTC day, resets at 00:00)
    day = (f["time"] // 86400).astype(int)
    pv = tp * v
    cum_pv = pv.groupby(day).cumsum()
    cum_v = v.groupby(day).cumsum().replace(0.0, np.nan)
    f["vwap"] = (cum_pv / cum_v).fillna(c)

    return f


def supertrend(f, period=10, mult=3.0):
    """Classic SuperTrend(10, 3). Returns +1 up-trend, -1 down-trend."""
    h, l, c = f["high"], f["low"], f["close"]
    prev = c.shift()
    tr = pd.concat([h - l, (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False).mean()
    hl2 = (h + l) / 2.0
    up, dn = (hl2 - mult * atr).to_numpy(), (hl2 + mult * atr).to_numpy()
    close = c.to_numpy()
    n = len(c)
    trend = np.ones(n)
    for i in range(1, n):
        if not np.isfinite(up[i]) or not np.isfinite(dn[i]):
            trend[i] = trend[i - 1]
            continue
        if close[i] > dn[i]:
            trend[i] = 1.0
        elif close[i] < up[i]:
            trend[i] = -1.0
        else:
            trend[i] = trend[i - 1]
    return trend


# --- the twelve published rules -------------------------------------------
def rules(f):
    """Yield (name, long_mask, short_mask) for each published rule."""
    c = f["close"].to_numpy()
    rsi = f["rsi14"].to_numpy()
    adx = f["adx14"].to_numpy()
    up_bb, lo_bb = f["bb_up"].to_numpy(), f["bb_lo"].to_numpy()
    kc_up, kc_lo = f["kc_up"].to_numpy(), f["kc_lo"].to_numpy()
    e20, e50, e200 = f["ema20"].to_numpy(), f["ema50"].to_numpy(), f["ema200"].to_numpy()
    macd, msig = f["macd"], f["macd_sig"]
    st = supertrend(f)
    sk, wr, cci = f["stoch_k"].to_numpy(), f["willr"].to_numpy(), f["cci"].to_numpy()
    dc20h, dc20l = f["dc20_hi"].to_numpy(), f["dc20_lo"].to_numpy()
    dc55h, dc55l = f["dc55_hi"].to_numpy(), f["dc55_lo"].to_numpy()
    vwap = f["vwap"].to_numpy()
    fin = np.isfinite

    def pair(long_, short_):
        return np.asarray(long_, bool), np.asarray(short_, bool)

    yield ("BB lower fade + RSI14<30 (>EMA200)", *pair(
        fin(lo_bb) & (c <= lo_bb) & (rsi < 30) & (c > e200),
        fin(up_bb) & (c >= up_bb) & (rsi > 70) & (c < e200)))

    yield ("BB upper breakout + ADX>20", *pair(
        fin(up_bb) & (c > up_bb) & (adx > 20),
        fin(lo_bb) & (c < lo_bb) & (adx > 20)))

    yield ("Keltner breakout (EMA20+/-2ATR)", *pair(
        fin(kc_up) & (c > kc_up), fin(kc_lo) & (c < kc_lo)))

    yield ("MACD 12/26/9 cross", *pair(
        (macd > msig) & (macd.shift() <= msig.shift()),
        (macd < msig) & (macd.shift() >= msig.shift())))

    yield ("EMA 50/200 cross", *pair(
        (e50 > e200) & (np.roll(e50, 1) <= np.roll(e200, 1)),
        (e50 < e200) & (np.roll(e50, 1) >= np.roll(e200, 1))))

    yield ("SuperTrend 10/3 flip", *pair(
        (st > 0) & (np.roll(st, 1) < 0), (st < 0) & (np.roll(st, 1) > 0)))

    yield ("Stochastic 14 cross 20/80", *pair(
        (sk > 20) & (np.roll(sk, 1) <= 20), (sk < 80) & (np.roll(sk, 1) >= 80)))

    yield ("Williams %R cross -80/-20", *pair(
        (wr > -80) & (np.roll(wr, 1) <= -80), (wr < -20) & (np.roll(wr, 1) >= -20)))

    yield ("CCI 20 cross +/-100", *pair(
        (cci > -100) & (np.roll(cci, 1) <= -100), (cci < 100) & (np.roll(cci, 1) >= 100)))

    yield ("Donchian 20 breakout", *pair(
        fin(dc20h) & (c > dc20h), fin(dc20l) & (c < dc20l)))

    yield ("Turtle 55 breakout", *pair(
        fin(dc55h) & (c > dc55h), fin(dc55l) & (c < dc55l)))

    yield ("VWAP reversion 1.5% + RSI 30-40", *pair(
        fin(vwap) & (c < vwap * 0.985) & (rsi >= 30) & (rsi <= 40),
        fin(vwap) & (c > vwap * 1.015) & (rsi >= 60) & (rsi <= 70)))


def assess(d, label, tp_atr, sl_atr):
    if d is None or d["n"] < 20 or d["per_week"] < MIN_PER_WEEK:
        return None
    b = (d["tp"] - COST) / (d["sl"] + COST)
    n_week = max(2, int(round(d["per_week"])))
    d.update(label=label, b=b, p_double=bound.dp_max(max(d["wr"], 0.01), b, n_week),
             edge_pp=100.0 * (d["wr"] - d["be"]), tp_atr=tp_atr, sl_atr=sl_atr)
    return d


def main() -> None:
    tfs = (("15m", "15m"), ("1h", "1h"), ("4h", "1h"))
    data = {}
    for tf, source in tfs:
        rows = CandleService().load("XRPUSD", source)
        f = frame_for(rows)
        if tf == "4h":
            agg = []
            for i in range(0, len(f) - 3, 4):
                ch = f.iloc[i:i + 4]
                agg.append({"time": int(ch["time"].iloc[0]), "open": float(ch["open"].iloc[0]),
                            "high": float(ch["high"].max()), "low": float(ch["low"].min()),
                            "close": float(ch["close"].iloc[-1]),
                            "volume": float(ch["volume"].sum())})
            f = frame_for(agg)
        data[tf] = f

    results = []
    for tf, f in data.items():
        cut = int(len(f) * 0.6)
        d_is = (f["time"].iloc[cut - 1] - f["time"].iloc[0]) / 86400.0
        d_oos = (f["time"].iloc[-1] - f["time"].iloc[cut]) / 86400.0
        for name, l_, s_ in rules(f):
            for tp_atr, sl_atr in GEOMETRIES:
                tag = f"[{tf}] {name} {tp_atr}/{sl_atr}"
                a = assess(es.stats(*es.simulate(f, l_, s_, tp_atr, sl_atr, 0, cut), d_is),
                           tag, tp_atr, sl_atr)
                o = assess(es.stats(*es.simulate(f, l_, s_, tp_atr, sl_atr, cut, len(f)), d_oos),
                           tag, tp_atr, sl_atr)
                if a and o:
                    results.append((a, o))

    print("tested", len(results), "rule/geometry/timeframe books in both windows")
    print()
    print(f"{'book':<52}{'IS EV':>9}{'OOS EV':>9}{'IS n':>6}{'OOS n':>6}{'tr/wk':>7}")
    for a, o in sorted(results, key=lambda x: -x[1]["ev"])[:14]:
        print(f"{o['label']:<52}{100 * a['ev']:>+8.3f}%{100 * o['ev']:>+8.3f}%"
              f"{a['n']:>6}{o['n']:>6}{o['per_week']:>7.1f}")

    both = [(a, o) for a, o in results if a["ev"] > 0 and o["ev"] > 0]
    print()
    print("positive in BOTH windows:", len(both), "of", len(results))
    for a, o in sorted(both, key=lambda x: -x[1]["ev"]):
        print(f"  {o['label']:<50} IS {100 * a['ev']:+.3f}%  OOS {100 * o['ev']:+.3f}%  "
              f"p={o['wr']:.1%} vs {o['be']:.1%}  tr/wk={o['per_week']:.1f}  "
              f"P(dbl)={o['p_double']:.1%}")

    pos_oos = [o for _, o in results if o["ev"] > 0]
    print()
    print(f"positive held-out: {len(pos_oos)} of {len(results)}")
    if results:
        print(f"best held-out edge: {max(o['edge_pp'] for _, o in results):+.2f}pp "
              f"(80% needs +5.7pp)")
        print(f"best held-out doubling probability: "
              f"{max(o['p_double'] for _, o in results):.1%}")


if __name__ == "__main__":
    main()
