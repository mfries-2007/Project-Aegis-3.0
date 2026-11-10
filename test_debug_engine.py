import os
os.environ['AEGIS_MIN_CONFLUENCE_REASONS'] = '1'
os.environ['AEGIS_MAKER_FILL_PROBABILITY'] = '1.0'
os.environ['AEGIS_LEVERAGE_AT_MAX'] = '1'
os.environ['AEGIS_QUIET'] = '1'
os.environ['AEGIS_DEBUG'] = '1'

from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService
from app.services.analysis_service import AnalysisService

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
last = candles[-1]['time']
cutoff = last - 1*24*3600
w = [c for c in candles if c['time'] >= cutoff]

runner = BacktestRunner(AnalysisService(), cost_model=cost_model_for_leg('XRPUSD','SCALP'), exit_policy=ExitPolicy.binary())
r = runner.run(candles=w, balance=1.0, symbol='XRPUSD', trade_mode='SCALP')
rep = r['report']
print('Total trades:', rep.get('trades'))
print('Net PnL:', rep.get('net_pnl'))
print('Win rate:', rep.get('win_rate'))
stats = rep.get('strategy_stats', {})
for k,v in stats.items():
    if v.get('trades',0) > 0:
        print(' ', k, 'trades=', v.get('trades'), 'WR=', round(v.get('win_rate',0),2), 'PF=', round(v.get('profit_factor',2),2), 'pnl=', round(v.get('pnl',0),4))

# Check funnel
from decision.decision_engine import funnel_report
print()
print('Funnel:', funnel_report())
