# §4.2 baseline re-run — four Phase-0 cells (2026-10-20)

Roadmap Phase 0 Oct-21 task ("baseline matrix on the current cells, no
changes, just measurement") executed one day early with the rebuilt
config (DOGE SWING MACD/Donchian/ADX re-enabled; ETH SWING RSI Reversion
removed). Four launchers, all **EXIT=0**; raw log
`data/backtests/baseline_matrix_2026_10_20.log` (17:01–19:29 IST).
Evaluator: `tools/section_42_eval.py` (10/10 tests in
`tests/test_section_42_eval.py`), exit contract 0 = all cells ELIGIBLE.

**Result: 0 of 4 cells pass §4.2. Every cell FAILs; the bar was not
lowered (stop rule 5).**

## Verdict matrix (PASS / FAIL / UNMEASURED)

| Line | XRPUSD SWING | DOGEUSD SWING | DOGEUSD SCALP | ETHUSD SWING |
|---|---|---|---|---|
| 1 n≥100, n≥30 per tested condition | FAIL (n=36) | FAIL (n=106; BULL n=52, BEAR n=54) | FAIL (n=143; both RANGING n=0) | FAIL (n=19) |
| 2 expectancy ≥ +0.05R | PASS (0.1667) | **FAIL (0.0236)** | PASS (0.1958) | PASS (0.3421) |
| 3 PF ≥ 1.15 | FAIL (0.9927) | FAIL (0.8470) | FAIL (1.0175) | PASS (1.2551) |
| 4 bootstrap 95% CI lower > 0 | FAIL (−1.1933) | FAIL (−0.1857) | FAIL (−0.1230) | FAIL (−0.5041) |
| 5 P(exp≤0) ≤ 0.20 | FAIL (0.5274) | FAIL (0.7858) | FAIL (0.4737) | FAIL (0.3198) |
| 6 max DD ≤ 20% of balance | FAIL (26.90%) | FAIL (36.86%) | FAIL (33.11%) | PASS (11.29%) |
| 7 no landmine bucket | PASS | **FAIL (TRENDING_BEAR n=54, −0.1574R)** | PASS | PASS |
| 8 fees×1.5 + 1-tick slippage: PF>1.00 | UNMEASURED | UNMEASURED | UNMEASURED | UNMEASURED |
| 9 1-candle delay: PF > 1.00 | UNMEASURED | UNMEASURED | UNMEASURED | UNMEASURED |
| 10 neighbourhood: expectancy > 0 | FAIL | FAIL | FAIL | FAIL |
| 11 deflated Sharpe, PBO ≤ 0.25 | UNMEASURED | UNMEASURED | UNMEASURED | UNMEASURED |
| **overall** | **FAIL** | **FAIL** | **FAIL** | **FAIL** |

## The three UNMEASURED lines are engineering debt, not passes

- **L8/L9 (stress runs).** The engine has no fee-multiplier, slippage
  or signal-delay knob (`backtesting/cost_model.py` env knobs are
  leg-selection only: `AEGIS_BACKTEST_ENTRY_LEG` etc.). A `stress_42`
  block (fee×1.5 re-run, +1-tick-per-side re-run, 1-candle-delayed
  re-run) is **owed** before these lines can read anything. The
  evaluator prints UNMEASURED and the cell stays NOT-ELIGIBLE — absence
  of evidence is never a pass here.
- **L11 (deflated Sharpe).** Every export prices its DSR at the grid
  trial count (21–25), while the experiment registry now holds **137**
  trials (`data/backtests/experiments/`). The line demands the TRUE
  count, so the evaluator refuses the grid-priced number. A
  recomputed DSR at 137 trials is owed.

## The line-7 landmine is doing exactly its job

DOGE SWING is the rebuilt cell. It now trades 106 times, is nominally
positive in R (avg_r 0.0236), and bleeds **−0.1574R over 54
TRENDING_BEAR trades** — below the −0.15R landmine floor with n ≥ 20.
Per §4.2 line 7: "A cell that makes money in A1 and bleeds in A5 has
not passed; it has found a filter." This is what the condition matrix
was built to expose, and it was invisible in the aggregate number
before B3.

## What the numbers say, plainly

1. **No cell is live-eligible.** The rebuild did not clear §4.2; the
   Phase-1 rebuild-attempt #1 outcome is a measured FAIL on all four
   cells.
2. **ETHUSD SWING is closest** (PASS on L2/L3/L6/L7) but n=19 and
   P(exp≤0)=0.32 — it needs more trades before the statistics can say
   anything, not looser thresholds.
3. **The binding failure is statistics, not one bad line**: every cell
   fails L4/L5/L10 simultaneously — CI lower < 0, P(exp≤0) > 0.31, and
   a negative worst-neighbour in the ±25% parameter bracket (all four
   cells have `stability_share = 0.0`: no grid cell is positive).
4. **Consequence for Go/No-Go #1 (Oct 26): criterion 1 is already
   answered NO on current evidence.** A Phase-3 rebuild attempt #2 (or
   retirement) per the roadmap is the scheduled next step; going to
   Nov-7 review on demo remains the plan's stated acceptable outcome.

## Reproduce

```bash
python -X utf8 -m tools.section_42_eval                      # all four cells
python -X utf8 -m tools.section_42_eval data/backtests/ETHUSD_SWING_latest.json
python -X utf8 -m pytest tests/test_section_42_eval.py -q     # 10 passed
```
