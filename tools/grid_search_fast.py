from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp import xrp_trend_scalper as ts
import json

with open('data/candles/XRPUSD/1m.json') as f:
    data = json.load(f)
if isinstance(data,dict): candles = data.get('candles',data)
elif isinstance(data,list): candles = data
else: candles = list(data)
candles = candles[-1129:]
best = None
best_roi = -999
results = []
for merton in [40,50,60,70,80]:
    for conf in [65,70,75]:
        for bs in [0.65,0.7,0.75]:
            for dev in [0.001,0.0012,0.0015]:
                for sp in [0.0025,0.003,0.0035]:
                    for te in [0.005,0.006,0.007]:
                        for cd in [15,20,25,30]:
                            ts.TS_MERTON_MAX_RISK=merton; ts.TS_MIN_CONFIDENCE=conf; ts.TS_BS_MIN_PROB=bs
                            ts.TS_DEVIATION_ENTRY=dev; ts.TS_STOP_PCT=sp; ts.TS_TREND_EXTENSION=te; ts.TS_COOLDOWN_CANDLES=cd
                            ts.TS_MAX_LOTS=100; ts.TS_MAX_CONSECUTIVE_LOSS=1000; ts.TS_MAX_DAILY_LOSS_PCT=1.0; ts.TS_MAX_FEE_SHARE=0.99
                            s = XRPTrendScalper()
                            STARTING_BALANCE=5.0; equity=STARTING_BALANCE; trades=[]
                            for i in range(80, len(candles)):
                                window = candles[max(0,i-250):i+1]
                                res = s.evaluate({'candles':window,'indicators':{},'regime':'TREND','balance':equity,'symbol':'XRPUSD'})
                                if not res.get('valid'): continue
                                side = res.get('side')
                                if side in ['BUY','SELL']:
                                    entry=float(candles[i]['close']); stop=res['structural_sl']; target=res['structural_tp']
                                    lots=res.get('lots',50)
                                    margin_req=entry*lots*1.0/100.0
                                    if margin_req>equity*0.25: lots=min(lots,(equity*0.25*100.0)/entry)
                                    if lots<0.01: continue
                                    outcome=None; exit_px=None
                                    for j in range(i+1,min(i+60,len(candles))):
                                        h=float(candles[j]['high']); l=float(candles[j]['low'])
                                        if side=='BUY':
                                            if l<=stop: outcome='LOSS'; exit_px=stop; break
                                            elif h>=target: outcome='WIN'; exit_px=target; break
                                        else:
                                            if h>=stop: outcome='LOSS'; exit_px=stop; break
                                            elif l<=target: outcome='WIN'; exit_px=target; break
                                    if outcome is None:
                                        exit_px=float(candles[min(i+60,len(candles)-1)]['close'])
                                        pnl_close=(exit_px-entry)*lots if side=='BUY' else (entry-exit_px)*lots
                                        if pnl_close>0: outcome='WIN'
                                        else: outcome='LOSS'
                                    else:
                                        pnl_close=(exit_px-entry)*lots if side=='BUY' else (entry-exit_px)*lots
                                    maker_fee=entry*lots*1.0*0.0002*1.18
                                    equity += pnl_close - maker_fee
                                    trades.append({'pnl':pnl_close-maker_fee,'entry':entry,'lots':lots,'result':outcome})
                                    try:
                                        s._open_trade=None
                                        if pnl_close-maker_fee<0: s._consecutive_losses+=1
                                        else: s._consecutive_losses=0
                                    except: pass
                            if len(trades) < 2: continue
                            wins=[t for t in trades if t['result']=='WIN']
                            losses=[t for t in trades if t['result']=='LOSS']
                            wr=len(wins)/len(trades)*100 if trades else 0
                            gross_win=sum(t['pnl'] for t in wins)
                            gross_loss=abs(sum(t['pnl'] for t in losses))
                            pf=gross_win/gross_loss if gross_loss>0 else float('inf')
                            fee_total=sum(t['entry']*t['lots']*1.0*0.0002*1.18 for t in trades)
                            fee_share=fee_total/(gross_win+gross_loss)*100 if (gross_win+gross_loss)>0 else 0
                            roi=((equity/STARTING_BALANCE)-1)*100
                            if fee_share < 12 and wr >= 50:
                                if roi > best_roi:
                                    best_roi = roi
                                    best = (merton,conf,bs,dev,sp,te,cd,roi,wr,pf,len(trades),fee_share,equity)
                                    print('NEW BEST', best)
print('FINAL:', best)
