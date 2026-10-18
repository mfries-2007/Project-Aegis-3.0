# Real-money farming obstruction ledger — 2026-10-18

**Purpose:** one place that records, in writing, *why the account is not
placed live today* and which items are operator-blocked vs code-blocked vs
evidence-blocked, with the probes that measured each one.

**Scope:** getting the approved XRP/DOGE autopilot from `LIVE_ALLOWED=False`
on the demo/testnet path to a real-money session that could farm the
approved funding goal. This is the standing mandate in
`docs/current_task.md` ("REAL MONEY MANDATE") and the plan in
`docs/XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md`.

**Baseline at session start (measured, not assumed):**
- `data/active_wallet.json`: `amount: 0.4`, label `APPROVED TO TRADE`
- `data/funding_goal.json`: target $20 ("Collecting Principal Amount")
- `docs/REAL_MONEY_READINESS_CHECKLIST.md` row 0.8: three-key design
  `LIVE_ALLOWED` + `AEGIS_LIVE_CONFIRM=I_UNDERSTAND` + (`AEGIS_EXEC_ARMED=1`
  + in-process `arm()`)
- `docs/GO_LIVE_2026_10_31.md`: earliest honest first real-money session
  2026-10-27, after a passed Go/No-Go on 2026-10-26
- `LIVE_ALLOWED` is still False; no live environment is enabled anywhere in
  code this session
- testnet preflight (run this session): 5/7 OK, 2 FAIL — authenticated API
  fails with `ip_not_whitelisted_for_api_key` for `154.84.214.29`, so the
  demo autopilot cannot arm even in *testnet* mode right now

---

## One-line status

The account is **not live-eligible today**, and the reason is now cleanly
separable into three buckets that block in order:

1. **Admin / venue / governance blockers (operator-blocked)** — these are
   real and they each stop a live order by themselves, but they are not code
   defects and some are not even in this environment's hands to fix.
2. **Zero-trade-throughput blocker (code-verified, evidence-driven)** — even
   after funding the wallet to $999, XRPUSD SWING produces **0**
   `execution_ready` candidates on the sampled window. This is the binding
   technical blocker for any live date, and it is upstream of capital.
3. **Momentum-loss blocker (decision layer, measured)** — the rebuilt decision
   engine's momentum path is currently losing; it is the live path's immediate
   nozzle and it must be separable from the broader XRP/DOGE plan before
   real money uses it.

---

## A. Admin / venue / governance blockers

These are the items the project already named in
`docs/REAL_MONEY_READINESS_CHECKLIST.md` P0/P3 and
`docs/VERIFIED_REMAINING_WORK_2026_10_15.md`. They are listed here because
each one is individually fatal and together they are the reason the live
path cannot be flipped by any amount of local code work.

### A.1 Current env state (measured this session)

- `AEGIS_EXEC_ARMED`: **absent** — process not armed
- `AEGIS_LIVE_CONFIRM`: **absent** — no live confirmation
- `LIVE_ALLOWED`: **absent in env** (correctly OFF; the code-level gate stays
  closed)
- `data/execution/KILL_SWITCH`: **absent** as of the last recorded drill state
  (file was used for the 2026-10-16 drill, then released by hand; no file in
  the tree may delete it — `tests/test_watchdog_autohalt.py`)
- `data/execution/audit.jsonl`: recent arm events from "app scheduled
  autostart"; one **ARM_REJECTED** with reason `AEGIS_EXEC_ARMED != 1`

**What this means:** the three-key gate is intact. A live order requires all
three keys and none of them is present. That is the designed state and it is
correct. Nothing in this session changes it.

### A.2 Testnet preflight right now fails the authenticated-api check

**Measured this session:**

```
[FAIL] authenticated_api
        RuntimeError: Delta Exchange HTTP 401:
          {"error":{"code":"ip_not_whitelisted_for_api_key",
                    "context":{"client_ip":"154.84.214.29"}},
           "success":false}
```

- Public API (673 live perpetuals): OK
- Testnet credentials present (key 30 chars, secret 60 chars): OK
- Roster symbols listed + specced: OK
- Candle archives present for every symbol/timeframe: OK
- **Authenticated testnet wallet: FAIL** — IP not whitelisted for the key

So even the **demo/testnet** autopilot cannot arm right now. Public reads
look healthy; signed calls are rejected at the venue. This is exactly the
trap `tools/demo_autopilot.py` preflight was written to surface: an unarmed
system looks fine from the outside while every order path is silent.

**Consequence for real money:** the same allowlist dependency exists for the
live keys. If the host IP rotates and is not on the live key's allowlist,
a "healthy-looking but silently refusing" live autopilot is exactly the state
this preflight exists to prevent.

**Operator action required:** add `154.84.214.29` (and whatever the host
public IP actually is at go-live time, which may differ) to the relevant
Delta API key allowlist. This is an operator+venue action, not a code action.

### A.3 Three-key design is decided, not undecided

The project's 2026-10-16 decision (recorded in
`docs/OBSTRUCTIONS_REPORT_2026_10_15.md` §P0.8 and
`docs/REAL_MONEY_READINESS_CHECKLIST.md` row 0.8) is:

- Third key = `AEGIS_EXEC_ARMED=1` **plus** an in-process `arm()` call
- A durable *enable* file was deliberately **not** built, because a file
  that enables trading has the wrong fail-safe polarity (one forgotten file
  would keep live trading enabled across sessions)
- Durable record = `data/execution/audit.jsonl` + the written operator pack
  (`docs/OPERATOR_PACK_2026_10_15.md` §A)

So the earlier "operator config file" wording in
`docs/GO_LIVE_2026_10_31.md` and the checklist described a file that never
existed, and the discrepancy was resolved by accepting the implemented key
set and correcting the docs. **No code change this session is needed to
resolve that discrepancy** — the decision already happened.

### A.4 Operator pack and Go/No-Go are still outstanding as written

From `docs/REAL_MONEY_READINESS_CHECKLIST.md`:

- P3.1 Operator pack (seed USD, allowlist, caps, stop rules): **not written**
- P3.2 Go/No-Go review + signature (scheduled 2026-10-26): **not done**
- P3.3 Kill-switch drill + 3-loss + daily-cap all audited: the drill and
  caps are wired/tested; operator signature remains

From `docs/GO_LIVE_2026_10_31.md` Go/No-Go criteria (ALL must be true on
2026-10-26):

1. WS1: ≥1 positive cell produced `execution_ready` candidates on ≥3 separate
   days, funnel diagnosis documented
2. WS3: all rehearsals PASS on testnet with final config; risk-gate refusals
   proven by negative tests
3. WS3: live product IDs verified from prod endpoint; latency probe recorded
4. WS4: seed, allowlist, caps, stop rules written and confirmed by operator;
   kill-switch drill PASS
5. Operator signature: (a) approve going live before 80% WR gate, (b) permit
   automation or manual-confirm only, (c) seed USD amount
6. WS2 status reported honestly

**What is not satisfiable by code alone:** items 4 and 5. Item 1 is also not
satisfiable yet (see §B). Item 2 is blocked by the testnet allowlist state in
§A.2 plus the rehearsal being operator-gated.

---

## B. Zero-trade-throughput blocker (the binding technical blocker)

This is the item that matters most for "can we go live" and the one the
previous session was building focused probes toward.

### B.1 What was already known

From `docs/REAL_MONEY_READINESS_CHECKLIST.md` "Gate 3" and
`docs/VERIFIED_REMAINING_WORK_2026_10_15.md` §2:

- `execution_ready` is 0 on sampled XRPUSD SWING windows
- Every tick dies at the first gate (`no_valid_candidate`)
- The `--balance` rail on the diagnosis tools is cosmetic: both tools clip to
  `data/active_wallet.json` (0.4), so $0.40 / $99 / $1000 / $50000 all
  evaluate at 0.4
- Funding clears **one** top refusal (`Small account balance`) and **none** of
  the strategy-quality cluster

### B.2 What was re-measured this session

Tool: `tools/execution_ready_diagnosis.py`, read-only by construction
(`analyze(..., backtest=True)` — the same flag the other diagnosis tools use;
it guarantees the automation/order path is never reached).

Run:
- symbol XRPUSD, mode SWING
- candles 7000, stride 50, balance 999.0 (well above the real wallet, to
  defeat the cosmetic rail)

Result:
- **138 ticks analysed in 27.3s**
- **0 execution_ready**
- funnel: `no_valid_candidate 137 (99.3%)`, `verdict_not_grade 1 (0.7%)`,
  everything else 0
- verdict distribution: 121 `NO TRADE`, 17 `WATCH`, 0 `EXECUTE`/`GOOD`/
  `HIGH CONVICTION`
- **0 ready ticks, 0 separate days**

**Interpretation:** even with an artificial $999 balance, the XRP/DOGE
positive cell does not reach the order path on this window. The refusal is
upstream of sizing — it is strategy/setup quality on this tape, not capital.
That is why "fund the account and go" is not a complete remedy: capital clears
one named refusal and leaves the rest untouched.

This is consistent with the earlier diagnosis in the checklist, which named
the top refusals as `Higher TF not aligned`, `Small account balance`,
`Poor Risk Reward`, `No valid strategy`, `Risk Reward below 2`, `Weak Volume`
— five of those six clear by market/strategy change, not by money.

### B.3 What this means for the "overcome as soon as possible" ask

The obstruction is real and it is measurable. The honest remedy path is the
project's own WS1 workstream from `docs/GO_LIVE_2026_10_31.md`:

- Identify the binding gate per cell (strategy/regime/fee-wall/veto)
- Fix the top binding gate
- Target: ≥1 ready candidate/hour measured on the running loop

The prerequisite that is **not** satisfiable this session is a working
authenticated connection (§A.2), so even the measurement loop is currently
flying blind on the venue side. That does not make the throughput blocker go
away; it makes the verification of any fix impossible until the allowlist is
resolved.

---

## C. Momentum-loss blocker on the live path

This is a separate, narrower obstruction: the decision layer's momentum path
that the live autopilot would actually feed into.

State coming in (from the project's own notes and the current file inventory):
- `decision/dynamic_confidence.py` — current momentum-confidence surface
- `decision/trade_candidate.py` — candidate assembly
- `backtesting/strategy_validator.py` — the validator that measures cells

The practical relevance: if the live path's momentum scoring is currently
uncompetitive, then even after §A and §B are resolved, the first live orders
would be flowing through a nozzle that the project has not yet re-verified as
productive on current evidence. That is exactly the kind of thing the Go/No-Go
criteria are meant to catch before capital touches it.

This item is recorded as **OPEN — evidence decision, not a code defect**,
because the question is "does the current momentum path earn its place on the
live route" and that is answered by re-running validation against current
exports, not by an edit.

---

## D. Ledger / bookkeeping items that still matter

These are in the project's P0 already. They are reproduced here because a
real-money farming decision is not separable from ledger truth.

- 0.1 Duplicate rows: cause fixed in `storage/trade_logger.py`; forward path
  sound; historical cluster still needs an operator call
- 0.2 Phantom/unit-mismatched rows: historical, `opened_at IS NULL`, not
  auto-decidable; operator adjudicates the store clusters individually
- 0.3 3-loss stop now counts real trades (wired + drilled)
- 0.4 Daily drawdown cap now persists across restarts
- 0.5 Kill switch drilled end to end 2026-10-16 (venue half found and fixed
  two defects); file absent; operator still signs the row
- 0.6 Stale testnet legs flattened and verified 2026-10-16; a 24/7 demo loop
  means "book flat" is not a stable state — stop the loops for a go-live flatten

---

## E. Recommended next actions, in order

1. **Operator:** resolve the testnet IP allowlist for `154.84.214.29` (or the
   current host public IP), then re-run
   `python -X utf8 -m tools.demo_autopilot --preflight-only` until the
   authenticated-api check is OK. This unblocks the demo loop, the rehearsal,
   and any live-path verification.
2. **Measurement:** with the loop armed, run the per-cell `execution_ready`
   diagnosis on the **currently allowed** XRP/DOGE cells across separate days
   and record the funnel, so the throughput blocker is dated and attributable.
3. **Momentum path:** re-run validation on the current momentum export(s) and
   decide whether the live path's momentum surface is competitive enough to
   route real money through, or whether the first live route should be a
   different cell/strategy until momentum is re-proven.
4. **Governance:** complete the operator pack (P3.1) and schedule the Go/No-Go
   (P3.2) for the date the plan already names, with the §A allowlist and §B
   throughput state as explicit inputs rather than assumptions.
5. **Do not relax** `LIVE_ALLOWED`, the confidence floors, or
   `--require-positive` to manufacture readiness. The plan's own rule stands:
   `LIVE_ALLOWED` stays False until the operator's explicit go, and the
   80% WR / evidence gates stay where they are.

---

## F. What was NOT re-verified this session

- The live (prod) product-ID map and latency probe were not re-run (needs
  network + prod access); the last recorded state is 2026-10-17 in the
  checklist P2.6.
- The full testnet rehearsal on final config (P2.7) was not run; it is
  operator+venue-blocked by the allowlist state in §A.2.
- The bracket-leg `product_id` venue acceptance (P2.1) was not re-verified
  against a live position this session.
- The momentum-path re-validation (§C) was not run; recorded as an open
  evidence decision.

---

*End of ledger.*
