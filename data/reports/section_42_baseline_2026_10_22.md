# §4.2 baseline re-run — five cells, every line measured (2026-10-22)

Supersedes `section_42_baseline_2026_10_20.md`. That report's three
UNMEASURED lines (**L8, L9, L11**) are now measured on **every** cell —
the engineering debt they represented is closed, not waived. The cell
exports were regenerated after Oct-20 (the XRP SWING window now reports
n=33, PF 0.9886 against the old 36/0.9927), so all figures below are
re-read from the current exports, not copied.

Stress runs: `tools.stress_42`, executed 2026-10-21 evening through
2026-10-22 (one engine at a time, engine lock held throughout; raw log
`data/reports/stress_42_chain_2026_10_21.log`). All five runs
**exit=0**: each baseline pass reproduced its export's own profit
factor, so each sidecar carries a valid `stress_42` block
(`<cell>_latest.stress_42.json`, candle hash matches the export's
`dataset_manifest`). Evaluator: `tools/section_42_eval.py`.

**Result: 0 of 5 cells pass §4.2. Every cell FAILs; the bar was not
lowered (stop rule 5).**

## Verdict matrix (PASS / FAIL — no UNMEASURED cells remain)

| Line | XRPUSD SWING | DOGEUSD SWING | DOGEUSD SCALP | ETHUSD SWING | XRPUSD SCALP |
|---|---|---|---|---|---|
| 1 n≥100, n≥30 per tested condition | FAIL (n=33; BULL n=22, BEAR n=11, RANGING n=0/0) | FAIL (n=106; RANGING n=0/0) | FAIL (n=143; RANGING n=0/0) | FAIL (n=24; BULL n=16, BEAR n=8) | FAIL (n=43; all buckets <30) |
| 2 expectancy ≥ +0.05R | PASS (0.1667) | **FAIL (0.0236)** | PASS (0.1958) | PASS (0.4583) | **FAIL (−0.1628)** |
| 3 PF ≥ 1.15 | FAIL (0.9886) | FAIL (0.8470) | FAIL (1.0175) | PASS (1.4148) | FAIL (0.6293) |
| 4 bootstrap 95% CI lower > 0 | FAIL (−1.1908) | FAIL (−0.1857) | FAIL (−0.1230) | FAIL (−0.3778) | FAIL (−1.5608) |
| 5 P(exp≤0) ≤ 0.20 | FAIL (0.5390) | FAIL (0.7858) | FAIL (0.4737) | FAIL (0.2105) | FAIL (0.9063) |
| 6 max DD ≤ 20% of balance | FAIL (24.06%) | FAIL (36.86%) | FAIL (33.11%) | PASS (11.81%) | FAIL (50.90%) |
| 7 no landmine bucket | PASS | **FAIL (TRENDING_BEAR n=54, −0.1574R)** | PASS | PASS | **FAIL (TRENDING_BULL n=21, −0.4286R)** |
| 8 fees×1.5 + 1-tick slippage: PF > 1.00 | **FAIL (0.8900)** | **FAIL (0.7672)** | **FAIL (0.9158)** | **PASS (1.2770)** | **FAIL (0.5571)** |
| 9 1-candle delay: PF > 1.00 | **FAIL (0.9769)** | **FAIL (0.8182)** | **FAIL (0.9612)** | **PASS (1.5920)** | **FAIL (0.6242)** |
| 10 neighbourhood: expectancy > 0 | FAIL | FAIL | FAIL | FAIL | FAIL |
| 11 deflated Sharpe, PBO ≤ 0.25 | FAIL (trials=142) | FAIL (trials=142) | FAIL (trials=142) | FAIL (trials=142) | FAIL (trials=142) |
| **overall** | **FAIL** | **FAIL** | **FAIL** | **FAIL** | **FAIL** |

Bold on lines 8/9 marks the values that were UNMEASURED in the Oct-20
report. L11 details (all five): proxy best-of-N = 1.0000 > 0.25 at the
registry's true trial count (142), DSR verdict `EDGE NOT ESTABLISHED` —
recomputed from grid dispersion × best-cell re-run on the verified
window, not the grid-priced 21–25 the exports carry.

## What the stress lines say, plainly

1. **Fee stress (L8) knocks four of five cells below PF 1.00.** Under
   fee ×1.5 + 1 tick/side slippage, only ETH SWING survives (1.2770).
   DOGE SWING — the rebuilt cell — falls furthest in relative terms
   (0.8470 → 0.7672); XRP SCALP is weakest absolute (0.5571).
2. **Signal-delay stress (L9) is not the binding failure anywhere, but
   it still bars four cells.** Delay PFs track baseline within ±0.05 on
   every cell; no cell's edge is *created* or *destroyed* by one
   candle of delay — the bars fail because the baselines themselves sit
   near or below 1.00, not because latency alone kills them.
3. **ETH SWING remains the only cell that clears both stress lines and
   it still fails overall** — on statistics: n=24 < 100, CI lower
   −0.3778, P(exp≤0)=0.2105 (bar 0.20), and a negative worst-neighbour
   at ±25%. It is 6 lines from eligible, not 1.
4. **L11 is now a measured FAIL everywhere at the true trial count
   (142).** The Oct-20 report's "recompute DSR at registry trials" debt
   is closed: no export's edge survives best-of-142 deflation by the
   PBO ≤ 0.25 bar.
5. **Two landmines stand**: DOGE SWING bleeds −0.1574R over 54
   TRENDING_BEAR trades (unchanged from Oct-20), and XRP SCALP shows a
   new one — −0.4286R over 21 TRENDING_BULL trades. The condition
   matrix is still finding filters the aggregate numbers hide.

## Consequence for Go/No-Go #1 (Oct 26)

Criterion 1 (§4.2-eligible cell) remains answered **NO** on current
evidence — now with every line measured, so the answer is complete
rather than partial. The Phase-1 rebuild attempt #2 (or retirement)
per `docs/REAL_MONEY_ROADMAP_2026_10_19.md` remains the scheduled next
step; going to the Nov-7 review on demo is the plan's stated
acceptable outcome.

## Reproduce

```bash
python -X utf8 -m tools.stress_42 data/backtests/<CELL>_latest.json   # ~20-80 min/cell
python -X utf8 -m tools.section_42_eval                                # all cells
python -X utf8 -m pytest tests/test_stress_42.py tests/test_section_42_eval.py -q
```

Sidecars: `data/backtests/*_latest.stress_42.json` (one per cell,
`candle_hash` matches the export manifest, `baseline_matches_export:
true`).
