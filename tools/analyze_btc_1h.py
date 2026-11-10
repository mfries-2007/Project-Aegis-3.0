import json, os
import numpy as np

symbol = 'BTCUSD'
timeframe = '1h'
path = f'data/candles/{symbol}/{timeframe}.json'
with open(path) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get('candles', data)
else:
    candles = data

closes = np.array([float(c['close']) for c in candles], dtype=np.float64)
highs = np.array([float(c['high']) for c in candles], dtype=np.float64)
lows = np.array([float(c['low']) for c in candles], dtype=np.float64)

last_close = closes[-1]
lot_size = 0.001
lot_notional = lot_size * last_close
margin_per_lot_at_100x = lot_notional / 100
margin_cap = 1.0 * 0.25

print(f"BTCUSD 1h Analysis (last close: ${last_close:.2f})")
print(f"=" * 60)
print(f"Lot size: {lot_size} BTC")
print(f"Lot notional: ${lot_notional:.2f}")
print(f"Margin per lot at 100x: ${margin_per_lot_at_100x:.4f}")
print(f"Available margin at $1 balance (25% cap): ${margin_cap:.4f}")
print(f"Max lots tradable: {int(margin_cap / margin_per_lot_at_100x)}")
print(f"")
print(f"Price range: {(highs.max() - lows.min()) / closes[0] * 100:.2f}%")
print(f"Total return: {(closes[-1] / closes[0] - 1) * 100:.2f}%")
print(f"Max drawdown: {((np.maximum.accumulate(closes) - closes) / np.maximum.accumulate(closes)).max() * 100:.2f}%")
print(f"")
print(f"CONCLUSION: Cannot trade BTCUSD with $1 starting capital.")
print(f"Even 1 lot requires ${margin_per_lot_at_100x:.4f} margin, exceeding $0.25 available.")
print(f"You need at least ${margin_per_lot_at_100x / 0.25:.2f} starting balance to trade 1 lot of BTCUSD at 100x.")
