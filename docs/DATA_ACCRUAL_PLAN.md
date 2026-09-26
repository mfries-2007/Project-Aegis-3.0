# Data Accrual Plan — labeled learning rows

Measured 2026-09-21 (phase 14 panel computes the headline live).
**Re-audited 2026-09-21 22:05 with the per-day histogram — see the
section at the bottom; the 9.1/week average is misleading and the
recent true rate is ~6x lower.**

## Where we stand

| Quantity | Value (measured 2026-09-21) |
|---|---|
| Labeled learning rows | 41 |
| Accrual rate | **9.1 rows/week** (41 rows over 31.7 days) |
| Ships eligible now | 0 (trainer keeps the model: OOS AUC 0.286 < 0.55) |
| Evidence cells with n≥30 | 1 (not dampening — expectancy positive) |

## Gates on the path, in the order they bind

1. **n=30 per cell / ship gate** (MIN_CELL_TRADES, MIN_SHIPPED_ROWS):
   the first bar. At 9.1/week a single active strategy|regime cell
   fills in ~3.3 weeks **of its own trades** — but the accrual is
   spread across cells, so the binding constraint is per-cell
   concentration, not the total.
2. **Trainer ship gate** (OOS AUC > 0.55 AND positive EV subset AND
   n≥30 at cutoff AND beats the shuffled-label null by 2σ): needs
   hundreds of rows to have any chance; the null-model gate alone
   demands enough data to separate signal from shuffle noise.
3. **Evidence-table validation** (50 per cell, WR ≥ 80%): the
   research-trust bar; months away at current rates.
4. **Statistical validation** (Wilson bounds, OOS stability): applies
   after the above; not the bottleneck.

## Projections at the measured rate (unleveraged)

| Target | Weeks | ETA |
|---|---|---|
| 100 rows | ~7 | ~2026-11-06 |
| 300 rows | ~29 | ~2027-04-09 |
| 1000 rows | ~106 | ~2028-10-01 |

## The honest conclusion

At 9.1 rows/week the ML model does not earn shipping weight on any
plausible horizon — **the bottleneck is row production, not model
quality**. The levers, in impact order:

1. **Demo automation uptime** — every automated demo close is one
   labeled row. The demo loop is the only source of REAL labeled rows
   (backtest rows are not decision-context rows). Uptime hours map
   ~linearly to rows.
2. **Verify the legacy SQLite population (checked 2026-09-21):**
   `ingest_all()` reports 41/41 already ingested — the JSONL learning
   sources are fully covered. The SQLite `trades` table holds ~92
   further rows that are NOT wired into the learning pipeline; if any
   carry decision context they are a one-time backlog worth ~10 weeks
   at current rates. Worth a dedicated migration pass before assuming
   the 9.1/week rate is the ceiling.
3. **More symbols per hour** (when supported): doubles rows without
   doubling calendar time.
4. **Do NOT**: relax ship gates, lower MIN_SHIPPED_ROWS, or train on
   backtest rows to "fill the store" — that manufactures exactly the
   small-sample lies the whole pipeline exists to prevent.

## Review triggers

- Re-measure after the next round (row count, per-cell concentration).
- If the ingestion fix lands, regenerate this table — all ETAs halve.

## Re-audit (2026-09-21 22:05) — the per-day histogram rewrites the plan

Rows by close date (all 41):

```
2026-08-19: 27   <- one-day bulk import (legacy SIGNAL backfill)
2026-08-20:  3
2026-08-21:  2
2026-08-26:  2
2026-08-27:  1
2026-09-18:  4   <- first demo-loop day
2026-09-20:  2
```

Findings the 9.1/week average hides:

1. **33 of 41 rows (80%) are one day** — the Aug 19 legacy SIGNAL
   backfill. The pipeline does not "produce 9.1/week"; it imported a
   backlog once and has produced almost nothing since.
2. **Zero rows Aug 27 -> Sep 18** — a 22-day production gap with the
   paper loop not generating closes.
3. **The demo loop has produced 2 rows ever** (both Sep 18-20). The
   "only source of real decision-context rows" is effectively at
   startup, not running.
4. **Recent true rate: 6 rows in the last 33 days ≈ 1.3/week.**
5. **80% of rows belong to Trend Following — retired 2026-09-20.**
   The only cell approaching n=30 is a strategy that no longer
   trades. Usable rows for the current roster: ~11.
6. **2 rows are SMOKE_TEST pollution** and should be excluded or
   purged from any verdict input.

Corrected projections at the honest recent rate (1.3/week): 100 rows
~mid-2028; the ML ship gate on hundreds of rows is **not reachable on
the current architecture at all**. The plan's lever list is therefore
now ordered by urgency:

1. **Fix demo-loop throughput and uptime FIRST** — it produced 2 rows
   in a month. Two sub-levers: (a) the loop only ran one day — make
   it a scheduled, monitored job with a health check; (b) closes per
   running hour — the strategy selection, fee wall, and confidence
   stack decide how often candidates become trades; measure
   candidates-per-hour on demo before changing anything.
2. **Purge SMOKE_TEST rows** from the learning store (and stop the
   smoke fixtures from writing there).
3. **SQLite legacy migration** (~92 rows outside the pipeline) — a
   one-time check worth ~10 weeks at the OLD rate, ~70 weeks at the
   true one; do it, but it is not the fix.
4. **Second symbol on the demo loop** doubles throughput only after
   lever 1 makes throughput nonzero.
5. **Unchanged: do NOT relax ship gates or train on backtest rows.**

The honest one-line conclusion: **the pipeline was never starved by a
slow model — it is starved by a demo loop that has barely run.** Every
ETA in this file before this re-audit was a projection from a one-day
import masquerading as a rate.

## Re-audit (2026-09-25) — uptime is the whole story, with numbers

The execution journal now answers the "why" precisely:

| Day | App-active hours | Journal rows |
|---|---|---|
| 2026-09-18 | 4 h (13:00-16:59) | 244 |
| 2026-09-19 | 3 h (06:00-19:59, sparse) | 108 |
| 2026-09-20 | 3 h (04:00-06:59) | 99 |
| 2026-09-21 → 09-25 | **0** | **0** |

The demo automation layer has produced nothing since Sep 20 because the
app has not run since Sep 20. Rows accrue only while the terminal is
open; 3-4 h/day is the measured ceiling so far.

### The doubling plan (concrete, in order of leverage)

1. **Scheduled uptime (≈3-4x):** mirror the `AEGIS_BacktestRound`
   pattern — a Windows Task Scheduler job that starts AEGIS daily at a
   fixed hour with the DEMO toggle default-on behind ARM, plus a
   heartbeat health-check row per hour. Target: 12 h/day
   (covers EU + US sessions) this week; 24/7 when the laptop is
   dedicated. Each additional active hour is the ONLY source of new
   labeled rows today.
2. **Symbol coverage (≈2x) — DONE 2026-09-26:** add SOLUSD and DOGEUSD to
   `config/instruments.py` + `symbol_service.available()` — both
   verified against Delta India's product API on 2026-09-25
   (SOLUSD: 1 SOL/lot, tick 0.0001; DOGEUSD: 100 DOGE/lot, tick
   0.000001). Four symbols double candidate density per active hour
   AND double the maker-trial rest population.
3. **Fill-poll cadence (small):** keep the 5m decision cadence (label
   quality depends on it); the recorder's 5s position poll is already
   fast enough for fill detection — no change needed. Do NOT chase
   1m decisions: they triple rows but each row is worth less, and the
   fee wall punishes frequency harder than any gate.

Combined potential ≈ 6-8x the historical rate (~60 rows/week
equivalent), gated by how many candidates actually clear the fee wall
per hour. The trainer ship gate (hundreds of rows) remains the long
pole — weeks at 60/week, not years at 9.
