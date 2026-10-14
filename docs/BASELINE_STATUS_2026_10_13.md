# Gate 0 baseline - XRP/DOGE real-money plan

**Frozen (UTC):** 2026-10-14T08:24:53+00:00  
**Git HEAD:** `bbab58263c3cc8d99aeaf16a7894eeced4694983`  
**Branch:** `main`  
**Dirty files at freeze:** 201 (shared multi-agent tree)  
**LIVE_ALLOWED:** `False`  
**kill switch present:** `False`  
**heartbeat:** `{'at': '2026-10-14T08:20:44+00:00', 'started_at': '2026-10-14T08:05:36+00:00', 'pid': 1892}`

This bundle is the immutable Gate-0 baseline the ordered work plan depends on. The four in-scope cell exports are copied here with a hash-stamped filename, and every metric below is read back from the ARCHIVED copy, so this sheet describes exactly what was preserved even if a backtest round overwrites the live `*_latest.json` while this ran. No order was placed; no ledger was edited; no secret read.

## In-scope cell exports

| Symbol | Mode | n | expectancy | net PnL | WR% | fee share% | P(exp<=0) | archived file | sha256 |
|---|---|---|---|---|---|---|---|---|---
| XRPUSD | SWING | 41 | 0.8515 | 34.9117 | 43.9000 | 31.0700 | 0.1287 | `XRPUSD_SWING_a3335b531add.json` | `a3335b531addc8b4` |
| XRPUSD | SCALP | 47 | -0.1989 | -9.3488 | 29.7900 | 203.1300 | 0.6596 | `XRPUSD_SCALP_26918eb96aed.json` | `26918eb96aeda629` |
| DOGEUSD | SWING | 82 | 0.0721 | 5.9108 | 35.3700 | 37.8200 | 0.2466 | `DOGEUSD_SWING_abfa42d92cfb.json` | `abfa42d92cfb4c42` |
| DOGEUSD | SCALP | 232 | 0.0678 | 15.7274 | 39.6600 | 44.6800 | 0.1893 | `DOGEUSD_SCALP_cd802bcc7e33.json` | `cd802bcc7e338a88` |

## Gate 3 bar (from the frozen exports above)

Plan requirement per cell: its own current export, **>=30 closed trades**, positive OOS expectancy, **P(expectancy <= 0) <= 0.20**, results stable across **>=3 disjoint chronological windows**, and the standing 80% OOS WR rule unless the operator records a documented micro-pilot exception.

- **XRPUSD SWING**: n>=30; exp>0; P<=0.20  
  (80% OOS WR and 3-window stability are NOT evaluable from a single `*_latest.json` - they need aligned multi-window exports and an OOS run; recorded as *unknown*, not passed.)
- **XRPUSD SCALP**: n>=30; exp<=0; P>0.20  
  (80% OOS WR and 3-window stability are NOT evaluable from a single `*_latest.json` - they need aligned multi-window exports and an OOS run; recorded as *unknown*, not passed.)
- **DOGEUSD SWING**: n>=30; exp>0; P>0.20  
  (80% OOS WR and 3-window stability are NOT evaluable from a single `*_latest.json` - they need aligned multi-window exports and an OOS run; recorded as *unknown*, not passed.)
- **DOGEUSD SCALP**: n>=30; exp>0; P<=0.20  
  (80% OOS WR and 3-window stability are NOT evaluable from a single `*_latest.json` - they need aligned multi-window exports and an OOS run; recorded as *unknown*, not passed.)

## Preserved artifacts

Archive directory: `data/backtests/baseline_2026_10_13/`
- `XRPUSD_SWING_a3335b531add.json`
- `XRPUSD_SCALP_26918eb96aed.json`
- `DOGEUSD_SWING_abfa42d92cfb.json`
- `DOGEUSD_SCALP_cd802bcc7e33.json`

Gate 0 exit met: immutable baseline bundle + this status sheet, with no order placement and no data cleanup inferred from matching prices.
## Gate 0 step 2 - measured readiness (read-only)

Captured from `app.services.boot_health_gate.run_boot_health_gate()` and
`execution.safety` at freeze time. These are observations, not gate
verdicts; a reported finding is not a hard stop.

| Signal | Measured | Read |
|---|---|---|
| `LIVE_ALLOWED` | `False` | live hard-blocked in code (correct) |
| kill switch file | absent | no operator stop engaged |
| armed (fresh process) | `False` | not armed; arming needs `AEGIS_EXEC_ARMED=1` + `arm()` |
| account balance | $13,278.62 | paper/testnet account state |
| **per-trade margin cap** | max $9,995.06 = **75.3%** of balance; cap 25%; `exceeds_cap: true` | **finding** - same sizing/blowup class the notional cap already fixed; reported, not blocked |
| boot quarantine | 0 | clean |
| stale open rows | 0 | no orphaned open positions |
| decision->ack ms rows | 10 present | latency telemetry being recorded |
| candle archive freshness (1m) | all 6 symbols **fresh** (XRP 198s, others ~3400-3500s; limit 3600s) | the 3-day-stale data documented earlier has since refreshed |
| today's closed trades | 0 | quiet at freeze time |

Two things to carry forward, honestly:

1. **The margin-cap breach is real and live.** A single trade used 75.3% of
   balance as margin against a 25% cap. This is the same risk-parity sizing
   pathology (`quantity = risk_amount / stop_distance`) that the notional
   ceiling in `decision/risk/account_projection.py` now clamps - but this
   readout reads historical closed-trade margins, so whether the live cap
   also bounds the *paper automation* path needs the same audit the notional
   cap got. Flagged, not fixed here (that path is `paper_trading/automation.py`,
   under concurrent edit).

2. **Stale-data is now clear**, contradicting the 2026-10-13 measurement in
   `execution/feed_health.py`'s docstring (5 of 6 symbols 2-3 days stale).
   That was true then; the archive has since refreshed. The docstring is now
   stale about the *data*, though its *guard* remains correct and is covered
   by `tests/test_feed_health_guard.py` (30 tests, passing).

## Where the ordered plan stands (as of this freeze)

- **Gate 0** - DONE (this bundle + sheet).
- **Gate 1 / Workstream A** - 0.1-0.4 built & drilled by prior commits;
  0.7 feed-fail-closed built & 30 tests green (`0657192`); three-key live
  activation (0.8) given a combinatorial negative test this session (green).
  0.5 GUI drill + 0.6 flatten testnet legs are operator actions.
- **Gate 2 / Gate 3** - research + execution agents (venue specs, OOS runs,
  DOGE sign reconciliation); not this agent's to run.
- **Gate 5** - operator Go/No-Go only. `LIVE_ALLOWED` stays `False`.

No threshold, confidence floor, or risk limit was relaxed. No live action taken.
