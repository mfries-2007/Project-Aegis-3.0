# AEGIS — Product Idea

## One-line idea

AEGIS is a desktop crypto-trading decision assistant that turns live market
data, technical structure, strategy research, and risk controls into
explainable, auditable trade decisions — without placing real-money orders
automatically.

## The problem

Crypto traders often have to assemble a decision from several disconnected
tools:

- charts and indicators in one place;
- order-book and market data in another;
- risk calculations in a spreadsheet;
- paper trades and notes in separate files; and
- backtest results that may ignore fees, slippage, regime, or sample size.

This makes it difficult to answer the questions that matter before entering a
trade:

1. What is the market doing?
2. Which setup, if any, is present?
3. Where are entry, invalidation, and targets?
4. Is the expected outcome worth the risk and trading costs?
5. Has this setup worked often enough in comparable conditions?
6. Can the decision and its result be reviewed later?

## The solution

AEGIS brings the decision loop into one local Windows desktop terminal:

1. Ingest live BTCUSD and ETHUSD market data.
2. Calculate indicators, market regime, momentum, and price structure.
3. Detect explainable setups such as trend, pullback, breakout, range,
   liquidity sweep, and fair-value-gap opportunities.
4. Produce a structured recommendation containing bias, entry, stop-loss,
   targets, confidence, risk, and execution-readiness.
5. Let the user review the recommendation and manage an isolated paper trade.
6. Persist the market context, decision, lifecycle events, and outcome.
7. Replay historical data and compare strategies using realistic costs.
8. Use accumulated evidence to distinguish promising setups from
   small-sample or overfit results.

## Who it is for

### Discretionary crypto traders

They want a faster, more disciplined way to evaluate trades without losing
human judgment or control.

### Strategy researchers

They want reproducible backtests, paper-trading evidence, regime breakdowns,
walk-forward analysis, and complete trade ledgers.

### Risk-conscious operators

They want visible positions, drawdown, lifecycle state, recovery after restart,
and an audit trail instead of hidden automation.

## Core promise

**AEGIS does not tell the user to trust a black box. It shows the evidence
behind a decision, quantifies the risk, records what happened, and makes
automation earn permission through validation.**

## What makes it different

- **Explainable by design:** recommendations expose the setup, regime,
  confluence, invalidation, targets, and confidence rather than returning only
  a buy/sell label.
- **Manual-first safety:** analysis is the default; paper trading is isolated;
  live orders remain under explicit user control.
- **Research connected to execution:** the same decision contract can be
  inspected in the terminal, replayed in backtests, and evaluated after a
  paper trade closes.
- **Realistic performance measurement:** fees, slippage, position size,
  leverage, drawdown, expectancy, MFE/MAE, and out-of-sample results matter.
- **Auditable local data:** decisions, context, events, and outcomes are
  persisted locally so a result can be reconstructed and reviewed.
- **Focused scope:** the first product concentrates on supported crypto markets
  and a reliable decision workflow instead of pretending to support every
  exchange or asset class.

## Product boundaries

AEGIS is a decision-support and research tool, not a promise of profitability.
It does not guarantee a win rate, automatically change thresholds to improve
results, or perform unattended real-money trading in its current scope.
Recommendations are evidence to review, not financial advice.

## Long-term direction

The long-term goal is a **validated trading operating system for one person**:
one place to observe markets, test ideas, practice safely, review decisions,
and gradually enable only the capabilities that meet explicit statistical and
risk gates.

Any future sandbox automation should remain opt-in, constrained, observable,
and independently approved. Unrestricted live automation is not the product
vision.

## Short pitch

> AEGIS is an explainable crypto-trading copilot for disciplined traders:
> live market intelligence, risk-aware recommendations, paper-trade learning,
> and realistic strategy validation in one auditable desktop terminal.
