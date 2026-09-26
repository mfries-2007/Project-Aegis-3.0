# HOW AEGIS THINKS — the loop, every judge, in plain English

*One page. Written 2026-09-26 so nobody has to reverse-engineer the code to
know what the machine is doing.*

## The loop (every ~3 seconds, while the app runs)

```
candles → indicators → strategies → judges → verdict → (automation) → trade
                                                          ↓
                                              paper/demo fills + records
                                                          ↓
                                     nightly learning → config/evidence updates
```

1. **Market data in.** 1m/5m/15m candles stream from the exchange and land
   in `data/candles/<SYMBOL>/`. Every symbol on the roster (BTC, ETH, SOL,
   DOGE) is processed, not just the one the GUI has selected — the
   always-on scanner (`app/services/always_on_scanner.py`) rotates
   symbol × mode (SCALP/SWING) every 90 seconds through the same pipeline.

2. **Indicators.** EMA, ATR, MACD, RSI, Donchian channels, VWAP, swing
   levels, volume — computed from the candles (`analysis/` layer).

3. **Strategies propose.** Each strategy in the roster reads the analysis
   and either emits a candidate (side, confidence, stop/target geometry)
   or passes. A candidate is only a *proposal* — nothing trades yet.
   The roster lives in `strategy/strategy_engine.py`; per-symbol tuning
   ("moulding") is applied from `config/strategy_config.py` so the same
   code can trade BTC differently from ETH without forks.

## The judges (in the order a candidate meets them)

A proposal must survive **every** layer below to become a trade. Each
judge is fail-open *for research layers* (they lower confidence, never
block outright) and fail-closed *for safety* (they can and should block).

| # | Judge | Where | What it does |
|---|-------|-------|--------------|
| 1 | **Validity** | strategy itself | Geometry present: enough candles, regime matches the strategy's premise, level actually exists. No geometry → no candidate. |
| 2 | **Confidence floor** | `config/strategy_config.get_min_confidence` | Per-symbol, per-strategy minimum score (70–75). Below it, the candidate is not even shown. |
| 3 | **ML confidence model** | `learning/model_trainer`, `decision/confidence_ai` | Learned P(trade profitable) from closed rows; when shipped, multiplies confidence down for features the model distrusts. Fail-open. |
| 4 | **Regime evidence table** | `decision/regime_evidence.py` | Verdicts per strategy×regime×symbol cell from real rounds (KEEP/REPAIR/RETIRE ladder). REPAIR cells dampen confidence. Fail-open. |
| 5 | **Decay monitor** | `learning/decay_monitor.py`, `decision/decay_gate.py` | Rolling expectancy per cell. FADING edge → ×0.85. Fail-open. |
| 6 | **Correlation tax** | `decision/risk/correlation_tax.py` | Fixed ×0.85 when a correlated symbol already holds the same side (BTC/ETH/SOL move together). A *fixed* constant, deliberately outside the learned stack — it may demote a verdict band, and the verdict thresholds then govern execution. |
| 7 | **Fee wall** | `decision/risk/fee_wall.py` | Hard gate: if round-trip fees eat more than `FEE_TO_RISK_MAX` of the risk budget, the trade is rejected. Fees are the #1 documented killer of this system's edge. |
| 8 | **Risk sizing** | `decision/risk/` | Position size from stop distance and account; never more than the per-trade risk budget. |
| 9 | **Verdict bands** | `decision/decision_engine` | Final confidence maps to EXECUTE / WATCH / SKIP. Only EXECUTE (≥70 for good band) can trade. |
| 10 | **Automation gates** | `paper_trading/automation.py` | Even an EXECUTE candidate waits: paper automation enabled, kill switch off, execution armed, max-entries-per-day cap (20), no duplicate exposure. |

## The recorders (what gets written)

- `data/paper_trading/trades.jsonl` — paper fills (the learning rows).
- `data/paper_trading/decision_context.jsonl` — full feature context per
  trade, the ML training corpus.
- `data/journal/trades.jsonl` — hash-chained journal of closed trades.
- `data/execution/audit.jsonl` — ARMED/DISARMED and safety events.
- `data/learning/` — nightly reports: decay, regime evidence, Bayesian
  posteriors, drift, periodicity profile.

## The nightly learning (on app close, `app/services/nightly_learning.py`)

Ingest closed trades → update per-cell stats → retrain ML if the ship
gate passes → rebuild evidence tables (regime verdicts, decay, Bayesian
posteriors) → drift check. The next day's trades are judged by what last
night learned. This is the flywheel: **trades → evidence → tighter
judges → better trades**.

## How a strategy earns real money (the lifecycle, abbreviated)

1. Backtest gates pass (profit factor, expectancy, sample size) —
   `decision/strategy_gates.py` ladder: KEEP / REPAIR / RETIRE.
2. Paper trades on demo accumulate rows (20/day cap across 4 symbols).
3. Backtest, paper, and demo must *agree* (win-rate within tolerance,
   same-sign expectancy) before confidence is trusted.
4. Only then does micro-live sizing get considered. The readiness
   scorecard (analytics panel) tracks every gate and prints the ETA.

## Where the honesty lives

- Every backtest export carries a bootstrap expectancy CI and joins the
  Benjamini-Hochberg multiple-testing family automatically.
- Exports land in dated round folders (`data/backtests/output/<dd-mm-yyyy_HHMM>/`)
  with trade-wise ranking — history is never overwritten.
- Bayesian posteriors shrink small samples toward 0.5 instead of
  letting 3 wins scream "edge".
- Kill criteria are pre-registered: a strategy that fails its gates is
  retired by rule, not by mood.
