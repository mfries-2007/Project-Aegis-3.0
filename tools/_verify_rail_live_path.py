"""Does the GUI trading path hand the engine the APPROVED amount, or the raw balance?

Drives the real TerminalStateService.build() (the method that refreshes the
terminal) with the executors and the venue neutralised, and captures the
`account_balance` that DecisionEngine.decide() actually received.

Read-only probe: it places no orders.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import demo_trading_service as demo_module
from app.services import paper_trading_service as paper_module

# analyze() is the executor seam; keep a probe from opening anything.
paper_module.paper_trading_service.automation_tick = lambda d: None
demo_module.demo_trading_service.tick = lambda d: None

from app.services.active_wallet_service import active_wallet_service
from app.services.terminal_state_service import TerminalStateService

cfg = active_wallet_service.config()
print("operator approval on disk :", active_wallet_service.snapshot(0.0))

service = TerminalStateService()
seen = {}
real_decide = service.analysis.decision.decide


def spy(*args, **kwargs):
    balance = args[2] if len(args) > 2 else kwargs.get("account_balance")
    seen.setdefault("calls", []).append(balance)
    return real_decide(*args, **kwargs)


service.analysis.decision.decide = spy

state = service.build()

print()
print("=" * 62)
print("GUI PATH: what the decision engine sized against")
print("=" * 62)
balances = seen.get("calls", [])
print(f"  engine calls          : {len(balances)}")
print(f"  distinct balances seen: {sorted(set(balances))}")
print("raw portfolio.balance      :", getattr(state, "portfolio", None) and state.portfolio.balance)
print("active_wallet on state     :", state.active_wallet)
print()
print("EXPECT: every engine balance == approved amount (0.40), not 0.96")
