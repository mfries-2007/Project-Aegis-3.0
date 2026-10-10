# WS3 evidence — items 4 & 5 closed early (probed 2026-10-11 ~00:20)

Closes P1 items 4 and 5 of `docs/NEXT_WEEK_ROADMAP.md` ahead of their
Oct-14 ETA (read-only probes only; no signed live call was made, no
order path was touched, nothing was enabled).

## Item 5 — prod product-ID fetch + latency probe: DONE, with a defect found

Read-only `GET /v2/products` against the live public endpoint
(`api.india.delta.exchange` — the same host the app already uses for
public candle/ticker reads; no auth involved). Full recording:
`data/execution/prod_probe_2026-10-11.json`.

**Live roster IDs (verified):** BTCUSD 27, ETHUSD 3136, SOLUSD 14823,
DOGEUSD 14745, **XRPUSD 14969**, PAXGUSD 123006. All six perps present
on prod; `roster_complete_on_prod: true`.

**Defect found and fixed:** the static live map
(`execution/order_manager.py :: PRODUCT_IDS`) carried only BTC/ETH —
the same defect the testnet map had on 2026-10-10 — so XRPUSD (the
account's only tradeable instrument), SOLUSD, DOGEUSD and PAXGUSD were
unmapped, and a live order on them would have died at `_product_id()`
before reaching the wire. The map now carries all six verified IDs
(staged, NOT enabled: the environment layer still hard-refuses live,
and `resolve_product_ids` hands the map out only when env == "live").
Pinned by `tests/test_product_map.py` (4 tests: full-roster coverage on
both maps, distinct ids per map, no id coinciding across venues).

**Latency probe (REST RTT, products fetch):** prod median **2,626 ms**
(samples 1,621–3,710, n=6); testnet median **1,279 ms** (846–2,003,
n=3). These are payload-heavy list fetches, not ticker RTTs — they
justify why product maps are cached/static rather than resolved per
order, and they make the now-complete static map the load-bearing
artifact for any future live session. Recorded into the probe JSON.

## Item 4 — deadman endpoint: exchange-side gap DOCUMENTED (check deferred to supervised Oct-14 call)

- Testnet: `/v2/heartbeats` is **404** — measured 2026-09-18 during the
  Step-A rehearsal and recorded in `docs/REAL_MONEY_READINESS.md`
  Step 6; still the standing state.
- Prod: the heartbeat endpoints are **signed** (authenticated create),
  so a prod check is a WRITE to the live account. Standing rule #6
  (no live activity without the operator's explicit approval) means
  this was NOT probed tonight even though prod credentials exist in
  the environment.
- **The supervised Oct-14 procedure (one call, operator present):**
  with prod keys, `POST /v2/heartbeats` (create), read back
  `GET /v2/heartbeats`, `DELETE` it, all before any order work; if the
  create is refused or absent on prod too, the deadman is recorded as
  an exchange-side gap and the WS3 design must not depend on it.
  Until then: **the deadman is unproven on both venues** (testnet 404,
  prod untested by design) and the WS3 live design treats it as
  unavailable.

## Finding for the pack — the Phase-12 architecture guard is RED at HEAD

`tests/test_execution_safety.py :: test_execution_layer_is_disconnected_
from_trade_paths` fails with three offenders, none of them from this
session's work:

- `decision/execution/sandbox_leverage.py` (committed at HEAD: `from
  execution.config import LIVE_ALLOWED`)
- `app/services/phase_analytics_service.py` (committed at HEAD:
  `from execution.config import LIVE_ALLOWED`, `from execution.safety
  import audit_path, kill_switch_present`)
- `app/services/boot_health_gate.py` (**untracked, in-flight**:
  `from execution.config import LIVE_ALLOWED`)

The guard's allowlist sanctions only execution_safety_service,
demo_trading_service and maker_rest_service as app-side bridges. These
three imports may be deliberate (boot-time LIVE_ALLOWED reads are
arguably operator-state, not trade paths), but the boundary was changed
without updating the guard, so the guard currently guards nothing —
and Go/No-Go criterion 2 (all rehearsals PASS with the final config)
rests on that boundary being real. Owner: WS3/boot-health workstream —
either sanction the bridges in the guard's allowlist with written
rationale, or restructure the imports. Not touched here (one file, one
agent).

## What was NOT done tonight

- No signed call of any kind against prod (item 4's real probe).
- No static-map ENABLEMENT, no live-path changes, no env changes.
- Items 6 (WS4 operator pack + drills) and 7 (WS2 validation run) stay
  on their Oct-15/16 dates; item 6 needs the operator present by
  definition.
