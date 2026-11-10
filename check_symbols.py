from market_data.candle_service import CandleService
cs = CandleService()
for sym in ['BTCUSD', 'ETHUSD', 'DOGEUSD', 'SOLUSD', 'XRPUSD', 'PAXGUSD']:
    try:
        c = cs.load(symbol=sym, resolution='1m')
        print(sym, len(c), '1m candles, last=', c[-1]['time'])
    except Exception as e:
        print(sym, 'ERROR', e)