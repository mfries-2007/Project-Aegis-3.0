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
