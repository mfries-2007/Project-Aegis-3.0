# Next-week roadmap — Oct 11→17 (priority order, GO_LIVE_2026_10_31 week 1)

Ground truth 2026-10-10 late: 350 ledger rows, 0 entries; confidence
floor diagnosed then bypassed via collection gates, yet 94 collection
cycles still yield 0 execution_ready (verdict/confirmation stages now
bind); smoke PASS; product map PASS; bracket PARTIAL; 6 stale testnet
legs open; trainer ship gate unreachable (OOS AUC 0.426 < 0.55).

## P0 — do first, in this order (blocks everything else)

1. **Flatten the 6 stale testnet legs** (1 lot each, all roster
   symbols). Open risk sits ahead of all new work. Tool:
   `tools/_ws3_positions.py` lists them; flatten with the manager's
   reduce-only close. Owner: operator. ETA: Oct 11 morning.
2. **WS1 day-2: verdict/confirmation diagnosis on the 4 positive
   cells.** Collection gates moved the bind from the confidence floor
   to the verdict/confirmation stages. Per-cell attribution, then fix
   the top gate. Go/No-Go criterion 1 needs execution_ready on ≥3
   separate days — Oct 11 must be day one. ETA: fix landed by Oct 13.
3. **WS3: bracket-leg schema fix + clean re-run.** Pass product_id on
   the bracket leg (the entry leg already does), then full rehearsal
   (place → bracket on open position → manage → flatten) on a clean
   account. ETA: Oct 13.

## P1 — Go/No-Go criteria (Oct-26 pack)

4. **Deadman endpoint check** (or document the exchange-side gap).
   ETA: Oct 14.
5. **Prod product-ID fetch (read-only) + latency probe recorded.**
   Testnet map already proven; prod is a public-endpoint read.
   ETA: Oct 14.
6. **WS4 operator pack in writing:** seed USD, allowlist, caps, stop
   rules. Then kill-switch drill PASS + 3-loss stop + daily-cap
   negative tests on testnet, all audited. ETA: Oct 15.
7. **WS2 validation run #1 + retrain; honest WR per cell into the
   pack.** SQLite backlog closed (no value); SMOKE already filtered.
   ETA: Oct 16.

## P2 — keep running (no action beyond vigilance)

8. **Both demo loops stay up 24/7.** Uptime is the #1 accrual lever;
   both are alive and capped (5/3 trades, 0.10 drawdown).
9. **Daily rhythm:** morning = safety state + funnel counts + rows;
   evening = closes/hour + candidates/hour + order review.

## Explicitly NOT next week

Lowering the 80% WR gate · training on backtest rows · full capital ·
unattended live automation · live orders of any kind before Oct-26 GO.
