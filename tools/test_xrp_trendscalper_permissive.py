from strategy.xrp_scalp import xrp_trend_scalper as ts
ts.TS_MERTON_MAX_RISK = 1000
ts.TS_MIN_CONFIDENCE = 0
ts.TS_BS_MIN_PROB = 0.01
ts.TS_DEVIATION_ENTRY = 0.00001
ts.TS_COOLDOWN_CANDLES = 0
ts.TS_MAX_CONSECUTIVE_LOSS = 1000
ts.TS_MAX_DAILY_LOSS_PCT = 1.0
ts.TS_MAX_FEE_SHARE = 0.99
ts.TS_MAX_LOTS = 100
ts.TS_STOP_PCT = 0.0015
ts.TS_TREND_EXTENSION = 0.003

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
import json
import os
s = XRPTrendScalper()
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data,dict): candles=data.get("candles",data)
elif isinstance(data,list): candles=data
else: candles=list(data)
candles=candles[-1129:]
STARTING_BALANCE = 5.0
equity = STARTING_BALANCE
trades = []
open_trade = None
for i in range(80, len(candles)):
    window_candles = candles[max(0,i-250):i+1]
    res = s.evaluate({"candles":window_candles,"indicators":{},"regime":"TREND","balance":equity,"symbol":"XRPUSD"})
    if not res.get("valid"): continue
    if open_trade is None and res.get("side") in ["BUY","SELL"]:
        side = res["side"]
        entry = float(candles[i]["close"])
        stop = res["stop_loss"]
        target = res["take_profit"]
        stop_dist = abs(entry-stop)
        risk_amount = equity*0.10
        lot_size_contract=1.0
        risk_per_lot = stop_dist*lot_size_contract
        if risk_per_lot<=0: continue
        lots = risk_amount/risk_per_lot
        margin_req = entry*lots*lot_size_contract/100.0
        if margin_req > equity*0.25: continue
        if lots < 0.01: continue
        if lots > 100: lots=100
        open_trade = {"side":side,"entry":entry,"stop":stop,"target":target,"lots":lots}
        continue
    if open_trade is not None:
        side = open_trade["side"]; ep=open_trade["entry"]; sp=open_trade["stop"]; tp=open_trade["target"]; lots=open_trade["lots"]
        high=float(candles[i]["high"]); low=float(candles[i]["low"])
        hit=None
        if side=="BUY":
            if low<=sp: hit=("LOSS",sp)
            elif high>=tp: hit=("WIN",tp)
        else:
            if high>=sp: hit=("LOSS",sp)
            elif low<=tp: hit=("WIN",tp)
        if hit:
            rtype,px=hit
            lot_size_contract=1.0
            pnl = (px-ep)*lots*lot_size_contract if side=="BUY" else (ep-px)*lots*lot_size_contract
            maker_fee = ep*lots*lot_size_contract*0.0002*1.18
            equity += pnl-maker_fee
            trades.append({"side":side,"entry":ep,"exit":px,"result":rtype,"pnl":pnl-maker_fee,"lots":lots})
            open_trade=None
            try:
                if pnl-maker_fee<0: s._consecutive_losses+=1
                else: s._consecutive_losses=0
            except: pass
            continue
if open_trade is not None:
    c=float(candles[-1]["close"]); ep=open_trade["entry"]; lots=open_trade["lots"]; side=open_trade["side"]
    lot_size_contract=1.0
    pnl=(c-ep)*lots*lot_size_contract if side=="BUY" else (ep-c)*lots*lot_size_contract
    maker_fee=ep*lots*lot_size_contract*0.0002*1.18
    equity+=pnl-maker_fee
    trades.append({"side":side,"entry":ep,"exit":c,"result":"WIN" if pnl-maker_fee>0 else "LOSS","pnl":pnl-maker_fee,"lots":lots})
wins=[t for t in trades if t["result"]=="WIN"]
losses=[t for t in trades if t["result"]=="LOSS"]
wr=len(wins)/len(trades)*100 if trades else 0
gross_win=sum(t["pnl"] for t in wins); gross_loss=abs(sum(t["pnl"] for t in losses))
pf=gross_win/gross_loss if gross_loss>0 else float('inf')
fee_total=sum(t['entry']*t['lots']*1.0*0.0002*1.18 for t in trades)
fee_share = fee_total/(gross_win+gross_loss)*100 if (gross_win+gross_loss)>0 else 0
print("="*90)
print(f"XRPUSD 1m - XRPTrendScalper (PERMISSIVE) - START:${STARTING_BALANCE:.2f} FINAL:${equity:.4f} ROI:{((equity/STARTING_BALANCE)-1)*100:.2f}%")
print("="*90)
print(f"Trades:{len(trades)} W:{len(wins)} L:{len(losses)} WR:{wr:.1f}% PF:{pf:.2f} FeeShare:{fee_share:.2f}%")
for t in trades[:15]:
    print(f"  {t['side']:4s} E:{t['entry']:.5f} X:{t['exit']:.5f} {t['result']:4s} PnL:${t['pnl']:.4f} L:{t['lots']:.2f}")
if len(trades)>15: print(f"  ... {len(trades)-15} more")
print("="*90)
