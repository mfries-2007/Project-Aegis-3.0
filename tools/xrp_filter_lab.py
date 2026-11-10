"""Hunt for the +5.7pp edge that an 80% weekly double requires.

tools/xrp_double_bound.py proves the requirement: at 31 trades/week a book
needs to beat its own breakeven by about +5.7pp for P(double in 7 days) to
reach 80%. Every mean-reversion cell already swept is 2-5pp BELOW breakeven,
so this lab stops re-testing that family and adds:

  filters   session of day, volatility percentile, volume expansion, and
            4h trend slope (plus their intersections)
  families  Donchian breakout with trend alignment, EMA20 reclaim, and the
            existing RSI2 pullback as a control

Reports net expectation per trade (the only thing that raises the ceiling)
alongside p, breakeven and the DP doubling probability.

Usage:  ./.venv/Scripts/python.exe -X utf8 tools/xrp_filter_lab.py
"""

from __future__ import annotations

import importlib.util
import itertools
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd

from market_data.candle_service import CandleService

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


es = _load("es", "xrp_edge_search.py")
bound = _load("bound", "xrp_double_bound.py")

COST = es.COST
IN_SAMPLE_FRACTION = 0.6


def wilder(x, period):
    return pd.Series(x).ewm(alpha=1.0 / period, adjust=False).mean()


def lab_frame(rows) -> pd.DataFrame:
    """Indicators plus the new filter inputs. No lookahead anywhere."""
    f = pd.DataFrame(rows)
    close, high, low, vol = f["close"], f["high"], f["low"], f["volume"]

    f["ema20"] = close.ewm(span=20, adjust=False).mean()
    f["ema50"] = close.ewm(span=50, adjust=False).mean()

    prev = close.shift()
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    f["atr14"] = tr.ewm(alpha=1.0 / 14, adjust=False).mean()
    atr = f["atr14"].replace(0.0, np.nan)

    delta = close.diff()
    ag = delta.clip(lower=0.0).ewm(alpha=0.5, adjust=False).mean()
    al = (-delta).clip(lower=0.0).ewm(alpha=0.5, adjust=False).mean()
    f["rsi2"] = (100.0 - 100.0 / (1.0 + ag / al.replace(0.0, np.nan))).fillna(50.0)

    up, dn = high.diff(), -low.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdi = 100.0 * wilder(pdm, 14) / atr
    mdi = 100.0 * wilder(mdm, 14) / atr
    dx = 100.0 * (pdi - mdi).abs() / (pdi + mdi).replace(0.0, np.nan)
    f["adx14"] = wilder(dx.fillna(0.0), 14).to_numpy()

    # --- new filter inputs -------------------------------------------------
    f["hour"] = (f["time"] // 3600).astype(int) % 24
    atr_pct = f["atr14"] / close
    f["vol_pct"] = atr_pct.rolling(200, min_periods=50).rank(pct=True)
    f["vol_ratio"] = vol / vol.rolling(20, min_periods=5).mean()

    slope = (f["ema50"] - f["ema50"].shift(20)) / atr
    f["trend_up"] = slope > 0
    f["trend_dn"] = slope < 0

    for n in (20, 50):
        f[f"hi{n}"] = high.rolling(n).max().shift(1)
        f[f"lo{n}"] = low.rolling(n).min().shift(1)
    return f


def resample_4h(f: pd.DataFrame) -> pd.DataFrame:
    """Collapse 1h bars 4:1 so the slower family gets its own test."""
    out = []
    for i in range(0, len(f) - 3, 4):
        chunk = f.iloc[i:i + 4]
        out.append({
            "time": int(chunk["time"].iloc[0]),
            "open": float(chunk["open"].iloc[0]),
            "high": float(chunk["high"].max()),
            "low": float(chunk["low"].min()),
            "close": float(chunk["close"].iloc[-1]),
            "volume": float(chunk["volume"].sum()),
        })
    return lab_frame(out)


# --- strategy families -----------------------------------------------------
def sig_mr(f, rsi_buy, stretch, max_adx):
    return es.signals(f, rsi_buy, stretch, max_adx)


def sig_breakout(f, n, require_trend):
    close = f["close"].to_numpy()
    hi, lo = f[f"hi{n}"].to_numpy(), f[f"lo{n}"].to_numpy()
    up, dn = f["trend_up"].to_numpy(), f["trend_dn"].to_numpy()
    with np.errstate(invalid="ignore"):
        long_ = np.isfinite(hi) & (close > hi)
        short_ = np.isfinite(lo) & (close < lo)
    if require_trend:
        long_ &= up
        short_ &= dn
    return long_, short_


def sig_reclaim(f, require_trend):
    close, ema = f["close"], f["ema20"]
    cross_up = (close > ema) & (close.shift() <= ema.shift())
    cross_dn = (close < ema) & (close.shift() >= ema.shift())
    long_, short_ = cross_up.to_numpy().copy(), cross_dn.to_numpy().copy()
    if require_trend:
        long_ &= f["trend_up"].to_numpy()
        short_ &= f["trend_dn"].to_numpy()
    return long_, short_


# --- filters ---------------------------------------------------------------
def filt(f, name):
    n = len(f)
    hour = f["hour"].to_numpy()
    vp = f["vol_pct"].to_numpy()
    vr = f["vol_ratio"].to_numpy()
    if name == "none":
        return np.ones(n, bool)
    if name == "us":            # 13:00-20:59 UTC, the liquid window
        return (hour >= 13) & (hour <= 20)
    if name == "asia":          # 00:00-07:59 UTC
        return (hour >= 0) & (hour <= 7)
    if name == "london":
        return (hour >= 7) & (hour <= 12)
    if name == "quiet":         # low volatility percentile
        return np.isfinite(vp) & (vp < 0.4)
    if name == "wild":          # high volatility percentile
        return np.isfinite(vp) & (vp > 0.6)
    if name == "volx":          # volume expansion
        return np.isfinite(vr) & (vr > 1.2)
    if name == "quiet_volx":
        return np.isfinite(vp) & (vp < 0.5) & np.isfinite(vr) & (vr > 1.1)
    raise ValueError(name)


FILTERS = ("none", "us", "asia", "london", "quiet", "wild", "volx", "quiet_volx")
GEOMETRIES = ((0.5, 2.0), (0.75, 3.0), (1.25, 4.0))
MIN_PER_WEEK = 3.5


def build_variants(tf, f):
    variants = []
    for rsi_buy, stretch in itertools.product((2, 10), (0.6, 1.0)):
        variants.append((f"mr rsi<={rsi_buy} str{stretch}", sig_mr(f, rsi_buy, stretch, 28)))
    for n in (20, 50):
        variants.append((f"breakout{n} trend", sig_breakout(f, n, True)))
        variants.append((f"breakout{n} raw", sig_breakout(f, n, False)))
    variants.append(("reclaim trend", sig_reclaim(f, True)))
    variants.append(("reclaim raw", sig_reclaim(f, False)))
    return variants


def window(f, long_, short_, tp_atr, sl_atr, a, b, days):
    r, tps, sls = es.simulate(f, long_, short_, tp_atr, sl_atr, a, b)
    return es.stats(r, tps, sls, days)


def assess(d, tp_atr, sl_atr, label):
    if d is None or d["n"] < 20 or d["per_week"] < MIN_PER_WEEK:
        return None
    b = (d["tp"] - COST) / (d["sl"] + COST)
    n_week = max(2, int(round(d["per_week"])))
    d.update(b=b, p_double=bound.dp_max(max(d["wr"], 0.01), b, n_week),
             label=label, tp_atr=tp_atr, sl_atr=sl_atr,
             edge_pp=100.0 * (d["wr"] - d["be"]))
    return d


def quarterly(f, long_, short_, tp_atr, sl_atr, a, b):
    """Split the held-out window in four and show expectation in each part."""
    step = (b - a) // 4
    out = []
    for k in range(4):
        lo = a + k * step
        hi = a + (k + 1) * step if k < 3 else b
        days = (f["time"].iloc[hi - 1] - f["time"].iloc[lo]) / 86400.0
        d = window(f, long_, short_, tp_atr, sl_atr, lo, hi, days)
        out.append(None if d is None or d["n"] < 10 else (100.0 * d["ev"], d["n"], d["wr"]))
    return out


def main() -> None:
    rows = CandleService().load("XRPUSD", "1h")
    f1 = lab_frame(rows)
    f4 = resample_4h(f1)
    results = []

    for tf, f in (("1h", f1), ("4h", f4)):
        cut = int(len(f) * IN_SAMPLE_FRACTION)
        d_is = (f["time"].iloc[cut - 1] - f["time"].iloc[0]) / 86400.0
        d_oos = (f["time"].iloc[-1] - f["time"].iloc[cut]) / 86400.0
        for label, (long_, short_) in build_variants(tf, f):
            for fname in FILTERS:
                m = filt(f, fname)
                l2, s2 = long_ & m, short_ & m
                if not (l2.any() or s2.any()):
                    continue
                for tp_atr, sl_atr in GEOMETRIES:
                    tag = f"{label} [{fname}] {tp_atr}/{sl_atr}"
                    a = assess(window(f, l2, s2, tp_atr, sl_atr, 0, cut, d_is), tp_atr, sl_atr, tag)
                    o = assess(window(f, l2, s2, tp_atr, sl_atr, cut, len(f), d_oos), tp_atr, sl_atr, tag)
                    if a is None or o is None:
                        continue
                    results.append((a, o, (tf, l2, s2)))

    print("tested", len(results), "combinations, both windows")
    print()
    print("TOP BY HELD-OUT EXPECTATION")
    print(f"{'book':<44}{'IS EV':>9}{'OOS EV':>9}{'IS p':>7}{'OOS p':>7}{'OOS edge':>9}{'tr/wk':>7}{'P(dbl)':>8}")
    for a, o, _ in sorted(results, key=lambda x: -x[1]["ev"])[:14]:
        print(f"{o['label']:<44}{100 * a['ev']:>+8.3f}%{100 * o['ev']:>+8.3f}%"
              f"{a['wr']:>7.1%}{o['wr']:>7.1%}{o['edge_pp']:>+8.2f}pp"
              f"{o['per_week']:>7.1f}{o['p_double']:>8.1%}")

    both = [(a, o) for a, o, _ in results if a["ev"] > 0 and o["ev"] > 0]
    print()
    print("positive in BOTH windows:", len(both), "of", len(results))
    for a, o in sorted(both, key=lambda x: -x[1]["ev"]):
        print(f"  {o['label']:<42} IS {100 * a['ev']:+.3f}%  OOS {100 * o['ev']:+.3f}%  "
              f"n={o['n']}  tr/wk={o['per_week']:.1f}  P(dbl)={o['p_double']:.1%}")

    if both:
        print()
        print("STABILITY OF THE SURVIVORS (held-out window in quarters, EV %/trade)")
        for a, o in sorted(both, key=lambda x: -x[1]["ev"])[:4]:
            match = [(v, oo) for aa, oo, v in results if oo is o]
            tf, l2, s2 = match[0][0]
            f = f1 if tf == "1h" else f4
            cut = int(len(f) * IN_SAMPLE_FRACTION)
            q = quarterly(f, l2, s2, o["tp_atr"], o["sl_atr"], cut, len(f))
            cells = "  ".join("  n/a " if x is None else f"{x[0]:+.3f}%" for x in q)
            print(f"  {o['label']:<42} {cells}")

    best = max((o["p_double"] for _, o, _ in results), default=0.0)
    print()
    print(f"best held-out doubling probability: {best:.1%}")
    print(f"best held-out edge: {max(o['edge_pp'] for _, o, _ in results):+.2f}pp (80% needs +5.7pp)")


if __name__ == "__main__":
    main()
