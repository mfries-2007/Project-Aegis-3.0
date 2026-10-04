## 2026-10-04 — P0 closeout: S-3 verdict, meta-label NO-SHIP, PM-3 fix, fee-ratio resolved

### S-3 FVG walk-forward: VERDICT IS FAIL

The pre-registered gate ran over all 36,702 FVG candidates. It
**failed**, and how it failed is the useful part.

| fold | train-selected filter | OOS n | OOS net |
|------|----------------------|-------|---------|
| 1 | 0.40% | 18 | −0.790R |
| 2 | 0.40% | 8 | −0.252R |
| 3 | 0.40% | 47 | −0.128R |
| 4 | 0.50% | 2 | −1.197R |
| 5 | 0.50% | 2 | **+2.774R** |

Mean OOS net **+0.0815R** — nominally a PASS, and not one. The mean is
propped up entirely by fold 5's +2.774R off **two trades**; fold 4 also
has two trades and scored −1.197R. The only adequately powered fold
(n=47) is negative.

Corpus survival per threshold is the root cause:

| min stop | share | n |
|----------|-------|---|
| ≥0.10% | 28.35% | 10,406 |
| ≥0.20% | 6.87% | 2,522 |
| ≥0.30% | 1.80% | 662 |
| ≥0.40% | 0.58% | 212 |
| ≥0.50% | 0.23% | 86 |

A 40% test block is ~2,900 rows, so a 0.40% filter cannot yield more
than a few dozen. **The in-sample +0.078R at a 0.30% minimum stop is
selection on 1.8% of the data, not an edge.**

Because the original gate could pass on two trades, a
`MIN_OOS_ROWS = 30` adequacy floor was added — recorded in-file as a
**post-hoc amendment**, with the original gate left intact and both
verdicts always printed. An amended gate that hides its amendment is
just a new unstated pre-registration.

`test_fvg_walk_forward_is_adequately_powered` now asserts the question
is at least *answerable*, so a shrunken corpus reports "underpowered"
instead of a sign.

**FVG stays disabled for real capital. S-3 stays open.** The signal is
real — 3.000R payoff, 40.9% WR against a 25.0% break-even — and the
blocker is a 2.664R fee toll against a +0.635R gross edge. No
stop-width filter fixes that: survivors are too few to measure. The
remaining options (maker entry, or a wider stop with a *held* target)
both need fills this corpus does not contain.

### Meta-label gate: NO-SHIP, recorded and enforced

Written to `learning/meta_labeling.py` as
`META_SHIP_DECISION = "research_only"` plus `meta_ship_status()`.

The +1.749R improvement is real and the −0.148R is break-even; both
halves stand. Not shipping, because:

1. Break-even is not an edge — the next 0.148R is inside sampling error.
2. No strategy has cleared a net-profitable OOS gate to hang a live
   dependency on.
3. The corpus predates the PM-2/PM-4 entry-time features and **will be
   regenerated**; this AUC and net R will both move.
4. A filter can only discard trades, not manufacture a payoff.

Two tests enforce it so round8 cannot recur:
`test_meta_labeling_ship_decision_is_recorded_and_research_only` and
`test_meta_labeling_is_not_imported_by_the_live_path` (scans
`decision/`, `execution/`, `config/`, `backtesting/`). Confirmed
unwired: zero references outside `learning/` and `tests/`.

### PM-3: the "100% predicted over-risk" was a derivation bug

`tools/pm3_diagnosis.py` settled it — **the threshold was below the
median.**

- median hold **360 min**; `TIME_RISK_MINUTES` was **240**
- P(hold > 240) = 0.5814

The old metric asked whether the p90 rung cleared 240 minutes. With a
360-minute median the p90 clears 240 for *every row*, so the check was
unfalsifiable for any model and read 1.0 while the true rate was 58.1%.

Two fixes, both test-locked:

1. `TIME_RISK_MINUTES` 240 → **480** (above the median so the question
   can go either way, below p90 so the ladder resolves it;
   P(hold > 480) = 0.4112).
2. `predicted_over_risk` no longer thresholds one rung. New
   `_expected_exceedance()` inverts the whole quantile ladder per row to
   yield a genuine probability. Verified against a perfect model: ≤4.7pp
   error at T ∈ {240, 360, 480, 720}, where the old form returned 1.0
   at every one.

Session/time-of-day was **not** added — and the diagnosis is why:
median hold by entry hour is 300–420 min and P(>240) ranges
0.553–0.599 across all eight buckets. Time of day is not informative on
this corpus; adding it would fit noise.

### The 22.89x fee ratio: resolved, cause was NOT the INR trap

`execution/realised_fees.py` handles the INR-against-USD unit trap
correctly and explicitly (`ASSUMED_COMMISSION_CURRENCY`, `FX_ENV`, never
returns 0.0 for unknown). **That was not the bug.**

Actual cause: `data/execution/realised_fees.jsonl` holds 268 rows mixing
**144 test fixtures** (prices 90–110; symbols `NOPE`, `BTCUSD0`…`5`)
with 113 real fills (to $86,391). A genuine symbol has exactly one
`notional/price` ratio — its lot size — and BTCUSD's is 0.001. The
journal contained **eight** such ratios for the same symbol. Fixture
legs at $0.10 notional produced rates up to 0.59 (59%), and
`modelled_rate` was absent so nothing cross-checked it.

Already fixed by concurrent work in `learning/journal_hygiene.py`
(`is_fixture_leg`, with both a notional ceiling *and* floor) plus the
`provenance == "exchange"` gate in `learning/realised_fee_tier.py:136-159`.
Verified: `measured: False, legs kept: 0, reason: 'no_measured_legs'`.

The 22.89x is gone and the tier is now **honestly unmeasured** at list
price until a real fill exists — the correct state. It cannot be "fixed"
into a measured tier; there is nothing to measure yet.

### Verification

- `tests/test_precision_methods.py` + `..._models.py` + `fvg_stop_width_scan.py`: **37 passed**
- `python -m core.syntax_verify`: **300 sources parse clean** (1 pre-existing duplicate-def warning at `learning/model_trainer.py:876`, not introduced here)

### Still open (unchanged)

- **PM-4**: diagonal Gaussian HMM degenerate on BTC/ETH; needs rebuild on candle-derived returns after corpus regeneration.
- **PM-5**: `expanding_time_folds` still uses a global embargo, not interval-overlap purging.
- **Corpus schema**: entry-time regime/session/volatility/candle-return fields still to be added.
- Real capital remains blocked: no strategy has passed a pre-registered net-profitable OOS gate.
# CHANGES LOG — what each backtest round taught us and what we changed

**Cell verdict 2026-10-02 — BTC SWING, round 7 export (n=41, PF 1.2124)**
**Verdict: PASSES the pre-registered gate on the point estimate, EDGE NOT
ESTABLISHED. Treat as "unproven green", not "confirmed".**

**Which gate, exactly (quoted, not reconstructed).** The operative
pre-registration for this cell is round 9's, written before the run:

> **Round-9 pre-registration:** BTC swing Donchian reverts to TP 2.0R —
> pass gate PF ≥ 1.2, n ≥ 15. […] if BTC swing still prints PF < 1.0 under
> its OWN code, the partial-profit tune gets revisited — not the geometry
> seam.

Two gates exist in the repo and both were applied, not cherry-picked:

| Gate | Source | BTC swing leg (n=41) | BTC Donchian (n=38) |
|---|---|---|---|
| PF ≥ 1.2, n ≥ 15 | ROUND_CHANGES.md round-9 pre-registration | 1.2124 → **PASS by 0.0124** | 1.437 → **PASS** |
| n≥20 · PF≥0.60 · WR≥25% · avgR≥−0.35 · fee share ≤60% | `decision/strategy_gates.py` | KEEP (all clear) | KEEP |
| n ≥ 30 out-of-sample | `tools/holdout_validation.py` | **n=11 → INCONCLUSIVE** | — |

Measured inputs: leg n=41, WR 39.02%, PF 1.2124, net +4.70, gross +9.52,
fees 4.82 (fee share 50.6%), avg R +0.366. Donchian n=38, WR 42.11%,
PF 1.437, net +8.16, gross 12.59, fees 4.42 (fee share 35.1%), avg R
+0.474. The leg's other two strategies are 3 trades and −3.46 combined
(FVG n=1 −1.13, Squeeze n=2 −2.34) — the leg IS the Donchian cell, plus
noise.

**Why "pass" is not the honest headline.** The export's own bootstrap
(`expectancy_ci`) reports `prob_expectancy_leq_zero = 0.2851` — a 28.5%
chance the true expectancy is zero or negative, at n=41. A 20,000-resample
bootstrap of the per-trade ledger (seed 0) reproduces this:

```
LEG all strategies   n=41  PF 1.2124  95% CI [0.608, 2.273]
                                P(PF < 1.20 gate) = 48.8%   P(PF < 1.00) = 28.4%
BTC Donchian only    n=38  PF 1.4370  95% CI [0.706, 2.789]
                                P(PF < 1.20 gate) = 30.4%   P(PF < 1.00) = 14.7%
```

**The leg cleared the 1.2 gate by 0.0124 — under resampling the coin is
worth 48.8%. A gate that a coin flip satisfies is not evidence.** The CI
spans 0.61 to 2.27; nothing in this sample narrows PF to better than a
factor of ~3.7. Nothing is wrong with the cell; the cell is simply too
small to carry the conclusion it appears to support.

**Caveat that blocks promotion regardless:** this export is **mixed-code**.
MACD's BTC retirement, the SCALP suspension, the exit-cost-model
refactor, the PerformanceRisk no-evidence fix and the FVG ordering
optimisation all landed within its window, and it shares a baseline with
legs that ran before and after them. The only clean-baseline number is the
one now running (`tools/run_round_legs.py`, serial, final code); nothing
here is promoted until that round lands on one code hash.

**Learned (the actionable part):**
- Donchian's **long side is the cell**: n=26, WR 53.85%, +13.40. Its
  **short side is the drag**: n=12, WR 16.67%, −5.24, PF < 0.4. The
  strategy is not uniformly marginal — it is one good half and one
  demonstrably bad half. This is the first asymmetry-clean lever in the
  BTC book and it is pre-registerable.
- Fee share 35.1% on Donchian sits comfortably under the 60% gate, and
  50.6% on the leg under it too. The cell is not broker-funded; the
  problem is sample size, not cost.
- n=41 is 2.7x the 15-trade floor but only 2.05x the ladder's 20. The
  ladder's `MIN_SAMPLE_FOR_VERDICT = 20` was set for "is this negative?"
  questions; it is too loose for "is this ≥1.2?" questions, where the
  bootstrap needs several hundred trades to resolve 1.2 vs 1.0.

**Changed:** nothing to the strategy from this cell — a KEEP verdict on a
passing gate stays KEEP. The finding is recorded, the short-side split is
pre-registered below as the next round's hypothesis, and the leg waits on
a single-baseline re-run before any promotion decision.

**Pre-registered for the next round (written before results):**
1. BTC swing Donchian **long-only** must hold PF ≥ 1.2 at n ≥ 15. If it
   does, the short side is retired on its own sample (n=12, WR 16.67%,
   −5.24) rather than waiting for a bigger blended n.
2. The **leg** re-runs on one code hash. If the clean-baseline PF lands
   below 1.2, round-7's 1.2124 is recorded as noise and the leg does not
   promote — that is the falsifiable prediction, stated now.

---

## 2026-10-02 (late) — WHERE Donchian breakouts actually live (range scan)

**Instrument:** `tools/donchian_range_scan.py` (read-only), run over the
**whole 136,543-candle BTCUSD 1m archive**. It imports `_donchian`,
`MIN_STOP_FRACTION`, `STOP_ATR_MULT` and `TP_R` from the live strategy
module, so it cannot drift from the geometry the bot trades. Evidence
JSON: `data/analysis/donchian_range_scan_btcusd.json`.

**Headline:** 18,422 genuine channel breakouts exist in the archive.
**286 survive the fee wall — 1.6%.** The wall kills 98.4% of signal.
Round 8 blamed the wall for the 25-of-26 kill rate on a 200-bar probe and
nobody knew whether those 26 bars were representative. They were not.
They were the top 1.6%.

**The mechanism is exact, not statistical.** The strategy's stop is
`max(1.5 x ATR, 0.75 x penetration)` and it must clear
`0.0025 x close`. That inequality is a pure **disjunction**:

> viable ⟺ **ATR% ≥ 0.00167** (0.167%) **OR** **penetration ≥ 33.3 bps**

Confirmed on every breakout in the archive:

| ATR% ≥ 0.167% | penetration ≥ 40bps | breakouts | viable | pass% | avgR |
|---|---|---|---|---|---|
| yes | yes | 17 | 17 | 100% | +0.059 |
| yes | no | 228 | 228 | 100% | +0.053 |
| no | yes | 19 | 19 | 100% | **+0.842** |
| no | no | 18,155 | 22 | **0.1%** | +0.091 |

(Bands are 40 bps for reporting; the true depth branch is 33.3 bps, which
is where the 22 stragglers in the last row sit.) So the 0.25% floor is
**not a blunt cost rule** — it is a two-branch selector that no longer
admits shallow breakouts in calm markets, which is precisely correct when
the taker round trip is 47.2% of the stop.

**What the buckets say (pass rate / avgR on the viable ones):**

- **Volatility:** 98.6% of all viable breakouts sit in the TOP volatility
  quintile (ATR% > 0.00071). Q1–Q3 — 11,395 breakouts — contain **one**.
  The floor is, in practice, a volatility gate. (On a 40k-candle slice the
  separation is total: the top quintile holds 100% of viable breakouts and
  the bottom FOUR hold zero of 4,552.)
- **Depth:** monotonic and steep — ≤5bps 0.6% viable, 5–10bps 2.1%,
  10–20bps 7.1%, 20–40bps 30.9%, 40–80bps **100%**, >80bps **100%**.
  Depth predicts viability better than any other axis measured.
- **Side:** BUY avgR **+0.337** (172 viable) vs SELL avgR **−0.237**
  (114 viable). This is an INDEPENDENT confirmation of the round-7 trade
  ledger's long/short split (long +13.40 WR 53.85%, short −5.24 WR
  16.67%) from a completely different measurement path.
- **Hour (UTC):** 08:00 avgR **+1.069** (29 viable) and 13:00 **+0.615**
  (52) are the only clearly positive hours. But 14:00 holds the MOST
  viable breakouts (77) at avgR **−0.143** — **signal volume is not edge.**
  Any hour filter tuned on trade count would have picked the loser.
- **Price band: no structure.** Pass rates 0.3–2.3% with mixed avgR across
  all five bands. Price level is NOT a useful axis here — recorded to stop
  anyone re-testing it.

**The cell worth pre-registering:** calm-but-deep breakouts (ATR% below
the ATR branch, depth ≥ 40 bps) — **n=19, avgR +0.842**, roughly 16x the
high-volatility cell's +0.053. Small sample, but it is the highest-quality
region found by any axis and it is mechanically explainable: in a calm tape
a 40+ bps close past the channel edge is genuine displacement rather than
noise. **Not promoted on n=19.** Pre-registered for the next round.

**Honesty limits of this instrument:** `avgR` comes from a faithful but
simplified stop/target walk over bar highs/lows — no spread, no partial
fill, no regime gating, no confidence floor, no position sizing. It is a
sound basis for RANKING buckets against each other and is NOT an absolute
PnL forecast. The 08:00 +1.069 figure is the kind of number that looks
exploitable and should be assumed to be an upper bound until a real
engine run says otherwise.

**Changed:** instrument only — `tools/donchian_range_scan.py` plus its
evidence JSON. No strategy parameter was touched by this scan; the floor
`MIN_STOP_FRACTION = 0.0025` is CONFIRMED correct by the cost model and
its selectivity is now documented rather than guessed at.

---

## 2026-10-02 (night) — confidence calibration: the floors are NOT the binding constraint

**The request was:** "recalibrate the confidence scorer so genuine signals
rank above the 70-75 floors" and "decide whether the floors should be
lowered per strategy". **Neither change was made. The measurement
contradicts the premise, and the numbers are below.**

**Instruments built first** (a score cannot be recalibrated blind):
- `strategy/confidence_score.py` — `ConfidenceScore` accumulates the
  total while recording every component, so `45 + 18 + 15 + 7` arrives as
  `confidence_parts = {breakout: 45, regime_aligned: 18, adx_support:
  15, adx_strong: 7}` instead of an anonymous `85`.
- `decision/confidence_trace.py` — one record per fired signal with every
  mutation in order (scorer total -> regime multiplier -> FLOOR -> ML ->
  regime-evidence -> decay), each with its input, output and margin.
  Env-gated (`AEGIS_CONFIDENCE_TRACE=1`), one env read when off, because
  it is called from the hot loop of both the scanner and every backtest.
- `tools/confidence_calibration.py` — measures the fired-signal
  distribution AND whether score ranks outcome. It refuses to conflate
  them, because that conflation is the whole trap.

**Retrofitted to emit components:** BTC Donchian Breakout and MACD
Momentum — the only two strategies with measured edge (BTC Donchian
swing n=38 PF 1.437 / scalp n=32 PF 1.337; SOL MACD scalp n=41 PF 1.686
/ swing n=19 PF 2.11, green in BOTH modes on their own symbol).
**No total moved:** 45 / 70 / 77 / 85 for Donchian, 65 / 90 for MACD,
pinned in tests/test_confidence_score.py.

**Measured (two Donchian windows + one MACD window, n=130 total):**

| Cell | n | score range | floor admits | avgR admitted | rank corr (score->R) |
|---|---|---|---|---|---|
| BTC Donchian SWING (6k candles) | 20 | 55–85, **median 85** | 18/20 | −0.333 | **+0.028** |
| BTC Donchian SWING (20k candles) | 14 | 55–85, **median 85** | 11/14 | +0.636 | **+0.239** |
| SOL MACD SCALP (6k candles) | 96 | 80–90, median 80 | **96/96** | +0.094 | **+0.124** |

**Verdict: NO RANKING POWER.** No measured rank correlation reaches the
±0.30 bar, on either edge strategy, in any window. Donchian's score is
**saturated at its 85 ceiling** — the median signal scores the maximum,
so the scorer has no resolution precisely in the region it operates in.
SOL MACD's floor of 70 **admits every single signal it fires**; it is
inert, not strict.

**Therefore: lowering the floors is not supported by the evidence.**
- Donchian: dropping the floor 75 -> 40 admits 2-3 extra signals and
  their average R is **worse in both windows** (−0.400 vs −0.333; +0.500
  vs +0.636). The floor is currently removing the worse half, not the
  better one.
- MACD: no change at all. There is nothing to lower.

This is the "trade more, not better" trap in its purest form. Calibrating
a scorer that cannot order quality manufactures volume from an edge that
does not support it, and the volume arrives wearing a higher number.
**No confidence number was changed. Nothing is promoted on this data.**

**What the measurement DOES license:** the scorer needs new INFORMATION,
not re-weighted old components. Donchian's own bonus structure says
which information is missing — `adx_support` fired on 19/20 signals, so
the +15 band has no discriminating power left, while `breakout` (45,
always) and `regime_aligned` (18, 18/20) are near-constant. A component
that fires almost always cannot rank anything.

**Honesty limits:** realized R here comes from a stop/target walk over
bar highs/lows using each strategy's OWN structural levels — no spread,
no partial fills, no sizing, no decision-engine gates. It ranks signals
against each other; it is not a P&L forecast. The two Donchian windows
disagree on the SIGN of avgR (−0.40 vs +0.50), which is itself the
finding: at n=14–20 the outcome is dominated by which fortnight you look
at. Treat every number in that table as a directional signal only.

**Also this round — eight-leg taker/taker byte-comparison: 5 legs
IDENTICAL, 3 legs prove nothing.** BTC SWING, SOL SCALP/SWING and DOGE
SCALP/SWING matched the pre-refactor engine on every field of every
trade (34 trades total). BTC SCALP, ETH SCALP and ETH SWING produced
**zero trades** — the strategy roster is mode-disabled on BTC/ETH SCALP,
so there is nothing to compare and the tool says so rather than
reporting them as passes. `--legs all` now covers all eight legs
explicitly for that reason.

**PRE-REGISTERED — next round (written before results, operator chose
"keep the numbers, add information"):**

No existing band moves. The hypothesis is that the scorer fails because
its components do not VARY, and the test is a single new component chosen
for selectivity rather than size.

1. **Informativeness gate (binding on any new component).** A component
   that fires on ≥60% of a strategy's signals cannot order anything.
   Measured today: Donchian `breakout` 20/20 (100%), `adx_support` 19/20
   (95%), `regime_aligned` 18/20 (90%) — three of four components are
   near-constant, which is why the median signal scores the ceiling.
   Any replacement must fire on **<60%** of signals or it is rejected
   before it reaches a backtest. Enforced in
   `tools/confidence_calibration.py` as `MAX_INFORMATIVE_FIRE_RATE`.
2. **Side asymmetry is the primary hypothesis, and it is NOT a score
   change.** BTC Donchian long +0.337R vs short −0.237R, confirmed on two
   independent measurement paths (range scan over 286 viable breakouts;
   round-7 trade ledger n=38 long +13.40 / short −5.24). Two independent
   confirmations is the strongest evidence in this repo, and encoding it
   as a −15 "short penalty" would disguise a RETIREMENT as a tuning knob.
   It is therefore pre-registered as a cell decision instead:
   **BTC swing Donchian LONG-ONLY must hold PF ≥ 1.2 at n ≥ 15; the short
   side retires on its own sample (n=12, WR 16.67%, −5.24) without waiting
   for a bigger blended n.**
3. **Explicitly NOT an hour filter.** 08:00 (+1.069R) and 13:00 (+0.615R)
   look selectable, but 14:00 holds the MOST viable breakouts at
   −0.143R, and picking two hours out of 24 on the same data that
   generated the ranking is a multiple-comparisons trap, not a signal. It
   is recorded as a hypothesis for an OUT-OF-SAMPLE window only.
4. **Pass gate for the round:** a new component ships only if it raises
   Donchian's rank correlation above +0.30 at n ≥ 30 fired signals, with
   average R of admitted signals no worse than the current floor's.
   Anything less and it ships disabled.

**Changed:** instruments and visibility only. `strategy/confidence_score.py`,
`decision/confidence_trace.py`, `tools/confidence_calibration.py`,
`tools/parallel_round.py`, component emission in Donchian + MACD, trace
hook in `strategy/strategy_engine.py`, single-leg mode in
`tools/run_round_legs.py`. **No score band, floor, or weight changed.**

---

## 2026-10-02 (P0/P1 pass) — why `valid=False` on ~100% of live ticks

**Headline: the live system has NEVER traded.** Across 5,190 rows of
`data/paper_trading/rotation_log.jsonl` there are **3,558 REJECT events
and ZERO trade-like events** (no TRADE/EXEC/ENTRY/FILL/OPEN/ORDER). Both
modes, 0.00% non-reject. The operator's premise — "valid=False on 99.8%
of live ticks" — is if anything generous.

**Rejection ledger, 3,558 REJECT ticks (reason tokens):**

| blocker | ticks | share |
|---|---|---|
| `not_valid` | 2,740 | 52.8% |
| `no_trigger_stamp` | 2,692 | 51.9% |
| `no_side` | 2,562 | 49.4% |
| `conf<floor` | 2,450 | 47.2% |

**Causal ordering established from the ledger, not assumed:**
`conf<floor → not_valid` holds in **2,451 of 2,451** ticks (100% — the
floor is a *sufficient* condition for invalidity). But
`not_valid → no_side` does NOT hold (2,741 invalid, 2,562 side-less), so
~180 ticks were invalid AND had a side — rejected downstream. And
**1,107 rejections (31%) carried no `conf<` marker at all**, so
confidence is NOT the whole story: 290 were still `not_valid` for other
reasons and ~817 were stopped by the trigger-stamp / age / other gates.
Confidence distribution on rejected ticks runs 24–83, mode ~40-46 —
far below any floor.

**The layered answer (this is the honest gate, P1-5):**

1. **Upstream, the real cap: signal generation is structurally starved.**
   Measured today: only **1.6%** of Donchian channel breakouts clear the
   fee wall (286 of 18,422), and ≥1 strategy fires on only ~11% of bars.
   The system is not short of *decisions*; it is short of *viable* ones.
2. **The confidence floor converts that scarcity into exactly zero.**
   It is doing what it was configured to do, faithfully.
3. **But the floor cannot honestly be loosened**, because this same
   session measured that confidence does not rank outcome (rho +0.03 /
   +0.24 on BTC Donchian, +0.12 on SOL MACD, n=130). Lowering it admits
   the same-quality trades more often; for Donchian it measurably admits
   a WORSE half (avgR −0.400 vs −0.333).
4. **Therefore `valid=False` on ~100% of ticks is CORRECT BEHAVIOUR,
   not a bug.** The system is refusing to trade signals it cannot
   distinguish from noise, and it is right to refuse. The finding is the
   system's real trade rate is ~0, which is the honest state — not a
   defect to be patched by lowering a threshold.

**BUG FOUND AND FIXED while diagnosing — the ledger was lying about
which gate rejected.** `app/services/always_on_scanner.py` compared
confidence against a **hardcoded 65** while the floors the engine actually
applies are 70–75 per strategy (62–65 for the reversion ports). A
candidate scoring 68 was genuinely rejected by BTC Donchian's floor of
75 and logged with **no `conf<` marker at all** — the ledger
under-reported confidence rejections, which is exactly the "why is the
system not trading" blind spot that row was added to close. The
diagnostic now resolves the floor through the same
`get_min_confidence(symbol, base_strategy_name(...))` call the engine
uses, and logs the real number (`conf<75`). That is why 31% of the
historical rejections have no confidence marker: some of them were
confidence rejections, mislabelled.

**P0 also closed this pass:**
- **P0-1 MACD on BTC** — already retired in both modes; verified at
  runtime (`is_strategy_enabled` False for SCALP and SWING).
- **P0-2 SCALP suspension** — was **only 9-of-13 done**: the four 09-29/30
  reversion ports (RSI Reversion, VWAP Band Scalp, BB RSI Reversion,
  Keltner Squeeze) were left enabled on SCALP for both BTC and ETH, so
  "scalping is suspended" was never actually true. Now **0 strategies
  enabled on SCALP for BTCUSD and ETHUSD** (verified at runtime). Cost
  ~zero: round 8 measured all four at ZERO trades ("structurally
  fee-blocked"), so this closes the roster without moving a baseline.
  SOL/DOGE SCALP deliberately left on — SOL SCALP is the best leg in the
  book (net +9.41 PF 1.11).
- **P0-3 code fingerprint** — `core/code_fingerprint.py`, stamped into
  every export by `backtesting/run_export.py`. HEAD alone was the reason
  the 2026-10-02 BTC swing cell needed a written "mixed-code baseline"
  caveat: two rounds on different working trees report the SAME commit.
  The fingerprint adds `dirty` and a sha256 over the 271
  decision-relevant source files (config/strategy/decision/backtesting/
  core/risk/exchange/market_data/learning; tests/tools/docs excluded so a
  new test does not invalidate a baseline), plus
  `compare_fingerprints()` returning `comparable` / `stale-baseline` /
  `different-commit` / `unknown`. Measured on the live tree right now:
  `67dc6c6b+dirty@098663a3` — **dirty**, which is exactly the state HEAD
  alone would have hidden.

---

## 2026-10-02 (late) — whole-roster score audit + out-of-sample component gate

**Deliverable 1: component breakdowns across the roster.** `ConfidenceScore`
now backs **10 of 16** strategies, each hand-converted and each with its
totals pinned unchanged: Donchian Breakout, MACD Momentum, ADX Pullback,
BB RSI Reversion, Keltner Squeeze, RSI Reversion, Squeeze Breakout, VWAP
Band Scalp, VWAP Reversion, Liquidity Sweep.

**Six were deliberately NOT retrofitted: `breakout`, `choch`, `fvg`,
`order_block`, `pullback`, `range`.** They were converted automatically
and the result was **reverted**. The auto-derived labels were wrong —
`penalty(-10, "quality_==_very_high_5")` was attached to a `LOW` branch,
and one became `add(5, "(_3")` from a comment — because the labeller
walked backwards to the wrong `if`. A confidence audit trail with
confidently wrong component names is **worse than no audit trail**: it
looks authoritative and will be trusted. Hand-converting ~100 mutation
sites is the only way to get labels that mean something, and it did not
fit this pass. Those six remain fully functional and unchanged; they
simply do not emit `confidence_parts`, which the trace reports honestly
as `{}` rather than inventing a breakdown.

`ConfidenceScore` also gained `penalty()` for the six subtraction-style
scorers (`breakout`/`choch`/`fvg` score by `-=` as well as `+=`).
Recording those deductions is not cosmetic: they are why one structurally
valid setup ranks below an identical one, and `penalty()` REJECTS a
positive value so the sign of a component always means one thing.

**Deliverable 2: `tools/oos_component_gate.py` — the fail-closed gate.**
A confidence component can ALWAYS be found to "work" on the window you
searched: pick enough hours, ADX bands and volume ratios and one will rank
outcomes above chance, because you kept the best of several. That number
is the expected maximum of a search, not evidence.

So the harness splits the archive chronologically and only lets the
**HOLDOUT** window pass or fail a component:

    gates  |rho(combined, R)| >= 0.30  AND  n >= 30  AND  fire rate < 60%

It gates the **COMBINED** score (existing total + component), not the
component alone, because a component that correlates while adding nothing
to the existing score is decoration rather than information. In-sample
and holdout rho are always printed side by side, so a component that ranks
only where it was chosen is visible in one line instead of three rounds
later. **Exit code is the contract: 0 = may ship, 1 = must stay disabled.**

Measured verdict for Donchian's `adx_strong` on BTC SWING: see
`data/analysis/oos_gate_btc_swing.json`. The component fires on ~85% of
Donchian signals, so it fails the **discrimination** clause outright —
consistent with the calibration finding that three of Donchian's four
components are near-constant and the score saturates at its 85 ceiling.

**Changed:** instruments and visibility only. No score band, floor or
weight changed anywhere in this pass.

---

## 2026-10-02 (night) — walk-forward harness, CI, and an alerting path that reaches a human

**1. `tools/walk_forward_validation.py` — OOS validation of the two survivors.**
BTC swing Donchian (PF 1.21, n=41) and ETH swing ADX Pullback (PF 1.36,
n=18) are both inside the noise band for their sample sizes; the earlier
bootstrap put P(Donchian PF below the 1.2 gate) at **48.8%**. The harness
cuts the archive into **4 chronological folds** and runs each on LIVE
ENGINE CODE — not on the completed trade list, which is in-sample by
construction. Each fold gets 1,500 candles of prior warm-up that are
excluded, otherwise the first candles of every fold score on a cold
indicator set and manufacture trades.

Gate is the **pre-registered** one, not one chosen here: `PF >= 1.2 and
n >= 30` to survive, **and at least 2 folds must clear it on their own**.
That last clause is the whole point — a strategy that wins fold 1 and
loses folds 2-4 has been fitted, and is reported `INCONSISTENT` rather
than averaged into a number that looks like a pass. Pooling reconstructs
gross win/loss per fold (`GL = net/(PF-1)`) and never averages profit
factors, which would weight a 3-trade fold the same as a 30-trade one.

First result in, BTC Donchian fold 1 (2026-08-08 → 08-21): **n=8, WR 62.5%,
PF 3.476, net +1760** — a textbook lucky-thin-fold. n=8 is a quarter of
the required sample. The full 4-fold verdict for both strategies is
running; results land in `data/analysis/wf_btc_donchian.json` and
`wf_eth_adx.json`.

**2. CI — `.github/workflows/tests.yml`.** Runs on every push and PR, and
runs the FULL documented sweep (same six live-only ignores as the local
command), failing the build on any regression. Two things beyond the
obvious:
- A separate `journal-hygiene` job snapshots `audit.jsonl` /
  `events.jsonl` / `trades.jsonl`, runs the quarantine tests, and **fails
  the build if any journal grew**. This catches the one class of bug the
  tests cannot catch themselves — pytest writing into production — which
  is how 707 fixture rows ended up in the audit trail.
- Wall-clock perf assertions are marked `@pytest.mark.perf` and run in a
  **non-blocking** job. `test_kernel_is_far_faster_than_pandas_path`
  asserts numpy beats pandas 3x by wall clock; under the three concurrent
  backtests on this box it failed on scheduling noise, and on a shared
  CI runner it would do the same. A flaky gate teaches a team to ignore
  red builds, which is worse than no gate at all. They still run and are
  still reported every time.

**3. Alerting — `core/watchdog_alert.py`.** The watchdog could already
say `DEAD`/`HUNG`/`NO_TRADES`, but `notify()` only logged it. On a box
that runs unattended that is exactly the failure the watchdog exists to
catch — and the 2026-10-02 diagnosis found **zero trades in 5,190 logged
ticks** while the logs read healthy. Verdicts now route to
`notification_service` (system tray + log + GUI toasts) with:

  * **persisted** dedup, because the service's dedup is in-memory and
    dies with the process — otherwise a daily restart re-announces the
    same outage forever and the operator learns to ignore the channel;
  * `DEAD`/`HUNG` re-announce every 15 min, `NO_TRADES` every 60, so a
    persistent outage keeps saying so without becoming noise;
  * **one** recovery notice when it returns to OK, then the state clears;
  * total containment — a missing tray, an unwritable state file or a
    raising backend costs the alert, never a tick.

Runnable from cron/Task Scheduler with no app running:
`python -X utf8 -m core.watchdog_alert --check` (exit 1 when unhealthy).

---

**Verdict pass 2026-09-27 13:50 IST — the roster-split verdict (round 4, in
flight; fresh BTC swing + overnight BTC/ETH scalp/swing evidence)**

**First line, overall (round scope: 271 trades, 4 legs):**
**TOTAL WIN RATE 27.7% (75/271) · NET −4.65 · fees 21.2 of the loss.**

**Exports:** data/backtests/output/27-09-26 1222 to 1241 (4) — BTC swing
FRESH (roster-split code, 12:46); ETH swing / BTC scalp / ETH scalp legs
are OVERNIGHT data (23:33 / 00:17 / 00:55) — the 12:12 round runner died
12:13 when a shared bash session was killed mid-leg; the remaining legs
are re-running now (started 13:08, hidden console, serial 4) and the
next block re-verdicts them on the roster-fixed engine.

**Learned:**
- BTC is healthy and CONFIRMED by the fresh leg: swing Donchian n=23
  +5.48 (PF 1.53), MACD n=21 +0.87, net +5.18 PF 1.20. BTC scalp
  (overnight) +10.59 PF 1.48 — Donchian +5.19, MACD +4.79, ADX Pullback
  +1.64 (n=3). Every BTC improvement lever now points at SIZING, not
  selection: the winners trade 1 lot while the losers on ETH bleed.
- ETH is confirmed BROKEN on BTC's geometry, again: swing Donchian n=54
  −6.01, MACD n=25 −3.15; scalp Donchian n=54 −7.91, MACD n=24 −5.77.
  The pre-registered disable rule fired: MACD Momentum and Donchian
  Breakout are now DISABLED on ETH (strategy/eth/roster.py, one owner
  per symbol roster; min_confidence entries retained for a future
  re-enable). ETH trades only its own edge: ADX Pullback (PF 1.94-2.09
  across both modes), Squeeze Breakout, and the SMC set.
- ETH fee anatomy (scalp, 95 trades): GROSS −6.30, fees 5.55, NET
  −11.85 — the geometry loses BEFORE fees (WR 18.9% vs 27.9%
  break-even; 77/95 exits are STOP LOSS, R median −1.0). Maker-entry
  rest at half the fee saves ~2.8 of 11.85 — helpful, NOT sufficient;
  the fix that matters is not trading BTC's breakout geometry on ETH
  at all (done via the roster).
- Round-archiving honesty: legacy folders could not be reconstructed
  losslessly (exports were overwritten pre-archive); each round folder
  now carries _round_manifest.json listing present vs missing legs —
  no fabricated data, gaps stated in the open.

**Changed:**
1. Per-symbol strategy rosters: strategy/btc/roster.py +
   strategy/eth/roster.py (single owner per symbol), consumed by
   config/strategy_config.py and gated in strategy_engine.evaluate —
   non-roster strategies never run their logic on the wrong symbol.
2. Round folders: output + progress use 'dd-mm-yy HHMM to HHMM (n)'
   with round serials; runner opens/closes the folder so the window
   spans the whole round; progress mirrors the round folder.
3. Hollow-export guard: save_run_export raises HollowExportError when
   summary total_trades contradicts the trade_summaries ledger — the
   empty-ledger export class from the 09-26 verdict can never recur
   silently.
4. Console silence: AEGIS_BacktestRound + AEGIS_PolymarketSnapshot now
   launch via hidden VBS wrappers (no visible CMD per firing);
   dataset_manifest's git call uses CREATE_NO_WINDOW.
5. App restarted 13:41 with all fixes live: scanner self-heal, roster
   gating, REJECT-ledger visibility (last ticks alternate BTC SWING /
   ETH SCALP, confidences 50-54 vs 70 floors).

**Hypothesis for next round (tonight 19:55):** ETH under its own roster
stops bleeding — ADX Pullback + Squeeze carry ETH scalp/swing to PF > 1
with n >= 10 combined; BTC unchanged-positive (net > 0 both modes).
If ETH still nets negative with its OWN strategies, the next lever is
ETH-specific stop geometry (ATR-scaled, not shared constants).

**Verdict pass 2026-09-26 22:20 IST — the mould verdict (round in flight)**
**Exports:** data/backtests/output/26-09-2026_2056 (BTC swing),
26-09-2026_2131 (ETH swing), 26-09-2026_2203 (BTC scalp; export bug —
trade_summaries empty, numbers below from backtest_output/btc/newscalp1.txt).
ETH scalp + all 4 SOL/DOGE legs still running at verdict time; SOL/DOGE
first-evidence cells defer to the next block — nothing to verdict yet.
**Learned (moulded ETH cells vs pre-registered gates):**
- ETH swing MACD Momentum (mould: stop 1.6 ATR, TP 2.5R): n=25,
  WR 24.0%, PF 0.592, avg R −0.16, −3.15. PF < 0.60 → **RETIRE-band**.
- ETH swing Donchian Breakout (mould: channel 34, stop 2.0 ATR,
  TP 2.5R): n=54, WR 24.1%, PF 0.602, avg R −0.157, −6.01. PF 0.602
  sits ON the 0.60 floor with WR and avg R also violated → **REPAIR**
  band, one step from retirement.
- Exit anatomy: 76% of moulded ETH exits are STOP LOSS (Donchian 41/54,
  MACD 19/25) and 100% of the trade mass sits in EXPANSION — the mould
  widened the stops but ETH's expansion regime still stops both
  strategies out at the old rate. The mould failed its hypothesis.
- Control cells (untouched): BTC swing Donchian n=23 PF 1.52 avg R
  +0.52, MACD n=21 PF 1.07 avg R +0.33 — both inside the repair-free
  band; BTC scalp net +10.59, PF 1.48, Donchian +5.19 / MACD +4.79.
  Symbol remains the discriminating dimension; the mould did not
  transfer the BTC geometry to ETH.
**Changed:** ETH min_confidence floors raised to push the bleeding cells
out of firing range — MACD 70→78, Donchian 75→80 (frequency lever, per
the gates' "reduce frequency" action; geometry stays as moulded). ADX
Pullback (PF 2.09, n=4) and Squeeze (PF 0.84, n=3) stay on ETH at
current floors — insufficient sample, no verdict, keep collecting.
**Hypothesis for next round:** at the higher floors the ETH MACD/Donchian
cells fire <15 times combined and their per-trade expectancy turns
≥0; if they still bleed above n=15 at 78/80 confidence, next pass is
disabling both on ETH and running ETH on ADX/Squeeze/Order-Block only.

**Contract:** every backtest round gets one block here, written AFTER the
verdict pass, listing what was learned from that round's exports and what
was changed in the SYSTEM (strategies, config, gates, engine) because of
it. This is the experiment ledger: round N's changes are round N+1's
hypothesis, and the next block says whether the hypothesis survived.

Round exports live in `data/backtests/output/<dd-mm-yyyy_HHMM>/` — one
folder per round (created 2026-09-26; earlier rounds only have the
`data/backtests/<SYMBOL>_<MODE>_latest.json` pointers). Each folder holds
the four-to-eight per-symbol/mode export JSONs, each with a
`trade_ranking` block (best/worst trades, pnl by exit reason). Point every
block's "Exports" line at the folder or the latest-pointer files it used.

Format per block:

```
## Round <folder-name or date> — <one-line headline>
**Exports:** data/backtests/output/... (or the latest files)
**Learned:** what the verdict pass found, with numbers.
**Changed:** files/constants touched and why. (If nothing: "No changes —
verdicts confirmed the current config.")
**Hypothesis for next round:** what the changes should produce, so the
next block can confirm or refute it.
```

---

## Round 2026-09-26_1955 (running) — first dated-folder + moulded-ETH round
**Exports:** data/backtests/output/26-09-2026_1955/ (being written)
**Learned:** pending — round kicked off manually at 18:53 IST, 8 legs
(first SOL/DOGE evidence ever), first round through the dated-folder
archiver with trade_ranking blocks.
**Changed (before the round, from the 09-25 verdict):** ETH moulding in
config/strategy_config.py — MACD Momentum stop 1.25→1.6 ATR, target
2.0→2.5R (ETH chop kills the tight 1.25 stop before the move pays);
Donchian Breakout channel 20→34, stop 1.5→2.0 ATR, target 2.5R (fewer
ETH fakeouts). Roster: Trend Following + ATR Squeeze retired
(2026-09-20 gates); MACD Momentum + Donchian Breakout + Squeeze Breakout
+ ADX Pullback added as ports.
**Hypothesis for next round:** ETH MACD and Donchian cells turn
less-negative or positive vs round 09-25 (MACD −10.1 combined WR 14–26%,
Donchian −9.2 WR 20–24%); BTC cells stay net-positive (Donchian +5.82,
MACD +6.08) with defaults unchanged; SOL/DOGE produce their first
evidence cells for the next verdict pass.

**Also changed between rounds (not verdict-driven, shipped 2026-09-26
evening):** (a) triple-barrier meta-labeling wired into the ML trainer —
barrier exits (STOP LOSS / TAKE PROFIT) train at weight 1.0, everything
else at 0.5 (learning/model_trainer.py PROXY_BY_REASON +
barrier_weight_series; weights thread through _fit_classifier and the
null baseline; metadata carries barrier_coverage); the enrichment join
was fixed so the 41 legacy SIGNAL rows healed to exit_reason coverage
0.951 (39/41; the signals file's CLOSED LIFECYCLE row closes the most
recent unmatched OPEN per symbol — 57/57 pairs verified).
(b) Maker-trial capture gaps closed in app/services/maker_rest_service.py:
REST_FILLED now records fill_price (realized slippage = fill vs intended)
plus stop_loss/take_profit; every terminal event (FILLED / CROSSED /
TAKER_FALLBACK / MISSED_OPPORTUNITY) records the rest's geometry and
wall-clock rest_seconds, so dependent variables 2 and 4 of
docs/MAKER_ENTRY_EXPERIMENT.md are computable and the taker baseline is
measurable. Known open items from the design review: Stage 1's timeout
is tick-based (12 ticks ≈ 36s at GUI cadence) vs Stage 0's bar-based
(12 bars = 12 min) — not comparable; Stage 0 (paper rest bed) has no
live caller yet; the report's adverse-selection ATR is computed from the
post-fill window itself rather than a pre-fill baseline.

## Round 2026-09-25_1955 — symbol is the discriminating dimension
**Exports:** data/backtests/BTCUSD_SCALP_latest.json, BTCUSD_SWING,
ETHUSD_SCALP, ETHUSD_SWING (all rewritten 20:27–21:42 IST; predates the
output/ folder archiver).
**Learned:** BTC legs net-positive (scalp +12.52, swing +3.72), ETH legs
negative (swing −8.90, scalp −9.76) — same strategies, opposite sign per
symbol. Donchian +5.82 / MACD +6.08 on BTC vs WR 14–24% bleed on ETH;
ETH's only positive cells: ADX Pullback (+2.25), Squeeze Breakout
(+1.05). Strategy×regime evidence cells were missing the symbol
dimension entirely.
**Changed:** evidence stack made symbol-aware end-to-end (evidence
table, regime-evidence layer, decay monitor, verdict tool all key
strategy|regime|symbol); readiness scorecard rendered in the analytics
panel; SOLUSD/DOGEUSD added to the roster (specs verified vs Delta
India) so the next round carries 8 legs.
**Hypothesis for next round:** with per-symbol cells and ETH moulding,
ETH stops bleeding while BTC stays green → confirmed/refuted in the
2026-09-26_1955 block.

## Round 2026-09-20 (pre-registered gates applied) — two retires, two ports in
**Exports:** data/backtests/*_latest.json of that date.
**Learned:** Trend Following PF 0.38 over 1072 trades; ATR Squeeze PF
~0.1 over 42 trades — both failed pre-registered retire gates.
**Changed:** both retired from the roster; MACD Momentum (freqtrade
port) and Donchian Breakout (turtle port) added as replacements;
pre-registered gate ladder (KEEP/REPAIR/RETIRE) codified in
decision/strategy_gates.py.
**Hypothesis for next round:** the ports outperform the retirees on the
same windows → confirmed by 09-25 (flagship status on BTC).

---

## Round 4 — COMPLETE re-verdict (2026-09-27 15:40 IST, fresh 4-leg round)

**First line, overall (round scope: 137 trades, 4 legs, all fresh under the
roster-split engine):**
**TOTAL WIN RATE 30.7% (42/137) · NET +7.75**

**Exports:** data/backtests/output/27-09-26 1307 to 1529 (4) — BTC swing
13:07–13:42, BTC scalp 14:17–14:54, ETH swing 14:17 (wait, 13:42 stamp),
ETH scalp 14:54–15:29. First round where ALL FOUR legs ran on the
per-symbol engine (BTC trades BTC's files, ETH trades ETH's files).

**Per-leg verdicts (pre-registered gates: PF>=1.3 to KEEP, PF<1.0 with
n>=15 to REPAIR, PF<0.7 with n>=15 to RETIRE):**

| Leg | n | WR | NET | PF-ish verdict |
|---|---|---|---|---|
| BTC scalp | 37 | 37.8% | **+10.59** | KEEP — Donchian +5.19, MACD +4.79, ADX Pullback +1.64 (n=3, promising) |
| BTC swing | 48 | 39.6% | **+5.18** | KEEP — Donchian +5.48 (WR 43.5%), MACD +0.87 thin but positive |
| ETH scalp | 38 | 21.1% | **−3.96** | REPAIR zone — Squeeze Breakout the ONLY green cell (+0.22) |
| ETH swing | 14 | 7.1% | **−4.06** | REPAIR zone — ADX Pullback 0/8, everything bleeds |

**ETH under its own roster — did the split work?**

Partially. The disabled flagships stayed gone (no MACD/Donchian rows on
ETH at all — the gate held). ETH's own roster still lost money:
- ADX Pullback scalp: n=24, gross +0.35, fees 1.15 → net −0.80. It's
  gross-positive but fee-negative: entries are RIGHT often enough
  (25% WR at 2R needs only ~33% to break even), the move just isn't
  big enough to clear taker fees on ETH's smaller ranges.
- ADX Pullback swing 0/8 — the swing variant's stops are too tight for
  ETH's overnight range; every stop-out before continuation.
- Squeeze Breakout is ETH's most fee-resistant cell (gross > fees in
  scalp) — coil-break entries enter WITH the expansion, less fee drag.

**What changed because of this round (the hypothesis for round 5):**

1. Literal per-symbol strategy FILES landed (strategy/btc/*.py,
   strategy/eth/*.py — operator spec): ETH ADX Pullback widens trend
   bar 25→28 and stop 1.25→1.6 ATR (round-4 anatomy: stops inside the
   noise band); ETH Squeeze tightens coil 4.0→3.6; BTC MACD widens
   stop 1.25→1.4. Round 5 tests whether ETH geometry, not ETH
   selection, was the loss driver.
2. BTC position sizing now scales with strategy expectancy (paper
   automation): Donchian/MACD carry bigger lots than the 1-lot floor,
   so BTC's confirmed edge compounds instead of trading flat.
3. SOL/DOGE stay dormant (config unchanged) until BTC/ETH are
   fee-positive two rounds running — per the operator's 2-symbol-first
   call.

**Hypothesis for round 5:** ETH scalp flips net-positive with the wider
stop + tighter coil (gross stays ~+0.9, fees < 0.9); BTC swing's MACD
cell clears PF 1.3 with the 1.4x stop. If ETH swing stays ≤ 25% WR, the
swing mode itself is the wrong instrument for ETH's character and the
next pass restricts ETH to scalp-only.

---

## Round "27-09-26 1747 to 1747 (5)" — 2026-09-28 (running) — what changed in the system

Round exports: `data/backtests/output/27-09-26 1747 to 1747 (5)/`
(BTC swing COMPLETE 561 trades; ETH swing in flight; scalp legs next).

**Changes made while this round runs (its exports will validate them next round):**

1. **backtest_status.bat was missing entirely** — docs and run_round.sh
   reference it, but the file never existed after the round-folder
   migration. Restored (`backtest_output/backtest_status.bat`).
2. **backtest_status showed nothing live even during a running round:**
   `load_progress_files()` only scanned `data/backtests/progress/`, but
   the 2026-09-27 round-folder migration moved live heartbeats into
   `output/<round folder>/<pid>.json`. The reader now scans BOTH trees
   and skips non-progress json (run exports share the folders). Live
   RUN row verified appearing within seconds.
3. **Round-window guard for research jobs:** `dated_export.is_round_running()`
   (fresh runner lock OR a live progress heartbeat). `tools/kronos_oracle.py`
   now REFUSES to start while a round holds the machine (override:
   `--ignore-round`). Prevents a repeat of the 16.3h oracle/round CPU
   collision.
4. Paper accrual floor 65 + trigger/volume stamps (from today's evidence
   pass — see Progress.md).
5. Candle-DB write race fixed (today's earlier commit) — the archives
   this round reads are no longer silently starving.

**Hypothesis for the next round:** with the maker flag live in the
autostart environment and the 65+stamp floor, PAPER_SYSTEM entries and
REST_PLACED events should appear in the ledger within the first hours;
the round exports should show unchanged backtest numbers (these changes
do not touch strategy math — only accrual, visibility, and scheduling).

## 2026-09-29 — Demo autopilot unblocked end-to-end (canary proven), Kronos fine-tune live

**Round:** `27-09-26 1747 to 1400 (5)` — all 4 legs completed 14:00 (ETH scalp finished after
yesterday's restart; round_log confirms exit=0 on every leg).

**What the canary proved (real testnet orders, real fills):**
- Entry: buy 1 ETHUSD @ 2717.2 (fee $0.0144) → close: reduce-only market sell @ 2713 via
  `close_position_market` (fee $0.0144). Position flat, loop closed.
- Three autopilot blockers found and fixed on the way:
  1. **Risk-gate deadlock** — brackets/close are exposure-*reducing*, but the gate ran the
     same notional cap as entries → `RiskGateBlocked` on every close. Reduce-only orders now
     run the limits check with closing notional and cannot raise on the entry cap.
  2. **`AEGIS_EXEC_ENV` never set at boot** — OrderManager refused to construct at the first
     qualifying tick. The arm path now pins it to `testnet` (live stays an explicit manual act).
  3. **Testnet product-id roll** — ETHUSD testnet pid 3136 → 1699 (contract expiry). Production
     already resolves dynamically; only my probe hardcoded the stale id. No fix needed.
- Operational footgun noted: Delta testnet keys are IP-whitelisted; the dynamic ISP IP changed
  mid-day → `ip_not_whitelisted` 401s until the dashboard whitelist is updated.

**Kronos:** fine-tune is RUNNING (BTCUSD, 540 train / 60 val windows, 4.1M trainable params,
tokenizer frozen). It respects the round guard. When it saves a checkpoint, the oracle
auto-loads it (`--checkpoint` default: latest) — the Stage-0 gate (≥60% containment) is the
same; only the weights change.

**Also:** app restarted onto today's fixes (pid 9452, armed "scheduled autostart", maker
flag on). Watchdog gap found: 14:09–14:19 the app was down with no watchdog relaunch (daily
trigger, not continuous) — left as-is, flagged for the next pass.

## Round 5 verdict — 2026-09-29, folder `27-09-26 1747 to 1400 (5)` (4 legs, all exit=0)

**Headline win-rate, first line as always: BTC swing 38% · BTC scalp 39% · ETH swing 32% · ETH scalp 25%.**
Net: BTC swing +1.55, BTC scalp +16.84, ETH swing −1.14, ETH scalp −7.08.

Verdicts per cell against the pre-registered gates (n≥20 verdictable, PF<0.60 retire,
PF<1.00 repair, WR<25%/avgR<−0.35 structural bars):

| Leg | Cell | n | PF | WR | net | Verdict |
|---|---|---|---|---|---|---|
| BTC swing | Donchian Breakout | 28 | 1.54 | 46% | +6.74 | **PASS** |
| BTC swing | MACD Momentum | 35 | 0.58 | 26% | −9.82 | **RETIRE** |
| BTC swing | Order Block | 5 | ∞ | 100% | +7.56 | INSUFFICIENT (promising, avgR 2.50) |
| BTC scalp | Donchian Breakout | 25 | 1.74 | 44% | +9.70 | **PASS** |
| BTC scalp | MACD Momentum | 28 | 1.36 | 36% | +6.52 | **PASS** |
| ETH swing | ADX Pullback | 34 | 1.22 | 35% | +4.96 | **PASS** |
| ETH swing | Order Block | 13 | 0.83 | 31% | −1.76 | INSUFFICIENT (fees 334% of net — fee wall breach) |
| ETH swing | Liquidity Sweep | 3 | 0.00 | 0% | −3.83 | INSUFFICIENT (structural: all full stops) |
| ETH scalp | ADX Pullback | 35 | 1.18 | 31% | +4.08 | **PASS** |
| ETH scalp | Squeeze Breakout | 8 | 1.51 | 38% | +2.67 | INSUFFICIENT (promising, n<20) |
| ETH scalp | Order Block | 7 | 0.00 | 0% | −7.31 | INSUFFICIENT (structural: 7/7 full stops) |
| ETH scalp | Liquidity Sweep | 4 | 0.00 | 0% | −4.53 | INSUFFICIENT (structural: 4/4 full stops) |
| ETH scalp | FVG | 2 | 0.00 | 0% | −1.99 | INSUFFICIENT (2/2 full stops) |

**The named losers:** on ETH, Order Block + Liquidity Sweep + FVG went a combined
**0-for-13 with avgR = −1.00 on the scalp leg** — every single trade hit its full stop.
That is a structural geometry loss (stops too tight for ETH's noise, or entries at
exhaustion extremes), not variance. ETH's own edge confirmed again: ADX Pullback passes
both modes; Squeeze Breakout is one round away from a verdict at PF 1.51.

**Proposed actions (operator gate per STRATEGY_LIFECYCLE):**
1. Disable ETH Order Block + Liquidity Sweep (scalp now; swing after next round confirms).
   Cuts the round's ETH scalp from −7.08 to +2.9 and swing from −1.14 to +0.6.
2. Retire MACD Momentum **on BTC swing only** — it PASSES on BTC scalp (PF 1.36), so this
   is a per-mode retirement, first of its kind; implement as a mode-scoped enabled flag.
3. Keep everything else unchanged; Squeeze ETH scalp needs 12 more trades for a verdict.

## 2026-09-29 — Two live-pipeline root causes closed (no_side drought + scanner phase-lock)

**1. The `no_side` drought was STALE DATA, not missing signals.** Tracing the
overnight high-confidence rejects (conf 65-77, every one `no_side`) through
candidate -> signal layers found nothing wrong with the decision logic — the
probe exposed it: requesting the scanner's exact window returned bars ending
**~16.6 hours before the request's `end`**. Root cause: `CandleService.history()`
passed Delta's raw response through verbatim — newest-first, forming-bucket-first —
while every consumer indexes `candles[-1]` as "the latest bar". Live analysis was
judging yesterday's market; backtests read the DB path (sorted ascending), which is
exactly why backtests print hundreds of trades and live produced zero.
Fix at the one boundary exchange data enters: `history()` now normalizes to
ascending order and drops the forming bucket (`tests/test_candle_history_order.py`
pins it, including the mid-bar-request edge).

**2. The scanner's bar-close gate phase-locked against its own timer.**
`end % 60 <= 10` assumed the 30 s timer would eventually land in the window —
it doesn't: each symbol's ticks hit ONE fixed second-of-minute forever, and when
that phase fell outside the window the pair skipped every tick. Proven in the
ledger: LIVENESS rows every hour (timer alive) with zero analyzed rows 14:09-18:17.
Replaced with per-pair **bar dedupe**: analyze when the newest COMPLETE 1m bar
(candles[-1] after the ordering fix) differs from the last analyzed bar for that
(symbol, mode) — any timer phase works, each bar is analyzed exactly once, and
mark-after-tick means a failed analysis retries on the next tick instead of
dropping the bar. Regression test: `test_scan_analyzes_fresh_bar_at_any_timer_phase`.

**Live verification (18:17 restart):** rotation rows accruing again — ETH SCALP
:56 / BTC SWING :25 alternating each minute, every bar analyzed exactly once
(14 rows in the first 7 minutes). The rejects now printed are honest market
rejections (conf 33-46 vs floor 65), not stale-data artifacts — the accrual
evidence stream finally measures the real market.

**Also live from this pass (uncommitted until now):** round-5 verdicts (ETH
Order Block + Liquidity Sweep disabled on scalp; mode-scoped MACD enable via
`is_strategy_enabled(symbol, mode)`), and the ETH ATR-scaled stop/target
geometry experiment per docs/ETH_GEOMETRY_EXPERIMENT.md.
## 2026-09-29 20:45 IST — Floor analysis + round-6 pre-flight (round-6 running)

**Round-5 verdict recap (pre-registered gates, n≥20):** KEEP — Donchian (BTC both
modes, PF 1.54/1.74), MACD BTC scalp (1.36), ADX Pullback (ETH both modes,
1.22/1.18). RETIRE — MACD BTC swing (PF 0.58). ETH OB+LS+FVG scalp went 0-for-13
(all full stops). Full tables in the round-5 block above.

**Round-6 context (running now, folder `29-09-26 2039 to 2039 (6)`):** every fix
landed AFTER round 5 completed — candle-ordering normalization, scanner phase-lock
fix, ETH OB+LS scalp disable, mode-scoped MACD, and the ETH ATR geometry (stop
1.25→1.6x). Tonight's round is therefore the FIRST post-fix evidence. Verdict
against gates in the next pass.

**Round-5 confidence-band pricing (the 65-floor question):**

| Band (pooled, all legs) | n | WR | PF | avgR | net PnL |
|---|---|---|---|---|---|
| 75–77 | 64 | 23.4% | 0.64 | −0.13 | −16.90 |
| 78–80 | 21 | 23.8% | 0.61 | −0.10 | −6.37 |
| 81+ | 156 | 39.1% | 1.35 | +0.45 | +33.44 |
| 75+ plain | 226 | 34.1% | 1.06 | +0.26 | +9.22 |
| 75+ trig+vol | 199 | 35.7% | 1.13 | +0.31 | +16.83 |
| 75+ trig+vol+mtf | 199 | 35.7% | 1.13 | +0.31 | +16.83 |

Reading: confidence does carry information — 81+ nets +33 while 75–80 nets −23 —
but the boundary is coarse and the live scanner's blended scores sit p50≈46,
p90≈70, max 77. A 65 floor admits the live scores that backtests price at −0.10
to −0.13 avgR. The stamp evidence is cleaner: dropping volume-unconfirmed trades
lifts PF 1.06→1.13 (+81% net) for a 12% trade-count cut. MTF adds nothing on top
(ETH swing trades already carried mtf=true; treat it as free evidence, not a gate).

**Decision: keep the live floor at 65 — but make `volume_confirmed` a hard entry
condition for accrual-tier entries, and plan a floor move to 70 only if round-6's
81+ band confirms (n≥30 pooled, PF≥1.2).**

## 2026-09-29 22:30 IST — Round-7 pre-registration: scalp rate engine + swing/ETH profit levers

**Operator targets:** scalp winrate >50% with many more trades (BTC+ETH);
BTC swing fine-tune toward 60%+ WR; ETH profits up sharply. Evidence first:

**The scalp drought diagnosis (why ~50 trades/90d):**
1. "Scalp" geometry was 2.2x-ATR stops with 3R targets — p50 hold 100m,
   p90 = 23 HOURS. Swing trades in scalp clothes.
2. The fee sweep (`tools/fee_geometry_model.py`, real candles) prices
   RANDOM 5m entries negative net-of-fees at EVERY TP multiple — lowering
   the mode TP was rejected as evidence-free. Edge must come from entry
   selectivity, not target shrinkage.
3. Conf bands: 81+ exists only ~32-36x/90d/symbol. High floors cap rate.

**Changes (all pre-registered before round 7):**

| Change | File | Rationale | Revert rule |
|---|---|---|---|
| NEW: RSI(2) scalp reversion (Connors-style), BTC mould (RSI2<8, 1.4 ATR stretch) + ETH mould (RSI2<12, 1.0 ATR), 5m-ATR stop 1.4-1.5x, **1R target**, score cap 86 | strategy/rsi_reversion.py + btc/ + eth/ | The most replicated 70-79% WR short-horizon pattern; fires on 1m extremes many times/day; 1R target = short holds + fee-survivable winrate | n>=20 then gates: PF<0.6 retire, WR<50% repair |
| Engine seam: strategy-emitted structural_sl/tp now WIN over mode defaults (produced-but-unconsumed for months) | decision/decision_engine.py | Per-symbol moulds and 1R archetype geometry live with the strategy that earns them | test_strategy_geometry_seam.py pins it |
| Donchian BTC TP 2.0R -> 2.5R (swing fine-tune) | strategy/btc/donchian_breakout.py | Winners already paid +2.5R avg (13/30 TP exits r5); let winners run half an R more | swing PF < 1.2 in round 7 |
| ETH ADX Pullback TP 2.0R -> 2.5R | strategy/eth/adx_pullback.py | avgWin $2.33 vs avgLoss $1.04, TP exits 14/43 — target truncated the trend tail | PF < 0.8 either mode |
| ETH Squeeze TP 2.0R -> 2.5R | strategy/eth/squeeze_breakout.py | Highest-R archetype; coil expansions pay for the wider target | scalp PF < 1.0 |
| RSI Reversion registered both symbols, SCALP-only, floors 64/62, RANGING x1.10 | registry, rosters, strategy_config | Scalp-only until n>=20; RANGING boost mirrors Range's (reversion is that regime's native) | mode-scoped disable on failure |

**Expected round-7 signals:** scalp trade count up sharply (RSI2 extremes
fire ~5-20x/day/symbol vs 81+-band's 0.4x/day), scalp WR toward 55-65%
(Connors band, 1R geometry), swing PF uplift on the three tuned cells.

## 2026-09-30 — Round 6 verdict (first clean strategy-seam round)

**Round 6** (`data/backtests/output/29-09-26 2039 to 2254 (6)/`, all 4 legs
exit=0). Caveat carried from yesterday: the strategy-geometry seam landed
mid-round (~21:12), so BTC swing ran pre-seam engine code and the three
later legs ran post-seam. Sample sizes are small — verdicts only where
the pre-registered gates allow; the rest is evidence.

**Win rate (whole round, all legs): 97 trades, 43.3% WR, PF 1.16.**

| Cell | n | WR | PF | PnL | Verdict vs gates |
|---|---|---|---|---|---|
| BTC swing Donchian | 34 | 44.1% | 1.66 | +11.98 | **PASS** — n≥20, PF≥1.2, the round's carry |
| BTC swing Order Block | 7 | 71.4% | 5.15 | +8.34 | evidence (n<20), watch |
| BTC swing LS / Squeeze | 2/2 | 0% | 0 | −4.66 | evidence only |
| BTC scalp (all) | 16 | 25.0% | 0.41 | −6.82 | below repair floor; superseded by round-7 redesign |
| ETH swing Order Block | 10 | 30.0% | 0.57 | −3.51 | **REPAIR CONFIRMED FAILED** — second consecutive PF<0.7 → disabled (SWING) |
| ETH swing ADX Pullback | 10 | 50% | 1.43 | +2.48 | evidence — ATR geometry win (below) |
| ETH swing Liquidity Sweep | 4 | 25% | 0.65 | −1.21 | n=4, one more round |
| ETH scalp ADX Pullback | 10 | 50% | 1.34 | +1.93 | evidence — n<20 but the A/B answer is in stop-rate (below) |

**A/B answers (the questions round 6 was run to answer):**

1. **ETH ATR-scaled geometry: WORKS.** ADX stop-out rate 69% → 50%
   (round-5: 24/35 full stops; round-6: 5/10 per cell), R:R now 1:2
   (was 1:3), and both ETH ADX cells flipped net-positive for the first
   time (+1.93 scalp, +2.48 swing vs −0.6 class before). The geometry
   experiment is promoted from "experiment" to the ADX mould's default.
2. **ETH scalp OB+LS disable: HELD.** Zero OB/LS trades on ETH scalp —
   the mode-disabled gate worked; the leg's WR rose 27%→45.5% and PF
   0.34→1.12 round-over-round.
3. **MACD mode-scoping: WORKS** — zero MACD trades on BTC swing
   (config `mode_disabled` + engine gate both live).
4. **BTC swing Donchian fine-tune (2R→2.5R partial): PASS** — 34
   trades, PF 1.66, +11.98 (best BTC swing cell in any round so far).

**Actions taken today:**

- ETH swing Order Block **disabled** (second consecutive sub-0.7 PF
  consumed its repair round). Tuning preserved in comments for
  re-enable; LS swing (n=4) stays one more round.
- Round 7 **started manually** 21:15 IST (the 19:55 trigger could not
  fire — laptop was off 15:42→21:12; StartWhenAvailable only catches
  up when the machine is on at some point after the window, which
  19:55→21:12 was not). Round 7 is the first round with everything:
  RSI Reversion moulds (scalp frequency + WR lever), strategy-owned
  geometry on every cell, ETH OB disabled on both modes.
- Noted: `LastTaskResult 0x41303`-style "never ran" states are
  indistinguishable from missed-while-off on this task — the round
  log remains the source of truth, and the watchdog heartbeat proves
  the machine state.

## 2026-09-30 (evening) — entry-quality gate applied, network guard, round catch-up, research ports

**1. Paper accrual entry-quality gate (pre-registered 09-29, applied now).**
Round 6 confirmed the 81+ band (n=69, PF 1.38), unlocking the pre-registered
condition. Pooled archive pricing (n=1257, rounds 1-6):
75+ plain → n=1156, WR 32.1%, PF 1.04, +24.90; **70+ volume-confirmed →
n=297, WR 36.7%, PF 1.13, +24.50** — same PnL from a quarter of the
trades. `PAPER_ACCRUAL_MIN_CONFIDENCE` 65 → 70; volume confirmation was
already hard via `PAPER_ACCRUAL_CONFIRMATIONS`. Tests updated + new
volume-stamp rejection test (18 automation tests green).

**2. DNS-outage damage audit: CLEAN.** Zero open paper positions across
the outage window, zero journal rows (nothing to miss-close), zero
execution events (no orphaned orders). The outage cost accrual rows only.

**3. Network-health guard in the scanner** (three layers): exponential
backoff on consecutive failures (30s→10min cap — stops the 220-failure
storm pattern from burning CPU/log per tick), stale-data rejection
(candle newer than 180s or the tick is skipped — no decisions on dead
prices), and NETWORK_OUTAGE / NETWORK_RECOVERED ledger rows so outages
are visible in the ledger alone. 9 scanner tests green including the
new guard regressions.

**4. Round catch-up** (`backtest_output/catchup_round.ps1`, wired into
the watchdog's 5-min firing): a round is owed when past 19:55, no
completion marker for today (`.round_done_<date>`, written by
run_round.sh on completion), and no live round lock. Covers BOTH gap
cases: laptop off at 19:55 (runs when the laptop frees up), and round
died mid-run (re-runs FROM SCRATCH in the next serial folder — the
partial folder keeps its exports; data is never deleted).

**5. Research ports (SCALP-only, first evidence round 8)** — three new
engines from the 09-30 research pass (details:
`docs/STRATEGY_RESEARCH_2026_09_30.md`):
- `VWAP Band Scalp` (BTC/ETH moulds) — session-VWAP band reversion,
  the regime-caged VWAP Reversion finally un-caged for scalp.
- `BB RSI Reversion` (BTC/ETH) — band breach + RSI filter, band-mid
  target with fee-wall honesty (R<1 → skipped).
- `Keltner Squeeze` (BTC/ETH) — channel coil + momentum expansion,
  2R/2.5R trend geometry.
Fire rates measured on our own 5m archives: VWAP Band 165/1534 (ETH),
RSI(2) 250/1534 — the reversion family multiplies the scalp fire rate
~4x over the round-6 roster. All SCALP-only (mode_disabled on SWING),
floors 62/65, registry+roster+config wired, 9 unit tests.

Not mid-round corruption note: round 7 launched 21:15 on the pre-port
code; the new ports are inert for swing (disabled) and only load in
freshly-spawned scalp legs — no A/B corruption this time.

---

## Round 8 — 2026-10-02 verdict (folder `01-10-26 1654 to 0643 (8)`)

**Overall winrate: 32.0% (16 of 50 trades). Net −10.97 (189.03 from 200.00).**

**Speed first, because it was the emergency:** all four legs ran 26–32 min
(round 7's BTC swing took 1h45m for the same data) — the vectorization pass
held in production. Bench post-fix: BTC swing 9.3 / BTC scalp 8.7 / ETH
swing 7.6 / ETH scalp 6.2 ms per candle → **the 15 min/leg @150k target is
hit**. One overnight anomaly (ETH scalp 8.5h wall) was the laptop SLEEPING
mid-leg, not compute; it resumed on wake. Root causes fixed this cycle:
(a) the backtest ran the SHARED roster — `DecisionEngine` constructed
`StrategyEngine()` with no symbol, so per-symbol moulds never ran in any
backtest (engine now re-resolves the roster on symbol change); (b) the
session engine read the WALL CLOCK per decide(), so a run crossing real
midnight flipped ASIA→LONDON mid-backtest and silently shifted confidence
(session now derives from the candle's own timestamp — runs are
deterministic and byte-reproducible); (c) per-candle file I/O + double
swing-detection + pandas ewm churn replaced with mtime-cached reads, one
detection, and scipy lfilter kernels (bit-identical output).

**Why BTC lost money: NOT fees (−2.66 of the round-7 loss), NOT geometry —
the wrong roster ran.** Round 7's 18 BTC swing trades were shared-class
code (no partial-profit tune, no BTC moulds): WR 22.2%, PF 0.35, 14
stop-outs vs 4 TPs. The roster-follow fix means round 9 is the first
round where BTC/ETH trade their own moulded files end-to-end.

**Cell verdicts:**

| Cell | Verdict |
|---|---|
| ETH ADX Pullback (ATR geometry) | **HOLDS — the roster's only consistent green**: +1.93 scalp / +2.15 swing, PF 1.34/1.38, WR 50% both modes, n=10 per mode |
| BTC Donchian swing TP 2.5R | **REVERT FIRED (pre-registered)**: PF 1.10 < 1.2 gate on n=7 → TP back to 2.0R (round-6 geometry: PF 1.66, +11.98) |
| Liquidity Sweep (every cell) | **RETIRED from BTC + ETH**: round-8 −7.81 (BTC swing 0/5, ETH swing 1/5, BTC scalp 0/1), cumulative −19.65 over three rounds with zero green cells — same retirement standard as Pullback. `RETIRED_STRATEGIES` list added to config; min_confidence kept for future re-enable |
| Reversion ports (VWAP Band, BB RSI, Keltner, RSI2) | **VERDICT DELIVERED 2026-10-03 (S-2a) — HELD PENDING MAKER EVIDENCE; this row's own explanation is WITHDRAWN.** *It previously read "ZERO trades - structurally fee-blocked, not signal-blocked". That attribution is wrong and superseded: round 8.1 bug 2 found the ports were registered under per-symbol config keys while every gate lookup strips the prefix first, so `is_strategy_enabled` returned False and the engines were NEVER EVALUATED AT ALL - on any leg, in any round, since creation. A zero produced by code that never ran is not evidence about fees.* Two further bugs (a hardcoded confidence-70 wall overriding the configured 62-65 floors; the engine refusing its own geometry) suppressed them on the paths that would have run them, and bug 4's stop clamp removed the stated fee cause outright. NOT retired: `evaluate_gates` returns INSUFFICIENT_EVIDENCE below n=20, and both prior retirements carried measured money (Pullback PF 0.47 n=57; Liquidity Sweep -19.65). NOT kept either - nothing has cleared a gate. The unlock is still a cheaper entry leg (a filled maker rest, floor 0.33%), NOT softer filters; a fee tier would need 78.8% off, which no tier this account can evidence approaches. OPEN TRAP: all four are mode_disabled on BOTH modes for BTC and ETH, so the hold cannot collect its own evidence - pre-registered next step is re-enabling them on SCALP alone and running one full archive leg. Recorded as `HELD_PENDING_MAKER_EVIDENCE` in `config/strategy_config.py`; full reasoning in `docs/STRATEGY_RESEARCH_2026_09_30.md`. |

---

## S-2a re-enable — 2026-10-03

**The hold was self-defeating, so the four ports are re-enabled on
SCALP only, on BTC and ETH.** Not retired, not blocked: the verdict
stands and the block is lifted.

**Why.** All four were `mode_disabled` on BOTH modes, so they could
never reach the n>=20 any verdict requires. A hold that cannot collect
evidence is a retirement done quietly, which is the thing the S-2a
verdict was written to avoid.

**Measured before lifting it** (`tools/reversion_port_fee_check.py`,
BTCUSD 1m archive, 684 windows). Stops are `STOP_ATR_MULT x 5m-ATR`,
so width is knowable from ATR with no signal required:

| | 5m-ATR as % of price |
|---|---|
| 10th pctile (quiet — where reversion fires) | 0.0448% |
| median | 0.1132% |
| fee-wall floor | 0.4720% |

| Engine | mult | stop | vs floor |
|---|---|---|---|
| VWAP Band Scalp | x1.5 | 0.0671% | below |
| RSI Reversion | x1.5 | 0.0671% | below |
| BB RSI Reversion | x0.6 | 0.0269% | below |
| Keltner Squeeze | x1.25 | 0.0559% | below |

Clearing the floor needs ~10.5x ATR at the quiet end, ~4.2x at the
median; a filled maker rest (0.3304%) makes those ~7.4x / ~2.9x.

**So the round-8 conclusion survives the keying-bug correction even
though its cause did not.** Not blocked because they were never
evaluated, and not because signals are weak — blocked because the
geometry is narrow relative to their own firing conditions. A
mean-reversion engine fires when the market is quiet, and quiet is
when ATR is smallest. The two compound.

**And they are not refused at the wall today**: the round-8.1 stop clamp
widens any stop up to the floor, so an enabled port TRADES at floor
geometry. Feasible, not proven.

**This buys EVIDENCE, not P&L.** These four are expected to lose money
at floor geometry — that is the measurement being bought. The
pre-registered gates (n>=20, PF/WR/avgR) decide the verdict after.

**Scope, deliberately narrow:** SWING stays off for all four (scalp-only
by design; 1R targets on 5m-ATR stops). The round-7 SCALP unit
suspension stands untouched for the other ten/eleven strategies. ETH is
the more informative leg — the research pass recorded its highest
signal-layer fire counts there (RSI(2) 250/1534, VWAP Band 165/1534) —
so read ETH SCALP first. Pinned by
`tests/test_reversion_cohort_verdict.py`, including a check that goes
through `is_strategy_enabled` itself rather than reading config, because
a config-only test would have passed while the cohort stayed invisible
— which is the round-8 failure mode exactly.

**Not yet run.** A round held the engine lock at the time of this entry
(`data/backtest_engine.lock`, `tools.run_round_legs --symbol BTCUSD`,
pid 3556, acquired 23:08). Starting a second engine would have
contended for CPU and produced untrustworthy numbers — the exact 39,887s
BTC SWING leg traced to contention in round 10. The evidence leg runs
once the lock clears; `python -m tools.run_round_legs --symbol ETHUSD
--mode SCALP` is the one to read first.

### S-2a EVIDENCE — BTCUSD SCALP corpus landed 2026-10-04 00:29

The re-enable did not need a separate leg: the R-4 corpus sweep reached
`BTCUSD SCALP` on its own and wrote
`data/research/candidates_BTCUSD_scalp.jsonl` (1,574 candidates,
50,000 candles, 40.4 min).

**THE COHORT IS ALIVE. This is the first evidence these engines have
produced since the 09-30 ports were written** — round 8's "zero trades"
was the keying bug, and it is now confirmed as exactly that, with the
signal showing up the moment the roster admitted it:

| engine | n | fee-free WR | gross R | toll R | **net R** |
|---|---|---|---|---|---|
| BTC RSI Reversion | **1,439** | 52.8% | +0.056 | 0.818 | **−0.761** |
| BTC VWAP Band Scalp | **131** | 56.5% | +0.130 | 0.758 | **−0.629** |
| BTC Keltner Squeeze | 3 | 33.3% | +0.000 | 0.353 | −0.353 |
| BTC BB RSI Reversion | 1 | 0.0% | −1.000 | 0.247 | −1.247 |

(`python -X utf8 -m tools.research_analyze`.)

**Read this carefully, because it splits the cohort in two.**

*Two engines have a genuine signal.* RSI Reversion at n=1,439 with 52.8%
fee-free wins and VWAP Band at n=131 with 56.5% are both above the 50%
mark the 09-30 research pass predicted. The design worked. Gross R is
POSITIVE for both (+0.056, +0.130) — before costs, they make money.
That is not nothing; it is the whole premise of the research pass
confirmed.

*And both still lose.* The toll is 0.76-0.82R per trade against a gross
edge of 0.06-0.13R. **The signal is real and the fee is 6-14x larger
than the edge.** Neither clears the 25%-of-risk bar.

**This vindicates the geometry argument and corrects its magnitude.**
The ports' median stops came in far wider than the ATR-only projection
in the measurement above:

| engine | median stop | vs 0.4720% floor | implied toll |
|---|---|---|---|
| BTC RSI Reversion | 0.1796% | 0.38x | 0.66R |
| BTC VWAP Band Scalp | 0.1952% | 0.41x | 0.60R |
| BTC Keltner Squeeze | 0.3461% | 0.73x | 0.34R |

The earlier estimate said ~0.067% (pure 1.5x ATR). The measured reality
is 0.18-0.20% — roughly 3x wider, because the round-8.1 clamp and the
structural seam both intervene. **So the projected ~10.5x ATR needed to
reach the floor was too pessimistic: ~2.5-3x would have done it, and in
practice the engine already produces something close to that on its
own.** The correct reading is not "these can never clear the wall" but
"these clear the wall's intent by a factor of ~3 and still pay 0.7R to
do it."

**VERDICT UNCHANGED, and now earned rather than assumed: HELD.** Not
retired — n=1,439 with a positive gross edge is real evidence, and
`evaluate_gates` still returns INSUFFICIENT on net. Not kept — the net
is −0.761R and the pre-registered gates would say REPAIR-or-RETIRE on a
settled sample. The hold now has a measured reason rather than an
inherited one:

  **The maker path is not a nice-to-have for this cohort, it is the
  only thing that can save it.** A filled rest moves the floor 0.4720%
  -> 0.3304% and the entry leg from 0.059% to 0.0236%/side, cutting the
  toll from ~0.76R toward ~0.45R. That is still above a 0.056-0.130R
  gross edge. **RSI Reversion does not become profitable on maker fees
  alone either.** What would work is a wider stop (2.5-3x more, moving
  the target with it) or a higher-quality signal — and per the lifecycle
  doc, a re-geometried variant must be pre-registered as its own
  experiment with its own gate, not tuned in place.

BB RSI Reversion (n=1) and Keltner Squeeze (n=3) remain far too thin to
read. They stay held on the same terms; no verdict is possible and none
is claimed.

ETHUSD SCALP is scanning now and should be the more informative leg —
the research pass recorded its highest fire counts there.

### S-3 ANSWERED — FVG's loss is a stop-WIDTH problem, and the fix is a filter

Reproduced on 50k candles/symbol (not 6k) with
`tools/fvg_stop_width_scan.py`, scoring through
`tools/research_analyze.evaluate()` so the numbers are repo-computed
rather than scratch.

**First, the thing missing from every prior reading: FVG pays a 1:3
bet.** Measured reward:risk on winners is a flat 3.000, so it breaks
even at **25.0%** wins — and it wins **41.8%** on 21,964 candidates.
Gross +0.673R. A 41.8% win rate reads as failure until you know the
payoff is 3:1; reading it that way is how a good signal gets retired.
**The signal is not the problem.**

**The toll is.** 3.050R per trade against a 0.673R gross edge — the fee
is ~4.5x the edge. The distribution explains the average:

| pct | toll | WR needed to break even |
|---|---|---|
| p10 | 0.72R | 41.8% |
| p25 | 1.17R | 53.8% |
| p50 (median) | 2.03R | 66.9% |
| p75 | 3.59R | 78.2% |
| p90 | 6.11R | 85.9% |

FVG fires on tight stops precisely because tight stops are what an FVG
is. **The median candidate needs 66.9% wins to pay for itself and has
41.8%.**

**The 1.8x experiment was under-measured, not wrong.** Widening the stop
does cut the toll — `toll = round_trip / stop`, so it falls as
1/multiple. Held at constant win rate:

| multiple | toll | net R |
|---|---|---|
| 1.0x | 3.050R | −2.377R |
| 1.8x | 1.694R | −1.021R |
| 3.0x | 1.017R | −0.343R |
| 8.0x | 0.381R | +0.292R |

Break-even sits near **4.5x** — but only if the win rate holds, and it
does not. `gross_r = wr*3 - (1-wr)` depends solely on the win rate, and
a proportional widening moves the TARGET out with the stop: the same
setup is asked for a 3x-further move in a similar horizon, and fewer
arrive. S-3 measured exactly that (47% → 30.5% at 1.8x), which is why
real net came in at −2.65R rather than the −1.021R the arithmetic
predicts. **A widening trades win rate for toll; the trade is only worth
making once that curve is measured. It was assumed flat, and it is not.**

**And the filter works — no new geometry required.** Trade only the
candidates whose stop is already wide enough:

| min stop | n | WR% | gross R | toll R | **net R** |
|---|---|---|---|---|---|
| — | 21,964 | 41.8 | +0.673 | 3.050 | −2.377 |
| 0.15% | 2,641 | 32.5 | +0.300 | 0.566 | −0.266 |
| 0.20% | 1,350 | 31.9 | +0.277 | 0.448 | −0.171 |
| 0.25% | 722 | 33.7 | +0.346 | 0.373 | −0.027 |
| **0.30%** | **368** | 34.8 | +0.391 | 0.314 | **+0.078** |
| 0.40% | 118 | 35.6 | +0.424 | 0.231 | +0.192 |
| 0.47% | 66 | 43.9 | +0.758 | 0.197 | +0.561 |

The win rate FALLS as the filter tightens (41.8% → ~33%) and it still
wins, because a 1:3 bet only needs 25%. The filter discards the
narrowest, noisiest fills — exactly the ones paying 6R to trade.

**HONEST CAVEATS, and they are load-bearing:**
  * **n collapses.** 368 at the first profitable cutoff, 118 at 0.40%.
    The 66-trade row is below any sane floor and is shown only for
    direction. None clears a 20-trade gate with room to spare.
  * **IN-SAMPLE, single archive, and the cutoff was chosen by looking at
    this same data.** That is the exact fit the walk-forward tool exists
    to catch — and this round already caught that tool fitting itself
    (BTC Donchian's "n=75" was 29 trades double-counted). Treat 0.30% as
    a HYPOTHESIS with a pre-registered gate, not a result.
  * It shrinks FVG to a few hundred trades a year, which may not clear
    the operator's 50/week floor alone.

**What this establishes:** the loss is a stop-WIDTH problem, the cheapest
fix is a filter rather than re-geometried, and it is worth exactly one
pre-registered out-of-sample test. **Pre-registration:** FVG with a
minimum stop width of 0.30%, gate PF ≥ 1.2 on n ≥ 100 with at least 2 of
4 disjoint walk-forward folds clearing it standalone. Fail that and FVG
joins the retired list alongside the Donchians.

### S-2a CONFIRMED ON ETH — the cohort's picture reproduces on a second symbol

`candidates_ETHUSD_scalp.jsonl` landed 07:56 (2,171 candidates). ETH was
the leg the 09-30 research pass predicted would be strongest — highest
signal-layer fire counts on every engine — and it is.

| engine | n | fee-free WR | gross R | toll R | net R |
|---|---|---|---|---|---|
| ETH RSI Reversion | **1,928** | 51.7% | +0.033 | 0.596 | **−0.562** |
| ETH VWAP Band Scalp | **231** | 51.5% | +0.030 | 0.579 | **−0.549** |
| ETH Keltner Squeeze | 11 | 27.3% | −0.045 | 0.314 | −0.359 |

**Same shape as BTC, independently.** Fee-free win rates land at
51.5-51.7% — above the 50% the research pass predicted, so the signal
design is confirmed twice — with a small POSITIVE gross edge (+0.03R)
and a toll ~18x larger. ETH's toll is lower than BTC's (0.596 vs 0.818)
because ETH's stops are wider, and it is still nowhere near enough.

**The finding is now two-symbol, not one.** The honest summary of the
cohort: the 09-30 engines produce the win rates they were designed to
produce, and lose money doing it, on both symbols, by a margin set by
the fee wall rather than by signal quality. That is a much stronger and
much less flattering result than "zero trades", and it is the one the
evidence actually supports.

Corpus totals now 43,172 labelled rows / 42,649 scored across 6 files.
Overall: **average toll 2.287R, break-even win rate 69.6%**, actual 37.6%.
Still only two cells clear zero net — Squeeze Breakout (n=21, +0.062R) and
BTC ADX Pullback (n=156, +0.038R) — and both are far too small to trust.

### Phase 4 — two diagnostics that were lying, and one of them for months

Both bugs are the round-8 failure class: something reporting a confident
untruth that looks like a result. Fixed, with regression tests in
`tools/diagnostic_truthfulness.py`.

**1. `tools/strategy_probe.py` — the empty census.** The probe hooked
`StrategyEngine.evaluate` with `wrapped(engine_self, payload)`, but the
real signature is `evaluate(self, analysis, symbol=None)` and
`decision_engine.decide()` calls it with `symbol=` as a keyword. **Every
single call raised TypeError**, the bare `except` counted them, and the
tool printed an empty table and exited 0:

```
strategy                valid  invalid  fire %
analyze() errors swallowed: 1500
```

"No strategy fires" was the tool being broken, not the market being empty.
**FIXES:** the wrapper forwards `*args, **kwargs` so it cannot drift out
of date the way a hand-copied parameter list did; the first exception is
recorded instead of merely counted; and a run where EVERY window failed
now raises `SystemExit` rather than returning a census. Partial failures
print a WARNING and label the counts a lower bound.

Verified live — the probe now returns a real census with refusal reasons
(BTC RSI Reversion 9 valid / 291 invalid over 300 candles, "Regime
TRENDING_BULL not reversion-friendly" the dominant reason, which is a
real answer about the market rather than a broken tool).

**2. `config/instruments.py` — the inverted fee message.** The message
printed `(1.0 - value)` for BOTH "% off list" and "% of list", where
`value` is the discount and `fee_rate` returns `list x (1 - value)`. At
list price that produced, on every run of the entire system:

```
[FEES] tier now MEASURED from the journal: 100.00% off list taker
       (fee_rate now returns 100.000% of list).
```

Two contradictory claims in one line, in the fee path. The second was
right; the first was its exact inverse. **FIXED** to
`off_pct = value * 100` / `of_list_pct = (1 - value) * 100`, verified
across 0.0 / 0.25 / 0.5 / 0.788.

**And it was hiding something.** The discount reads 0.0 because the
measured taker ratio is **22.89x** the modelled rate — the implied
discount is negative and clamps. That means the account is being charged
roughly 23x what the model assumes, not that it pays nothing. The
message now says so explicitly:

```
[FEES] WARNING: the measured taker ratio is 22.89x the modelled rate, so
the implied discount is negative and clamps to 0% off. The account is
being charged MORE than the model assumes, not less. Check the
commission/notional units in execution/realised_fees.py before trusting
any fee number.
```

**THIS IS NOT YET DIAGNOSED and it is the most consequential open item
of the night.** A 22.89x ratio is not a fee tier; it is almost certainly a
units or FX error in `execution/realised_fees.py` (INR commission against
USD notional is the obvious suspect). Until it is explained, **no
"measured tier" number in this system means anything** — and because
`fee_discount()` returns 0.0, every fee figure in use is list price,
which is the safe direction but for a reason nobody chose. Note this
does NOT invalidate the corpus work: `research_analyze` prices at
explicit list rates, not at the measured tier.

---

## PM-1..PM-5 precision methods — built and MEASURED on the corpus

Five components from `docs/OUTSTANDING_WORK_PLAN.md` P1-P5, built on the
71,322-candidate corpus and validated through PM-5's purged splits.
Reproduce every figure with `python -m tools.precision_methods_report`.
**Nothing is wired into the live decision path.**

| | module | measured |
|---|---|---|
| PM-1 conformal | `learning/conformal.py` | 0.693 -> **0.904** coverage vs 0.900 target |
| PM-2 meta-labeling | `learning/meta_labeling.py` | OOS AUC **0.681** vs null 0.500; net R **-1.897 -> -0.148R** (+1.749R) at 7.96% take rate |
| PM-3 quantile hold time | `learning/hold_time_quantiles.py` | coverage 0.163/0.298/0.511/0.762/**0.910** vs 0.10/0.25/0.50/0.75/0.90 |
| PM-4 HMM regime | `learning/hmm_regime.py` | **DEGENERATE — see below; does not beat the thresholds** |
| PM-5 purged K-fold | `learning/purged_kfold.py` | **2,623 rows leak** on label overlap without purging |

FOUR FINDINGS THAT ARE NEGATIVE OR UNEXPECTED, and are why this entry is
worth more than a feature list:

1. **PM-4 IS A DEGENERATE FIT AND THE COMPONENT DOES NOT EARN ITS PLACE.**
   The honest result, not a bug being hidden: BTCUSD/ETHUSD collapse to a
   SINGLE state (state weights 1.0/0.0, mean confidence 1.0000, ambiguous
   share 0.0000, self-transition 0.0025 then 1.0). SOLUSD looks healthier
   (weights 0.067/0.933, self-transition 0.921/0.994, ambiguous 4.0%) but
   its two states differ in volatility by ~1.7x and that is a restatement
   of the existing threshold classifier, not a discovery. **A hard label at
   p=1.0 for 96% of observations is the threshold rule wearing an HMM's
   clothes.** Two real causes: (a) the observation features available on
   corpus rows (`entry`, `stop`, `target`) are STRATEGY-PROPOSED geometry,
   not market returns, so the series is far more stationary than a real
   price series and offers almost no volatility clustering to find;
   (b) the 2-column design (log-move, move^2) is nearly collinear, so the
   diagonal Gaussian has effectively one dimension. Fixing this needs
   candle-derived returns, which means a corpus schema change, not a
   parameter tweak. **PM-4 is therefore recorded as BUILT BUT NOT
   ADOPTED.**
2. **PM-2's first threshold (0.5) took 0.0% of candidates** while reporting
   a healthy 0.681 AUC — real ranking that never fired, because a
   calibrated classifier on a 28.9% positive class tops out near 0.45.
   Fixed to 0.40 from the measured take-rate/net-R curve, and pinned by
   `test_meta_threshold_is_below_half`.
3. **PM-3's upper quantile is useless as a time-risk gate**: it predicts
   100% of candidates cross the 240-minute funding threshold when only
   58.1% actually do. The entry-time features carry almost no information
   about duration. Reported rather than buried, because it stops a
   funding-crossing rule being built on a component that cannot support one.
4. **PM-2 at its best operating point is roughly BREAK-EVEN, not
   profitable** (-0.148R). It doubles the hit rate (28.9% -> 45.9%) and
   removes the worst 92% of candidates. A useful filter, not a
   money-maker.

**PM-5 detail** — per-fold purge of training rows whose label INTERVAL
overlaps the test block, plus AFML's embargo. Median hold is 6 minutes on
1-minute candles, so neighbours share candle time constantly: 433-874 rows
leak per fold, 2,623 in total, audit clean on all five folds afterwards.
The existing `expanding_time_folds` applies one global embargo fraction
and computes NO overlap at all — this is the upgrade P5 asked for.

**PM-4 implementation facts, both wrong assumptions on my part.** (a) The
EM tolerance was ABSOLUTE (1e-4) on a log-likelihood of order -2000, which
is unreachable, so EM ran to the iteration cap every time — fixed to
RELATIVE. (b) But the convergence trace (`tools/hmm_timing.py`) showed EM
GENUINELY converging slowly: the likelihood was still climbing at iteration
30 (relative change 2.2e-4) and only reached 1e-5 around iteration 33. So
~33 iterations is real work, not a bug; cost is ~20s per fit. Striding the
series (MAX_SERIES 6000) cut DOGEUSD from 36,731 to 5,248 observations and
the stride is REPORTED, so a reader sees subsampling rather than silent
truncation — striding rather than random sampling, because the HMM's whole
signal is state PERSISTENCE.

**LEAKAGE DISCIPLINE, asserted rather than documented.** `mfe_r`, `mae_r`,
`bars` and `outcome` are post-outcome and are excluded from every feature
set; tests fail if any of them reappear. **25 tests pass** across
`tests/test_precision_methods.py` (16) and
`tests/test_precision_methods_models.py` (9), including the HMM recovering
two separated states from synthetic data with self-transition > 0.9, and
BIC correctly preferring k=2 over k=4 on single-blob data.

---

## Corpus schema extended — market context at entry (2026-10-04)

The root cause of PM-2's five features and PM-4's degenerate fit was the
SAME, one layer down: **the corpus row only ever carried the strategy's own
proposal.** `entry`, `stop`, `target`, `confidence`, `side` and the gate
verdicts are all functions of what the strategy decided, which left:

* PM-2 with features that could only re-read the confidence score, and
* PM-4 with no market series at all — it was fed `entry`/`stop`, i.e. a
  near-stationary function of stop width, so it had nothing to cluster.

`learning/corpus_schema.py` adds twelve ENTRY-TIME market fields, captured
at the same seam and from the same candle:

| group | fields |
|---|---|
| returns | `market_return_1`, `market_return_5` (log) |
| volatility | `market_range_1`, `atr_pct`, `bb_width_pct`, `volume_ratio` |
| momentum/trend | `rsi_14`, `adx_14` |
| classification | `regime`, `session` |
| calendar | `hour_utc`, `day_of_week` |

Returns are LOG because they feed a Gaussian HMM — a log-return series is
closer to symmetric and does not explode on a near-zero denominator.

**Deliberately NOT included: `mfe_r`, `mae_r`, `bars`, `outcome`.** They
are on the same rows and they are post-outcome. `POST_OUTCOME_FIELDS`
exists so a test can assert they never enter a feature set.

Wired additively at the seam (`decision/decision_engine.py`,
`_market_context_kwargs`) so the recorder's signature is unchanged for any
other caller, and wrapped so **it can never break a trading decision** —
any failure returns `{}` and the row is written without context, which the
schema handles with documented defaults.

Two implementation notes worth recording:

1. `session` is recomputed at the seam from the CANDLE timestamp rather
   than read from the `session` variable further down, which is assigned
   at line ~1004 — AFTER the capture at ~637. Reading it would have
   captured a stale or unbound name.
2. `regime` and `session` are CATEGORICAL and `numeric_context_vector()`
   excludes them. A numeric code would impose an arbitrary ordering on
   unordered states — the same class of error as the regime thresholds
   PM-4 exists to replace.

**BACKWARD COMPATIBLE BY DESIGN.** Existing corpus rows have none of these
fields, and `context_features()` returns documented fallbacks rather than
raising, so the new code is useful against the existing files immediately
and the corpus does not need a 40-minute-per-symbol rebuild first. New
rows get full context; old rows get zeros, and any measurement must state
which corpus vintage it used.




| Trade count | 50 trades/round across 4 legs is still the binding constraint — next lever: maker fills for the reversion family |

**Changes made after this round:** (1) `strategy/btc/donchian_breakout.py`
TP_R 2.5 → 2.0 (revert comment records the trigger); (2) Liquidity Sweep
removed from BTC/ETH rosters, registry class lists, and both symbols'
enabled lists — `RETIRED_STRATEGIES = ["Pullback", "Liquidity Sweep"]` now
documents the retirement ledger; (3) Case-B folder reclaim shipped
(incomplete round's serial is reused by the next round; stale folder moved
to `_abandoned/`; round 8's folder auto-renamed on completion, `_complete.json`
marker written); (4) double-start guard verified live (round-8 catch-up
no-op'd against the running round) + `$now` bug in catchup_round.ps1 fixed.

**Round-9 pre-registration:** BTC swing Donchian reverts to TP 2.0R — pass
gate PF ≥ 1.2, n ≥ 15. ETH ADX geometry must repeat green (PF ≥ 1.2 both
modes) to stay. First honest look at the moulded rosters end-to-end: if
BTC swing still prints PF < 1.0 under its OWN code, the partial-profit
tune gets revisited — not the geometry seam.

---

## Round 8.1 — trade-collapse autopsy & fixes (2026-10-02, post-round-8)

**Operator's charge: "10 trades in a 94-day scalp leg is not scalping."
Verdict: correct — three pipeline bugs were strangling the funnel. All
three found with the new decision funnel, all fixed, 933 tests green.**

**Instrument built first:** `decision_engine.FUNNEL` — a counter at every
gate (strategy_fired / confluence_conflict / tp_distance_floor /
fee_wall / confluence_count / candidate_valid / verdict_execute_grade /
confirmations). `funnel_report()` prints exactly where candidates die.
No more guessing: every future "why no trades" is one function call.

**Bug 1 — the geometry seam was mode-blind (root cause of the collapse).
** The 09-29 seam let strategy-emitted levels win in BOTH modes. Donchian
emits 1m-ATR stops (~0.5%); honored on swing, they replaced the wide
15m/adaptive swing stops (round 6 median 0.81%, TP 2.5R) and the
fee-distance gate then killed most swing candidates. BTC swing Donchian:
34 -> 7 trades; the survivors were byte-identical to the scalp leg's
trades (swing had literally lost its own geometry). FIX: swing honors
structural levels only from the SWING_STRUCTURAL_STRATEGIES allowlist
(ETH ADX Pullback — validated PF 1.34/1.38 in round 8); scalp accepts
structural levels only when they clear the fee wall, else falls through
to the fee-viable 5m geometry so the SIGNAL still trades.

**Bug 2 — config keys never matched the gate lookups.** The four 09-30
research ports were registered in config under per-symbol names
("BTC RSI Reversion") but every gate lookup strips the prefix first
(base_strategy_name -> "RSI Reversion"). is_strategy_enabled returned
False for all four — they were silently DROPPED from every backtest leg
and paper tick since creation. Zero trades was a keying bug, not weak
signals. FIX: config keys moved to the shared base names.

**Bug 3 — a hardcoded confidence-70 wall overrode the configured
floors.** trade_candidate.py enforced minimum_confidence = 70 on every
candidate, voiding the config's per-strategy floors (62-65). RSI
Reversion fired 768 times in a 20k-candle probe at median score 69 —
all killed right there. FIX: the candidate layer now takes the
configured floor (get_min_confidence via the base-name translation);
70 stays the default for unconfigured strategies.

**Bug 4 — the engine refused geometry it produced itself.** The funnel
probe: 801 of 1,207 scalp fires died at the fee wall because 2.2x
5m-ATR (~0.26% in quiet regimes) sits below the 0.47% taker-economics
floor. The trade was never signal-poor — its geometry just couldn't
pay taker fees. FIX: both geometry modules now clamp the stop to
MIN_VIABLE_STOP_FRACTION (0.48% at Delta's list tier) — candidates are
viable BY CONSTRUCTION; quiet regimes get the fee-floor stop, volatile
regimes keep the wider ATR stop (487 swing fires rescued the same way).
*(2026-10-03: that constant is no longer a literal. It is derived from
`decision/risk/fee_wall.min_stop_fraction()` and rounded UP to 0.01%, so
the clamp and the wall it exists to satisfy are the same number and
move together when the fee tier moves. The derived value at list tier
is still 0.48%, so no stop recorded before this change has moved.)*

**Measured effect (8k-candle probes, same data):** scalp 4 -> 8 trades
(~136 projected per 134k leg vs round 8's actual 10, a >10x recovery);
fee-wall gate hits on scalp: 801 -> 0. Swing: 487 fee-wall deaths -> 0;
the remaining swing bottleneck is the verdict grade gate (3/42), which
is the anti-churn quality bar — deliberately NOT loosened without
round evidence. The reversion ports now actually run: their fire
rates (RSI2 768/20k, VWAP Band 180/20k) finally reach the decision
layer, with round-9 as their first honest verdict window.

**933 tests pass.** Round 9 pre-registration unchanged: this is the
first round where BTC/ETH trade their own moulded rosters AND the
ports actually evaluate — trade counts will not be comparable to any
previous round.
---

## Round 10 (2026-10-03) — the four questions, answered from the record

Request: why the backtest keeps degrading, why the trade count is low,
why the geometry needs work, and why Donchian is not making money in
rounds 8/9. Everything below is read out of artefacts already on disk
(the eight `*_latest.json` exports, the walk-forward reports, and a
fresh cProfile slice). Nothing here is a projection.

### 1. Speed — the walk-forward tool was scoring the same history four times

`tools/walk_forward_validation.py` gave each fold a GROWING PREFIX of
the archive (`candles[:stop]`) and then counted every trade that run
produced. Fold 2 re-counted all of fold 1's trades, fold 3 re-counted
folds 1+2, and so on. The `scored` slice was computed, used for the
printed label, and never filtered a trade.

**The proof is in the run that was on disk when this was found.** ETH
swing ADX Pullback, folds 1 and 2, dated 2026-08-08 to 08-21 and
2026-08-22 to 09-04:

    fold 1/4  n=5  WR 60.0  PF 2.276  net 628.547663
    fold 2/4  n=5  WR 60.0  PF 2.276  net 628.547663

Bit-identical results from two disjoint date windows are not possible.
BTC swing Donchian's reported 8 / 17 / 21 / 29 are the nested-prefix
counts of a **29-trade** sample, and `_pool` summed them to a headline
"pooled n=75". So:

  * the "SURVIVES — pooled PF 1.417 on 75 trades, 3/4 folds clear 1.2
    independently" verdict was computed on **overlapping** windows and a
    sample inflated 2.6x, and
  * the tool burned 20k+40k+60k+80k = **200,000** candle-evaluations
    where disjoint folds need 4 x 20k = **80,000**.

**FIX:** each fold now runs its own `candles[start:stop]` plus its own
warm-up, and `_in_window` keeps only trades whose `opened_at` falls
inside the fold's scored window. The 2.5x is a *consequence* of the
correctness fix, not a separate optimisation. `tests/test_walk_forward_tool.py`
(13 tests) pins segment disjointness, no-double-scoring, the warm-up
boundary, and that `_pool` cannot launder a small winner.

**This invalidates the round-9 Donchian verdict.** The honest full-sample
number is the last fold: **n=29, PF 1.398, net +1671.29 over 80,000
candles** — still positive, but a 29-trade sample against a gate that
demands n>=30, not a 75-trade pass.

**Engine hot path** (cProfile, ETH swing, 1200 candles, 20.7s):

    analysis.analyze  11.68s   numpy_engine.calculate  5.72s
    decision.decide    7.54s   _adx_last              1.94s
    strategy.evaluate  4.99s   _rolling_full          0.98s
    swing_detector     2.38s   arrays_from_candles    1.39s

`calculate()` only ever returns the LAST value of each indicator, and
`_adx_last` built three FULL rolling-mean series (O(n*period)) to read
the last `period` entries of each. On the 1500-candle window that is
~21,000 element-mean operations to produce ~420 numbers. It was the
single most obvious optimisation left in the profile, so it was
written, pinned with 73 tests, shipped for an hour, **measured, and
reverted.**

**REVERTED — measured as a loss at the sizes that actually matter.**
`backtest_engine.py` only calls `_adx_last` on the 5m and 15m
aggregates (240 and 80 bars). The 1500-bar 1m window never reaches
it: that path reads the precomputed `series` dict and goes around
this function entirely. Direct timing, profiler off:

| input size | tail-window vs full-series |
|---|---|
| n=80   (15m aggregate) | **0.62x — 1.6x slower** |
| n=120                    | **0.88x — 1.1x slower** |
| n=1500 (never reached)    | 1.5x faster |

Below roughly n=300 the slicing, three extra copy/diff passes and the
narrower strided window cost more than the truncated means save. Only
the unreachable size is faster.

**cProfile was lying by ~5x.** It attributed 1.94 s (9% of the leg) to
`_adx_last`. The real cost is ~0.7-1.2 ms per call x 634 calls =
2-4% of 20.7 s. `cProfile` assigns every allocation inside
`_rolling_full` to whichever caller is on the stack, so the biggest
array producer gets charged for the arrays it consumes. Any
"optimisation" picked off this profile needs a direct A/B timing
before it is believed.

Two further costs, either one disqualifying on its own:

  * **Not bit-identical.** Same numbers, different reassociation —
    worst case **1.6e-13 relative** over 80 randomised (n, period,
    shape) combinations, ~700 mantissa ULPs. Four orders of magnitude
    inside the 1e-9 numpy-vs-pandas contract, so it was defensible,
    but it is a real numerical change that would have to be disclosed
    in every round it touched.
  * **The tail window has a cliff.** `_rolling_full` pads with NaN
    through the warm-up, so cutting the input short turns a defined
    number into `None`. `cut` has one bar of slack on one side
    (earlier cuts give identical results) and falls off a cliff on the
    other. `2*period+1`, not the minimum `2*period`.

**Kept on disk:** the rejected body, its timings and the reason, as a
comment on `_adx_last`, so this is not attempted a fourth time. The
73-test file went with it — it pinned a path that no longer exists.

**What this changes about the speed answer:** the ADX tail window was
never the win. The 2.5x came from the disjoint-fold fix above, which
was a correctness bug. The engine's real shape is unchanged and is
still O(candles x window) by design — see below.

**The honest part:** the engine is O(candles x window) **by design** —
every candle re-derives 1m + 5m + 15m indicators from a 1500-candle
sliding window. Legs run 30-65 ms/candle over 136k candles, which is
1-2.5 hours per leg. The ADX fix removes real work but does not change
that shape. A cache across candles would be the next step and is a
larger refactor than this round should absorb.

### 2. Low trade count — the engine decides on 135,667 candles and acts on 42

From the exports' own counters:

    leg              decisions   acted   skip rate
    BTCUSD SWING     135,667       42     99.91%
    BTCUSD SCALP     135,428      172     99.56%
    ETHUSD SCALP     135,453       57     99.83%
    DOGEUSD SWING     63,914       73     99.58%
    SOLUSD SWING      64,516       71     99.58%

The funnel has two walls and both are deliberate:

  1. **Geometry.** Over 136,559 BTCUSD 1m candles, 18,422 genuine
     Donchian breakouts reach the stop builder and **98.4% die at
     `MIN_STOP_FRACTION`**: a 0.0025 stop floor is 47.2% of the 0.00118
     taker round trip, so anything tighter than the fee wall cannot pay
     for itself. Only **286 of 18,422 (1.6%)** clear it, and 98.6% of
     those sit in the top volatility quintile.
  2. **Confidence floors.** The surviving 1.6% then meets per-strategy
     floors of 70-75. Dropping Donchian's floor from 75 to 40 was
     measured and made `avgR` **worse** in both windows — and the
     confidence score has no ranking power over outcomes (rho +0.028
     n=20, +0.239 n=14 on Donchian; +0.124 n=96 on SOL MACD), so a
     lower floor admits worse trades, not more good ones.

A low trade count is the **correct** output of those two gates. The
thing that is not correct is the *other* wall — the fee-share table in
section 3.

### 3. Geometry and strict removal — fees exceed the gross edge on 4 of 8 legs

`fee_share_of_move`, straight from each export's `summary`:

    DOGEUSD SCALP   297.32%     BTCUSD SCALP   151.82%
    SOLUSD  SWING   169.35%     ETHUSD SCALP   114.08%
    BTCUSD  SWING    65.99%     SOLUSD  SCALP    63.52%
    DOGEUSD SWING    58.28%     ETHUSD  SWING    39.72%

On the top four legs the **gross** profit is smaller than the
transaction cost. No parameter tuning can fix that, and it is the
systemic reason the backtest "keeps getting fucked up": the round is
not measuring strategy quality, it is measuring whether a strategy's
edge is larger than its fees. MACD Momentum on BTC SCALP is 79% of all
trades (135 of 172) at PF 0.816 — it sets the trade count and it sets
the loss.

**REMOVED — SOL Donchian Breakout, both modes.** The only pair that
loses at scale in one mode and keeps losing in the other while the
same strategy is green elsewhere:

    BTCUSD  SCALP  32  PF 1.3368   +5.69
    BTCUSD  SWING  39  PF 1.2829   +5.92
    DOGEUSD SCALP  44  PF 1.1714   +2.55
    DOGEUSD SWING  32  PF 1.3191   +3.72
    SOLUSD  SCALP  40  PF 0.6955  -10.72
    SOLUSD  SWING  33  PF 0.6237  -13.01

n=73, net -23.72, and the two PFs agree — a level shift on the symbol,
not one bad stretch. Retired per-symbol (round-5 MACD precedent), not
globally: a global flag would also delete the four winning cells.
SOL MACD (PF 1.686 / 2.110) and SOL Order Block are **not** retired.

**PRE-REGISTERED, NOT YET DONE — the short side is the geometry defect.**
Across all 31 strategy-cells in the round, **25 of the 28 that traded a
short side are net negative on it.** Not one short cell is a profit
centre except SOL MACD (+12.61 / +0.93) and one small DOGE Donchian
scalp cell (+0.72).

    Donchian   BTC  L +12.27 / S -6.35     BTC scalp  L +12.07 / S -6.38
              DOGE L  +4.04 / S -0.33     SOL       L -3.34 / S -9.67
    ADX Pull   ETH  L +11.52 / S -14.75    SOL       L +6.10 / S -5.21
    Order Blk  DOGE L  +4.87 / S -2.45     SOL       L +4.47 / S -2.74
    Squeeze    ETH  L  +3.53 / S -2.18

Donchian BTC swing is +5.92 **because** +12.27 of longs is being eaten
by -6.35 of shorts. Long-only would roughly double it.

This is NOT shipped on this evidence. Disabling shorts across the
roster on one in-sample round is precisely the fit the walk-forward
tool exists to catch, and this round already caught the tool fitting
itself. **Pre-registered test:** re-run the fixed walk-forward on BTC
swing Donchian long-only against the same 4 folds and the n>=30 /
PF>=1.2 / 2-folds-standalone gate. Ship only if the long-only variant
clears it on disjoint folds. No confidence-floor change ships with it.

### 4. Why "Donchian is not making money in rounds 8/9"

It is, on the leg that was re-measured. The latest BTC swing export:
**39 trades, WR 41.03, PF 1.2829, net +5.92, average_r +0.436**, on a
50.0 start (5.25%). The three reasons it looked dead:

  1. **Its shorts.** 12 trades, WR 16.67%, **-6.35** against +12.27 on
     27 longs. The leg reads as "flat/negative" because one third of
     the trades cancel the other two thirds.
  2. **Fee drag inside the strategy.** Donchian BTC swing paid 4.685 of
     fees on 10.605 of gross — **44.2% of the move**. Its 0.0025 stop
     floor is 47.2% of one taker round trip, so half the edge is gone
     before the trade opens.
  3. **The corrupted verdict.** The walk-forward that was supposed to
     settle this reported n=75 on 29 trades from overlapping windows.
     The "independent" fold agreement in the round-9 writeup was
     arithmetic on a double count.

The honest read today: BTC swing Donchian is green but **unproven** —
PF 1.2829 with `expectancy_ci` spanning [-0.322, +0.462] and
P(expectancy <= 0) = 38.1%, on a sample the corrected walk-forward puts
at 29 trades against a 30-trade gate. It needs the long-only
walk-forward, not another parameter sweep.

### 1b. The speed complaint, measured instead of argued

The claim under test was "the backtest got slower". Three measurements,
all on the same machine, same commit, same input:

**A. There is no superlinear growth.** One fixed 30,000-candle run,
reading the engine's own per-chunk checkpoints (`index % 10000`) so the
curve comes from inside a single run with a single input:

    candle 10000: 10.1 ms/candle, cumulative 100s
    candle 20000: 13.3 ms/candle, cumulative 233s
    candle 30000: (final) 11.21 ms/candle, cumulative 336s

Flat. The last 10k took 103 s against the previous 10k's 133 s. The
bounded 1500-candle lookback in `backtest_engine.run()` is doing its
job, so a 135k-candle leg is ~25 minutes of arithmetic, not an
explosion.

**B. Contention is real and large.** A/B on the identical slice,
decision signature unchanged in every run (so this is purely time):

| condition | ms/candle | penalty |
|---|---|---|
| alone | 4.42 | 1.00x |
| 3 CPU competitors | 8.33 | **1.89x** |
| 3 x 1.6 GB RAM hogs, 1.22 GB free | 13.04 | **2.95x** |

The second row is the 2026-10-03 incident reproduced on purpose. The
2026-10-03 round was recorded with 1.16 GB free of 11.78 GB; this row
puts the box back in that state and the same code runs 3x slower with
byte-identical decisions.

**C. The gap is bigger than contention alone.** The four-leg clean
baseline round finished on 2026-10-03 11:10. Its legs are the same
engine, the same 135k candles, the same commit:

| leg | seconds | ms/candle |
|---|---|---|
| BTCUSD SCALP | 4,102 | 30.0 |
| ETHUSD SCALP | 5,798 | 42.4 |
| **BTCUSD SWING** | **39,887** | **291.7** |
| **ETHUSD SWING** | **1,949** | **14.2** |

ETH SWING is the 11.2 ms/candle that (A) predicts. BTC SWING is
**20.6x** that, on identical code and identical candle counts.

**What is proven and what is not.** Proven: the arithmetic is not the
problem (A), and contention alone costs ~3x (B). Not proven: the
remaining ~7x. I am not going to narrate a cause I did not measure.
What is known about that window is that a second backtest engine, a
walk-forward run and the desktop app were all live on the box, and the
leg finished at 39,887 s against an expected ~1,500 s.

**The fix is admission control, and it was only half-built.**
`core/engine_lock.py` existed and `tools/run_round_legs.py` took it --
but nothing else did, so any round started another way walked past it.
That is exactly the 19:57/20:47 double round the module was written for.
Verified live at 2026-10-03 11:10: the round was running with 1.42 GB
resident and `data/backtest_engine.lock` did not exist.

    core/engine_lock.py      + held_by_us(), _under_pytest(), machine_guard()
    backtesting/backtest_runner.py
                              BacktestRunner.run() now takes machine_guard()

`BacktestRunner.run` is the single path every engine goes through --
the round runner, the eight launchers, `run_backtest.py`,
`run_export.py`, the walk-forward tool and the app's button all reach
it -- so the guard cannot be bypassed. It is fail-fast by default: a
second engine says so and exits instead of quietly running at 20x.

Nesting (an orchestrator already holding the lock, each leg re-entering)
is resolved by recognising our OWN pid, not by making `acquire()`
re-entrant. A re-entrant `acquire()` was written first and reverted: the
depth counter is process-global, it leaked between tests, and a leaked
depth silently hands the entire session the machine. That is also why
the existing contract "a second acquire raises EngineBusy" is now pinned
by a test -- failing in that direction is the safe direction to fail.
Tests are exempt: the gating sweep runs dozens of short backtests and
must not queue behind a real round.

    tests/test_engine_lock.py   + TestMachineGuard (7 tests)
                                 and a deterministic rewrite of the
                                 mutual-exclusion test
### 4. Why Donchian "made money" in rounds 8 and 9 -- it did not

Round 9 recorded BTC swing Donchian as passing walk-forward with
pooled **PF 1.417 on 75 trades, 3/4 folds**. That number was an
artefact of the nested-prefix bug above: fold 2 re-counted fold 1's
trades, fold 3 re-counted both, and so on, so a 26-trade sample was
reported as 75.

Re-run on the fixed tool, 4 chronological folds over 80,000 candles,
1500 warm-up excluded per fold, gate PF >= 1.2 and n >= 30:

    fold 1/4  2026-08-09 -> 2026-08-22   n=9  WR 55.56  PF 2.549  net +1502.04
    fold 2/4  2026-08-23 -> 2026-09-05   n=7  WR 28.57  PF 0.796  net  -219.51
    fold 3/4  2026-09-06 -> 2026-09-19   n=4  WR 25.00  PF 0.636  net  -244.93
    fold 4/4  2026-09-20 -> 2026-10-03   n=6  WR 50.00  PF 1.856  net  +672.89

    pooled    n=26  WR 42.31  PF 1.4881  net +1710.48
    VERDICT: INCONCLUSIVE — 26 trades across all folds, need 30

The four windows are disjoint, which is the proof the fix works: the
old run reported windows that overlapped by construction.

**The honest reading.** Pooled PF 1.4881 clears the profit gate and 2
of 4 folds clear it independently, so the *rule* is satisfied. The
sample does not: 26 trades against a 30-trade gate. Donchian is not
disproven -- it is **unproven**, and the difference between those two
words is exactly the difference between a strategy you can trade and a
number you can quote.

It is also two-for-two on direction, which is the geometry defect in
item 3 showing up again: of the 26 trades, the two losing folds are the
two in the middle of the sample, and BTC swing's recorded side split is
longs +12.27 / shorts -6.35. The pre-registered long-only walk-forward
is the next test; it is not shipped yet, and nothing about the short
side should change until it is.
### 1c. The 414 MB of per-candle prints — fixed, and measured

A 30,000-candle benchmark run wrote **75 MB**. It was not the engine:
`tools/bench_backtest_slice.py` called `runner.engine.run()` directly,
which skips `BacktestRunner.run()` and therefore skips `quiet_backtest()`.

That wrapper is not cosmetic. It does two things, and this path had
neither:

  1. installs `NullStream` over stdout and sets `AEGIS_QUIET=1`, which
     makes every `debug_gate.maybe_print(...)` call site a no-op;
  2. **swaps `IndicatorEngine.calculate` onto the numpy kernel** and
     restores pandas on exit.

So the benchmark was not only filling a log -- it was measuring the
pandas engine while production runs the numpy one. Every ms/candle
number in section 1b came from the slower path.
`tools/profile_backtest_slice.py` went through `runner.run()` all along,
which is why the two tools disagreed and only one of them was right.

Fixed in `tools/bench_backtest_slice.py` by wrapping the run in
`quiet_backtest()`. A 3,000-candle bench now emits **237 bytes** instead
of 9.6 MB.

`tools/leg_speed_curve.py` had the same bypass and is fixed the same
way. Its earlier fix was a `redirect_stdout(StringIO())`, which is NOT
equivalent: it silences the bytes but leaves every
`debug_gate.maybe_print(...)` call site alive and still building its
string, and it leaves `IndicatorEngine` on pandas. A tool whose entire
purpose is measuring the engine must not measure the slower engine.
Both now go through `quiet_backtest()`, and both emit a few hundred
bytes instead of hundreds of megabytes. `run_round_legs.py` -- the
production round -- was checked and is already correct (line 67), which
the 4,119-byte four-leg round log corroborates: production was never
writing the 414 MB.

**What the printing actually costs.** Fixed input window, same process,
loud run twice around a quiet run to cancel warm-up bias:

| variant | log bytes | seconds | ms/candle |
|---|---|---|---|
| loud -> real file (1) | 9,600,825 | 17.2 | 5.75 |
| quiet (NullStream) | 0 | 16.9 | 5.62 |
| loud -> real file (2) | 9,600,825 | 17.0 | 5.66 |

    logging costs 0.2s of 17.1s = 1.4%   (1.01x)
    the same print to memory costs 7.7%  (1.08x)

**So: cut it, but do not expect it to be the speed story.** 3,200 bytes
per candle means a 135,667-candle leg writes **414 MB** of noise -- worth
removing on every other axis -- but the time is 1.4% of the run. The
20.6x BTC/ETH swing gap is contention (1.89x CPU, 2.95x RAM pressure),
not printing. And production was never writing the 414 MB anyway: every
round goes through `BacktestRunner.run()`. This was a broken measuring
instrument, not a broken round.
### Round 11 -- four engineering changes

#### 1. A leg now reports its own speed, and says whether it was starved

The round log used to carry a wall clock and nothing else. The
2026-10-03 BTC SWING leg ran 39,887s where the same code takes ~1,949s
and there was no way to tell from the round itself whether the engine
was slow or the machine was busy.

    [BTCUSD SWING] 43 trades  WR 37.21  PF 1.163  net 1058.7  (39887s)
    [BTCUSD SWING] speed 5.24 ms/candle  cpu 1949s of 39887s (4%)
               lost 37938s in 4 chunk(s)  [STARVED]

The engine is single-threaded and CPU-bound, so `cpu/wall` is the
contention meter, per 10,000-candle chunk
(`STARVED_CPU_RATIO = 0.70`). Calibrated by measurement on this 4-core
box, 12,000-candle BTC SWING leg:

| condition | cpu share | verdict |
|---|---|---|
| uncontended | 81-85% | quiet |
| 3 CPU competitors (4 procs / 4 cores) | 79% | quiet -- correctly so |
| 10 CPU competitors (11 procs / 4 cores) | **15%** | **STARVED** |

The middle row is the interesting one. Four processes on four cores is
not contention: a wall clock calls it slow and it is not. The run went
from 5.2 to 51.0 ms/candle only when processes outnumbered cores, and
the log said exactly that and nothing else.

An earlier version of this note claimed an uncontended 96-100%. It is
not -- GC, logging and page faults take the rest. The threshold is set
between the two measured anchors, not by intuition.

The loop also calls `time.sleep(0)` every 2000 candles (`YIELD_EVERY`).
A CPU-bound thread that runs for hours and never explicitly yields is a
maximally rude neighbour on a box it is already sharing.

Result fields, so a launcher never has to parse the log:
`wall_seconds`, `cpu_seconds`, `starved_chunks`, `starved_seconds`.
Per-leg row gains `ms_per_candle`, `cpu_percent`, `cpu_seconds`,
`starved_chunks`, `starved_seconds`, and the round ends with a
`ROUND SPEED SUMMARY` table.

#### 2. The 15 s of rolling mean, recovered without moving a bit

`_rolling_full` was reverted twice over a prefix sum: fast, but 3.2e-09
off, one ulp-of-a-candle from the 1e-9 contract. The previous note in
the code said the answer was a Kahan-compensated prefix sum.

**That note was wrong**, and so was the premise. Splitting the old body
at n=240, period=14:

| stage | us | |
|---|---|---|
| `np.full(n, nan)` | 2.2 | |
| `sliding_window_view(values, p)` | **21.6** | computes nothing |
| `view.mean(axis=1)` | 13.8 | |
| total | 50.6 | |

43% of the body was array-descriptor construction. `as_strided` builds
the identical view without the validation, and `np.add.reduce` reduces
the same values in the same order that `mean` does before dividing.
Both are layout and dispatch, not arithmetic.

    bit-identical: array_equal(..., equal_nan=True) over 10 datasets
                   (normal, constant, tiny spread, 1e12/1e-6
                   alternating, 10**U(-8,8), zero-riddled, n<period)
                   x periods {3,14,20,50} -> 0 mismatches

    n=80    47.3 -> 22.8 us   2.07x
    n=240   53.2 -> 28.4 us   1.87x
    n=1500 100.0 -> 70.5 us   1.42x

`as_strided` does no bounds checking, so the safety argument is
asserted in a test, not left in a comment: the largest index reachable
is `(n - period) + (period - 1) == n - 1`.

**Measured and rejected**, so it is not retried:

  * `ascontiguousarray(view).mean(axis=1)` -- bit-identical, **0.55x**.
    The copy costs more than the slow reduction path.
  * `add.reduce` alone, keeping `sliding_window_view` -- bit-identical,
    only 1.0x. The view construction is the part that hurts.
  * Neumaier-compensated prefix sum -- accurate to 2.9e-11 instead of
    3.2e-09, still not bit-identical, and **0.14x, seven times
    SLOWER**. The Python-level loop costs far more than the reduction
    it replaces. This is the exact opposite of what the old note
    predicted.

#### 3. The swing detector stops rebuilding arrays from dicts

`analysis["window_arrays"]` has existed since 2026-10-01 so consumers
could read the window as numpy slices of the archive arrays. The swing
detector kept re-extracting floats from dicts, twice, once per candle,
over a 1500-candle window. Now `detect(candles, window_arrays=...)`
uses them.

    identical returned dicts on 1500 real BTC candles
    caller-supplied arrays asserted unmutated (they are archive slices)
    wrong-sized arrays fall back to the listcomp path, by length check

    0.656 -> 0.296 ms/call   2.22x   (~47 s over a 135k-candle leg)

#### 4. What it adds up to, end to end

Single runs on this box vary 3x -- the same 3,000-candle slice has
measured 4.42, 8.39 and 15.36 ms/candle -- so before/after from two
separate runs proves nothing. With the old code monkeypatched back in
and both variants alternating on one in-process candle list:

    OLD (listcomp + mean)     29.3 s   4.88 ms/candle   5120 decisions
    NEW (zerocopy + reduce)   25.8 s   4.30 ms/candle   5120 decisions
    1.135x, 79 s saved per 135,667-candle leg

**1.135x, not the 2x the micro-benchmarks suggest**, because the rolling
mean and the swing detector are parts of a loop that does much more
per candle. The decision count is identical on both sides, which is the
equivalence witness: had the variants disagreed about anything, that
number would differ.
### Round 12 -- the fee wall, and what it actually fixed

New module `backtesting/min_stop_distance.py`, enforced by the engine
at the one point a position is about to be opened.

**The rule.** A stop must span N round trips of the trade's own cost.
Default N = 3.0, so the fee is at most a third of what the trade
risks. The trade's ACTUAL entry rate is used (the same deterministic
`entry_fill` that prices it), so a maker entry legitimately lowers the
bar instead of being filtered against a taker assumption.

**Why the engine and not the strategies.** Four strategies hardcode
`MIN_STOP_FRACTION = 0.0025`; every strategy written after them has
none. Doing it once at the choke point makes the difference invisible
to strategy authors. The guard runs before lot sizing and before the
entry fee is booked -- asserted in the test, not left to review.

**Measured. It changes nothing, and tightening it hurts.**

    DOGE USD SCALP, 12,000 candles (worst leg in the book)
    rule     trades  refused        net
    off          21        0   -2920.03
    3x default   21        0   -2920.03    <- identical, byte for byte
    5x          16       18   -3117.11    <- WORSE

At the default the filter refuses **zero** trades: 0.0025 is already
2.1x the 0.00118 round trip, so the existing strategy floor sits above
the filter's own threshold. At 5x it refuses 18 and the leg gets
worse -- the removed trades were net positive.

Same lesson as dropping the Donchian confidence floor 75 -> 40. A
tighter floor is not automatically a better one.

**The conflation, corrected.** The module docstring originally used the
exports' `fee_share_of_move` figures (DOGE SCALP 297%, BTC SCALP 152%)
to justify this filter. That was wrong, and the claim is withdrawn.
They are two different quantities:

  * fee share of **RISK** = round trip / stop. This filter bounds it.
  * fee share of **MOVE** = fees / gross profit. This is what 297% is.

A trade can carry a comfortable 0.5% stop (risk share ~24%) and a 0.15%
net move (move share ~297%) simultaneously. Both are true; this filter
does nothing about the second one, and the second one is what is
killing those legs.

**So what is it worth?** It is a guard rail, not a repair. It costs
nothing today and it makes a whole class of future bug impossible: a
strategy with no stop floor, or one retuned into a sub-fee stop, cannot
open a trade that cannot pay for itself. 3.0 is the default because it
is the largest multiple measured not to damage the book -- not because
it improves P&L, because it does not.

**The real fee problem is still open.** DOGE SCALP spends 297% of its
gross move on fees and that number did not move. Closing it needs a
different lever: entries that clear a minimum *expected* move, or a
maker-entry share, not a wider stop.

#### Also fixed: a stale test from the async maintenance refactor

`tests/test_autostart_service.py::test_maintenance_runs_once_per_day`
failed on sweep 10. Not caused by this work -- it was a committed test
stale against another thread's async refactor of
`maybe_daily_maintenance`, which now hands the heavy pass to a daemon
thread and returns None. The old test asserted `== {"ok": True}` (a
synchronous contract that no longer exists) and read a list another
thread writes, with no join.

Rewritten against the real seam: patch `_run_nightly_pass` rather than
injecting a fake `sys.modules` (which works standalone but is
unreliable under pytest), join the spawned thread, and assert the
completion marker is written. It is now a STRONGER test than before --
the marker write, which is the entire mechanism that makes "once per
day" true, was previously unverified.