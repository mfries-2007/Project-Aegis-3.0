# XRP Go-Live Checklist — ordered gates with current state (2026-10-10 night)

Derived from `docs/REAL_MONEY_READINESS.md` (the standing gate
definition), `docs/PREMORTEM_XRP_REAL_MONEY_2026_10_08.md` and
`docs/XRP_REAL_MONEY_STATUS_2026_10_10.md`, re-measured tonight against
the XRP-only account. Order matters: gates are listed in the order they
must clear; a later gate cannot be "done" while an earlier one fails.
**No gate was relaxed to make this list look better; floors are where
the standing documents put them.**

Legend: PASS = measured and green · PARTIAL = wired, evidence pending ·
FAIL = measured and red · BLOCKED = waiting on an earlier gate.

## The ordered gates

1. **Statistical proof: ≥80% out-of-sample win rate, ≥30 trades per
   approved setup** — **FAIL.** Best measured XRP cells: SWING binary
   WR 48.6–67.9% (run-dependent, n=27–35), SCALP 31.8–34.1% (n=44–66).
   The validation pipeline's own OOS walk-forward last read 41.7%
   (2026-09-18, BTC-era data) — no setup has ever been approved by
   `filter_approved_setups(min_win_rate=80)`. This is the head gate:
   nothing downstream licenses real money while it fails. Note the
   honest tension: the standing 80% bar was set for BTC/ETH data; the
   XRP binary SWING cell earns +46.48 net at ~49–68% WR. Either XRP
   SWING is validated on accumulated demo/paper samples under the
   current bar, or the operator explicitly revises the bar — a
   recorded decision, never a silent one.

2. **Sample size: ≥30 closed trades per setup on the live decision
   path (demo/paper accrual)** — **FAIL (early).** XRP demo trades so
   far: 2 entries (10-02 era manual + the 2026-10-10 20:17 automated
   Order Block), both closed. Accrual machinery is running
   (DATA_ACCRUAL levers applied, ~50 rows/week target, scanner
   rotating XRP-only 24×7). At the observed eligible-entry rate
   (~1–2/day on good days) the 30-trade bar is weeks away, not
   tonight. This is the bottleneck gate.

3. **Validation pipeline green on that sample (R-multiple > 1.0,
   MFE/MAE > 1.5, PF > 1.5, out-of-sample)** — **BLOCKED** on gate 2.
   Pipeline exists and is tested (`backtesting/validation_pipeline.py`,
   journal bridge hash-chained); it has nothing adequate to chew.

4. **Fee-geometry gate: fee share of move ≤ 25% on the traded leg** —
   **PASS for XRP SWING** (binary ~19% measured), **FAIL for SCALP**
   (81–90% measured on both binary and managed runs; the premortem A5
   gate). Practical consequence: SCALP cannot be a real-money leg
   under the current cost model regardless of gates 1–3; SWING is the
   only candidate leg.

5. **Exit model settled with evidence** — **PASS (for now).** Three
   managed-parameter sets measured against binary on both legs; binary
   wins every time, `AEGIS_EXIT_MODEL=binary` stays. One genuinely
   unmeasured variant (trailing take-profit in the engine) is
   pre-registered with its gate in
   `docs/XRP_EXIT_VERDICT_2026_10_10.md` — it must run and pass its
   written gate before any engine-exit change; demo-path tick-level
   trailing shipped separately (management layer, not exit model).

6. **Risk enforcement in the order path** — **PASS.** `RiskGate` is
   wired into every order (fail-closed: no gate, no order), with
   risk-based sizing, daily drawdown, loss-streak, correlation,
   notional and open-position caps; field-proven on the 20:17 entry
   (`RISK_APPROVED`, gate "all"). Demo rehearsal floor
   (`min_risk_fraction=0.10`) applies to testnet only; live sizing is
   untouched.

7. **Entry-side liquidation guard** — **PASS.** The dead-code `NameError`
   is fixed; leverage is clamped to `safe_leverage_for_stop()` for the
   stop's own geometry (68.59x ceiling on the 0.472% XRP wall vs the
   old 100x), counted in the funnel as `leverage_clamped_to_ceiling`,
   22 tests green.

8. **Safety envelope: arming, kill switch, live/testnet hard refusal**
   — **PASS.** `AEGIS_EXEC_ARMED` + DEMO toggle (both required every
   time), kill-switch file + Ctrl+Alt+K button, environment layer
   hard-refuses live regardless of code path. No live order path
   exists in the codebase today.

9. **Feed resilience (overnight trust)** — **PARTIAL, improved
   tonight.** 19 outages audited in 24h (16 read-timeouts, 2 resets,
   5 Max-retries on /v2/history; worst blind window 573s; heavy
   20:45–21:39 cluster). Hardening landed: one bounded re-signed retry
   for idempotent GETs in `exchange/client.py` (never on POST), 6
   tests green; scanner-side rebuild/backoff was already sound. The
   venue keeps working stops server-side during a blind window, so
   exposure during outages is bounded by the bracket. Monitor
   tomorrow's outage count; a drop from 19 toward single digits
   confirms the fix in the field.

10. **Autopilot uptime through the measured high-confidence window** —
    **FAIL (structural, found tonight).** 10 of the first 12
    confidence≥70 XRP candidates in the last 3 days fired between
    23:00 and 03:00 IST — outside both the watchdog window (06:00–22:00)
    and the uptime window (08:00–22:00). If the app is not manually
    running then, the system is structurally absent for most of its
    best setups. Fix is a scheduled-task window change (recreate the
    watchdog/uptime triggers to 22:00→04:00); deliberately NOT done
    tonight to avoid blind task surgery — next session's job.

11. **Live-matches-paper (micro-live phase)** — **BLOCKED.** Exists
    only after gates 1–5 clear and a micro-live phase runs 2–4 weeks.

12. **Operator's explicit go-live approval** — **NOT GIVEN.** Standing
    rule #6: no real-money order path without the operator's explicit
    ultimate permission. Additionally: the active wallet holds ~$0.40
    and the funding goal is $20 principal — capitalization itself is
    an open gate (micro-live sizing at 1 lot XRP needs the risk gate's
    affordability to line up; the testnet-only 10% floor must never
    reach live).

## The critical path, one line

**Gate 2 (sample) is the long pole; gate 1 (80% OOS WR) is the hard
pole; gate 10 (coverage of the 23:00–03:00 window) is the cheapest
win available and costs one task recreation.** Everything else on this
list is either PASS or blocked behind those three.

## What would change this list

- 3–4 weeks of clean XRP SWING accrual → gates 2–3 become measurable.
- The pre-registered TP-trail A/B → settles gate 5's open variant.
- Watchdog/uptime window extension → clears gate 10 in ten minutes of
  work.
- Nothing on this list clears by lowering a floor; the standing
  documents' prohibitions ("Do NOT lower the 80% win rate threshold",
  "Do NOT skip out-of-sample validation") remain in force under the
  deadline pressure.
