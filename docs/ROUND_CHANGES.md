# CHANGES LOG — what each backtest round taught us and what we changed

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
| Reversion ports (VWAP Band, BB RSI, Keltner, RSI2) | **ZERO trades — structurally fee-blocked, not signal-blocked**: taker round-trip 0.118% + the 25%-of-risk fee wall forces stops ≥~0.47% of price; the ports' 5m-ATR stops are ~0.1%. Their unlock is the maker-entry path (~10x cheaper fills), not softer filters |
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
MIN_VIABLE_STOP_FRACTION (0.48%) — candidates are viable BY
CONSTRUCTION; quiet regimes get the fee-floor stop, volatile regimes
keep the wider ATR stop (487 swing fires rescued the same way).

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
