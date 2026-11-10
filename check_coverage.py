"""Report XRP archive coverage."""
import datetime as dt

from market_data.candle_service import CandleService

cs = CandleService()
for sym in ("XRPUSD",):
    for res in ("1m", "5m", "15m"):
        c = cs.load(symbol=sym, resolution=res) or []
        if c:
            first = dt.datetime.fromtimestamp(int(c[0]["time"]), dt.timezone.utc)
            last = dt.datetime.fromtimestamp(int(c[-1]["time"]), dt.timezone.utc)
            span = (int(c[-1]["time"]) - int(c[0]["time"])) / 86400.0
            print(f"{sym} {res}: {len(c):,} candles  {first} -> {last}  ({span:.1f} days)")
        else:
            print(f"{sym} {res}: EMPTY")