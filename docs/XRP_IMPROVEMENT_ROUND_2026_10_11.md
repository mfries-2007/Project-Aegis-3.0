# XRP improvement round — 2026-10-11 (measured, honest)

Asked: improve the XRP strategies toward the 70%+ win-rate mark.

Measured answer: **the raw XRP signal cannot reach that mark by parameter
tuning**, and this round proves it rather than asserting it. What it DID
produce is one repo-wide bug fix that was silently disabling research for
every symbol, plus a rebuilt XRP corpus that makes the question answerable
at sample sizes worth trusting.

All numbers below are measured on real candles / real exports, not assumed.

## 1. THE FIX — a repo-wide silent research failure (2026-10-11)

`decision/decision_engine.py` has spread `**_market_context_kwargs(...)`
into the research-candidate capture since the 2026-10-04 schema extension
(`learning/corpus_schema.market_context`). But
`backtesting/research_recorder.py::ResearchRecorder.capture()` never gained
the `context` parameter, so every call raised:

    TypeError: ResearchRecorder.capture() got an unexpected keyword argument 'context'

`decision/research_hook.capture()` swallows every exception BY DESIGN (a
diagnostic must never break a live trade), so the failure was invisible:
**every research scan silently recorded 0 rows, for every symbol.**
The XRP 0-byte corpus was the visible symptom of a repo-wide silent bug.

- Fixed: `capture()` now accepts `context=None` and stores it nested.
- Verified: a 3,000-candle XRP slice went 0 -> 168 labelled rows.
- The other corpora (BTC/ETH/SOL/DOGE, Oct 3-4) are STALE — written
  before the `context` kwarg existed. Any decision made on them since
  Oct 4 was made on a corpus no new scan could refresh.

## 2. REBUILT XRP CORPUS (the 0-byte gap is closed)

`tools/research_scan.py --symbol XRPUSD --mode SWING|SCALP --candles 50000 --write`

- SWING: 16,478 labelled candidates (was 0 bytes)
- SCALP: 2,622 labelled candidates (no file existed)
- Fee-free win rate: Momentum 26.5%, Order Block 23.7%, Donchian 29.7%

These are the SIGNAL's win rates before fees. Break-even for a 3:1 payoff
is 25%. The raw XRP signal sits AT break-even.

## 3. WHY TUNING CANNOT REACH 70% — every lever tested, all negative

Tested on the 16,478-row SWING corpus and the fresh binary exports.

### The core arithmetic (this is the whole story)
- raw signal WR: 25.6%, payoff 3:1 -> gross expectancy **+0.045R**
- fee toll at list taker (0.118% RT): **0.298R per trade**
- net: **-0.253R**

The signal's gross edge is 6.7x smaller than its fee toll. That single
fact decides everything below.

### Lever 1: stop/target geometry — SCALP is unsalvageable, SWING already optimal
`tools/xrp_geometry_sweep.py` re-walks every emitted trade at other geometry.
- SCALP: holding the target and widening the stop lifts WR 27.9% -> 48.8%
  but net stays NEGATIVE in every cell (best -0.103R). At stop x3.0 gross
  goes from +0.044R to -0.038R — each win is worth 1/3 the R while WR
  doesn't triple. **No geometry saves SCALP.**
- SWING: as-emitted (stop x1.0) IS the best cell (+0.370R). Widening
  degrades it monotonically. **Do not touch SWING geometry.**

### Lever 2: confidence floor — inverting was ledger noise
The 38-trade export suggested conf 70-80 (58% WR) beats 80-90 (38%).
On 16,478 rows the gradient is 24.0-28.5% — weak, flat, mass at 90+.
**The confidence floor is not a lever.** Do not tune it on 38 trades.

### Lever 3: stop-width filter (the FVG S-3 fix) — does not transfer
Unlike FVG (which flipped positive), XRP net R stays -0.23 to -0.29 at
every cutoff from 0.2% to 1.0%. **The stop-width filter cannot rescue
XRP**, because the raw signal is at break-even before fees.

### Lever 4: time-of-day / day-of-week — in-sample artifact
Context showed day_of_week -10.7pp, hour_utc +6.4pp. Causal walk-forward
(`tools/xrp_time_filter_walkforward.py`) picked hour_8_20 every fold;
mean OOS advantage over trading everything was **+0.0133R** — below the
0.05R materiality floor. Verdict: **FAIL. Do not wire it in.**
(NB: an earlier gate version PASSed on delta > 0. That PASS was vacuous
and was amended, exactly as the FVG S-3 amendment warns.)

### Lever 5: exit horizon — 2h -> 12h lifts WR only to break-even
WR by resolution horizon: 2h 21.6%, 4h 24.1%, 8h 25.5%, 12h 26.1%.
Losers stop out at median 25 bars; winners resolve at 67. A longer hold
buys ~4pp, landing exactly at the 25% break-even. **No horizon clears fees.**

### Lever 6: maker entry — even FREE entries do not save it
taker/taker -0.253R | maker entry -0.164R | maker/maker -0.075R |
**free entries: gross is still only +0.045R.**
Cutting fees to zero leaves a signal that earns 0.6pp of edge.

## 4. WHAT THIS MEANS

- **70%+ WR is not reachable** for XRP at list-tier fees on the current
  signal. It would need a signal whose break-even is far below 25% —
  i.e. a materially better entry, not a better-tuned exit.
- The honest options for XRP real money are unchanged and this round
  strengthens them: a genuinely better entry signal, a cost structure the
  current account does not have, or not trading it.
- SCALP is now retired from the demo positive-cell whitelist (earlier
  today) and this round proves that was correct: no geometry rescues it.

## 5. ARTIFACTS

- `backtesting/research_recorder.py` — the `context` bug fix (repo-wide).
- `tools/xrp_geometry_sweep.py` — counterfactual stop/target re-walk.
- `tools/xrp_time_filter_walkforward.py` — causal time-filter gate.
- `tools/xrp_capture_probe.py`, `tools/xrp_corpus_bug_probe.py`,
  `tools/xrp_swallowed_error_probe.py` — the diagnosis chain.
- `data/research/candidates_XRPUSD_{swing,scalp}.jsonl` — rebuilt corpus.

## 6. STANDING CAUTION

The `context` fix means every research scan was silently broken for a
week. Corpora for OTHER symbols are stale (Oct 3-4) and cannot be
refreshed until this fix. Any strategy decision made on them since Oct 4
should be re-derived before it is trusted.
