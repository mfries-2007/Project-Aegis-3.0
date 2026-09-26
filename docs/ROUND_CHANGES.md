# CHANGES LOG — what each backtest round taught us and what we changed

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
