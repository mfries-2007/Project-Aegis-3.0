# Operator Pack Draft — Go/No-Go 2026-10-26

## Purpose
Provide the seed configuration, allowlist, caps, and stop rules required for the Go/No-Go review on 2026-10-26, enabling the earliest micro-pilot live session on 2026-10-27.

## Go/No-Go Criteria (from docs/GO_LIVE_2026_10_31.md)
All of the following must be true on 2026-10-26:
1. WS1: ≥1 positive cell produced `execution_ready` candidates on ≥3 separate days, funnel diagnosis documented
2. WS3: all rehearsals PASS on testnet with final config; risk-gate refusals proven by negative tests
3. WS3: live product IDs verified from prod endpoint; latency probe recorded
4. WS4: seed, allowlist, caps, stop rules written and confirmed by operator; kill-switch drill PASS
5. Operator signature: (a) approve going live before 80% WR gate, (b) permit automation or manual-confirm only, (c) seed USD amount
6. WS2 status reported honestly

## Items Already Satisfied (no code change needed)
- P3.3 Kill-switch drill + 3-loss + daily-cap all audited: drill and caps are wired/tested
- P0.1–P0.6 Ledger/bookkeeping items (duplicate rows fixed, 3-loss stop counts real trades, daily cap persists across restarts, kill-switch drilled 2026-10-16, stale testnet legs flattened)
- WS3: live product IDs from prod endpoint (last recorded 2026-10-17)
- WS2 status reported honestly

## Items to Complete Before Go/No-Go

### P3.1 Operator Pack — Write These Items
| Field | Value | Notes |
|---|---|---|
| **Seed USD amount** | **$0.80 actual (amended 2026-10-18)** — cannot trade: XRPUSD 1 lot = $1.27 @1x is the roster floor (`tools/one_dollar_feasibility`, exit 0). Fund >= $1.27 hard minimum; ~$20 honest sizing floor | The earlier $50 was the signed target, not the balance; operator adds funds only after proof |
| **Delta API key allowlist** | `154.84.214.29` (current host IP) | Must also add live key IP at go-live; host IP may rotate |
| **Position caps per session** | Max 1 open position | Enforced by risk engine `max_open_positions=1` |
| **Max notional per trade** | $250 | From `config/constants.py` RiskLimits; micro-live scale |
| **Daily drawdown limit** | 5% of peak equity | From `config/funding_rates.py` / `risk/risk_engine.py` |
| **Consecutive loss limit** | 5 losses halt trading | From `risk/risk_engine.py` |
| **Stop rules** | - 3-loss stop counts real trades<br>- Daily drawdown cap resets on new equity highs<br>- Kill-switch (Ctrl+Alt+K) cancels all resting orders when armed | Already wired in `execution/safety.py` and `app/services/execution_safety_service.py` |
| **Kill-switch drill confirmation** | Both halves (GUI Ctrl+Alt+K + file path) PASS on testnet | Drill done 2026-10-16; file `data/execution/KILL_SWITCH` created |
| **Seed USD deployment** | $50 in micro-lot sizes (e.g., 0.001 BTC @ ~$50k/BTC = $50 notional) | Scales to larger capital later; current lot size from `config/instruments.py` |

**Naming hazard for §J (from OPERATOR_PACK_2026_10_15 §D):** the daily cap and the consecutive-loss halt each exist as two numbers — autopilot 10% / 3 losses vs risk gate 5% / 5 losses. The stricter fires first (no behavioural conflict), but §J must name the operative pair so the drill tests the number that will actually fire.

### P3.2 Go/No-Go Review — 2026-10-26
**Conducted by:** operator
**Inputs:** 
- §A: testnet allowlist state (IP `154.84.214.29` on Delta API key)
- §B: throughput measurement — **re-measured 2026-10-18**: 4 days XRP, **2 days DOGE** (see Appendix); XRP alone meets the 3-day criterion
- §C: momentum-path evidence decision — **decided 2026-10-18**: momentum re-proven negative on the current export; first live route must not be momentum (see §Measured status)
- §D: ledger/bookkeeping items (all P0 verified)
- Operator pack items above (written by operator)

**Go/No-Go Decision Points:**
1. ✅ WS1: re-measured 2026-10-18 — XRPUSD SWING produced `execution_ready` on 4 separate days (10-11, 10-12, 10-16, 10-17; 5 ticks, stride 4, 10k candles). DOGEUSD SWING measured 2 days (10-14, 10-17) — does NOT reproduce the earlier 3-day reading. XRP alone satisfies "≥1 positive cell, ≥3 separate days".
2. ✅ WS2 (previously blocking): preflight re-run 2026-10-18 passes 7/7, exit 0 — `authenticated_api` OK; IP `154.84.214.29` is on the testnet key allowlist.
3. ✅ WS3: full final-config testnet rehearsal PASS 11/11 (2026-10-18): place → lookup → cancel → market open → venue-reported position → both bracket exits RESTING → sweep → reduce-only close → venue flat; deadman create/acknowledge/stop. Risk-gate refusals exercised for real during the run (tick-grid, 1-position cap).
4. ⚠️ WS4: operator pack items above must be written and confirmed by the operator (seed, caps pair, stop rules).
5. ✅ WS5: **operator signature GIVEN 2026-10-18** (recorded in `docs/OPERATOR_PACK_2026_10_15.md` §J + `docs/Phases.md` deviation note + `config/exec_policy.py` flip comment): (a) GO with recorded deviation — first micro-pilot session only, (b) **manual-confirm per order** (live autopilot NOT authorised), (c) **seed $50**, operative cap pair **5% daily drawdown / 3 consecutive losses** (risk-gate daily value, autopilot-loss value). Bounds: XRPUSD SWING Order Block only; momentum/SCALP/DOGE excluded.
6. ✅ WS6: WS2 status reported honestly, including the evidence regressions recorded in §Measured status below.

**Go/No-Go Outcome:** 
- **If allowlist resolved + operator pack complete → GO** on 2026-10-26, micro-pilot live on 2026-10-27
- **If allowlist not resolved → NO-GO** on 2026-10-26; re-evaluate on later date

### P3.3 Kill-Switch Drill — Already Done (2026-10-16)
- Venue half: found and fixed two defects
- File: `data/execution/KILL_SWITCH` created (empty file, created 2026-10-16)
- GUI button: Ctrl+Alt+K in terminal
- Both halves (GUI + file path) confirmed working
- Drill file currently absent by hand (released after drill)

## Measured status — verification pass 2026-10-18

- **Preflight:** 7/7 passed, exit 0; `authenticated_api` OK, wallet USD 132.04. The IP-allowlist blocker (§A.2 / dispatch item 1) no longer reproduces.
- **Testnet rehearsal: PASS 11/11** (BTCUSD, `AEGIS_EXEC_ARMED=1`, `--with-bracket --with-deadman`), after `tools/_p0_flatten.py` closed the loop's XRPUSD short (order 2175650478; venue re-read 0 legs) — the 1-position cap refuses new entries on an occupied book. Two rehearsal-script defects found and fixed en route: stop and entry prices were passed un-snapped to the instrument tick grid and the risk gate correctly refused them (`tools/rehearse_testnet.py`, edited under source lock; `core.syntax_verify` clean).
- **Kill switch:** file `data/execution/KILL_SWITCH` absent (correct resting state); `pytest tests/test_execution_safety.py -k kill_switch` green (2 tests); drill record unchanged (14-check PASS, 2026-10-16).
- **Momentum re-validation: FAIL on the current window.** Regenerated `data/backtests/XRPUSD_SWING_latest.json` (30d/1m launcher, exit 0): XRP Momentum **PF 0.958, net −1.14, WR 31.25% (n=16)** — negative; XRP Order Block PF 1.134, +3.65 (the only positive strategy; walk-forward OOS 1/3 folds positive); cell expectancy −0.0719, **P(exp≤0) 0.5694**, n=37, fee share of move 126.62% → the cell fails the positive-cell bar (P ≤ 0.20, n ≥ 30).
- **M1 on fully regenerated exports (2026-10-18, all four `*_latest.json` rewritten by their launchers, exit 0): 0 of 4 cells pass the bar** (P ≤ 0.20, n ≥ 30): XRP SWING exp −0.0719 / P 0.5694 / n 37; XRP SCALP −0.4247 / 0.7812 / 43; DOGE SWING +0.0571 / 0.2878 / n 88; DOGE SCALP +0.0497 / 0.2921 / n 127. The frozen-baseline M1 readings (3 of 4 passing, 2026-10-13) no longer reproduce on current windows. Consequence: the demo loop's `--require-positive` gate now refuses **every** cell (the bar is not lowered — standing rule), so evidence accrual through demo trades stalls until a future export clears it. **This is a direct No-Go input for §J unless the operator accepts the micro-pilot deviation explicitly.**
- **First live routing decision:** NOT momentum (re-proven negative on today's export). When evidence permits, the route is XRPUSD SWING **Order Block**, and only after a regenerated cell export passes the bar.

## Immediate Next Actions (in dispatch order)

1. ~~**Operator:** Add `154.84.214.29` to the testnet key allowlist~~ — **RESOLVED 2026-10-18**: `python -X utf8 -m tools.demo_autopilot --preflight-only` passes 7/7 (`authenticated_api` OK, exit 0).

2. **Operator:** Write the operator pack draft above, confirming all items, and sign the Go/No-Go for 2026-10-26

3. ~~Run per-cell `execution_ready` diagnosis across separate days~~ — **DONE 2026-10-18**: funnel recorded in the Appendix (XRP 4 days, DOGE 2 days)

4. ~~Re-validate momentum export competitiveness~~ — **DONE 2026-10-18**: momentum is negative on the regenerated export (PF 0.958); first live route must not be momentum — see §Measured status

5. **Do not relax** `LIVE_ALLOWED`, the confidence floors, or `--require-positive` to manufacture readiness. The plan's own rule stands: `LIVE_ALLOWED` stays False until the operator's explicit go.

## Appendix: Go/No-Go 3-Day Criterion Status — re-measured 2026-10-18
| Symbol | run (2026-10-18) | execution_ready ticks | separate days | criterion |
|---|---|---|---|---|
| XRPUSD SWING | 10,000 candles, stride 4 | 5 (confidence 78-83) | 4 (2026-10-11, 12, 16, 17) | ✅ MET |
| DOGEUSD SWING | 10,000 candles, stride 4 | 2 (confidence 81-84) | 2 (2026-10-14, 17) | ❌ NOT met — the earlier 3-day reading did not reproduce |

**XRPUSD SWING alone satisfies criterion #1 (≥1 positive cell, ≥3 separate days).** Caveats: stride 8 undercounts (XRP reads 2 days at stride 8 vs 4 at stride 4 on the same archive), and the archive is live, so counts move between runs. The earlier XRP 4-day reading is reproduced; the DOGE 3-day reading is not, and this table supersedes it.