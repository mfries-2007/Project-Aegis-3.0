import sys
sys.path.insert(0, 'E:\\Project-Aegis 3.0 - Copy')
from strategy.xrp_scalp.xrp_scalp import XRPScalpStrategy
from market_data.candle_service import CandleService
from decision.confluence_engine import ConfluenceEngine

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
last = candles[-1]['time']

# Test with last 500 candles
w = candles[-500:]

s = XRPScalpStrategy()
ce = ConfluenceEngine()

signals = 0
valid_signals = 0
rejection_reasons = {}

for i in range(20, len(w) - 1):
    analysis = {
        'candles': w[:i+1],
        'indicators': {'atr14': 0.002},
        'balance': 1.0,
        'regime': 'TRENDING_BULL',
        'symbol': 'XRPUSD',
        'trade_mode': 'SCALP'
    }
    r = s.evaluate(analysis)
    if r.get('side'):
        signals += 1
        if r.get('valid'):
            valid_signals += 1
        else:
            reason = r.get('reason', '?')
            rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1

print(f'Strategy signals: {signals}')
print(f'Valid signals: {valid_signals}')
print(f'Rejection reasons: {rejection_reasons}')

# Check confluence for a sample candle
print()
print('=== Confluence Check ===')
ce_instance = ConfluenceEngine()
for i in [50, 100, 150, 200]:
    analysis = {
        'candles': w[:i+1],
        'indicators': {'atr14': 0.002},
        'balance': 1.0,
        'regime': 'TRENDING_BULL',
        'symbol': 'XRPUSD',
        'trade_mode': 'SCALP'
    }
    conf = ce_instance.calculate(analysis)
    print(f'Candle {i}: bias={conf.get("bias")}, bull_score={conf.get("bull_score")}, bear_score={conf.get("bear_score")}, reasons={conf.get("reasons")}')
