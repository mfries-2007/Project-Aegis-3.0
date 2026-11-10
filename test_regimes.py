import sys
sys.path.insert(0, 'E:\\Project-Aegis 3.0 - Copy')
from strategy.xrp_scalp.xrp_scalp import XRPScalpStrategy
from market_data.candle_service import CandleService

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
last = candles[-1]['time']
cutoff = last - 1*24*3600
w = [c for c in candles if c['time'] >= cutoff]

s = XRPScalpStrategy()

# Test with all regimes
for regime in ['TRENDING_BULL', 'TRENDING_BEAR', 'RANGING', 'TRANSITION']:
    signals = 0
    valid = 0
    for i in range(20, len(w)):
        analysis = {
            'candles': w[:i+1],
            'indicators': {'atr14': 0.002},
            'balance': 1.0,
            'regime': regime,
            'symbol': 'XRPUSD',
            'trade_mode': 'SCALP'
        }
        r = s.evaluate(analysis)
        if r.get('side'):
            signals += 1
            if r.get('valid'):
                valid += 1
    print(f'Regime {regime}: signals={signals}, valid={valid}')

# Also check what ATR values look like
print()
print('Sample ATR values:')
for i in [50, 100, 200, 500]:
    if i < len(w):
        atr = abs(float(w[i]['high']) - float(w[i]['low']))
        close = float(w[i]['close'])
        print(f'  Candle {i}: close={close:.4f}, atr={atr:.6f}, atr%={atr/close*100:.4f}%')
