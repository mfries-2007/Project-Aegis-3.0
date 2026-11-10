from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp import xrp_trend_scalper as ts
import json

configs = [
    dict(name='t1', MERTON_MAX_RISK=90, MIN_CONFIDENCE=55, BS_MIN_PROB=0.58, DEVIATION_ENTRY=0.0006, STOP_PCT=0.0018, TREND_EXTENSION=0.0035, COOLDOWN_CANDLES=8),
    dict(name='t2', MERTON_MAX_RISK=85, MIN_CONFIDENCE=58, BS_MIN_PROB=0.59, DEVIATION_ENTRY=0.0007, STOP_PCT=0.0019, TREND_EXTENSION=0.0038, COOLDOWN_CANDLES=9),
    dict(name='t3', MERTON_MAX_RISK=75, MIN_CONFIDENCE=62, BS_MIN_PROB=0.62, DEVIATION_ENTRY=0.0009, STOP_PCT=0.0022, TREND_EXTENSION=0.0045, COOLDOWN_CANDLES=12),
    dict(name='t4', MERTON_MAX_RISK=65, MIN_CONFIDENCE=67, BS_MIN_PROB=0.67, DEVIATION_ENTRY=0.0011, STOP_PCT=0.0028, TREND_EXTENSION=0.0055, COOLDOWN_CANDLES=18),
]
with open('data/candles/XRPUSD/1m.json') as f:
    data = json.load(f)
if isinstance(data,dict): candles = data.get('candles',data)
elif isinstance(data,list): candles = data
else: candles = list(data)
candles = candles[-1129:]
for cfg in configs:
    ts.TS_MERTON_MAX_RISK = cfg['MERTON_MAX_RISK']
    ts.TS_MIN_CONFIDENCE = cfg['MIN_CONFIDENCE']
    ts.TS_BS_MIN_PROB = cfg['BS_MIN_PROB']
    ts.TS_DEVIATION_ENTRY = cfg['DEVIATION_ENTRY']
    ts.TS_STOP_PCT = cfg['STOP_PCT']
    ts.TS_TREND_EXTENSION = cfg['TREND_EXTENSION']
    ts.TS_COOLDOWN_CANDLES = cfg['COOLDOWN_CANDLES']
    ts.TS_MAX_LOTS = 100; ts.TS_MAX_CONSECUTIVE_LOSS = 1000; ts.TS_MAX_DAILY_LOSS_PCT = 1.0; ts.TS_MAX_FEE_SHARE = 0.99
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
            for j in range(i+1,min(i+120,len(candles))):
                h=float(candles[j]['high']); l=float(candles[j]['low'])
                if side=='BUY':
                    if l<=stop: outcome='LOSS'; exit_px=stop; break
                    elif h>=target: outcome='WIN'; exit_px=target; break
                else:
                    if h>=stop: outcome='LOSS'; exit_px=stop; break
                    elif l<=target: outcome='WIN'; exit_px=target; break
            if outcome is None:
                exit_px=float(candles[min(i+120,len(candles)-1)]['close'])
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
    wins=[t for t in trades if t['result']=='WIN']
    losses=[t for t in trades if t['result']=='LOSS']
    wr=len(wins)/len(trades)*100 if trades else 0
    gross_win=sum(t['pnl'] for t in wins)
    gross_loss=abs(sum(t['pnl'] for t in losses))
    pf=gross_win/gross_loss if gross_loss>0 else float('inf')
    fee_total=sum(t['entry']*t['lots']*1.0*0.0002*1.18 for t in trades)
    fee_share=fee_total/(gross_win+gross_loss)*100 if (gross_win+gross_loss)>0 else 0
    roi = ((equity/STARTING_BALANCE)-1)*100
    print(f"{cfg['name']}: T:{len(trades)} WR:{wr:.1f}% PF:{pf:.2f} Final:${equity:.4f} ROI:{roi:.1f}% Fee:{fee_share:.1f}%")
