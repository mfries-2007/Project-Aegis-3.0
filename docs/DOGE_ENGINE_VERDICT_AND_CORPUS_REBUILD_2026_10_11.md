# DOGE engine verdict, the positive-cell gate bug, and the corpus rebuild

**2026-10-11, continuation of the XRP/DOGE round.** Companion to
`XRP_DOGE_ROUND_2026_10_11_PM.md`. Everything here was measured on this
box today.

---

## 1. The DOGE SWING engine backtest contradicts the corpus walk-forward

The corpus walk-forward crowned **VWAP Reversion** (+0.3282R out-of-sample).
The engine backtest over the same 140,976 candles says the *portfolio* is
net-negative:

| metric | value |
|---|---|
| trades | 138 |
| win rate | 28.99% |
| net PnL | **-8.1725** |
| profit factor | 0.8097 |
| expectancy | -0.0592 |
| 95% CI | [-0.1567, +0.0440] |
| P(expectancy <= 0) | **0.8776** |
| max drawdown | 8.9545 |
| verdict | **EDGE NOT ESTABLISHED** |

The `XRP_DOGE_ROUND` doc flagged this gap as a caveat ("the corpus labels
use a fixed walk; the engine trades real geometry, sizing, funding and
liquidation constraints"). It is no longer a caveat — it is measured.

---

## 2. Why: fees are 90% of the loss, not the signal

Decomposing the export's `strategy_stats`:

| strategy | n | gross | fees | net | fees/gross | avgR |
|---|---:|---:|---:|---:|---:|---:|
| Donchian Breakout | 43 | +3.254 | 1.651 | **+1.639** | 0.51x | +0.221 |
| ADX Pullback | 5 | +0.977 | 0.145 | **+0.825** | 0.15x | +0.400 |
| FVG | 3 | +0.241 | 0.232 | **+0.013** | 0.96x | +0.167 |
| MACD Momentum | 29 | -1.767 | 2.000 | **-3.812** | loss | -0.155 |
| Order Block | 58 | -3.556 | 3.297 | **-6.837** | loss | -0.095 |
| **TOTAL** | **138** | **-0.851** | **7.325** | **-8.172** | | |

**Gross PnL is -0.851. Fees are -7.325.** The signal is essentially flat
before costs and the fee bill is what loses the money — 90% of the loss.

The split is decisive:

```
GROSS-POSITIVE  Donchian, ADX, FVG     n=51   gross +4.472   fees 2.028   net  +2.444
GROSS-NEGATIVE  MACD, Order Block      n=87   gross -5.323   fees 5.297   net -10.620
```

Context: `random_entry` on this window is **-0.262** over 30 trades and
`buy_and_hold` is **+0.157**. The current roster is 6.8x worse per trade
than random entry, entirely because 87 of 138 trades come from two
strategies that lose gross *and* pay the most fees.

---

## 3. The two-strategy drag holds in BOTH modes

Per-symbol retirement in this codebase is justified by cross-mode evidence
(see the SOL Donchian retirement, `config/strategy_config.py`). Both
suspects fail in both modes:

| strategy | SWING | SCALP | combined |
|---|---|---|---|
| **MACD Momentum** | n=29, PF 0.621, net -3.812, WR 24.1% | n=37, PF 0.665, net -5.044, WR 21.6% | **n=66, -8.856** |
| **Order Block** | n=58, PF 0.644, net -6.837, WR 25.9% | n=34, PF 0.793, net -2.517, WR 26.5% | **n=92, -9.354** |

Both clear `MIN_SAMPLE_FOR_VERDICT = 20` comfortably in each mode, both
PF < 1.0 in both, and the sign never flips. This is the same shape as the
SOL Donchian retirement (n=73, PF 0.62-0.70).

**This is roster surgery, not parameter tightening** — and that matters,
because the 2026-10-09 XRP Momentum note already established that raising
`min_confidence` on a losing signal "only shrinks the sample without
improving it".

If both are cut, the two DOGE legs go from:

```
SWING   -8.172  ->  +2.444   (n=51)
SCALP   -5.182  ->  +2.378   (n=52)
        -----       -----
        -13.354      +4.822
```

**Caveat that must travel with that number:** n=51/52 over a single
34-day window is thin, and cutting losers on the same data that showed
them losing is in-sample selection. The cross-mode agreement is the only
thing lifting it above that. A trimmed-roster re-run is required before
any capital is allocated — see §7.

---

## 4. Three strategies the engine never traded (root cause NOT yet pinned)

The corpus contains 8 strategies; the engine traded 5. Missing:
**VWAP Reversion** (1,360 candidates), **Range** (733), **Squeeze Breakout** (12).

Hypotheses ruled out, each by direct measurement:

| hypothesis | verdict | evidence |
|---|---|---|
| confidence floor | **no** | 100% of every strategy's candidates clear its floor (VWAP median conf 89 vs floor 70) |
| roster / `mode_disabled` | **no** | `is_strategy_enabled` is `True` for all 10 on both modes; DOGE has no `mode_disabled` |
| nightly pause gate | **no** | all 90 snapshots in `data/learning/memory.json` have `paused: []` |
| strategy class missing | **no** | `strategy/vwap_reversion.py` exists and imports |
| out-competed per candle | **no** | VWAP fired **alone** on all 1,360 candles (one candidate per candle) |
| its own fee wall | **no** | VWAP has the *widest* stop (median 0.570%) and *highest* fee-pass rate (57%) of any DOGE strategy |

So VWAP Reversion was the chosen signal on 1,360 candles, cleared every
gate up to the seam, and still produced zero trades. It dies **after** the
capture hook, in the gate chain that follows:

```
gate_confluence_conflict   (directional: strategy side vs confluence bias)
gate_tp_distance_floor     (TP < 0.45% of entry)
gate_fee_wall              (fees > 25% of stop)
gate_confluence_count      (< 2 directional reasons)
gate_strategy_invalid_late (strategy.valid is False)
```

**The most likely candidate is `gate_confluence_conflict`.** VWAP Reversion
is mean-reversion — it buys into weakness — while the confluence gate
refuses any BUY whose bias is SELL with `bear_score >= 60`. A contrarian
signal inside a trend-conformance gate is structurally the wrong shape.
That is a *hypothesis*, not a measurement: pinning it needs FUNNEL
instrumentation and an engine run, which was blocked while the corpus
rebuild held the machine.

**Why this is the highest-value open question.** VWAP Reversion is the
walk-forward winner (40.4% corpus WR, the best fee fit of any DOGE
strategy) and it currently contributes exactly nothing.

---

## 5. The `refused_by` diagnostic is blind on SWING

All 18,274 DOGE SWING rows report `refused_by = "not_structural_strategy"`.
That is **by design and misleading**: on SWING only `ETH ADX Pullback` is on
`SWING_STRUCTURAL_STRATEGIES`, so `structural_ok` is `False` for everything,
and the ternary short-circuits *before* it can reach `fee_wall` or `tp_floor`.

```python
"refused_by": (
    "no_geometry"              if not (structural_sl and structural_tp) else
    "not_structural_strategy"  if not structural_ok else   # <-- always here on SWING
    "fee_wall"                 if not fee_wall_ok else
    "tp_floor"                 if not tp_floor_ok else
    None
)
```

The recorder's own comment says *"naming the specific rule is the entire
point of capturing here."* On SWING it names the same non-rule every time.

The raw booleans **are** stored on the row (`fee_wall_ok`, `tp_floor_ok`),
so nothing is lost — but every tool that groups on `refused_by` is
mis-reporting. The real refusal data for DOGE SWING:

| strategy | n | fee_ok | tp_ok | median stop |
|---|---:|---:|---:|---:|
| FVG | 10,721 | 44 (0.4%) | 1,934 | 0.077% |
| Order Block | 3,589 | 1,374 (38%) | 2,813 | 0.374% |
| VWAP Reversion | 1,360 | 774 (57%) | 1,124 | 0.570% |
| ADX Pullback | 992 | 124 (12%) | 992 | 0.328% |
| Range | 733 | 2 (0.3%) | 340 | 0.064% |
| MACD Momentum | 556 | 0 (0%) | 108 | 0.087% |
| Donchian Breakout | 311 | 37 (12%) | 311 | 0.318% |
| Squeeze Breakout | 12 | 0 (0%) | 12 | 0.306% |

---

## 6. LIVE GATE BUG: `--require-positive` never read the exports

**This was the most consequential find of the session.**

`tools/demo_autopilot.py` documents `MEASURED_POSITIVE_CELLS` as:

> Cells with measured positive expectancy in `data/backtests/*_latest.json`.
> Trading the net-negative cells is the single easiest way to lose the account...

`symbol_allowed()` consulted **only the hardcoded frozenset**. It never
opened those files. The set had drifted:

| cell | in allowlist | comment claimed | today's export |
|---|---|---|---|
| DOGEUSD SWING | yes | "+3.00 net, n=73" | **-8.17 net, n=138, exp -0.0592, P(exp<=0)=0.878** |
| BTCUSD SWING | yes | "+2.62 net, n=42" | **exp -0.0525, n=46, P(exp<=0)=0.615** |

So `--require-positive` — the flag an operator sets *specifically* to avoid
trading losing cells — approved both. The test suite pinned the stale fact
(`assert run.symbol_allowed("DOGEUSD", "SWING")[0] is True`), so the safety
net enforced the bug rather than catching it.

### Fix applied

1. `MEASURED_POSITIVE_CELLS` is now a **necessary** condition, not a
   sufficient one. `symbol_allowed()` re-reads the cell's own export via the
   new `_cell_export_positive()`.
2. **Fail-closed on unknown**: a missing or unreadable export returns `None`
   and the cell is refused (`backtest_export_unreadable`) — the same rule
   `check_halt()` already applies to an unknown balance.
3. BTC SWING and DOGE SWING retired from the set, with the measurements
   recorded in the comment so the next reader does not have to rediscover them.
4. Four regression tests added, including one that proves the export re-read
   can refuse an *allowlisted* cell — the exact failure mode that shipped.

`expectancy > 0` is the whole test, deliberately: `sufficient` is **not**
required, because ETH SWING is n=19 against a 30-trade floor and the operator
kept it knowingly. The sample bar stays an operator decision rather than
being smuggled in behind a safety fix.

Gate behaviour now, under `--require-positive`:

```
ETHUSD SWING   on=True  export=True   TRADES
SOLUSD SCALP   on=True  export=True   TRADES
XRPUSD  SWING  on=True  export=True   TRADES
BTCUSD  SWING  on=False export=False  refused
DOGEUSD SWING  on=False export=False  refused
PAXGUSD *      on=False export=None   refused  (no export file -> fail closed)
```

`tests/test_demo_autopilot.py` — 26/26 pass. `core.syntax_verify` clean.
The file is pure CRLF; edits were byte-level to avoid a universal-newline
rewrite of all 685 line endings.

**Not changed:** with `require_positive=False` the behaviour is identical to
before. This only tightens the flag that was already meant to be strict.

---

## 7. Corpus rebuild: status and what rested on the stale data

Seven corpora were built 2026-10-03/04, before `context` existed (every
`capture()` raised `TypeError` and `research_hook` swallowed it by design).
All were backed up first to `data/backups/research_stale_2026_10_11/`
(23 MB, 7 files, each verified `with_context=0`) before any overwrite.

Rebuild: `tools/research_scan --candles 50000 --write`, sequential, one
engine at a time. 50k candles = ~34 days, which is what every existing
corpus used.

| corpus | rows | context | status |
|---|---:|---:|---|
| BTCUSD swing | 5,890 | 5,890 | rebuilt |
| BTCUSD scalp | 1,907 | 1,907 | rebuilt |
| ETHUSD swing | 4,983 | 4,983 | rebuilt |
| ETHUSD scalp | 2,000 | 2,000 | rebuilt |
| SOLUSD swing | 9,718 | 0 | running |
| SOLUSD scalp | 9,789 | 0 | running |
| DOGEUSD scalp | 18,361 | 0 | queued |
| DOGEUSD swing | 18,274 | 18,274 | already fresh |
| XRPUSD swing | 16,478 | 16,478 | already fresh |
| XRPUSD scalp | 2,622 | 2,622 | already fresh |

Log: `logs/corpus_rebuild_2026_10_11.log`.

### Decisions that rested on the stale corpora — FLAGGED

1. **Meta-label gate NO-SHIP (2026-10-04, `docs/ROUND_CHANGES.md`).**
   Recorded in code as `META_SHIP_DECISION = "research_only"`.
   **The doc already self-flags this**: *"The corpus predates the PM-2/PM-4
   entry-time features and will be regenerated; this AUC and net R will
   both move."* That regeneration is what this rebuild is. The verdict is
   now **revisitable** — it should be re-evaluated against a corpus that
   actually carries `context`, not left standing on a run that was
   acknowledged as provisional when written.

2. **S-3 FVG walk-forward FAIL (2026-10-04, same file).** Ran over 36,702
   FVG candidates drawn from the stale BTC/ETH/SOL/DOGE-scalp corpora, and
   produced the corpus-survival table that is the stated root cause
   (only 0.58% of candidates survive a 0.40% stop filter). The conclusion
   *"FVG stays disabled for real capital. S-3 stays open"* rests on those
   counts. Re-run before it is cited again.

3. **`--require-positive` allowlist** — not corpus-derived (export-derived),
   but the same failure shape: a hand-maintained copy of a measured fact
   that rotted. Fixed in §6.

**Not affected:** the live positive-cell gate reads `data/backtests/*_latest.json`,
not the research corpora, so stale corpora never influenced live trading
decisions directly. And the XRP conclusions rest on the XRP corpora, which
were already rebuilt today with context.

### Data-consistency issue found during the rebuild

Strategy names are **not** uniform across corpora:

```
BTCUSD swing   'BTC FVG', 'BTC CHOCH', 'BTC ADX Pullback', ...   (100% prefixed)
ETHUSD swing   'ETH FVG', 'ETH Range', 'ETH Squeeze Breakout' ... (100% prefixed)
XRPUSD swing   'XRP Order Block', 'XRP Momentum', ...             (100% prefixed)
DOGEUSD swing  'FVG', 'Order Block', 'Range', ...                 (0% prefixed, base names)
```

DOGE has no strategy package of its own and falls back to the shared
classes, so it records base names while every other symbol records
prefixed ones. Any cross-symbol analysis grouping on the raw `strategy`
field fragments DOGE away from BTC/ETH/SOL. `strategy.registry.base_strategy_name()`
is the normaliser — any tool that skips it will mis-group.

---

## 8. Recommendation: DOGE and real money

**DOGE is not ready to join XRP for real capital today.** Its own engine
backtest says `P(expectancy <= 0) = 0.878` with the current roster.

The path is not parameter tuning:

1. **Cut MACD Momentum and Order Block on DOGE, both modes.** Evidence in
   §3 meets the house standard (both modes, n=66 and n=92, PF < 1.0, sign
   stable). This is the single change that converts the account from
   -13.35 to +4.82 across the two legs.
2. **Re-run both DOGE legs** on the trimmed roster and read the new
   expectancy CI. Only a positive `expectancy_ci` with a sensible
   `prob_expectancy_leq_zero` justifies capital — and now that §6 is fixed,
   the gate will read that number rather than a comment.
3. **Pin down §4 (VWAP Reversion)** before deciding. It is the best
   fee-fitting, highest-WR signal on DOGE and it currently trades zero
   times. If `gate_confluence_conflict` is what kills it, that is a
   design question about mean-reversion signals inside a trend gate — not
   a DOGE question.

XRP SWING remains the only cell with both a positive export (+0.9275
expectancy, P(exp<=0)=0.123) and enough trades to matter. It keeps its
place; DOGE earns its way in via steps 1-2.
