import sys
sys.path.insert(0, 'E:\\Project-Aegis 3.0 - Copy')
from strategy.xrp_scalp.xrp_scalp import XRPScalpStrategy
from market_data.candle_service import CandleService

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
last = candles[-1]['time']
print('Total candles:', len(candles))

# Test with last 500 candles
w = candles[-500:]

s = XRPScalpStrategy()
signals = 0
valid_signals = 0
rejection_reasons = {}

for i in range(20, len(w) - 1):
    analysis = {
        'candles': w[:i+1],
        'indicators': {'atr14': 0.002},
        'balance': 2.0,
        'regime': 'TRENDING_BULL',
        'symbol': 'XRPUSD',
        'trade_mode': 'SCALP'
    }
    r = s.evaluate(analysis)
    if r.get('side'):
        signals += 1
        if r.get('valid'):
            valid_signals += 1
            if valid_signals <= 10:
                print(f'  Valid {valid_signals}: {r["side"]} conf={r["confidence"]} '
                      f'SL={r.get("structural_sl",0):.4f} TP={r.get("structural_tp",0):.4f} '
                      f'rest={str(r.get("rest_level", None))[:20]}')
        else:
            if signals - valid_signals <= 5:
                print(f'  Rejected: {r["side"]} reason={r["reason"][:60]}')
            rejection_reasons[r.get('reason', '?')] = rejection_reasons.get(r.get('reason', '?'), 0) + 1

print(f'\nTotal signals: {signals}')
print(f'Valid signals: {valid_signals}')
print(f'Rejection reasons: {rejection_reasons}')
print(f'Freq (500 candles): {signals/(500/1440):.1f}/day')
