# Research pass 2026-09-30 — new strategy engines and where they came from

Companion to the round-7 scalp-frequency work. Five candidate families
were researched (the four you listed plus a Donchian exit refinement);
**three engines were implemented**, one was already implemented the day
before (RSI(2)), and the fifth (Donchian trailing) was folded into the
existing BTC mould rather than a new file.

---

## 1. VWAP session-band reversion → `strategy/vwap_band_scalp.py`

**What the research says.** Intraday VWAP-band mean reversion (price
stretched to VWAP ± N×ATR, fading back to the session's volume-weighted
fair value) is a staple of documented intraday systems — Session-VWAP
Bollinger variants across the freqtrade and jesse corpora. The ATR-
normalized band (rather than a raw price offset) keeps the trigger
comparable across symbols and vol regimes.

**Why AEGIS needs it.** We already had `VWAP Reversion`, but it is
caged to the RANGING regime and scored **zero trades in rounds 4-6**
— an engine that never fires. This port drops the regime cage to
RANGING|VOLATILE, uses the ATR-normalized band, and demands an RSI
exhaustion stamp (fade only on stretched+rolling, not merely far).

**Design.** Entry: price ≥ VWAP+2.5×ATR with RSI14 ≥ 70 (SELL mirror
for BUY). Confidence from band depth, RSI extremity, capitulation
volume, rejection wick; capped at 86 (MR never out-ranks trend
conviction). Geometry: 1.5× 5m-ATR stop, 1R target — the high-winrate
shape. BTC mould deepens the band to 2.8 ATR (1m noise is larger);
ETH mould shallows it to 2.3 ATR (ETH respects VWAP more cleanly).

**Fire rate (measured on our own archives):** BTC 29 valid fires /
224 samples; ETH 165 / 1534 — third-highest fire rate on both rosters.

## 2. Bollinger + RSI band reversion → `strategy/bb_rsi_reversion.py`

**What the research says.** Close outside the 20/2 band with an
opposing RSI extreme is the most replicated high-trade-count reversion
pattern in the retail quant corpus (freqtrade community strategies,
backtrader samples, TradingView scripts). Exit is the band mid (SMA20).

**Why a second reversion engine next to RSI(2).** They disagree on
purpose: RSI(2) fires on 2-bar stretch (fastest, most trades); BB+RSI
fires on band breaches — a slower, deeper excursion. Two timescales of
the same edge family; the round gates keep whichever earns.

**Design.** Entry: breach ≥ 0.25×ATR beyond the band with RSI ≥ 65
(SELL) / ≤ 35 (BUY). Exit honesty: TP is the band mid with a fee-wall
check — if the mid is closer than the stop (R<1) the trade is skipped
rather than re-geometried. SL pads 0.6×ATR beyond the breach. BTC
tightens the RSI filter to 30/70 (BTC band-scraping chop); ETH widens
the stop pad to 0.8 ATR (ETH retests the breach before reversing).

**Fire rate:** BTC 6 / 224; ETH 31 / 1534 — the selective one, by
design (it is the deep-excursion specialist).

## 3. Keltner channel squeeze → `strategy/keltner_squeeze.py`

**What the research says.** Raschke-style Keltner breakout: price
coiling INSIDE the EMA20±1.5×ATR channel, then closing through the
boundary with momentum. Distinct from our existing Squeeze Breakout
(candle-range coil + Bollinger expansion) — different detectors fire
on different days, and the gates keep the winner.

**Design.** Coil = COIL_PERIOD bars all closing inside the channel
(the breakout bar excluded from its own coil — the anti-lookahead rule
the roster already uses). Expansion = boundary close-through with
momentum ≥ 1×ATR over the coil window. Trend geometry: 1.25× ATR stop,
2R target (2.5R on the ETH mould — round-6 showed ETH trends travel
further). BTC mould lengthens the coil to 14 bars and demands 1.2 ATR
of momentum (frequency traded for hit quality).

**Fire rate:** BTC 1 / 224, ETH 7 / 1534 — rare by design; squeezes
are events, not rhythm.

## 4. RSI(2) Connors reversion — already live since yesterday

`strategy/rsi_reversion.py` + BTC/ETH moulds (commit 99a591b). The
only widely-replicated 70-79% WR short-horizon pattern; first evidence
lands in round 7. **Fire rate: BTC 33 / 224, ETH 250 / 1534 — the
scalp-frequency workhorse.**

## 5. Donchian trailing exit — folded into the BTC mould, not a new file

The research finding (mid-channel Donchian exits improve trend-riding
WR) matches what round 6 already showed: the 2R→2.5R partial-profit
tune passed its gate (n=34, PF 1.66). Rather than adding a parallel
strategy file for the same signal, the trailing/partial logic stays in
`strategy/btc/donchian_breakout.py` where the evidence already is. No
new code until a dedicated backtest leg shows the mid-exit variant
beats the current partial design on the same window.

---

## Wiring (all six per-symbol files)

- Registry: `strategy/registry.py` — BTC 14 classes, ETH 13.
- Rosters: `strategy/btc/roster.py`, `strategy/eth/roster.py`.
- Config: SCALP-only via `mode_disabled` on SWING; confidence floors
  62 (MR engines) / 65 (Keltner); RANGING regime multiplier 1.10 for
  the two band-reversion engines.
- **Inert until round 8**: round 7 is mid-flight on the pre-port code
  for its BTC legs; nothing was changed mid-round. First evidence +
  verdicts against the pre-registered gates land next round.

## What each engine adds to the scalp-rate goal

| Engine | Role | Expected effect |
|---|---|---|
| RSI(2) | fast stretch | most fires, WR engine |
| VWAP Band | session-fair-value fade | second-most fires |
| BB+RSI | deep excursion specialist | fewer, deeper trades |
| Keltner | rare trend expansion | 2R+ winners, balances MR WR |

The three reversion engines together raise the theoretical scalp fire
rate ~4× over the round-6 roster on measured fire counts; WR>50% is
the gates' job, not the design's claim.

---

## VERDICT ADDENDUM — 2026-10-03 (S-2a): the 4× claim is FALSIFIED

The paragraph above promised a ~4× scalp fire rate and pre-registered
that "first evidence + verdicts against the pre-registered gates land
next round." Both halves of that promise failed, and the failure is
recorded here rather than quietly edited out.

**Verdict: HELD PENDING MAKER EVIDENCE. Not retired, not kept.**
Recorded as `HELD_PENDING_MAKER_EVIDENCE` in
`config/strategy_config.py`; the four engines stay in the roster and
keep their `min_confidence` floors.

**The fire rates above never reached the tape.** The counts in this
document (BTC 29/224 VWAP Band, ETH 165/1534, RSI(2) ETH 250/1534)
are *signal-layer* fires counted by `tools/strategy_probe.py` — a
strategy producing a candidate. Round 8 measured **0 trades** from all
four engines on both symbols. A 4× rise in signal fires and a total of
zero executed trades are not in tension: the ~4× claim is about the
wrong layer, and it should never have been written as a roster-level
promise. **Zero trades is what the evidence says, and it is the only
trade-layer number ever measured for this cohort.**

**Why "structurally fee-blocked" was the wrong reason.** Round 8
attributed the zero to the fee wall (5m-ATR stops ~0.1% vs a ~0.47%
floor). The round-8.1 autopsy found the real cause: a config keying
bug — the ports were registered under per-symbol names
(`"BTC RSI Reversion"`) while every gate lookup strips the prefix
first, so `is_strategy_enabled` returned `False` and the engines were
**never evaluated on any backtest leg or paper tick since creation**.
Two further bugs suppressed them on the paths that would have run them
(a hardcoded confidence-70 wall overriding the configured 62-65
floors; and the engine refusing its own geometry at the fee wall).
The stated cause was separately removed by the round-8.1 stop clamp,
which makes candidates fee-viable by construction. **A zero produced
by code that never ran is not evidence about fees.**

**Why not RETIRE.** `decision/strategy_gates.py` returns
`INSUFFICIENT_EVIDENCE` below `MIN_SAMPLE_FOR_VERDICT = 20`. Both prior
retirements in this repo carried measured money (Pullback PF 0.47
n=57; Liquidity Sweep −19.65 cumulative over three rounds). Retiring a
cohort at n=0 would be a verdict invented after the fact — precisely
what pre-registration exists to prevent.

**Why not KEEP either.** Nothing has cleared a gate. "Inert" is not
"passing".

**What is still owed, and the trap in it.** All four engines are
`mode_disabled` on **both** SCALP and SWING for BTC and ETH. They are
therefore *unable to accumulate the evidence that would settle this
hold* — a hold that cannot collect evidence is an indefinite retirement
with better manners. Pre-registered next step: re-enable these four on
SCALP only, on BTC and ETH, and let one full archive leg run. The SCALP
unit suspension (round 7) is a separate decision and stays; this
re-enable is scoped to the reversion family alone.

**The unlock is still the maker path, not softer filters** — but note
the discount threshold is *not* the unlock the operator can reach:
`floor = 0.00472 x (1 - d) <= 0.0010` implies **d = 78.8%**, and the
account's measured evidence is nowhere near it. A filled maker rest
(0.3304% floor at p=1) is the only lever in reach, and it needs R-3's
measured fill rate before it can be believed.

---

## MEASURED 2026-10-03 — why "repair the geometry" is not a free fix

The obvious response to "hold" is "just widen the stops". Measured, that
is a much bigger change than it sounds, and it is why the verdict is a
hold rather than a re-tune.

Every one of these engines sets its stop as `STOP_ATR_MULT x 5m-ATR`, so
the width they emit is knowable from ATR alone — no signal required.
Measured on the BTCUSD 1m archive, 684 windows of 1500 candles
(`tools/reversion_port_fee_check.py`, `python -m pytest
tools/reversion_port_fee_check.py -q -s`):

| | 5m-ATR as % of price |
|---|---|
| 10th percentile (quiet — where reversion fires) | **0.0448%** |
| median | **0.1132%** |
| fee-wall floor | **0.4720%** |

Emitted stops, from each engine's own multiplier:

| Engine | mult | stop | vs floor |
|---|---|---|---|
| VWAP Band Scalp | x1.5 | 0.0671% | below |
| RSI Reversion | x1.5 | 0.0671% | below |
| BB RSI Reversion | x0.6 | 0.0269% | below |
| Keltner Squeeze | x1.25 | 0.0559% | below |

Clearing the taker floor needs **~10.5x ATR** at the quiet end and
**~4.2x** at the median. A filled maker rest (floor 0.3304%) brings that
to ~7.4x and ~2.9x.

**So the round-8 conclusion survives the keying-bug correction even
though its stated cause did not.** These ports are not fee-blocked
because they were never evaluated, and they are not blocked because
their *signals* are weak — they are blocked because **their geometry is
narrow relative to their own firing conditions.** A mean-reversion
engine fires precisely when the market is quiet, and quiet is exactly
when ATR is smallest, so the two facts compound: the engine is designed
to fire at the one moment its stop is least able to pay for itself.

**Why that makes repair an operator decision, not a tune.** These are
`TP_R = 1.0` engines — the high-winrate shape the research pass was
justified on. Widening the stop to 4-10x ATR moves the target with it,
because the target is defined as a multiple of the stop. A 1R target on
a 10.5x-ATR stop is not the strategy that was researched; it is a much
larger bet per trade on a much rarer move, and it would be entered on
exactly the quiet tape that produced the signal. Silently re-geometried,
it would look like evidence for a strategy that was never tested.

Note also that the round-8.1 stop clamp already widens any stop up to
the floor, so these engines are **not refused at the wall today** — an
enabled port would trade at floor geometry. The trade is feasible. What
is unknown is whether it wins, and only a measured leg can say.

**What would actually settle it**, in order of cost:

1. Re-enable the four on SCALP alone (they are `mode_disabled` on both
   modes today, so they cannot accrue the n>=20 any verdict needs) and
   run one full archive leg at current geometry, now measurable because
   the clamp is in place. Cost: one leg.
2. If the leg shows trades that lose to fees, the maker path (R-3) is
   the unlock — a filled rest moves the floor 0.4720% -> 0.3304%.
3. Only if (1) shows a real signal edge worth keeping, is a wider-stop
   variant worth pre-registering as its own experiment with its own
   gate. Not before.

