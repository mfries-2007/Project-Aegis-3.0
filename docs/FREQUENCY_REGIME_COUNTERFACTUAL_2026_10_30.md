# Frequency campaign — regime-gate counterfactual (registered 2026-10-30)

**Operator instruction:** *"Strategy campaign toward 2 trades/day per
symbol: regime-gate counterfactual D-round on the live cells — also
complete this pending task."* The 2.0 trades/day floor is the standing
operator benchmark (every harness carries `FREQ_FLOOR = 2.0`).

Registration precedes the runs, per the standing rule: a prediction and
its decision rules are written down FIRST, the run is scored against
them, and a miss records both numbers and names the mechanism without
refitting.

## The knob, and only the knob

`strategy/strategy_engine.py` refuses a signal whose side opposes the
detected regime (`TRENDING_BULL` + SELL, `TRENDING_BEAR` + BUY) with
`Strategy conflicts with market regime`, and separately refuses any
signal in `TRANSITION`.

    AEGIS_REGIME_CONFLICT_GATE=0     # lift ONLY the side-vs-regime ban

* only that one ban is lifted — the TRANSITION ban, the confidence
  floors, the confirmations, the fee wall and the session allowlist are
  untouched, so this stays a one-knob round;
* a lifted signal is marked `collection_regime_conflict` so the regime
  multiplier does not charge a second time for the same decision (the
  double-charge measured in `tools/collection_uplift.py`);
* default/off behaviour is byte-identical to the shipped gate — the
  knob is read at call time and fails closed to ON.

Supply context (why this knob, measured 2026-10-29 on the XRP funnel,
`data/reports/cfunnel_xrp_2026_10_29.log`): after "order block already
mitigated" the second-largest strategy-layer refusal is
`Strategy conflicts with market regime` — 1,210 ticks against 2,184.

## Registered rounds

| Cell | Round | Baseline | Log |
|---|---|---|---|
| XRPUSD SWING | **D9** (D8 rule (a): "supply-for-frequency re-examined") | D8: n 68, freq 0.74/day, netR +0.1880, PF 1.2697, share 19.5%, P 0.1902, DD 5.1%, WR 35.3% | `data/reports/xrp_dev_D9_2026_10_30.log` |
| DOGEUSD SWING | **D8** (next after D7) | D7 round log, `docs/DOGE_SWING_PROCEDURE_2026_10_24.md` | `data/reports/doge_dev_D8_2026_10_30.log` |
| ETHUSD SWING | **D15** (next after D14) | D14 round log, `docs/ETH_SWING_PROCEDURE_2026_10_22.md` | `data/reports/eth_dev_D15_2026_10_30.log` |

Launch line (each run, one env change on the cell's last registered
config — none of the cells currently export any of the round envs in
`.env`, so the harness runs on current-code defaults plus this knob):

    AEGIS_REGIME_CONFLICT_GATE=0 python -X utf8 -m tools.<cell>_dev_harness

## Prediction (XRP SWING D9 — the cell whose SOLE remaining miss is freq)

D8 finished **5/6 with freq the only failing bar**, and its own text
named this round: *"D9 registers supply-for-frequency re-examined."*

Predicted, before the run:

* **n rises** — the gate admits counter-regime prints that were refused
  outright, so the admitted set can only grow: band **[80, 190]**
  (D8's 68 plus the conflict population, wide because the freed-slot
  coupling direction was adverse in both D1 and D8);
* **freq rises** into **[1.00, 2.50]/day** — the claim under test is
  whether the lift reaches the 2.0 floor at all;
* **quality moves TOWARD the bars, not past them**: these are the
  signals the engine itself called counter-trend, so predict
  netR in **[0.00, +0.25]**, PF in **[1.00, 1.30]**, share **≤ 25%**,
  P(exp≤0) **≤ 0.20**, DD **≤ 20%** — i.e. degradation is EXPECTED and
  the bars are the question, not the direction.

## Decision rules, registered now

* **(a)** freq ≥ 2.0/day AND all five harness bars PASS → the regime
  gate was the binding supply wall. The lift becomes a real config
  change (registered against the cell's own procedure), the cell goes
  6/6, and the same knob may be registered for the other live cells.
* **(b)** freq improves but ANY quality bar FAILS → the gate stays
  shipped as-is. Both numbers and the mechanism are recorded, nothing is
  refitted, and the frequency question returns to the operator under
  the DOGE exception precedent (5/6 with freq as the named miss).
* **(c)** freq < 1.5/day with the gate open → the regime gate was NOT
  the binding wall; the mitigation counter (`order block already
  mitigated`, 2,184 refusals) is. Dump the funnel, stop, and register
  mitigation-supply as its own round — no second knob inside this one.

The overtrade void stands: rolling-8h > 12 voids a run regardless
(harness constant, not re-registered here).

## Applies to the other two cells

DOGE SWING and ETH SWING run the same knob under their own next round
numbers with their own baselines from their procedure round logs. For
both the same prediction holds in shape — n and freq rise, quality moves
toward the bars — with rules (a)/(b)/(c) as written, because a cell that
has not yet passed its own quality bars cannot claim (a) on freq alone:
a freq gain on a failing cell is recorded, not celebrated.

---

## Results (run 2026-10-30 15:34-16:30 UTC, logs as named above)

**XRPUSD SWING D9 — rule (b) FIRED. The gate stays shipped.**

| | predicted | actual | verdict |
|---|---|---|---|
| n | 80-190 | **152** | in band |
| freq | 1.00-2.50/day | **1.66/day** (D8: 0.74) | in band, **floor 2.0 still missed** |
| netR | +0.00 to +0.25 | **+0.0595** (D8: +0.1880) | in band — degradation as predicted |
| PF | 1.00-1.30 | **1.0517** (D8: 1.2697) | in band, **bar 1.15 FAIL** |
| fee share | ≤ 25% | **76.7%** (D8: 19.5%) | **bar FAIL, prediction missed** |
| P(exp≤0) | ≤ 0.20 | **0.3891** | **bar FAIL** |
| drawdown | ≤ 20% | **32.4%** | **bar FAIL** |

Expectancy stayed positive (+0.0595R, +6.13% on $100) and the overtrade
void did not trip (rolling-8h 8), but four of five quality bars broke.
Mechanism, named not refitted: the admitted counter-regime prints are
thin-edge and fee-hungry — gross $27.46 against fees $21.07 (share
76.7%), i.e. the extra trades buy turnover, not edge. Registered
outcome: **freq 0.74 -> 1.66/day at a quality cost the bars refuse;
`AEGIS_REGIME_CONFLICT_GATE` stays at its shipped default and the
2.0/day question returns to the operator under the DOGE exception
precedent, exactly as rule (b) wrote it.**

**DOGEUSD SWING D8 — same rule, same verdict: gate stays.** n=98,
freq **1.15/day** (floor 2.0 FAIL), PF **1.0480** FAIL, fee share
**80.1%** FAIL, P(exp≤0) **0.4125** FAIL, DD 19.6% PASS, expectancy
+0.0705R net (+3.05% on $25), rolling-8h 6 (ok). The same shape as
XRP: supply roughly doubles, quality does not follow it.

**ETHUSD SWING D15** — logged separately below once the run lands.

Standing conclusion of this round: the regime-conflict ban is NOT a
free supply lever on any of the live cells. Rule (c) ("freq < 1.5 with
the gate open -> the mitigation counter is the binding wall") is
satisfied by DOGE's 1.15/day, which nominates `order-block already
mitigated` supply as the next registered hypothesis rather than any
further loosening of this gate.
