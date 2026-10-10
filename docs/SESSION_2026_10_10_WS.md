# Session notes 2026-10-10 (late) — GO LIVE wiring, WS1..WS4

## WS1 signal frequency — DONE, attribution definitive
- Candidate-layer segmentation (tools/_ws1_reasons.py, 4 cells):
  SOL SCALP: 299 no-direction ticks + 64 geometry ticks, 100% of the
  geometry ticks died at ONE gate: `confidence below minimum`
  (floor 70 vs observed decision confidences 33-51).
- 4-cell diagnosis unanimous: 100% no_valid_candidate at strict floors.
- Fix lever = collection gates (floor -> 40). Collection-demo loop
  launched 20:32 UTC, stamped `demo+collection` (ledger-confirmed).
  After 94 collection cycles: still 0 execution_ready -> verdict/
  confirmation stages, not the confidence floor, now bind.
  Next: drive payoff through automation_payload path (WS1 day-2).

## WS2 evidence accrual
- SQLite backlog CLOSED: 68 rows, no decision context, 62 null-strategy
  + 2 SMOKE, Aug-19 fixture era -> no migration value (tools/_ws2_sqlite.py).
- POISON_STRATEGIES already excludes SMOKE_TEST/TEST/GUI_PROOF at the
  read choke (learning/database.py:36-38). Raw store still holds the
  2 SMOKE + 43 fixture rows in completed_trades.jsonl (45 rows total).
- Demo loop is the ONLY accrual source and it is running (strict +
  collection). Labeled rows today: 0. Per DATA_ACCRUAL_PLAN the
  trainer ship gate is unreachable until the loop trades.

## WS3 live-execution rehearsal
- PASS: demo smoke test end to end (preflight -> armed entry ->
  recorder -> reduce-only close -> learning feed), 22:07 UTC.
- PASS: testnet product map for full 6-symbol roster
  (BTC 84, ETH 1699, SOL 92572, DOGE 101555, XRP 93723, PAXG 169532).
- PARTIAL: bracket probe — entry filled (order 2175040295) but died on
  bracket-leg schema (product_id param required). Flatten pending.
- STALE LEGS: 6 open testnet positions (1 lot each, all roster symbols)
  from earlier probes — tool tools/_ws3_positions.py lists them.
  Flatten with the manager's reduce-only close before any staging run.
- Latency: in-process medians ~1.4ms; decide() path NOT measured by
  the harness (it says so honestly) — measure via analysis_service.
- Read-only position check does NOT work without product_id param
  (exchange 400); fixed form: /v2/positions?product_id=<id> per symbol.

## WS4 safety/governance
- Kill switch shared across both loops (same file). Safety caps
  enforce max-trades 5/3, consecutive-loss halt, 0.10 daily drawdown.
- Ledger evidence: 256 strict + 94 collection rows, 1476 not_ready,
  0 entries -> current Go/No-Go reads NO-GO on numbers alone.
- Flatten stale legs + fix bracket schema before the Oct-26 review.
