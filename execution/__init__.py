"""
Phase 11 execution layer.

Order placement wrappers over the signed Delta Exchange client:
limit orders, bracket orders, and cancels, with client-order-IDs and
documented error mapping.

DESIGN CONTRACT (read before touching):

- DISCONNECTED. No strategy, decision, paper-trading, or GUI code
  imports this package (enforced by tests/test_execution_safety.py).
  Connecting it to a trade path is Phase 12 work and requires
  explicit user approval.
- DUAL-GATED. Nothing executes unless AEGIS_EXEC_ENV is set to
  "testnet" or "live" AND AEGIS_EXEC_ARMED=1 AND arm() was called on
  the safety object in this process. Missing any one raises.
- KILL SWITCH. If data/execution/KILL_SWITCH exists, every order is
  blocked regardless of arming.
- TESTNET FIRST. The rollout plan (Phases.md) allows live mode only
  after testnet parity gates pass.
- AUDITED. Every allow/block decision is appended to
  data/execution/audit.jsonl.
"""
