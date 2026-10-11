# XRP + DOGE round — 2026-10-11 (afternoon)

Second session same day. Asked to: run a fresh XRP backtest and find where
it fails; find a real win-rate improvement since parameter tightening failed;
add DOGE alongside XRP for real-money capital farming; explore a better XRP
entry signal; audit swallowed-by-design exceptions; add a regression test;
rebuild the stale corpora.

All numbers measured, not assumed.

## 1. FRESH XRP BACKTEST — where it actually fails

`launch_xrp_swing_1m_30d`, fresh, fee basis A (list taker + GST, taker/taker,
binary exit), 43,201-candle window: **38 trades, WR 44.74%, net +35.24,
PF 1.499, expectancy 0.9275, bootstrap CI [-0.57, 2.46]** — CI straddles zero.

Per strategy x side (the failure map):

    XRP Order Block   BUY    n=8   WR 37.5%  pnl  -1.07   <- the losing cell
    XRP Order Block   SELL   n=7   WR 57.1%  pnl +16.20
    XRP Momentum      BUY    n=16  WR 43.8%  pnl +15.99
    XRP Donchian      BUY    n=4   WR 50.0%  pnl  +5.51
    XRP Donchian      SELL   n=3   WR 33.3%  pnl  -1.38

Findings:
- **Order Block BUY is the single losing cell.** Its SELL twin wins 57.1%.
  A side asymmetry inside one strategy — but n=7/8, far too thin to act on.
- **Confidence does not separate winners from losers** (avg 81.4 on losses
  vs 80.6 on wins). Third independent confirmation that the confidence
  floor is not a lever.
- Duration does separate (losers 247min, winners 547min) but that is an
  OUTPUT, not an entry-time input — it cannot be traded.
- The engine's own parameter grid reports **0.0% of cells profitable,
  EDGE NOT ESTABLISHED** across 23 ATR/TP trials.

## 2. THE WIN-RATE ANSWER — stop tuning the cell that has no edge

The XRP raw signal sits at 25.6% WR against a 25% break-even for a 3:1
payoff — gross expectancy +0.045R vs a 0.298R fee toll. That is why every
lever failed: there is no edge to protect. Three more levers were tested
and failed today, closing the set:

    stop-width filter   net R stays -0.23 to -0.29 at every cutoff
    SELL + narrow-stop  causal WF FAIL — OOS delta +0.0072R (floor 0.05R),
                        per-fold WR swung 0% / 42% / 69% / 0% / 0%
    time-of-day filter  causal WF FAIL — OOS delta +0.0133R (floor 0.05R)

The SELL+narrow hypothesis looked real on TWO samples (the 38-trade export
AND the corpus quartile split) and still failed causally — the same trap
as the morning's confidence inversion. Both were drawn from the same
35-day archive. Two samples from one archive is not two samples.

**The actual answer to "how do we increase win rate": trade the cell that
has an edge instead of tuning the one that does not.** See §3.

## 3. DOGE — the first cell whose SIGNAL clears the fee wall

Rebuilt the DOGE SWING corpus (18,274 candidates, post-context-fix). At
REAL per-symbol fee rates (0.118% RT both symbols), raw per-strategy
signal, whole corpus (IN-SAMPLE reference):

    DOGE  FVG             n=10721  WR 38.6%  gross +0.545  toll 1.971  net -1.427
    DOGE  Order Block      n=3589  WR 30.3%  gross +0.237  toll 0.566  net -0.329
    DOGE  VWAP Reversion   n=1360  WR 36.2%  gross +0.552  toll 0.443  net +0.110  <-- POSITIVE
    DOGE  ADX Pullback      n=992  WR 29.1%  gross +0.165  toll 0.351  net -0.186
    XRP   (every cell)              WR 23-26%  gross +0.009..+0.059        net NEGATIVE

DOGE's gross edge is **4-25x XRP's**. VWAP Reversion is net positive on
the raw signal — the first cell this project has found whose SIGNAL, not
just its engine-gated trades, clears the wall.

Held to the causal walk-forward (`tools/doge_cell_walkforward.py`, same
S-3 standard, same 0.05R materiality floor that caught the vacuous PASS
earlier today):

    fold 1  VWAP Reversion  OOS n=124  net +0.164  WR 30.6%  (baseline -0.603)
    fold 2  VWAP Reversion  OOS n=127  net +0.529  WR 51.2%  (baseline -0.799)
    fold 3  VWAP Reversion  OOS n=141  net +0.572  WR 42.6%  (baseline -0.668)
    fold 4  VWAP Reversion  OOS n= 96  net -0.004  WR 33.3%  (baseline -1.154) underpowered
    fold 5  VWAP Reversion  OOS n=137  net +0.047  WR 45.3%  (baseline -1.992)

    adequately-powered folds : 4/5
    mean OOS net             : +0.3282R
    mean OOS WR              : 42.4%  (break-even 25%)
    folds positive           : 4/4 adequate
    BINDING VERDICT          : PASS

The selector picked VWAP Reversion STABLY every fold (not flip-flopping),
which is a strength — it is one cell, not a different lucky cell per fold.

Config check: VWAP Reversion is ENABLED for DOGEUSD, no mode restrictions,
min_confidence 70. The edge is reachable, not a disabled mirage.

**This is the strongest result of the day and it changes the plan**: the
path to real-money capital runs through DOGE VWAP Reversion, not through
further XRP tuning. Caveats in §6.

## 4. SWALLOWED-EXCEPTION AUDIT

Scanned 9 decision-relevant packages (decision, backtesting, app,
execution, exchange, risk, strategy, paper_trading, learning) for except
blocks that swallow. Funnel:

    177 total swallowed excepts (pass / return-const / return-empty)
     28 broad (Exception/bare), no reporting, containing a call
      5 hot-path candidates reviewed line-by-line

Verdict on the 5 hot-path sites: **all correct.** Each is a documented
fail-open or fail-closed with an explicit rationale:

    decision_engine.py:234   measured_fill_probability -> None ("no opinion")
    decision_engine.py:332   _market_context_kwargs -> {} (diagnostic)
    risk_gate.py:103         persistence -> False ("never blocks trading")
    risk_gate.py:193         position read -> False ("a bad read must not
                             arm trading" — fail-CLOSED, the safe direction)
    boot_health_gate.py:179  latency rows -> 0 (store may not exist yet)

No additional live-feature-disabling bug was found. The research-hook bug
that WAS found today is unusual precisely because it combined three
things that rarely co-occur: a swallowed exception, a caller that passes
a kwarg the callee never accepted, and NO test asserting the feature
still produced rows. That combination is now guarded (§5).

Recommendation (not implemented): the 28 broad silent excepts are
individually defensible but collectively unaudited. A cheap hardening is
to make `research_hook`-style capture paths assert non-zero rows in
tests, rather than trying to review 28 sites by eye.

## 5. REGRESSION TEST — this failure cannot recur silently

`tests/test_research_capture.py::TestEngineRecorderKwargContract` (4 tests):

- introspects the LIVE capture() call site in decision_engine.py, so the
  test tracks the engine instead of a frozen copy;
- asserts ResearchRecorder.capture() accepts every kwarg the engine
  sends (via inspect.signature, skipping if it gains **kwargs);
- asserts engine-shaped kwargs actually STORE a row and that
  research_hook.capture() returns True — a False there means an exception
  was swallowed, which is exactly how the bug hid;
- asserts a context-less caller still records, with context reading back
  None.

**Validated by reintroducing the bug**: removed the `context` param, 4
tests failed loudly, restored the fix, 17/17 pass. The test catches the
failure mode it was written for.

## 6. STALE CORPORA — what was affected, what was not

Rebuilt today (have `context`): XRP swing, XRP scalp, DOGE swing.
Still stale (lack `context`, built Oct 3-4): BTC swing/scalp,
ETH swing/scalp, SOL swing/scalp, DOGE scalp.

**Live trading is NOT affected.** The positive-cell gate in
`tools/demo_autopilot.py` reads `data/backtests/*_latest.json`, not the
research corpora. Stale corpora affect research conclusions only.

Research conclusions resting on stale corpora (re-derive before trusting):
- `tools/symbol_selection_scan.py` — its docstring still claims "XRPUSD's
  swing file is ZERO BYTES, so no volume claim about XRPUSD can be made";
  that is now false and the tool should be re-run.
- `tools/fvg_stop_width_scan.py` (the S-3 FVG verdict) — reads every
  candidates_*.jsonl; its 36,702-row corpus predates the context field.
  Its FAIL verdict is unlikely to flip (it was a fee-toll finding, not a
  context-feature finding) but the number is stale.
- `tools/maker_calibration_report.py`, `tools/pm3_diagnosis.py`,
  `tools/precision_methods_report.py`, `tools/clamp_distortion_audit.py`,
  `tools/reversion_port_fee_check.py`, `tools/scalper_offer_impact.py`.

## 7. CAVEATS ON THE DOGE RESULT (read before committing capital)

1. **One archive.** 18,274 candidates over the same 35-day window that
   produced three failed XRP hypotheses today. The causal walk-forward
   guards against in-sample fitting but cannot manufacture independence
   from a single regime.
2. **Signal-level only.** The corpus labels use a fixed 3R/1R walk. The
   engine trades real geometry, sizing, funding and 100x liquidation
   constraints. The engine-path verification (DOGE SWING backtest) was
   still running when this note was written — see §8.
3. **n is modest**: 96-141 OOS per fold. Adequate by the floor, thin for
   a capital commitment.
4. **FVG on DOGE is a fee-toll trap** (n=10,721, net -1.427R): the
   signal is good (38.6% WR, +0.545R gross) but its stops are so narrow
   the fee eats 1.971R. Do not enable DOGE FVG on the strength of its
   win rate alone — that is the exact mistake the S-3 work documents.

## 8. OPEN

- DOGE SWING engine backtest in flight (background, PID 13952).
- DOGE SCALP corpus still stale (needs rebuild).
- BTC/ETH/SOL corpora still stale (6 cells).
- Live gating remains UNARMED (LIVE_ALLOWED=False, no env vars, no kill
  switch) — unchanged all day, and DOGE's result does not change that:
  it earns a spot in the next verification stage, not in live capital.
