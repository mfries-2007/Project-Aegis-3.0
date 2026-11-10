import json, os
import numpy as np

# Check lot sizes and margin requirements at max leverage for $1 capital
symbols = ['BTCUSD', 'DOGEUSD', 'ETHUSD', 'PAXGUSD', 'SOLUSD', 'XRPUSD']

print("Lot size analysis for $1 starting capital (100x leverage, 25% margin cap = $0.25):")
print(f"{'Symbol':<10} {'Lot Size':<12} {'Lot Notional':<15} {'Margin/Lot':<12} {'Max Lots':<10} {'Tradeable?'}")
print("-" * 80)

for sym in symbols:
    path = f'data/candles/{symbol}/1h.json'
    if not os.path.exists(path):
        continue
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        candles = data.get('candles', data)
    else:
        candles = data
    if not candles:
        continue
    last_close = float(candles[-1]['close'])
    
    spec_map = {
        'BTCUSD': (0.001, 100.0), 'DOGEUSD': (100.0, 100.0), 'ETHUSD': (0.01, 200.0),
        'PAXGUSD': (0.001, 100.0), 'SOLUSD': (1.0, 100.0), 'XRPUSD': (1.0, 100.0)
    }
    lot_size, max_lev = spec_map.get(sym, (1.0, 100.0))
    
    lot_notional = lot_size * last_close
    margin_per_lot = lot_notional / max_lev
    margin_cap = 1.0 * 0.25  # $0.25 available margin
    max_lots = int(margin_cap / margin_per_lot)
    tradeable = max_lots >= 1
    
    print(f'{sym:<10} {lot_size:<12} ${lot_notional:<14.2f} ${margin_per_lot:<11.4f} {max_lots:<10} {tradeable}')
