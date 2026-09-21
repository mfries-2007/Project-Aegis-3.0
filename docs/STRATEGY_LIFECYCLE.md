# Strategy Lifecycle — from new code to real-money trust

Plain-English version of the rules the rest of the repo enforces. One
page, in order. Nothing here flips real money automatically — the final
gate is always the operator (Rules.md / current_task.md rule 6).

## The path, in order

```
new strategy -> collect evidence -> first verdict -> cell trust
             -> ML earns weight -> research trust -> OPERATOR decides
```

At every stage after the first verdict, the decay monitor and the pause
gate can stop a strategy. Retirements are permanent until re-registered
(Decisions.md, 2026-09-20).

## Stage 0 — Born (code review, not statistics)

A strategy enters the roster only when all of this is true:

- Registered in `strategy/strategy_engine.py` and
  `config/strategy_config.py` (enabled list, min_confidence, regime
  multipliers for all four regimes).
- Supplies entry + structural stop/target; stop clears the fee wall
  (`decision/risk/fee_wall.py`: round-trip fees <= 25% of stop distance).
- Passes its unit tests and the strategy-quality suite.
- Probed once on a real candle window (`tools/strategy_probe.py`) so we
  know it CAN fire — a strategy that never fires produces no evidence
  and no verdict.

Status at birth: **INSUFFICIENT_EVIDENCE**. It trades paper/demo only.

## Stage 1 — Collect evidence (no verdict possible)

- Sources: PAPER (manual) + DEMO (automated testnet). Only rows with a
  captured decision context count. Backtest rows NEVER count.
- Requirement: demo/paper loops running — uptime is the whole game
  (see docs/DATA_ACCRUAL_PLAN.md).
- Gate to leave this stage: **n >= 20 trades**
  (`decision/strategy_gates.py`: MIN_SAMPLE_FOR_VERDICT).
- Below 20 trades, wins and losses prove nothing. Nobody tunes
  parameters on a 5-trade sample.

## Stage 2 — First verdict (n >= 20)

Pre-registered gates, thresholds written before any result was seen
and never re-tuned:

| Gate | Threshold | Verdict if violated |
|---|---|---|
| Profit factor | < 0.60 | RETIRE |
| Profit factor | 0.60 – 1.00 | REPAIR (fees/geometry), re-test |
| Win rate | < 25% | contributes to REPAIR/RETIRE |
| Average R | < -0.35 | RETIRE (structurally negative) |
| Fee share of gross | > 60% | REPAIR ("the broker is the edge") |

Tool: `python -m tools.strategy_verdicts` over all round/night exports.
KEEP means "keep collecting", not "trusted".

## Stage 3 — Cell trust (n >= 30 per strategy|regime cell)

- The evidence table (`learning/evidence.py`, persisted nightly) scores
  each strategy x regime cell.
- Cells with n >= 30 and non-positive expectancy dampen their own
  candidates at decision time (`decision/regime_evidence.py`: x0.90
  borderline / x0.85 absent — dampen-only, never boosts).
- The decay monitor (`learning/decay_monitor.py`) watches every cell
  across rounds: FADING (recent expectancy <= 0 vs positive older
  slice) dampens x0.85, WATCH (halved) x0.95. Edges die between
  rounds; this is what notices.

## Stage 4 — ML earns weight (hundreds of rows)

The P(profitable) model (`decision/confidence_ai.py`) is already
wired but inert until the trainer's ship gate passes:

- OOS AUC > 0.55, positive expectancy at P >= 0.6, n >= 30 at cutoff,
  beats the shuffled-label null by 2-sigma
  (`learning/model_trainer.py`).
- Even shipped, it can only LOWER confidence (dampen-only), capped by
  the drift monitor. All three learning layers combined can never
  halve a candidate — vetoes belong to the gates and the operator.

## Stage 5 — Research trust

- Evidence validation: 50+ trades per cell, WR >= 80%, positive net
  expectancy (`learning/evidence.py` research bar).
- Every headline claim survives Benjamini-Hochberg across the whole
  experiment family (`backtesting/multiple_testing.py`).
- Any parameter choice shows a sensitivity map with honest stability
  share + deflated Sharpe (`backtesting/sensitivity.py`,
  `backtesting/deflated_sharpe.py`).

## Stage 6 — Real money (operator decision, explicit)

Everything above, current and stable, plus the operator's explicit
say-so. No code path in this repo enables real orders by itself.

## Numeric cheat-sheet

| Number | Meaning | Lives in |
|---|---|---|
| 20 | min trades for any verdict | `decision/strategy_gates.py` |
| 0.60 / 1.00 | PF retire / repair floors | `decision/strategy_gates.py` |
| 25% / -0.35 | WR / avg-R structural bars | `decision/strategy_gates.py` |
| 60% | max fee share of gross | `decision/strategy_gates.py` |
| 25% | fee-to-risk wall per entry | `decision/risk/fee_wall.py` |
| 30 | min cell trades (evidence + decay + ML rows) | evidence / decay / trainer |
| 12 / 5 | decay cell / recent-window floors | `learning/decay_monitor.py` |
| 50 + WR 80% | research validation bar | `learning/evidence.py` |
| 0.55 + 2-sigma | ML ship gates | `learning/model_trainer.py` |
| x0.90 / x0.85 / x0.95 | dampen multipliers (evidence / decay) | decision layers |
| 0.5 | combined learning-layer floor (never halve) | `strategy/strategy_engine.py` |
