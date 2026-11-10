import json, math, sys
sys.path.insert(0, r"E:\Project-Aegis 3.0 - Copy")
from strategy.xrp_scalp.indicators.kalman import KalmanFilter
from strategy.xrp_scalp.indicators.black_scholes import BlackScholesScalp
from strategy.xrp_scalp.indicators.merton import MertonJumpDiffusion
from strategy.xrp_scalp.filters import volatility_filter
from strategy.helpers import clamp

candles = json.load(open(r"E:\Project-Aegis 3.0 - Copy\data\candles\XRPUSD\1m.json"))
N = len(candles)


def compute_regimes(candles):
    n = len(candles)
    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    p = 14
    tr = [0.0] * n
    pd = [0.0] * n
    md = [0.0] * n
    for i in range(1, n):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                    abs(lows[i] - closes[i - 1]))
        pd[i] = up if (up > down and up > 0) else 0.0
        md[i] = down if (down > up and down > 0) else 0.0

    def wilden(x, seed):
        out = [0.0] * n
        s = sum(x[1:seed + 1])
        out[seed] = s
        for i in range(seed + 1, n):
            s = s - s / seed + x[i]
            out[i] = s
        return out

    trs = wilden(tr, p)
    pds = wilden(pd, p)
    mds = wilden(md, p)
    reg = ["RANGE"] * n
    for i in range(p, n):
        if trs[i] <= 0:
            continue
        dpi = 100 * pds[i] / trs[i]
        dmi = 100 * mds[i] / trs[i]
        den = dpi + dmi
        adx = 100 * abs(dpi - dmi) / den if den > 0 else 0.0
        if adx >= 25:
            if closes[i] > closes[i - p]:
                reg[i] = "TRENDING_BULL"
            elif closes[i] < closes[i - p]:
                reg[i] = "TRENDING_BEAR"
    return reg


regimes = compute_regimes(candles)

kf = KalmanFilter()
bs = BlackScholesScalp()
merton = MertonJumpDiffusion()
closes_d = []
highs_d = []
lows_d = []
rets_d = []
DEV = 1.5
BS_MIN = 0.65
HORIZON = 30

for i in range(N):
    c = candles[i]
    close = float(c["close"])
    high = float(c["high"])
    low = float(c["low"])
    closes_d.append(close)
    highs_d.append(high)
    lows_d.append(low)
    if len(closes_d) > 1:
        pc = float(candles[i - 1]["close"])
        if pc > 0:
            rets_d.append(math.log(close / pc))
    if i + 1 < 100:
        continue
    fv, trend = kf.update(close)

    def atr_of(cls, hi, lo, period=14):
        if len(cls) < period + 1:
            return None
        trs = [max(hi[j] - lo[j], abs(hi[j] - cls[j - 1]),
                 abs(lo[j] - cls[j - 1])) for j in range(1, len(cls))]
        return sum(trs[-period:]) / period

    atr = atr_of(closes_d, highs_d, lows_d) or close * 0.002
    atr_pct = atr / close
    dev = (close - fv) / fv if fv > 0 else 0
    dev_atr = dev / atr_pct if atr_pct > 0 else 0
    vol_ok, _ = volatility_filter(candles[:i + 1], atr_pct_min=0.0002,
                                  atr_pct_max=0.010)
    if not vol_ok:
        continue
    merton_snap = {}
    if len(rets_d) > 1:
        merton_snap = merton.update(rets_d[-1])
    jump_risk = merton.jump_risk_score(HORIZON)
    if jump_risk > 40:
        continue
    if dev_atr <= -DEV:
        side = "BUY"
    elif dev_atr >= DEV:
        side = "SELL"
    else:
        continue
    sigma = max(merton_snap.get("sigma", atr_pct), 0.0005)
    rd = 1.0 * sigma * close
    stop = close - rd if side == "BUY" else close + rd
    target = close + 1.5 * rd if side == "BUY" else close - 1.5 * rd
    drift = merton_snap.get("drift_adjust", 0.0)
    bs_prob = bs.hit_probability(close, target, stop, sigma, HORIZON,
                                 drift=drift)
    jap = merton.jump_adjusted_barrier_probability(bs_prob, side, HORIZON)
    conf = 50
    conf += min(20, abs(dev_atr) * 8)
    conf += int((jap - 0.5) * 40)
    conf += 10
    conf += int((1 - jump_risk / 100.0) * 10)
    conf += 5
    conf = clamp(conf, 0, 95)
    if jap < BS_MIN:
        print("GATE9 candle %d side=%s dev_atr=%+.2f bs_prob=%.3f jap=%.3f jump_risk=%.0f conf=%d drift=%.6f" % (
            i, side, dev_atr, bs_prob, jap, jump_risk, conf, drift))
