import json, os
import numpy as np

symbols = ['BTCUSD', 'DOGEUSD', 'ETHUSD', 'PAXGUSD', 'SOLUSD', 'XRPUSD']
timeframes = ['1m', '5m', '15m', '1h']

results = []
for sym in symbols:
    for tf in timeframes:
        path = f'data/candles/{sym}/{tf}.json'
        if not os.path.exists(path):
            continue
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, dict):
            candles = data.get('candles', data)
        elif isinstance(data, list):
            candles = data
        else:
            candles = list(data)
        if len(candles) < 100:
            continue
        closes = np.array([float(c['close']) for c in candles], dtype=np.float64)
        highs = np.array([float(c['high']) for c in candles], dtype=np.float64)
        lows = np.array([float(c['low']) for c in candles], dtype=np.float64)
        
        total_ret = (closes[-1] / closes[0] - 1) * 100
        runmax = np.maximum.accumulate(closes)
        max_dd = ((runmax - closes) / runmax).max() * 100
        price_range = (highs.max() - lows.min()) / closes[0] * 100
        rets = np.diff(np.log(closes))
        hourly_vol = np.std(rets) * np.sqrt(60) * 100
        
        results.append((sym, tf, len(candles), total_ret, max_dd, price_range, hourly_vol))

results.sort(key=lambda x: -x[5])  # sort by price range desc
print('Symbol    TF   Candles TotalRet% MaxDD% PriceRange% Vol%')
for r in results:
    print(f'{r[0]:<10} {r[1]:<5} {r[2]:<8} {r[3]:<10.2f} {r[4]:<8.2f} {r[5]:<12.2f} {r[6]:<8.3f}')
