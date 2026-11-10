import os
os.environ['AEGIS_MIN_CONFLUENCE_REASONS'] = '1'
os.environ['AEGIS_MAKER_FILL_PROBABILITY'] = '1.0'
os.environ['AEGIS_LEVERAGE_AT_MAX'] = '1'
os.environ['AEGIS_QUIET'] = '1'

from strategy.xrp_scalp.xrp_scalp import XRPScalpStrategy
from strategy.registry import classes_for_symbol, base_strategy_name
from config.strategy_config import is_strategy_enabled, get_min_confidence
from decision.collection_mode import collection_confidence_floor
from market_data.candle_service import CandleService

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
last = candles[-1]['time']
cutoff = last - 1*24*3600
w = [c for c in candles if c['time'] >= cutoff]

# Check strategy registration
classes = classes_for_symbol('XRPUSD')
xs_strategies = [c for c in classes if 'SCALP' in c.name or 'scalp' in c.name.lower()]
print('XRP SCALP strategies registered:', [c.name for c in xs_strategies])

# Check config
print()
print('is_strategy_enabled(XRPUSD, SCALP, SCALP):', is_strategy_enabled('XRPUSD', 'SCALP', 'SCALP'))
print('get_min_confidence(XRPUSD, SCALP):', get_min_confidence('XRPUSD', 'SCALP'))
print('collection_confidence_floor(XRPUSD, SCALP):', collection_confidence_floor('XRPUSD', 'SCALP'))

# Test strategy directly
s = XRPScalpStrategy()
print()
print('Strategy name:', s.name)
print('Strategy MIN_CONFIDENCE:', s.MIN_CONFIDENCE)

# Test evaluate on several candles
signals = 0
valid = 0
for i in range(20, min(100, len(w))):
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
            valid += 1
            if valid <= 5:
                print(f'  Signal {valid}: {r["side"]} conf={r["confidence"]} reason={r["reason"][:60]}')
        else:
            if signals <= 5:
                print(f'  Rejected: {r["side"]} reason={r["reason"][:60]}')

print(f'\nTotal signals in first 80 candles: {signals}')
print(f'Valid signals: {valid}')
