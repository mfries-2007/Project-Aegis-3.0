from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp import xrp_trend_scalper as ts
ts.TS_MERTON_MAX_RISK = 1000
ts.TS_MIN_CONFIDENCE = 0
ts.TS_BS_MIN_PROB = 0.01
ts.TS_DEVIATION_ENTRY = 0.00001
ts.TS_COOLDOWN_CANDLES = 0
ts.TS_MAX_LOTS = 100
ts.TS_STOP_PCT = 0.0015
ts.TS_TREND_EXTENSION = 0.003
ts.TS_MAX_CONSECUTIVE_LOSS = 1000
ts.TS_MAX_DAILY_LOSS_PCT = 1.0
ts.TS_MAX_FEE_SHARE = 0.99

s = XRPTrendScalper()
import json
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data,dict): candles = data.get("candles",data)
elif isinstance(data,list): candles = data
else: candles = list(data)
candles = candles[-1129:]

STARTING_BALANCE = 5.0
equity = STARTING_BALANCE
trades = []
for i in range(60, len(candles)):
    window = candles[max(0,i-250):i+1]
    res = s.evaluate({"candles":window,"indicators":{},"regime":"TREND","balance":equity,"symbol":"XRPUSD"})
    if not res.get("valid"): 
        continue
    side = res.get("side")
    if side in ["BUY", "SELL"]:
        entry = float(candles[i]["close"])
        stop = res["structural_sl"]
        target = res["structural_tp"]
        stop_dist = abs(entry-stop)
        risk_amount = equity * 0.10
        lot_size_contract = 1.0
        risk_per_lot = stop_dist * lot_size_contract
        if risk_per_lot <= 0: continue
        lots = risk_amount / risk_per_lot
        margin_req = entry * lots * lot_size_contract / 100.0
        if margin_req > equity * 0.25: continue
        if lots < 0.01: continue
        if lots > 100: lots = 100
        outcome = None
        exit_px = None
        for j in range(i+1, min(i+120, len(candles))):
            h = float(candles[j]["high"])
            l = float(candles[j]["low"])
            if side == "BUY":
                if l <= stop:
                    outcome = "LOSS"; exit_px = stop; break
                elif h >= target:
                    outcome = "WIN"; exit_px = target; break
            else:
                if h >= stop:
                    outcome = "LOSS"; exit_px = stop; break
                elif l <= target:
                    outcome = "WIN"; exit_px = target; break
        if outcome is None:
            exit_px = float(candles[min(i+120, len(candles)-1)]["close"])
            pnl_close = (exit_px-entry)*lots*lot_size_contract if side=="BUY" else (entry-exit_px)*lots*lot_size_contract
            outcome = "WIN" if pnl_close > 0 else "LOSS"
        else:
            pnl_close = (exit_px-entry)*lots*lot_size_contract if side=="BUY" else (entry-exit_px)*lots*lot_size_contract
        maker_fee = entry*lots*lot_size_contract*0.0002*1.18
        equity += pnl_close - maker_fee
        trades.append({"side":side,"entry":entry,"exit":exit_px,"result":outcome,"pnl":pnl_close-maker_fee,"lots":lots})
        try:
            s._open_trade = None
            if pnl_close-maker_fee < 0: s._consecutive_losses += 1
            else: s._consecutive_losses = 0
        except Exception:
            pass

wins = [t for t in trades if t["result"]=="WIN"]
losses = [t for t in trades if t["result"]=="LOSS"]
wr = len(wins)/len(trades)*100 if trades else 0
gross_win = sum(t["pnl"] for t in wins)
gross_loss = abs(sum(t["pnl"] for t in losses))
pf = gross_win/gross_loss if gross_loss>0 else float("inf")
fee_total = sum(t["entry"]*t["lots"]*1.0*0.0002*1.18 for t in trades)
fee_share = fee_total/(gross_win+gross_loss)*100 if (gross_win+gross_loss)>0 else 0
print("="*90)
print(f"XRPUSD 1m - XRPTrendScalper (PERMISSIVE SIM) - START:${STARTING_BALANCE:.2f} FINAL:${equity:.4f} ROI:{((equity/STARTING_BALANCE)-1)*100:.2f}%")
print("="*90)
print(f"Trades:{len(trades)} W:{len(wins)} L:{len(losses)} WR:{wr:.1f}% PF:{pf:.2f} FeeShare:{fee_share:.2f}%")
for t in trades[:20]:
    print(f"  {t['side']:4s} E:{t['entry']:.5f} X:{t['exit']:.5f} {t['result']:4s} PnL:${t['pnl']:.4f} L:{t['lots']:.2f}")
if len(trades)>20: print(f"  ... {len(trades)-20} more")
print("="*90)
