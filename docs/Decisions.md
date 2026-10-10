# AEGIS Decision Log

## 2026-10-10 — Managed exits refused on XRP; entry guard repaired; Donchian measured in

1. **Keep `AEGIS_EXIT_MODEL=binary`; do not enable venue-side trailing on
   XRP.** Measured on both legs (30d/1m, 43,201 candles): SWING PF 2.1261 ->
   0.2384, fee share of move 15.96% -> 117.48%, max DD 13.08 -> 18.57,
   expectancy +1.57 -> -0.40 (95% CI -0.60..-0.19, P(<=0)=0.9999); SCALP PF
   1.051 -> 0.2301, fee share 81.18% -> 162.31%. Two managed parameter sets
   (defaults and 3.0xATR/1.5R/single-target) now both lose to SL/TP, so the
   result is attributed to the exit model, not to one bad parameter row.
   The live tick-level trailing stop (`decision/risk/adaptive_trailing.py`)
   is a different mechanism and is NOT indicted by this A/B - it has no
   venue-side counterpart and no measurement yet.
2. **The safety buffer has one owner.** `liquidation.SAFETY_BUFFER` (1.5) is
   now imported by `adaptive_trailing` (`LIQUIDATION_BUFFER = SAFETY_BUFFER`)
   instead of restated. Two equal literals are equal until someone edits
   one; an entry veto and a trailing guard that disagree about "inside
   liquidation" mean the venue decides which one was right.
3. **The entry-side liquidation veto is repaired and wired.** The old block
   read `candidate.get("leverage")` in a function with no `candidate`, and
   the `NameError` was swallowed by its own except clause - it never vetoed
   anything. The engine now passes the one leverage it computed
   (`DynamicLeverage`), the projection's leverage/required_leverage is the
   fallback, and `liquidation_veto`/`liquidation_leverage` are stamped into
   the candidate. Unleveraged paths are byte-identical, as before.
4. **XRP Donchian Breakout enters the roster with a measured channel (34)
   and the risk layer's wall (0.472%) as its gate.** Measured with
   `tools/donchian_range_scan --channels 20,34,55,89 --fee-wall 0.00472`:
   5,146 breakouts, 63 survive the wall (1.2%); judged against the
   strategy's shared 0.25% default, 563 of 4,351 survive (12.9%). The 10x
   gap is why the XRP class adopts the wall - the strategy and the risk
   layer should not disagree about which breakouts are worth firing. It is
   enabled so the engine legs can produce a verdict; the pre-registered
   gate retires it if they do not.
5. **Evidence is automated:** `AEGIS_XRPSweep` (DAILY 02:00) re-runs both
   XRP legs under the engine lock and persists a dated comparison against
   the previous sweep and the binary baseline. A change that costs fee
   share or drawdown is now visible the next morning without anyone
   remembering to look.
6. **Scheduled tasks must be created from XML with
   `DisallowStartIfOnBatteries=false`.** `schtasks /Create` defaults it to
   true, and a laptop on battery then queues the task forever with a
   plausible-looking "Ready"/"Queued" state and no output. Discovered the
   hard way on 2026-10-10 (first tuned-leg task never ran).

## 2026-10-10 — Real-money mandate restated; XRP trailing/exit ownership

1. **Mandate (operator, explicit):** everything in this workstream is for
   REAL money. XRP-only until the principal is collected, scalp+swing
   only, balance/liquidation-aware trailing SL+TP, $4 principal by
   2026-10-10 with the app target at $20. Recorded so no future session
   reads the goal as a simulation exercise (full text in
   `docs/current_task.md`, state in
   `docs/XRP_REAL_MONEY_STATUS_2026_10_10.md`).
2. **XRP Momentum off on SCALP** (`config/strategy_config.py`): measured
   net -8.73 over 39 trades vs XRP Order Block +15.14 on the same 30d
   window; winner/loser confidence overlaps (75-87), so raising the floor
   only shrinks the sample. It stays ON for SWING (+14.58).
3. **Trailing ownership moved:** `decision/risk/adaptive_trailing.py` is
   the live owner (tick-accurate, balance- and liquidation-aware,
   multi-symbol by construction); `decision/risk/xrp_trailing.py` becomes
   a compatibility shim. The old `decision/execution/trailing_stop.py`
   arithmetic rounded to 2 decimals - a cent of error on XRP, the same
   order as the fee wall - and now survives only for symbol-less callers.
4. **Backtest trailing must be wall-floored and timeframe-anchored before
   it is believed.** `ExitPolicy` trails off the 1m ATR while XRP geometry
   is 5m-anchored; the resulting ~0.25% trail sits inside the 0.472% fee
   wall, and every managed SCALP variant measured negative (-41.45 on the
   defaults, -22.12 tuned). The binary bracket remains the measured-best
   XRP exit until a wall-floored, geometry-anchored trail beats it. No
   venue-side trailing is enabled on that basis.
5. **Long jobs:** two in-session ~1h backtests violated standing rule #4;
   future runs go through `docs/SCHEDULED_TASKS.md`, announced first.

## 2026-09-26 — Per-symbol moulding via config, not strategy folders

The first per-symbol evidence pass (round 2026-09-25_2257) proved the
operator's observation: Donchian Breakout (+5.82) and MACD Momentum
(+6.08) are the flagships on BTC but bleed on ETH (WR 14–24%, −10.1 and
−9.2 combined), while ETH's edge sits in ADX Pullback (+2.25) and Squeeze
Breakout (+1.05). Decision: **no strategy-folder forks per symbol** — the
same strategy code serves every symbol; `config/strategy_config.py`
carries per-symbol `params` blocks that the StrategyEngine applies as
instance-level overrides (`get_symbol_params` → `apply_params`). The
engine re-applies moulding at every `evaluate()` and restores class
defaults first, so a shared engine rotating symbols (the always-on
scanner) can never leak one symbol's tuning into another's — pinned by
`tests/test_symbol_params.py`. ETH's initial mould: MACD stop 1.25→1.6
ATR with 2.0→2.5R target (ETH chop kills the tight stop before the move
pays); Donchian channel 20→34 with 1.5→2.0 ATR stop, 2.5R target. Next
round re-verdicts these cells against the same pre-registered gates.


## 2026-09-24 — Numba is banned from the per-candle decision path

1. **The measurement that forced it:** ADX Pullback's `@njit(cache=True)`
   Wilder kernel re-ran numba's typing machinery per decision — 45 new
   dispatchers, ~1,300 dynamic classes and ~7,500 functions retained over
   535 decisions (~14 KB/decision, ~1.2 GB across a 93k-candle run) — and
   that retention is what took the overnight BTC SWING round's working set
   to 1.77 GB and killed it at 95.9%.
2. **What it bought:** nothing measurable. Same 1,400-candle slice: 10.9 s
   with the JIT kernel, 10.3 s without; per-call 7 us vs 229 us looks like
   a 30x kernel win, but it is ~0.7 ms of an 18 ms candle. A 7 us kernel
   is not worth a run that cannot finish. The pandas `ewm` path (numerically
   identical to 1e-16, and the pre-JIT implementation this repo already had)
   is now the only path, and `test_adx_evaluate_creates_no_jit_dispatchers`
   pins the ban. Numba stays allowed for research-only batch tools
   (`backtesting/fast_sweep.py`) where whole-array work dominates.
3. **Suppression must never buffer.** `quiet_backtest()` used a `StringIO`
   as a discard sink; nothing ever read it, so every per-candle diagnostic
   line stayed resident for the whole run. It is a `NullStream` now, with a
   regression test asserting 20k writes retain <1 MB.
4. **Two recurring self-inflicted traps, both hit again today:**
   projecting a full run's cost from a short slice that includes the cheap
   warm-up (the slice average understated the saturated steady state by
   ~2x — project from the LAST block), and reading `elapsed_seconds` from a
   progress heartbeat as compute time when the laptop was asleep (wall
   clock keeps counting while the process is suspended; the prior night's
   identical run took 39 min).

## 2026-09-22 — Strategy repairs are event/level fixes, not parameter tuning

1. **The Sep 20/21 ledger's two worst offenders were repaired at the
   root, each fix traceable to ledger evidence:** MACD Momentum's
   cross test was one condition written twice (histogram ≡ macd −
   signal), so "fresh cross" fired for the whole life of the
   separation — 87 ETH trades chasing extended moves, shorts at
   RSI 25–36 going 9.5% WR. FVG fired at DETECTION instead of at the
   LEVEL (PF 0.29–0.65, below the random-entry baseline).
2. **MACD: cross-as-event + zero-line filter + short-only RSI floor.**
   The event fix and zero-line filter restore the freqtrade reference
   the first port dropped; the RSI-35 floor is evidence-driven and
   deliberately asymmetric — the long side's 59% WR is the only
   gross-positive signal in the roster and is untouched. Fail-closed
   when `histogram_prev` is absent (state semantics can't silently
   return).
3. **FVG: retrace gate at the defended edge.** An FVG's expectancy
   lives in the retrace into the gap; entries while price is extended
   past it are buying the impulse, not the zone. Detector scoring is
   untouched.
4. **Alternatives rejected:** retiring MACD (its long side is the
   roster's only profitable sample — you don't retire an asset because
   its mirror is broken), and parameter sweeps of thresholds (the
   25-cell sensitivity map shows every cell of the OLD logic loses on
   this window; the defect is structural, not calibration).
5. **Polymarket data is advisory-only.** The snapshot job lands JSONL
   for the learning layers; nothing in the decision path consumes it
   until the retrain gate sees enough rows. No trading on Polymarket
   ever (different venue, zero fee-wall synergy).

## 2026-09-22 — Verdict-band demotion is the correlation tax's intended semantics

1. **The audit of `f82070e` substantiated that "dampen-only, never
   blocks" was false as documented.** Verdict bands are
   confidence-thresholded (SCALP: conviction ≥78, good ≥70, watch
   ≥55; below watch = NO TRADE). Confidence 81 fully confirmed:
   untaxed = HIGH CONVICTION (executes); taxed round(81×0.85)=69 =
   WATCH (does not). The tax CAN block, via band demotion.
2. **Decision: band demotion is correct and intended.** Demoting a
   conviction-grade entry on a portfolio already exposed to the same
   side is exactly what a Markowitz tax is for, and it is the same
   interaction every other confidence-influencing layer has with
   thresholds. Moving the tax post-verdict would re-create the
   recorded-but-unenforced defect fixed in `f82070e`; adding code to
   prevent crossing would break the shared threshold contract. The
   precise semantics, now documented everywhere the old claim lived
   (module docstring, `decide()` comment, strategy-engine guardrail
   comment, research notes): a fixed ×0.85 can never ZERO a candidate
   (multiplicative veto impossible); it CAN demote across a verdict
   band; the standing verdict thresholds then govern execution.
3. **The halving guardrail's boundary is now stated precisely.** The
   `strategy_engine` floor bounds the LEARNED stack (ML + evidence +
   decay) at the strategy layer; the correlation tax sits deliberately
   OUTSIDE it — a fixed constant, not a small-sample learned
   multiplier — applied downstream on the blended decision confidence.
   Both properties are pinned in `tests/test_correlation_tax.py`:
   `test_tax_demotes_verdict_band` (the 81→69 crossing) and
   `test_tax_cannot_zero_confidence` (1–100 property).

## 2026-09-22 (early) — One owner for the mtime-cached artifact read

**`learning/artifact_cache.MtimeJsonCache`** replaces the three
hand-rolled `{mtime, value}` readers (regime_evidence, decay_gate,
periodicity). Keyed on (path, mtime_ns) — not mtime alone, a boundary
the adversarial pass substantiated: two files written within the same
tick served each other's content under an mtime-only key. Path binds
dynamically per call, so tests keep monkeypatching module PATH
constants; every consumer suite passed unchanged. `confidence_ai`
stays load-once by design (an ML artefact never changes under a
running process), and a test-isolation defect it exposed (its suite
read the machine's real DRIFTED report) was fixed in the test, not
production.

## 2026-09-21 (late night) — The correlation tax binds pre-verdict, on real exposure

1. **The original wiring was recorded-but-not-enforced.** The 2026-09-21
   night commit taxed `candidate["confidence"]` AFTER the verdict,
   trade quality, and trade candidate had already consumed the untaxed
   local, and its exposure source (`TradeManager.current_positions`)
   did not exist — the fallback read only own-symbol trades, which the
   tax filters out as self. An adversarial pass through the real
   `decide()` path caught it: the returned decision's confidence was
   never the taxed number. The tax now binds immediately after the
   confidence clamp and BEFORE trade quality / verdict / candidate,
   so every consumer sees one consistent, taxed value.
2. **Exposure comes from the paper store, deliberately.**
   `decision/risk/open_paper_positions.py` reads
   `data/paper_trading/trades.jsonl` (last record per symbol wins —
   the same semantics as the engine's recovery) and returns OPEN
   positions across symbols. App-constructor injection was rejected:
   `AnalysisService` holds no paper engine and threading one through
   every construction site buys nothing over a bounded, fail-open
   file read keyed by symbol. The single-symbol trade manager can
   never be a correlated peer (its active trade is always the
   deciding symbol itself).

## 2026-09-21 (night) — Correlation tax is dampen-only; fast sweeps ship with equivalence proofs

1. **The Markowitz correlation tax damps, it never blocks.** A new
   signal on a symbol already exposed on the same side via a correlated
   symbol gets confidence ×0.85 (one constant in
   `decision/risk/correlation_tax.py`). Rationale: BTC/ETH are ~0.8
   correlated — the second position adds ~2% variance reduction while
   doubling directional risk, so its *confidence* (not its validity)
   must reflect the portfolio context. Opposite-side signals are
   untouched (that is the hedge Markowitz would want). Consistent with
   every other learning layer: no code path can veto a trade on it.
2. **The fast sweep ships only with an equivalence proof.** vectorbt's
   lesson (arrays over per-candle objects, JIT-compile the hot loop)
   was copied for research sweeps only — the decision engine keeps its
   layer structure. The kernel (`backtesting/fast_sweep.py`) must match
   the reference engine exactly on real candles (identical trades,
   max PnL delta 0.000000) before any launcher reports delegate to it;
   the proof lives in `tests/test_fast_sweep_equivalence.py` and runs
   under both the NumPy fallback and the numba path.

## 2026-09-21 — Decay verdicts are advisory dampeners, not execution gates; probes are permanent tooling

1. **Decay monitoring compares within a cell, not across rounds.** The
   rolling split (older reference vs recent 35%) is scale-free — a
   BTC cell and an ETH cell are comparable in verdict, not in rupees.
   Thresholds (FADING at sign-flip, WATCH at halving) were registered
   before any cell was scored, same discipline as the 2026-09-20
   gates. The first real scan flagged Trend Following|TRENDING_BULL —
   a retired strategy — which is exactly what a no-peeking monitor
   should do: nothing was tuned to produce that answer.
2. **The decay layer dampens; it never pauses.** The nightly memory's
   pause gate and the pre-registered gates remain the only mechanisms
   that can stop a strategy from trading. Decay (like ML and regime
   evidence) lowers confidence under the halving guardrail — the
   operator retires, statistics advise.
3. **Rare-by-design ports are acceptable roster additions.** Squeeze
   Breakout and ADX Pullback are quality-gated (coil/score floors +
   fee wall) and may fire rarely on some windows; a zero census on a
   400-candle slice is a data point, not a defect. Their verdicts come
   from the same gates after real rounds, not from fire-rate optics.

## 2026-09-20 — Kill criteria are pre-registered; retirements are permanent until re-registration

The strategy roster pass locked in three process rules:

1. **Thresholds before results.** The gate thresholds (PF 0.60 retire /
   1.00 repair, WR 25%, avg R -0.35, fee share 60%, n=20 minimum) were
   derived from the round's fee economics and registered in
   `decision/strategy_gates.py` BEFORE the verdict pass ran. Re-tuning
   thresholds after seeing a strategy's numbers is how verdicts become
   rationalizations.
2. **Retirement = removal, not a flag.** Trend Following and ATR
   Squeeze were deleted (code, engine registration, config, regime
   tables, package exports). The roster is one truth — a "disabled"
   strategy in a config list invites silent re-enabling; a deleted file
   does not. Ported replacements carry their reference repo, the
   adaptations, and the pre-conditions in their docstrings.
3. **Small samples get no verdict.** Five strategies sit at
   INSUFFICIENT_EVIDENCE (2–16 trades). They keep trading and
   collecting evidence. Killing or keeping them on that sample would
   be noise dressed as judgment.

## 2026-09-20 — Phase C honesty metrics are computed per trade, and every run joins the multiple-testing family automatically

Three conventions locked in with the Phase C delivery (sensitivity maps,
deflated Sharpe, multiple-testing audit):

1. **PSR/DSR operate on per-trade returns and are never annualized.**
   Trade frequency is a strategy property; an annualized Sharpe built from
   trade PnLs would bake the frequency assumption into the number and make
   scalps and swings incomparable by construction.
2. **DSR deflates only against a real trial set.** The sensitivity grid is
   the canonical trial set (every cell tried on the same window); with < 2
   trials the module refuses to deflate rather than inventing a null.
3. **The registry claim is automatic.** `save_run_export` registers
   `net_expectancy_positive` = P(expectancy <= 0) for every run; the BH
   audit reads exactly that field. A launcher cannot quietly avoid the
   family correction, and "p < 0.05" alone can never again be presented as
   a discovery — the audit shows what survives once the family of tried
   claims is counted.

## 2026-09-20 — Regime labels are the decision layer's vocabulary; nobody checked the dictionary

**Context:** The geometry session banned TRANSITION trading. The regime
classifier emitted TRENDING_BULL/TRENDING_BEAR (with TRANSITION on nearly
every candle, because CHOCH outranked RANGING in priority). MarketState
compared `regime == "TRENDING"` — a string that is never produced — so
~every candle mapped to TRANSITION, the ban blocked everything, and the
system silently stopped trading (0 trades at every archive offset).
The round's 561/561-TRANSITION fold labels were the same bug showing
itself in the other direction.

**Decision:** (1) Regime/state comparisons must use the vocabulary the
classifier actually emits; fixed with a shared tuple, not scattered
string literals. (2) A regime-classifier priority bug (CHOCH over
RANGING) is fixed rather than papered over by relaxing the ban. (3)
After any classifier or gate change, a label census (cheap Counter over
analyze() at stride) is run BEFORE interpreting any backtest — a backtest
with 0 trades is a bug signature, not a conservative strategy. (4) Slice
results stay non-verdicts regardless of direction; only scheduled rounds
with the [timing] checkpoints earn conclusions.

## 2026-09-20 — Speed and performance claims are only real at round level; slices lie

**Context:** The vectorization pass projected "~20 min per launcher" from
slice benchmarks, but the actual round ran 86–110 min per launcher
(6.4 h total). Post-round profiling shows the classic O(n²) suspects were
already fixed (bounded lookback, precomputed series, memoized aggregation,
cached pause gate, healthy GC), yet per-candle cost still varies 26 → 43+ ms
across run position and ambient load — meaning slice-derived projections
never bound the real thing.

**Decision:** (1) No timing claim goes into docs without a full-launcher
run reading — the engine now emits `[timing]` checkpoints every 10k candles
and the next round validates or kills every projection. (2) Performance
work targets measured hot segments only; no speculative rewrites of the
decision path (equivalence risk outweighs unproven speedups). (3) Strategy
verdicts come from the evidence machinery (pause gate, walk-forward OOS,
Phase 10 gates), never from ad-hoc code edits after a bad round — Trend
Following's failure in this round is handled by pre-registered kill
criteria and the existing pause gate, not by touching the strategy.

## 2026-09-20 — The trainer must prove it is not fitting noise; drift must be measured, not assumed

**Context:** The nightly GBM reported OOS AUC 0.714 on 39 eligible rows with
20 features and adjacent train/test folds. Three ways to fool ourselves were
open: holding periods straddling a fold boundary leak outcomes across it;
20 features on 39 rows is overfitting by construction; and an AUC of 0.714
is indistinguishable from luck when label-shuffled reruns of the same
pipeline routinely produce 0.5–0.65 on small samples.

**Decision:**
1. **Embargo** — expanding folds drop the training rows within 2% of the
   total time span before each test chunk. A fold starved below the minimum
   train rows by the embargo is unusable — an honest loss, never a reason to
   shrink the gap.
2. **Feature cap** — at most max(3, n_train/10) features per fold, ranked by
   train-only correlation with the label. Selection inside the fold, so test
   data never influences which features exist.
3. **Null-model gate** — the real pooled OOS AUC must exceed the mean + 2σ
   of 20 label-shuffled reruns of the identical walk-forward before the
   model ships. Reports without null info keep the legacy gate behaviour
   (back-compat); the nightly run always computes it.
4. **Drift monitor** — PSI thresholds are calibrated to the recent sample
   size (chi-square null: mean (k-1)/n), NOT the fixed 0.1/0.25 industry
   bands, which are meaningless below a few hundred recent rows (observed:
   PSI 1.2 on identical distributions at n=30 with decile bins). Below 30
   recent finite values the verdict defers to LOW SAMPLE (fail-open
   multiplier 1.0); a wholesale distribution-range break still fires at any
   size. The multiplier never touches the live decision path (Rules.md).
5. **Slippage semantics** — `entry_slippage_bps` is signed positive-adverse
   (BUY: fill above intended; SELL: fill below intended), computed only when
   an intended price exists. Absence stays None — a missing intended price
   is not zero slippage, and averaging zeros would flatter execution.

**Rule:** a model may only ship when it beats its own shuffled ghosts, and
an honest absence is never replaced by a convenient zero.

## 2026-09-20 — Live-verified testnet quirks (hard-won, do not re-learn)

**Context:** The demo smoke test and testnet rehearsal ran end to end
against `cdn-ind.testnet.deltaex.org` and exposed four API-shape facts
that live debugging proved and the code now encodes. All four broke
something that worked "by the docs".

1. **Fill ids are opaque hex strings, not integers.** `_load_fills`
   crashed every poll on `int(row["id"])`; ids are only meaningful as
   opaque strings, and ordering must come from `created_at`.
2. **`/v2/tickers?symbol=` ignores the filter on testnet.** A BTCUSD
   query returned XRP (1.381) — the smoke test registered a wrong
   entry price because of it. Filter by `product_id` client-side.
3. **Reduce-only closes race position propagation.** A close sent
   seconds after the entry fill is refused `no_position_for_reduce_only`
   even though the position exists; retry with backoff (5×6s observed
   sufficient).
4. **The product-scoped `/v2/positions` result is a bare dict** without
   `side`; infer the position direction from the product's newest fill
   (fills are newest-first) instead of defaulting to one side.

**Rule:** any testnet wrapper change needs a live round trip, not a
schema read — three of these four would have survived review by docs.

## 2026-09-20 — Geometry stops the bleed; the signal must supply the edge

**Context:** The fee study and today's round agree: scalps paid
123.7% of gross in fees, swings paid 1436%; win rates (~12–22%) were
too low to cover the toll. The 5m mini-swing redesign drops the fee
share to 18–26%, and on the ETH archive the zero-fee random-entry
baseline at 3R is only +0.23 — i.e. crude 5m persistence is the entire
"edge" geometry can buy.

**Decision:** Geometry changes (stop/target anchors, timeout, maker
entries) are validated on the **fee-share gate** (≤ 25% of a win) and
the **no-worse-than-baseline** comparison, not on profitability. A
geometry change is shipped when it stops fees from guaranteeing a loss;
it is never presented as creating an edge. The signal layer (strategies,
regime gating, ML confidence) is where profitability must come from —
measured out-of-sample after geometry is no longer the dominant cost.

**Why:** Confusing a cost fix with an edge is the classic backtest trap
(see `docs/SCALP_FEE_REDESIGN.md`: "geometry alone does not create
profit"). With the fee wall cleared, the next evidence question is
whether any strategy×regime group clears the ship gates on signal
strength — the ML trainer and Phase 10 cuts now measure exactly that.

## 2026-09-20 — Vectorize the backtest hot path in numpy, not another language

**Context:** Profiling showed 77% of backtest time inside
`indicator_engine.calculate` — pandas DataFrame/Series objects rebuilt per
candle (20k+ constructions per short run), not slow math. The 2026-09-19
language decision said the first move for any hot loop is vectorization.

**Decision:** Stay in Python; replace the per-candle pandas calls with
(1) `indicators/numpy_engine.py` — per-window numpy kernels, proven
1e-9-equivalent to the pandas formulas by
`tests/test_indicator_numpy_equiv.py` — and (2) `indicators/series_engine.py`
— per-run full-archive indicator series so each candle reads O(1) values
instead of recomputing a 1500-candle window. EMA/MACD/Wilder smoothing ride
pandas' Cython `ewm` kernel (no new dependency).

**Alternatives:** Rust/Polars rewrite (rejected per the 2026-09-19
decision: binding constraint is RAM and hours, not language); caching
aggregates per window (rejected: a memo keyed on window start served stale
data during warm-up — the A/B harness caught it; stateless precompute is
both faster and safer).

**Why:** Measured 8.5x on the real 86k ETHUSD archive (~175 → ~20 min per
launcher; round ~12 h → ~1.5 h) with a full-pipeline A/B proving every
decision row and trade identical. The A/B also caught an HTF indexing bug
(5m/15m summaries fed the 1m series) — equivalence at the kernel level alone
would have shipped it. Rule for the future: any engine change ships only
with kernel-equivalence tests AND a decision-level A/B.

## 2026-09-19 — Stay with Python across the stack

**Context:** The user granted full language freedom — for strategies,
for the AI/ML work "around the corner", and for future GUI
modernization — after noticing a note that Python was slow for
backtest analysis. Three candidate axes: (a) strategy/research
numerics (Rust, C++), (b) ML (C++/CUDA ecosystems behind most
frameworks), (c) GUI (Electron/web, Qt C++, Tauri).

**Decision:** Python stays the language of the entire AEGIS stack,
including the ML phase. (a) The backtest slowness was an algorithm
bug (O(n²) full-history rescans + per-candle deepcopy), fixed by the
bounded 1500-candle window and slim decision snapshots — measured
peak 3.2 MB / 2000 synthetic candles; AEGIS's workload is a few
thousand candles × ~10 strategies, which pandas/numpy/Polars vectorize
in well under a minute. (b) Every realistic AEGIS model — logistic
regression, gradient boosting (LightGBM/XGBoost), Gaussian NB
(already in use), small sequence nets — is Python-first; the C++
exists only *inside* those libraries and is exactly what we would be
rewriting. (c) The GUI is already PySide6; its strengths (theme
tokens, panels, shortcuts) are growing, not legacy. A language
rewrite would spend weeks re-buying solved problems (signed exchange
client, journal chains, recorder, execution gates) for speed the
profiled workload does not need.

**Alternatives:** Rust/C++ core with Python bindings (rejected: a
second toolchain, build matrix, and FFI boundary for a workload that
vectorizes fine); Electron/Tauri GUI (rejected: heavier RAM on an
8GB machine and a second UI codebase to keep in sync with the
terminal's semantic colors).

**Why:** The binding constraint is machine RAM and developer hours,
not language speed; both points at fewer languages, not more. The
door stays open: if profiling ever shows a real hot loop (>30 s per
round, sustained), the first move is vectorizing that loop in
numpy/Polars — not changing languages.

## 2026-09-18 — Evidence pauses strategies; backtests stay immune

**Context:** Strategies with negative expectancy would keep generating
trades "for the sake of validation", wasting paper capital and
polluting the dataset with known-bad behavior. Pausing them from the
same gate that backtests use would also bias research.

**Decision:** The nightly memory classifies each strategy
(keep/pause/accumulate) from realized evidence, and the live/paper
gate (`config.strategy_config.is_strategy_enabled`) refuses paused
strategies. Pause requires ≥ 30 trades, negative expectancy, across
≥ 2 distinct regimes; resume requires the full validation bar
(≥ 50 trades, positive expectancy). Backtests never consult the gate,
so research populations stay unbiased. `AEGIS_FORCE_ALL_STRATEGIES=1`
overrides for research.

**Alternatives:** Pause on any negative day (rejected: one bad regime
or one bad night would flip strategies on noise); pause inside the
backtest engine (rejected: it would hide exactly the failures research
needs to see); manual config edit per pause (rejected: it would go
stale the night after the evidence changes).

**Why:** The live path should spend paper capital only on strategies
worth validating, while the evidence base keeps observing everything.

## 2026-09-18 — Regime multiplier keys must cover the detector vocabulary

**Context:** Two regime vocabularies exist: live evidence groups record
`TRENDING_BULL/BEAR` (where `REGIME_MULTIPLIERS` fires), while the
backtest engine tags trades `TRANSITION/CONSOLIDATION` (via
`decision/market_state.py`) — keys absent from the table, so every
backtest trade got the neutral 1.0 multiplier and the regime layer was
silently untested in backtests. The BTC scalp backtest also showed 7
of 8 losses in TRANSITION across strategies.

**Decision:** `get_regime_multiplier` now aliases `CONSOLIDATION` (and
legacy `RANGE`) to `RANGING`, and a provisional uniform 0.90 dampener
was added for `TRANSITION`, documented inline with its evidence and a
revisit date after a full 4-launcher backtest set. `min_confidence`
was deliberately left unchanged: 8 backtest trades is too thin to tune
per-strategy thresholds, and Trend Following lost at confidence 77–85,
so "higher confidence wins" is not yet supported. The bigger lever is
economics — fees were 45–55% of every backtest loss (~$0.09 fees on
~$0.19 gross moves); widening scalp targets or trading less deserves a
design decision before real money.

**Alternatives:** Rename backtest regimes to match the table
(rejected: the alias fixes the mismatch in one place instead of
relabeling history); raise FVG's floor to 75 on its 1-win-at-76
pattern (rejected: n=5, and it would be tuning on noise).

**Why:** A multiplier table that never matches the labels it receives
is dead config; evidence gates (Phase 10) exist precisely to stop
threshold changes made on thin samples.

## 2026-09-18 — Size math is per-symbol, and lives in storage/

**Context:** The legacy-PnL backfill assumed a single 0.001 quantity for
every symbol, understating every ETH trade by 10x (ETH's minimum lot is
0.01). The error propagated into both trade feeds and the evidence
table before an audit caught it.

**Decision:** All size correction math now flows through
`storage/size_math.py::compute_correction`, which takes quantity from
`config/instruments.py` per symbol and refuses to assume a size for
unknown symbols. `TradeLogger` stamps quantity/fees/pnl at write time
through it, so new records are born correct;
`tools/backfill_trade_sizes.py` re-stamps any record sized below its
symbol's minimum lot (so earlier symbol-blind passes are healed by
re-running the tool) and heals both upstream feeds with the same
function. The module lives in `storage/`, not `tools/`, because the
packaged exe excludes `tools/` and runtime code must not depend on it.

**Alternatives:** Symbol-parameter added at each call site (rejected:
the 0.001 bug is exactly what per-call-site defaults produce); keeping
the math in tools and importing up from storage (rejected: layering
violation breaks the PyInstaller build).

**Why:** A symbol-blind default in money math silently corrupts every
per-symbol statistic downstream; evidence tables trained on it would
rank strategies on wrong money.

## 2026-09-18 — Backtest output is curated, not captured

**Context:** Backtest logs were captured stdout of runs that print
diagnostics once per candle; 86k-candle runs produced 18-72MB files
whose useful content was a few KB, and the per-candle noise scaled with
dataset size.

**Decision:** Per-candle diagnostics are suppressed during backtest
runs (`core/quiet.py`, `AEGIS_BACKTEST_QUIET=0` to restore); launchers
print a capped 40-row trade ledger where every row carries the entry
market factors (regime, RSI/ATR/EMA/MACD, confidence, risk score) so
the console output doubles as the AI-learning feature record; and each
run writes a compact JSON export (`data/backtests/`) with summary,
strategy ranking incl. long/short splits, and the full ledger — no
per-candle decisions.

**Alternatives:** Filter noise post-hoc (rejected: still writes tens of
MB before filtering); keep decisions in the export (rejected: they are
the size problem and carry no per-trade learning value beyond the
factor row).

**Why:** Reports must stay readable and cheap at any sample size, and
the per-trade factor row is what the learning database will train on.

## 2026-09-17 — Fees are GST-inclusive everywhere

**Context:** The official Delta Exchange India fee page states that
"18% GST is applicable on trading fees" and its own calculator converts
a $20 fee into $23.60 total. Our per-lot and percentage fee paths
modeled the pre-GST amounts, underestimating real cost by 18%.

**Decision:** `fee_rate()` in `config/instruments.py` returns the
GST-loaded rate (taker 0.059%, maker 0.0236%), and GST-inclusive
constants (`TAKER_FEE_WITH_GST`, `MAKER_FEE_WITH_GST`) serve call sites
that consume a rate directly. The per-lot backtest model becomes
$0.0354/lot/order. Every fee/PnL path (paper, backtest, trade manager)
now matches the exchange's "total fees (inc. 18% GST)" figure.

**Alternatives:** Apply GST at each call site (rejected: every new site
could forget it); ignore GST because it may be recoverable (rejected:
the requirement is zero surprises when real money flows).

**Why:** Underestimating fees by 18% systematically inflates every
paper and backtest edge; the learning database would train on
optimistic PnL.

## 2026-09-17 — Exchange economics live in one verified module

**Context:** Lot sizes and fees were hand-rolled in at least four places
and disagreed: the backtest engine carried a wrong 0.001 ETH lot size and
an invented 0.00059 fee; the paper engine charged no fees at all; the
trade manager charged its own rate. With real money at stake these cannot
be approximations.

**Decision:** `config/instruments.py` is the single source of truth —
per-symbol lot size, tick size, maker/taker fees, verified against the
Delta products API (2026-09-17: BTCUSD 1 lot = 0.001 BTC / tick 0.5;
ETHUSD 1 lot = 0.01 ETH / tick 0.05; maker 0.02% / taker 0.05%). Paper
PnL now uses round-trip fees like the trade manager and backtests.
Position sizing rounds down to whole tradable lots.

**Alternatives:** Keep per-module constants (rejected: silent drift);
query the API at runtime (rejected: offline paths and rate limits).

**Why:** Every paper/backtest/live number must be derived from the same
verified contract specs before any real funds move.

## 2026-09-17 — Paper automation is deterministic, gated, and paper-only

**Context:** Phase 8/9 evidence requires many PAPER_SYSTEM trades;
clicking every entry by hand does not scale and adds human variance.

**Decision:** `paper_trading/automation.py` auto-enters execution-ready
decisions as PAPER_SYSTEM positions and manages break-even, trailing,
and partial exits exactly as the decision prescribes. Gated behind an
explicit AUTO toggle (default off) and a 5-consecutive-loss pause;
sizing is margin-constrained through the instrument specs. There is no
code path from automation to a live order.

**Alternatives:** Heuristic/ML entry timing (rejected: nondeterminism);
auto-entry with no risk pause (rejected: runaway loss sequences).

**Why:** Scale PAPER_SYSTEM evidence collection without trading away
determinism, reviewability, or safety.

Records significant engineering decisions. Format: Context / Decision /
Alternatives considered / Why. Add new entries at the top. Copy the template
at the bottom of this file. If a decision changes persisted fields, update
`Schema.md` in the same change.

---

## 2026-09-17 — Monetary PnL semantics across all trade records

**Context:** Stored trade PnL was the raw price difference (`exit - entry`),
so a 0.001 BTC trade from 60000 to 70000 recorded 10000 instead of 10. Every
completed trade, win rate, and future training label inherited the error.

**Decision:** `pnl` everywhere means the realized monetary result:
`quantity x price difference - fees`. `pnl_per_unit` preserves the raw price
difference; `r_multiple` is `pnl / planned risk`. Leverage is stored but does
not scale PnL for a fixed quantity — it changes margin. Result labels
(`WIN|LOSS|BREAK EVEN`) derive from net PnL, not close reason.

**Alternatives considered:** Scaling PnL by leverage as well; keeping the old
semantics and converting only at display time.

**Why:** Monetary PnL is what the trader actually gains or loses and matches
the paper engine's existing convention, so both trade paths finally agree.
Keeping `pnl_per_unit` retains the original information, and the backfill
tool documents its assumptions explicitly (`quantity=0.001`, `leverage=1`)
instead of silently rewriting history.

---

## 2026-09-17 — Learning data lives in per-trade JSON files

**Context:** Phase 9 needs a durable per-trade dataset for future study and
training of AEGIS, alongside the existing paper decision contexts.

**Decision:** Closed trades from both stores sync into one JSON file per
trade under `data/learning/trades/<source>/`, deduplicated by trade id, with
an append-only `index.jsonl` and models saved as readable JSON under
`data/learning/models/`. Ingestion runs at startup and via `python -m
learning`. The research model is a pure-Python Gaussian Naive Bayes over
explainable features, evaluated in-sample with a predicted-probability
bucket table, and never alters live decisions.

**Alternatives considered:** A SQLite learning schema; JSON Lines only;
scikit-learn models.

**Why:** One readable file per trade keeps the dataset diffable, inspectable,
and trivially exportable, matching the project's JSONL-first persistence and
the no-second-persistence-writer rule (the learning store only reads trade
stores). A dependency-free, explainable model keeps research auditable while
sample sizes are small; sklearn remains a future option once out-of-sample
validation justifies it.

---

## 2026-09-16 — Decision contract validation before UI state

**Context:** Missing decision keys caused late, opaque failures while the
terminal constructed `AIState`, because the GUI consumed the decision mapping
without validating its required contract.

**Decision:** Add `app/services/decision_contract.py` with an explicit
`REQUIRED_DECISION_KEYS` set and validate the payload before GUI state
construction (`terminal_state_service.py`). Errors are explicit; no defaults
are substituted for missing required fields.

**Alternatives considered:** Filling missing keys with safe defaults at the
UI layer; restructuring the decision payload into a typed dataclass
immediately.

**Why:** Silent fallbacks hide upstream regressions and violate the rule that
no missing-field error is hidden during normal analysis. A fail-fast contract
makes any producer regression visible in tests instead of in the live GUI.
A typed dataclass remains the longer-term direction but is a larger migration.

---

## 2026-09-16 — Distinguish PAPER_MANUAL and PAPER_SYSTEM sources

**Context:** Opening decision contexts were all stored with the generic
`PAPER` source, so manual terminal entries could not be separated from
automated candidate-path entries during research.

**Decision:** Introduce validated `PAPER_MANUAL` and `PAPER_SYSTEM` sources in
`PaperTradingEngine.open_candidate()`; terminal entries are labelled
`PAPER_MANUAL`. Unknown sources are rejected with `ValueError`.

**Alternatives considered:** Keeping one source and inferring origin from
metadata; adding a free-form `origin` string.

**Why:** Manual and system entries follow different decision paths, so mixing
them would contaminate strategy validation. A closed enum prevents typos from
silently splitting the dataset.

---

## 2026-09-16 — Raise the default validation target to 75% with minimum-sample rules

**Context:** The earlier 65% win-rate target was reachable on small, noisy
samples and could be mistaken for validation.

**Decision:** Default validation target is 75% profitable closed trades with a
minimum sample, positive expectancy after fees, realistic fees/slippage, and
out-of-sample confirmation. `meets_target` is reported only once the minimum
sample is reached.

**Alternatives considered:** Keeping 65%; switching to expectancy-only
validation.

**Why:** A target that small samples can hit by chance is not a validation
gate. The higher bar plus explicit sample-size reporting makes premature
claims structurally impossible in the reporting layer.

---

## 2026-09-16 — Reject counter-trend breakout and FVG candidates

**Context:** Breakout and FVG candidates sometimes fired directly against a
confirmed trending regime, producing counter-trend traps.

**Decision:** The strategy layer rejects breakout and FVG candidates that
directly oppose a confirmed trending regime, and each strategy result exposes
its regime alignment.

**Alternatives considered:** Down-weighting counter-trend candidates in
confluence scoring; leaving filtering to manual review.

**Why:** A conservative, explainable gate is cheaper to reason about than a
soft score adjustment, and the rejected population remains observable via the
exposed alignment field. Trade frequency may drop; the change must be measured
with the manual backtesting workflow before being considered an improvement.

---

## 2026-09-16 — Conservative stop-loss-first outcome handling in backtests

**Context:** When a candle contains both stop-loss and take-profit levels,
outcome attribution is ambiguous and optimistic assumptions inflate results.

**Decision:** Every valid strategy candidate in the walk-forward research
matrix is measured from the candle after its signal, with conservative
stop-loss-first handling: the stop loss is assumed to hit first when both
levels fall inside one candle.

**Alternatives considered:** Interpolating with low/high order; randomizing
ambiguities; excluding ambiguous candles entirely.

**Why:** Stop-loss-first biases research against the strategy rather than for
it. Excluding ambiguous candles would bias sample selection. This keeps
expectancy estimates honest under cost and ambiguity.

---

## 2026-09-16 — Backtest PnL is net of fees; R stays gross

**Context:** Small targets could reach take-profit and still lose after fees,
making gross R multiples misleading in performance summaries.

**Decision:** Backtest PnL is reported net of fees, while R multiples are
computed from gross price-risk movement and remain unchanged.

**Alternatives considered:** Fee-adjusting R as well; reporting gross PnL
with a separate fee column.

**Why:** Net PnL matches what the trader actually experiences; gross R
preserves comparability to the raw stop/target geometry. Both are documented
in `Memory.md` so reports are interpreted correctly.

---

## 2026-08-16 — JSONL files plus SQLite for local persistence

**Context:** Trade, event, and decision-context records are append-oriented
research data, while candles and backtest trade summaries benefit from indexed
lookup.

**Decision:** Use JSONL files for paper trades, lifecycle events, and decision
context under `data/paper_trading/`, and SQLite (`data/aegis.db`) for candles
and backtest trades. No enforced foreign keys; references are application
level (`trade_id`, `signal_id`).

**Alternatives considered:** SQLite-only storage; JSON-only snapshots per
session.

**Why:** JSONL keeps append-only research records portable, greppable, and
easy to export to CSV without a migration layer; SQLite gives indexed candle
and trade queries. The cost is dual bookkeeping, so `Schema.md` is the
required pre-change reference for either store.

---

## 2026-08-12 — No automatic threshold changes from research output

**Context:** Strategy research produces per-regime statistics that could be
fed straight back into live decision thresholds.

**Decision:** Research output is read-only. Strategy validation labels and
threshold changes require a manual, verified backtest review; automatic
adjustment from observed paper results is banned in `Rules.md`.

**Alternatives considered:** Auto-tuning thresholds per regime with safety
clamps.

**Why:** Auto-tuning on the same data used for validation is self-confirming
and hides overfitting. Manual review keeps a human accountable for every risk
parameter change.

---

## 2026-08-12 — Live execution stays out of scope without separate approval

**Context:** AEGIS produces executable-looking recommendations, and placing
orders automatically would shorten the feedback loop.

**Decision:** AEGIS never places live orders. Any live trade is placed
manually by the user. Sandbox automation (Phase 12) and any pilot (Phase 13)
require explicit, separate approval and their own safety gates.

**Alternatives considered:** Auto-execution with hard risk limits from the
start.

**Why:** Unattended real-money execution multiplies the cost of every other
bug. The product is decision support; the safety-first scope keeps analysis,
paper trading, and execution separated until evidence justifies otherwise.

---

## Template

```markdown
## [YYYY-MM-DD] — [Decision]

**Context:**

**Decision:**

**Alternatives considered:**

**Why:**
```
