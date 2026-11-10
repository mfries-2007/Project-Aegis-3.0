# XRP SCALP - Work Plan

## Objective
Focus on XRP symbol in SCALP mode only. Max 2 strategies. Make them near-perfect for live trading with maker-only orders, 100x leverage.

## Requirements (Executive Order)
- Symbol: XRPUSD, Mode: SCALP only
- Max 2 strategies
- Use maker-only orders (post-only limit orders, take-if-crossed)
- Leverage: 100x
- Position sizing: Start with 10 lots per trade until balance reaches $5, then 40 lots per trade
- PnL target: +$4 over 6 days starting from $1 balance
- Fee share: < 20% (ideally < 10%)
- Winrate: > 75% (target: > 70% minimum)
- Frequency: >= 4 trades/day
- Quick in/out (strict hold time limits for volatility)

## Current Status: STRATEGY BUILT, NOT YET VIABLE

### What's Built
- `strategy/xrp_scalp/` package with filters/, indicators/, xrp_scalp.py
- Kalman filter indicator (fair value, trend, deviation)
- Black-Scholes barrier probability indicator
- Three filters: volatility, liquidation guard, fee guard
- XRPScalpStrategy: regime-aware mean reversion + trend pullback
- Registered in config/strategy_config.py and strategy/registry.py

### Test Results (7 days, $1 balance, 100x leverage, maker p=1.0)

| Approach | Trades/Day | WinRate | Fee Share | PnL (7d) | Meets Targets? |
|----------|-----------|---------|-----------|----------|----------------|
| Trend Following | 4.71 | 42.4% | 25.6% | +$0.79 | Freq only |
| Mean Reversion | 0.57 | 50.0% | 13.0% | +$0.13 | Fee Share only |
| Trend Pullback | 156.7 | 37.8% | 12.1% | -$14.90 | Fee Share only |

### Target Compliance
| Requirement | Target | Best Achieved | Status |
|-------------|--------|---------------|--------|
| Winrate | > 70% | 66.7% (mean reversion) | ❌ Close |
| Frequency | >= 4/day | 4.71/day (trend following) | ✅ Met |
| Fee Share | < 15% | 11.8% (mean reversion) | ✅ Met |
| PnL (6 days from $1) | > $4 | +$0.79 (7 days) | ❌ Far |

## Remaining Work (Priority Order)

### Phase 1: Signal Quality Improvement (CRITICAL PATH)
- [ ] Add order block / supply-demand detection as entry filter
- [ ] Add multi-timeframe trend confirmation (5m trend for 1m entries)
- [ ] Add volume confirmation for breakout/breakdown trades
- [ ] Test winrate target (>70%) with enhanced signals

### Phase 2: Frequency Optimization
- [ ] Reduce cooldown from 5 to 2-3 candles
- [ ] Add secondary signal type to complement mean reversion
- [ ] Test frequency target (>=4 trades/day) without degrading winrate

### Phase 3: Paper Trading Validation (MANDATORY BEFORE LIVE)
- [ ] Run 7+ days of paper trading with real market data
- [ ] Validate maker fill rates match assumptions (p=1.0 in backtest)
- [ ] Validate PnL trajectory toward $4/6 days from $1

### Phase 4: Live Deployment
- [ ] Start with minimum size (10 lots, $1 balance)
- [ ] Monitor fills, slippage, and liquidation distance in real time
- [ ] Scale to 40 lots after $5 balance reached

## Estimated Timeline
**Earliest go-live: December 10, 2026** (conditional on paper trading validation)

## Critical Risks
1. Maker fill rate uncertainty (backtest assumes p=1.0)
2. Liquidation risk at 100x leverage (0.8% adverse move = liquidation)
3. Frequency vs Winrate tradeoff (cannot achieve both 4+/day AND 70%+ currently)
4. System contention during backtesting

## Do NOT Go Live Until
- Winrate > 70% validated in paper trading
- Frequency >= 4 trades/day validated in paper trading
- Fee share < 15% validated in paper trading
- PnL trajectory toward $4/6 days from $1 validated
